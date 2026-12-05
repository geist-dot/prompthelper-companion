"""Local 127.0.0.1 HTTP + SSE server for PromptHelper Companion."""
from __future__ import annotations

import ctypes
from ctypes import wintypes
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import secrets
import threading
import time
from typing import Any
from urllib.parse import parse_qs, urlparse

from companion_runner import CompanionRunner
from companion_store import CompanionStore

DEFAULT_ACCENT_COLOR = "#EA005E"


def read_windows_accent_color() -> str:
    if os.name != "nt":
        return DEFAULT_ACCENT_COLOR
    try:
        import winreg
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Microsoft\Windows\DWM") as key:
            val, _ = winreg.QueryValueEx(key, "AccentColor")
            v = int(val) & 0xFFFFFFFF
            r, g, b = v & 0xFF, (v >> 8) & 0xFF, (v >> 16) & 0xFF
            return f"#{r:02X}{g:02X}{b:02X}"
    except OSError:
        return DEFAULT_ACCENT_COLOR

CONTENT_TYPES = {
    ".html": "text/html; charset=utf-8",
    ".js": "text/javascript; charset=utf-8",
    ".css": "text/css; charset=utf-8",
    ".json": "application/json; charset=utf-8",
    ".svg": "image/svg+xml",
}


class WindowResizer:
    WIDTHS = {"compact": 320, "wide": 640, "dev": 340}

    def __init__(self):
        self._lock = threading.Lock()
        self._generation = 0
        if os.name == "nt":
            try:
                # Per-Monitor V2 DPI awareness so GetWindowRect/SetWindowPos use exact physical pixels
                ctypes.windll.user32.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4))
            except Exception:
                try:
                    ctypes.windll.shcore.SetProcessDpiAwareness(2)
                except Exception:
                    pass

    def _find_window(self):
        if os.name != "nt":
            return None
        user32 = ctypes.windll.user32
        hwnd = None
        title = ctypes.create_unicode_buffer(1024)

        @ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
        def visit(handle, _):
            nonlocal hwnd
            handle = wintypes.HWND(handle)
            if user32.IsWindowVisible(handle) and user32.GetWindowTextW(handle, title, len(title)):
                if any(name in title.value for name in ("PromptHelper Companion", "Codex 副手")):
                    hwnd = handle
                    return False
            return True

        user32.EnumWindows(visit, 0)
        rect, work = wintypes.RECT(), wintypes.RECT()
        if hwnd is None or not user32.GetWindowRect(hwnd, ctypes.byref(rect)):
            return None
        if not user32.SystemParametersInfoW(0x0030, 0, ctypes.byref(work), 0):  # SPI_GETWORKAREA
            return None
        dpi = 96
        try:
            got = int(user32.GetDpiForWindow(hwnd))
            if got >= 96:
                dpi = got
        except Exception:
            pass
        return hwnd, rect, work.right - work.left, dpi

    def resize(self, mode: str) -> dict[str, Any]:
        if not isinstance(mode, str) or mode not in self.WIDTHS:
            raise ValueError("mode must be compact, wide or dev")
        logical_width = self.WIDTHS[mode]
        width = logical_width
        with self._lock:
            self._generation += 1
            window = self._find_window()
            if window:
                hwnd, rect, available, dpi = window
                physical_target = round(logical_width * dpi / 96.0)
                width = min(physical_target, max(1, available - 24))
                threading.Thread(target=self._animate, args=(self._generation, hwnd, rect, width),
                                 daemon=True).start()
        return {"ok": True, "mode": mode, "width": width, "resized": window is not None}

    def _animate(self, generation, hwnd, rect, target):
        initial = rect.right - rect.left
        start = time.monotonic()
        for step in range(1, 13):
            t = step / 12
            time.sleep(max(0, start + 0.18 * t - time.monotonic()))
            width = round(initial + (target - initial) * t * t * (3 - 2 * t))
            with self._lock:
                if generation != self._generation:
                    return
                # SWP_NOZORDER | SWP_NOACTIVATE: preserve stacking and keyboard focus.
                if not ctypes.windll.user32.SetWindowPos(
                    hwnd, None, rect.right - width, rect.top, width, rect.bottom - rect.top, 0x0014
                ):
                    return


