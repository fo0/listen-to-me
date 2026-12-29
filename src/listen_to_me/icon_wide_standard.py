"""The standard style as a bar: a dark plate with words in it, and the wavy,
colourful ring as a line around it."""

from __future__ import annotations

from PySide6.QtGui import QFont, QPainter

from .icon_anim import IconAnimation
from .icon_paint import by_mode, color, per_mode, rgb
from .icon_shapes import CARD, LINE
from .icon_wide import Ink, Places, WideLook
from .icon_wide_paint import Bar

_BODY = {
    LINE: Bar(23.0, 169.0, 22.0, 22.0, 16.6),
    CARD: Bar(21.8, 170.2, 20.5, 40.0, 16.6),
}
_TOP = per_mode("#1c1c1e", "#3a1c1e", "#3a2c1e", "#1c2c3e")


class StandardWide(WideLook):
    INK = Ink(rgb("#f2f2f2"), QFont.Weight.Medium)
    PLACES = {
        LINE: Places(mic=(23.5, 22.0, 0.82), words=(40.0, 177.0, 22.0), number=13.0),
        CARD: Places(mic=(27.0, 29.0, 0.84), words=(15.5, 176.5, 27.8), rest=28.0, load=31.5),
    }

    def _draw(self, canvas: QPainter, anim: IconAnimation) -> None:
        # To come: for now only the body in the colour of the state.
        body = _BODY[CARD if self.card else LINE]
        canvas.fillPath(body.path, color(by_mode(anim.weights, _TOP)))
