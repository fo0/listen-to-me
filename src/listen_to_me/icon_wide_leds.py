"""The LED chains on the display of the classic style's bar.

Every light is a few whole device pixels, all of one size: at these sizes one
that lies between the pixels is a blur, and an uneven gap stands out. So a chain
is made for one resolution, as a picture of all its lights per colour, and a
frame only copies the ones that are on.
"""

from __future__ import annotations

import math
from functools import lru_cache
from typing import NamedTuple

from PySide6.QtCore import QRectF, Qt
from PySide6.QtGui import QColor, QImage, QPainter, QPainterPath

from .icon_anim import IDLE, PROCESSING, PROGRESS, RECORDING, IconAnimation, smoothstep
from .icon_look_classic import (
    AMBER,
    BLUE,
    GREEN,
    IDLE_LIGHT,
    RED,
    YELLOW,
    meter_level,
)
from .icon_paint import WHITE, Rgb, color, mix, painting

_OFF = QColor("#20242b")
_BODY = 0.76  # width of a light against the distance to the next one
_COMET_SPEED = 0.62  # chains per second
_COMET_ROUND = 1.25  # its way in chains, before it comes again
_HELD = 0.9  # how bright the light is that stays behind at the peak

Lights = list[float]  # how bright each light of a chain is, 0-1


class Chain(NamedTuple):
    """A row of lights: its ends, the middle and the height in units, and how
    many lights it is to have, as far as whole pixels allow."""

    left: float
    right: float
    middle: float
    height: float
    count: int


class _Cut(NamedTuple):
    """A chain in device pixels."""

    left: int
    top: int
    step: int  # from light to light
    body: int  # width of a light
    height: int
    count: int
    halo: int  # how far the glow reaches above and below


