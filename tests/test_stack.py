"""Virtual stack engine: ordering, clipboard sync, rewind, sessions, persistence."""

from __future__ import annotations

from pathlib import Path

import pytest


def _push(mgr, img, mode="region", title=""):
    return mgr.push_capture(img, mode, title)


def test_stack_item_defaults(normal_image):
    from snipstax.stack import StackItem

    item = StackItem(item_id=1, image=normal_image, captured_at="now", source_mode="region", title="t")
    assert item.saved_path is None
    assert item.status == "active"


def test_push_lifo_puts_latest_on_clipboard(stack_env, normal_image, small_image):
    mgr, calls, events = stack_env
    _push(mgr, normal_image, "region", "first")
    _push(mgr, small_image, "window", "second")
    state = mgr.snapshot_state()
    assert state["active_count"] == 2
    assert state["top_item_id"] == 2
    assert calls["set_image"] == 2


def test_push_creates_session_folder(stack_env, normal_image, tmp_path):
    mgr, calls, events = stack_env
    _push(mgr, normal_image, "region")
    session = mgr.session_dir
    assert session is not None
    assert session.is_dir()
    assert session.parent == Path(mgr.settings_mgr.get()["save_folder"])
    assert session.name.startswith("Session_")


def test_push_saves_image_into_session(stack_env, normal_image):
    mgr, calls, events = stack_env
    item = _push(mgr, normal_image, "region")
    assert item.saved_path is not None
    assert item.saved_path.exists()
    assert item.saved_path.parent == mgr.session_dir


def test_push_notifies(stack_env, normal_image):
    mgr, calls, events = stack_env
    _push(mgr, normal_image, "region")
    titles = [t for t, _ in events["notify"]]
    assert any("Added to Stack" in t for t in titles)


def test_fifo_order(stack_env, normal_image, small_image):
    mgr, calls, events = stack_env
    mgr.settings_mgr.data["stack_order"] = "FIFO"
    mgr.settings_mgr.save()
    _push(mgr, normal_image, "region", "first")
    _push(mgr, small_image, "window", "second")
    state = mgr.snapshot_state()
    assert state["top_item_id"] == 1
    mgr.manual_advance()
    state = mgr.snapshot_state()
    assert state["top_item_id"] == 2


def test_no_session_when_disabled(stack_env, normal_image, tmp_path):
    mgr, calls, events = stack_env
    mgr.settings_mgr.data["save_stack_session_to_folder"] = False
    mgr.settings_mgr.save()
    item = _push(mgr, normal_image, "region")
    assert mgr.session_dir is None
    assert item.saved_path is None


def test_manual_advance_lifo(stack_env, normal_image, small_image):
    mgr, calls, events = stack_env
    _push(mgr, normal_image, "region", "first")
    _push(mgr, small_image, "window", "second")
    mgr.manual_advance()
    state = mgr.snapshot_state()
    assert state["active_count"] == 1
    assert state["popped_count"] == 1
    assert state["top_item_id"] == 1
    assert [t for t, _ in events["notify"] if t == "Stack Advanced"]


def test_manual_advance_empty(stack_env):
    mgr, calls, events = stack_env
    mgr.manual_advance()
    assert any(t == "Stack Empty" for t, _ in events["notify"])


def test_rewind_restores_popped(stack_env, normal_image, small_image):
    mgr, calls, events = stack_env
    _push(mgr, normal_image, "region", "first")
    _push(mgr, small_image, "window", "second")
    mgr.manual_advance()
    state = mgr.snapshot_state()
    assert state["active_count"] == 1
    restored = mgr.rewind()
    assert restored == 1
    state = mgr.snapshot_state()
    assert state["active_count"] == 2
    assert state["popped_count"] == 0
    assert state["top_item_id"] == 2


def test_rewind_uses_configured_steps(stack_env, normal_image, small_image):
    mgr, calls, events = stack_env
    mgr.settings_mgr.data["rewind_steps"] = 2
    mgr.settings_mgr.save()
    _push(mgr, normal_image, "a")
    _push(mgr, small_image, "b")
    mgr.manual_advance()
    mgr.manual_advance()
    assert mgr.snapshot_state()["active_count"] == 0
    assert mgr.rewind() == 2
    assert mgr.snapshot_state()["active_count"] == 2


def test_rewind_explicit_steps_clamped(stack_env, normal_image, small_image):
    mgr, calls, events = stack_env
    _push(mgr, normal_image, "a")
    _push(mgr, small_image, "b")
    mgr.manual_advance()
    assert mgr.rewind(99) == 1


def test_rewind_nothing_to_restore(stack_env):
    mgr, calls, events = stack_env
    assert mgr.rewind() == 0
    assert any(t == "Nothing to Rewind" for t, _ in events["notify"])


def test_paste_pop_when_clipboard_matches(stack_env, normal_image, small_image):
    mgr, calls, events = stack_env
    _push(mgr, normal_image, "region", "first")
    _push(mgr, small_image, "window", "second")
    calls["seq"] = 1002  # matches second push's returned clipboard seq
    mgr.handle_paste_trigger()
    mgr._finalize_paste_pop()
    state = mgr.snapshot_state()
    assert state["active_count"] == 1
    assert state["top_item_id"] == 1


