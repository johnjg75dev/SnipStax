"""Hotkey parsing, formatting, VK tables and the global input manager (fakes only)."""

from __future__ import annotations

import time

import pytest

VK = {
    "digit_1": 0x31,
    "a": 0x41,
    "o": 0x4F,
    "v": 0x56,
    "insert": 0x2D,
    "esc": 0x1B,
    "f12": 0x7B,
    "ctrl": 0x11,
    "shift": 0x10,
    "alt": 0x12,
    "left_win": 0x5B,
}


@pytest.mark.parametrize(
    "text,mods,vk",
    [
        ("ctrl+alt+1", {"ctrl", "alt"}, 0x31),
        ("ctrl+alt+shift+1", {"ctrl", "alt", "shift"}, 0x31),
        ("shift+insert", {"shift"}, 0x2D),
        ("ctrl+alt+s", {"ctrl", "alt"}, 0x53),
        ("ctrl+alt+z", {"ctrl", "alt"}, 0x5A),
        ("ctrl+alt+x", {"ctrl", "alt"}, 0x58),
        ("ctrl+alt+o", {"ctrl", "alt"}, 0x4F),
        ("ctrl+alt+f12", {"ctrl", "alt"}, 0x7B),
        ("ctrl+alt+shift+f24", {"ctrl", "alt", "shift"}, 0x87),
        ("ctrl+alt+num5", {"ctrl", "alt"}, 0x65),
        ("win+shift+a", {"win", "shift"}, 0x41),
        ("control+alt+menu+a", {"ctrl", "alt", "alt"}, 0x41),
        ("super+a", {"win"}, 0x41),
        ("a", set(), 0x41),
        ("ctrl + alt + 1", {"ctrl", "alt"}, 0x31),
        ("CTRL+ALT+1", {"ctrl", "alt"}, 0x31),
        ("ctrl+alt+print_screen", {"ctrl", "alt"}, 0x2C),
        ("ctrl+alt+space", {"ctrl", "alt"}, 0x20),
        ("ctrl+alt+enter", {"ctrl", "alt"}, 0x0D),
        ("ctrl+alt+\\", {"ctrl", "alt"}, 0xDC),
        ("ctrl+alt+;", {"ctrl", "alt"}, 0xBA),
    ],
)
def test_parse_hotkey_string_valid(text, mods, vk):
    from snipstax.hotkeys import parse_hotkey_string

    result = parse_hotkey_string(text)
    assert result is not None
    parsed_mods, parsed_vk = result
    assert isinstance(parsed_mods, frozenset)
    assert set(parsed_mods) == mods
    assert parsed_vk == vk


@pytest.mark.parametrize(
    "text",
    [
        "",
        "   ",
        "+",
        "ctrl+",
        "+++",
        "ctrl+boguskey",
        "undefinable+key",
        "ctrl+alt+zz",
        "ctrl+alt+0x41",
    ],
)
def test_parse_hotkey_string_invalid(text):
    from snipstax.hotkeys import parse_hotkey_string

    assert parse_hotkey_string(text) is None


def test_parse_hotkey_string_none_like():
    from snipstax.hotkeys import parse_hotkey_string

    assert parse_hotkey_string(None) is None


@pytest.mark.parametrize(
    "mods,vk,expected",
    [
        ({"ctrl", "alt", "shift"}, 0x31, "ctrl+alt+shift+1"),
        ({"shift", "alt", "ctrl"}, 0x31, "ctrl+alt+shift+1"),
        ({"win"}, 0x41, "win+a"),
        (set(), 0x31, "1"),
        (set(), 0x7B, "f12"),
        ({"ctrl", "alt"}, 0x2D, "ctrl+alt+insert"),
        ({"ctrl", "alt"}, 0x99999, ""),
        (set(), 0x99999, ""),
    ],
)
def test_format_hotkey(mods, vk, expected):
    from snipstax.hotkeys import format_hotkey

    assert format_hotkey(mods, vk) == expected


