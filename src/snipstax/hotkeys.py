"""Hotkey parsing & global input listener (pynput + win32 VK).

Extracted verbatim from src/snipstax/main.py section 7 (original lines
781-783 and 785-1030)."""

from __future__ import annotations

import threading
import time
from typing import Callable, Dict, Optional, Tuple

from snipstax.deps import pynput_kb
from snipstax.win32 import is_vk_down
# ==============================================================================
# 7. HOTKEY PARSING & GLOBAL INPUT LISTENER (PYNPUT + WIN32 VK)
# ==============================================================================

_VK_SPECIAL: Dict[str, int] = {
    "print_screen": 0x2C,
    "prtsc": 0x2C,
    "printscreen": 0x2C,
    "snapshot": 0x2C,
    "pause": 0x13,
    "insert": 0x2D,
    "ins": 0x2D,
    "delete": 0x2E,
    "del": 0x2E,
    "home": 0x24,
    "end": 0x23,
    "page_up": 0x21,
    "pgup": 0x21,
    "page_down": 0x22,
    "pgdn": 0x22,
    "space": 0x20,
    "tab": 0x09,
    "enter": 0x0D,
    "return": 0x0D,
    "backspace": 0x08,
    "esc": 0x1B,
    "escape": 0x1B,
    "left": 0x25,
    "up": 0x26,
    "right": 0x27,
    "down": 0x28,
    "-": 0xBD,
    "=": 0xBB,
    "[": 0xDB,
    "]": 0xDD,
    "\\": 0xDC,
    ";": 0xBA,
    "'": 0xDE,
    ",": 0xBC,
    ".": 0xBE,
    "/": 0xBF,
    "`": 0xC0,
}
for _i in range(1, 25):
    _VK_SPECIAL[f"f{_i}"] = 0x6F + _i
for _i in range(10):
    _VK_SPECIAL[f"num{_i}"] = 0x60 + _i

_VK_TO_NAME: Dict[int, str] = {}
for _name, _vk in _VK_SPECIAL.items():
    if _vk not in _VK_TO_NAME:
        _VK_TO_NAME[_vk] = _name
for _c in "abcdefghijklmnopqrstuvwxyz0123456789":
    _VK_TO_NAME[ord(_c.upper())] = _c

_MODIFIER_VKS = {
    0x10, 0xA0, 0xA1,  # Shift, LShift, RShift
    0x11, 0xA2, 0xA3,  # Ctrl, LCtrl, RCtrl
    0x12, 0xA4, 0xA5,  # Alt, LAlt, RAlt
    0x5B, 0x5C,        # LWin, RWin
}

_MOD_ALIASES = {
    "ctrl": "ctrl",
    "control": "ctrl",
    "alt": "alt",
    "menu": "alt",
    "shift": "shift",
    "win": "win",
    "super": "win",
    "cmd": "win",
}


def parse_hotkey_string(hotkey_str: str) -> Optional[Tuple[frozenset, int]]:
    """Parse 'ctrl+alt+shift+1' into (frozenset({'ctrl','alt','shift'}), vk_code)."""
    if not hotkey_str or not hotkey_str.strip():
        return None
    parts = [p.strip().lower() for p in hotkey_str.replace(" ", "").split("+") if p.strip()]
    if not parts:
        return None
    mods = set()
    trigger_vk: Optional[int] = None
    for p in parts:
        if p in _MOD_ALIASES:
            mods.add(_MOD_ALIASES[p])
        elif len(p) == 1 and p.isalnum():
            trigger_vk = ord(p.upper())
        elif p in _VK_SPECIAL:
            trigger_vk = _VK_SPECIAL[p]
        else:
            return None
    if trigger_vk is None:
        return None
    return frozenset(mods), trigger_vk


def format_hotkey(mods: set, vk: int) -> str:
    order = ["ctrl", "alt", "shift", "win"]
    tokens = [m for m in order if m in mods]
    key_name = _VK_TO_NAME.get(vk)
    if not key_name:
        return ""
    tokens.append(key_name)
    return "+".join(tokens)


def extract_vk_from_pynput_key(key) -> Optional[int]:
    if hasattr(key, "vk") and key.vk is not None:
        return int(key.vk)
    if hasattr(key, "value") and hasattr(key.value, "vk") and key.value.vk is not None:
        return int(key.value.vk)
    return None


def get_current_modifiers() -> frozenset:
    mods = set()
    if is_vk_down(0x11):  # VK_CONTROL
        mods.add("ctrl")
    if is_vk_down(0x12):  # VK_MENU
        mods.add("alt")
    if is_vk_down(0x10):  # VK_SHIFT
        mods.add("shift")
    if is_vk_down(0x5B) or is_vk_down(0x5C):  # VK_LWIN / VK_RWin
        mods.add("win")
    return frozenset(mods)


