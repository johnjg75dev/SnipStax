"""Dynamic system tray icon renderer.

Extracted verbatim from src/snipstax/main.py section 12 (original lines
3145-3147 and 3149-3185)."""

from __future__ import annotations

from snipstax.appicon import load_app_icon_image
from snipstax.deps import Image, ImageDraw, ImageFont
# ==============================================================================
# 12. DYNAMIC SYSTEM TRAY ICON RENDERER
# ==============================================================================

def build_tray_icon_image(stack_count: int = 0) -> Image.Image:
    size = 64
    base = load_app_icon_image()
    if base is not None:
        img = base.resize((size, size), Image.Resampling.LANCZOS)
    else:
        img = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)

    if base is None:
        # Rounded dark slate square background
        d.rounded_rectangle((4, 4, 60, 60), radius=14, fill=(15, 23, 42, 255), outline=(56, 189, 248, 255), width=3)

        # Viewfinder / snip corner brackets
        c = (56, 189, 248, 255)
        # Top-left
        d.line((14, 24, 14, 14, 24, 14), fill=c, width=4)
        # Top-right
        d.line((40, 14, 50, 14, 50, 24), fill=c, width=4)
        # Bottom-left
        d.line((14, 40, 14, 50, 24, 50), fill=c, width=4)
        # Bottom-right
        d.line((40, 50, 50, 50, 50, 40), fill=c, width=4)

        # Inner lens / stack layer motif
        d.rectangle((22, 22, 42, 42), outline=(248, 250, 252, 230), width=3)

    if stack_count > 0:
        badge_txt = str(stack_count) if stack_count < 100 else "99+"
        bx1, by1, bx2, by2 = 30, 30, 62, 62
        d.ellipse((bx1, by1, bx2, by2), fill=(239, 68, 68, 255), outline=(255, 255, 255, 255), width=2)
        try:
            font = ImageFont.truetype("arialbd.ttf", 19 if len(badge_txt) <= 2 else 13)
        except Exception:
            font = ImageFont.load_default()
        bbox = d.textbbox((0, 0), badge_txt, font=font)
        tw, th = bbox[2] - bbox[0], bbox[3] - bbox[1]
        tx = (bx1 + bx2 - tw) // 2 - bbox[0]
        ty = (by1 + by2 - th) // 2 - bbox[1]
        d.text((tx, ty), badge_txt, fill=(255, 255, 255, 255), font=font)

    return img