def test_format_hotkey_roundtrip_defaults():
    from snipstax.config import HOTKEY_DEFINITIONS
    from snipstax.hotkeys import format_hotkey, parse_hotkey_string

    for _, _, default in HOTKEY_DEFINITIONS:
        if not default:
            continue
        mods, vk = parse_hotkey_string(default)
        assert format_hotkey(set(mods), vk) == default


def test_vk_special_table_consistency():
    from snipstax.hotkeys import _VK_SPECIAL, _VK_TO_NAME

    for name, vk in _VK_SPECIAL.items():
        assert _VK_TO_NAME[vk] in (name, _VK_TO_NAME[vk])
    assert _VK_SPECIAL["f1"] == 0x70
    assert _VK_SPECIAL["f24"] == 0x87
    assert _VK_SPECIAL["print_screen"] == 0x2C


def test_vk_to_name_covers_alphabet():
    from snipstax.hotkeys import _VK_TO_NAME

    for ch in "abcdefghijklmnopqrstuvwxyz0123456789":
        assert _VK_TO_NAME[ord(ch.upper())] == ch


def test_extract_vk_from_key_with_vk(fake_key_cls):
    from snipstax.hotkeys import extract_vk_from_pynput_key

    assert extract_vk_from_pynput_key(fake_key_cls(0x41)) == 0x41


def test_extract_vk_from_key_without_vk():
    from snipstax.hotkeys import extract_vk_from_pynput_key

    class NoVk:
        pass

    assert extract_vk_from_pynput_key(NoVk()) is None


def test_extract_vk_from_nested_value():
    from snipstax.hotkeys import extract_vk_from_pynput_key

    class Inner:
        vk = 0x41

    class Outer:
        value = Inner

    assert extract_vk_from_pynput_key(Outer()) == 0x41


def test_get_current_modifiers_returns_frozenset():
    from snipstax.hotkeys import get_current_modifiers

    mods = get_current_modifiers()
    assert isinstance(mods, frozenset)
    assert mods <= {"ctrl", "alt", "shift", "win"}


class FakeListener:
    """Records handler callbacks instead of installing a real OS hook."""

    instances = []

    def __init__(self, on_press=None, on_release=None, suppress=None):
        self.on_press = on_press
        self.on_release = on_release
        self.suppress = suppress
        self.started = False
        self.stopped = False
        self.daemon = False
        FakeListener.instances.append(self)

    def start(self):
        self.started = True

    def stop(self):
        self.stopped = True


@pytest.fixture()
def input_manager(monkeypatch):
    from snipstax import hotkeys as hotkeys_mod

    FakeListener.instances.clear()
    monkeypatch.setattr(hotkeys_mod, "pynput_kb", type("M", (), {"Listener": FakeListener}))
    actions = []
    pastes = []
    mgr = hotkeys_mod.GlobalInputManager(
        on_action=actions.append,
        on_paste_detected=lambda: pastes.append(()),
    )
    return mgr, actions, pastes


def test_global_input_manager_construction(input_manager):
    mgr, _, _ = input_manager
    assert mgr._bindings == {}
    assert mgr._listener is None
    assert mgr._paused_for_recording is False


def test_update_bindings_parses_and_skips_invalid(input_manager):
    mgr, _, _ = input_manager
    mgr.update_bindings(
        {
            "fullscreen_clipboard": "ctrl+alt+1",
            "broken": "not+a+hotkey",
            "empty": "",
        }
    )
    assert (frozenset({"ctrl", "alt"}), 0x31) in mgr._bindings
    assert mgr._bindings[(frozenset({"ctrl", "alt"}), 0x31)] == "fullscreen_clipboard"
    assert len(mgr._bindings) == 1


def test_start_stop_listener_lifecycle(input_manager):
    mgr, _, _ = input_manager
    mgr.start()
    listener = mgr._listener
    assert listener is not None and listener.started
    mgr.start()
    assert mgr._listener is listener
    mgr.stop()
    assert listener.stopped
    assert mgr._listener is None
    mgr.stop()
    assert True


