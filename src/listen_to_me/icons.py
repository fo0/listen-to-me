"""Microphone icons drawn with Pillow — no binary assets needed."""

from __future__ import annotations

COLORS = {
    "idle": "#9aa0a6",
    "recording": "#e5484d",
    "processing": "#f2a33c",
    "app": "#3d8bfd",
    # Renders at >= 4.0:1 against both light (#eceff5) and dark (#101114) sidebars.
    "brand": "#4c68ec",
}

# High-contrast variants for light taskbars (#f3f3f3) and light sidebars (#eceff5):
# every entry clears >= 4.5:1 against both surfaces.
COLORS_LIGHT = {
    "idle": "#4b5563",
    "recording": "#c8282e",
    "processing": "#a14908",
    "app": "#3b56d6",
    "brand": "#3b56d6",
}


def _draw_mic(draw, color, scale: float, dx: float = 0.0, dy: float = 0.0) -> None:
    """Draw the microphone glyph (designed on a 64x64 grid) scaled/offset."""
    stroke = max(2, round(5 * scale))

    def box(*values):
        # Alternating x/y coordinates: even indices are x, odd are y.
        return [v * scale + (dx if i % 2 == 0 else dy) for i, v in enumerate(values)]

    # capsule body
    draw.rounded_rectangle(box(23, 6, 41, 38), radius=9 * scale, fill=color)
    # pickup arc
    draw.arc(box(15, 18, 49, 48), start=0, end=180, fill=color, width=stroke)
    # stem and base
    draw.line(box(32, 48, 32, 56), fill=color, width=stroke)
    draw.line(box(22, 57, 42, 57), fill=color, width=stroke)


def _draw_system_badge(draw, scale: float, light_bg: bool) -> None:
    """Draw a high-contrast corner badge to distinguish system-audio recording."""
    cx, cy = 49.0 * scale, 49.0 * scale
    outer_r = max(3.0, 12.5 * scale)
    inner_r = max(2.0, 8.5 * scale)
    ring_color = "#f3f3f3" if light_bg else "#17181c"
    dot_color = "#2563eb" if light_bg else "#38bdf8"
    draw.ellipse((cx - outer_r, cy - outer_r, cx + outer_r, cy + outer_r), fill=ring_color)
    draw.ellipse((cx - inner_r, cy - inner_r, cx + inner_r, cy + inner_r), fill=dot_color)


def mic_image(
    state: str = "idle",
    size: int = 64,
    *,
    light_bg: bool = False,
    badge: str | None = None,
):
    from PIL import Image, ImageDraw

    palette = COLORS_LIGHT if light_bg else COLORS
    color = palette.get(state, palette["idle"])
    image = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    draw = ImageDraw.Draw(image)
    scale = size / 64.0
    _draw_mic(draw, color, scale)
    if badge == "system":
        _draw_system_badge(draw, scale, light_bg)
    return image
