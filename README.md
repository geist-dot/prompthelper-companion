# PromptHelper Companion

PromptHelper Companion 让 Antigravity 把一项工作交给本机的 Codex，再把过程显示在桌面侧栏里。PromptHelper 管理提示词方案，`prompt-proxy.exe` 在 stdio 上代理无头 Codex 的 `app-server` 请求。Antigravity 通过 MCP 发起或续接任务，侧栏通过 Server-Sent Events（SSE）接收同一条线程的实时事件。

## 提示词、线程与权限

PromptHelper 和 Companion 共用一个数据目录，其中的 `profiles.json` 保存提示词方案。你可以在控制台或 MCP 中创建、读取、更新和删除自定义 Profile，然后按项目选用方案。已有线程可以继续多轮对话，也可以单独中断。

Python 标准库实现的 stdio MCP Server 提供 13 个工具，覆盖服务状态、项目发现与登记、Profile 管理、权限设置、线程启动与续接、线程查询与中断，以及请求捕获读取。插件 Skill 可以按任务选择方案与沙箱级别：只读审阅使用 `read-only`，项目内开发使用 `workspace-write`，确需跨目录或调用外部工具时可选 `danger-full-access`。最后一级允许完整文件访问。用户明确指定的权限优先。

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
| `tools/companion/` | Python 服务、stdio MCP、桌面侧栏静态页面、启动脚本与测试 |
| `tools/prompt-proxy/` | C# 代理、Windows 启动器源码和默认配置 |
| `packages/explorer-ui/` | PromptHelper 前端、提示词方案与新建对话适配层 |
| `resources/` | 语言资源、宿主接口约定与插件资源 |
| `scripts/` | 前端构建、Windows 打包与回归测试 |
| `plugins/codex-companion/` | Antigravity 插件清单、Skill、图标与 MCP 配置样例 |
| `docs/` | Companion 架构与接口速查卡 |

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

项目保留原有 [MIT 许可证](LICENSE)。
