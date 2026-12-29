"""The lines of the standard style as a bar: the wavy ring around it, where it
runs and which colours it has. `icon_wide_standard.py` draws with them.

The same waves as in the round icon (`icon_look_standard.py`), only more of them
because the line is longer. Everything about them that does not change is worked
out once per size: the ring is drawn anew in every frame.

The ring is drawn piece by piece. That takes half as long, since Qt's work on a
level line grows with the square of its length. Where two pieces meet, their
softened ends would leave a dot or a gap. So it is cut only where the bar is
level, and exactly between two device pixels.
"""

from __future__ import annotations

import math
from bisect import bisect_right
from collections.abc import Callable, Sequence
from functools import lru_cache
from typing import NamedTuple

from PySide6.QtCore import Qt
from PySide6.QtGui import QBrush, QColor, QPainter, QPen

from .icon_anim import IconAnimation
from .icon_look_standard import (
    HARMONIC_WEIGHT_SUM,
    HARMONICS,
    curve_through,
    ring_colors,
)
from .icon_paint import disc
from .icon_wide import WIDTH
from .icon_wide_paint import Bar, Spot, Track, outline

Point = tuple[float, float]

COUNT = 112  # points along the ring
_PIECE = 8  # points from cut to cut
_LEAST_ROOM = 0.1  # units a wave can go outwards, wherever it is
_WAVES_PER_UNIT = 0.86 / 110.0  # times the frequency in the round icon
_ROTATION = 0.28 * 0.86  # rad/s, how fast the waves wander along the line
_TURN_SECONDS = 9.0  # the colours go round once


class Line(NamedTuple):
    """Points to draw a smooth line through, and the numbers of those where it
    can be cut. A closed one goes back to the first point."""

    points: list[Point]
    cuts: Sequence[int] = ()
    closed: bool = False


def inside(bar: Bar, height: float, margin: float) -> Bar:
    """`bar`, its sides moved in where they come nearer than `margin` to the end
    of the canvas of `height`. A small icon needs that: lines get no thinner
    than the eye can see."""
    left, right, top, bottom, radius = bar
    space = margin + _LEAST_ROOM + radius
    return Bar(max(left, space), min(right, WIDTH - space),
               max(top, space), min(bottom, height - space), radius)


def _free(spot: Spot, height: float) -> float:
    """How far it is from `spot` straight away from the bar to the end of the canvas."""
    ways = [
        ((size if out > 0 else 0.0) - at) / out
        for at, out, size in ((spot.x, spot.out_x, WIDTH), (spot.y, spot.out_y, height))
        if abs(out) > 1e-6
    ]
    return min(ways)


@lru_cache(maxsize=4)  # one size: the ring, the track of a download, both on the move
def _spots(bar: Bar, height: float, scale: float,
           margin: float) -> tuple[list[tuple[float, ...]], list[int]]:
    """Per point of the ring: where it is, the way out, how far it may go there,
    and the sine and cosine of every harmonic, already weighted. And the points
    where the ring can be cut."""
    length = Track(bar).length
    level = bar.top == bar.bottom
    spots, cuts = [], []
    for i, spot in enumerate(outline(bar, COUNT)):
        at = i / COUNT
        if abs(spot.out_x) < 1e-6:
            x = round(spot.x * scale) / scale
            at -= (x - spot.x) * spot.out_y / length
            spot = spot._replace(x=x)
            if i % _PIECE == 0:
                cuts.append(i)
        # A card has more room below than above: the waves are largest there.
        share = 1.0 if level else 0.42 + 0.58 * max(0.0, min(1.0, spot.out_y * 1.4))
        parts = []
        for freq, weight, _speed, _phase in HARMONICS:
            angle = round(freq * length * _WAVES_PER_UNIT) * math.tau * at
            weight *= share / HARMONIC_WEIGHT_SUM
            parts += weight * math.sin(angle), weight * math.cos(angle)
        spots.append((*spot, max(_LEAST_ROOM, _free(spot, height) - margin), *parts))
    return spots, cuts


