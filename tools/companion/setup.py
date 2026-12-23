#!/usr/bin/env python3
"""One-command environment doctor and confirmed setup for PromptHelper Companion.

Zero third-party dependencies (Python 3.10+ standard library).
- Checks Python, required companion files, proxy, native-blocks.json, and Codex.
- Never writes anything during ``--check`` / ``--dry-run``.
- Asks for confirmation before creating local data files (or accepts ``--yes``).
- Never modifies ``~/.gemini`` unless explicitly requested via
  ``--install-antigravity-plugin`` or confirmed separately in interactive mode.
- Always outputs a universal ``mcpServers`` JSON snippet with resolved absolute
  paths usable in Antigravity, Claude Code, Cursor, Windsurf, or any stdio MCP client.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import shutil
import sys
from typing import Any

COMPANION_DIR = Path(__file__).resolve().parent
REPO_ROOT = COMPANION_DIR.parent.parent
sys.path.insert(0, str(COMPANION_DIR))

from companion import default_proxy_exe  # noqa: E402
from companion_runner import discover_codex_executable  # noqa: E402
from health_check import REQUIRED_FILES  # noqa: E402

SOURCE_BLOCKS = REPO_ROOT / "packages" / "explorer-ui" / "src" / "features" / "prompt-profiles" / "native-blocks.json"
PLUGIN_SRC = REPO_ROOT / "plugins" / "codex-companion"


def _configure_stdio_utf8() -> None:
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            try:
                stream.reconfigure(encoding="utf-8", errors="replace")
            except (OSError, ValueError):
                pass


def _build_mcp_config(data_root: Path) -> dict[str, Any]:
    return {
        "mcpServers": {
            "codex-companion": {
                "command": Path(sys.executable).resolve().as_posix(),
                "args": ["-B", (COMPANION_DIR / "companion_mcp.py").resolve().as_posix()],
                "env": {
                    "PYTHONUTF8": "1",
                    "PROMPT_HELPER_DATA_ROOT": data_root.resolve().as_posix(),
                },
            }
        }
    }


def _collect_doctor(data_root: Path) -> dict[str, Any]:
    py_ok = sys.version_info >= (3, 10)
    missing_files = [name for name in REQUIRED_FILES if not (COMPANION_DIR / name).is_file()]
    blocks_ok = SOURCE_BLOCKS.is_file()
    proxy_path: str | None = None
    proxy_error: str | None = None
    try:
        proxy_path = str(default_proxy_exe(data_root))
    except Exception as exc:
        proxy_error = str(exc)

    codex_path: str | None = None
    codex_warning: str | None = None
    try:
        codex_path = discover_codex_executable()
    except Exception as exc:
        codex_warning = str(exc)

    antigravity_root = Path.home() / ".gemini" / "config" / "plugins"
    return {
        "python": {
            "ok": py_ok,
            "version": sys.version.split()[0],
            "executable": Path(sys.executable).resolve().as_posix(),
        },
        "companion_files": {
            "ok": not missing_files,
            "checked": len(REQUIRED_FILES),
            "missing": missing_files,
        },
        "native_blocks": {
            "ok": blocks_ok,
            "source": str(SOURCE_BLOCKS),
        },
        "proxy": {
            "ok": proxy_path is not None,
            "path": proxy_path,
            "error": proxy_error,
        },
        "codex": {
            "found": codex_path is not None,
            "path": codex_path,
            "warning": codex_warning,
        },
        "antigravity_plugins_dir": {
            "exists": antigravity_root.is_dir(),
            "path": str(antigravity_root),
        },
    }


def _plan_local_actions(data_root: Path) -> list[dict[str, str]]:
    actions: list[dict[str, str]] = []
    if not data_root.exists():
        actions.append({"kind": "mkdir", "target": str(data_root)})
    dst_blocks = data_root / "native-blocks.json"
    if SOURCE_BLOCKS.is_file():
        needs_copy = not dst_blocks.is_file() or dst_blocks.read_bytes() != SOURCE_BLOCKS.read_bytes()
        if needs_copy:
            actions.append({"kind": "copy", "source": str(SOURCE_BLOCKS), "target": str(dst_blocks)})
    return actions


def _plan_plugin_actions(data_root: Path) -> list[dict[str, str]]:
    dest = Path.home() / ".gemini" / "config" / "plugins" / "codex-companion"
    return [
        {"kind": "sync_dir", "source": str(PLUGIN_SRC), "target": str(dest)},
        {"kind": "write_json", "target": str(dest / "mcp_config.json")},
    ]


def _apply_local_actions(actions: list[dict[str, str]]) -> list[str]:
    done: list[str] = []
    for action in actions:
        kind = action["kind"]
        if kind == "mkdir":
            target = Path(action["target"])
            target.mkdir(parents=True, exist_ok=True)
            done.append(f"mkdir {target}")
        elif kind == "copy":
            src = Path(action["source"])
            dst = Path(action["target"])
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(src, dst)
            done.append(f"copy {dst}")
    return done


def _apply_plugin_actions(data_root: Path, mcp_config: dict[str, Any]) -> list[str]:
    dest = Path.home() / ".gemini" / "config" / "plugins" / "codex-companion"
    if not PLUGIN_SRC.is_dir():
        raise FileNotFoundError(f"Plugin source directory missing: {PLUGIN_SRC}")
    dest.parent.mkdir(parents=True, exist_ok=True)
    shutil.copytree(PLUGIN_SRC, dest, dirs_exist_ok=True)
    cfg_path = dest / "mcp_config.json"
    cfg_path.write_text(json.dumps(mcp_config, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return [f"sync_dir {dest}", f"write_json {cfg_path}"]


def _confirm(question: str) -> bool:
    if not sys.stdin.isatty():
        return False
    try:
        answer = input(f"{question} [y/N]: ").strip().lower()
    except EOFError:
        return False
    return answer in ("y", "yes")


def _print_report(report: dict[str, Any]) -> None:
    doc = report["doctor"]
    py_mark = "OK" if doc["python"]["ok"] else "FAIL"
    files_mark = "OK" if doc["companion_files"]["ok"] else "FAIL"
    proxy_mark = "OK" if doc["proxy"]["ok"] else "FAIL"
    blocks_mark = "OK" if doc["native_blocks"]["ok"] else "FAIL"
    codex_mark = "OK" if doc["codex"]["found"] else "WARN"

    print("PromptHelper Companion environment check")
    print(f"  [{py_mark}] Python {doc['python']['version']} ({doc['python']['executable']})")
    print(f"  [{files_mark}] Companion files ({doc['companion_files']['checked']} checked)")
    print(f"  [{proxy_mark}] Proxy: {doc['proxy']['path'] or doc['proxy']['error']}")
    print(f"  [{blocks_mark}] native-blocks.json: {doc['native_blocks']['source']}")
    if doc["codex"]["found"]:
        print(f"  [{codex_mark}] Codex CLI: {doc['codex']['path']}")
    else:
        print(f"  [{codex_mark}] Codex CLI not found (optional: mock mode works without Codex)")
    print("")

    print(f"Data root: {report['data_root']}")
    if report["applied"]:
        print("Applied changes:")
        for item in report["applied"]:
            print(f"  - {item}")
    elif report["planned_local"]:
        print("Planned local changes (not applied):")
        for item in report["planned_local"]:
            print(f"  - {item['kind']}: {item['target']}")
    else:
        print("Local data directory is already initialized.")

    if report["plugin_installed"]:
        print("Antigravity plugin installed/updated.")
    elif report["planned_plugin"]:
        print("Optional Antigravity plugin sync (skipped unless confirmed or --install-antigravity-plugin):")
        for item in report["planned_plugin"]:
            print(f"  - {item['kind']}: {item['target']}")

    print("")
    print("Universal MCP config (Antigravity / Claude Code / Cursor / Windsurf):")
    print(json.dumps(report["mcp_config"], ensure_ascii=False, indent=2))
    print("")
    py_cmd = "python" if sys.platform == "win32" else "python3"
    print("Next steps:")
    print(f"  1. {py_cmd} -B tools/companion/try_injection.py         # 3s zero-cost A/B wire check")
    print(f"  2. {py_cmd} -B tools/companion/companion.py --data-root \"{report['data_root']}\" serve --port 18765")


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Check environment, confirm permissions, initialize local data, and print universal MCP config."
    )
    parser.add_argument(
        "--check",
        "--dry-run",
        dest="dry_run",
        action="store_true",
        help="Read-only doctor and action preview; make no filesystem changes.",
    )
    parser.add_argument(
        "--yes",
        action="store_true",
        help="Apply local data directory setup without prompting (never touches ~/.gemini).",
    )
    parser.add_argument(
        "--data-root",
        default=str(REPO_ROOT / ".local" / "data"),
        help="Shared PromptHelper data directory (default: <repo>/.local/data).",
    )
    parser.add_argument(
        "--install-antigravity-plugin",
        action="store_true",
        help="Explicitly copy plugins/codex-companion and write mcp_config.json into ~/.gemini/config/plugins.",
    )
    parser.add_argument(
        "--json",
        action="store_true",
        help="Print structured JSON output.",
    )
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    _configure_stdio_utf8()
    args = parse_args(argv)
    data_root = Path(args.data_root).expanduser().resolve()
    doctor = _collect_doctor(data_root)
    hard_ok = bool(doctor["python"]["ok"] and doctor["companion_files"]["ok"] and doctor["proxy"]["ok"] and doctor["native_blocks"]["ok"])
    mcp_config = _build_mcp_config(data_root)
    planned_local = _plan_local_actions(data_root)
    planned_plugin = _plan_plugin_actions(data_root) if (args.install_antigravity_plugin or doctor["antigravity_plugins_dir"]["exists"]) else []

    applied: list[str] = []
    plugin_installed = False

    if not args.dry_run and hard_ok:
        if planned_local:
            do_local = args.yes or (not args.json and _confirm(f"Apply {len(planned_local)} local setup change(s) under {data_root}?"))
            if do_local:
                applied.extend(_apply_local_actions(planned_local))
        do_plugin = False
        if args.install_antigravity_plugin:
            do_plugin = True
        elif not args.yes and not args.json and doctor["antigravity_plugins_dir"]["exists"]:
            do_plugin = _confirm(f"Also install/update Antigravity plugin under {doctor['antigravity_plugins_dir']['path']}?")
        if do_plugin:
            applied.extend(_apply_plugin_actions(data_root, mcp_config))
            plugin_installed = True

    report: dict[str, Any] = {
        "ok": hard_ok,
        "dry_run": bool(args.dry_run),
        "data_root": str(data_root),
        "doctor": doctor,
        "planned_local": planned_local,
        "planned_plugin": planned_plugin,
        "applied": applied,
        "plugin_installed": plugin_installed,
        "mcp_config": mcp_config,
    }
    if args.json:
        print(json.dumps(report, ensure_ascii=False, indent=2))
    else:
        _print_report(report)
    return 0 if hard_ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
