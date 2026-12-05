"""Screen capture engine (mss).

Extracted verbatim from src/snipstax/main.py section 8 (original lines
1033-1035 and 1037-1103)."""

from __future__ import annotations

import re
from datetime import datetime
from pathlib import Path
from typing import Optional, Tuple

from snipstax.deps import Image, mss
from snipstax.win32 import (
    get_active_window_info,
    get_cursor_pos,
    get_virtual_screen_rect,
)
# ==============================================================================
# 8. SCREEN CAPTURE ENGINE (MSS)
# ==============================================================================

def _grab_mss_region(left: int, top: int, width: int, height: int) -> Image.Image:
    vx, vy, vw, vh = get_virtual_screen_rect()
    x1 = max(vx, left)
    y1 = max(vy, top)
    x2 = min(vx + vw, left + width)
    y2 = min(vy + vh, top + height)
    cw = max(1, x2 - x1)
    ch = max(1, y2 - y1)
    with mss.mss() as sct:
        shot = sct.grab({"left": x1, "top": y1, "width": cw, "height": ch})
        return Image.frombytes("RGB", shot.size, shot.bgra, "raw", "BGRX")


def capture_virtual_screen() -> Tuple[Image.Image, Tuple[int, int, int, int]]:
    with mss.mss() as sct:
        mon = sct.monitors[0]
        shot = sct.grab(mon)
        img = Image.frombytes("RGB", shot.size, shot.bgra, "raw", "BGRX")
        return img, (mon["left"], mon["top"], mon["width"], mon["height"])


def capture_fullscreen(scope: str = "current_monitor") -> Image.Image:
    with mss.mss() as sct:
        monitors = sct.monitors
        target = monitors[0]
        if scope == "primary_monitor" and len(monitors) > 1:
            target = monitors[1]
        elif scope == "current_monitor" and len(monitors) > 1:
            cx, cy = get_cursor_pos()
            target = monitors[1]
            for m in monitors[1:]:
                if (
                    m["left"] <= cx < m["left"] + m["width"]
                    and m["top"] <= cy < m["top"] + m["height"]
                ):
                    target = m
                    break
        shot = sct.grab(target)
        return Image.frombytes("RGB", shot.size, shot.bgra, "raw", "BGRX")


def capture_active_window(from_tray: bool = False) -> Tuple[Image.Image, str]:
    info = get_active_window_info(skip_shell_and_self=from_tray)
    if not info:
        raise RuntimeError("No active application window found to capture.")
    left, top, width, height, title = info
    img = _grab_mss_region(left, top, width, height)
    return img, title


def save_image_to_path(img: Image.Image, target_path: Path, fmt: str = "PNG", jpeg_quality: int = 95) -> Path:
    target_path.parent.mkdir(parents=True, exist_ok=True)
    fmt_up = fmt.upper()
    if fmt_up in ("JPG", "JPEG"):
        img.convert("RGB").save(target_path, format="JPEG", quality=max(50, min(100, int(jpeg_quality))))
    else:
        img.save(target_path, format="PNG")
    return target_path


def make_timestamped_filename(prefix: str, fmt: str = "PNG", seq: Optional[int] = None) -> str:
    ts = datetime.now().strftime("%Y%m%d_%H%M%S_%f")[:-3]
    ext = "jpg" if fmt.upper() in ("JPG", "JPEG") else "png"
    safe_prefix = re.sub(r"[^A-Za-z0-9_-]+", "_", prefix).strip("_") or "capture"
    if seq is not None:
        return f"{seq:03d}_{safe_prefix}_{ts}.{ext}"
    return f"{safe_prefix}_{ts}.{ext}"
