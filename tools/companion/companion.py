"""CLI entrypoint for PromptHelper Companion (serve / status / stop)."""
from __future__ import annotations

import argparse
from http.client import HTTPConnection
import json
import os
from pathlib import Path
import secrets
import signal
import sys
import time

from companion_runner import CompanionRunner
from companion_server import CompanionHTTPServer
from companion_store import CompanionStore

DEFAULT_PORT = 18765


def default_data_root() -> Path:
    env = os.environ.get("PROMPT_HELPER_DATA_ROOT")
    if env:
        return Path(env).resolve()
    # Prefer the sibling data/ folder when bundled inside a PromptHelper package
    here = Path(__file__).resolve()
    for parent in (here.parent, here.parent.parent):
        if (parent / "prompt-proxy.exe").exists():
            return (parent / "data").resolve()
    return (Path.cwd() / "outputs" / "PromptHelper-无控制台版" / "data").resolve()


def default_proxy_exe(data_root: Path) -> Path:
    env = os.environ.get("PROMPT_HELPER_PROXY_EXE")
    if env:
        return Path(env).resolve()
    candidates = [
        data_root.parent / "prompt-proxy.exe",
        Path(__file__).resolve().parent / "prompt-proxy.exe",
        Path.cwd() / "outputs" / "PromptHelper-无控制台版" / "prompt-proxy.exe",
    ]
    for c in candidates:
        if c.exists():
            return c.resolve()
    raise FileNotFoundError("Could not locate prompt-proxy.exe; specify --proxy-exe")


def state_file_path(data_root: Path) -> Path:
    return data_root / "companion-runtime" / "server.json"


def cmd_serve(args: argparse.Namespace) -> int:
    data_root = Path(args.data_root).resolve() if args.data_root else default_data_root()
    proxy_exe = Path(args.proxy_exe).resolve() if args.proxy_exe else default_proxy_exe(data_root)
    codex_home = Path(args.codex_home).resolve() if args.codex_home else None
    default_static = Path(__file__).resolve().parent / "static"
    static_dir = Path(args.static_dir).resolve() if args.static_dir else (default_static if default_static.exists() else None)

    store = CompanionStore(data_root, codex_home=codex_home)
    recovered = store.recover_incomplete_threads()
    runner = CompanionRunner(
        store,
        proxy_exe=proxy_exe,
        real_codex_exe=args.real_codex,
        codex_home=codex_home,
    )
    token = args.token or secrets.token_urlsafe(24)
    try:
        server = CompanionHTTPServer(
            ("127.0.0.1", args.port),
            store,
            runner,
            token=token,
            static_dir=static_dir,
        )
    except OSError:
        if args.port == 0:
            raise
        server = CompanionHTTPServer(
            ("127.0.0.1", 0),
            store,
            runner,
            token=token,
            static_dir=static_dir,
        )
    sf = state_file_path(data_root)
    sf.parent.mkdir(parents=True, exist_ok=True)
    info = {
        "host": "127.0.0.1",
        "port": server.server_port,
        "pid": os.getpid(),
        "token": token,
        "data_root": str(data_root),
        "started_at": time.time(),
        "recovered_threads": recovered,
    }
    sf.write_text(json.dumps(info, ensure_ascii=True, indent=2), encoding="utf-8")

    def handle_sig(_signum, _frame):
        server.shutdown_event.set()
        server.shutdown()

    signal.signal(signal.SIGINT, handle_sig)
    if hasattr(signal, "SIGTERM"):
        signal.signal(signal.SIGTERM, handle_sig)

    if sys.stdout is not None:
        try:
            print(json.dumps({"listening": f"http://127.0.0.1:{server.server_port}", "pid": os.getpid(), "data_root": str(data_root)}, ensure_ascii=False), flush=True)
        except OSError:
            pass
    try:
        server.serve_forever(poll_interval=0.25)
    finally:
        server.server_close()
        runner.close()
        try:
            if sf.exists():
                existing = json.loads(sf.read_text(encoding="utf-8"))
                if existing.get("pid") == os.getpid():
                    sf.unlink(missing_ok=True)
        except OSError:
            pass
    return 0


def _read_server_info(data_root: Path) -> dict:
    sf = state_file_path(data_root)
    if not sf.exists():
        raise FileNotFoundError(f"Companion server state not found: {sf}")
    return json.loads(sf.read_text(encoding="utf-8"))


def cmd_status(args: argparse.Namespace) -> int:
    data_root = Path(args.data_root).resolve() if args.data_root else default_data_root()
    info = _read_server_info(data_root)
    conn = HTTPConnection("127.0.0.1", int(info["port"]), timeout=5)
    try:
        conn.request("GET", "/api/health", headers={"X-Companion-Token": info["token"]})
        resp = conn.getresponse()
        body = resp.read().decode("utf-8")
        print(body)
        return 0 if resp.status == 200 else 1
    finally:
        conn.close()


def cmd_stop(args: argparse.Namespace) -> int:
    data_root = Path(args.data_root).resolve() if args.data_root else default_data_root()
    info = _read_server_info(data_root)
    conn = HTTPConnection("127.0.0.1", int(info["port"]), timeout=5)
    try:
        payload = json.dumps({"action": "stop"}).encode("utf-8")
        conn.request(
            "POST",
            "/api/control",
            body=payload,
            headers={
                "Content-Type": "application/json",
                "X-Companion-Token": info["token"],
            },
        )
        resp = conn.getresponse()
        print(resp.read().decode("utf-8"))
        return 0 if resp.status == 200 else 1
    finally:
        conn.close()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="PromptHelper Companion Local Service")
    parser.add_argument("--data-root", help="Shared PromptHelper data directory")
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_serve = sub.add_parser("serve", help="Start local 127.0.0.1 HTTP/SSE companion service")
    p_serve.add_argument("--port", type=int, default=DEFAULT_PORT)
    p_serve.add_argument("--proxy-exe", help="Path to prompt-proxy.exe")
    p_serve.add_argument("--real-codex", help="Override official codex.exe path")
    p_serve.add_argument("--codex-home", help="Override CODEX_HOME (defaults to ~/.codex)")
    p_serve.add_argument("--static-dir", help="Static UI directory for /")
    p_serve.add_argument("--token", help="Override X-Companion-Token")
    p_serve.set_defaults(func=cmd_serve)

    p_status = sub.add_parser("status", help="Query running companion service health")
    p_status.set_defaults(func=cmd_status)

    p_stop = sub.add_parser("stop", help="Stop running companion service cleanly")
    p_stop.set_defaults(func=cmd_stop)

    args = parser.parse_args(argv)
    return int(args.func(args))


if __name__ == "__main__":
    raise SystemExit(main())
