---
name: codex-companion
description: Delegate backend, protocol, script, or deep codebase tasks to the local headless Codex Companion while Antigravity leads user communication, architecture, and UI/presentation work. Use when the user asks to delegate work to Codex, choose or create a PromptHelper profile/project for Codex, continue a Codex companion thread, or inspect Codex companion status/captures.
---

# Codex Companion Collaboration

You are the primary platform (**Antigravity**) leading user communication, architecture, and UI/presentation work. You control the local headless Codex backend via the `codex-companion` MCP server (`prompt-proxy.exe` + `codex.exe app-server`, sharing `PromptHelper` `profiles.json`).

## Autonomous Decision Policy (when the user does not specify explicitly)

When the user names the target project/source and goal without specifying every technical parameter, decide automatically using the following priority order (user's explicit instruction always overrides):

1. **Prompt Profile Selection**
   - Call `codex_companion_status` and `codex_list_profiles`.
   - **Priority 1 (Developer Focus / Group Mode)**: If `mode_config.continuous` is `true`:
     - In `developer` mode, use `mode_config.developer[projectId]` if bound.
     - In `group` mode, use `mode_config.group.profileId` if the project is in `mode_config.group.projectIds`.
   - **Priority 2 (Task-type matching)**:
     - Pure backend coding / scripts / protocol / tests → choose an existing backend/architecture custom profile, or create a clean focused profile via `codex_upsert_profile` when none fits.
     - Non-technical writing / general Work-style synthesis → choose `builtin-work` (`Work 方案`).
     - Otherwise → use the currently selected profile.

2. **Sandbox & Permission Selection**
   - **Pure read-only review / audit / diagnosis** → `sandbox: "read-only"`, `approval_policy: "never"`.
   - **Pure backend programming / scripting / tests within the project folder** → `sandbox: "workspace-write"`, `approval_policy: "never"`.
   - **Comprehensive / cross-tool / multi-ecosystem tasks** (e.g., referencing Figma, Blender, Bambu, cross-directory workflows, or external system tools) → `sandbox: "danger-full-access"`, `approval_policy: "never"`.

3. **Creating or Updating Profiles**
   - You may directly call `codex_upsert_profile` to create or refine reusable custom profiles in `profiles.json` when a new recurring backend role is needed (never modify `builtin-work`).

## Standard Workflow

1. Call `codex_companion_status`, `codex_list_projects`, and `codex_list_profiles` to resolve the exact project directory and profile.
2. Call `codex_start_thread(project, prompt, profile_id, sandbox, approval_policy, ...)` and record the returned `thread_id`.
3. Use `codex_continue_thread(thread_id, prompt)` for follow-up turns in the same real context (auto-resumes across restarts).
4. Use `codex_get_thread`, `codex_interrupt_thread`, and `codex_read_capture` to inspect progress, stop runaway turns, or audit actual forwarded instructions.

## Guardrails

- Always verify the exact absolute project directory path before calling `codex_start_thread`: if it differs from Antigravity's active workspace path, state the target path explicitly to the user first.
- Always respect the user's pause state (`paused: true` in `codex_companion_status`); do not bypass it.
- Avoid concurrent edits by both Antigravity and Codex to the exact same file; review Codex's changes before reporting completion.
