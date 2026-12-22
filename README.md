# PromptHelper Companion

[![CI](https://github.com/geist-dot/prompthelper-companion/actions/workflows/ci.yml/badge.svg)](https://github.com/geist-dot/prompthelper-companion/actions/workflows/ci.yml)
[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](LICENSE)
[![Python 3.10+](https://img.shields.io/badge/Python-3.10%2B-3776AB.svg)](https://www.python.org/)
[![MCP 16 Tools](https://img.shields.io/badge/MCP-16%20Tools-008052.svg)](plugins/codex-companion/README.md)

**English** | [简体中文](README.zh-CN.md)

**PromptHelper Companion** is a lightweight, zero-heavy-build multi-agent orchestration and **behavioral shaping** framework for everyday developers and power users. Beyond letting you coordinate local subscription quotas (Antigravity + Codex) and bridge remote/web agents (such as Gemini Connected Apps / Gemini Enterprise) into your local workspace, it routes tasks through **protocol-level prompt profiles, strict sandbox locks, and isolated review threads** so subordinate agents stay aligned with your real goal instead of churning out half-finished edits.

> **Open Architecture & Positioning**  
> This repository maintains the **lightweight, high-compatibility, zero-compilation-overhead edition** (the core companion uses only the Python standard library; the optional remote OAuth 2.0 MCP bridge requires only 3 lightweight Python packages).  
> We **intentionally do not hardcode a single rigid multi-agent scheduling policy** here. You can freely mix, edit, and orchestrate the prompt profiles, sandboxes, and bridges—or take our cross-host prompt assets standalone into any AI tool you already use.

---

## Why Use One Agent to Control Another?

Plenty of tools already pass messages from Agent A to Agent B. In real work, **connectivity alone is not enough**:

- **High-initiative models jump into edits too early**: Highly proactive coding models (such as GPT-6.3 Astra) often behave like they have ADHD in front of non-expert users—every time you discuss an idea or explore a trade-off, they start modifying files and leave half-built artifacts behind before the plan is settled.
- **One default prompt cannot fit every phase**: Goal exploration, blind-aligned architecture planning, greenfield execution, root-cause debugging, and independent defect auditing require fundamentally different reasoning habits and write boundaries. Asking everyday users to manually swap multi-thousand-word prompts, flip read-only sandboxes, and spin up clean audit threads every turn is unrealistic.
- **How this framework solves it**: You talk naturally in a controller agent (such as Antigravity). Its routing skill acts as a **triage & behavioral shaping layer**—selecting the right prompt profile for the current phase, injecting `baseInstructions` / `developerInstructions` at the protocol layer via `prompt-proxy`, enforcing `read-only` or `workspace-write` sandboxes, and isolating build threads from independent audit threads.

---

## Choose Your Entry Point

| What you want to solve | Where to start | Extra dependencies | Best for |
| --- | --- | --- | --- |
| **1. Reuse our tested prompt assets directly** (`GOAL` paradigm, independent audit, 5 Astra specialist profiles) | [docs/profiles/](docs/profiles/README.md) | None (plain cross-host text, copy & use anywhere) | Anyone wanting to tame proactive coding models or improve AI decision hygiene |
| **2. Coordinate local quotas across two agents** (Antigravity controlling local Codex + real-time telemetry sidebar) | `tools/companion/` + `plugins/codex-companion/` | Zero third-party Python packages (Python 3.10+ & local Codex) | Users who want both local agents collaborating right away |
| **3. Connect non-local / web agents safely** (Gemini Web / Gemini Enterprise via OAuth 2.0 + PKCE) | [tools/mcp-bridge/](tools/mcp-bridge/README.md) | Lightweight Python venv + Cloudflare Tunnel or Tailscale Funnel | Users who want remote or browser-based agents to access approved local workflows |

---

## Core Prompt Asset Library (Open & Composable)

Prompt engineering profiles are a primary asset of this project, organized into three distinct layers (full index & source texts in [docs/profiles/README.md](docs/profiles/README.md)):

| Layer | Profiles / Assets | Default Sandbox | Purpose |
| --- | --- | --- | --- |
| **Paradigm Layer** | [`GOAL` Dialogue](docs/profiles/goal-dialogue.md) / [`GOAL` Delegated](docs/profiles/goal-delegated.md) | Configurable | Shifts *how* the AI thinks around one anchor question: *"Regardless of the path taken, what should actually be achieved?"* Keeps goals in plain human scenarios, resists premature technical lock-in, and separates discussion from execution authorization |
| **Foundation & Isolation Layer** | `builtin-work` / `builtin-audit` + `nontechnical` & `writing` toggles | Write / Fresh `read-only` thread | Physically separates building from independent delivery settlement (preventing self-grading); hides noisy CLI jargon for non-technical users |
| **Specialist Role Layer** | [5 Astra Specialist Profiles](docs/profiles/astra-professional-profiles.md) (`align` / `kickoff` / `rescue` / `experience` / `global-audit`) | 4 `read-only` + 1 `workspace-write` | Uses `base: native + developer: replace` to shape the model into a blind planner (stopping premature edits), greenfield builder, root-cause investigator, UX reviewer, or system debt auditor |

> `GOAL` holds a special place in this suite: rather than specializing a single narrow task, it reframes the overarching collaboration mindset. Because there is not yet one universally optimal way to hardwire `GOAL` together with multi-role scheduling (`workmode`), all profiles and wiring primitives are published openly—feel free to adapt them to your own workflow or share better orchestration patterns via Issues / PRs.

---

## Next-Generation Research Preview: Live Monitoring & In-Flight Review Advisor

While this lightweight edition isolates build threads from *post-hoc* audit threads, our next-generation Rust research line pushes verification **into the middle of execution**:

- **The Goal**: Run an independent **Review Advisor** conversation concurrently alongside the builder's live token stream, published plans, and patch requests—catching scope drift and atomically rejecting out-of-bounds patches *before* bad edits touch the project, backed by non-bypassable candidate release clearance.
- **Empirical Progress & Public Rust Source** (full report: [docs/ROADMAP-NEXT-FORGE.md](docs/ROADMAP-NEXT-FORGE.md) · standalone Rust preview repo: **[`geist-dot/next-forge`](https://github.com/geist-dot/next-forge)**):
  - **In-flight Drift Interception (`NEXT Forge 0.7 / 0.8`)**: Across 200 independent normal-vs-drift test pairs, inspecting only the final output caught **75/200** drifts; combining the latest published plan, path scope locks, and pending patch review caught **150/200 before execution (0 false positives)**, reaching **200/200** with post-run behavioral evidence. Validated single-transaction "accept review + reject patch + inject correction" and 10,000 injected crash-recovery exits across 34 fault points.
  - **Low-Latency Storage for Parallel Observation (`NEXT Native`)**: Partitioned immutable-page storage (`NEXTDB03`) cut logical state reads by **99.4%** at 100x background project scale (56.4 MB → 340 KB), reducing single-turn prepare P50 from 997.9 ms to **8.6 ms** and 4-way parallel batch P50 from 5,007.8 ms to **87.8 ms**.
- **Why it stays in a separate preview repo for now**: Tail visibility latency under 32-way concurrent fault stress (P95 928 ms) is still above our target, and the higher-level automatic `workmode` orchestration combining `GOAL`, builder, and live review advisor is still evolving.

---

## How It Works: Proxy, MCP, Blind Alignment & Telemetry Sidebar

- **Protocol Proxy & 16-Tool MCP Server**: `prompt-proxy.exe` proxies headless Codex `app-server` stdio streams and injects selected `profiles.json` instructions cleanly. The zero-dependency Python stdio MCP server exposes **16 tools** covering health/status, project discovery & registration, profile CRUD, permission presets, capability checks, two-sided **blind alignment** (`codex_align_start` / `codex_align_action`), thread start/resume/inspect/interrupt, and raw capture inspection.
- **Desktop Telemetry Sidebar**:
  - **Showcase Stage**: Industrial telemetry UI (dark obsidian & light alabaster themes, Windows DWM accent sync, Per-Monitor V2 DPI scaling, 320–640 DIPs docking, E-STOP pause/interrupt).
  - **FLOW & PRTS Storyboard**: Real-time SSE event visualization with smooth cubic Bézier topology, unwrapped read-only shell traces (`◉RD`), pan/zoom tactical camera, and live activity feed.
  - **Developer Console**: Classic purple control view for manual thread creation, profile editing, default sandbox permissions, and inspection.
- **Why the Local `work` Origin Is Preserved**: While inspecting local Codex client protocols, we observed a `work` origin that emits `serviceName: "codex_work_desktop"`. Although no public local client trigger is verified yet, we preserve the configuration plumbing cleanly without over-claiming functionality.

---

## Repository Layout

| Path | Contents |
| --- | --- |
| `tools/companion/` | Zero-dependency Python backend, 16-tool stdio MCP server, desktop sidebar UI, optional tray host, launcher scripts, and 22 unit/integration tests |
| `tools/mcp-bridge/` | Remote HTTP MCP bridge for non-local / web agents (OAuth 2.0 + PKCE, idempotent operation ledger, Cloudflare/Tailscale guides, and 75 tests) |
| `tools/prompt-proxy/` | C# stdio protocol proxy, Windows launcher sources, and defaults |
| `packages/explorer-ui/` | PromptHelper frontend, prompt profile manager, and native instruction blocks (`native-blocks.json`) |
| `resources/` | Localization resources, host contracts, and plugin assets |
| `scripts/` | Frontend build, Windows packaging, and regression scripts |
| `plugins/codex-companion/` | Antigravity plugin manifest, routing skill, blind-alignment references, and `mcp_config.json.example` |
| `docs/` | Architecture quick reference, prompt profile library (`GOAL` / `Astra`), and next-gen research roadmap |

---

## Quick Start (Windows PowerShell)

Requires **Python 3.10+** and the built-in 64-bit **.NET Framework C# compiler** (`csc.exe`). Live sessions also require a signed-in local Codex runtime.

```powershell
$local = New-Item -ItemType Directory -Force .local
$data = New-Item -ItemType Directory -Force (Join-Path $local 'data')
$env:PROMPT_HELPER_DATA_ROOT = $data.FullName
$env:PROMPT_HELPER_PROXY_EXE = Join-Path $local 'prompt-proxy.exe'
$csc = Join-Path $env:WINDIR 'Microsoft.NET\Framework64\v4.0.30319\csc.exe'
& $csc /nologo /codepage:65001 /target:exe /r:System.Web.Extensions.dll "/out:$env:PROMPT_HELPER_PROXY_EXE" (Resolve-Path tools/prompt-proxy/PromptProxy.cs).Path
if ($LASTEXITCODE) { throw 'Proxy compilation failed' }
Copy-Item packages/explorer-ui/src/features/prompt-profiles/native-blocks.json $data
python -B tools/companion/health_check.py
python -B -m unittest discover -s tools/companion/tests -p 'test_*.py'
```

The test suite runs against isolated temporary directories and a mock app-server (22 tests). To launch the live companion sidebar against your local Codex binary:

```powershell
$env:PROMPT_HELPER_REAL_CODEX = 'C:\path\to\codex.exe'
.\tools\companion\Start-Companion.ps1 -DataRoot $env:PROMPT_HELPER_DATA_ROOT
```

To test the optional remote MCP bridge (75 tests):

```powershell
cd tools/mcp-bridge
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -B -m unittest discover -s . -p 'test_*.py'
```

---

## Connecting Agents

### 1. Local Controller: Antigravity
1. Copy `plugins/codex-companion` into your Antigravity plugins directory (on Windows: `$env:USERPROFILE\.gemini\config\plugins`).
2. Copy `mcp_config.json.example` to `mcp_config.json` and fill in absolute paths for Python, `tools/companion/companion_mcp.py`, and your shared data directory.
3. Reload the plugin and run `codex_companion_status`, `codex_list_projects`, and `codex_list_profiles` to verify connectivity. See [plugins/codex-companion/README.md](plugins/codex-companion/README.md) for the complete 16-tool reference.

### 2. Non-Local / Web Agents (Gemini Web & Gemini Enterprise)
1. In `tools/mcp-bridge/`, copy `.env.example` to `.env` (`MCP_STDIO_CWD=../companion` points directly to this repo's companion by default) and set random values for `OAUTH_CLIENT_SECRET`, `APPROVE_PASSWORD`, and your tunnel HTTPS `PUBLIC_BASE_URL`.
2. Start via `tools/mcp-bridge/Start-Bridge.cmd` (or follow [tools/mcp-bridge/README.md](tools/mcp-bridge/README.md) with Cloudflare Named Tunnel or Tailscale Funnel).
3. Register the OAuth 2.0 + PKCE (`S256`) MCP connector on your web agent and load `tools/mcp-bridge/skills/codex-companion-web-substitute/SKILL.md`.

> **Security Note**: The bridge binds only to `127.0.0.1:8000` by default and enforces OAuth 2.0 + PKCE, explicit origin checks, and persistent operation-ID deduplication. Never commit `.env`, `oauth.sqlite3`, `cloudflared.yml`, or local logs.

---

## License

Released under the [MIT License](LICENSE).
