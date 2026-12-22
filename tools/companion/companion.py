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
import tempfile
import threading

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
    legacy = Path.cwd() / "outputs" / "PromptHelper-无控制台版" / "data"
    if legacy.exists():
        return legacy.resolve()
    return (Path.cwd() / ".local" / "data").resolve()


def default_proxy_exe(data_root: Path) -> Path:
    env = os.environ.get("PROMPT_HELPER_PROXY_EXE")
    if env:
        return Path(env).resolve()
    here = Path(__file__).resolve().parent
    candidates = [
        data_root.parent / "prompt-proxy.exe",
        here / "prompt-proxy.exe",
        Path.cwd() / "outputs" / "PromptHelper-无控制台版" / "prompt-proxy.exe",
        here / "prompt_proxy.py",
    ]
    for c in candidates:
        if c.exists():
            return c.resolve()
    raise FileNotFoundError("Could not locate prompt_proxy.py or prompt-proxy.exe; specify --proxy-exe")


def state_file_path(data_root: Path) -> Path:
    return data_root / "companion-runtime" / "server.json"


def pid_alive(pid: int) -> bool:
    if pid <= 0:
        return False
    if os.name == "nt":
        import ctypes
        kernel = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel.OpenProcess.restype = ctypes.c_void_p
        kernel.CloseHandle.argtypes = [ctypes.c_void_p]
        kernel.GetExitCodeProcess.argtypes = [ctypes.c_void_p, ctypes.POINTER(ctypes.c_ulong)]
        handle = kernel.OpenProcess(0x1000, False, pid)
        if not handle:
            return ctypes.get_last_error() == 5
        code = ctypes.c_ulong()
        try:
            return bool(kernel.GetExitCodeProcess(handle, ctypes.byref(code))) and code.value == 259
        finally:
            kernel.CloseHandle(handle)
    try:
        os.kill(pid, 0)
        return True
    except PermissionError:
        return True
    except ProcessLookupError:
        return False


def healthy_server(data_root: Path, timeout: float = 0.8) -> dict | None:
    try:
        info = json.loads(state_file_path(data_root).read_text(encoding="utf-8"))
        if not pid_alive(int(info["pid"])):
            return None
        if os.path.normcase(str(Path(info["data_root"]).resolve())) != os.path.normcase(str(data_root.resolve())):
            return None
        conn = HTTPConnection("127.0.0.1", int(info["port"]), timeout=timeout)
        try:
            conn.request("GET", "/api/health", headers={"X-Companion-Token": info["token"]})
            response = conn.getresponse()
            if response.status == 200 and json.loads(response.read()).get("ok"):
                return info
        finally:
            conn.close()
    except (OSError, ValueError, KeyError, TypeError):
        pass
    return None


class InstanceLock:
    def __init__(self, data_root: Path):
        path = state_file_path(data_root).with_name("server.lock")
        path.parent.mkdir(parents=True, exist_ok=True)
        self.file = open(path, "a+b")
        if self.file.seek(0, os.SEEK_END) == 0:
            self.file.write(b"0")
            self.file.flush()

    def acquire(self) -> bool:
        try:
            self.file.seek(0)
            if os.name == "nt":
                import msvcrt
                msvcrt.locking(self.file.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(self.file.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
            return True
        except OSError:
            return False

    def close(self) -> None:
        self.file.close()


def atomic_write_state(path: Path, info: dict) -> None:
    fd, name = tempfile.mkstemp(prefix="server-", suffix=".tmp", dir=path.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(info, f, ensure_ascii=True, indent=2)
        os.replace(name, path)
    finally:
        if os.path.exists(name):
            os.unlink(name)


def cmd_serve(args: argparse.Namespace) -> int:
    data_root = Path(args.data_root).resolve() if args.data_root else default_data_root()
    # The lock owns recovery, binding and state publication for this data root.
    lock = InstanceLock(data_root)
    server: CompanionHTTPServer | None = None
    runner: CompanionRunner | None = None
    sf = state_file_path(data_root)
    try:
        deadline = time.monotonic() + 12.0
        while not lock.acquire():
            if healthy_server(data_root):
                return 0
            if time.monotonic() >= deadline:
                raise RuntimeError("Companion instance lock is held but service did not become healthy")
            time.sleep(0.1)
        if healthy_server(data_root):
            return 0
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
        atomic_write_state(sf, info)

        def handle_sig(_signum, _frame):
            assert server is not None
            server.shutdown_event.set()
            threading.Thread(target=server.shutdown, daemon=True).start()

        signal.signal(signal.SIGINT, handle_sig)
        if hasattr(signal, "SIGTERM"):
            signal.signal(signal.SIGTERM, handle_sig)
        if hasattr(signal, "SIGBREAK"):
            signal.signal(signal.SIGBREAK, handle_sig)

        if sys.stdout is not None:
            try:
                print(json.dumps({"listening": f"http://127.0.0.1:{server.server_port}", "pid": os.getpid(), "data_root": str(data_root)}, ensure_ascii=False), flush=True)
            except OSError:
                pass
        server.serve_forever(poll_interval=0.25)
    finally:
        if server is not None:
            try:
                server.server_close()
            except Exception:
                pass
        if runner is not None:
            try:
                runner.close()
            except Exception:
                pass
        try:
            if sf.exists():
                existing = json.loads(sf.read_text(encoding="utf-8"))
                if existing.get("pid") == os.getpid():
                    sf.unlink(missing_ok=True)
        except (OSError, ValueError):
            pass
        lock.close()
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
