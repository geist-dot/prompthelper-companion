# Codex Companion Plugin for Antigravity

将本地 `PromptHelper Companion`（无头 Codex `app-server` + `prompt-proxy.exe` + 共享提示词方案）接入 Antigravity。

## 包含内容
- **MCP Server (`codex-companion`)**：提供 `codex_companion_status`、`codex_list_projects`、`codex_register_project`、`codex_list_profiles`、`codex_upsert_profile`、`codex_delete_profile`、`codex_set_permissions`、`codex_start_thread`、`codex_continue_thread`、`codex_list_threads`、`codex_get_thread`、`codex_interrupt_thread`、`codex_read_capture` 共 13 个工具。
- **Skill (`codex-companion`)**：指导 Antigravity 按主/副分工向无头 Codex 委托任务，并在用户未显式指定时自动决策提示词方案与权限（纯只读审阅 → `read-only`；纯后端编程/脚本/测试 → `workspace-write`；涉及 Figma / Blender / 跨目录工具等综合任务 → `danger-full-access`）。

## 独立副手窗口
在本地打包目录中双击 `PromptHelperCompanion.exe` 即可打开贴屏右侧的无地址栏副手侧栏窗口：
- **主仪态屏（Windows 系统强调色）**：展示 Antigravity ⇄ Codex 实时协作状态动画、一键复制 Codex 已有项目路径、查看当前委托与最新回执。
- **开发者子视图（开发者紫 `#8E75F5`）**：点击顶栏「开发者」切入，保留完整的手动新建对话、方案编辑、连续工作模式（含开发者专注模式）与默认权限调节。
