# PromptHelper Companion 架构速查卡

以下命令从仓库根目录执行。

## 启动与自检

- Windows 启动入口：`tools\companion\Start-Companion.cmd`。
- 单独启动本地 HTTP/SSE 服务：`python tools/companion/companion.py serve`。
- 离线自检：`python -B tools/companion/health_check.py`。只检查文件是否齐全；缺项列入 JSON 的 `missing`，退出码为 1。

## 核心模块（tools/companion/）

- `companion_store.py` 保存项目、线程、配置、追踪记录和供 SSE 读取的事件。
- `companion_runner.py` 通过代理启动 Codex，管理线程轮次、中断和进程树。
- `companion_server.py` 在本机提供静态页面、HTTP 接口与 SSE 事件流。
- `static/index.html` 定义侧栏结构，`styles.css` 控制外观，`app.js` 处理交互和事件。

## 主要接口

| 方法与路径 | 用途 |
| --- | --- |
| GET `/api/health`、`/api/bootstrap` | 查询服务健康状态、取得界面初始数据。 |
| GET `/api/events` | 订阅 SSE；重连可用 `Last-Event-ID` 或 `since` 查询参数续读。 |
| GET / POST `/api/projects`、`/api/threads` | GET 列表；POST 登记项目或启动线程。 |
| POST `/api/threads/{id}/turns`、`/api/threads/{id}/interrupt` | 追加一轮或中断指定线程。 |
| GET `/api/traces` | 读取追踪记录，可按 `thread_id` 筛选。 |
| POST `/api/window` | 按请求体中的 `mode` 调整窗口尺寸。 |
| POST `/api/estop` | 暂停副手，尝试中断所有可中断线程；响应列出已处理的线程 ID。 |

- **宽窄双态与虚拟镜头**：待命时，窗口保持 320 DIPs 窄栏。
- 任务开始时，窗口自动贴齐屏幕右边缘，展开为 640 DIPs 宽画布。
- 点击要回看的 PRTS 分镜，即可将虚拟镜头切回对应节点。
