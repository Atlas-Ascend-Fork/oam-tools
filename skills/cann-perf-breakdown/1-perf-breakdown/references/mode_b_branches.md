# Mode B：仅模型代码的结构拆解

当工作目录中**只有模型源码而无性能数据**时，本 skill 进入 Mode B：仅做静态结构拆解，输出 `model_structure.json`。

---

## 使用条件

- 存在模型源码（`*modeling*.py` 或类似入口）
- 不存在 `kernel_details.csv`、`raw_ops*.json`、`ASCEND_PROFILER_OUTPUT/`

> 若两类输入同时存在 → Mode A；仅有性能数据 → Mode C（见 `mode_c_delegate.md`）。

---

## 输出文件

`outputs/model_structure.json`，schema 沿用 `analysis_config.json`（见 `structure_analysis_guide.md` §C），但有以下差异：

| 字段 | Mode A | Mode B |
|---|---|---|
| 顶层 `mode` | 不存在 | 可选 `"structure_only"`（schema 已声明该可选字段） |
| 叶节点 `op_indices` | 必有 | **必为 `[]`**（无性能数据可绑定） |
| 节点 `kernels` 数组 | 11 类算子必填 `shape_semantic` | **不填写**（无 raw_ops 可核对） |
| 节点 `branches` | 可选：schema v2 边式 | **可选**：与 Mode A 相同的 schema v2 边式（`name`/`kind`/`inputs`/`output`） |
| `representative_step` | step ID（数字） | `null` |

---

## branches 字段：显式声明非链式数据流边

schema v2 中 `children` 只表达包含关系，相邻 child 不构成数据流边；残差汇合、并行支路、跳连、门控与跨调用 carry 必须在节点上用 `branches` 显式声明（完整约定见 `structure_analysis_guide.md` §C.5 与 `analysis_config_v2.schema.json` 的 `branch` 定义）。

Mode B 沿用与 Mode A 完全相同的 schema v2 边式 `branches`，**不使用** `condition`/`children` 子树写法（schema 不接受这两个字段）：

```json
{
  "name": "attn_residual",
  "kind": "residual",
  "inputs": ["input_layernorm_next"],
  "output": "post_attention_layernorm",
  "semantic": "残差从上一调用尾部 norm 汇入 post_attention_layernorm",
  "source_ref": "modeling.py:45"
}
```

| 字段 | 说明 |
|---|---|
| `name` | 边标识（必填） |
| `kind` | `residual`（默认）/ `parallel` / `skip` / `gate` / `cross_invocation` |
| `inputs` | 分叉点（一个或多个，必填）；可写声明节点的 bare child name，或完整节点路径（`structures/<group>/<path>` 或结构内完整路径）；顺序参与 L5 比较 |
| `output` | 汇合点（必填），写法同 `inputs` |
| `semantic` | 这条边在源码中的含义 |
| `source_ref` 或 `code_ref` | 源码位置（必填其一，格式 `file:line` 或 `file:start-end`） |
| `invocation_offset` | 仅 `kind: cross_invocation` 使用：回看多少次调用 |

`inputs` 与 `output` 之间的兄弟节点即被绕过的部分。若一组兄弟节点并行消费同一生产者，除了 `kind: parallel` 的边，还可在其父节点上声明 `parallel_siblings`：

```json
{
  "parallel_siblings": [
    {"name": "experts", "members": ["shared_expert", "routed_experts"], "source_ref": "modeling.py:266"}
  ],
  "branches": [
    {"name": "shared_path", "kind": "parallel", "inputs": ["gate"], "output": "combine", "source_ref": "modeling.py:270"}
  ]
}
```

---

## 拆解流程

1. **读取所有模型源码**（不只是入口文件，包含被引用的子 module 文件）
2. 识别 `ForCausalLM` 顶层类与其 `forward` 主调用链
3. 按 `references/structure_analysis_guide.md` §A.1（节点来源）/§A.2（命名）/§A.3（边界）规则提取结构树
4. 遇到条件分支或非链式数据流：
   - **若静态可判定**（如 `config.num_experts > 0` 且 config 已知）→ 选定分支，正常拆树
   - **若静态不可判定** → 保留候选节点，并用 schema v2 边式 `branches`（见 `structure_analysis_guide.md` §C.5）声明连接；不要使用 schema 不接受的 `condition`/`children` 子树写法
5. 不绑定 `op_indices`（留空数组）
6. 不填 `kernels` 与 `shape_semantic`（无 raw_ops 可核对）
7. 输出 `outputs/model_structure.json`
8. 运行结构良构性检查（`shape_semantic` 与 `op_coverage` 检查跳过）：

```bash
python scripts/check_structure.py -c outputs/model_structure.json --mode B --json > outputs/issues.json
```

---

## 与 Mode A baseline 的等价性

若同模型已有 Mode A 的 `analysis_config.json`，可校验 Mode B 输出是 Mode A 树的"骨架超集"：

```bash
python scripts/regression_check.py --mode B \
  --baseline run_1/<model>/outputs/analysis_config.json \
  --new outputs/model_structure.json
```

期望（v2 baseline 下 `--mode B` 跳过 L6/L7/L8；L1 忽略 Mode B 的顶层 `mode` 字段，其他顶层 key 仍须一致；L5 仍为软门禁）：
- 所有 Mode A 的 `structures` 模板 key、叶节点路径、`branches` 拓扑（`name`/`kind`/`inputs`/`output`；endpoints 按结构内节点路径解析，`inputs` 保序）与 `parallel_siblings` 分组都在 Mode B 中存在
- Mode B 不绑定 `op_indices`，因此 L5 在 `--mode B` 下不比较 Mode A 中间节点上带 `op_indices` 的路径；中间节点作为结构节点仍需保留
- Mode B 新增的 `branches`/`parallel_siblings` 或模板会改变 L5 的 Jaccard（阈值 0.95），可能被报为 L5 软失败；`--strict-soft` 下会阻断。应确认新增项确实来自源码，或先同步补充到 baseline 再比较
- 不应少于 Mode A，且不得删除 baseline 已有的叶节点、`branches` 或 `parallel_siblings`

若通过 Step 9 统一校验入口 `run_validation.py --mode B --baseline <Mode A analysis_config.json>` 运行：`regression` 采用相同的 Mode B 语义（忽略顶层 `mode`、跳过 L6/L7/L8），并跳过依赖 `op_indices` 的子层一致性检查；顶层 `mode: "structure_only"` 为 schema 允许的可选字段。

---

## 不会输出的内容

Mode B 不进入 Step 3 Review、Step 4 报告、Step 5 指标——这些都依赖 op_indices 与 raw_ops。
