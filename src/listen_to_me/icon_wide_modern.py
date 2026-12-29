"""The modern style as a bar: a flat tile in one colour per state, the words on a
deeper tone of it."""

from __future__ import annotations

from PySide6.QtGui import QPainter

from .icon_anim import IconAnimation
from .icon_paint import by_mode, color, per_mode
from .icon_shapes import CARD, LINE
from .icon_wide import Ink, Places, WideLook
from .icon_wide_paint import Bar

_BODY = {
    LINE: Bar(17.0, 175.0, 17.0, 27.0, 13.0),
    CARD: Bar(22.0, 170.0, 22.0, 42.0, 18.0),
}
_TOP = per_mode("#4259dc", "#cf2347", "#b44407", "#2059e0")


class ModernWide(WideLook):
    INK = Ink(waiting=0.92)
    PLACES = {
        LINE: Places(mic=(24.0, 22.0, 0.74), words=(43.5, 179.0, 22.0), number=11.5),
        CARD: Places(mic=(27.0, 32.0, 0.9), words=(15.0, 177.0, 24.5), load=24.5,
                     strip=(15.0, 177.0, 49.4, 10.5)),
    }

    def _draw(self, canvas: QPainter, anim: IconAnimation) -> None:
        # To come: for now only the body in the colour of the state.
        body = _BODY[CARD if self.card else LINE]
        canvas.fillPath(body.path, color(by_mode(anim.weights, _TOP)))
