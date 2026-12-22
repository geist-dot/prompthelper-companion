# Companion MCP → Gemini Enterprise

桥接器默认监听 `127.0.0.1:8000`，本机已为 Tailscale Funnel 配置 `127.0.0.1:8009`。它默认启动一个 stdio 子进程，逐次转发 `tools/list` 和 `tools/call`，保留工具 schema、分页游标、调用结果和错误字段。`companion_mcp.py` 沿用原来的启动方式。

## Gemini 主控指引

**日常只用旧版 PromptHelper Companion。** 原有 HTTP 桥、项目文件工具和 Codex 线程继续使用。Rust 重做的原生桌面版 Companion Next 尚在调试，稳定性未确认，暂不接管日常任务。不要为日常使用开启第二进程。

[Skill 源文件](skills/codex-companion-web-substitute/SKILL.md) 末尾保留调试附录。更新后在工作区根目录运行 `python -B -X utf8 companion-rust/controller_skills.py`，生成不含该附录的[日常上传包](../outputs/Gemini-MCP/codex-companion-web-substitute.zip)和[可粘贴正文](../outputs/Gemini-MCP/Gemini完整指令.txt)。可继续使用已部署的旧版指引。若更新，先备份，再选一种方式，避免同时加载。详见[安装和验证](../companion-rust/docs/controller-skills.md)。

## 按需接入 Companion Rust

**仅供明确指定的新版调试。** 以下步骤不用于正式项目。登记或测试成功不会改变日常默认版本。

用户仍在 Gemini 原对话窗口工作，Gemini 通过桥接器调用副手。原 `MCP_STDIO_COMMAND` 继续处理 `codex_*` 和本机项目登记。要在同一个 Gemini 连接中使用已登记的 Rust 副手，请先在本机为 Gemini 绑定一个受信任的项目，核对该路径与原 Companion 项目目录一致。需要写入时还需在本机单独授权。然后把以下两项写入桥接器配置并重启桥接器。可用进程环境变量 `COMPANION_RUST_EXE` 覆盖同名配置。路径需替换为本机 Rust 程序的绝对路径。

```dotenv
MCP_GEMINI_READS=true
COMPANION_RUST_EXE=C:/Companion/companion-next.exe
```

启用后桥接器另起 `companion-next.exe --controller-mcp gemini --registered`。第二进程的目录需是原项目主目录或登记的附加根目录，且只匹配一个项目。若设置了 `MCP_READ_ROOTS`，同一目录还必须在该名单内。每次发现工具、读取、派发、查询、变更以及回放历史回执前均会向原 Companion 检查项目登记、暂停和应急接管状态。预检失败不会向 Gemini 返回 Rust 工具清单或转发请求。暂停期间如需紧急干预，请在本机处置。仅凭暂停无法证明已启动的作业停止。

独立调试时使用带附录的 [Gemini 测试指引](skills/codex-companion-web-substitute/SKILL.md) 并在测试连接器刷新工具清单。保留日常连接与旧版指引。更新桥接器不会自动改写已部署的网页指引。

1. 按实际工具清单选择。新任务在首次提交前可以使用原有线程入口。已有线程仍用原入口。准备使用 Rust 时先读 `companion_context`，核对 `channel=gemini-rust-v1`、角色、项目、路径和 tools。仅暴露已知工具、已允许参数与当前授权的交集。缺少 `companion_job` 时不提供新派发。桥接器不开放修改绑定或获取账号明细的工具。诊断写入模式不挂载 Rust。
2. 从 `companion_context` 或 `companion_job` 结果顶层取 `next_operation_id`。启用 `MCP_GEMINI_ADMISSION` 时须遵守签发和过期限制。关闭时 Rust 读取也返回可直接复制的唯一编号，保留原有客户端自行生成编号的兼容性。以 `companion_delegate` 提交 task 和 operation_id，默认只读。仅本机和本轮均已授权时传 `write=true`。独立审查用 `companion_review`。按实际工具清单和 route 枚举选择 `companion_engineer`。接单后结束本轮，用户要求时用 `companion_job` 加原编号查询一次。回访用新号，原号填入 `previous_id`。
3. `companion_cancel` 和 `companion_accept` 需要两个号码。`target_operation_id` 是原作业号，`operation_id` 是这次变更的新编号。需要验收时同时传入文件摘要与检查证据。超时、断线、回执错号或状态不可确认时，保留原号，按目标作业号只读核查一次。不得换入口或换号重派。预检拒绝或授权变化时，从本机核实原任务。
4. 移除 `COMPANION_RUST_EXE` 并重启即可取消接入。可选程序缺失或断开时，原工具仍可独立使用。两条通道共享原先的 Gemini 授权边界。若旧版和 Rust 同时处理同一目录，请避免并发编辑同一文件。