def ring(anim: IconAnimation, bar: Bar, height: float, scale: float, margin: float,
         inner: float, swing: float, push: float) -> Line:
    """The ring around `bar` at this moment. Its waves reach `swing` units far,
    all of it goes `push` units outwards; it never comes nearer than `margin` to
    the end of the canvas of `height`, nor further in than `inner`. `scale` is
    device pixels per unit."""
    # As fast as the clock at rest and 2.4 times as fast during a take. Worked
    # out from `phase`, which runs at 1.1 and 5.5: a changing factor on the
    # clock would whip the waves around once the app has run for a while.
    flow = 0.65 * anim.t + 0.318 * anim.phase
    terms = []
    for freq, _weight, speed, phase in HARMONICS:
        at = flow * speed + phase + 0.4 * anim.jitter - freq * _ROTATION * anim.t
        terms += swing * math.cos(at), swing * math.sin(at)
    a, b, c, d, e, f, g, h = terms
    tanh = math.tanh
    spots, cuts = _spots(bar, height, scale, margin)
    points = []
    for x, y, out_x, out_y, room, s1, c1, s2, c2, s3, c3, s4, c4 in spots:
        out = push + a * s1 + b * c1 + c * s2 + d * c2 + e * s3 + f * c3 + g * s4 + h * c4
        # Bent, not cut off, where there is no more room.
        out = room * tanh(out / room) if out > 0.0 else inner * tanh(out / inner)
        points.append((x + out_x * out, y + out_y * out))
    return Line(points, cuts, closed=True)


def stretch(line: Line, start: float, share: float) -> Line:
    """The part of a closed line that begins at `start` (both 0-1 of its length)."""
    points, count = line.points, len(line.points)
    first = start % 1.0 * count
    last = first + share * count

    def at(way: float) -> Point:
        (x0, y0), (x1, y1) = points[int(way) % count], points[(int(way) + 1) % count]
        k = way % 1.0
        return x0 + (x1 - x0) * k, y0 + (y1 - y0) * k

    between = range(int(first) + 1, math.ceil(last))
    return Line([at(first), *(points[i % count] for i in between), at(last)],
                [n for n, i in enumerate(between, 1) if i % count in line.cuts])


def draw_line(canvas: QPainter, line: Line, *inks: tuple[QBrush | QColor, float]) -> None:
    """Draw `line` with one ink and width after the other. The ends are round."""
    points, cuts, closed = line
    if closed:
        first = cuts[0]
        run = [points[first - 1], *points[first:], *points[:first + 2]]
        marks = [*(cut - first for cut in cuts), len(points)]
    else:
        run = [points[0], *points, points[-1]]
        marks = [0, *cuts, len(points) - 1]
    pieces = [curve_through(run[a:b + 3]) for a, b in zip(marks, marks[1:])]
    for ink, width in inks:
        canvas.setBrush(Qt.BrushStyle.NoBrush)
        canvas.setPen(QPen(QBrush(ink), width, Qt.PenStyle.SolidLine, Qt.PenCapStyle.FlatCap,
                           Qt.PenJoinStyle.RoundJoin))
        for piece in pieces:
            canvas.drawPath(piece)
        if not closed:
            for x, y in (points[0], points[-1]):
                disc(canvas, width / 2, ink, x, y)


def ring_color(anim: IconAnimation) -> Callable[[float], QColor]:
    """The colours of the round ring, by the share of the line's length."""
    marks, inks = zip(*ring_colors(anim))
    inks = [ink.getRgb()[:3] for ink in inks]
    turned = 1.0 - anim.t / _TURN_SECONDS

    def color_at(share: float) -> QColor:
        at = (turned - share) % 1.0  # the round ring counts the other way round
        i = min(bisect_right(marks, at), len(marks) - 1)
        k = (at - marks[i - 1]) / (marks[i] - marks[i - 1])
        (r0, g0, b0), (r1, g1, b1) = inks[i - 1], inks[i]
        return QColor(int(r0 + (r1 - r0) * k), int(g0 + (g1 - g0) * k),
                      int(b0 + (b1 - b0) * k))

    return color_at
