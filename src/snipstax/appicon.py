"""Application icon resource loading + Tk window icon helpers."""
from __future__ import annotations

import io
from functools import lru_cache
from typing import Optional

from snipstax.deps import Image

_ICON_ASSET = ("assets", "layers.ico")


@lru_cache(maxsize=1)
def load_app_icon_bytes() -> Optional[bytes]:
    """Return raw bytes of the bundled app icon, or None when unavailable."""
    try:
        from importlib import resources

        trav = resources.files("snipstax")
        for part in _ICON_ASSET:
            trav = trav / part
        with trav.open("rb") as fh:
            return fh.read()
    except Exception:
        return None


def load_app_icon_image() -> Optional["Image.Image"]:
    """Decode the bundled app icon to an RGBA PIL image, or None when unavailable."""
    data = load_app_icon_bytes()
    if not data:
        return None
    try:
        img = Image.open(io.BytesIO(data))
        img.load()
        return img.convert("RGBA")
    except Exception:
        return None


def apply_window_icon(win) -> None:
    """Best-effort: set the app icon on a Tk root/Toplevel window.

    Uses iconphoto with default=True so future Toplevels inherit it too.
    Never raises; silently no-ops when the icon or ImageTk is unavailable.
    """
    try:
        img = load_app_icon_image()
        if img is None:
            return
        from snipstax.deps import ImageTk  # lazy: only needed for real GUI use

        photo = ImageTk.PhotoImage(img)
        win.iconphoto(True, photo)
        # Hold a reference so Tk's image isn't garbage-collected.
        setattr(win, "_snipstax_icon_photo", photo)
    except Exception:
        pass
