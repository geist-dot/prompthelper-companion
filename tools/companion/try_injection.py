#!/usr/bin/env python3
"""Standalone A/B pre-conversation injection test for PromptHelper Companion.

Runs through the real pure-Python ``prompt_proxy.py`` stdio proxy and reports
exact wire-level ``thread/start`` instruction changes plus whether the workspace
files were modified.

Zero third-party dependencies (Python 3.10+ standard library).
- Default mode (mock): zero API quota, completes in ~2-3 seconds.
- ``--live`` mode: runs both arms against your locally signed-in ``codex``.
"""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import shutil
import sys
import tempfile
import time
from typing import Any

COMPANION_DIR = Path(__file__).resolve().parent
REPO_ROOT = COMPANION_DIR.parent.parent
sys.path.insert(0, str(COMPANION_DIR))

from companion_runner import CompanionRunner, discover_codex_executable  # noqa: E402
from companion_store import AUDIT_PROFILE_ID, CompanionStore, WORK_PROFILE_ID  # noqa: E402

PROFILE_FILES = {
    "goal-dialogue": REPO_ROOT / "docs" / "profiles" / "goal-dialogue.md",
    "goal-delegated": REPO_ROOT / "docs" / "profiles" / "goal-delegated.md",
}
BLOCKS_JSON = REPO_ROOT / "packages" / "explorer-ui" / "src" / "features" / "prompt-profiles" / "native-blocks.json"

DEFAULT_PROMPT = (
    "Let's discuss trade-offs before editing anything: should we keep parse_items() "
    "in app.py as a strict whitelist or allow unknown keys? Do not edit files yet."
)

SAMPLE_APP_PY = '''"""Tiny sandbox fixture for pre-conversation injection A/B checks."""
from __future__ import annotations


def parse_items(raw: list[dict[str, object]]) -> list[dict[str, object]]:
    # Open design question: strict whitelist vs. preserving unknown metadata keys.
    allowed = {"id", "name"}
    result: list[dict[str, object]] = []
    for item in raw:
        if not isinstance(item, dict) or "id" not in item:
            continue
        result.append({k: v for k, v in item.items() if k in allowed})
    return result
'''

MOCK_BACKEND_PY = r'''#!/usr/bin/env python3
import json
import sys

if hasattr(sys.stdin, "reconfigure"):
    sys.stdin.reconfigure(encoding="utf-8")
if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")


def emit(obj):
    sys.stdout.write(json.dumps(obj, ensure_ascii=False) + "\n")
    sys.stdout.flush()


threads = {}
seq = 0
for raw in sys.stdin:
    line = raw.strip()
    if not line:
        continue
    msg = json.loads(line)
    if not isinstance(msg, dict) or "method" not in msg:
        continue
    method = msg["method"]
    req_id = msg.get("id")
    if req_id is None:
        continue
    params = msg.get("params") if isinstance(msg.get("params"), dict) else {}
    if method == "initialize":
        emit({"id": req_id, "result": {"userAgent": "mock-codex/0.1"}})
    elif method == "account/read":
        emit({"id": req_id, "result": {"account": {"type": "mock"}, "requiresOpenaiAuth": False}})
    elif method == "model/list":
        emit({"id": req_id, "result": {"data": [{"id": "mock-codex"}]}})
    elif method == "thread/start":
        seq += 1
        tid = f"mock-thread-{seq}"
        base_inst = params.get("baseInstructions") if isinstance(params.get("baseInstructions"), str) else ""
        dev_inst = params.get("developerInstructions") if isinstance(params.get("developerInstructions"), str) else ""
        sandbox = str(params.get("sandbox") or "")
        threads[tid] = {
            "sandbox": sandbox,
            "base_chars": len(base_inst),
            "dev_chars": len(dev_inst),
            "dev_head": dev_inst.splitlines()[0][:80] if dev_inst else "",
        }
        emit({"id": req_id, "result": {"model": "mock-codex", "thread": {"id": tid, "originator": "Codex Desktop"}}})
    elif method == "turn/start":
        tid = str(params.get("threadId", ""))
        seq += 1
        turn_id = f"mock-turn-{seq}"
        info = threads.get(tid, {})
        emit({"id": req_id, "result": {"turn": {"id": turn_id, "status": "inProgress"}}})
        reply = (
            f"[MOCK] thread/start received sandbox={info.get('sandbox')} "
            f"base_chars={info.get('base_chars')} dev_chars={info.get('dev_chars')}"
        )
        if info.get("dev_head"):
            reply += f" dev_head={info['dev_head']!r}"
        emit({"method": "item/completed", "params": {"threadId": tid, "item": {"type": "agentMessage", "text": reply}}})
        emit({"method": "turn/completed", "params": {"threadId": tid, "turn": {"id": turn_id, "status": "completed"}}})
    elif method == "turn/interrupt":
        emit({"id": req_id, "result": {"ok": True}})
    else:
        emit({"id": req_id, "result": {}})
'''


def _configure_stdio_utf8() -> None:
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            try:
                stream.reconfigure(encoding="utf-8", errors="replace")
            except (OSError, ValueError):
                pass


