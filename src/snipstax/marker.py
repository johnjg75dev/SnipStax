"""Resolution-independent, non-destructive markup strokes, shapes, and eraser."""
from __future__ import annotations

from dataclasses import dataclass
from typing import List, Sequence, Tuple

from PIL import Image, ImageColor, ImageDraw

Point = Tuple[int, int]


@dataclass(frozen=True)
class MarkerStroke:
    color: str
    width: int
    points: Tuple[Point, ...]
    tool: str = "brush"  # brush | eraser | rect | oval
    filled: bool = False


class MarkerDocument:
    """Keep edits separate from the source until the user applies them."""
    def __init__(self, image: Image.Image):
        self._original = image.copy()
        self.strokes: List[MarkerStroke] = []
        self._redo_stack: List[MarkerStroke] = []

    @property
    def size(self) -> Tuple[int, int]:
        return self._original.size

    def _bound_points(self, points: Sequence[Point]) -> Tuple[Point, ...]:
        max_x, max_y = self.size[0] - 1, self.size[1] - 1
        return tuple((max(0, min(max_x, int(x))), max(0, min(max_y, int(y)))) for x, y in points)

    def add_stroke(self, color: str, width: int, points: Sequence[Point], tool: str = "brush") -> None:
        if not points:
            return
        if tool not in ("brush", "eraser"):
            raise ValueError(f"Unsupported stroke tool: {tool}")
        if tool == "brush":
            ImageColor.getrgb(color)  # validate before storing
        if not 1 <= int(width) <= 100:
            raise ValueError("Marker width must be between 1 and 100 pixels.")
        bounded = self._bound_points(points)
        self.strokes.append(MarkerStroke(color, int(width), bounded, tool=tool))
        self._redo_stack.clear()

    def add_shape(self, tool: str, color: str, width: int, start: Point, end: Point, filled: bool = False) -> None:
        if tool not in ("rect", "oval"):
            raise ValueError(f"Unsupported shape tool: {tool}")
        ImageColor.getrgb(color)
        if not 1 <= int(width) <= 100:
            raise ValueError("Shape border width must be between 1 and 100 pixels.")
        bounded = self._bound_points((start, end))
        self.strokes.append(MarkerStroke(color, int(width), bounded, tool=tool, filled=bool(filled)))
        self._redo_stack.clear()

    def undo(self) -> bool:
        if not self.strokes:
            return False
        self._redo_stack.append(self.strokes.pop())
        return True

    def redo(self) -> bool:
        if not self._redo_stack:
            return False
        self.strokes.append(self._redo_stack.pop())
        return True

    def clear(self) -> None:
        self.strokes.clear()
        self._redo_stack.clear()

    def render(self) -> Image.Image:
        # Render markup onto a transparent RGBA layer so eraser restores original pixels cleanly.
        markup = Image.new("RGBA", self.size, (0, 0, 0, 0))
        draw = ImageDraw.Draw(markup)
        for stroke in self.strokes:
            if stroke.tool == "eraser":
                rgba = (0, 0, 0, 0)
                if len(stroke.points) > 1:
                    draw.line(stroke.points, fill=rgba, width=stroke.width, joint="curve")
                radius = stroke.width / 2
                for x, y in stroke.points:
                    draw.ellipse((x - radius, y - radius, x + radius, y + radius), fill=rgba)
            elif stroke.tool in ("rect", "oval"):
                if len(stroke.points) < 2:
                    continue
                (x1, y1), (x2, y2) = stroke.points[0], stroke.points[-1]
                box = (min(x1, x2), min(y1, y2), max(x1, x2), max(y1, y2))
                rgb = ImageColor.getrgb(stroke.color)
                rgba = (*rgb[:3], 255)
                fn = draw.rectangle if stroke.tool == "rect" else draw.ellipse
                if stroke.filled:
                    fn(box, fill=rgba, outline=rgba)
                else:
                    fn(box, outline=rgba, width=stroke.width)
            else:
                rgb = ImageColor.getrgb(stroke.color)
                rgba = (*rgb[:3], 255)
                if len(stroke.points) > 1:
                    draw.line(stroke.points, fill=rgba, width=stroke.width, joint="curve")
                radius = stroke.width / 2
                # Round caps and joins also make a single click a visible dot.
                for x, y in stroke.points:
                    draw.ellipse((x - radius, y - radius, x + radius, y + radius), fill=rgba)

        base = self._original.convert("RGBA")
        composited = Image.alpha_composite(base, markup)
        if self._original.mode == "RGBA":
            return composited
        return composited.convert(self._original.mode)


def preview_to_image(x: float, y: float, preview_size: Tuple[int, int], image_size: Tuple[int, int]) -> Point:
    """Map a fitted preview point back to original pixels, including the edges."""
    pw, ph = preview_size
    iw, ih = image_size
    if min(pw, ph, iw, ih) < 1:
        raise ValueError("Image and preview sizes must be positive.")
    px = max(0.0, min(pw - 1, x))
    py = max(0.0, min(ph - 1, y))
    return (round(px * (iw - 1) / max(1, pw - 1)), round(py * (ih - 1) / max(1, ph - 1)))
