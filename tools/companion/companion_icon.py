"""Zero-dependency Windows multi-size PNG-in-ICO generator & live Win32 WM_SETICON helper."""
from __future__ import annotations

import ctypes
from ctypes import wintypes
import math
import os
from pathlib import Path
import struct
import zlib

_ICON_CACHE: dict[str, Path] = {}
_HICON_KEEPALIVE: list[int] = []


def _parse_hex(hex_color: str, default: tuple[int, int, int] = (234, 0, 94)) -> tuple[int, int, int]:
    s = (hex_color or "").strip().lstrip("#")
    if len(s) != 6:
        return default
    try:
        return int(s[0:2], 16), int(s[2:4], 16), int(s[4:6], 16)
    except ValueError:
        return default


def _encode_png(width: int, height: int, rgba: bytes) -> bytes:
    def chunk(tag: bytes, data: bytes) -> bytes:
        crc = zlib.crc32(tag + data) & 0xFFFFFFFF
        return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", crc)

    raw = bytearray()
    stride = width * 4
    for y in range(height):
        raw.append(0)
        raw.extend(rgba[y * stride : (y + 1) * stride])
    ihdr = struct.pack(">IIBBBBB", width, height, 8, 6, 0, 0, 0)
    return (
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", ihdr)
        + chunk(b"IDAT", zlib.compress(bytes(raw), 9))
        + chunk(b"IEND", b"")
    )


def _render_emblem_rgba(size: int, dot_rgb: tuple[int, int, int], bg_rgb: tuple[int, int, int] = (17, 17, 19)) -> bytes:
    out = bytearray(size * size * 4)
    cx = (size - 1) / 2.0
    cy = (size - 1) / 2.0
    pad = max(1.0, size * 0.06)
    half = size / 2.0 - pad
    corner_r = max(2.0, size * 0.19)
    dot_r = size * 0.23
    ring_w = max(1.0, size * 0.045)
    br, bg, bb = bg_rgb
    dr, dg, db = dot_rgb

    for y in range(size):
        dy = abs(y - cy)
        for x in range(size):
            dx = abs(x - cx)
            # Signed distance to rounded square
            qx = dx - (half - corner_r)
            qy = dy - (half - corner_r)
            sd_box = math.hypot(max(qx, 0.0), max(qy, 0.0)) + min(max(qx, qy), 0.0) - corner_r
            if sd_box >= 0.75:
                continue
            alpha = max(0.0, min(1.0, 0.75 - sd_box))

            # Subtle border stroke tinted slightly with accent
            if sd_box > -ring_w:
                r = int(br * 0.55 + dr * 0.45)
                g = int(bg * 0.55 + dg * 0.45)
                b = int(bb * 0.55 + db * 0.45)
            else:
                r, g, b = br, bg, bb

            # Crisp anti-aliased center dot
            dist = math.hypot(x - cx, y - cy)
            if dist < dot_r + 0.75:
                t = max(0.0, min(1.0, (dot_r + 0.75 - dist) / 1.5))
                r = int(r * (1.0 - t) + dr * t)
                g = int(g * (1.0 - t) + dg * t)
                b = int(b * (1.0 - t) + db * t)

            idx = (y * size + x) * 4
            out[idx] = r
            out[idx + 1] = g
            out[idx + 2] = b
            out[idx + 3] = int(alpha * 255)
    return bytes(out)


def ensure_ico(accent_hex: str, cache_dir: Path) -> Path:
    key = (accent_hex or "#EA005E").strip().upper().lstrip("#")
    if len(key) != 6 or any(c not in "0123456789ABCDEF" for c in key):
        key = "EA005E"
    if key in _ICON_CACHE and _ICON_CACHE[key].is_file():
        return _ICON_CACHE[key]

    cache_dir.mkdir(parents=True, exist_ok=True)
    ico_path = cache_dir / f"companion-{key}.ico"
    if not ico_path.is_file():
        rgb = _parse_hex(key)
        sizes = (16, 32, 48, 64)
        pngs = [_encode_png(sz, sz, _render_emblem_rgba(sz, rgb)) for sz in sizes]
        header = struct.pack("<HHH", 0, 1, len(sizes))
        offset = 6 + 16 * len(sizes)
        entries = bytearray()
        for sz, png in zip(sizes, pngs):
            entries.extend(struct.pack("<BBBBHHII", sz if sz < 256 else 0, sz if sz < 256 else 0, 0, 0, 1, 32, len(png), offset))
            offset += len(png)
        ico_path.write_bytes(header + bytes(entries) + b"".join(pngs))

    _ICON_CACHE[key] = ico_path
    return ico_path


def apply_window_icon(hwnd: int, accent_hex: str, cache_dir: Path) -> bool:
    if os.name != "nt" or not hwnd:
        return False
    try:
        ico_path = ensure_ico(accent_hex, cache_dir)
        user32 = ctypes.windll.user32
        user32.LoadImageW.restype = wintypes.HANDLE
        user32.LoadImageW.argtypes = [
            wintypes.HINSTANCE,
            wintypes.LPCWSTR,
            wintypes.UINT,
            ctypes.c_int,
            ctypes.c_int,
            wintypes.UINT,
        ]
        # IMAGE_ICON = 1, LR_LOADFROMFILE = 0x0010
        h_small = user32.LoadImageW(None, str(ico_path), 1, 16, 16, 0x0010)
        h_big = user32.LoadImageW(None, str(ico_path), 1, 48, 48, 0x0010)
        if not h_small and not h_big:
            return False
        user32.SendMessageW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
        # WM_SETICON = 0x0080 (0 = ICON_SMALL, 1 = ICON_BIG)
        if h_small:
            user32.SendMessageW(hwnd, 0x0080, 0, h_small)
            _HICON_KEEPALIVE.append(int(h_small))
        if h_big:
            user32.SendMessageW(hwnd, 0x0080, 1, h_big)
            _HICON_KEEPALIVE.append(int(h_big))
        # Keep handle cache bounded
        if len(_HICON_KEEPALIVE) > 24:
            del _HICON_KEEPALIVE[:-12]
        return True
    except Exception:
        return False
