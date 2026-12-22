"""Frameless native Edge WebView2 window host for PromptHelper Companion."""
from __future__ import annotations

import argparse
import ctypes
from ctypes import wintypes
import os
from pathlib import Path
import sys
import threading
import time

import webview

from companion_icon import apply_window_icon


def _find_own_hwnd(title_sub: str = "PromptHelper Companion"):
    if os.name != "nt":
        return None
    user32 = ctypes.windll.user32
    pid = os.getpid()
    found = None
    buf = ctypes.create_unicode_buffer(512)

    @ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    def visit(hwnd, _):
        nonlocal found
        wpid = wintypes.DWORD(0)
        user32.GetWindowThreadProcessId(hwnd, ctypes.byref(wpid))
        if wpid.value == pid and user32.IsWindowVisible(hwnd):
            user32.GetWindowTextW(hwnd, buf, len(buf))
            if title_sub in buf.value or not buf.value:
                found = hwnd
                return False
        return True

    user32.EnumWindows(visit, 0)
    return found


def _apply_win11_frameless_polish(border_hex: str = "#EA005E", icon_cache: Path | None = None) -> None:
    if os.name != "nt":
        return
    hwnd = None
    for _ in range(25):
        hwnd = _find_own_hwnd()
        if hwnd:
            break
        time.sleep(0.08)
    if not hwnd:
        return
    try:
        if icon_cache is not None:
            marker = icon_cache / "active.txt"
            if marker.is_file():
                try:
                    border_hex = "#" + marker.read_text(encoding="ascii").split()[0]
                except (OSError, IndexError):
                    pass
            apply_window_icon(hwnd, border_hex, icon_cache)
        dwmapi = ctypes.windll.dwmapi
        # DWMWA_WINDOW_CORNER_PREFERENCE = 33, DWMWCP_ROUND = 2
        corner = ctypes.c_int(2)
        dwmapi.DwmSetWindowAttribute(hwnd, 33, ctypes.byref(corner), ctypes.sizeof(corner))
        # DWMWA_USE_IMMERSIVE_DARK_MODE = 20
        dark = ctypes.c_int(1)
        dwmapi.DwmSetWindowAttribute(hwnd, 20, ctypes.byref(dark), ctypes.sizeof(dark))
        # Subtle DWM border matching active accent
        s = border_hex.strip().lstrip("#")
        if len(s) == 6:
            r, g, b = int(s[0:2], 16), int(s[2:4], 16), int(s[4:6], 16)
            cref = ctypes.c_uint((b << 16) | (g << 8) | r)
            dwmapi.DwmSetWindowAttribute(hwnd, 34, ctypes.byref(cref), ctypes.sizeof(cref))
    except Exception:
        pass


class WindowApi:
    def __init__(self) -> None:
        self._window = None
        self._maximized = False

    def bind(self, window) -> None:
        self._window = window

    def is_frameless(self) -> bool:
        return True

    def minimize(self) -> bool:
        if self._window:
            self._window.minimize()
            return True
        return False

    def toggle_maximize(self) -> bool:
        if not self._window:
            return False
        if self._maximized:
            self._window.restore()
            self._maximized = False
        else:
            self._window.maximize()
            self._maximized = True
        return self._maximized

    def close(self) -> bool:
        if self._window:
            self._window.destroy()
            return True
        return False

    def start_drag(self) -> bool:
        """Initiate native Win32 caption drag on the WinForms UI thread (immune to mixed-DPI jumps)."""
        if os.name != "nt" or not self._window:
            return False
        form = getattr(self._window, "native", None)
        if form is None:
            return False
        try:
            from System import Action  # type: ignore[import-not-found]

            def _do_drag() -> None:
                hwnd = int(form.Handle.ToInt64())
                user32 = ctypes.windll.user32
                user32.SendMessageW.argtypes = (wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM)
                user32.ReleaseCapture()
                user32.SendMessageW(wintypes.HWND(hwnd), 0x00A1, 2, 0)  # WM_NCLBUTTONDOWN, HTCAPTION

            form.BeginInvoke(Action(_do_drag))
            return True
        except Exception:
            return False


def main(argv: list[str] | None = None) -> int:
    if os.name == "nt":
        try:
            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("PromptHelper.Companion")
        except Exception:
            pass
        try:
            ctypes.windll.user32.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4))
        except Exception:
            try:
                ctypes.windll.shcore.SetProcessDpiAwareness(2)
            except Exception:
                pass
    parser = argparse.ArgumentParser(description="PromptHelper Companion Frameless Window")
    parser.add_argument("--url", required=True)
    parser.add_argument("--width", type=int, default=340)
    parser.add_argument("--height", type=int, default=820)
    parser.add_argument("--x", type=int, default=None)
    parser.add_argument("--y", type=int, default=None)
    parser.add_argument("--profile-dir", default=None)
    args = parser.parse_args(argv)

    api = WindowApi()
    win = webview.create_window(
        "PromptHelper Companion",
        url=args.url,
        width=args.width,
        height=args.height,
        x=args.x,
        y=args.y,
        resizable=True,
        frameless=True,
        easy_drag=False,
        min_size=(300, 520),
        background_color="#111113",
        js_api=api,
    )
    api.bind(win)

    icon_cache = Path(args.profile_dir).parent / "icons" if args.profile_dir else Path(__file__).resolve().parent / "icons"

    def on_shown():
        threading.Thread(target=_apply_win11_frameless_polish, args=("#EA005E", icon_cache), daemon=True).start()

    win.events.shown += on_shown
    webview.start(
        gui="edgechromium",
        private_mode=False,
        storage_path=args.profile_dir,
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
