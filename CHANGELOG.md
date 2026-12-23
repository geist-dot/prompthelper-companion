# Changelog

All notable changes to **PromptHelper Companion** are documented in this file.

## [v0.3.1] - 2026-12-23

### Added
- **Standalone pre-conversation injection test (`tools/companion/try_injection.py`)**: Zero-dependency A/B check running through the real pure-Python `prompt_proxy.py` without MCP or plugin setup. Default mock mode finishes in ~3 seconds at zero API cost and shows exact `thread/start` wire changes; `--live` runs isolated temp-sandbox comparisons (`goal-dialogue`, `goal-delegated`, or `audit`) against your locally signed-in `codex` and reports file diffs objectively.
- **One-command doctor & confirmed setup (`tools/companion/setup.py`)**: Pure Python 3.10+ script that checks Python, companion files, proxy, `native-blocks.json`, and local Codex availability, supports strictly read-only `--check` / `--dry-run`, asks explicit confirmation before creating local data files (never touching `~/.gemini` without `--install-antigravity-plugin` or separate confirmation), and prints a universal `mcpServers` JSON snippet populated with resolved absolute paths for Antigravity, Claude Code, Cursor, Windsurf, or any stdio MCP client.
- **Onboarding script tests (`tools/companion/tests/test_onboarding_scripts.py`)**: Covers `try_injection.py` (`goal-dialogue` and `audit` mock runs), read-only `setup.py --check`, and `setup.py --yes` local initialization without modifying user plugin directories.

### Changed
- Streamlined Quick Start in both `README.md` and `README.zh-CN.md` to a 2-command 5-minute onboarding flow.
- Updated GitHub Actions CI to use `actions/checkout@v7`, pin macOS testing to `macos-15-intel` (avoiding macOS ARM64 queue congestion), and execute explicit `try_injection.py --json` and `setup.py --check --json` smoke checks.

## [v0.3.0] - 2026-12-22

### Added
- **Zero-build cross-platform prompt proxy (`tools/companion/prompt_proxy.py`)**: Pure Python standard-library equivalent of `PromptProxy.cs`, eliminating the Windows `.NET csc.exe` compilation prerequisite on Linux, macOS, and Windows.
- **POSIX process & path support**: Added process-group tree ownership (`start_new_session` / `os.killpg`), POSIX `process_stamp` liveness verification, and cross-platform artifact path normalization in `companion_runner.py`.
- **Cross-platform CI matrix**: Expanded GitHub Actions CI to test both `tools/companion` and `tools/mcp-bridge` across **Ubuntu Linux, macOS, and Windows**, while retaining a dedicated Windows job verifying optional `PromptProxy.cs` compatibility.

### Changed
- `default_proxy_exe()` now falls back automatically to `tools/companion/prompt_proxy.py` when no compiled `prompt-proxy.exe` is present.
- `test_companion.py` and `test_workspace.py` now run natively on Linux and macOS without requiring `csc.exe` or `cmd.exe` (testing POSIX symlinks alongside Windows junctions).
- Simplified Quick Start in both `README.md` and `README.zh-CN.md` to a zero-build 3-command cross-platform workflow, moving Windows-specific C# compilation and desktop side-docking into an optional section.

## [v0.2.0] - 2026-12-22

### Added
- **Remote OAuth 2.0 + PKCE MCP Bridge (`tools/mcp-bridge/`)**: Connect non-local / web agents (Gemini Connected Apps & Gemini Enterprise) over Cloudflare Named Tunnel or Tailscale Funnel, backed by 75 automated tests.
- **Open Three-Layer Prompt Profile Library (`docs/profiles/`)**: Published cross-host `GOAL` paradigm prompts (`goal-dialogue.md`, `goal-delegated.md`), built-in `work` / `audit` isolation blocks, and 5 Astra specialist profiles.
- **Native Windows tray host & launcher fallback**: Added `SideHost.cs`, DWM theme sync, and graceful Python fallback in `Start-Companion.ps1`.
- **Bilingual documentation & GitHub Actions CI**: Added English primary `README.md`, `README.zh-CN.md`, and cross-linked the standalone Rust research preview [`geist-dot/next-forge`](https://github.com/geist-dot/next-forge).

## [v0.1.1] - 2026-12-06

### Changed
- Optimized Companion sidebar FLOW tree layout and reflow animations.
- Updated `codex-companion` skill guidance with `codex_list_capabilities`, final audit separation, and active workspace preference.
