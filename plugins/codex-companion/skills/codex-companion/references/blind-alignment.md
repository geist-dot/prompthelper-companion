# Pre-Task Blind Cross-Planning Protocol (`codex-companion` Conditional Reference)

> **On-Demand Only**: Load this file **only** in Codex mode (`engine == "codex"`) when a task meets the Large-Task / Blind-Alignment trigger conditions below. Do **not** load for small edits, localized bug fixes, pure Q&A, or DSH mode (`engine == "deepseek"`).

## 1. Trigger Conditions & User Signal

Trigger before writing any business files whenever **ANY** of these holds (unless the user explicitly says "直接做 / 跳过对齐"):
1. **Multi-Turn Accumulation**: Multi-turn discussion/refinement has accumulated enough scope, architectural decisions, or constraints to qualify as a large task.
   - **Required User Signal**: As soon as multi-turn discussion crosses the large-task threshold, proactively emit a concise signal in your reply to the user:
     > 🔔 **大任务对齐信号**：当前讨论体量已满足大任务条件，进入落地前将触发「双盲交叉出方案」（如需直接执行，直接说“跳过对齐”即可）。
   - **Consolidation Rule**: Before calling `codex_align_start`, Antigravity distills and consolidates the multi-turn decisions, boundaries, and constraints into a clean, compact `topic` brief (never dump raw chat transcripts).
2. **Large / Complex Single-Turn Task**: Multi-module changes, architecture/dataflow redesign, cross-frontend/backend/plugin work, or non-trivial trade-offs.
3. **Spec / Brief Document (`任务书.md`, PRD, RFC)**: User directly supplies a spec file (include its absolute path and key hard constraints in `topic`).

## 2. Strict Blind Cross-Planning Steps

1. **Start Session**: Call `codex_align_start(project, topic)` to lock the project `baseline` and enter `align_blind` (`revision=1`).
2. **Antigravity Blind Draft First**: Submit Antigravity's independent draft via `codex_align_action(task_id, action="draft", side="antigravity", revision=1, body=...)` **before** contacting Codex.
3. **Codex Read-Only Blind Draft**: Call `codex_start_thread(..., model="gpt-6.3-astra", profile_id="astra-align", sandbox="read-only", approval_policy="never")` (default `medium` effort; only fall back to `gpt-6.1-terra`/`gpt-6.2-sol` if explicitly requested). Pass **ONLY `topic` (including clear scope boundaries and concise output cap), `project`, and `baseline`**—never leak Antigravity's draft.
4. **Atomic Reveal**: Submit Codex's returned draft via `codex_align_action(task_id, action="draft", side="codex", revision=1, body=...)`. Both drafts reveal atomically and phase advances to `align_discuss` (`revision=2`, `round=0`).
5. **Converge in ≤ 2 Rounds**:
   - **Round 1 (`propose`)**: Antigravity synthesizes both drafts into a complete plan with `first_owner` via `codex_align_action(task_id, action="propose", side="antigravity", revision=2, first_owner=..., plan=...)` → returns 64-char SHA-256 `plan_hash`.
   - **Review**: Send the revealed comparison + Round 1 plan to Codex via `codex_continue_thread`.
     - If Codex approves: call `codex_align_action(task_id, action="agree", side="codex", revision=3, plan_hash=<64-char>)` → `phase="agreed"`.
     - If Codex has substantive improvements: submit Round 2 via `codex_align_action(task_id, action="counter", side="codex", revision=3, first_owner=..., reason=..., plan=...)` → Antigravity reviews and `agree`s with Round 2's `plan_hash`.
   - **Hard 2-Round Cap**: Round 3 is rejected by the state machine. If requirement, risk, or external-contract divergence remains unresolved, call `codex_align_action(task_id, action="escalate", side="antigravity", revision=..., issue=...)` (`needs_user`) and present the concise trade-off options to the user. Once the user rules, record via `action="resolve"` (`ruling=...`, optional `skip_alignment=true`).


## Post-Agreement Handoff & Settlement

- After agreement, start implementation with `codex_start_thread(..., align_task_id=task_id)`. The project must match; the signed plan and recent batons are included automatically.
- At each transfer call `codex_align_action(action="handoff", summary=..., completed_steps=..., next_steps=..., touched_files=..., verification=..., thread_id=...)`, selecting the next owner and phase as needed. A snapshot baseline is recorded.
- Start a separate `builtin-audit` thread with the same `align_task_id`; never audit in the implementation thread.
- Record the audit using `settle` with `verdict` (`PASS`, `FAIL`, or `PENDING_EVIDENCE`), summary, and audit thread ID. PASS settles the task; the other verdicts return it to execution.
