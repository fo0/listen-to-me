"""The light inside the glass capsule of the fancy style (`icon_wide_fancy.py`):
its colours, the clouds at the back, the ribbons of the voice, the level of a
download and the glass on top."""

from __future__ import annotations

import math
from collections.abc import Iterator
from functools import lru_cache

from PySide6.QtCore import QRectF, Qt
from PySide6.QtGui import QColor, QImage, QPainter, QPolygonF, QTransform

from .icon_anim import IDLE, PROCESSING, RECORDING, IconAnimation, lerp, smoothstep
from .icon_fancy_tints import Tints
from .icon_paint import WHITE, Frame, Rgb, color, linear, mix, radial
from .icon_wide_paint import Bar, soft_bar
from .icon_wide_sheet import Sheet, polygon

PLUS = QPainter.CompositionMode.CompositionMode_Plus
OVER = QPainter.CompositionMode.CompositionMode_SourceOver

_NIGHT: Rgb = (4.0, 5.0, 18.0)  # what the words lie on, before it is tinted
_RIM_TONES = 256  # colours around the rim: finer than anyone can see
_WAVES = (1.05, 1.6, 2.3)  # of the three ribbons, for each piece of them
_POWER = 1.6  # how the ribbons run out towards their ends


class WideTints(Tints):
    """The colours of the ball, and what only the capsule has."""

    def __init__(self, anim: IconAnimation) -> None:
        super().__init__(anim)
        first, second, third, _ = self.lights
        self.dark = mix(self.ground, _NIGHT, 0.62)
        self.back = color(mix(self.ground, WHITE, 0.03))
        self.low = mix(third, WHITE, 0.3)
        self.spot = [
            (0.0, color(first, 0.62)), (0.45, color(mix(first, second, 0.55), 0.55)),
            (0.78, color(second, 0.3)), (1.0, color(second, 0.0)),
        ]
        self.edge = [
            color(mix(mix(self.around[i], self.around[(i + 1) % 4], k / 64), WHITE, 0.35), 0.95)
            for i in range(4) for k in range(_RIM_TONES // 4)
        ]
        self.ends = [
            tuple((color(mix(c, WHITE, white), alpha), color(mix(c, WHITE, white), 0.0))
                  for white, alpha in ((0.25, 0.34), (0.82, 0.95)))
            for c in self.lights[:3]
        ]

    def rim_at(self, share: float) -> QColor:
        """The colour of the rim at `share` of its length."""
        return self.edge[int(share * _RIM_TONES) % _RIM_TONES]


def paint_clouds(soft: QPainter, anim: IconAnimation, tints: WideTints, bar: Bar, size: float,
                 strength: float) -> None:
    """Four lights that add up, spread over the length of the capsule and each
    on a round of its own."""
    soft.setCompositionMode(PLUS)
    recording, processing = anim.weights[RECORDING], anim.weights[PROCESSING]
    length, middle = bar.right - bar.left, (bar.top + bar.bottom) / 2
    for i, level in enumerate((anim.low, anim.mid, anim.high, anim.volume)):
        angle = (anim.counter_spin if i % 2 else anim.spin) + i * 1.75
        away = (size * (0.5 + 0.12 * math.sin(anim.t * (0.7 + i * 0.23) + i))
                * lerp(1.0, 0.75, processing))
        reach = size * (0.92 + 0.1 * math.sin(anim.t * 0.9 + i * 2) + 0.3 * level * recording)
        share = i / 3 + 0.13 * math.sin(anim.t * (0.31 + i * 0.07) + i * 1.7)
        x = bar.left + length * max(0.0, min(1.0, share)) + math.cos(angle) * away
        y = middle + math.sin(angle) * away * lerp(0.9, 1.0, processing) * 0.8
        soft.setOpacity((0.8 + 0.2 * level * recording) * strength)
        soft.setTransform(QTransform(reach * 2.1, 0, 0, reach, x, y))
        # The brush is empty from 1 on, so a square needs no edge of its own.
        soft.fillRect(QRectF(-1, -1, 2, 2), tints.blobs[i])
    soft.resetTransform()
    soft.setCompositionMode(OVER)
    soft.setOpacity(1.0)


# --------------------------------------------------------------- the ribbons


@lru_cache(maxsize=64)
def _envelope(count: int, squareness: int) -> tuple[tuple[float, float], ...]:
    """Places along a ribbon from -1 to 1 and how far it may swing there. A long
    one is even for most of its length: `squareness` / 100 is its exponent."""
    places = (-1.0 + 2.0 * i / count for i in range(count + 1))
    return tuple((v, max(0.0, 1.0 - abs(v) ** (squareness / 100)) ** _POWER) for v in places)


def _outlines(places: list[float], line: list[float], widths: tuple[float, float],
              parts: int) -> Iterator[list[QPolygonF]]:
    """What a pen of each of the `widths` would draw along a line, to be filled:
    stroking so many points takes two to four times as long. In `parts`, or the rasteriser
    runs out of its first memory and starts all over, several times. Drawn with
    `PLUS`, no seam shows."""
    double = 2.0 * (places[1] - places[0])
    slopes = [
        (after - before) / double
        for before, after in zip([line[0], *line], [*line[1:], line[-1]])
    ]
    down = [1.0 / math.sqrt(1.0 + slope * slope) for slope in slopes]
    aside = [slope * share for slope, share in zip(slopes, down)]
    cuts = [round(i * (len(line) - 1) / parts) for i in range(parts + 1)]
    for width in widths:
        half = width / 2.0
        above = ([x + half * a for x, a in zip(places, aside)],
                 [y - half * d for y, d in zip(line, down)])
        below = ([x - half * a for x, a in zip(places, aside)],
                 [y + half * d for y, d in zip(line, down)])
        yield [
            polygon(*(upper[start:end + 1] + lower[start:end + 1][::-1]
                      for upper, lower in zip(above, below)))
            for start, end in zip(cuts, cuts[1:])
        ]


def ribbon_phase(anim: IconAnimation) -> float:
    """How far the ribbons have travelled. While transcribing they run on as if
    someone spoke: the two angles turn the same way only then and cancel each
    other out in every other state."""
    return anim.phase + 0.9 * (0.75 * anim.spin + anim.counter_spin)


def draw_ribbons(canvas: QPainter, scale: float, tints: WideTints, anim: IconAnimation,
                 room: tuple[float, float, float], swing: float, thick: float, piece: float,
                 shown: float) -> None:
    """The voice, one ribbon per band, in `room` (left end, right end, middle).
    They swing up to `swing`; `piece` is the length that looks like one ribbon
    of the ball. `scale` is that of the frame. At rest they lie nearly still."""
    left, right, middle = room
    width, weights = right - left, anim.weights
    active = weights[RECORDING] + weights[PROCESSING]
    calm = weights[IDLE] / (weights[IDLE] + active or 1.0)
    busy = weights[PROCESSING] / (active or 1.0)
    pieces = width / piece
    lumps = 0.45 * smoothstep(1.2, 2.0, pieces)  # a long one swells and ebbs along the way
    fade = min(0.24, 0.24 / pieces)
    squareness = round(200 * max(1.0, 0.75 * pieces))
    canvas.setPen(Qt.PenStyle.NoPen)
    canvas.setOpacity(shown)
    for i, (level, working) in enumerate(zip((anim.low, anim.mid, anim.high), (0.5, 0.62, 0.45))):
        height = swing * lerp(0.1 + 0.95 * lerp(level, working, busy), 0.18, calm)
        phase = (-1 if i % 2 else 1) * ribbon_phase(anim) * (1 + i * 0.29) + i * 2
        turns, along = _WAVES[i] * pieces, 1.9 * pieces
        # As many points as its waves need: the higher they are on the screen,
        # the more, or their crests have corners.
        crest = 5.0 + 0.9 * height * math.sqrt(scale)
        shape = _envelope(max(28, round(turns * min(16.0, crest))), squareness)
        swell = phase * 0.45 + i
        line = [
            middle + height * reach * (1.0 - lumps + lumps * math.sin(v * along + swell))
            * math.sin(v * math.pi * turns + phase)
            for v, reach in shape
        ]
        places = [left + (v + 1.0) / 2.0 * width for v, _ in shape]
        outlines = _outlines(places, line, (4.8 * thick, 1.6 * thick), math.ceil(width / 20.0))
        for (ink, clear), parts in zip(tints.ends[i], outlines):
            canvas.setBrush(linear(left, 0, right, 0, [
                (0.0, clear), (fade, ink), (1.0 - fade, ink), (1.0, clear),
            ]))
            for part in parts:
                canvas.drawPolygon(part)
    canvas.setOpacity(1.0)


# -------------------------------------------------------------- the download


def draw_level(canvas: QPainter, t: float, rect: QRectF, progress: float, strength: float) -> None:
    """Liquid light that fills the capsule from the left."""
    # Left of the capsule at 0 % and right of it at 100 %, or the waves would
    # show a little of it in the one and a gap in the other.
    end = (rect.left() + rect.width() * progress
           - 5.0 * (1.0 - smoothstep(0.0, 0.05, progress))
           + 2.5 * smoothstep(0.95, 1.0, progress))
    canvas.setOpacity(strength)
    canvas.setPen(Qt.PenStyle.NoPen)
    top, bottom = rect.top(), rect.bottom()
    rows = [top + rect.height() * i / 24.0 for i in range(25)]
    for ahead, alpha, shift in ((2.6, 0.45, 1.7), (0.0, 1.0, 0.0)):
        front = [end + ahead + 2.3 * math.sin(y * 0.17 + t * 3.1 + shift) for y in rows]
        canvas.setBrush(linear(end - 60.0, 0, end + 4.0, 0, [
            (0.0, color((22, 74, 205), alpha)), (1.0, color((26, 104, 232), alpha)),
        ]))
        canvas.drawPolygon(polygon([rect.left(), *front, rect.left()], [top, *rows, bottom]))
    if end > rect.left():
        canvas.fillRect(QRectF(rect.left(), top, end - rect.left(), rect.height()),
                        linear(0, top, 0, bottom, [
                            (0.0, color((150, 225, 255), 0.5)), (0.3, color((150, 225, 255), 0.0)),
                            (0.72, color((110, 215, 255), 0.0)), (1.0, color((110, 215, 255), 0.5)),
                        ]))
    canvas.setOpacity(1.0)


# ------------------------------------------------------- darkness and glass


def paint_veil(layer: QPainter, frame: Frame, tints: WideTints, words: Bar, busy: float) -> None:
    """Darkened glass behind the words. The colours stay bright round about."""
    soft_bar(layer, frame, words, [
        (0.0, color(tints.dark, 0.6 + 0.06 * busy)), (0.5, color(tints.dark, 0.57 + 0.07 * busy)),
        (1.0, color(tints.dark, 0.0)),
    ])


def paint_ring(layer: QPainter, tints: WideTints, x: float, y: float, radius: float) -> None:
    """Keeps the light around the microphone round where the veil begins."""
    layer.fillRect(QRectF(x - radius, y - radius, 2 * radius, 2 * radius), radial(
        x - 2.0, y, radius, [
            (0.0, color(tints.dark, 0.0)), (0.4, color(tints.dark, 0.0)),
            (0.62, color(tints.dark, 0.62)), (0.78, color(tints.dark, 0.34)),
            (1.0, color(tints.dark, 0.0)),
        ]))


def paint_edge(layer: QPainter, frame: Frame, bar: Bar) -> None:
    """The glass is thicker towards its edge."""
    soft_bar(layer, frame, bar, [
        (0.0, QColor(0, 0, 0, 0)), (0.7, QColor(0, 0, 0, 0)), (1.0, QColor(2, 3, 14, 122)),
    ], core=False)


def paint_shine(layer: QPainter, tints: WideTints, bar: Bar, card: bool) -> None:
    """Light from above on the glass, and a glow from below."""
    left, right, top, bottom, radius = bar
    half = 15.0 if card else radius * 0.72
    layer.save()
    layer.translate(0.0, top - radius + (6.6 if card else radius * 0.48))
    layer.scale(1.0, 0.36 if card else 0.44)
    layer.translate(0.0, -half * 0.2)
    layer.setPen(Qt.PenStyle.NoPen)
    layer.setBrush(linear(0, -half, 0, half, [
        (0.0, color(tints.sheen, 0.53)), (0.55, color(tints.sheen, 0.05)),
        (1.0, color(tints.sheen, 0.0)),
    ]))
    start = left - radius * 0.08 - half
    layer.drawRoundedRect(QRectF(start, -half, right - left + 2 * half, 2 * half), half, half)
    layer.restore()
    end = bottom + radius
    layer.fillRect(QRectF(left - radius, end - radius * 0.5, right - left + 2 * radius, radius),
                   linear(0, end - radius * 0.5, 0, end, [
                       (0.0, color(tints.low, 0.0)), (1.0, color(tints.low, 0.5)),
                   ]))


# ------------------------------------------------------------------ the aura


class Aura:
    """The glow around the capsule: a lobe per band, turning around it. None of
    them has an edge, so each is painted once at one pixel per unit and then
    only moved, which costs a tenth."""

    OFFSET = 1.4  # how far the lobes sit off the middle

    def __init__(self, width: float, height: float, bar: Bar) -> None:
        self._rect, self._bar = QRectF(0.0, 0.0, width, height), bar
        self._lobes = [Sheet(width, height, density=1.0) for _ in range(3)]

    def draw(self, canvas: QPainter, frame: Frame, tints: WideTints, key: tuple, turn: float,
             reach: float, strength: float) -> None:
        """`reach`: units the glow may take up around the capsule."""
        radius = self._bar.radius
        # A little less than there is room for: scaling up spreads it.
        outer = radius + reach - 0.7
        full = 0.94 * radius / outer
        canvas.setOpacity(strength)
        for i, lobe in enumerate(self._lobes):
            tint = tints.around[i]

            def paint(soft: QPainter, tint: Rgb = tint) -> None:
                soft_bar(soft, frame, self._bar._replace(radius=outer - self.OFFSET), [
                    (0.0, color(tint)), (full, color(tint, 0.8)), (1.0, color(tint, 0.0)),
                ], core=False)

            image: QImage = lobe.picture(frame, paint, (key, reach))
            angle = turn * 0.8 + i * math.tau / 3
            canvas.drawImage(self._rect.translated(math.cos(angle) * self.OFFSET,
                                                   math.sin(angle) * self.OFFSET), image)
        canvas.setOpacity(1.0)
