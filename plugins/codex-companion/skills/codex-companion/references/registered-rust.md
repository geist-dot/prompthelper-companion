# 仅供调试 · Companion Next 的 Rust 主控入口

**尚未正式启用。** 原生软件版仍在调试，功能有限、稳定性未确认。日常工作只用 PromptHelper 旧版，不执行本页步骤。仅当用户明确要求测试 Rust 原生副手时，在指定的测试范围内按下文操作。已提交的试验可按原授权核查或停止。先按主指引核查 Codex 状态，确认测试工具清单有 `companion_context`。此入口用副手独立登录，不提供共享目录版 Goal。

## 提交前

- 新委托先读一次 `companion_context`。核对 `root_controller=antigravity`、`caller=antigravity`、`role=controller`、`policy=hosts-v1`、`executor=codex`、module 绝对目录及本轮的权限。验证当前工具清单和参数。身份不符、出现拒绝、暂停、配置有误或项目不符就停下。不要自行登记授权。
- 只让副手接触已绑定模块，确认没有并发写入。每次新作业给新的 operation_id，例如 `ag-` 加 32 位小写十六进制随机数。task 或 criteria 最多 8192 个 UTF-8 字节。不要传线程的 profile_id、model、project、sandbox 或 Gemini 的 target_operation_id。
- 有对齐任务时读 [双盲对齐](blind-alignment.md)。检查 `alignment_v2=true`，仅在支持时将最新 align_task_id、align_epoch、align_revision、align_plan_hash 一起传给实施或审查。不得省略四字段走普通任务、工程工具或本机 Goal。

## 按交付物选工具

- **单项调查或实施**用 `companion_delegate(operation_id, task)`。原生 Terra 默认只读。只有主控授权实施、上下文 write=true 且提供此参数时才传 write=true。写入使用 Kickoff 方案，模型仍是 Terra。无需 Workmode 或 DSH。不要让它再委派。若提供 controller_can_finish，仅在普通新委托且能确定时，按当前主控能否独立满足全部目标、证据和独立性要求填写布尔值。不清楚就省略，观察值不控制执行。
- **独立审查**用新号调用 `companion_review(operation_id, criteria)`。需要 independent_review 和实际工具。只给目标版本、验收标准和必要事实，隔离施工结论、历史意见及 previous_id。由新的只读 Terra 执行，Workmode 关闭时仍可用。
- **专项工程**只在用户允许、工具列出且路线获准时用 `companion_engineer(operation_id, task, route)`。consult 为只读顾问。规格明确且模式 auto 时 implement 可直交 DSH。需要先设计时 guided 先取只读顾问意见再交 DSH。模式 on 下实现强制经过顾问，直接选 guided。off 不走该工具。实现须有 write、dsh 及代码传递许可。只有 consult 时不可提交实现。顾问不写起步代码，意见不能代替独立审查。返回实际路线以回执为准。
- **返工**仅对支持续接的原作业，保持原身份、职责、权限、模块和路线，以新号和 previous_id 引用旧作业。已验收、已有后续、忙碌或结果不明时先核查。对齐返工走原对齐流程。

## 查证与收尾

1. 保留原号。用 `companion_job(operation_id)` 取结果，支持时可传 wait_ms，单次最多 45000。accepted、running、interrupting 均未完成。advice_ready 为意见，review_ready 为独立审查结果，review_required 需要主控核实改动。检查实际文件、差异及命令结果。用最新版本判断，不沿用过期结论。
2. 对已获验收权限且确实核实的 review_required 作业，调用 `companion_accept(operation_id, digest, evidence)`，使用**原作业号**、本次 engineering.digest 和实际证据（最多 2048 个 UTF-8 字节）。accepted_by_controller 只表示该模块已登记。已对齐的交接、复审和 settle 按原记录执行。
3. 获准停止时用 `companion_cancel(operation_id)`，同样传**原作业号**，在原通道确认停写。旧服务的急停不能证明 Rust 也停了。failed、outcome_unknown、断线、授权或摘要变化时核查原号、目录与写入者，不自动重派或验收。

## 测试原有对齐记录与新版交接

- **对齐测试**先按本页核实授权。仅在原服务处于 Codex 模式且未暂停、项目完全一致、职责和模型符合、alignment_v2=true 且工具支持四字段时使用。每次从最新原记录取 task_id、epoch、revision、plan_hash，分别传为 align_task_id、align_epoch、align_revision、align_plan_hash。每步新 operation_id，不加 previous_id、controller_can_finish、草案、替代计划或存储路径。
- Rust 实施用 `companion_delegate`，传四字段、operation_id、task 和 write=true。用 `companion_job` 查原号，等 review_required 及已提交的 alignment 回执。核对其 task_id、epoch、revision、plan_hash、baseline、phase 与当前原记录，thread_id 必须对应 active_thread_id。查实文件和验证结果后再交接。对齐交接不以 companion_accept 为前提，模块验收也不能代替 settle。
- Rust 审查只在交接进入 audit_pending 后发起。刷新四字段，调用 `companion_review`，传新 operation_id、四字段及只包含版本与验收标准的 criteria。不要加入施工自述、旧结论或盲稿。查到 review_ready 后核对摘要、版本和最新 alignment 回执，新的 thread_id 必须与原记录 audit_thread_id 相符。

交接和结算回到原对齐记录，使用最新 revision 和回执中的 alignment.thread_id。按[双盲对齐](blind-alignment.md)核对施工线程及独立审查线程，settle 只传审查线程号。