撤销本机授权后，后续请求会被拒绝。更换项目或重新授权后请重启桥接器并刷新工具。即使重新绑定同一路径，旧任务编号也不能调出原授权下的回执。桥接器在本机用授权版本校验请求是否重复，不向 Gemini 发送授权版本或内部作用域。

从桥接器目录运行 `.\.venv\Scripts\python.exe -B -m unittest test_rust_companion`，使用模拟上游和临时任务台账验证网页指引、路由与拒绝条件。用 `.\.venv\Scripts\python.exe -B probe_rust_controller.py --exe <Rust程序绝对路径>` 进一步验证真实 stdio、授权轮换和独立审查。该测试在临时空目录用本地模拟模型取得写入许可、核对未变更的目录摘要并回放验收回执，不修改已有配置，不向线上账号派发任务。

## 在 Windows 本机启动

可双击 `Start-Bridge.cmd`。如果目录里还没有 `.env`，脚本会创建并打开它，填写保存后再次双击。存在 `cloudflared.yml` 时，入口还会启动命名隧道。`cloudflared.exe` 可以放在桥接目录，或通过 PATH 提供。按 Ctrl+C 停止。手动启动命令如下。

在工作区根目录运行以下 PowerShell 命令。使用 Python 3.11 或更新版本。

```powershell
Set-Location .\mcp-bridge
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
if (!(Test-Path .env)) { Copy-Item .env.example .env }
```

在 `.env` 中设置以下参数。

