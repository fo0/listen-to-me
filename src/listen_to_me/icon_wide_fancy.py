"""The fancy style as a bar: a glass capsule with moving light in it."""

from __future__ import annotations

from PySide6.QtGui import QPainter

from .icon_anim import IconAnimation
from .icon_paint import by_mode, color, per_mode
from .icon_shapes import CARD, LINE
from .icon_wide import Ink, Places, WideLook
from .icon_wide_paint import Bar

_BODY = {
    LINE: Bar(21.6, 170.4, 22.0, 22.0, 17.4),
    CARD: Bar(24.8, 167.2, 24.8, 39.2, 20.0),
}
_TOP = per_mode("#101240", "#2e0512", "#2c1504", "#04122e")


class FancyWide(WideLook):
    INK = Ink(shade=0.5, waiting=0.86)
    PLACES = {
        LINE: Places(mic=(23.5, 22.0, 0.74), words=(45.0, 178.0, 22.0), number=13.0),
        CARD: Places(mic=(27.0, 32.0, 0.86), words=(16.0, 176.0, 24.5),
                     strip=(10.0, 182.0, 49.5, 6.4)),
    }

    def _draw(self, canvas: QPainter, anim: IconAnimation) -> None:
        # To come: for now only the body in the colour of the state.
        body = _BODY[CARD if self.card else LINE]
        canvas.fillPath(body.path, color(by_mode(anim.weights, _TOP)))
