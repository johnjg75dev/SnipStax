"""UI component: non-activating toast notification.

Extracted verbatim from src/snipstax/main.py section 11 (original lines
1937-1939 and 1941-2004). The section 11 banner lives here because
ToastManager is the first class of that section; SnipOverlay,
OCRResultWindow, StackViewerWindow and SettingsWindow moved to
overlay.py, dialogs.py and settings_ui.py."""

from __future__ import annotations

import tkinter as tk
from typing import Optional

from snipstax.logutil import log
from snipstax.win32 import make_tk_window_noactivate
# ==============================================================================
# 11. UI COMPONENTS (NON-ACTIVATING TOAST, SNIP OVERLAY, OCR VIEWER, STACK VIEWER, SETTINGS)
# ==============================================================================

class ToastManager:
    """Subtle bottom-right corner notification that NEVER steals focus from active apps."""

    def __init__(self, root: tk.Tk):
        self.root = root
        self._win: Optional[tk.Toplevel] = None
        self._hide_after_id: Optional[str] = None

    def show(self, title: str, body: str, duration_ms: int = 2100) -> None:
        try:
            if self._hide_after_id:
                self.root.after_cancel(self._hide_after_id)
                self._hide_after_id = None
            if self._win and self._win.winfo_exists():
                self._win.destroy()

            win = tk.Toplevel(self.root)
            win.withdraw()
            win.overrideredirect(True)
            win.attributes("-topmost", True)
            win.configure(bg="#181A20")

            frame = tk.Frame(win, bg="#181A20", highlightbackground="#00B4D8", highlightthickness=1, padx=14, pady=10)
            frame.pack(fill="both", expand=True)

            tk.Label(
                frame, text=title, bg="#181A20", fg="#38BDF8", font=("Segoe UI", 10, "bold"), anchor="w"
            ).pack(fill="x")
            if body:
                tk.Label(
                    frame,
                    text=body,
                    bg="#181A20",
                    fg="#E5E7EB",
                    font=("Segoe UI", 9),
                    justify="left",
                    anchor="w",
                    wraplength=320,
                ).pack(fill="x", pady=(3, 0))

            win.update_idletasks()
            w = max(230, win.winfo_reqwidth())
            h = win.winfo_reqheight()
            sw = self.root.winfo_screenwidth()
            sh = self.root.winfo_screenheight()
            x = sw - w - 20
            y = sh - h - 62
            win.geometry(f"{w}x{h}+{x}+{y}")
            win.deiconify()
            make_tk_window_noactivate(win)

            self._win = win
            self._hide_after_id = self.root.after(duration_ms, self.hide)
        except Exception as exc:
            log(f"Toast error: {exc}")

    def hide(self) -> None:
        self._hide_after_id = None
        if self._win and self._win.winfo_exists():
            try:
                self._win.destroy()
            except Exception:
                pass
        self._win = None
