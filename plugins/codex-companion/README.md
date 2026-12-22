# Codex Companion Plugin for Antigravity

**日常使用 PromptHelper Companion 旧版。** 旧版已有桌面侧栏，通过本机 MCP、`prompt-proxy.exe` 与 Codex `app-server` 共享项目、方案和线程。Companion Next 是用 Rust 重做运行与调度的原生桌面应用，尚在调试、稳定性未确认，暂不投入使用。日常工作不探测、不切换到 Next。

## 包含内容
- **MCP Server (`codex-companion`)**：提供 `codex_companion_status`、`codex_list_projects`、`codex_register_project`、`codex_list_profiles`、`codex_upsert_profile`、`codex_delete_profile`、`codex_set_permissions`、`codex_list_capabilities`、`codex_align_start`、`codex_align_action`、`codex_start_thread`、`codex_continue_thread`、`codex_list_threads`、`codex_get_thread`、`codex_interrupt_thread`、`codex_read_capture` 共 16 个工具。
- [主控 Skill](skills/codex-companion/SKILL.md) 保留当前窗口直接处理简单工作和主持用户决策的能力。新委托按目标、项目、绑定与权限选路。文档写作方案 `builtin-work` 独立于 Workmode。外部工具先查实际能力，扩大权限需有明确授权。
- 安装时保留原插件、项目和配置。按需读取[双盲对齐](skills/codex-companion/references/blind-alignment.md)。[Rust 主控](skills/codex-companion/references/registered-rust.md)与[本机 Goal](skills/codex-companion/references/local-goal.md)文档仅供明确指定的新版调试。

## 独立副手窗口
在本地打包目录中双击 `PromptHelperCompanion.exe` 即可打开贴屏右侧的无地址栏副手侧栏窗口：
- **主仪态屏（Windows 系统强调色）**：展示 Antigravity ⇄ Codex 实时协作状态动画、一键复制 Codex 已有项目路径、查看当前委托与最新回执。
- **开发者子视图（开发者紫 `#8E75F5`）**：点击顶栏「开发者」切入，保留完整的手动新建对话、方案编辑、连续工作模式（含开发者专注模式）与默认权限调节。

## 项目审查结算隔离规程
原线程入口每轮项目验收均用 `codex_start_thread` 新开 `builtin-audit`，只读并设置 `approval_policy="never"`。返工完成后另开审查。对齐任务始终由 Antigravity 按原记录结算。Goal 的主核验收与顾问起步都不能充当独立审计。