@lru_cache(maxsize=16)
def _cut(chain: Chain, scale: float) -> _Cut:
    left = round(chain.left * scale)
    wide = round(chain.right * scale) - left
    ideal = wide / chain.count
    # The one of the two steps that leaves less of the way empty.
    step = min((max(2, math.floor(ideal)), max(2, math.ceil(ideal))),
               key=lambda step: (wide - wide // step * step, abs(step - ideal)))
    body = min(step - 1, max(1, round(step * _BODY)))
    count = max(1, (wide + step - body) // step)
    left += (wide - count * step + step - body) // 2
    high = max(1, round(chain.height * scale))
    return _Cut(left, round(chain.middle * scale - high / 2), step, body, high, count,
                max(1, round(1.3 * scale)))


def _heat(share: float) -> Rgb:
    return GREEN if share < 0.62 else YELLOW if share < 0.84 else RED


@lru_cache(maxsize=48)
def _picture(cut: _Cut, scale: float, tint: Rgb | None, lit: bool) -> QImage:
    """All lights of a chain, off or on in `tint` (None = by their level). Up to
    eighteen per icon, and Settings may show one beside that on the desktop."""
    image = QImage(cut.count * cut.step, cut.height + 2 * cut.halo,
                   QImage.Format.Format_ARGB32_Premultiplied)
    image.fill(Qt.GlobalColor.transparent)
    side = (cut.step - cut.body) // 2
    corner = min(0.9 * scale, 0.25 * cut.body)
    inset = int(0.18 * cut.body + 0.3)
    with painting(image) as painter:
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)

        def fill(x: float, y: float, wide: float, high: float, radius: float,
                 ink: QColor) -> None:
            path = QPainterPath()
            path.addRoundedRect(QRectF(x, y, wide, high), radius, radius)
            painter.fillPath(path, ink)

        for i in range(cut.count):
            x, y = i * cut.step + side, cut.halo
            if not lit:
                fill(x, y, cut.body, cut.height, corner, _OFF)
                continue
            ink = tint or _heat(i / max(1, cut.count - 1))
            fill(i * cut.step, 0, cut.step, image.height(), corner + scale, color(ink, 0.2))
            fill(x, y, cut.body, cut.height, corner, color(ink))
            fill(x + inset, y + round(0.16 * cut.height), cut.body - 2 * inset,
                 max(1, round(max(0.7 * scale, 0.16 * cut.height))), 0,
                 color(mix(ink, WHITE, 0.65), 0.75))
    return image


def _comet(count: int, t: float) -> Lights:
    """A bright light with a tail that runs along the chain again and again."""
    head = t * _COMET_SPEED
    lights = []
    for i in range(count):
        behind = (head - i / max(1, count - 1)) % _COMET_ROUND
        ahead = 1.0 - (_COMET_ROUND - behind) * count * 0.8  # rises just before it comes
        lights.append(max(0.0, ahead, max(0.0, 1.0 - 1.9 * behind) ** 2.2))
    return lights


def _level(count: int, volume: float, peak: float) -> Lights:
    level, held = meter_level(volume), meter_level(peak)
    lights = [
        smoothstep(up - 0.6 / count, up + 0.6 / count, level)
        for up in (i / max(1, count - 1) for i in range(count))
    ]
    if held > 0.08:
        last = round(held * (count - 1))
        lights[last] = max(lights[last], _HELD)
    return lights


def _done(count: int, progress: float) -> Lights:
    # A little beyond both ends, so that nothing glows at 0 % and the last
    # light is on at 100 %.
    done = progress * 1.04 - 0.02
    return [
        smoothstep(up - 0.02, up + 0.012, done)
        for up in (i / max(1, count - 1) for i in range(count))
    ]


def _shimmer(count: int, t: float) -> Lights:
    return [
        0.2 + 0.2 * (0.5 + 0.5 * math.cos(5.0 * i / max(1, count - 1) - 0.9 * t)) ** 2
        for i in range(count)
    ]


def _copy(canvas: QPainter, cut: _Cut, picture: QImage, lights: Lights, share: float) -> None:
    """Copy the lights that are on, neighbours of the same brightness at once."""
    top, high, start = cut.top - cut.halo, picture.height(), 0
    side = (cut.step - cut.body) // 2
    for i in range(1, cut.count + 1):
        if i < cut.count and lights[i] == lights[start]:
            continue
        if lights[start] * share > 0.01:
            canvas.setOpacity(lights[start] * share)
            x, wide = start * cut.step, (i - start) * cut.step
            canvas.drawImage(cut.left - side + x, top, picture, x, 0, wide, high)
        start = i


def draw_chain(canvas: QPainter, scale: float, chain: Chain, anim: IconAnimation,
               share: float, volume: float, peak: float, end: float = math.inf) -> None:
    """Draw `chain` as visible as `share` says: the level of a take, a light
    that runs while the words are worked out, or how far a download is. Lights
    beyond `end` are left out, the others stay where they are."""
    if share < 0.02:
        return
    cut, weights = _cut(chain, scale), anim.weights
    if end < chain.right:
        room = math.floor(end * scale) - cut.left
        cut = cut._replace(count=max(1, min(cut.count, (room + cut.step - cut.body) // cut.step)))
    count, looks = cut.count, cut._replace(left=0, top=0)  # rows alike share their pictures
    canvas.save()
    canvas.setWorldMatrixEnabled(False)
    _copy(canvas, cut, _picture(looks, scale, None, False), [1.0] * count, share)
    for mode, tint, lights in (
        (IDLE, IDLE_LIGHT, lambda: _shimmer(count, anim.t)),
        (RECORDING, None, lambda: _level(count, volume, peak)),
        (PROCESSING, AMBER, lambda: _comet(count, anim.t)),
        (PROGRESS, BLUE, lambda: _comet(count, anim.t) if anim.progress is None
         else _done(count, anim.progress)),
    ):
        if weights[mode] > 0.01:
            _copy(canvas, cut, _picture(looks, scale, tint, True), lights(),
                  share * weights[mode])
    canvas.restore()
