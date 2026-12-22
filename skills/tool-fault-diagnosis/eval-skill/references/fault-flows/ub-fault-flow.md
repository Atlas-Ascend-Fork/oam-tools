# UB（Unified Bus，灵衢）典型故障处理流

入口场景为 `ub_fault`。先确认哪次访问失败、哪一端报告了异常，以及该异常如何影响业务。全程遵守[公共约定](common-flow.md)，只读已有材料，不执行采集、端口复位、配置变更或业务复跑。

## 问题现象与分流

| 现场原文或上下文 | 下一步 |
| --- | --- |
| 带 `[UB]`、`[UB_PORT]` 或灵衢模块标识的 EventID、`ras_code` | 记录原文和故障时间，按设备型号与版本对应的公开错误码说明核对含义。单独的通用事件字段无法确定所属模块 |
| [EI0018](../err-messages.md)、`UB CQE ERROR`、UB 任务执行失败、UB 链路或任务带非零完成错误码 | 查[传输与等待](#传输与等待)，关联提交、完成和等待记录 |
| HIXL 连接、注册或传输前检查失败 | 查 [HIXL](../hixl-reference.md) 与 [UB/URMA 资源](network-flow.md#uburma-资源与地址转换)，确认是否已提交数据请求 |
| 仅有通信超时或 RoCE CQE | 分别走[超时](hang-flow.md)或[网络](network-flow.md)流程，找到同次操作的 UB 证据后再进入本流 |
| `UB memory overflow`、GM/UB 搬运、UB Fusion | 先核实 Unified Buffer。编译期按 [compile_error](../err-messages.md#常见错误消息关键字速查) 核对容量，运行期按 [AI Core](aicore-error-flow.md) 核对访问，融合精度问题走[精度流](precision-flow.md) |

## 排查流程

1. 对照本端和远端日志，确认故障发生在启动、建链、运行、拆链还是恢复阶段。记录版本、主机、设备、端口、连接标识、请求方向和业务结果。只有一端日志时注明缺失的一端，时钟未对齐时只排各端局部顺序。
2. 从已有的 Dmsg.log、dmesg、kernel.log 或 msnpureport 归档回查故障时段。记录 EventID、`ras_code`、原文位置、发生与恢复时间。若公开说明未覆盖现场型号或固件版本，保留原文并标记含义待核实。排除地址、配置列表和历史告警。
3. 对链路和传输异常，核对同一端口和路径的连接状态、路由变更、链路质量、对端状态和请求顺序。保留两端的原始记录，重复上报同一事件时只计一条证据。
4. 若访问在建链或拆链附近失败，对照两端的注册范围、读写权限、提交和注销时间，确认请求发出时覆盖整个访问区间且完成前资源仍有效。若端口状态改变，确认失败请求当时是否经过该端口。无法关联到业务失败时，注明告警影响未证实。

## 传输与等待

遇到 `EI0018`（`Execution_Error_UB_CQE`），保留两端 server、device、IP 和完整 Reason，核实现场组件版本，检查对端是否提前退出。

1. 记录通信库的 stream、task、notify id、remote rank、链路类型和 `rtCqErrorType/rtCqErrorCode`。区分报告者、被报告者与实际请求方向，完成错误码和 EventID 分开解读。
2. 用同一条记录里的 `Task run failed` 和 UB `taskType` 确认执行失败，或将非零 `rtCqErrorCode` 与 UB 任务或 `DfxLinkType::UB` 关联。配置解析失败、初始化失败和零计数不能证明传输失败。
3. 按操作标识关联 UB 写失败、对应 notify 未到达和等待方超时。非零完成错误只能说明该任务的完成状态，不能直接指定物理故障卡。若等待的是另一个 notify，分开追踪。查对端提前退出、资源释放或端口变化等竞争原因。
4. 对照 [UB 案例](../cases-ub.md)中的传输前注册检查、CQE 和版本相关检查。没有提交证据时不推断链路故障。验证须覆盖建链、实际传输、数据校验和等待完成。

## 子步骤产物

普通答复给出首错原文位置、直接机制、上游触发、实现根因、每跳证据与反证、条件修复和验证状态。流水线按[公共字段](common-flow.md)在同一 `diagnosis.md` 的 `result.steps` 中记录以下内容。

| step_id | 核对内容 | findings |
| --- | --- | --- |
| U1 | 首错、阶段与两端身份 | first_error_candidate、phase、endpoints、clock_domains |
| U2 | 还原告警上报和伴随事件 | event_id、ras_code、related_events、material_inventory |
| U3 | 判断访问分支及业务传播 | access_range、path、branch_decisions、counter_evidence、unresolved_links |
| U4 | 分层结论与恢复判据 | direct_mechanism、upstream_trigger、implementation_root_cause、recommendations、verification |

每一处缺失都在 `evidence_gaps` 中标明对判断的影响。未证实的触发和实现原因保留为 `hypothesis` 或 `undetermined`。