class GlobalInputManager:
    """
    Runs a single non-suppressing pynput keyboard listener for:
    1) All configurable capture/OCR/rewind hotkeys (using Windows VK + GetAsyncKeyState)
    2) Safe paste detection (Ctrl+V / Shift+Insert) for the virtual stack
    3) Interactive hotkey recording inside Settings
    """

    def __init__(
        self,
        on_action: Callable[[str], None],
        on_paste_detected: Callable[[], None],
    ):
        self._on_action = on_action
        self._on_paste_detected = on_paste_detected
        self._lock = threading.RLock()
        self._bindings: Dict[Tuple[frozenset, int], str] = {}
        self._paused_for_recording = False
        self._recorder_cb: Optional[Callable[[str], None]] = None
        self._listener: Optional[pynput_kb.Listener] = None
        self._last_hotkey_ts: Dict[str, float] = {}
        self._held_vks: set[int] = set()
        self._paste_key_held = False
        self._last_paste_ts = 0.0

    def update_bindings(self, hotkeys_cfg: Dict[str, str]) -> None:
        new_map: Dict[Tuple[frozenset, int], str] = {}
        for action_id, hotkey_str in hotkeys_cfg.items():
            parsed = parse_hotkey_string(hotkey_str)
            if parsed is not None:
                new_map[parsed] = action_id
        with self._lock:
            self._bindings = new_map

    def start_recording_hotkey(self, callback: Callable[[str], None]) -> None:
        with self._lock:
            self._paused_for_recording = True
            self._recorder_cb = callback

    def stop_recording_hotkey(self) -> None:
        with self._lock:
            self._paused_for_recording = False
            self._recorder_cb = None

    def start(self) -> None:
        if self._listener is not None:
            return
        self._listener = pynput_kb.Listener(
            on_press=self._handle_press,
            on_release=self._handle_release,
            suppress=False,
        )
        self._listener.daemon = True
        self._listener.start()

    def stop(self) -> None:
        if self._listener is not None:
            try:
                self._listener.stop()
            except Exception:
                pass
            self._listener = None

    def _handle_release(self, key) -> None:
        vk = extract_vk_from_pynput_key(key)
        if vk is None:
            return
        self._held_vks.discard(vk)
        if vk in (ord("V"), 0x2D):  # V or Insert
            self._paste_key_held = False

    def _handle_press(self, key) -> None:
        vk = extract_vk_from_pynput_key(key)
        if vk is None or vk in _MODIFIER_VKS:
            return

        mods = get_current_modifiers()

        # Hotkey recorder mode in Settings
        with self._lock:
            if self._paused_for_recording and self._recorder_cb is not None:
                if vk == 0x1B and not mods:  # Esc cancels recording
                    cb = self._recorder_cb
                    self._paused_for_recording = False
                    self._recorder_cb = None
                    threading.Thread(target=cb, args=("__CANCEL__",), daemon=True).start()
                    return
                formatted = format_hotkey(set(mods), vk)
                if formatted:
                    cb = self._recorder_cb
                    self._paused_for_recording = False
                    self._recorder_cb = None
                    threading.Thread(target=cb, args=(formatted,), daemon=True).start()
                return

            action_id = self._bindings.get((mods, vk))

        now = time.monotonic()

        if action_id is not None:
            # Debounce held auto-repeat
            if vk in self._held_vks and (now - self._last_hotkey_ts.get(action_id, 0.0)) < 0.45:
                return
            self._held_vks.add(vk)
            if (now - self._last_hotkey_ts.get(action_id, 0.0)) < 0.20:
                return
            self._last_hotkey_ts[action_id] = now
            # Dispatch immediately off the hook thread so WH_KEYBOARD_LL never blocks
            threading.Thread(target=self._on_action, args=(action_id,), daemon=True).start()
            return

        # Paste detection: Ctrl+V (without Alt/Win/Shift) or Shift+Insert
        is_ctrl_v = (vk == ord("V") and mods == frozenset({"ctrl"}))
        is_shift_ins = (vk == 0x2D and mods == frozenset({"shift"}))
        if is_ctrl_v or is_shift_ins:
            if self._paste_key_held and (now - self._last_paste_ts) < 0.8:
                return
            self._paste_key_held = True
            if (now - self._last_paste_ts) < 0.12:
                return
            self._last_paste_ts = now
            threading.Thread(target=self._on_paste_detected, daemon=True).start()