def test_hotkey_dispatch(input_manager, fake_key_cls, monkeypatch):
    from snipstax import hotkeys as hotkeys_mod

    monkeypatch.setattr(hotkeys_mod, "get_current_modifiers", lambda: frozenset({"ctrl", "alt"}))
    mgr, actions, _ = input_manager
    mgr.update_bindings({"region_ocr": "ctrl+alt+o"})
    mgr._handle_press(fake_key_cls(VK["o"]))
    _drain()
    assert actions == ["region_ocr"]


def test_modifier_alone_is_ignored(input_manager, fake_key_cls):
    mgr, actions, _ = input_manager
    mgr.update_bindings({"x": "ctrl+alt+1"})
    mgr._handle_press(fake_key_cls(VK["ctrl"]))
    mgr._handle_press(fake_key_cls(VK["alt"]))
    _drain()
    assert actions == []


def test_unbound_key_ignored(input_manager, fake_key_cls):
    mgr, actions, _ = input_manager
    mgr.update_bindings({"a": "ctrl+alt+1"})
    mgr._handle_press(fake_key_cls(VK["a"]))
    _drain()
    assert actions == []


def test_paste_detection(input_manager, fake_key_cls, monkeypatch):
    from snipstax import hotkeys as hotkeys_mod

    monkeypatch.setattr(hotkeys_mod, "get_current_modifiers", lambda: frozenset({"ctrl"}))
    mgr, _, pastes = input_manager
    mgr._handle_press(fake_key_cls(VK["v"]))
    _drain()
    assert pastes == [()]


def test_paste_detection_shift_insert(input_manager, fake_key_cls, monkeypatch):
    from snipstax import hotkeys as hotkeys_mod

    monkeypatch.setattr(hotkeys_mod, "get_current_modifiers", lambda: frozenset({"shift"}))
    mgr, _, pastes = input_manager
    mgr._handle_press(fake_key_cls(VK["insert"]))
    _drain()
    assert pastes == [()]


def test_release_updates_held_state(input_manager, fake_key_cls):
    mgr, _, _ = input_manager
    mgr._held_vks.add(0x56)
    mgr._handle_release(fake_key_cls(VK["v"]))
    assert 0x56 not in mgr._held_vks
    assert mgr._paste_key_held is False


def test_recorder_mode_captures_combo(input_manager, fake_key_cls):
    mgr, _, _ = input_manager
    recorded = []
    mgr.start_recording_hotkey(recorded.append)
    mgr._handle_press(fake_key_cls(VK["a"]))
    _drain()
    assert recorded == ["a"]
    assert mgr._paused_for_recording is False


def test_recorder_esc_cancels(input_manager, fake_key_cls):
    mgr, _, _ = input_manager
    recorded = []
    mgr.start_recording_hotkey(recorded.append)
    mgr._handle_press(fake_key_cls(VK["esc"]))
    _drain()
    assert recorded == ["__CANCEL__"]


def test_recorder_suppresses_actions(input_manager, fake_key_cls):
    mgr, actions, _ = input_manager
    mgr.update_bindings({"x": "ctrl+alt+1"})
    mgr.start_recording_hotkey(lambda combo: None)
    mgr._handle_press(fake_key_cls(VK["digit_1"]))
    _drain()
    assert actions == []


def test_stop_recording_resets_state(input_manager):
    mgr, _, _ = input_manager
    mgr.start_recording_hotkey(lambda combo: None)
    mgr.stop_recording_hotkey()
    assert mgr._paused_for_recording is False
    assert mgr._recorder_cb is None


def test_repeat_debounce(input_manager, fake_key_cls, monkeypatch):
    from snipstax import hotkeys as hotkeys_mod

    monkeypatch.setattr(hotkeys_mod, "get_current_modifiers", lambda: frozenset({"ctrl", "alt"}))
    mgr, actions, _ = input_manager
    mgr.update_bindings({"x": "ctrl+alt+1"})
    mgr._handle_press(fake_key_cls(VK["digit_1"]))
    _drain()
    mgr._handle_press(fake_key_cls(VK["digit_1"]))
    _drain()
    mgr._handle_press(fake_key_cls(VK["digit_1"]))
    _drain()
    assert actions.count("x") == 1


def _drain(timeout: float = 0.2) -> None:
    """Give background dispatch threads a moment to complete."""
    time.sleep(timeout)