"""Shared pytest configuration for the SnipStax unit-test suite.

The suite is intentionally CUDA-free: it never imports torch, rapidocr,
onnxruntime, numpy or transformers, and it runs on the same dependency set as
the application core (pillow, mss, pystray, pynput) plus pytest.
"""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

SRC = Path(__file__).resolve().parents[1] / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))


@pytest.fixture()
def settings_mgr(tmp_path):
    """A SettingsManager pointed at a throwaway settings.json (never the real one)."""
    from snipstax.config import SettingsManager

    return SettingsManager(path=tmp_path / "settings.json")


@pytest.fixture()
def stack_env(tmp_path, settings_mgr, monkeypatch):
    """VirtualStackManager with a temp save folder and fully faked clipboard I/O.

    Returns (manager, calls, events) where `calls` records clipboard interactions so
    tests can assert clipboard behavior without touching the real clipboard.
    """
    from snipstax import stack as stack_mod
    from snipstax.stack import VirtualStackManager

    settings_mgr.data["save_folder"] = str(tmp_path / "captures")
    settings_mgr.data["save_stack_session_to_folder"] = True
    settings_mgr.save()

    calls = {"set_image": 0, "set_text": 0, "text": None, "clear": 0, "seq": 7}
    events = {"notify": [], "state_change": 0}

    def fake_set_clipboard_image(img):
        calls["set_image"] += 1
        calls["seq"] = 1000 + calls["set_image"]
        return calls["seq"]

    def fake_set_clipboard_text(text):
        calls["set_text"] += 1
        calls["text"] = text
        calls["seq"] = 2000 + calls["set_text"]
        return calls["seq"]

    def fake_clear_clipboard(expected_seq=None):
        if expected_seq is None or expected_seq == calls["seq"]:
            calls["clear"] += 1

    def fake_get_clipboard_seq():
        return calls["seq"]

    monkeypatch.setattr(stack_mod, "set_clipboard_image", fake_set_clipboard_image)
    monkeypatch.setattr(stack_mod, "set_clipboard_text", fake_set_clipboard_text)
    monkeypatch.setattr(stack_mod, "clear_clipboard", fake_clear_clipboard)
    monkeypatch.setattr(stack_mod, "get_clipboard_seq", fake_get_clipboard_seq)

    mgr = VirtualStackManager(
        settings_mgr,
        on_state_change=lambda: events.__setitem__("state_change", events["state_change"] + 1),
        on_notify=lambda title, body: events["notify"].append((title, body)),
    )
    return mgr, calls, events


@pytest.fixture()
def tk_root():
    """A withdrawn Tk root; GUI tests skip when no display is available (e.g. service sessions)."""
    tk = pytest.importorskip("tkinter")
    try:
        root = tk.Tk()
    except Exception as exc:  # pragma: no cover - only on display-less machines
        pytest.skip(f"no display available for Tk: {exc}")
    root.withdraw()
    yield root
    try:
        root.destroy()
    except Exception:
        pass


@pytest.fixture()
def small_image():
    """A tiny 20x30 red RGB image (exercises the upscale/pad path)."""
    from snipstax.deps import Image

    return Image.new("RGB", (20, 30), (200, 30, 30))


@pytest.fixture()
def normal_image():
    """A 100x120 RGB image with some drawable content."""
    from snipstax.deps import Image, ImageDraw

    img = Image.new("RGB", (100, 120), (240, 240, 240))
    d = ImageDraw.Draw(img)
    d.rectangle((10, 10, 90, 110), outline=(10, 10, 10), width=3)
    return img


class FakeKey:
    """Stand-in for a pynput key exposing .vk like real Windows keys do."""

    def __init__(self, vk: int):
        self.vk = vk


class FakeResponse:
    """Minimal urllib response context manager for remote-OCR tests."""

    def __init__(self, body: str):
        self._body = body

    def read(self) -> str:
        return self._body

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


@pytest.fixture()
def fake_key_cls():
    return FakeKey


@pytest.fixture()
def fake_response_cls():
    return FakeResponse


class FakeTorchCuda:
    def __init__(self, available: bool, bf16_supported: bool = True):
        self._available = available
        self._bf16 = bf16_supported
        self.emptied = False

    def is_available(self) -> bool:
        return self._available

    def is_bf16_supported(self) -> bool:
        return self._bf16

    def empty_cache(self):
        self.emptied = True


class FakeTorch:
    """Enough of the torch API surface for _resolve_device_and_dtype."""

    def __init__(self, cuda_available: bool = False, bf16_supported: bool = True):
        self.bfloat16 = "bf16"
        self.float16 = "fp16"
        self.float32 = "fp32"
        self.cuda = FakeTorchCuda(cuda_available, bf16_supported)


@pytest.fixture()
def fake_torch_cls():
    return FakeTorch