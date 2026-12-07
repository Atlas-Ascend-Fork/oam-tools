# AGENTS.md

本文件为 agent 在此代码仓库中工作时提供指导。

## 项目概述

oam-tools（Operations, Administration, and Maintenance）是CANN的运维工具集，为开发者提供故障定位工具和性能测试调优工具。

主要功能：

- **故障信息收集**（asys）：故障信息收集、软硬件信息展示、健康检查、综合检测等
- **AI Core Error 分析**（msaicerr）：AI Core Error 问题分析、Dump 文件解析、环境检查等
- **性能调优**（msprof）：采集和分析运行在昇腾 AI 处理器上的 AI 任务各个运行阶段的关键性能指标
- **HCCL 性能测试**（hccl_test）：分布式训练或推理场景下，测试集合通信的功能与性能

## 构建命令

### 基础构建

```bash
# 构建项目
bash build.sh

# 指定第三方库路径构建
bash build.sh --cann_3rd_lib_path=${third_party_path}

# 查看构建选项
bash build.sh -h
```

### 执行测试

```bash
# 执行所有测试用例
bash build.sh -u

# 执行指定组件测试
bash build.sh -u --component msprof
```

### 安装依赖

```bash
# 安装 Python 依赖
pip3 install -r requirements.txt

# 下载第三方库和子仓（仅在网络不通时使用）
python3 cmake/download_libs.py
```

## 目录结构

| 目录 | 用途 |
|------|------|
| `src/asys/` | asys 故障信息收集模块 |
| `src/msaicerr/` | AI Core Error 分析模块 |
| `src/msprof/` | 性能调优模块 |
| `src/hccl_test/` | HCCL 性能测试模块 |
| `src/third_party/` | 依赖的第三方库头文件 |
| `cmake/` | 构建配置 |
| `scripts/` | 辅助构建相关文件 |
| `test/` | UT/ST 用例 |
| `docs/` | 项目文档 |
| `bundle/` | 打包相关文件 |
| `.clang-format` | 代码格式化配置 |

## 开发规范

### gitcode pr/issue 操作

@.claude/skills/default-skills/SKILL.md

SKILL内容可参考[SKILL.md](.claude/skills/default-skills/SKILL.md)

### 独立 worktree 工作要求

- 开始任何功能开发、Bug 修复或文档修改前，必须先基于最新代码主线创建独立的 git worktree 进行工作，禁止直接在主检出上开发。
- 主线为 `upstream/master`（cann/oam-tools），创建 worktree 前先同步主线。`upstream` 须指向源仓 cann/oam-tools（可用 `git remote -v` 确认；指向不对时用 `git remote set-url upstream https://gitcode.com/cann/oam-tools.git` 校正）：

  ```bash
  git remote get-url upstream >/dev/null 2>&1 || git remote add upstream https://gitcode.com/cann/oam-tools.git
  git fetch upstream
  git worktree add ../oam-tools-wt/<工作名> -b <分支名> upstream/master
  ```

- 上述命令第一行用于在 fork 检出缺少 `upstream` 时补建该 remote。直接 clone 源仓的检出只有 `origin`（已指向源仓）：执行第一行同样会补建 `upstream`；也可跳过第一行，并把命令块中的 `upstream` 全部替换为 `origin`（即 `git fetch origin`、`origin/master`）。
- worktree 统一放在仓库同级的 `oam-tools-wt/` 目录下，目录名与工作内容对应。
- 分支命名遵循既有风格：`fix/<模块>-<简述>`、`docs/<简述>`、`test/<简述>`、`feature/<简述>` 等。
- 工作完成后在 worktree 内提交并推送；不再使用的 worktree 用 `git worktree remove <路径>` 及时清理。
- 主检出保持干净，仅用于同步主线与查看仓库状态，不承载具体开发改动。

### 代码开发规范

- 格式以仓库中的 formatter 和 linter 配置为准（`.clang-format`、`.pre-commit-config.yaml`、`.typos.toml` 等）。
- 格式、拼写、安全扫描类规范由 pre-commit 在提交时自动检查（见"pre-commit 自动检查项"小节）；复杂度、规模、安全编码类规范无法自动检查，在编码与评审中人工把关。

#### 通用格式规范

- 文本源文件统一使用 LF，禁止混用 LF 和 CRLF。
- C/C++ 代码列宽不能超过 120 字符（`.clang-format` 的 `ColumnLimit`）；Python 列宽以 ruff-format 为准（pre-commit 的 ruff-format 钩子未配置行宽，默认 88），不要按 120 折行，否则提交时会被该钩子重排。
- 使用空格缩进，每级缩进 4 个空格，禁止使用 Tab。
- 大括号、缩进等格式由项目 formatter 统一处理，禁止手工调整 formatter 已覆盖的格式（C/C++ 依据 `.clang-format`：基于 Google 风格、列宽 120、缩进 4 空格；Python 依据 ruff-format）。
- 使用统一的大括号换行风格（按 `.clang-format`：函数定义左大括号换行，类/结构体/命名空间/控制语句左大括号随行，`catch`/`else` 不换行）。
- 合理安排空行，大括号定义的代码块起始处不添加空行。
- 换行时将操作符留在行末，新行缩进一层或同类对齐（如函数声明参数换行）。
- 注释符与注释内容间留 1 个空格。