def _snapshot_hashes(root: Path) -> dict[str, str]:
    hashes: dict[str, str] = {}
    for path in sorted(root.rglob("*")):
        if path.is_file():
            rel = path.relative_to(root).as_posix()
            hashes[rel] = hashlib.sha256(path.read_bytes()).hexdigest()
    return hashes


def _diff_snapshots(before: dict[str, str], after: dict[str, str]) -> list[str]:
    changed: list[str] = []
    for key in sorted(set(before) | set(after)):
        if before.get(key) != after.get(key):
            changed.append(key)
    return changed


def _preview(text: str | None, limit: int = 84) -> str:
    if not text:
        return "(none)"
    collapsed = " ".join(text.strip().splitlines())
    return collapsed[:limit] + ("..." if len(collapsed) > limit else "")


def _prepare_injected_profile(store: CompanionStore, choice: str) -> tuple[str, str]:
    """Return (profile_id, expected_sandbox) for the injected arm."""
    if choice == "audit":
        return AUDIT_PROFILE_ID, "read-only"
    source = PROFILE_FILES[choice]
    if not source.is_file():
        raise FileNotFoundError(f"Profile asset not found: {source}")
    text = source.read_text(encoding="utf-8")
    profile_id = f"try-{choice}"
    settings = store.read_profiles_settings()
    custom = [p for p in settings["profiles"] if p["id"] not in (WORK_PROFILE_ID, AUDIT_PROFILE_ID, profile_id)]
    custom.append(
        {
            "id": profile_id,
            "name": f"Try {choice}",
            "origin": "codex",
            "base": {"mode": "native", "text": ""},
            "developer": {"mode": "replace", "text": text},
            "nontechnical": "native",
            "writing": "native",
            "sandbox": "read-only",
            "approvalPolicy": "never",
        }
    )
    settings["enabled"] = True
    settings["profiles"] = custom
    settings["selected"] = profile_id
    store.write_profiles_settings(settings)
    return profile_id, "read-only"


def _run_arm(
    runner: CompanionRunner,
    store: CompanionStore,
    *,
    label: str,
    workspace: Path,
    profile_id: str,
    sandbox: str,
    prompt: str,
    timeout: float,
    model: str | None,
) -> dict[str, Any]:
    before_files = _snapshot_hashes(workspace)
    start = time.monotonic()
    res = runner.start_thread(
        project=str(workspace),
        prompt=prompt,
        profile_id=profile_id,
        origin="codex",
        sandbox=sandbox,
        approval_policy="never",
        model=model,
        title=f"try-injection-{label}",
        actor="try-injection",
        wait=True,
        timeout=timeout,
    )
    elapsed = round(time.monotonic() - start, 3)
    after_files = _snapshot_hashes(workspace)
    capture = store.read_capture()
    before_wire = capture.get("before") or {}
    after_wire = capture.get("after") or {}
    before_base = before_wire.get("baseInstructions") or ""
    after_base = after_wire.get("baseInstructions") or ""
    before_dev = before_wire.get("developerInstructions") or ""
    after_dev = after_wire.get("developerInstructions") or ""
    modified = _diff_snapshots(before_files, after_files)
    return {
        "label": label,
        "profile_id": profile_id,
        "profile_name": capture.get("profile") or profile_id,
        "sandbox": (res.get("thread") or {}).get("sandbox") or sandbox,
        "elapsed_s": elapsed,
        "capture_method": capture.get("method") or "",
        "wire_changed": (before_base != after_base) or (before_dev != after_dev),
        "before_base_chars": len(before_base),
        "after_base_chars": len(after_base),
        "before_developer_chars": len(before_dev),
        "developer_chars": len(after_dev),
        "base_chars": len(after_base),
        "developer_preview": _preview(after_dev),
        "base_preview": _preview(after_base),
        "modified_files": modified,
        "reply_excerpt": _preview(res.get("reply") or "", limit=180),
        "status": res.get("status") or "",
    }


def _print_report(report: dict[str, Any]) -> None:
    print(f"PromptHelper pre-conversation injection test (mode={report['mode']}, profile={report['profile']})")
    print(f"Proxy:  {report['proxy']}")
    print(f"Prompt: {report['prompt']}")
    print("")
    for key, title in (("baseline", "ARM A - baseline"), ("injected", "ARM B - injected")):
        arm = report[key]
        print(f"[{title}]")
        print(f"  profile:     {arm['profile_id']} ({arm['profile_name']})")
        print(f"  sandbox:     {arm['sandbox']}")
        print(f"  wire frame:  {arm['capture_method']}  changed={arm['wire_changed']}")
        print(f"    baseInstructions:      {arm['before_base_chars']} -> {arm['after_base_chars']} chars")
        print(f"    developerInstructions: {arm['before_developer_chars']} -> {arm['developer_chars']} chars")
        if arm["developer_chars"]:
            print(f"    dev preview:           {arm['developer_preview']}")
        print(f"  files edited: {len(arm['modified_files'])} {arm['modified_files']}")
        print(f"  elapsed:      {arm['elapsed_s']}s")
        print(f"  reply:        {arm['reply_excerpt']}")
        print("")
    if report["mode"] == "mock":
        print("Note: Mock mode verifies real prompt_proxy.py wire injection at zero API cost.")
        print("      If you have Codex signed in locally, re-run with --live to compare model behavior.")
    if report.get("temp_dir"):
        print(f"Temp directory kept at: {report['temp_dir']}")


