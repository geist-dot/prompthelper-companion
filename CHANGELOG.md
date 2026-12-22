# Changelog

All notable changes to **PromptHelper Companion** are documented in this file.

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
