# PromptHelper Companion

PromptHelper Companion 是一套**面向日常使用者的轻量化多智能体协作一站式方案**——无需重型编译负担，让你在本机把两边的订阅额度（Antigravity + Codex）协同用起来，同时提供安全桥接器让**非本地 / 网页端 Agent**（如 Gemini 网页端与 Gemini Enterprise）也能按权限接入你的本机工作流。

> **版本定位**：本仓库维护的是**轻量、高兼容、易上手的稳定路线**（核心副手仅依赖 Python 标准库，远程桥接器仅需 3 个轻量 Python 包），方便普通用户以最低门槛直接跑通完整协作链路。

## 你想解决什么问题？（场景导航）

| 使用场景 | 推荐入口 | 需要额外安装 | 适合谁 |
| --- | --- | --- | --- |
| **1. 本地双端协作、共用两边额度**（Antigravity 调本机 Codex + 实时遥测侧栏） | `tools/companion/` + `plugins/codex-companion/` | 零第三方 Python 依赖（仅需 Python 3.10+ 与本机 Codex） | 想立刻在本机把两边额度配合起来用的用户 |
| **2. 让非本地 / 网页端 Agent 用上本机副手**（Gemini 网页版 / Enterprise 经 OAuth 2.0 + PKCE 安全接入） | [tools/mcp-bridge/](tools/mcp-bridge/README.md) | 轻量 Python 虚拟环境 + Cloudflare Tunnel 或 Tailscale Funnel | 需要在网页端或跨设备调用本机项目与副手的用户 |
| **3. 大任务双盲对齐与现成专业方案**（独立出方案、防锚定、按角色切换提示词） | [双盲对齐指南](plugins/codex-companion/skills/codex-companion/references/blind-alignment.md) · [Astra 方案库](docs/profiles/) | 随主副手内置，开箱即用 | 希望减少 AI 跑偏、用现成方案做架构/审查/写作的用户 |

---

## 核心能力：提示词、线程、双盲对齐与权限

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
| `tools/companion/` | Python 服务、stdio MCP（16 工具）、桌面侧栏静态页面、可选托盘宿主、启动脚本与测试 |
| `tools/mcp-bridge/` | 面向非本地 / 网页端 Agent（如 Gemini）的远程 HTTP MCP 桥接器（OAuth 2.0 + PKCE + 隧道指引 + 测试） |
| `tools/prompt-proxy/` | C# 代理、Windows 启动器源码和默认配置 |
| `packages/explorer-ui/` | PromptHelper 前端、提示词方案与新建对话适配层 |
| `resources/` | 语言资源、宿主接口约定与插件资源 |
| `scripts/` | 前端构建、Windows 打包与回归测试 |
| `plugins/codex-companion/` | Antigravity 插件清单、Skill、双盲对齐指引、图标与 MCP 配置样例 |
| `docs/` | Companion 架构、接口速查卡与内置专业 Prompt 方案 |

## 快速开始（Windows PowerShell）

在仓库根目录运行以下命令。需要 Python 3.10+ 和 64 位 .NET Framework C# 编译器。真实对话还需要本机可用且已完成登录的 Codex。下面的步骤把代理和共享数据放在当前仓库的 `.local` 中，适合新建独立实例。

```powershell
$local = New-Item -ItemType Directory -Force .local
$data = New-Item -ItemType Directory -Force (Join-Path $local 'data')
$env:PROMPT_HELPER_DATA_ROOT = $data.FullName
$env:PROMPT_HELPER_PROXY_EXE = Join-Path $local 'prompt-proxy.exe'
$csc = Join-Path $env:WINDIR 'Microsoft.NET\Framework64\v4.0.30319\csc.exe'
& $csc /nologo /codepage:65001 /target:exe /r:System.Web.Extensions.dll "/out:$env:PROMPT_HELPER_PROXY_EXE" (Resolve-Path tools/prompt-proxy/PromptProxy.cs).Path
if ($LASTEXITCODE) { throw '代理编译失败' }
Copy-Item packages/explorer-ui/src/features/prompt-profiles/native-blocks.json $data
python -B tools/companion/health_check.py
python -B -m unittest discover -s tools/companion/tests -p 'test_*.py'
```