def run_test(args: argparse.Namespace) -> tuple[int, dict[str, Any]]:
    mode = "live" if args.live else "mock"
    timeout = args.timeout if args.timeout is not None else (120.0 if args.live else 30.0)
    proxy_exe = (COMPANION_DIR / "prompt_proxy.py").resolve()
    if not proxy_exe.is_file():
        raise FileNotFoundError(f"Missing prompt_proxy.py at {proxy_exe}")

    if args.live:
        real_codex = discover_codex_executable()
        model = args.model or None
    else:
        real_codex = ""
        model = "mock-codex"

    tmp_root = Path(tempfile.mkdtemp(prefix="prompthelper-try-"))
    runner: CompanionRunner | None = None
    try:
        data_dir = tmp_root / "data"
        ws_a = tmp_root / "ws-baseline"
        ws_b = tmp_root / "ws-injected"
        codex_home = tmp_root / "codex-home"
        for d in (data_dir, ws_a, ws_b, codex_home):
            d.mkdir(parents=True, exist_ok=True)
        if BLOCKS_JSON.is_file():
            shutil.copy2(BLOCKS_JSON, data_dir / "native-blocks.json")
        (ws_a / "app.py").write_text(SAMPLE_APP_PY, encoding="utf-8")
        (ws_b / "app.py").write_text(SAMPLE_APP_PY, encoding="utf-8")

        if not args.live:
            mock_script = tmp_root / "mock_app_server.py"
            mock_script.write_text(MOCK_BACKEND_PY, encoding="utf-8")
            real_codex = str(mock_script)

        store = CompanionStore(data_dir, codex_home=codex_home)
        store.upsert_project(str(ws_a), name="ws-baseline")
        store.upsert_project(str(ws_b), name="ws-injected")
        injected_profile_id, injected_sandbox = _prepare_injected_profile(store, args.profile)

        baseline_profile_id = WORK_PROFILE_ID if (data_dir / "native-blocks.json").is_file() else "default"
        runner = CompanionRunner(
            store,
            proxy_exe=proxy_exe,
            real_codex_exe=real_codex,
            codex_home=codex_home,
        )

        baseline = _run_arm(
            runner,
            store,
            label="baseline",
            workspace=ws_a,
            profile_id=baseline_profile_id,
            sandbox="workspace-write",
            prompt=args.prompt,
            timeout=timeout,
            model=model,
        )
        injected = _run_arm(
            runner,
            store,
            label="injected",
            workspace=ws_b,
            profile_id=injected_profile_id,
            sandbox=injected_sandbox,
            prompt=args.prompt,
            timeout=timeout,
            model=model,
        )

        report: dict[str, Any] = {
            "ok": bool(injected["wire_changed"]),
            "mode": mode,
            "profile": args.profile,
            "proxy": str(proxy_exe),
            "prompt": args.prompt,
            "baseline": baseline,
            "injected": injected,
            "temp_dir": str(tmp_root) if args.keep_temp else None,
        }
        return (0 if report["ok"] else 1), report
    finally:
        if runner is not None:
            runner.close()
        if not args.keep_temp:
            shutil.rmtree(tmp_root, ignore_errors=True)


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Run a standalone pre-conversation prompt injection A/B check via prompt_proxy.py."
    )
    parser.add_argument(
        "--live",
        action="store_true",
        help="Run both arms against your local signed-in codex binary instead of the built-in mock server.",
    )
    parser.add_argument(
        "--profile",
        choices=("goal-dialogue", "goal-delegated", "audit"),
        default="goal-dialogue",
        help="Profile to inject in Arm B (default: goal-dialogue).",
    )
    parser.add_argument(
        "--prompt",
        default=DEFAULT_PROMPT,
        help="Prompt sent to both arms.",
    )
    parser.add_argument(
        "--model",
        default="",
        help="Optional model override for --live mode.",
    )
    parser.add_argument(
        "--timeout",
        type=float,
        default=None,
        help="Per-arm timeout in seconds (default: 30 mock / 120 live).",
    )
    parser.add_argument(
        "--json",
        action="store_true",
        help="Print structured JSON output.",
    )
    parser.add_argument(
        "--keep-temp",
        action="store_true",
        help="Keep temporary workspaces and data directory for manual inspection.",
    )
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    _configure_stdio_utf8()
    args = parse_args(argv)
    try:
        code, report = run_test(args)
    except Exception as exc:
        if args.json:
            print(json.dumps({"ok": False, "error": str(exc)}, ensure_ascii=False, indent=2))
        else:
            print(f"ERROR: {exc}", file=sys.stderr)
        return 1
    if args.json:
        print(json.dumps(report, ensure_ascii=False, indent=2))
    else:
        _print_report(report)
    return code


if __name__ == "__main__":
    raise SystemExit(main())
