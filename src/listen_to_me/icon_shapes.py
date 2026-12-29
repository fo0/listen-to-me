"""The shapes the floating icon can have (`overlay.shape`) and where its window
goes: plain numbers, no Qt.

Whatever the shape, config.json holds the place of the round icon, its "home":
a square of `overlay.size`. The wide shapes grow out of it towards the middle of
the screen. So the icon stays at the edge it was parked at, and once it is round
again it is back in the very same place.

`geo` is always the rectangle of the screen as Qt gives it (a QRect): `right()`
and `bottom()` still belong to it.
"""

from __future__ import annotations

import logging

log = logging.getLogger(__name__)

ROUND = "round"
LINE = "line"
CARD = "card"
DEFAULT_ICON_SHAPE = ROUND
# (config value, name in Settings): the one list that Settings, the overlay and
# the drawing read, like `icon_styles.ICON_STYLES`.
ICON_SHAPES = [
    (ROUND, "Round"),
    (LINE, "One line"),
    (CARD, "Two lines"),
]


def icon_shape(value) -> str:
    """`overlay.shape` as a shape that can be drawn: anything unknown is the
    round one, for the reason `icon_styles.icon_style` gives."""
    if isinstance(value, str) and value in dict(ICON_SHAPES):
        return value
    log.warning("unknown overlay.shape %.60r, drawing the round icon", value)
    return DEFAULT_ICON_SHAPE


def icon_box(shape: str, size: int) -> tuple[int, int]:
    """Width and height in px of the icon in `shape` at the icon size `size`.
    Three times as wide as the round one at most, or it is in the way."""
    if shape == ROUND:
        return size, size
    return 3 * size, size * 44 // 64 if shape == LINE else size


def _right_of_middle(x: int, width: int, geo) -> bool:
    return 2 * x + width > 2 * geo.left() + geo.width()


def window_at(home: tuple[int, int], shape: str, size: int, geo) -> tuple[int, int]:
    """Where the window of the icon goes in `shape` when the round icon would
    be at `home`: from there towards the middle of the screen `geo`."""
    x, y = home
    width, height = icon_box(shape, size)
    if _right_of_middle(x, size, geo):
        x += size - width
    return x, y + (size - height) // 2


def home_of(window: tuple[int, int], shape: str, size: int, geo) -> tuple[int, int]:
    """Where the round icon would be when the window in `shape` was dropped at
    `window`. `window_at` puts it there again: `window_at(home_of(w)) == w`."""
    x, y = window
    width, height = icon_box(shape, size)
    if _right_of_middle(x, width, geo):
        x += width - size
    return x, y - (size - height) // 2


def pulled_in(window: tuple[int, int], shape: str, size: int, geo) -> tuple[int, int]:
    """`window`, moved onto the screen `geo` as far as it hangs over an edge."""
    x, y = window
    width, height = icon_box(shape, size)
    return (
        max(geo.left(), min(x, geo.right() - width)),
        max(geo.top(), min(y, geo.bottom() - height)),
    )
