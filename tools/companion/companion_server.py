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
import socketserver
import threading
import time
from typing import Any
from urllib.parse import parse_qs, urlparse

from companion_align import AlignmentManager
from companion_icon import apply_window_icon
from companion_runner import CompanionRunner
from companion_store import inspect_project_context, empty_context_state, CompanionStore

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
                if any(name in title.value for name in ("PromptHelper Companion", "Codex 副手", "DeepSeek 应急副手")):
                    hwnd = handle
                    return False
            return True

        user32.EnumWindows(visit, 0)
        rect, work = wintypes.RECT(), wintypes.RECT()
        if hwnd is None or not user32.GetWindowRect(hwnd, ctypes.byref(rect)):
            return None
        got_work = False
        try:
            class MONITORINFO(ctypes.Structure):
                _fields_ = [
                    ("cbSize", wintypes.DWORD),
                    ("rcMonitor", wintypes.RECT),
                    ("rcWork", wintypes.RECT),
                    ("dwFlags", wintypes.DWORD),
                ]

            user32.MonitorFromWindow.argtypes = (wintypes.HWND, wintypes.DWORD)
            user32.MonitorFromWindow.restype = wintypes.HMONITOR
            user32.GetMonitorInfoW.argtypes = (wintypes.HMONITOR, ctypes.c_void_p)
            user32.GetMonitorInfoW.restype = wintypes.BOOL
            hmon = user32.MonitorFromWindow(hwnd, 2)  # MONITOR_DEFAULTTONEAREST
            if hmon:
                mi = MONITORINFO()
                mi.cbSize = ctypes.sizeof(MONITORINFO)
                if user32.GetMonitorInfoW(hmon, ctypes.byref(mi)):
                    work = mi.rcWork
                    got_work = True
        except Exception:
            got_work = False
        if not got_work and not user32.SystemParametersInfoW(0x0030, 0, ctypes.byref(work), 0):  # SPI_GETWORKAREA
            return None
        dpi = 96
        try:
            got = int(user32.GetDpiForWindow(hwnd))
            if got >= 96:
                dpi = got
        except Exception:
            pass
        return hwnd, rect, work, dpi

    def resize(self, mode: str) -> dict[str, Any]:
        if not isinstance(mode, str) or mode not in self.WIDTHS:
            raise ValueError("mode must be compact, wide or dev")
        logical_width = self.WIDTHS[mode]
        width = logical_width
        with self._lock:
            self._generation += 1
            window = self._find_window()
            if window:
                hwnd, rect, work, dpi = window
                available = max(1, work.right - work.left)
                physical_target = round(logical_width * dpi / 96.0)
                width = min(physical_target, max(1, available - 24))
                threading.Thread(target=self._animate, args=(self._generation, hwnd, rect, work, width),
                                 daemon=True).start()
        return {"ok": True, "mode": mode, "width": width, "resized": window is not None}

    def _animate(self, generation, hwnd, rect, work, target):
        initial = rect.right - rect.left
        start = time.monotonic()
        for step in range(1, 13):
            t = step / 12
            time.sleep(max(0, start + 0.18 * t - time.monotonic()))
            width = round(initial + (target - initial) * t * t * (3 - 2 * t))
            left = max(work.left, min(rect.right - width, work.right - width))
            with self._lock:
                if generation != self._generation:
                    return
                # SWP_NOZORDER | SWP_NOACTIVATE: preserve stacking and keyboard focus.
                if not ctypes.windll.user32.SetWindowPos(
                    hwnd, None, left, rect.top, width, rect.bottom - rect.top, 0x0014
                ):
                    return

    @staticmethod
    def _hex_to_colorref(hex_color: str | None) -> int | None:
        if not isinstance(hex_color, str):
            return None
        s = hex_color.strip().lstrip("#")
        if len(s) != 6:
            return None
        try:
            r = int(s[0:2], 16)
            g = int(s[2:4], 16)
            b = int(s[4:6], 16)
        except ValueError:
            return None
        return (b << 16) | (g << 8) | r

    def set_chrome_theme(
        self,
        caption: str | None = None,
        border: str | None = None,
        text: str | None = None,
        dark: bool | None = None,
        icon_cache: Path | None = None,
    ) -> dict[str, Any]:
        if os.name != "nt":
            return {"ok": True, "applied": False}
        window = self._find_window()
        if not window:
            return {"ok": True, "applied": False}
        hwnd = window[0]
        applied = False
        try:
            if icon_cache is not None and border:
                if apply_window_icon(hwnd, border, icon_cache):
                    applied = True
                    # Publish only validated native theme values for the tray.
                    colors = (border, caption, text)
                    if all(self._hex_to_colorref(c) is not None for c in colors):
                        theme = " ".join(c.strip().lstrip("#").upper() for c in colors)
                        marker = icon_cache / "active.txt"
                        try:
                            if not marker.exists() or marker.read_text(encoding="ascii") != theme:
                                tmp = marker.with_suffix(f".{threading.get_ident()}.tmp")
                                tmp.write_text(theme, encoding="ascii")
                                tmp.replace(marker)
                        except OSError:
                            pass
            dwmapi = ctypes.windll.dwmapi
            if dark is not None:
                val = ctypes.c_int(1 if dark else 0)
                dwmapi.DwmSetWindowAttribute(hwnd, 20, ctypes.byref(val), ctypes.sizeof(val))
            cap_ref = self._hex_to_colorref(caption)
            if cap_ref is not None:
                val = ctypes.c_uint(cap_ref)
                if dwmapi.DwmSetWindowAttribute(hwnd, 35, ctypes.byref(val), ctypes.sizeof(val)) == 0:
                    applied = True
            brd_ref = self._hex_to_colorref(border)
            if brd_ref is not None:
                val = ctypes.c_uint(brd_ref)
                dwmapi.DwmSetWindowAttribute(hwnd, 34, ctypes.byref(val), ctypes.sizeof(val))
            txt_ref = self._hex_to_colorref(text)
            if txt_ref is not None:
                val = ctypes.c_uint(txt_ref)
                dwmapi.DwmSetWindowAttribute(hwnd, 36, ctypes.byref(val), ctypes.sizeof(val))
        except Exception:
            pass
        return {"ok": True, "applied": applied}

    def control(self, action: str) -> dict[str, Any]:
        if os.name != "nt":
            return {"ok": True, "applied": False}
        window = self._find_window()
        if not window:
            return {"ok": True, "applied": False}
        hwnd = window[0]
        user32 = ctypes.windll.user32
        act = str(action or "").strip().lower()
        if act == "minimize":
            user32.ShowWindow(hwnd, 6)  # SW_MINIMIZE
            return {"ok": True, "applied": True, "action": "minimize"}
        if act == "maximize":
            is_zoomed = bool(user32.IsZoomed(hwnd))
            user32.ShowWindow(hwnd, 9 if is_zoomed else 3)  # SW_RESTORE : SW_MAXIMIZE
            return {"ok": True, "applied": True, "action": "restore" if is_zoomed else "maximize", "maximized": not is_zoomed}
        if act == "close":
            user32.PostMessageW(hwnd, 0x0010, 0, 0)  # WM_CLOSE
            return {"ok": True, "applied": True, "action": "close"}
        raise ValueError("action must be minimize, maximize or close")


