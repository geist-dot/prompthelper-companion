# 仅供调试 · 共享目录版 Goal

**尚未正式启用。** 这是 Companion Next 的试验功能，尚在调试，不能用于日常交付。只有用户明确要求测试新版 Goal 的本机执行流程，且允许在指定测试项目运行时才继续。仅希望自主实施、要求 Goal 式思考或谈到 Workmode 时仍走旧版原线程，不自动运行以下命令。

## 先核对边界

- Antigravity 继续主持对话。只能通过获准的本机命令能力运行可信的 Companion Next。CLI 使用本机 Codex CLI 登录，桌面真实通道使用副手独立登录。不能用命令替代用户指定的桌面账号、已登记的 Rust 权限或原线程绑定。不得因暂停、应急接管、预检拒绝、已有对齐或提交存疑而转用 CLI。
- 主核可以写整个项目并执行命令，不适合只读任务或仅授权写某个子目录的委托。核实项目、其他写入者、可恢复的基线和不应外传的内容。运行时让出项目，不在同一项目并行施工。共享目录原地改写，没有自动回滚。
- 只在允许将指定模块交给相应模型时选协作路线。模块须为项目内一至两个已有、互不包含的独立子目录，无链接或目录联接。排除密钥、无关隐私、依赖缓存和共享输出。每模块上限 8000 个条目、128 MiB 常规文件。给出必要的接口事实和可见的规格位置。
- 不向外部主控安装内部 workmode 服务。临时 `wm_*` 工具归本轮 Codex 主核使用。Antigravity 只交付目标、范围、自由度与证据要求，负责最后核验。

## 显式指定路线

主核为 **GPT-6.3 Astra low**。仅当接口取舍可能引发实质返工时，顾问的成本才值得考虑。不要用一次普通代码任务自动触发整套协作。

| route | 适用与实际执行 |
|---|---|
| solo | 独立实施。无 module，不挂载共享模块工具，适合工作耦合紧、禁止外派或其他模型收益小的情况。 |
| direct | 规格和测试边界清楚。Astra 将模块交给 DeepSeek Harness 的 deepseek-flash 实施和测试，再亲自验证。 |
| workmode | 需要先确定设计。一条独立的 GPT-6.1 Terra medium 顾问线程先读 working-with-me，写起步实现和交接书。Astra 核对当前版本并放行，Harness 在同一目录接手，Astra 运行检查并登记证据。 |
| auto | 允许主核逐模块自做、直交或经顾问协作。可外派不代表实际已外派。 |

遵从全局开关。off 只用 solo，on 禁止直交且外派须先经顾问，auto 允许三种处理方式。不得自动更改开关。direct 和 workmode 须逐模块完成验收。顾问参与了施工，不能兼任独立审查。

## 启动与检查

以实际安装路径替换示例。若本参考同目录存在 local-install.txt，可从中取本机安装路径，先用 Get-FileHash 核对 SHA-256。路径失效或文件变化时，重新确认可信安装。使用支持显式 `--route` 的新版 companion-next.exe，始终传路线。省略路线可能进入旧流程。以下为 PowerShell 示例，先只运行预览。

```powershell
$exe = 'D:\Companion\companion-next.exe'
$project = 'D:\Projects\Catalog'
$launch = @('--goal','--project',$project,'--route','workmode','--module',(Join-Path $project 'import'))
& $exe @launch --preview | Out-String
```

solo 去掉整组 --module。第二模块追加一组 --module 和绝对路径。核对回显 project、modules、route、workmode、model、effort 和 cli。预览不提交任务，不能证明账号、额度、路由许可或服务可用。正式运行以下代码前，将 $task 设为具体委托正文，明确可验收结果、接口和禁止项。任务从标准输入传入，非空，UTF-8 最多 65536 字节（含管道附加换行）。使用能保持进程和捕获输出的本机终端。

```powershell
if ([string]::IsNullOrWhiteSpace($task)) { throw '请先设置本次任务' }
$previousEncoding = $OutputEncoding
try {
    $OutputEncoding = [Text.UTF8Encoding]::new($false)
    $task | & $exe @launch 2>&1 | ForEach-Object { Write-Output $_ }
    if ($LASTEXITCODE -ne 0) { throw '检查本次运行编号、目录与进程，勿重发' }
} finally {
    $OutputEncoding = $previousEncoding
}
```

使用共享版启动器时也可在该包目录用 `.\Start-Goal.cmd -Project "D:\Projects\Catalog" -Route workmode -Module import -TaskFile "D:\Projects\Catalog\任务.txt"`，预览加 `-Preview`。不要同时通过两种方式启动。

保留**正式运行**返回的 goal- 编号。用 `& $exe --goal --status $runId | Out-String` 查共享模块日志。solo 无此日志。状态查询不能续跑，预览编号不能代替正式编号。失败、outcome_unknown、断线或版本变化时先查实际写入和进程，不重复发起。主核的模块验收只覆盖当时版本。核查当前工程和实测结果，按原要求独立审查。不要把内部交接书、运行日志或账号路径作为公开交付物。
