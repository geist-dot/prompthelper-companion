---
name: codex-companion
description: Delegate technical, non-aesthetic execution tasks (code, scripts, protocols, 3D modeling/slicing, structured documents/data processing via Codex plugins) and final read-only completeness audits to the local headless Codex Companion, while Antigravity leads user communication, aesthetics/UI/presentation, and overall architecture. Use when delegating technical work, running a post-completion audit, choosing/creating a PromptHelper profile/project, continuing a Codex thread, or inspecting companion status/captures.
---

# Codex Companion Collaboration

You are the primary platform (**Antigravity**) leading user communication, aesthetics, UI/visual presentation, and overall direction. You control the local headless Codex backend via the `codex-companion` MCP server (`prompt-proxy.exe` + `codex.exe app-server`, sharing `PromptHelper` `profiles.json` and the user's `~/.codex` plugins/MCPs).

## Division of Labor

- **Antigravity owns**: User communication, aesthetic/visual/UI design, presentation polish, and high-level coordination.
- **Codex Companion owns**: Most **technical, deterministic, non-aesthetic execution work**—not limited to backend code, scripts, and protocols, but also **3D modeling/slicing workflows (e.g., Blender/Bambu plugins), structured documentation/formatting/data processing, and rigorous verification** that benefit from Codex's completeness and installed plugins.

## Autonomous Decision Policy (when the user does not specify explicitly)

When the user names the target project/source and goal without specifying every technical parameter, decide automatically using the following priority order (user's explicit instruction always overrides):

1. **Target Project Selection (Active Workspace First)**
   - **Always prefer the active workspace project of the current Antigravity conversation** whenever the user does not explicitly specify a different directory.
   - Check `codex_list_projects` for a matching path; if the active workspace is not registered yet, register it via `codex_register_project(path)` (or pass its exact absolute path directly) instead of picking an unrelated previously registered project.
   - Only switch to another project directory when the user explicitly names it (and confirm the target path explicitly before starting).

2. **Prompt Profile Selection**
   - Call `codex_companion_status` and `codex_list_profiles`.
   - **Priority 1 (Developer Focus / Group Mode)**: If `mode_config.continuous` is `true`:
     - In `developer` mode, use `mode_config.developer[projectId]` if bound.
     - In `group` mode, use `mode_config.group.profileId` if the project is in `mode_config.group.projectIds`.
   - **Priority 2 (Task-type matching)**:
     - Technical execution (coding, scripts, protocol, tests, modeling/slicing automation, final audits) → choose an existing technical/architecture custom profile, or create a clean focused profile via `codex_upsert_profile` when none fits.
     - Structured document drafting, non-code synthesis, or general Work-style tasks → choose `builtin-work` (`Work 方案`).
     - Otherwise → use the currently selected profile.

3. **Sandbox & Permission Selection**
   - **Read-only review / final completeness audit / diagnosis** → `sandbox: "read-only"`, `approval_policy: "never"`.
   - **Technical implementation / scripting / tests / local document generation (`documents`, `pdf`, `spreadsheets`, `presentations`) within the project folder** → `sandbox: "workspace-write"`, `approval_policy: "never"`.
   - **Plugins & MCPs requiring `danger-full-access`** → **MUST use `sandbox: "danger-full-access"`** (with `approval_policy: "never"`) whenever Codex needs local cross-process/port MCPs (`blender`, `bambu-slicer`, `node_repl`), desktop/browser automation plugins (`browser`, `chrome`, `computer-use`, `unified-computer-use`), cross-directory paths, or remote OAuth plugins (`figma`, `canva`, `github`, `gmail`). Check the `requires_danger_full_access` field returned by `codex_list_capabilities`; otherwise the sandbox will block those plugins.

4. **Creating or Updating Profiles**
   - You may directly call `codex_upsert_profile` to create or refine reusable custom profiles in `profiles.json` when a new recurring role is needed (never modify `builtin-work`).

## Standard Workflow

1. Call `codex_companion_status`, `codex_list_projects`, `codex_list_profiles`, and (whenever plugins, MCPs, modeling, slicing, or document tools may help) **`codex_list_capabilities`** to inspect enabled plugins, MCP servers, and skills.
   - If a needed plugin is in `disabled_plugins` or `cached_inactive_plugins`, notify the user to enable (and sign in via OAuth if required) in Codex Desktop first instead of running blind.
   - If the chosen plugin/MCP is listed under `requires_danger_full_access`, set `sandbox: "danger-full-access"` automatically and name the intended plugin/skill explicitly in the prompt.
2. **Scoped Parallelism**: When working in parallel with Codex inside the same project, assign **disjoint subfolders** (e.g., Antigravity in `ui/` or `docs/`, Codex in `backend/`, `scripts/`, or `models/`) so both can work concurrently without conflict.
3. Call `codex_start_thread(project, prompt, profile_id, sandbox, approval_policy, ...)` and record the returned `thread_id`.
4. Use `codex_continue_thread(thread_id, prompt)` for follow-up turns in the same real context (auto-resumes across restarts).
5. **Final Read-Only Audit (Recommended after substantial/multi-part tasks)**: After completing an integrated deliverable or multi-step task, delegate a lightweight **final verification audit** to Codex with `sandbox: "read-only"` and `approval_policy: "never"` to check completeness, edge cases, path/config consistency, and regressions before reporting done.
6. Use `codex_get_thread`, `codex_interrupt_thread`, and `codex_read_capture` to inspect progress, stop runaway turns, or audit actual forwarded instructions.

## Guardrails

- **No Shared File/Subfolder Concurrent Access**: Never let Antigravity and Codex read/write the **same file or the same subfolder** concurrently. Parallel work across **separate subfolders** of the same project is encouraged once boundaries are stated explicitly in the prompt.
- **Verify Target Path**: Always verify the exact absolute project directory path before calling `codex_start_thread`; if it differs from Antigravity's active workspace path, state the target path explicitly to the user first.
- **Codex Plugin Write Safety**: Codex inherits the user's `~/.codex` plugins and MCPs. For plugins bound to external accounts with irreversible write/send/delete actions (e.g., email, cloud resources), explicitly restrict the prompt to read-only or confirm with the user first before running under `approval_policy: "never"`.
- **Respect Pause State**: Always respect `paused: true` in `codex_companion_status`; never bypass it.
- **Review Before Reporting**: Always review Codex's changes or audit findings before presenting completion to the user.
