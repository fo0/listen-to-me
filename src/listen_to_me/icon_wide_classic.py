"""The classic style as a bar: a rack unit with a lit display and a chain of LEDs."""

from __future__ import annotations

from PySide6.QtGui import QFont, QPainter

from .icon_anim import IconAnimation
from .icon_paint import by_mode, color, per_mode, rgb
from .icon_shapes import CARD, LINE
from .icon_wide import Ink, Places, WideLook
from .icon_wide_paint import Bar

_BODY = {
    LINE: Bar(8.0, 184.0, 8.0, 36.0, 6.0),
    CARD: Bar(8.0, 184.0, 8.0, 56.0, 6.0),
}
_TOP = per_mode("#2c2f36", "#4c2f36", "#4c3f26", "#2c3f56")


class ClassicWide(WideLook):
    INK = Ink(rgb("#c4fbef"), QFont.Weight.Medium, glow=0.13)
    PLACES = {
        LINE: Places(mic=(30.0, 22.0, 0.74), words=(51.0, 178.0, 22.0), number=16.5),
        CARD: Places(mic=(32.0, 32.0, 0.92), words=(18.0, 174.0, 25.0), load=25.0,
                     strip=(18.0, 174.0, 49.6, 5.0)),
    }

    def _draw(self, canvas: QPainter, anim: IconAnimation) -> None:
        # To come: for now only the body in the colour of the state.
        body = _BODY[CARD if self.card else LINE]
        canvas.fillPath(body.path, color(by_mode(anim.weights, _TOP)))
