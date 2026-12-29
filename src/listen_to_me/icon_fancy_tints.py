"""The colours of the fancy style (`icon_look_fancy.py`) as ready brushes."""

from __future__ import annotations

from PySide6.QtGui import QBrush, QConicalGradient

from .icon_anim import IconAnimation
from .icon_paint import CENTER, WHITE, Rgb, by_mode, color, linear, mix, per_mode, radial

_LIGHTS = (
    per_mode("#6a4dff", "#ff2454", "#ffb21f", "#2f7bff"),
    per_mode("#12c7e8", "#ff6a1f", "#ff7a18", "#19b8ff"),
    per_mode("#16d08a", "#e8309c", "#ffd873", "#3ce0d0"),
    per_mode("#ff5e8a", "#ffb03a", "#ff9d2e", "#6a5bff"),
)
_BASE = per_mode("#101240", "#2e0512", "#2c1504", "#04122e")


def _spot(tint: Rgb, stops: tuple[tuple[float, float], ...]) -> QBrush:
    """A round light of radius 1 around the origin."""
    return radial(0, 0, 1, [(at, color(tint, alpha)) for at, alpha in stops])


class Tints:
    """The colours of one mode, or of a moment between two. Kept while the mode
    lasts, which is nearly always."""

    def __init__(self, anim: IconAnimation) -> None:
        lights = self.lights = [by_mode(anim.weights, table) for table in _LIGHTS]
        around = self.around = [by_mode(anim.outside, table) for table in _LIGHTS]
        self.ground = by_mode(anim.weights, _BASE)
        self.base = color(self.ground)
        self.aura = [_spot(c, ((0, 1), (0.64, 0.8), (1, 0))) for c in around[:3]]
        self.blobs = [_spot(c, ((0, 1), (0.45, 0.5), (1, 0))) for c in lights]
        fade = ((0.0, 0.0), (0.24, 1.0), (0.76, 1.0), (1.0, 0.0))
        self.ribbons = [
            tuple(
                linear(-1, 0, 1, 0, [(at, color(mix(c, WHITE, white), a)) for at, a in fade])
                for white in (0.25, 0.82)
            )
            for c in lights[:3]
        ]
        self.sheen = mix(lights[1], WHITE, 0.62)
        rim = QConicalGradient(CENTER, 0.0)
        for i, light in enumerate((0, 3, 2, 1, 0)):
            rim.setColorAt(i / 4, color(mix(around[light], WHITE, 0.35), 0.95))
        self.rim = QBrush(rim)
        self.sparks = [(color(c, 0.35), color(mix(c, WHITE, 0.6))) for c in around]
