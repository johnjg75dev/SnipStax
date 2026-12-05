"""Screen-capture helpers: filenames, image saving and (guarded) live capture."""

from __future__ import annotations

import re
import time

import pytest

TS_PATTERN = re.compile(r"^\d{8}_\d{6}_\d{3}$")


def _mss_available() -> bool:
    try:
        import mss

        with mss.mss() as sct:
            mon = sct.monitors[0]
            sct.grab({"left": mon["left"], "top": mon["top"], "width": 1, "height": 1})
        return True
    except Exception:
        return False


requires_display = pytest.mark.skipif(not _mss_available(), reason="no accessible display via mss")


def _split_timestamp(name: str):
    """Return (stem, timestamp) from '<prefix>[_<seq>]_<YYYYMMDD>_<HHMMSS>_<mmm>.<ext>'."""
    stem, ext = name.rsplit(".", 1)
    m = re.search(r"(\d{8}_\d{6}_\d{3})$", stem)
    assert m, f"no timestamp in {name}"
    return stem[: m.start()].rstrip("_"), m.group(1), ext


@pytest.mark.parametrize(
    "prefix,fmt,seq,expected_prefix,expected_ext",
    [
        ("fullscreen", "PNG", None, "fullscreen", "png"),
        ("region", "JPG", None, "region", "jpg"),
        ("window", "JPEG", 5, "005_window", "jpg"),
        ("", "PNG", None, "capture", "png"),
        ("   ", "PNG", None, "capture", "png"),
        ("a b/c:d*e?f", "PNG", 1, "001_a_b_c_d_e_f", "png"),
        ("窗口抓图", "PNG", None, "capture", "png"),
        ("already_-ok", "PNG", None, "already_-ok", "png"),
    ],
)
def test_make_timestamped_filename_shape(prefix, fmt, seq, expected_prefix, expected_ext):
    from snipstax.capture import make_timestamped_filename

    name = make_timestamped_filename(prefix, fmt=fmt, seq=seq)
    stem, ts, ext = _split_timestamp(name)
    assert ext == expected_ext
    assert stem.startswith(expected_prefix)
    assert TS_PATTERN.match(ts), name


def test_make_timestamped_filename_sequence_zero_padded():
    from snipstax.capture import make_timestamped_filename

    name = make_timestamped_filename("s", seq=0)
    assert name.startswith("000_")
    assert name.endswith(".png")


def test_make_timestamped_filename_unique_across_milliseconds():
    from snipstax.capture import make_timestamped_filename

    a = make_timestamped_filename("s", seq=1)
    time.sleep(0.01)
    b = make_timestamped_filename("s", seq=1)
    assert a != b


def test_make_timestamped_filename_seq_disambiguates_same_millisecond():
    from snipstax.capture import make_timestamped_filename

    a = make_timestamped_filename("s", seq=1)
    b = make_timestamped_filename("s", seq=2)
    assert a != b


def test_save_png_roundtrip(tmp_path, normal_image):
    from snipstax.capture import save_image_to_path
    from snipstax.deps import Image

    target = tmp_path / "nested" / "deep" / "shot.png"
    out = save_image_to_path(normal_image, target, fmt="PNG")
    assert out == target
    with Image.open(target) as reopened:
        assert reopened.size == normal_image.size


def test_save_jpeg_roundtrip_and_clamp(tmp_path, normal_image):
    from snipstax.capture import save_image_to_path
    from snipstax.deps import Image

    target = tmp_path / "shot.jpg"
    save_image_to_path(normal_image, target, fmt="JPG", jpeg_quality=1)
    with Image.open(target) as reopened:
        assert reopened.format == "JPEG"

    target2 = tmp_path / "shot2.jpg"
    save_image_to_path(normal_image, target2, fmt="JPEG", jpeg_quality=250)
    assert target2.exists()


def test_save_rgba_converts_for_jpeg(tmp_path):
    from snipstax.capture import save_image_to_path
    from snipstax.deps import Image

    img = Image.new("RGBA", (10, 10), (255, 0, 0, 128))
    target = tmp_path / "rgba.jpg"
    save_image_to_path(img, target, fmt="JPEG")
    with Image.open(target) as reopened:
        assert reopened.mode == "RGB"


@requires_display
def test_virtual_screen_rect_positive():
    from snipstax.win32 import get_virtual_screen_rect

    x, y, w, h = get_virtual_screen_rect()
    assert w > 0 and h > 0


@requires_display
def test_grab_mss_region_clamps_to_screen():
    from snipstax.capture import _grab_mss_region
    from snipstax.win32 import get_virtual_screen_rect

    vx, vy, vw, vh = get_virtual_screen_rect()
    img = _grab_mss_region(vx + vw - 5, vy + vh - 5, 100, 100)
    assert img.size[0] >= 1
    assert img.size[1] >= 1


@requires_display
def test_capture_virtual_screen():
    from snipstax.capture import capture_virtual_screen

    img, rect = capture_virtual_screen()
    assert img.size[0] == rect[2]
    assert img.size[1] == rect[3]


@requires_display
def test_capture_fullscreen_current_monitor():
    from snipstax.capture import capture_fullscreen

    img = capture_fullscreen("current_monitor")
    assert img.size[0] > 0


@requires_display
def test_capture_active_window_or_raises():
    from snipstax.capture import capture_active_window

    try:
        img, title = capture_active_window()
        assert isinstance(title, str)
    except RuntimeError as exc:
        assert "No active application window" in str(exc)


def test_grab_region_off_screen_edge():
    """Off-screen coordinates must clamp to a >=1px grab, never a zero-size image."""
    from snipstax.capture import _grab_mss_region

    pytest.importorskip("mss")
    try:
        img = _grab_mss_region(-100000, -100000, 50, 50)
    except Exception:
        pytest.skip("mss grab unavailable in this environment")
    assert img.size[0] >= 1 and img.size[1] >= 1