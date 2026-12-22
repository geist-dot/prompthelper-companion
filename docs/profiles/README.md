# Prompt Profiles Library / 核心提示词资产库

> **English Quick Summary**: This directory holds our open, cross-host prompt engineering assets in three layers—**Paradigm Layer (`GOAL`)** (`goal-dialogue.md`, `goal-delegated.md`) to keep AI reasoning anchored on real user outcomes and separate discussion from premature edits; **Built-in Foundation Layer** (`builtin-work`, `builtin-audit`, `nontechnical`/`writing` in `native-blocks.json`) to enforce strict separation between building and independent auditing; and **Specialist Role Layer** (`astra-professional-profiles.md`, 5 profiles using `base: native + developer: replace`, 4 read-only + 1 writable). All texts are self-contained and intentionally unbundled from any rigid scheduler—copy them directly into any AI client or orchestrate them via PromptHelper Companion.

这套提示词资产是 PromptHelper Companion 的核心组成部分。它们不是零散的对话技巧，而是围绕**“让 AI 在动手前先看清目的、按阶段履职、并在必要时接受独立验证”**逐步打磨出的三层提示词体系。

> **关于开放编排的诚实说明**  
> 本仓库目前**刻意没有把上层调度策略写死**。尤其是 `GOAL` 系列——它试图改变的是 AI 的底层工作思路，而不只是特化某一个单一工种。如何把 `GOAL`、专项角色与多端协同融合成效率最高的固定工作模式（`workmode`），我们自己也仍在持续探索。  
> 因此，当前公开版本保持完全开放与可自由配置：你可以直接拿走这里的任意提示词单独使用，也可以在 Companion 控制台、MCP 或你自己的主控 Agent Skill 中自由排列组合，欢迎通过 Issue / PR 分享你摸索出的更优编排方案。

## 三层资产一览

### 第一层 · 思维范式层（`GOAL`）
核心母题：**「不论经过怎样的路径，都应该实现什么？」**  
不绑定具体工种，而是从根上扭转 AI 面对需求（尤其是新手需求）时的惯性——用自然语言保留真实目标、警惕过早把一句话锁死成特定技术方案、用“只改一个条件”找到真正分歧、并严格区分“探讨设想”与“执行授权”。

| 文件 | 适用形态 | 特点 |
| --- | --- | --- |
| [goal-dialogue.md](goal-dialogue.md) | 人与 AI 直接长期协作 | 完整文本可直接作为系统/开发者提示词使用，适合从需求探索到持续演进的日常合作 |
| [goal-delegated.md](goal-delegated.md) | 主控 Agent 委派 / 多方协同 | 面向受托执行的子 Agent，兼顾目标保真、局部事实核验、自主推进与交还主控裁决 |

### 第二层 · 基础运行与职责隔离层（Built-in）
内置于 [native-blocks.json](../../packages/explorer-ui/src/features/prompt-profiles/native-blocks.json) 并由 `prompt-proxy` 加载，用于提供默认工作底座与硬性职责分离：

| ID / 区块 | 规模 | 职责 |
| --- | ---: | --- |
| `builtin-work`（`workBase`） | ~21k 字符 | 高自主持续推进的通用施工底座 |
| `builtin-audit`（`auditBase`） | ~29k 字符 | 独立交付审查与证据分级结算底座（强制另开新线程 + 只读沙箱，避免施工方自审） |
| `nontechnical` / `writing` 开关 | ~5k 字符 | 面向非技术用户的低噪音沟通模式与可复用成品文本块规范 |

### 第三层 · 专项角色层（`Astra` 五套专业方案）
全文见 [astra-professional-profiles.md](astra-professional-profiles.md)（统一采用 `base: native` + `developer: replace`，保留模型原生能力并仅替换专业规程）：

| ID | 名称 | 默认沙箱 | 解决的核心问题 |
| --- | --- | --- | --- |
| `astra-align` | **Astra 双盲参谋** | `read-only` | 独立规划、双盲交叉论证与实施前收敛——专治高主动性模型在讨论期失控开工留半成品 |
| `astra-kickoff` | **Astra 独立开拓** | `workspace-write` | 新项目与新能力从 0 到 1 的高自主首期交付 |
| `astra-rescue` | **Astra 疑难攻坚** | `read-only` | 复杂故障根因调查、竞争假设验证与受控修复路径设计 |
| `astra-experience` | **Astra 体验设计** | `read-only` | 从真实用户任务出发的交互断点与可用性审查 |
| `astra-global-audit` | **Astra 全局体检** | `read-only` | 系统架构演化评估，区分合理重复与真实技术债的渐进治理 |

## 如何使用

- **脱离框架单独使用**：`goal-dialogue.md`、`goal-delegated.md` 以及 `astra-professional-profiles.md` 中的每套 `developer_text` 均采用跨宿主写法，不强制依赖 Antigravity 或特定 MCP 服务，可直接复制到你常用的任意 AI 客户端中作为自定义指令使用。
- **配合 PromptHelper Companion 自动调度**：在控制台的「方案」页导入或通过 `codex_upsert_profile` 写入 `profiles.json`，即可让主控 Agent（如 Antigravity 的 Skill）按任务阶段自动选路并叠加沙箱权限约束。
