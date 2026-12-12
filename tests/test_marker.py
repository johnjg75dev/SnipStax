"""Non-destructive marker rendering at original screenshot resolution."""
from __future__ import annotations

import pytest
from PIL import Image

from snipstax.marker import MarkerDocument, preview_to_image


def test_marker_draws_multiple_colors_without_changing_source():
    source = Image.new("RGB", (80, 60), "white")
    document = MarkerDocument(source)
    document.add_stroke("#ff0000", 5, [(5, 10), (40, 10)])
    document.add_stroke("#0000ff", 7, [(50, 20), (50, 45)])
    result = document.render()
    assert result.size == source.size
    assert result.getpixel((20, 10)) == (255, 0, 0)
    assert result.getpixel((50, 30)) == (0, 0, 255)
    assert source.getpixel((20, 10)) == (255, 255, 255)
    assert source.getpixel((50, 30)) == (255, 255, 255)


def test_marker_single_dot_undo_and_clear():
    source = Image.new("RGB", (20, 20), "white")
    doc = MarkerDocument(source)
    doc.add_stroke("black", 5, [(10, 10)])
    assert doc.render().getpixel((10, 10)) == (0, 0, 0)
    assert doc.undo() and not doc.undo()
    assert doc.render().tobytes() == source.tobytes()
    doc.add_stroke("red", 3, [(2, 2), (10, 10)])
    doc.clear()
    assert doc.render().tobytes() == source.tobytes()


def test_preview_mapping_handles_scaling_edges_and_clamping():
    assert preview_to_image(0, 0, (100, 50), (1000, 500)) == (0, 0)
    assert preview_to_image(99, 49, (100, 50), (1000, 500)) == (999, 499)
    assert preview_to_image(-10, 900, (100, 50), (1000, 500)) == (0, 499)
    assert preview_to_image(0, 0, (1, 1), (12, 10)) == (0, 0)
    with pytest.raises(ValueError):
        preview_to_image(0, 0, (0, 50), (1000, 500))


def test_marker_stroke_is_clipped_and_validated():
    doc = MarkerDocument(Image.new("RGB", (10, 10), "white"))
    doc.add_stroke("red", 2, [(-5, -2), (50, 50)])
    assert doc.strokes[0].points == ((0, 0), (9, 9))
    with pytest.raises(ValueError): doc.add_stroke("red", 0, [(1, 1)])
    with pytest.raises(ValueError): doc.add_stroke("not-a-color", 3, [(1, 1)])


def test_marker_eraser_redo_and_shapes():
    source = Image.new("RGB", (60, 60), "white")
    doc = MarkerDocument(source)
    # Filled rectangle covers center
    doc.add_shape("rect", "#ff0000", 3, (10, 10), (40, 40), filled=True)
    assert doc.render().getpixel((25, 25)) == (255, 0, 0)
    # Eraser restores original white pixel
    doc.add_stroke("#000000", 12, [(25, 25)], tool="eraser")
    assert doc.render().getpixel((25, 25)) == (255, 255, 255)
    # Undo eraser restores red fill; redo re-applies eraser
    assert doc.undo() is True
    assert doc.render().getpixel((25, 25)) == (255, 0, 0)
    assert doc.redo() is True
    assert doc.render().getpixel((25, 25)) == (255, 255, 255)
    # Hollow oval draws border only
    doc.clear()
    doc.add_shape("oval", "#0000ff", 4, (10, 10), (50, 50), filled=False)
    rendered = doc.render()
    assert rendered.getpixel((30, 30)) == (255, 255, 255)
    assert rendered.getpixel((30, 11)) == (0, 0, 255)
    # Adding a new shape clears redo stack
    assert doc.undo() is True
    doc.add_shape("rect", "#00ff00", 2, (5, 5), (20, 20), filled=False)
    assert doc.redo() is False