测试使用临时目录和模拟的 app-server。要运行真实服务，在同一个 PowerShell 窗口中将下方路径换成本机的 Codex 可执行文件，再启动侧栏。

```powershell
$env:PROMPT_HELPER_REAL_CODEX = 'C:\path\to\codex.exe'
.\tools\companion\Start-Companion.ps1 -DataRoot $env:PROMPT_HELPER_DATA_ROOT
```

要构建带原生 DPI 窗口的完整桌面包，还需要 Node.js 20.19+ 和与 `packages/explorer-ui/package.json` 版本一致的 Code-Codex 核心。在仓库根目录运行：

```powershell
npm install --prefix packages/explorer-ui
$env:PROMPT_BUILD_DEPS = (Resolve-Path packages/explorer-ui/node_modules).Path
node scripts/build-prompt-only.mjs
.\scripts\package-prompt-helper.ps1 -Destination .local\desktop
```

打包脚本默认查找本机安装的核心，也接受 `-CoreRoot` 指向匹配的便携核心。打包后用 `PromptHelper.exe` 启动提示词代理界面，用 `PromptHelperCompanion.exe` 打开遥测窗口。若希望两个界面共享方案，请让插件指向该桌面包的 `data` 目录。

## 连接 Antigravity

1. 将 `plugins/codex-companion` 复制到 Antigravity 的插件目录（Windows 默认位于 `$env:USERPROFILE\.gemini\config\plugins` 下）。
2. 在安装好的插件目录中将 `mcp_config.json.example` 复制为 `mcp_config.json`。依次将 `<PYTHON_EXECUTABLE>`、`<PATH_TO_COMPANION_MCP_PY>`、`<PATH_TO_SHARED_DATA>` 替换为 Python、这个版本的 `companion_mcp.py` 和共享数据目录的绝对路径。JSON 路径可使用正斜杠。
3. 如果代理放在数据目录的父目录，服务会自动找到它。自定义布局可在样例的 `env` 中设置 `PROMPT_HELPER_PROXY_EXE` 和 `PROMPT_HELPER_REAL_CODEX`。从桌面启动的 Antigravity 需要在自己的进程环境或此配置中获得这些值。
4. 重新加载插件，调用 `codex_companion_status` 检查连接，再用 `codex_list_projects` 和 `codex_list_profiles` 核对工作目录与可用方案。完整工具清单见[插件说明](plugins/codex-companion/README.md)。

## 连接非本地 / 网页端 Agent（`tools/mcp-bridge`）

如果你希望在 **Gemini 网页版（Connected Apps）** 或 **Gemini Enterprise** 等非本地 Agent 中也能安全调用这套本机副手与已授权项目，可以使用仓库内置的远程桥接模块 [tools/mcp-bridge/](tools/mcp-bridge/README.md)：

1. 进入 `tools/mcp-bridge/`，复制 `.env.example` 为 `.env`（默认 `MCP_STDIO_CWD=../companion` 已直接指向本仓库副手），填入随机生成的 `OAUTH_CLIENT_SECRET`、`APPROVE_PASSWORD` 与你的公网 HTTPS 入口 `PUBLIC_BASE_URL`。
2. 在 Windows 上可直接双击 `tools/mcp-bridge/Start-Bridge.cmd`（首次运行自动创建虚拟环境并安装 `requirements.txt`）；或按 [桥接器完整配置指南](tools/mcp-bridge/README.md) 配合 Cloudflare Named Tunnel / Tailscale Funnel 发布 HTTPS 端点。
3. 在非本地客户端侧配置 OAuth 2.0 + PKCE（S256）连接器并导入 `tools/mcp-bridge/skills/codex-companion-web-substitute/SKILL.md`，即可在浏览器授权确认后按项目边界调用本机副手。

> **安全边界提示**：桥接器默认仅监听 `127.0.0.1:8000` 并强制 OAuth 2.0 + PKCE 鉴权与操作编号幂等防重放；请勿将个人 `.env`、`oauth.sqlite3`、`cloudflared.yml` 或本机日志提交到公开仓库。

项目保留原有 [MIT 许可证](LICENSE)。