def test_paste_ignored_when_clipboard_overwritten(stack_env, normal_image, small_image):
    mgr, calls, events = stack_env
    _push(mgr, normal_image, "a")
    _push(mgr, small_image, "b")
    calls["seq"] = 99999  # user replaced clipboard contents
    mgr.handle_paste_trigger()
    mgr._finalize_paste_pop()
    assert mgr.snapshot_state()["active_count"] == 2


def test_paste_respects_auto_pop_disabled(stack_env, normal_image):
    mgr, calls, events = stack_env
    mgr.settings_mgr.data["auto_pop_on_paste"] = False
    mgr.settings_mgr.save()
    _push(mgr, normal_image, "a")
    calls["seq"] = 1001
    mgr.handle_paste_trigger()
    assert mgr.snapshot_state()["active_count"] == 1


def test_paste_delay_clamped(stack_env, normal_image, monkeypatch):
    mgr, calls, events = stack_env
    mgr.settings_mgr.data["paste_pop_delay_ms"] = 1
    mgr.settings_mgr.save()
    _push(mgr, normal_image, "a")
    timers = []

    class FakeTimer:
        def __init__(self, delay, fn):
            self.delay = delay
            self.fn = fn
            timers.append(self)

        def start(self):
            pass

    import snipstax.stack as stack_mod

    monkeypatch.setattr(stack_mod.threading, "Timer", FakeTimer)
    calls["seq"] = 1001
    mgr.handle_paste_trigger()
    assert timers and timers[0].delay >= 0.08


def test_stack_empty_clears_clipboard(stack_env, normal_image, small_image):
    mgr, calls, events = stack_env
    _push(mgr, normal_image, "a")
    _push(mgr, small_image, "b")
    mgr.manual_advance()
    mgr.manual_advance()
    assert mgr.snapshot_state()["active_count"] == 0
    assert calls["clear"] == 1


def test_clear_resets_everything(stack_env, normal_image):
    mgr, calls, events = stack_env
    _push(mgr, normal_image, "a")
    mgr.clear_stack()
    state = mgr.snapshot_state()
    assert state["active_count"] == 0
    assert state["total_count"] == 0
    assert mgr.session_dir is None
    assert calls["clear"] == 1


def test_clear_when_disabled_does_not_touch_clipboard(stack_env, normal_image):
    mgr, calls, events = stack_env
    mgr.settings_mgr.data["clear_clipboard_when_empty"] = False
    mgr.settings_mgr.save()
    _push(mgr, normal_image, "a")
    mgr.clear_stack()
    assert calls["clear"] == 0


def test_push_after_empty_starts_new_session(stack_env, normal_image, small_image):
    mgr, calls, events = stack_env
    _push(mgr, normal_image, "a")
    mgr.manual_advance()
    state_after_pop = mgr.snapshot_state()
    # Popped history keeps the item around for rewind until the next push.
    assert state_after_pop["active_count"] == 0
    assert state_after_pop["popped_count"] == 1
    _push(mgr, small_image, "b")
    state = mgr.snapshot_state()
    assert state["total_count"] == 1
    assert state["active_count"] == 1
    assert mgr._next_id == 2
    assert mgr.session_dir is not None and mgr.session_dir.name.startswith("Session_")
    assert mgr.items[0].saved_path.parent == mgr.session_dir


def test_snapshot_state_shape(stack_env, normal_image):
    mgr, calls, events = stack_env
    _push(mgr, normal_image, "a")
    state = mgr.snapshot_state()
    for key in ("active_count", "popped_count", "total_count", "session_dir", "order", "top_item_id", "active_items", "popped_items"):
        assert key in state
    assert len(state["active_items"]) == 1


def test_restore_top_to_clipboard(stack_env, normal_image):
    mgr, calls, events = stack_env
    _push(mgr, normal_image, "a")
    calls["set_image"] = 0
    assert mgr.restore_top_to_clipboard() is True
    assert calls["set_image"] == 1


def test_restore_top_to_clipboard_empty(stack_env):
    mgr, calls, events = stack_env
    assert mgr.restore_top_to_clipboard() is False


def test_save_session_now(stack_env, normal_image, small_image):
    mgr, calls, events = stack_env
    _push(mgr, normal_image, "a")
    _push(mgr, small_image, "b")
    out = mgr.save_session_now()
    assert out.is_dir()
    assert all(item.saved_path and item.saved_path.exists() for item in mgr.items)


def test_save_session_now_empty(stack_env):
    mgr, calls, events = stack_env
    assert mgr.save_session_now() is None


def test_state_change_fires(stack_env, normal_image):
    mgr, calls, events = stack_env
    before = events["state_change"]
    _push(mgr, normal_image, "a")
    assert events["state_change"] > before


def test_jpeg_session_format(stack_env, normal_image):
    mgr, calls, events = stack_env
    mgr.settings_mgr.data["image_format"] = "JPG"
    mgr.settings_mgr.save()
    item = _push(mgr, normal_image, "a")
    assert item.saved_path.suffix == ".jpg"