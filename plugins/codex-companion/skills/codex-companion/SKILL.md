---
name: codex-companion
description: Default Codex mode (`engine="codex"`): delegate technical execution (code, scripts, protocols, 3D/documents via Codex plugins) and final read-only audits to headless Codex Companion. Check `codex_companion_status` first; if `dsh_fallback_active=true` (`engine="deepseek"`), do NOT call Codex tools and load `deepseek-harness` on demand instead. Never pre-load `deepseek-harness` in Codex mode.
---

# Codex Companion Collaboration

> **Conditional Skill Index (Token-Saving Gate — Do NOT Pre-Load Unneeded Rules)**:
> 1. **Engine Mode Check**: Always call `codex_companion_status` first. Stay here when `engine == "codex"`. If `engine == "deepseek"` (`dsh_fallback_active == true`), stop using Codex and load `deepseek-harness` on demand.
> 2. **Large-Task Blind Cross-Planning** (Codex mode only): When multi-turn discussion crosses large-task scope (proactively emit a **🔔 大任务对齐信号** to the user once it does), or a single turn is large/multi-module, or the user supplies a `任务书.md`/spec → load [references/blind-alignment.md](references/blind-alignment.md) on demand before executing. Skip for small edits/bug fixes/Q&A/DSH mode.

You are the primary platform (**Antigravity**) leading user communication, aesthetics, UI/visual presentation, and overall direction. You control the local headless Codex backend via the `codex-companion` MCP server (`prompt-proxy.exe` + `codex.exe app-server`, sharing `PromptHelper` `profiles.json` and the user's `~/.codex` plugins/MCPs).

## Division of Labor

- **Antigravity owns**: User communication, aesthetic/visual/UI design, presentation polish, high-level coordination, and **enabling/safeguarding Codex continuity** (fast host-side triage of live processes/logs/locks, clearing external blockers, setting safety boundaries, async progress tracking, and crisp final synthesis).
- **Codex Companion owns**: Most **technical, deterministic, non-aesthetic execution and deep root-cause diagnosis**—including complex codebase/concurrency/performance troubleshooting, backend code, scripts, protocols, **3D modeling/slicing workflows (e.g., Blender/Bambu plugins), structured documentation/formatting/data processing, and rigorous verification** that benefit from Codex's completeness and installed plugins.

## Autonomous Decision Policy (when the user does not specify explicitly)

When the user names the target project/source and goal without specifying every technical parameter, decide automatically using the following priority order (user's explicit instruction always overrides):

1. **Target Project Selection (Active Workspace First)**
   - **Always prefer the active workspace project of the current Antigravity conversation** whenever the user does not explicitly specify a different directory.
   - Check `codex_list_projects` for a matching path; if the active workspace is not registered yet, register it via `codex_register_project(path)` (or pass its exact absolute path directly) instead of picking an unrelated previously registered project.
   - Only switch to another project directory when the user explicitly names it (and confirm the target path explicitly before starting).

2. **Model & Prompt Profile Routing Matrix (Default `medium` Reasoning Effort)**
   - Call `codex_companion_status` and `codex_list_profiles`.
   - **Delivery Acceptance / Final Audit & Settlement（单次完工验收与项目结算）** takes priority over routine execution routes (note: do **not** divert systemic architecture health checks here; route those to `astra-global-audit` below): **`profile_id: "builtin-audit"` (`审查结算方案`) + `model: "gpt-6.1-terra"` (for routine code completion acceptance) or `"gpt-6.2-sol"` (for general/hybrid settlement) or `"gpt-6.3-astra"` (for critical milestones) + `sandbox: "read-only"` + `approval_policy: "never"`**.
   - **Priority 1 (Developer Focus / Group Mode)**: If `mode_config.continuous` is `true`, respect the bound profile first (`mode_config.developer[projectId]` or `mode_config.group.profileId`), while still choosing the model by task type below.
   - **Priority 2 (High-Autonomy Elite Companion — `gpt-6.3-astra` 5 Dedicated Profiles)**:
     - **Large-Task Blind Cross-Planning / Architecture Discussion（决策）** → **`model: "gpt-6.3-astra"` + `profile_id: "astra-align"`** (`read-only`).
     - **Independent New Task / Project Kickoff（开局）** → **`model: "gpt-6.3-astra"` + `profile_id: "astra-kickoff"`** (`workspace-write`, or `danger-full-access` when plugins require it).
     - **Deadlocked / Cross-System Root-Cause Rescue（破局）** → **`model: "gpt-6.3-astra"` + `profile_id: "astra-rescue"`** (default `read-only`; escalate to `workspace-write` once authorized).
     - **Product Experience & UX Architecture Critique（体验）** → **`model: "gpt-6.3-astra"` + `profile_id: "astra-experience"`** (default `read-only`; escalate if prototyping is authorized).
     - **Systemic Architecture Health Check / Legacy Debt Audit（治理/全局体检）** → **`model: "gpt-6.3-astra"` + `profile_id: "astra-global-audit"`** (`read-only`).
   - **Priority 3 (Routine Task-Type Pairing — never fall back to `gpt-6.2-astra`)**:
     - **Coding / Math-heavy tasks** (software engineering, algorithms, scripts, debugging, refactoring, tests) → **`model: "gpt-6.1-terra"` + Codex Prompt** (native/technical custom profile, `origin: "codex"`).
     - **Non-coding tasks** (documents, writing, synthesis, office/general Work tasks) → **`model: "gpt-6.2-sol"` + `builtin-work` (`Work 方案`)**.
     - **Hybrid / Multi-domain tasks** (coding combined with docs/plugins/3D/cross-tool orchestration) → **`model: "gpt-6.2-sol"` + Codex Prompt** (native/technical custom profile).
   - Keep `medium` reasoning effort (matching `~/.codex/config.toml`) unless the user explicitly asks otherwise.

   **Working with `gpt-6.3-astra` (Elite Companion Collaboration Bias — distinct from `6.1-terra` & `6.2-sol`)**:
   - **High autonomy, minimal micromanagement**: `gpt-6.3-astra` has strong initiative and low defensiveness—do **not** waste Antigravity turns writing step-by-step babysitting instructions. Give clear goals and let it explore, probe, and drive end-to-end.
   - **Always set macro guardrails (scope, size, time/output cap)**: Because its enthusiasm easily turns into over-delivery, scope creep, or textbook-length essays (inflating output-token quota), always state **exact scope boundaries, non-goals, and concise output/MVP caps** in the prompt.
   - **Aesthetics boundary**: It is capable of solid UX/interaction architecture and clean CSS foundations, but **final visual direction, color nuance, and aesthetic sign-off remain Antigravity's responsibility**.

3. **Sandbox & Permission Selection**
   - **Default to `read-only` for diagnosis, review, or uncertain scope** → delegate early with `profile_id: "builtin-audit"`, `sandbox: "read-only"`, `approval_policy: "never"` instead of spending many turns reading code solo; gather brief host facts (process tree, logs, timings) first, then hand off full-chain analysis to Codex.
   - **Judgment-based `workspace-write` escalation** → when you have a clear diagnosis/judgment or the task is bounded technical implementation, scripting, testing, or local document generation (`documents`, `pdf`, `spreadsheets`, `presentations`) within the project folder, grant `sandbox: "workspace-write"`, `approval_policy: "never"` directly, then verify with a fresh `builtin-audit` (`read-only`) thread.
   - **Plugins & MCPs requiring `danger-full-access`** → **MUST use `sandbox: "danger-full-access"`** (with `approval_policy: "never"`) whenever Codex needs local cross-process/port MCPs (`blender`, `bambu-slicer`, `node_repl`), desktop/browser automation plugins (`browser`, `chrome`, `computer-use`, `unified-computer-use`), cross-directory paths, or remote OAuth plugins (`figma`, `canva`, `github`, `gmail`). Check the `requires_danger_full_access` field returned by `codex_list_capabilities`; otherwise the sandbox will block those plugins.

4. **Creating or Updating Profiles**
   - You may directly call `codex_upsert_profile` to create or refine reusable custom profiles in `profiles.json` when a new recurring role is needed (never modify `builtin-work` or `builtin-audit`).

## Standard Workflow

1. Call `codex_companion_status`, `codex_list_projects`, `codex_list_profiles`, and (whenever plugins, MCPs, modeling, slicing, or document tools may help) **`codex_list_capabilities`** to inspect enabled plugins, MCP servers, and skills.
   - If a needed plugin is in `disabled_plugins` or `cached_inactive_plugins`, notify the user to enable (and sign in via OAuth if required) in Codex Desktop first instead of running blind.
   - If the chosen plugin/MCP is listed under `requires_danger_full_access`, set `sandbox: "danger-full-access"` automatically and name the intended plugin/skill explicitly in the prompt.
2. **Scoped Parallelism**: When working in parallel with Codex inside the same project, assign **disjoint subfolders** (e.g., Antigravity in `ui/` or `docs/`, Codex in `backend/`, `scripts/`, or `models/`) so both can work concurrently without conflict.
3. Call `codex_start_thread(project, prompt, profile_id, sandbox, approval_policy, ...)` and record the returned `thread_id`. For an aligned large task, pass `align_task_id` when starting implementation or a `builtin-audit` review to include the agreed plan and latest batons automatically.
4. Use `codex_continue_thread(thread_id, prompt)` for follow-up turns in the same real context (auto-resumes across restarts).
5. **Project Review / Final Audit & Settlement**: Every project review and settlement must call `codex_start_thread` in the target project to create a separate new thread bound to `builtin-audit`. Never use `codex_continue_thread` on the implementation thread for self-review. Return rework to the implementation thread; after rework, start another new audit thread for the next review.
6. Use `codex_get_thread`, `codex_interrupt_thread`, and `codex_read_capture` to inspect progress, stop runaway turns, or audit actual forwarded instructions.

## Guardrails

- **No Shared File/Subfolder Concurrent Access**: Never let Antigravity and Codex read/write the **same file or the same subfolder** concurrently. Parallel work across **separate subfolders** of the same project is encouraged once boundaries are stated explicitly in the prompt.
- **Verify Target Path**: Always verify the exact absolute project directory path before calling `codex_start_thread`; if it differs from Antigravity's active workspace path, state the target path explicitly to the user first.
- **Codex Plugin Write Safety**: Codex inherits the user's `~/.codex` plugins and MCPs. For plugins bound to external accounts with irreversible write/send/delete actions (e.g., email, cloud resources), explicitly restrict the prompt to read-only or confirm with the user first before running under `approval_policy: "never"`.
- **Respect Pause State**: Always respect `paused: true` in `codex_companion_status`; never bypass it.
- **Review Before Reporting**: Always review Codex's changes or audit findings before presenting completion to the user.
- **Protect Long-Running Continuity**: For deep audits or multi-file implementations likely to exceed 2 minutes, invoke with `wait: false` and track via `schedule` + `codex_get_thread` to avoid MCP call timeouts. Clear host-side blockers (e.g., locked binaries) before delegating, keep isolated test boundaries away from live services, and step in cleanly for small wrap-up fixes if a long-context Codex thread stalls near completion.
