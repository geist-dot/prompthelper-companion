# 双盲对齐、交接与结算

仅在 Codex 模式按需读取。大任务先对齐，在双方独立提出方案前保留选择空间。对齐不要求 DSH 或 Workmode。

## 什么时候进入

新任务涉及多模块、架构或数据流重构、跨前后端或插件、重要取舍，用户提供任务书、PRD、RFC，或多轮讨论累积到同等范围时，在写业务文件前进入。多轮刚跨过门槛时只提醒一次。

> 🔔 大任务对齐信号　当前讨论已涉及多处改动。落地前我会和副手分别出方案再核对。你可以说「跳过对齐」。

用户明确「直接做」或「跳过对齐」时不新建。小修、纯答疑、DSH 应急模式跳过。已有任务先查 `codex_align_action(task_id, action="status")`，不丢弃已有约定。所有变更取当前回执的 revision，勿手算、勿假定从 1 开始。只有状态明确、当前持棒方正确才推进。

## 独立起草和收敛

1. 把当前仍有效的用户目标、硬边界、验收情境、已知事实整理成 topic。用户提供任务书时附绝对路径和关键约束。不粘贴整段聊天，不把候选实现写成必选。用 `codex_align_start(project, topic)`，传项目绝对路径，保留 task_id、epoch、baseline、revision 和 align_blind 状态。
2. Antigravity 先独立起草。用 `codex_align_action` 传 task_id、revision、action=draft、side=antigravity、body。随后新开 `codex_start_thread`，传同一项目、model=gpt-6.3-astra、profile_id=astra-align、sandbox=read-only、approval_policy=never，仅给 topic、项目、基线和篇幅要求。不要暴露己方草案或偏好。只有用户明确指定时改用其他可用模型。
3. 用同一任务的 action=draft、side=codex、body 提交对方真实草案。两份草案一起揭示后进入 align_discuss。Antigravity 第一轮用 action=propose、side=antigravity 提交完整 plan 和 first_owner。保留返回的完整 64 位 plan_hash。
4. 通过 `codex_continue_thread` 把已揭示的分歧和完整方案交给原规划线程。Codex 明确同意才记录 action=agree、side=codex、plan_hash。若有实质改进，第二轮用 action=counter、side=codex、first_owner、reason、完整 plan，Antigravity 核实后用 side=antigravity 同意最新哈希。不得代另一方虚构同意。
5. 最多两轮。仍有影响用户结果、风险或对外契约的分歧，用 action=escalate、side=antigravity、issue 转 needs_user，仅展示需裁定的取舍。得到裁定后 action=resolve、ruling 记录，只有用户要求直接推进才加 skip_alignment=true。按返回状态继续。

## 达成共识后的执行入口

正式任务只用 PromptHelper 旧版的线程工具。即使看到 Rust 工具也不切换。先通过原工具 status 核对任务、项目绝对目录、计划、持棒方、阶段和基线。实施要求 agreed 或 executing 阶段且 Codex 持棒。若 Antigravity 持棒，先按下节做真实交接给 codex。已经发出的步骤保留原入口和编号。

首次实施时用旧版 `codex_start_thread` 另开施工线程，附 align_task_id，由原记录提供计划和近期交接。交接进入审查后以相同 align_task_id 新开只读 builtin-audit。返工回施工线程，每轮审查用新线程。
## 在原记录交接与结算

均调用 `codex_align_action`，带 task_id 和**提交成功后最新的 revision**。启动会更新 revision，不能复用启动前的快照。

- action=handoff 时，side 为当前持棒方，summary 描述实际结果，completed_steps、next_steps、touched_files 分别为字符串数组，verification 为实际验证证据文本。有执行线程时传对应 thread_id。把下一步交给 Codex 时用 next_owner=codex、next_phase=executing。施工完转入独立审查时用 side=codex、next_owner=antigravity、next_phase=audit_pending。
- Antigravity 核实后用 action=settle、side=antigravity、最新 revision、**审查** thread_id、summary 和 verdict。PASS 才结案。FAIL 或 PENDING_EVIDENCE 选择下一持棒方 next_owner，按原记录返工或补证，复审用新线程。
- 版本过期、持棒方不符、pending_launch 未决、断线或结果不明时，查原对齐状态、原作业与现场文件。禁止省掉对齐字段改派普通任务、换号重复发起、按过期意见批准或绕过占用。
