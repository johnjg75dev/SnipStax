"""Application icon resource loading + Tk window icon helpers."""
from __future__ import annotations

import io
from functools import lru_cache
from typing import Optional

try:
    from snipstax.deps import Image
except ModuleNotFoundError:  # direct `python .../appicon.py` run: src/ not on sys.path yet
    import os as _os
    import sys as _sys

    _sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))))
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


# ==============================================================================
# DIRECT-EXECUTION SELF-TEST  (python -m snipstax.appicon  |  python appicon.py)
# ==============================================================================

class _SelfTestSkip(Exception):
    """Raised by a check that cannot run in this environment (not a failure)."""


def _run_self_test() -> int:
    import os
    import sys

    if __package__ in (None, ""):
        # Direct `python .../appicon.py` execution: make the snipstax package importable.
        sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

    try:
        from importlib import resources

        print(f"resolved icon resource: {(resources.files('snipstax') / 'assets' / 'layers.ico')}")
    except Exception as exc:  # pragma: no cover - diagnostics only
        print(f"(could not resolve icon resource path: {type(exc).__name__}: {exc})")

    failures: list[str] = []

    def _check(name, fn):
        try:
            fn()
        except _SelfTestSkip as exc:
            print(f"SKIP  {name}: {exc}")
        except Exception as exc:
            failures.append(name)
            print(f"FAIL  {name}: {type(exc).__name__}: {exc}")
        else:
            print(f"PASS  {name}")

    def check_bytes():
        data = load_app_icon_bytes()
        assert data, "load_app_icon_bytes returned no data (icon asset missing/unreadable)"
        assert data[:4] == b"\x00\x00\x01\x00", f"not an ICO header: {data[:4]!r}"

    def check_image():
        img = load_app_icon_image()
        assert img is not None, "load_app_icon_image returned None"
        assert img.mode == "RGBA", f"expected RGBA, got {img.mode}"
        assert img.width > 0 and img.height > 0, "decoded icon has zero size"

    def check_tray_composition():
        from snipstax.tray_icon import build_tray_icon_image

        plain = build_tray_icon_image(0)
        badged = build_tray_icon_image(3)
        assert plain.size == (64, 64) and plain.mode == "RGBA"
        assert badged.size == (64, 64)
        assert badged.tobytes() != plain.tobytes(), "count badge not drawn on top of base"

    def check_window_icon():
        try:
            import tkinter as tk
        except Exception as exc:
            raise _SelfTestSkip(f"tkinter unavailable: {exc}")
        try:
            root = tk.Tk()
        except Exception as exc:
            raise _SelfTestSkip(f"no Tk display available: {exc}")
        try:
            root.withdraw()
            apply_window_icon(root)
            photo = getattr(root, "_snipstax_icon_photo", None)
        finally:
            root.destroy()
        assert photo is not None, "apply_window_icon did not attach _snipstax_icon_photo"

    print("SnipStax app icon self-test")
    _check("load_app_icon_bytes", check_bytes)
    _check("load_app_icon_image", check_image)
    _check("build_tray_icon_image composition", check_tray_composition)
    _check("apply_window_icon (Tk)", check_window_icon)
    if failures:
        print(f"\n{len(failures)} check(s) FAILED")
        return 1
    print("\nAll icon self-test checks passed.")
    return 0


if __name__ == "__main__":
    raise SystemExit(_run_self_test())
