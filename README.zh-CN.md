# PromptHelper Companion

[![CI](https://github.com/geist-dot/prompthelper-companion/actions/workflows/ci.yml/badge.svg)](https://github.com/geist-dot/prompthelper-companion/actions/workflows/ci.yml)
[![Platform: Linux | macOS | Windows](https://img.shields.io/badge/Platform-Linux%20%7C%20macOS%20%7C%20Windows-0078D6.svg)](#快速开始免编译全平台)
[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](LICENSE)
[![Python 3.10+](https://img.shields.io/badge/Python-3.10%2B-3776AB.svg)](https://www.python.org/)
[![MCP 16 Tools](https://img.shields.io/badge/MCP-16%20Tools-008052.svg)](plugins/codex-companion/README.md)

[English](README.md) | **简体中文**

PromptHelper Companion 是一套**面向日常使用者的轻量化多智能体协作与行为整形方案**——不仅把本地多端额度（Antigravity + Codex）和非本地 / 网页端 Agent（如 Gemini）打通，更通过**「主控按阶段选路 + 协议级指令注入 + 硬性权限沙箱 + 分层提示词资产库」**，让被控 Agent 经过一层行为整形后再贴合任务工作。

> **版本定位与开放理念**  
> 本仓库维护的是**轻量、高兼容、无需重型编译负担的开放版本**（核心副手仅依赖 Python 标准库，远程桥接器仅需 3 个轻量 Python 包）。  
> 当前版本**刻意没有把上层多智能体调度策略写死**——你可以在这里自由组合内置与自定义提示词、调整沙箱边界、构建自己的工作流；也欢迎拿走我们的提示词资产一起探索更高效的多智能体编排模式。

## 为什么要用一个 Agent 控制另一个 Agent？

市面上只做“A 给 B 发消息”的互联工具并不少，但实际使用中，**光连通远远不够**：

- **高主动性模型在讨论期极易失控**：例如像 GPT-6.3 Astra 这类行动力极强的模型，在非深度使用者面前常常“聊两句就开始动手”，每讨论一次就留下一堆做到一半的半成品，很难专注把方案想清楚再开工。
- **单一默认提示词无法兼顾所有阶段**：探索目标、双盲规划、从零开拓、疑难排错、独立审漏洞，本质上需要完全不同的思考方式和权限边界；普通用户很难每次都手动切提示词、切只读沙箱、另开干净线程做审计。
- **本框架的解法**：让你在主控端（例如 Antigravity）用自然语言描述目标与需求，由主控侧的 Skill 充当“分诊台”——**按当下阶段有取舍地挑选专业提示词方案，经由 `prompt-proxy` 在协议层注入指令，并叠加 `read-only` / `workspace-write` 物理沙箱与独立线程隔离**，把被控 Agent 精准塑造成当前最合适的角色。

## 你想解决什么问题？（场景导航）

| 使用场景 | 推荐入口 | 需要额外安装 | 适合谁 |
| --- | --- | --- | --- |
| **1. 先亲手验证「对话前协议注入」**（走真实 `prompt_proxy.py` 做 A/B 对照，无需配 MCP 或插件） | `tools/companion/try_injection.py` + [docs/profiles/](docs/profiles/README.md) | 零安装（仅需 Python 3.10+ 标准库；加 `--live` 调本机 Codex） | 想先用 3 秒看清协议帧变化、或用真机对照后再决定是否配置完整环境 |
| **2. 本地双端协作、共用两边额度**（一条命令完成体检、权限确认与通用 MCP 配置） | `tools/companion/setup.py` + `plugins/codex-companion/` | 零第三方 Python 依赖（仅需 Python 3.10+ 与本机 Codex） | 想立刻在本机把两边额度配合起来用的用户 |
| **3. 让非本地 / 网页端 Agent 用上本机副手**（Gemini 网页版 / Enterprise 经 OAuth 2.0 + PKCE 安全接入） | [tools/mcp-bridge/](tools/mcp-bridge/README.md) | 轻量 Python 虚拟环境 + Cloudflare Tunnel 或 Tailscale Funnel | 需要在网页端或跨设备调用本机项目与副手的用户 |

## 核心提示词资产库（开放可自由编排）

提示词方案是本项目最核心的资产之一，按**思维范式 → 基础隔离 → 专项角色**分为三层（完整索引与原文见 [docs/profiles/README.md](docs/profiles/README.md)）：

| 层级 | 方案 / 资产 | 默认权限 | 核心作用 |
| --- | --- | --- | --- |
| **思维范式层** | [`GOAL` 目标对话](docs/profiles/goal-dialogue.md) / [`GOAL` 协同执行](docs/profiles/goal-delegated.md) | 可按需配置 | 围绕*“不论经过怎样的路径，都应该实现什么？”*转变 AI 工作思路：用自然语言保住目的、避免过早锁死技术路线、严格区分探讨与执行授权 |
| **基础隔离层** | `builtin-work` / `builtin-audit` + `nontechnical` 开关 | 可写 / 强制只读新线程 | 将“自主施工”与“独立审漏洞结算”物理隔离，避免施工方自审；支持非技术新手低噪音模式 |
| **专项角色层** | [Astra 五套专业方案](docs/profiles/astra-professional-profiles.md)（`align` / `kickoff` / `rescue` / `experience` / `global-audit`） | 4 套只读 + 1 套可写 | 采用 `base: native + developer: replace`，按需将模型切换为双盲参谋（按住讨论期乱开工）、独立开拓、疑难攻坚、体验设计或全局体检 |

> `GOAL` 在整套体系中地位特殊：它不是特化某单一动作的工具提示词，而是一种希望贯穿整个工作主线的思路。如何将 `GOAL` 与多角色调度机制最高效地固定下来，目前仍没有唯一标准答案——因此本仓库将所有资产与装配入口完整开放，鼓励你按自身习惯自由安排，也欢迎提交 Issue 或 PR 共同演进。

## 演进目标与最新研发进展：实时施工监听与“在途审查顾问”

轻量公开版目前已经实现了“施工线程”与“事后独立审查线程”的隔离，但我们的进一步目标是**把审查提前到施工进行中**：

- **想解决的问题**：用一个独立的**审查顾问**对话，在施工对话持续输出 Token 流、公布计划、申请补丁的**同时**进行实时监视，赶在错误改动真正落地前给出复审意见或直接拦截越界补丁，并在最终写回前通过严格的交付门禁。
- **最新实证进展与公开源码**（详见 [演进目标与实测进展报告](docs/ROADMAP-NEXT-FORGE.md) · **独立 Rust 研发预览仓库**：[`geist-dot/next-forge`](https://github.com/geist-dot/next-forge)）：
  - **在途偏航拦截实证（`NEXT Forge 0.7 / 0.8`）**：在 200 对独立出题的偏航对照实测中，仅看完工终稿只能发现 **75/200** 处偏航；结合最新公开计划、路径约束与待审补丁预判，在**补丁执行前**即可拦下 **150/200**（零误报），叠加执行后行为证据达到 **200/200**，并验证了单事务“采纳复审 + 否决补丁 + 投递纠偏”与 10,000 次故障退出恢复。
  - **面向并行监视的低延迟底座（`NEXT Native`）**：为了不让状态读写拖慢施工与审查的并行配合，自研分区不可变页存储将 100 倍背景工程规模下的逻辑读取量缩减 **99.4%**（56.4 MB → 340 KB），单路准备 P50 从 997.9 ms 降至 **8.6 ms**，四路并发整批 P50 从 5,007.8 ms 降至 **87.8 ms**。
- **为什么暂未合入轻量主线**：高并发 32 路高压下的尾部实时延迟（P95 928 ms）仍在调优，且如何把 `GOAL`、施工者与实时审查顾问收敛成对普通用户零负担的固定 `workmode` 调度策略尚未最终定型。

---

## 工作机制：提示词、线程、双盲对齐与权限

PromptHelper 管理提示词方案，`prompt-proxy.exe` 在 stdio 上代理无头 Codex 的 `app-server` 请求。Antigravity 通过 MCP 发起或续接任务，侧栏通过 Server-Sent Events（SSE）接收同一条线程的实时事件。

PromptHelper 和 Companion 共用一个数据目录，其中的 `profiles.json` 保存提示词方案。你可以在控制台或 MCP 中创建、读取、更新和删除自定义 Profile，然后按项目选用方案。已有线程可以继续多轮对话，也可以单独中断。

Python 标准库实现的 stdio MCP Server 提供 **16 个工具**，覆盖服务状态、项目发现与登记、Profile 管理、权限设置、能力探测、双盲对齐（`codex_align_start` / `codex_align_action`）、线程启动与续接、线程查询与中断，以及请求捕获读取。插件 Skill 可以按任务选择方案与沙箱级别：只读审阅使用 `read-only`，项目内开发使用 `workspace-write`，确需跨目录或调用外部工具时可选 `danger-full-access`。最后一级允许完整文件访问。用户明确指定的权限优先。

## 桌面侧栏

**主展示面（Showcase Stage）** 采用 Endfield × Rhine Lab 风格的工业遥测设计。深色主题使用黑曜石网格，浅色主题使用雪花石膏网格。强调色跟随 Windows DWM，32 格信号条由实际事件驱动。原生启动器感知 Per-Monitor V2 DPI，窗口沿屏幕右缘在 320 DIPs 与 640 DIPs 之间平滑扩缩。点击 E-STOP 会暂停副手并尝试中断正在工作的线程。

**FLOW 与 PRTS 分镜** 把实时事件放回任务上下文。FLOW 用单段平滑 S 形三次贝塞尔曲线连接节点，子列分页并交错排列。三级铭牌区分信息层次，只读 Shell 命令会自动拆包，以 `◉RD` 标出读取动作。可以拖拽、缩放虚拟战术镜头，也可以点击 PRTS 分镜跟随对应节点。宽屏右下角的无边框悬浮实时流保留最新事件，便于一边回看一边跟进。

**开发者控制台（Developer Console）** 保留经典紫色界面。需要手动新建对话、编辑方案、调整默认权限或检查委托结果时，可以从展示面切入。

## 为什么保留本地 work 来源

整理本地 Codex 客户端和代理协议时，我们在新建对话的来源选项里看到了一个本地 `work` 来源。选择它时，PromptHelper 会在新建请求里使用 `serviceName: "codex_work_desktop"`。

我们目前还没有找到客户端里能真正触发相应功能的本地入口，也不清楚它是官方预留的内部能力，还是以后可能会加入的特性。我们觉得这个来源将来可能有用，所以把它完整保留在配置和新建对话流程里。目前能验证的是来源字段如何保存和传递，选中之后能否开启独立的 Work 功能仍待确认。

## 目录

| 路径 | 内容 |
| --- | --- |
| `tools/companion/` | Python 服务、跨平台 `prompt_proxy.py`、独立注入对照脚本 `try_injection.py` 与引导脚本 `setup.py`、stdio MCP（16 工具）、桌面侧栏静态页面、可选托盘宿主与测试 |
| `tools/mcp-bridge/` | 面向非本地 / 网页端 Agent（如 Gemini）的远程 HTTP MCP 桥接器（OAuth 2.0 + PKCE + 隧道指引 + 测试） |
| `tools/prompt-proxy/` | C# 代理、Windows 启动器源码和默认配置 |
| `packages/explorer-ui/` | PromptHelper 前端、提示词方案与新建对话适配层 |
| `resources/` | 语言资源、宿主接口约定与插件资源 |
| `scripts/` | 前端构建、Windows 打包与回归测试 |
| `plugins/codex-companion/` | Antigravity 插件清单、Skill、双盲对齐指引、图标与 MCP 配置样例 |
| `docs/` | Companion 架构速查卡、核心提示词资产库（`GOAL` / `Astra`）与下一代实时监听/审查顾问研发进展 |

## 快速开始（免编译全平台 · 5 分钟上手）

**Linux、macOS 与 Windows 均开箱即用**，只需 **Python 3.10+**，无需编译 C#、PowerShell 或手动拼接 JSON 绝对路径（默认直接走纯 Python 标准库代理 `tools/companion/prompt_proxy.py`）。真实模型对话需要本机 `PATH` 中有已登录的 `codex`（或通过 `PROMPT_HELPER_REAL_CODEX` 指定路径）。

```bash
# 1. 先验证「对话前协议注入」：零额度 3 秒跑通真实 prompt_proxy.py 的 A/B 协议帧对照
python3 -B tools/companion/try_injection.py
#    本机已登录 Codex 时，可加 --live 在隔离临时目录跑真机行为对照：
#    python3 -B tools/companion/try_injection.py --live --profile goal-dialogue
#    python3 -B tools/companion/try_injection.py --live --profile audit

# 2. 一条命令完成环境体检、用户确认权限、初始化 .local/data，并输出填好绝对路径的通用 MCP JSON
python3 -B tools/companion/setup.py --check   # 纯只读预览，不写入任何文件
python3 -B tools/companion/setup.py           # 确认后初始化并打印通用 mcpServers 配置
```

完成初始化后即可启动 Web 遥测控制台或运行完整测试：

```bash
python3 -B tools/companion/companion.py --data-root .local/data serve --port 18765
# 启动后在浏览器打开 http://127.0.0.1:18765/

python3 -B -m unittest discover -s tools/companion/tests -p 'test_*.py'
```

> Windows 终端将 `python3` 替换为 `python` 即可。完整版本迭代记录见 [CHANGELOG.md](CHANGELOG.md)。

<details>
<summary>可选：Windows 原生桌面贴边侧栏与 C# 代理编译</summary>

如果你在 Windows 上希望启用无边框 DWM 贴边窗口、系统托盘或 C# 版 `prompt-proxy.exe`：

```powershell
$local = New-Item -ItemType Directory -Force .local
$data = New-Item -ItemType Directory -Force (Join-Path $local 'data')
$env:PROMPT_HELPER_DATA_ROOT = $data.FullName
$env:PROMPT_HELPER_PROXY_EXE = Join-Path $local 'prompt-proxy.exe'
$csc = Join-Path $env:WINDIR 'Microsoft.NET\Framework64\v4.0.30319\csc.exe'
& $csc /nologo /codepage:65001 /target:exe /r:System.Web.Extensions.dll "/out:$env:PROMPT_HELPER_PROXY_EXE" (Resolve-Path tools/prompt-proxy/PromptProxy.cs).Path
if ($LASTEXITCODE) { throw '代理编译失败' }
Copy-Item packages/explorer-ui/src/features/prompt-profiles/native-blocks.json $data
.\tools\companion\Start-Companion.ps1 -DataRoot $env:PROMPT_HELPER_DATA_ROOT
```

</details>

要构建带原生 DPI 窗口的完整桌面包，还需要 Node.js 20.19+ 和与 `packages/explorer-ui/package.json` 版本一致的 Code-Codex 核心。在仓库根目录运行：

```powershell
npm install --prefix packages/explorer-ui
$env:PROMPT_BUILD_DEPS = (Resolve-Path packages/explorer-ui/node_modules).Path
node scripts/build-prompt-only.mjs
.\scripts\package-prompt-helper.ps1 -Destination .local\desktop
```

打包脚本默认查找本机安装的核心，也接受 `-CoreRoot` 指向匹配的便携核心。打包后用 `PromptHelper.exe` 启动提示词代理界面，用 `PromptHelperCompanion.exe` 打开遥测窗口。若希望两个界面共享方案，请让插件指向该桌面包的 `data` 目录。

## 连接本地主控（Antigravity / Claude Code / Cursor 等通用 MCP 客户端）

运行 `python3 -B tools/companion/setup.py` 会自动生成一份**已填好本机真实绝对路径**的标准 `mcpServers` JSON（直接适配 Antigravity、Claude Code、Cursor、Windsurf 或任意 stdio MCP 客户端）。

若使用 **Antigravity**：在交互确认时选择同步插件，或显式传入 `--install-antigravity-plugin`，脚本才会将 `plugins/codex-companion` 和生成的 `mcp_config.json` 写入 `~/.gemini/config/plugins/codex-companion`（默认绝不未经确认改动用户主目录）。重新加载插件后，调用 `codex_companion_status`、`codex_list_projects` 与 `codex_list_profiles` 验证连接。完整工具清单见[插件说明](plugins/codex-companion/README.md)。

## 连接非本地 / 网页端 Agent（`tools/mcp-bridge`）

如果你希望在 **Gemini 网页版（Connected Apps）** 或 **Gemini Enterprise** 等非本地 Agent 中也能安全调用这套本机副手与已授权项目，可以使用仓库内置的远程桥接模块 [tools/mcp-bridge/](tools/mcp-bridge/README.md)：

1. 进入 `tools/mcp-bridge/`，复制 `.env.example` 为 `.env`（默认 `MCP_STDIO_CWD=../companion` 已直接指向本仓库副手），填入随机生成的 `OAUTH_CLIENT_SECRET`、`APPROVE_PASSWORD` 与你的公网 HTTPS 入口 `PUBLIC_BASE_URL`。
2. 在 Windows 上可直接双击 `tools/mcp-bridge/Start-Bridge.cmd`（首次运行自动创建虚拟环境并安装 `requirements.txt`）；或按 [桥接器完整配置指南](tools/mcp-bridge/README.md) 配合 Cloudflare Named Tunnel / Tailscale Funnel 发布 HTTPS 端点。
3. 在非本地客户端侧配置 OAuth 2.0 + PKCE（S256）连接器并导入 `tools/mcp-bridge/skills/codex-companion-web-substitute/SKILL.md`，即可在浏览器授权确认后按项目边界调用本机副手。

> **安全边界提示**：桥接器核心的 OAuth 2.0 + PKCE 与操作编号幂等防重放支持 Linux / macOS / Windows 全平台（仅可选的 `MCP_READ_ROOTS` 句柄级直读模块限 Windows）。默认仅监听 `127.0.0.1:8000`；请勿将个人 `.env`、`oauth.sqlite3`、`cloudflared.yml` 或本机日志提交到公开仓库。

项目保留原有 [MIT 许可证](LICENSE)。
