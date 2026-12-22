## 副手读请求性能诊断

2026-12-11 在本机用独立回环端口、临时鉴权库与真实 stdio 只读接口对照。没有修改生产 OAuth、工具参数或返回内容。每种组合预热一次、交替测量 10 次，计时到完整响应体读完。运行以下命令可复测原来的只读验收线程。原始聚合数据在 read-benchmark.json，不含正文。

    .\.venv\Scripts\python.exe -X utf8 benchmark_reads.py 01a263b8-e947-72e0-815d-5585ae259b1e

| 查询 | JSON 中位数 ms | SSE 中位数 ms | JSON 响应字节 |
| --- | ---: | ---: | ---: |
| 状态 | 44.21 | 53.34 | 766 |
| 项目 | 32.88 | 32.80 | 6266 |
| 线程列表 | 37.56 | 43.67 | 308137 |
| 线程详情 | 28.41 | 32.27 | 39539 |

线程列表含 46 条记录。紧凑序列化后总计 282720 字节，last_reply 与 last_prompt 合计 240886 字节。仅保留 thread_id、project_id、title、state、updated_at 的估算为 9635 字节。详情紧凑序列化 37454 字节，其中 binding 占 29638 字节。此处只测量体积，没有裁剪工具结果。

本机域名默认解析到 Tailscale 内网。用 curl --resolve 指定两个经公共 DNS 解析的 Funnel 地址，正常验证 HTTPS 证书，仅获取公开授权元数据。两组各 6 次，同一连接首请求 2.025、2.019 秒，随后五次分别为 0.590、0.639、0.622、0.618、0.658 秒和 0.592、0.658、0.611、0.636、0.650 秒。这是本机绕公网返回本机的测量，不能代表 Google 出口，未用真实用户令牌做公网基准。

## 日志读法

新版本加载后，bridge.login.log 每个 /mcp 请求有 http_start 和 http_end。用 trace 关联 rpc_start、rpc_end，批次中的每项独立使用 rpc。写入和派发另有 operation_id。日志不记录工具正文、鉴权头和客户端 RPC ID。

- auth_ms、body_parse_ms 分别测鉴权和读取解析请求。headers_ms 是响应头开始时间，body_end_ms 是最后一块响应交给 ASGI 的时间。complete=False 表示未观测到正常收尾。send_ms 和 total_ms 不代表 Gemini 收到回执。
- upstream_ms 包含 ready_ms、stdin_ms、reply_wait_ms。ahead 为发往 stdio 前已有的未完成请求数。副手按顺序处理，等待可能包含前序任务。filesystem_ms 与 ledger_ms 分别计量文件操作与幂等库。各项有嵌套，不要直接相加。
- 返回数据量看 response_bytes。HTTP 200 仍需结合 outcome 和工具回执判断。未收到请求时桥接器无法生成 trace，需保留 Gemini 的事件和时间。