class CompanionHTTPServer(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = False

    def __init__(
        self,
        server_address: tuple[str, int],
        store: CompanionStore,
        runner: CompanionRunner,
        *,
        token: str | None = None,
        static_dir: Path | None = None,
    ):
        self.store = store
        self.runner = runner
        self.window_resizer = WindowResizer()
        self.token = token or secrets.token_urlsafe(24)
        self.static_dir = Path(static_dir).resolve() if static_dir else None
        self.started_at = time.time()
        self.shutdown_event = threading.Event()
        super().__init__(server_address, CompanionRequestHandler)


class CompanionRequestHandler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    server: CompanionHTTPServer  # type: ignore[assignment]

    def log_message(self, format: str, *args: Any) -> None:
        return

    def _valid_host(self) -> bool:
        host = (self.headers.get("Host") or "").strip().lower()
        return host.startswith("127.0.0.1:") or host == "127.0.0.1" or host.startswith("localhost:") or host == "localhost"

    def _valid_origin(self) -> bool:
        origin = (self.headers.get("Origin") or "").strip().lower()
        if not origin:
            return True
        port = self.server.server_port
        return origin in (f"http://127.0.0.1:{port}", f"http://localhost:{port}")

    def _valid_token(self) -> bool:
        supplied = (self.headers.get("X-Companion-Token") or "").strip()
        return secrets.compare_digest(supplied, self.server.token)

    def _send_json(self, data: Any, status: int = 200) -> None:
        body = json.dumps(data, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def _send_error_json(self, status: int, message: str) -> None:
        self._send_json({"error": message}, status=status)

    def _read_json_body(self) -> dict[str, Any]:
        length = int(self.headers.get("Content-Length") or "0")
        if length > 2 * 1024 * 1024:
            raise ValueError("Request body too large")
        raw = self.rfile.read(length) if length > 0 else b"{}"
        data = json.loads(raw.decode("utf-8"))
        if not isinstance(data, dict):
            raise ValueError("JSON body must be an object")
        return data

    def _guard(self, require_token: bool) -> bool:
        if not self._valid_host():
            self._send_error_json(HTTPStatus.FORBIDDEN, "Forbidden host")
            return False
        if not self._valid_origin():
            self._send_error_json(HTTPStatus.FORBIDDEN, "Cross-origin request rejected")
            return False
        if require_token and not self._valid_token():
            self._send_error_json(HTTPStatus.UNAUTHORIZED, "Missing or invalid X-Companion-Token")
            return False
        return True

    def _serve_index_or_static(self, rel_path: str) -> None:
        static_dir = self.server.static_dir
        if not static_dir or not static_dir.exists():
            placeholder = (
                "<!doctype html><html lang='zh-CN'><meta charset='utf-8'>"
                f"<meta name='companion-token' content='{self.server.token}'>"
                "<title>PromptHelper Companion API</title>"
                "<body style='font-family:sans-serif;background:#111113;color:#ededef;padding:24px'>"
                "<h3>PromptHelper Companion 服务已就绪</h3>"
                "<p>Step 1 本地服务运行正常。请通过 /api/bootstrap 或 Step 2 副手侧栏接入。</p>"
                "</body></html>"
            ).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(placeholder)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(placeholder)
            return

        target_rel = "index.html" if rel_path in ("", "/") else rel_path.lstrip("/")
        target = (static_dir / target_rel).resolve()
        if not str(target).startswith(str(static_dir)) or not target.is_file():
            self._send_error_json(404, "Not found")
            return
        raw = target.read_bytes()
        if target.name == "index.html":
            text = raw.decode("utf-8").replace("__COMPANION_TOKEN__", self.server.token)
            raw = text.encode("utf-8")
        ctype = CONTENT_TYPES.get(target.suffix.lower(), "application/octet-stream")
        self.send_response(200)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(raw)))
        self.send_header("Cache-Control", "no-store")
        if target.suffix.lower() == ".html":
            self.send_header("Content-Security-Policy", "default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; connect-src 'self'")
        self.end_headers()
        self.wfile.write(raw)

    def _handle_sse(self, query: dict[str, list[str]]) -> None:
        last_id = self.headers.get("Last-Event-ID")
        since = int(last_id) if (last_id and last_id.isdigit()) else int((query.get("since") or ["0"])[0])
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream; charset=utf-8")
        self.send_header("Cache-Control", "no-cache")
        self.send_header("Connection", "close")
        self.end_headers()
        deadline = time.monotonic() + 25.0
        try:
            while time.monotonic() < deadline and not self.server.shutdown_event.is_set():
                items = self.server.store.wait_for_events(since, timeout=min(5.0, max(0.2, deadline - time.monotonic())))
                if not items:
                    self.wfile.write(b": keepalive\n\n")
                    self.wfile.flush()
                    continue
                for ev in items:
                    since = ev["seq"]
                    chunk = (
                        f"id: {ev['seq']}\n"
                        f"event: {ev['type']}\n"
                        f"data: {json.dumps(ev, ensure_ascii=False)}\n\n"
                    ).encode("utf-8")
                    self.wfile.write(chunk)
                self.wfile.flush()
        except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError, OSError):
            return

    def do_GET(self) -> None:
        parsed = urlparse(self.path)
        path = parsed.path
        query = parse_qs(parsed.query)

        if path == "/" or not path.startswith("/api/"):
            if not self._guard(require_token=False):
                return
            self._serve_index_or_static(path)
            return

        if not self._guard(require_token=True):
            return

        store = self.server.store
        runner = self.server.runner
        try:
            if path == "/api/health":
                self._send_json(
                    {
                        "ok": True,
                        "paused": store.is_paused(),
                        "backend_running": runner.is_running(),
                        "started_at": self.server.started_at,
                    }
                )
            elif path == "/api/bootstrap":
                threads = store.list_threads(limit=30)
                self._send_json(
                    {
                        "ok": True,
                        "paused": store.is_paused(),
                        "backend_running": runner.is_running(),
                        "accent_color": read_windows_accent_color(),
                        "data_root": str(store.data_root),
                        "projects": store.list_projects(),
                        "profiles_settings": store.read_profiles_settings(),
                        "mode_config": store.get_mode_config(),
                        "permissions": store.get_permissions(),
                        "threads": threads,
                        "traces": store.list_traces(limit=30),
                        "artifacts": store.list_artifacts(limit=40),
                        "capture": store.read_capture(),
                    }
                )
            elif path == "/api/projects":
                self._send_json({"projects": store.list_projects()})
            elif path == "/api/profiles":
                self._send_json(store.read_profiles_settings())
            elif path == "/api/mode":
                self._send_json(store.get_mode_config())
            elif path == "/api/permissions":
                self._send_json(store.get_permissions())
            elif path == "/api/threads":
                self._send_json({"threads": store.list_threads(limit=50)})
            elif path.startswith("/api/threads/"):
                tid = path.removeprefix("/api/threads/").strip("/")
                rec = store.get_thread(tid)
                if not rec:
                    self._send_error_json(404, "Thread not found")
                    return
                self._send_json({"thread": rec, "binding": store.read_binding(tid), "traces": store.list_traces(limit=40, thread_id=tid)})
            elif path == "/api/traces":
                tid = (query.get("thread_id") or [None])[0]
                limit = int((query.get("limit") or ["40"])[0])
                self._send_json({"traces": store.list_traces(limit=limit, thread_id=tid)})
            elif path == "/api/capture":
                self._send_json({"capture": store.read_capture()})
            elif path == "/api/models":
                self._send_json({"models": runner.list_models()})
            elif path == "/api/account":
                self._send_json(runner.check_account())
            elif path == "/api/events":
                self._handle_sse(query)
            else:
                self._send_error_json(404, "Unknown endpoint")
        except Exception as exc:
            self._send_error_json(400, str(exc))

    def do_POST(self) -> None:
        if not self._guard(require_token=True):
            return
        parsed = urlparse(self.path)
        path = parsed.path
        store = self.server.store
        runner = self.server.runner
        try:
            body = self._read_json_body()
            if path == "/api/projects":
                proj = store.upsert_project(body.get("path", ""), body.get("name"))
                self._send_json({"project": proj}, status=201)
            elif path == "/api/threads":
                res = runner.start_thread(
                    project=body.get("project", ""),
                    prompt=body.get("prompt", ""),
                    profile_id=body.get("profile_id"),
                    origin=body.get("origin"),
                    sandbox=body.get("sandbox"),
                    approval_policy=body.get("approval_policy"),
                    model=body.get("model"),
                    title=body.get("title"),
                    actor=body.get("actor", "antigravity"),
                    wait=bool(body.get("wait", True)),
                    timeout=float(body.get("timeout", 180.0)),
                )
                self._send_json(res, status=201)
            elif path.startswith("/api/threads/") and path.endswith("/turns"):
                tid = path.removeprefix("/api/threads/").removesuffix("/turns").strip("/")
                res = runner.continue_thread(
                    thread_id=tid,
                    prompt=body.get("prompt", ""),
                    actor=body.get("actor", "antigravity"),
                    wait=bool(body.get("wait", True)),
                    timeout=float(body.get("timeout", 180.0)),
                )
                self._send_json(res)
            elif path.startswith("/api/threads/") and path.endswith("/interrupt"):
                tid = path.removeprefix("/api/threads/").removesuffix("/interrupt").strip("/")
                res = runner.interrupt_thread(tid)
                self._send_json(res)
            elif path == "/api/window":
                self._send_json(self.server.window_resizer.resize(body.get("mode")))
            elif path == "/api/estop":
                store.set_paused(True)
                interrupted = []
                for tid in store.interruptible_thread_ids():
                    try:
                        runner.interrupt_thread(tid)
                    except Exception:
                        continue
                    interrupted.append(tid)
                store.add_trace("system", "紧急急停：已中断并暂停 Codex 介入")
                self._send_json({"ok": True, "paused": True, "interrupted": interrupted})
            elif path == "/api/control":
                action = body.get("action")
                if action == "pause":
                    store.set_paused(True)
                    store.add_trace("user", "已暂停 Codex 副手介入", "paused")
                    self._send_json({"paused": True})
                elif action == "resume":
                    store.set_paused(False)
                    store.add_trace("user", "已恢复 Codex 副手介入", "active")
                    self._send_json({"paused": False})
                elif action == "resolve_unknown":
                    tid = body.get("thread_id", "")
                    rec = store.get_thread(tid)
                    if not rec or rec["state"] != "outcome_unknown":
                        raise ValueError("Thread is not in outcome_unknown state")
                    updated = store.update_thread(tid, state="idle", error_note="Reviewed by user")
                    store.add_trace("user", "已核查并解除异常挂起状态", tid[:12], thread_id=tid)
                    self._send_json({"thread": updated})
                elif action == "stop":
                    self._send_json({"stopping": True})
                    self.server.shutdown_event.set()
                    threading.Thread(target=self.server.shutdown, daemon=True).start()
                else:
                    raise ValueError(f"Unknown control action: {action}")
            else:
                self._send_error_json(404, "Unknown endpoint")
        except Exception as exc:
            self._send_error_json(400, str(exc))

    def do_PUT(self) -> None:
        if not self._guard(require_token=True):
            return
        path = urlparse(self.path).path
        store = self.server.store
        try:
            body = self._read_json_body()
            if path == "/api/profiles":
                saved = store.write_profiles_settings(body)
                self._send_json(saved)
            elif path == "/api/mode":
                saved = store.set_mode_config(body)
                self._send_json(saved)
            elif path == "/api/permissions":
                saved = store.set_permissions(body)
                self._send_json(saved)
            else:
                self._send_error_json(404, "Unknown endpoint")
        except Exception as exc:
            self._send_error_json(400, str(exc))

    def do_DELETE(self) -> None:
        if not self._guard(require_token=True):
            return
        path = urlparse(self.path).path
        store = self.server.store
        try:
            if path.startswith("/api/projects/"):
                pid = path.removeprefix("/api/projects/").strip("/")
                deleted = store.delete_project(pid)
                self._send_json({"deleted": deleted, "id": pid})
            else:
                self._send_error_json(404, "Unknown endpoint")
        except Exception as exc:
            self._send_error_json(400, str(exc))
