"""Where the transcript bubble goes when it would cover a wide icon."""

from __future__ import annotations

from PySide6.QtCore import QRect

_GAP = 8  # px between the icon and the bubble
_EDGE = 4  # px of the screen's edge that the bubble keeps clear


def clear_of_icon(bubble: QRect, icon: QRect, geo: QRect) -> QRect:
    """`bubble` where it is, or beside `icon` if it lies on it: a long text can
    be too high for the room below the icon and for that above it. On the side
    with more room on the screen `geo`."""
    if not bubble.intersects(icon):
        return bubble
    if geo.right() - icon.right() > icon.left() - geo.left():
        x = icon.right() + 1 + _GAP
    else:
        x = icon.left() - _GAP - bubble.width()
    y = min(icon.top(), geo.bottom() + 1 - _EDGE - bubble.height())
    x = max(geo.left() + _EDGE, min(x, geo.right() + 1 - _EDGE - bubble.width()))
    return QRect(x, max(geo.top() + _EDGE, y), bubble.width(), bubble.height())