- `MCP_STDIO_CWD` 指向 Companion 的工作目录。示例指向当前工作区已有的一份 Companion。可填写绝对路径，或填写相对于 `.env` 的路径。
- `MCP_STDIO_COMMAND` 是可执行文件和参数，直接启动进程。含空格的路径用引号包住，Windows 路径使用正斜杠，例如 `"C:/Program Files/Python312/python.exe" -u companion_mcp.py`。
- `PUBLIC_BASE_URL` 填公网 HTTPS origin，如 `https://mcp.example.com`。本机自测时填 `http://127.0.0.1:8000`。
- `MCP_LISTEN_PORT` 默认是 `8000`。如果已经配置隧道，填它转发到的本地端口。
- `OAUTH_CLIENT_SECRET` 和 `APPROVE_PASSWORD` 分别设置为独立的随机值。运行两次 `python -c "import secrets; print(secrets.token_urlsafe(32))"` 可生成。
- `OAUTH_REDIRECT_URI` 使用 Gemini 的 `https://vertexaisearch.cloud.google.com/oauth-redirect`。本地 OAuth 测试客户端可以改用自己的 loopback 回调地址。
- 个人版 Gemini 的 Connected Apps 使用 Google 分配的回调地址，需要把 Gemini 发来的完整 `redirect_uri` 填入 `OAUTH_REDIRECT_URI`。网页端需要跨域访问时，在 `MCP_ALLOWED_ORIGINS` 填入 `https://gemini.google.com` 等明确允许的站点，多个值用空格分隔。 [个人版 Gemini OAuth](https://developers.google.com/connected-apps/mcp/oauth)

```powershell
.\.venv\Scripts\python.exe bridge.py
```

第二个终端可检查发现端点和 Bearer 鉴权挑战。

```powershell
curl.exe -i http://127.0.0.1:8000/mcp
curl.exe http://127.0.0.1:8000/.well-known/oauth-protected-resource/mcp
curl.exe http://127.0.0.1:8000/.well-known/oauth-authorization-server
```

第一条预期返回 `401`，并带有 `WWW-Authenticate` 和 `resource_metadata`。根路径的 `/.well-known/oauth-protected-resource` 也会返回相同元数据。

## 用 cloudflared 公布 HTTPS 入口

在 Cloudflare 管理的域名上配置 **命名隧道**。以下命令用于初次创建隧道。

```powershell
cloudflared tunnel login
cloudflared tunnel create companion-mcp
cloudflared tunnel route dns companion-mcp mcp.example.com
```

在桥接目录创建 `cloudflared.yml`，填入创建命令打印的 UUID 与凭据文件路径。域名应与 `PUBLIC_BASE_URL` 一致。

```yaml
tunnel: <TUNNEL-UUID>
credentials-file: C:/Users/<Windows 用户>/.cloudflared/<TUNNEL-UUID>.json
ingress:
  - hostname: mcp.example.com
    service: http://127.0.0.1:8000
  - service: http_status:404
```

桥接器运行后，在另一终端启动并检查隧道。

```powershell
cloudflared tunnel --config .\cloudflared.yml run companion-mcp
curl.exe -i https://mcp.example.com/mcp
```

公网探测应收到桥接器的 `401`，其中元数据 URL 指向相同的 HTTPS 域名。命名隧道用于保留 SSE 长调用模式。若只做短请求测试，可运行 `cloudflared tunnel --url http://127.0.0.1:8000`，把生成的 HTTPS origin 写回 `.env`，并设 `MCP_HTTP_RESPONSE_MODE=json` 后启动桥接器。Quick Tunnel 不支持 SSE，随机域名在重启后会变。 [Cloudflare 命名隧道](https://developers.cloudflare.com/tunnel/features/locally-managed-tunnels/create-local-tunnel/) · [Quick Tunnel 限制](https://developers.cloudflare.com/tunnel/get-started/quick-tunnels/)

## Gemini Enterprise Custom MCP Connector

选择 **OAuth 2.0**，填入以下值并启用 **PKCE**。

| 设置 | 值 |
| --- | --- |
| MCP Server URL | `https://mcp.example.com/mcp` |
| Authorization URL | `https://mcp.example.com/authorize` |
| Token URL | `https://mcp.example.com/token` |
| Client ID | `.env` 的 `OAUTH_CLIENT_ID` |
| Client secret | `.env` 的 `OAUTH_CLIENT_SECRET` |
| Scopes | `mcp offline_access` |
| Client credentials | 默认 HTTP Basic 可用，也接受请求体 |
| PKCE | 开启，桥接器要求 S256 |

在 Gemini 发起授权后，浏览器会打开桥接器的密码确认页。输入 `APPROVE_PASSWORD`，浏览器会返回 Gemini。若控制台要求选择工具，在连接器创建后启用相应的 tools/actions。回调地址由 Gemini 提供，填在桥接器的 `OAUTH_REDIRECT_URI`。 [Gemini Enterprise 官方配置](https://docs.cloud.google.com/gemini/enterprise/docs/connectors/custom-mcp-server/set-up-custom-mcp-server)

## 用 Tailscale Funnel 提供公网 HTTPS

本机已经把 Funnel 转发端口和公网域名写入 `.env`。当前用户的 Windows 启动文件夹中有 `Codex Companion MCP Bridge.lnk`，登录后通过虚拟环境的 `pythonw.exe` 运行 `Start-Bridge.pyw`，后台日志追加到 `bridge.login.log`。按 Win+R 输入 `shell:startup` 可查看快捷方式，删除该快捷方式即可取消登录启动。移动桥接目录后需更新快捷方式的目标、参数和起始目录。

手动启动仍可双击 `Start-Bridge.cmd`。两个入口都由 `bridge.py` 独占监听端口并校验已有服务的 OAuth 元数据。匹配时新进程退出，其他服务占用端口时报告冲突，不终止占用者。Tailscale 登录并在线时会恢复已有的后台 Funnel 配置。Gemini 账号中的连接会保留，工具调用需要这台设备在线。

在 Tailscale 管理台启用 HTTPS Certificates 并批准 Funnel 后，可用设备的 `*.ts.net` 域名替代上表的 `mcp.example.com`。若本机 `8000` 上已有桥接实例，可用下面的命令在 `8001` 启动单独的 HTTPS 上游。两个实例都监听回环地址。

```powershell
$funnelHost = ((tailscale status --json | ConvertFrom-Json).Self.DNSName).TrimEnd('.')
.\.venv\Scripts\python.exe bridge.py --port 8001 --public-base-url "https://$funnelHost"
```

在另一个终端配置 Funnel。下面的命令会把 HTTPS 443 转发到本机 `8001`。若设备的 443 已有 Serve 或 Funnel 配置，先检查现有路由。

```powershell
tailscale funnel status
tailscale funnel --bg --https=443 http://127.0.0.1:8001
```

Gemini 使用 `https://<设备域名>/mcp`。Tailscale 的后台转发和 Python 桥接进程各自启动，电脑重启后需登录配置了快捷方式的 Windows 账户。 [Tailscale Funnel](https://tailscale.com/docs/features/tailscale-funnel) · [CLI 命令](https://tailscale.com/docs/reference/tailscale-cli/funnel)

## 运行行为

### Gemini HTTP 专用查询

本机桥接器通过 `MCP_GEMINI_READS=true` 启用下列行为。其他部署默认关闭。开关作用于该 HTTP 实例的全部客户端，Antigravity 直接连接的 stdio Server 不经过此处。关闭开关并重启即可恢复原查询格式。计时功能独立于此开关，字段见 [PERFORMANCE.md](PERFORMANCE.md)。

- `codex_list_threads` 和 `codex_get_thread` 默认返回摘要。详情保留前 2000 字符的回复及截断标记。设置布尔参数 `full=true` 返回原始工具结果。摘要仅减少跨网传输，上游 stdio 仍返回全部原始字段。
- `codex_companion_status(include_projects=true)` 在一次 HTTP 工具调用中先取状态，状态允许时再读项目清单。暂停或回退时返回 `preflight_ready=false`。遇到错误或缺少字段须停止派发。此查询只读，不自动派发，不改变项目注册或文件白名单。省略参数仍仅取状态。

开启 `MCP_BACKGROUND_TASKS=true` 后，桥接器负责异步派发，工具参数里省略 `wait` 和 `timeout`。新建和续跑会在副手确认接单后返回 `thread_id` 和 `turn_id`。收到接单回执时汇报并结束本轮，等用户要求时再用 `codex_get_thread` 查一次进度或结果。如果派发请求在拿到回执前断开，先查一次任务列表；连接断开时后台可能已经接单。

### 操作编号与回执

启用 `MCP_GEMINI_ADMISSION=true` 时必须同时启用 Gemini 读取、派发和持久去重。所有变更工具必须传入普通只读结果顶层的 `next_operation_id` 作为 `operation_id`。没有可用编号时查一次 `codex_companion_status`。签发后 120 秒有效，未用编号在重启时失效，最多缓存 4096 个。任务书也持久去重。已登记操作仍可用原参数取回回执。

新建按项目、续跑按线程比较编号签发顺序。新编号通过预检后，旧编号若尚未转发则返回 `OPERATION_SUPERSEDED`。过期或未知编号返回 `OPERATION_EXPIRED`。同目标独立任务等接单后再发下一项。网页超时不代表撤销已转发操作，先查证，不自动重发。

从 ASGI 请求开始，整份 MCP 正文共用 20 秒，超时返回 HTTP 408 BODY_TIMEOUT 并关闭连接。日志区分首块、前八块大小及到达时间、总块数、块间最大间隔、末尾等待和 JSON 解析时间。接收不完整时可能没有操作编号，按 HTTP 请求标识查证。

关闭上述开关时，写任务书、新建任务和续跑支持可选的 `operation_id`，格式为 `op-` 加 32 位小写十六进制字符。Gemini 应在发起操作前生成编号，调用时传入，按工具原始回执汇报结果。回执不可见时，保留原编号并将状态标为未确认，查证前停止提交。旧客户端可以省略编号，由桥接器在收到调用后生成；未传入编号的调用没有幂等保护。

新建和续跑使用传入的编号进行持久去重。桥接器先在同目录的 `task-operations.sqlite3` 提交登记，再调用副手。相同编号和参数的重复请求会返回已存回执，或用 `TASK_SUBMISSION_PENDING` 表示正在处理。如果桥接器中断时尚未保存回执，则返回 `TASK_ACCEPTANCE_UNKNOWN`，需要查副手线程列表。同一编号提交不同任务或参数会返回 `OPERATION_ID_CONFLICT`。旧日志中的编号不会自动写入新库，已有任务应继续用线程 ID 查询。关闭上述开关时写任务书仍使用文件版本检查，操作编号仅用于追踪。

桥接日志按编号记录收到调用、检查项目、开始和完成写盘，或转发和收到副手回执。工具回执也会带同一编号与 `operation_code`，例如 `DOCUMENT_WRITTEN`、`TASK_ACCEPTED`、`DOCUMENT_WRITE_FAILED` 或 `COMPANION_TIMEOUT`。单条 HTTP 请求还会记录 `asgi_response_completed`，表示响应体已交给本机 HTTP 服务层，不能据此判断 Gemini 已收到。标准错误码和原工具错误仍会保留。

### 项目目录直读与限定写入

在 `.env` 的 `MCP_READ_ROOTS` 中保存本机批准的目录，重启后可启用 Windows 项目目录直读。每次读取前，桥接器会重新获取本机 Companion 项目列表，并与这份已批准目录取交集。移除项目会使它退出直读范围。新登记的项目还需要本机更新批准名单并重启，才能加入直读范围。

此模式下，MCP 会拒绝 `codex_register_project`。新建和续跑 Codex 任务仍按 Companion 的任务权限执行，任务是否能操作 Windows 应用由本机执行环境控制。

- `list_project_directory` 接收可选的绝对路径。省略路径时返回当前项目目录；指定目录时列出第一层，最多 200 项。
- `read_project_file` 接收绝对文件路径。支持 UTF-8 和带 BOM 的 UTF-16 文本，每次最多 256 KiB。结果包括文件内容的 `version`。
- `write_project_task_document` 接收白名单中的项目根路径 `project`、小写任务 ID `task_id`、完整 Markdown `markdown` 和 `expected_version`。文件固定在项目的 `docs/companion/<task_id>.md` 中。新建时版本填 `new`，更新时填上次读取或写入返回的版本。遇到版本冲突，重新读取并合并内容后再提交。写入上限为 UTF-8 256 KiB。

目录越界、链接、联接点、文件系统占位符和桥接器自身目录会被拒绝。

### Gemini 工作区

`write_project_files` 将一个项目的一批文件保存在 `<project>/gemini-workspace/`。项目必须同时在本机批准名单和当前副手项目列表中。每批使用新的 `operation_id`。例如以下为工具参数示意，实际使用时须替换项目和编号。

```json
{
  "project": "D:\\Projects\\Example",
  "operation_id": "op-1234567890abcdef1234567890abcdef",
  "files": [
    {"path":"demo/index.html","content":"<h1>Demo</h1>","expected_version":"new"},
    {"path":"demo/data.json","content":"{\"items\":[]}","expected_version":"new"}
  ]
}
```

- 相对路径不带工作区前缀，最多 512 个字符和 16 个路径分量。自动建父目录。支持 md、txt、csv、json、html、css、js。CSV 检查引号语法，JSON 检查解析，均不验证业务内容。工具只落盘，不执行或发布文件。打开 HTML 或导入电子表格前应核对内容。
- 每批 1 至 16 个文件，单文件 UTF-8 上限 256 KiB，合计 1 MiB，整个 HTTP 请求上限 2 MiB。新建填 `new`，更新填最近一次读取或写入的 SHA-256 值。整批预检后逐文件发布，每个文件发布时再次检查版本。不会删除文件。
- `FILES_WRITTEN` 表示全部完成，`FILES_FAILED` 表示未写成文件。批次没有跨文件原子性。遇到中途错误立即停止，可能保留已建目录和已写文件。`FILES_PARTIAL` 逐项标识 `written`、`failed`、`not_attempted`。核对后只补交剩余项，使用新编号。
- 批次与任务共用 SQLite 去重记录，按 OAuth 客户端和编号登记。原编号与完全相同的参数只返回既有回执或状态。修改参数或文件顺序会收到 `OPERATION_ID_CONFLICT`。处理中返回 `FILES_PENDING`，中断而没有回执返回 `FILES_UNKNOWN`。此时只读核对实际文件，不自动重发。历史回执无需重新写盘，也不保证文件后来没有变化。
- 在桥接目录运行 `.venv\Scripts\python.exe -X utf8 -m unittest discover -v`。测试使用临时项目和模拟副手。诊断模式 `--write-probe` 隐藏并拒绝此写入工具。

- **HTTP 协商**支持 `2025-11-25`、`2025-06-18`、`2025-03-26`，也接受在 Streamable HTTP 上发送 `2024-11-05` 初始化的客户端。HTTP 端采用无会话模式，`GET /mcp` 在通过鉴权后返回 `405`。stdio 独立协商协议。
- **长调用**默认等待 1800 秒。客户端接受 SSE 时，工具调用会立即打开流，此后每 15 秒发送心跳。Gemini 或网络代理仍可设置更短的调用上限。JSON 模式要等工具返回才开始响应，可能遇到 Cloudflare 的代理读取超时。 [Cloudflare 连接限制](https://developers.cloudflare.com/fundamentals/reference/connection-limits/)
- **崩溃恢复**在一秒后尝试重启子进程。已经发给断线进程的调用会返回错误，下一次请求使用重新初始化的进程。HTTP 断开或超时后，已发出的工具仍可能执行完成。
- **OAuth 存储**默认使用同目录的 `oauth.sqlite3`，其中保存令牌摘要。授权码两分钟过期且只能使用一次。Access token 默认为一小时，refresh token 默认为 30 天且在刷新时轮换。桥接器重启后仍能接受未过期的 token。
- **访问范围**是单客户端、单 Companion 实例。通过授权的 Gemini 连接使用同一份本机 Companion 身份，并能访问 Companion 列出的全部工具。


### Gemini 单次派发与会话观察

仅在 Gemini HTTP 实例使用。两个开关分别生效，关闭后重启可回退。Antigravity 直接使用原 stdio，无需修改配置。

- `MCP_GEMINI_DISPATCH=true` 依赖 `MCP_GEMINI_READS=true`、`MCP_BACKGROUND_TASKS=true` 和持久化操作库。此时新建和续跑必须传 `operation_id`，覆盖上文旧客户端可省略编号的规则。目标明确且满足编号要求时直接调用原工具。桥接器先查重，再调用状态和目录查询，续跑另查线程绑定及活动状态。只允许已登记的项目 ID 或根目录绝对路径。文件读写白名单仍独立执行。外部插件能力仍需按需先查。
- 预检拒绝返回 `PREFLIGHT_REJECTED`、`submitted=false`。拒绝也会保存，纠正后获授权再提交时换新编号。通过后才转发一次异步请求，成功回执带 `preflight=passed` 及 `project_id`。预检与上游接单是连续操作，不提供跨服务事务。转发后超时仍需核对旧编号，严禁盲目重发。
- `MCP_GEMINI_SESSIONS=true` 为现代协议的单次 JSON 初始化响应签发随机会话 ID。OAuth 每次独立验证。编号不包含任务、项目或授权信息。单实例内存保存至多 1024 个会话，闲置一小时过期。已知编号可 DELETE 关闭；未知或已过期编号返回 404，客户端须不带旧编号重新初始化。兼容无编号请求及旧版协议。关闭会话开关会恢复无状态模式。
- 日志中 `session=issued/returned/absent/unknown/closed` 对应签发、带回、未带、无效和关闭。`session_tag` 是进程内匿名标记，非原始编号。`hop` 仅代表 Tailscale 到桥接器的本地连接，不能证明 Google 端 TCP 复用。相同标记跨多次 tools/call 才能证明该编号被重复使用。客户端仍可选择重新初始化。计时中 `preflight_ms` 已包含状态、项目及可选线程核对，不要与 `upstream_ms` 相加。