#### 注释规范

- 禁止解释性注释：代码应自解释；注释仅用于无法自明的必要场景（复杂算法、安全、性能优化、正则表达式、数学公式等）。

#### 规模与复杂度规范

- 圈复杂度不允许大于 4，不允许超大圈复杂度。
- 函数长度不能超过 50 行。
- 不允许超大深度函数，嵌套过深时须拆分函数或提前返回。
- 重复代码不允许超过 10 行，重复逻辑须提取公共函数/模块。

#### C++ 专项规范

- C++ 文件名与类名保持一致。
- 遵循传统的类成员声明顺序。
- C++ 使用 std::string 表示字符串，不以 `char*`/`char[]` 承载字符串（对外 C 接口边界除外）。
- C++ 传递数组参数时不应单独传递指针，需与长度成对传递或使用容器、数组引用。
- 函数命名不允许与 `memcpy` 等标准库函数名相同或类似。

#### 安全编码规范

- 不允许使用不安全函数，例如 `snprintf` 等。
- 禁止使用内存操作类不安全函数。
- 禁止封装安全函数。
- 使用库函数时避免竞争条件。
- 循环必须安全退出。
- 使用日志记录工具实现日志功能。

#### pre-commit 自动检查项

本仓已配置 pre-commit（配置见 `.pre-commit-config.yaml`，拼写白名单见 `.typos.toml`），提交时自动执行以下检查：

| 检查项 | 适用范围 | 开发要求 |
| ------ | ---- | ---- |
| 基础文本/安全检查 | 全仓库 | 禁止行尾空白；文件必须以单个换行符结尾；YAML/JSON 语法必须合法；禁止新增超过 1MB 的文件；禁止提交含合并冲突标记或私钥的文件 |
| clang-format | C/C++（`.c`/`.h`/`.cpp`/`.hpp`/`.cc`/`.hh`/`.cxx`/`.hxx`） | 必须按仓库根目录 `.clang-format`（基于 Google 风格、列宽 120）格式化，提交前可执行 `clang-format -i <file>` |
| ruff-check / ruff-format | Python | 必须通过 ruff 检查与 ruff 格式化（等价于 PEP 8，默认列宽 88），提交前可执行 `ruff check --fix <file>`、`ruff format <file>` |
| bandit（`-ll`） | Python（范围同 ruff） | 安全扫描 medium 及以上严重度不得报错；避免 `eval`、`shell=True` 等不安全用法 |
| codespell / typos | 全仓库 | 代码、注释、文档不得出现拼写错误；昇腾/项目专有词白名单见 `.pre-commit-config.yaml`（codespell `-L` 词表）与 `.typos.toml`，新增专有词需同步维护白名单 |
| OAT 合规检查 | 全仓库 | 开源合规审计，引用开源代码片段必须遵守开源合规要求；该检查为远程 Python hook（由 pre-commit 自动克隆安装），规则文件 `OAT.xml` 位于仓库根目录 |

各检查项的例外目录（不改写、不扫描）：

- clang-format：`build/`、`experiment/`、`src/third_party/`、`src/msprof/inc/external/` 与 `src/msprof/inc/toolchain/`（vendored SDK 头文件）、`test/{ut,st}/msaicerr/res/`（设备样本）
- ruff / bandit：`.claude/`、`cmake/`、`experiment/`、`scripts/`、`skills/`，以及 `test/` 中除 `host/` 与 `{ut,st}/{asys,msaicerr}/` 之外的目录、`test/{ut,st}/msaicerr/res/`
- typos：在 ruff 例外基础上还屏蔽 `src/msprof/`、`src/third_party/`、`test/{ut,st}/asys/data/`
- codespell：二进制与构建产物（`*.bin`、`*.xlsx`、`*.png`、`*.svg`、`*.lock`、`*.whl`、`*.pyc`、`build/`、`bundle/`、`submodule/`、`third_party/`、`node_modules`）、`test/*/*/res/*`
- 所有钩子：`LICENSES/`、`*.html`、`*.csv`、`*.svg`

本地安装 pre-commit 并在提交前自查：

```bash
pip install pre-commit
pre-commit install
pre-commit run --all-files
```

更多规范（C++ 编程规范、安全编码规范、试验特性规范、开源代码片段引用指导）见 [CONTRIBUTING.md](CONTRIBUTING.md) 附录 B 与 CANN 社区 pre-commit 配置指导书。

## 短语

使用中文