class CompanionHTTPServer(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = False

    def server_bind(self) -> None:
        # Avoid socket.getfqdn() reverse-DNS stalls (15-30s on macOS runners) for loopback binds.
        socketserver.TCPServer.server_bind(self)
        host, port = self.server_address[:2]
        self.server_name = str(host)
        self.server_port = int(port)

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
        self.align = AlignmentManager(store.data_root)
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

    def _handle_dsh_event(self, store: CompanionStore, body: dict[str, Any]) -> dict[str, Any]:
        ev_type = str(body.get("type") or "").strip().lower()
        session_id = str(body.get("session_id") or "").strip()
        job_id = str(body.get("job_id") or "").strip()
        tid = str(body.get("thread_id") or "").strip()
        if not tid:
            raw_id = session_id or job_id or "default"
            tid = raw_id if raw_id.startswith("dsh-") else f"dsh-{raw_id[:16]}"
        cwd = str(body.get("cwd") or "").strip()
        model = str(body.get("model") or "deepseek-flash").strip()
        effort = str(body.get("reasoning_effort") or "high").strip()
        prompt = str(body.get("prompt") or "").strip()

        def ensure_thread(state_val: str = "running") -> dict[str, Any]:
            rec = store.get_thread(tid)
            if rec:
                return rec
            title_src = prompt or (Path(cwd).name if cwd else "DeepSeek Harness 任务")
            return store.create_thread_record(
                thread_id=tid,
                project_id=None,
                project_path=cwd or str(store.data_root.parent),
                profile_id="dsh-auxiliary",
                profile_name=f"DSH · {model}",
                origin="deepseek",
                sandbox="dsh-sdk",
                approval_policy="never",
                model=model,
                title=title_src[:80],
                state=state_val,
                active_turn_id=job_id or None,
                last_prompt=prompt or None,
                last_reply="",
            )

        if ev_type == "job_start":
            rec = ensure_thread("running")
            store.update_thread(
                tid,
                state="running",
                active_turn_id=job_id or None,
                last_prompt=prompt or rec.get("last_prompt"),
                model=model,
                error_note=None,
            )
            store.update_dsh_state(
                active=True,
                state="running",
                thread_id=tid,
                session_id=session_id,
                job_id=job_id,
                cwd=cwd,
                model=model,
                reasoning_effort=effort,
                prompt=prompt,
                error="",
                event_count=0,
            )
            store.emit("stage_changed", {"thread_id": tid, "stage": "thinking", "detail": f"DSH 启动 · {model} ({effort})"})
            store.add_trace("codex", f"DeepSeek 接手执行：{prompt[:72] or Path(cwd).name}", f"{model} · {effort}", thread_id=tid)
        elif ev_type == "stage":
            ensure_thread("running")
            stage = str(body.get("stage") or "thinking").strip()
            detail = str(body.get("detail") or "").strip()
            store.emit("stage_changed", {"thread_id": tid, "stage": stage, "detail": detail})
            if body.get("event_count") is not None:
                store.update_dsh_state(event_count=int(body["event_count"]))
        elif ev_type == "delta":
            ensure_thread("running")
            delta = str(body.get("delta") or "")
            if delta:
                store.emit("delta", {"thread_id": tid, "delta": delta})
        elif ev_type == "artifact":
            ensure_thread("running")
            kind = str(body.get("kind") or "tool").strip()
            label = str(body.get("label") or "dsh-op").strip()
            detail = str(body.get("detail") or label).strip()
            status = str(body.get("status") or "done").strip()
            group_name = str(body.get("group_name") or "").strip()
            store.upsert_artifact(
                tid,
                kind,
                label,
                detail,
                status=status,
                group_name=group_name,
                ref_context=detail,
            )
        elif ev_type == "trace":
            ensure_thread("running")
            actor = str(body.get("actor") or "codex").strip()
            msg = str(body.get("msg") or "").strip()
            sub = str(body.get("sub") or "").strip()
            if msg:
                store.add_trace(actor, msg, sub, thread_id=tid)
        elif ev_type == "job_end":
            ensure_thread("idle")
            final_text = str(body.get("final_text") or "").strip()
            ev_count = int(body.get("event_count") or 0)
            store.update_thread(
                tid,
                state="idle",
                active_turn_id=None,
                last_reply=final_text,
                error_note=None,
            )
            store.update_dsh_state(
                active=False,
                state="idle",
                thread_id=tid,
                final_text=final_text,
                event_count=ev_count,
                error="",
            )
            if final_text:
                store.upsert_artifact(
                    tid,
                    "output",
                    "DSH 交付摘要",
                    final_text[:200],
                    status="done",
                    group_name="OUTPUT",
                    ref_context=final_text,
                )
            store.add_trace("codex", "DeepSeek Harness 执行完成，等待 Antigravity 验收", f"{ev_count} evt", thread_id=tid)
        elif ev_type == "job_error":
            ensure_thread("failed")
            err = str(body.get("error") or "DeepSeek Harness execution failed").strip()
            store.update_thread(tid, state="failed", active_turn_id=None, error_note=err[:500])
            store.update_dsh_state(active=False, state="failed", thread_id=tid, error=err[:500])
            store.add_trace("system", f"DeepSeek 执行异常：{err[:120]}", "DSH ERROR", thread_id=tid)
        else:
            raise ValueError(f"Unknown dsh event type: {ev_type}")
        return {"ok": True, "thread_id": tid, "type": ev_type}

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
                eng = store.get_engine_config()
                self._send_json(
                    {
                        "ok": True,
                        "capabilities": ["align_handoff_v2"],
                        "codex_exe_ready": bool(getattr(runner, "real_codex_exe", None)),
                        "paused": store.is_paused(),
                        "engine": eng["engine"],
                        "engine_config": eng,
                        "backend_running": runner.is_running(),
                        "started_at": self.server.started_at,
                    }
                )
            elif path == "/api/bootstrap":
                latest_event_seq = store.latest_event_seq()
                primary = store.primary_thread()
                threads = [primary] if primary else []
                tid = primary["thread_id"] if primary else None
                self._send_json(
                    {
                        "ok": True,
                        "paused": store.is_paused(),
                        "engine_config": store.get_engine_config(),
                        "dsh_state": store.get_dsh_state(),
                        "backend_running": runner.is_running(),
                        "accent_color": read_windows_accent_color(),
                        "data_root": str(store.data_root),
                        "projects": store.list_projects(),
                        "profiles_settings": store.read_profiles_settings(),
                        "mode_config": store.get_mode_config(),
                        "permissions": store.get_permissions(),
                        "threads": threads,
                        "threads_count": store.count_threads(),
                        "traces": store.list_traces(limit=30, thread_id=tid) if tid else [],
                        "artifacts": store.list_artifacts(limit=40, thread_id=tid) if tid else [],
                        "context_state": store.get_context_state(),
                        "capture": store.read_capture(),
                        "latest_event_seq": latest_event_seq,
                        "server_started_at": self.server.started_at,
                    }
                )
            elif path == "/api/context":
                _, project_path = store.resolve_project((query.get("project") or [""])[0])
                context = empty_context_state()
                context.update(inspect_project_context(project_path), project_path=project_path,
                               project_name=Path(project_path).name or project_path, mode="synced", updated_at=time.time())
                self._send_json({"ok": True, "context": context})
            elif path == "/api/engine":
                self._send_json({"engine_config": store.get_engine_config(), "dsh_state": store.get_dsh_state()})
            elif path == "/api/align":
                limit = int((query.get("limit") or ["20"])[0])
                self._send_json({"tasks": self.server.align.list_tasks(limit=limit)})
            elif path.startswith("/api/align/"):
                aid = path.removeprefix("/api/align/").strip("/")
                self._send_json({"alignment": self.server.align.get_status(aid)})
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
                self._send_json({"thread": rec, "binding": store.read_binding(tid), "traces": store.list_traces(limit=40, thread_id=tid), "artifacts": store.list_artifacts(limit=40, thread_id=tid)})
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
                align_task_id = body.get("align_task_id")
                prompt = body.get("prompt", "")
                resolved_profile = store.find_profile(body.get("profile_id"))
                is_audit = resolved_profile["id"] == "builtin-audit"
                launch_id = None
                tid = None
                if align_task_id:
                    _, project_path = store.resolve_project(body.get("project", ""))
                    _, prompt, launch_id = self.server.align.claim_launch(align_task_id, project_path, prompt, is_audit=is_audit, ttl_seconds=max(300.0, float(body.get("timeout", 180.0)) + 60.0))
                try:
                    res = runner.start_thread(
                        project=body.get("project", ""), prompt=prompt,
                        profile_id=resolved_profile["id"], origin=body.get("origin"),
                        sandbox=body.get("sandbox"), approval_policy=body.get("approval_policy"),
                        model=body.get("model"), title=body.get("title"),
                        actor=body.get("actor", "antigravity"), wait=bool(body.get("wait", True)),
                        timeout=float(body.get("timeout", 180.0)),
                    )
                    tid = (res.get("thread") or {}).get("thread_id")
                    if res.get("status") == "failed":
                        raise RuntimeError(str(res.get("error") or "Thread start failed"))
                    if align_task_id:
                        self.server.align.commit_launch(align_task_id, launch_id, thread_id=tid, is_audit=is_audit)
                except Exception as exc:
                    if align_task_id:
                        self.server.align.abort_launch(align_task_id, launch_id, error=str(exc), thread_id=tid)
                    raise
                if align_task_id:
                    store.add_trace("system", "ALIGN // \u5df2\u7ed1\u5b9a\u5ba1\u67e5\u7ebf\u7a0b" if is_audit else "ALIGN // \u5df2\u7ed1\u5b9a\u5b9e\u65bd\u7ebf\u7a0b", f"{align_task_id} / {tid}")
                    res["align_task_id"] = align_task_id
                self._send_json(res, status=201)
            elif path.startswith("/api/threads/") and path.endswith("/turns"):
                tid = path.removeprefix("/api/threads/").removesuffix("/turns").strip("/")
                alignment = self.server.align.find_task_for_implementation_thread(tid)
                if alignment and alignment.get("phase") in ("audit_pending", "settled"):
                    raise ValueError("Implementation thread is locked while alignment task is in audit_pending or settled")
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
            elif path == "/api/window/control":
                self._send_json(self.server.window_resizer.control(body.get("action")))
            elif path == "/api/window/theme":
                self._send_json(
                    self.server.window_resizer.set_chrome_theme(
                        caption=body.get("caption"),
                        border=body.get("border"),
                        text=body.get("text"),
                        dark=body.get("dark") if isinstance(body.get("dark"), bool) else None,
                        icon_cache=store.data_root / "companion-runtime" / "icons",
                    )
                )
            elif path == "/api/engine":
                prev = store.get_engine_config()
                req_engine = body.get("engine")
                req_theme = body.get("dshTheme")
                saved = store.set_engine_config(engine=req_engine, dsh_theme=req_theme)
                interrupted: list[str] = []
                if saved["engine"] == "deepseek" and prev["engine"] != "deepseek":
                    # Entering DeepSeek fallback mode MUST immediately stop/pause Codex to preserve quota.
                    store.set_paused(True)
                    for tid in store.interruptible_thread_ids():
                        try:
                            runner.interrupt_thread(tid)
                            interrupted.append(tid)
                        except Exception:
                            continue
                    store.add_trace("system", "已切换至 DeepSeek 应急接管模式 · 自动封存 Codex 额度", "DSH // AUX")
                elif saved["engine"] == "codex" and prev["engine"] != "codex":
                    store.set_paused(False)
                    store.add_trace("system", "已退出 DeepSeek 接管模式 · 恢复 Codex 副手通道", "CDX // MAIN")
                self._send_json({
                    "ok": True,
                    "engine_config": saved,
                    "paused": store.is_paused(),
                    "interrupted": interrupted,
                })
            elif path == "/api/dsh/event":
                res = self._handle_dsh_event(store, body)
                self._send_json(res)
            elif path == "/api/align":
                al = self.server.align.start(
                    project_path=body.get("project", ""),
                    topic=body.get("topic", ""),
                    task_id=body.get("task_id"),
                    baseline=body.get("baseline"),
                    initiator=body.get("initiator", "antigravity"),
                )
                store.add_trace("system", f"ALIGN // 双盲对齐启动：{al['topic'][:60]}", al["task_id"])
                self._send_json({"alignment": al}, status=201)
            elif path.startswith("/api/align/") and path.endswith("/action"):
                aid = path.removeprefix("/api/align/").removesuffix("/action").strip("/")
                act = str(body.get("action") or "").strip().lower()
                al = self.server.align.perform(
                    aid,
                    act,
                    side=body.get("side"),
                    revision=body.get("revision"),
                    body=body.get("body"),
                    plan=body.get("plan"),
                    first_owner=body.get("first_owner"),
                    reason=body.get("reason"),
                    plan_hash=body.get("plan_hash"),
                    issue=body.get("issue"),
                    ruling=body.get("ruling"),
                    skip_alignment=bool(body.get("skip_alignment", False)),
                    **{k: body.get(k) for k in ("next_owner", "next_phase", "summary", "completed_steps", "next_steps", "touched_files", "verification", "thread_id", "verdict")},
                )
                if act == "draft":
                    if al.get("phase") == "align_discuss":
                        store.add_trace("system", "ALIGN // 双盲揭盲完成，进入交叉讨论", f"{aid} · R0")
                    else:
                        store.add_trace(body.get("side") or "antigravity", "ALIGN // 已提交盲稿（待对端盲稿）", aid)
                elif act == "propose":
                    store.add_trace(body.get("side") or "antigravity", "ALIGN // 已提交第 1 版交叉方案", f"{aid} · {(al.get('plan_hash') or '')[:10]}")
                elif act == "counter":
                    store.add_trace(body.get("side") or "codex", "ALIGN // 已提交第 2 版反提方案", f"{aid} · {(al.get('plan_hash') or '')[:10]}")
                elif act == "agree":
                    store.add_trace("system", f"ALIGN // 双签共识达成 · 首棒 {al.get('first_owner')}", f"{aid} · {(al.get('plan_hash') or '')[:10]}")
                elif act == "escalate":
                    store.add_trace("system", "ALIGN // 存在未决分歧，已上抛用户裁决", aid)
                elif act == "resolve":
                    store.add_trace("user", "ALIGN // 已录入用户裁决", aid)
                elif act == "handoff":
                    store.add_trace("system", "ALIGN // \u5df2\u8bb0\u5f55\u65bd\u5de5\u63a5\u529b\u68d2", aid)
                elif act == "settle":
                    store.add_trace("system", f"ALIGN // \u5df2\u8bb0\u5f55\u5ba1\u67e5\u7ed3\u7b97: {al['settlement']['verdict']}", aid)
                self._send_json({"alignment": al})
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
