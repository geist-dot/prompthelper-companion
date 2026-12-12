# Codex Companion Plugin for Antigravity

将本地 `PromptHelper Companion`（无头 Codex `app-server` + `prompt-proxy.exe` + 共享提示词方案）接入 Antigravity。

## 包含内容
- **MCP Server (`codex-companion`)**：提供 `codex_companion_status`、`codex_list_projects`、`codex_register_project`、`codex_list_profiles`、`codex_upsert_profile`、`codex_delete_profile`、`codex_set_permissions`、`codex_list_capabilities`、`codex_align_start`、`codex_align_action`、`codex_start_thread`、`codex_continue_thread`、`codex_list_threads`、`codex_get_thread`、`codex_interrupt_thread`、`codex_read_capture` 共 16 个工具。
- **Skill (`codex-companion`)**：指导 Antigravity 按主/副分工向无头 Codex 委托任务，并在用户未显式指定时自动决策提示词方案与权限（项目审查结算 → 目标项目新建会话 + 内置 `builtin-audit`「审查结算方案」+ `read-only` + `never`；纯后端编程/脚本/测试 → `workspace-write`；涉及办公文档写作 → 内置 `builtin-work`「Work 方案」；涉及 Figma / Blender / 跨目录工具等综合任务 → `danger-full-access`）。

## 独立副手窗口
在本地打包目录中双击 `PromptHelperCompanion.exe` 即可打开贴屏右侧的无地址栏副手侧栏窗口：
- **主仪态屏（Windows 系统强调色）**：展示 Antigravity ⇄ Codex 实时协作状态动画、一键复制 Codex 已有项目路径、查看当前委托与最新回执。
- **开发者子视图（开发者紫 `#8E75F5`）**：点击顶栏「开发者」切入，保留完整的手动新建对话、方案编辑、连续工作模式（含开发者专注模式）与默认权限调节。

## 项目审查结算隔离规程
凡执行项目审查与交付结算，必须在目标项目下调用 `codex_start_thread` 开启独立新对话并绑定内置 `profile_id="builtin-audit"`（自动锁定 `sandbox="read-only"` 与 `approval_policy="never"`），严禁复用原施工线程自审；如需返工交回施工线程处理，返工完成后须再次新开审查对话复审。
