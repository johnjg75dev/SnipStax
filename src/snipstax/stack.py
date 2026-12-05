"""Virtual stack engine (LIFO / FIFO, session folders, rewind, clipboard sync).

Extracted verbatim from src/snipstax/main.py (original lines 1106-1108
and 1110-1400)."""

from __future__ import annotations

import threading
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional

from snipstax.capture import make_timestamped_filename, save_image_to_path
from snipstax.config import SettingsManager
from snipstax.deps import Image
from snipstax.logutil import log
from snipstax.win32 import clear_clipboard, get_clipboard_seq, set_clipboard_image
# ==============================================================================
# 9. VIRTUAL STACK ENGINE (LIFO / FIFO, SESSION FOLDERS, REWIND, CLIPBOARD SYNC)
# ==============================================================================

@dataclass
class StackItem:
    item_id: int
    image: Image.Image
    captured_at: str
    source_mode: str
    title: str
    saved_path: Optional[Path] = None
    status: str = "active"  # active | popped


class VirtualStackManager:
    def __init__(
        self,
        settings_mgr: SettingsManager,
        on_state_change: Callable[[], None],
        on_notify: Callable[[str, str], None],
    ):
        self.settings_mgr = settings_mgr
        self._on_state_change = on_state_change
        self._on_notify = on_notify
        self._lock = threading.RLock()

        self.items: List[StackItem] = []
        self.active_indices: List[int] = []
        self.popped_history: List[int] = []
        self.session_dir: Optional[Path] = None
        self.expected_clip_seq: Optional[int] = None
        self._next_id = 1
        self._paste_pending = False

    def _current_top_index(self, cfg: Dict[str, Any]) -> Optional[int]:
        if not self.active_indices:
            return None
        order = cfg.get("stack_order", "LIFO")
        return self.active_indices[-1] if order == "LIFO" else self.active_indices[0]

    def _pop_top_index(self, cfg: Dict[str, Any]) -> Optional[int]:
        if not self.active_indices:
            return None
        order = cfg.get("stack_order", "LIFO")
        return self.active_indices.pop() if order == "LIFO" else self.active_indices.pop(0)

    def _restore_index(self, idx: int, cfg: Dict[str, Any]) -> None:
        order = cfg.get("stack_order", "LIFO")
        if order == "LIFO":
            self.active_indices.append(idx)
        else:
            self.active_indices.insert(0, idx)

    def push_capture(self, image: Image.Image, source_mode: str, title: str = "") -> StackItem:
        cfg = self.settings_mgr.get()
        with self._lock:
            # Start a fresh session when pushing onto a depleted/empty stack
            if len(self.active_indices) == 0:
                self.items.clear()
                self.popped_history.clear()
                self.session_dir = None
                self._next_id = 1
                if cfg.get("save_stack_session_to_folder", True):
                    base_dir = Path(cfg["save_folder"]).expanduser()
                    folder_name = f"Session_{datetime.now().strftime('%Y-%m-%d_%H-%M-%S')}"
                    self.session_dir = base_dir / folder_name
                    self.session_dir.mkdir(parents=True, exist_ok=True)

            item_id = self._next_id
            self._next_id += 1
            saved_path: Optional[Path] = None

            if cfg.get("save_stack_session_to_folder", True):
                if self.session_dir is None:
                    base_dir = Path(cfg["save_folder"]).expanduser()
                    folder_name = f"Session_{datetime.now().strftime('%Y-%m-%d_%H-%M-%S')}"
                    self.session_dir = base_dir / folder_name
                fmt = cfg.get("image_format", "PNG")
                fname = make_timestamped_filename(source_mode, fmt=fmt, seq=item_id)
                saved_path = save_image_to_path(
                    image,
                    self.session_dir / fname,
                    fmt=fmt,
                    jpeg_quality=cfg.get("jpeg_quality", 95),
                )

            item = StackItem(
                item_id=item_id,
                image=image,
                captured_at=datetime.now().strftime("%H:%M:%S"),
                source_mode=source_mode,
                title=title or source_mode,
                saved_path=saved_path,
                status="active",
            )
            idx = len(self.items)
            self.items.append(item)
            self.active_indices.append(idx)

            # Put current top/front onto clipboard
            top_idx = self._current_top_index(cfg)
            if top_idx is not None:
                self.expected_clip_seq = set_clipboard_image(self.items[top_idx].image)

            active_count = len(self.active_indices)
            order = cfg.get("stack_order", "LIFO")

        self._on_state_change()
        top_hint = "now on clipboard" if order == "LIFO" or active_count == 1 else "queued in stack"
        folder_note = f"\nSaved to {self.session_dir.name}" if saved_path else ""
        self._on_notify(
            f"Added to Stack (#{active_count})",
            f"{source_mode} captured ({top_hint}).\nActive stack: {active_count}{folder_note}",
        )
        return item

    def handle_paste_trigger(self) -> None:
        """Called asynchronously when user presses Ctrl+V or Shift+Insert."""
        cfg = self.settings_mgr.get()
        if not cfg.get("auto_pop_on_paste", True):
            return

        with self._lock:
            if not self.active_indices or self._paste_pending:
                return
            current_seq = get_clipboard_seq()
            # Only pop if our stack screenshot is STILL the current clipboard item
            if self.expected_clip_seq is not None and current_seq != self.expected_clip_seq:
                return
            self._paste_pending = True

        delay_s = max(0.08, min(2.0, float(cfg.get("paste_pop_delay_ms", 250)) / 1000.0))
        threading.Timer(delay_s, self._finalize_paste_pop).start()

    def _finalize_paste_pop(self) -> None:
        cfg = self.settings_mgr.get()
        msg_title = ""
        msg_body = ""
        try:
            with self._lock:
                self._paste_pending = False
                if not self.active_indices:
                    return
                current_seq = get_clipboard_seq()
                if self.expected_clip_seq is not None and current_seq != self.expected_clip_seq:
                    return
                popped_idx = self._pop_top_index(cfg)
                if popped_idx is None:
                    return
                self.items[popped_idx].status = "popped"
                self.popped_history.append(popped_idx)

                remaining = len(self.active_indices)
                if remaining > 0:
                    next_idx = self._current_top_index(cfg)
                    assert next_idx is not None
                    self.expected_clip_seq = set_clipboard_image(self.items[next_idx].image)
                    next_item = self.items[next_idx]
                    msg_title = f"Stack Popped -> {remaining} Remaining"
                    msg_body = f"Next loaded: #{next_item.item_id} ({next_item.source_mode})"
                else:
                    if cfg.get("clear_clipboard_when_empty", True):
                        clear_clipboard()
                    self.expected_clip_seq = None
                    msg_title = "Stack Empty (0 Remaining)"
                    msg_body = "All stack screenshots pasted! Use Rewind to restore if needed."
        except Exception as exc:
            log(f"Error finalizing stack pop: {exc}")
            with self._lock:
                self._paste_pending = False
            return

        self._on_state_change()
        if msg_title:
            self._on_notify(msg_title, msg_body)

    def manual_advance(self) -> None:
        """Manually pop the current top item without requiring Ctrl+V."""
        with self._lock:
            if not self.active_indices:
                self._on_notify("Stack Empty", "No active screenshots in the stack.")
                return
            # Allow manual advance even if user overwrote clipboard temporarily
            cfg = self.settings_mgr.get()
            popped_idx = self._pop_top_index(cfg)
            if popped_idx is None:
                return
            self.items[popped_idx].status = "popped"
            self.popped_history.append(popped_idx)
            remaining = len(self.active_indices)
            if remaining > 0:
                next_idx = self._current_top_index(cfg)
                assert next_idx is not None
                self.expected_clip_seq = set_clipboard_image(self.items[next_idx].image)
            else:
                if cfg.get("clear_clipboard_when_empty", True):
                    clear_clipboard()
                self.expected_clip_seq = None

        self._on_state_change()
        self._on_notify(
            "Stack Advanced",
            f"Remaining in stack: {remaining}" if remaining > 0 else "Stack reached 0.",
        )

    def rewind(self, steps: Optional[int] = None) -> int:
        """Rewind up to `steps` popped screenshots back onto the active stack and clipboard."""
        cfg = self.settings_mgr.get()
        if steps is None:
            steps = int(cfg.get("rewind_steps", 1))
        steps = max(1, steps)

        restored = 0
        with self._lock:
            while restored < steps and self.popped_history:
                idx = self.popped_history.pop()
                self.items[idx].status = "active"
                self._restore_index(idx, cfg)
                restored += 1

            if restored > 0:
                top_idx = self._current_top_index(cfg)
                if top_idx is not None:
                    self.expected_clip_seq = set_clipboard_image(self.items[top_idx].image)
            active_count = len(self.active_indices)

        self._on_state_change()
        if restored > 0:
            self._on_notify(
                f"Rewound Stack (+{restored})",
                f"Restored {restored} screenshot(s). Active stack: {active_count}",
            )
        else:
            self._on_notify("Nothing to Rewind", "No popped screenshots in current session history.")
        return restored

    def restore_top_to_clipboard(self) -> bool:
        cfg = self.settings_mgr.get()
        with self._lock:
            top_idx = self._current_top_index(cfg)
            if top_idx is None:
                return False
            self.expected_clip_seq = set_clipboard_image(self.items[top_idx].image)
            item = self.items[top_idx]
        self._on_notify("Clipboard Synced", f"Loaded #{item.item_id} ({item.source_mode}) back to clipboard.")
        return True

    def save_session_now(self) -> Optional[Path]:
        cfg = self.settings_mgr.get()
        with self._lock:
            if not self.items:
                return None
            if self.session_dir is None:
                base_dir = Path(cfg["save_folder"]).expanduser()
                self.session_dir = base_dir / f"Session_{datetime.now().strftime('%Y-%m-%d_%H-%M-%S')}"
            self.session_dir.mkdir(parents=True, exist_ok=True)
            fmt = cfg.get("image_format", "PNG")
            q = cfg.get("jpeg_quality", 95)
            for item in self.items:
                if item.saved_path is None or not item.saved_path.exists():
                    fname = make_timestamped_filename(item.source_mode, fmt=fmt, seq=item.item_id)
                    item.saved_path = save_image_to_path(item.image, self.session_dir / fname, fmt=fmt, jpeg_quality=q)
            out_dir = self.session_dir
        self._on_state_change()
        return out_dir

    def clear_stack(self) -> None:
        cfg = self.settings_mgr.get()
        with self._lock:
            self.items.clear()
            self.active_indices.clear()
            self.popped_history.clear()
            self.session_dir = None
            self.expected_clip_seq = None
            self._paste_pending = False
        if cfg.get("clear_clipboard_when_empty", True):
            clear_clipboard()
        self._on_state_change()
        self._on_notify("Stack Cleared", "Virtual stack reset to 0.")

    def snapshot_state(self) -> Dict[str, Any]:
        cfg = self.settings_mgr.get()
        with self._lock:
            top_idx = self._current_top_index(cfg)
            return {
                "active_count": len(self.active_indices),
                "popped_count": len(self.popped_history),
                "total_count": len(self.items),
                "session_dir": self.session_dir,
                "order": cfg.get("stack_order", "LIFO"),
                "top_item_id": self.items[top_idx].item_id if top_idx is not None else None,
                "active_items": [self.items[i] for i in self.active_indices],
                "popped_items": [self.items[i] for i in self.popped_history],
            }
