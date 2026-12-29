"""Drawing helpers for the wide shapes of the floating icon: the outline of a
rounded bar, colours that run along it, a soft edge all round, and what sits on
the grid of the screen."""

from __future__ import annotations

import math
from collections.abc import Callable
from functools import lru_cache
from typing import NamedTuple

from PySide6.QtCore import QRectF
from PySide6.QtGui import QBrush, QColor, QConicalGradient, QPainter, QPainterPath

from .icon_paint import Frame, linear, radial

_QUARTER = math.tau / 4


class Bar(NamedTuple):
    """A rounded rectangle, by the centres of its corners and their radius:
    `Bar(20, 172, 22, 22, 17)` is a pill, its two corners on a side are one."""

    left: float
    right: float
    top: float
    bottom: float
    radius: float

    @property
    def rect(self) -> QRectF:
        r = self.radius
        return QRectF(self.left - r, self.top - r,
                      self.right - self.left + 2 * r, self.bottom - self.top + 2 * r)

    @property
    def path(self) -> QPainterPath:
        path = QPainterPath()
        path.addRoundedRect(self.rect, self.radius, self.radius)
        return path


class Spot(NamedTuple):
    """A point of an outline and the direction that leads away from the bar."""

    x: float
    y: float
    out_x: float
    out_y: float


class Track:
    """The outline of a bar, measured along its length: share 0 is the middle
    of the right side, then it goes round clockwise to 1."""

    def __init__(self, bar: Bar) -> None:
        self.bar = bar
        left, right, top, bottom, radius = bar
        wide, high, turn = right - left, bottom - top, radius * _QUARTER
        self.length = 2 * (wide + high) + 4 * turn
        middle = (top + bottom) / 2

        def corner(x: float, y: float, start: float) -> Callable[[float], Spot]:
            def spot(way: float) -> Spot:
                angle = start + way / radius
                out_x, out_y = math.cos(angle), math.sin(angle)
                return Spot(x + radius * out_x, y + radius * out_y, out_x, out_y)
            return spot

        self._legs: list[tuple[float, Callable[[float], Spot]]] = [
            (high / 2, lambda way: Spot(right + radius, middle + way, 1.0, 0.0)),
            (turn, corner(right, bottom, 0.0)),
            (wide, lambda way: Spot(right - way, bottom + radius, 0.0, 1.0)),
            (turn, corner(left, bottom, _QUARTER)),
            (high, lambda way: Spot(left - radius, bottom - way, -1.0, 0.0)),
            (turn, corner(left, top, 2 * _QUARTER)),
            (wide, lambda way: Spot(left + way, top - radius, 0.0, -1.0)),
            (turn, corner(right, top, 3 * _QUARTER)),
            (high / 2, lambda way: Spot(right + radius, top + way, 1.0, 0.0)),
        ]

    def at(self, share: float) -> Spot:
        way = share % 1.0 * self.length
        for length, spot in self._legs:
            if length and way <= length:
                return spot(way)
            way -= length
        return self._legs[0][1](0.0)


@lru_cache(maxsize=16)
def outline(bar: Bar, count: int) -> tuple[Spot, ...]:
    """`count` points at equal distances along the outline of `bar`."""
    track = Track(bar)
    return tuple(track.at(i / count) for i in range(count))


@lru_cache(maxsize=16)
def _angles(bar: Bar, steps: int) -> tuple[float, ...]:
    """Where the points of `outline` are seen from the middle of `bar`, as
    shares of a full turn that never go back."""
    x, y = (bar.left + bar.right) / 2, (bar.top + bar.bottom) / 2
    angles = [0.0]
    for spot in outline(bar, steps)[1:]:
        angles.append(max(angles[-1], math.atan2(spot.y - y, spot.x - x) / math.tau % 1.0))
    return (*angles, 1.0)


def around(bar: Bar, color_at: Callable[[float], QColor], steps: int = 40) -> QBrush:
    """A brush whose colours run along the outline of `bar`: `color_at` gets
    the share of the length. A plain conical gradient goes by angle, which on a
    long bar crams most of its colours into the two ends."""
    gradient = QConicalGradient((bar.left + bar.right) / 2, (bar.top + bar.bottom) / 2, 0.0)
    # Qt counts the angles the other way round.
    gradient.setStops([
        (1.0 - angle, color_at(i / steps))
        for i, angle in reversed(list(enumerate(_angles(bar, steps))))
    ])
    return QBrush(gradient)


def soft_bar(canvas: QPainter, frame: Frame, bar: Bar, stops: list[tuple[float, QColor]],
             core: bool = True) -> None:
    """Fill `bar` so that it runs out softly: `stops` go from the line between
    its corner centres (0) to its outline (1). Without `core` the area inside
    that line stays empty."""
    def snap(value: float) -> float:
        # Joints on whole device pixels, or a light seam shows between the parts.
        return round(value * frame.scale) / frame.scale

    left, right, top, bottom = (snap(value) for value in bar[:4])
    radius = bar.radius
    reach = math.ceil(radius * frame.scale) / frame.scale
    wide, high = right - left, bottom - top
    if core and wide > 0 and high > 0:
        canvas.fillRect(QRectF(left, top, wide, high), stops[0][1])
    if wide > 0:
        canvas.fillRect(QRectF(left, top - reach, wide, reach),
                        linear(0, top, 0, top - radius, stops))
        canvas.fillRect(QRectF(left, bottom, wide, reach),
                        linear(0, bottom, 0, bottom + radius, stops))
    if high > 0:
        canvas.fillRect(QRectF(left - reach, top, reach, high),
                        linear(left, 0, left - radius, 0, stops))
        canvas.fillRect(QRectF(right, top, reach, high),
                        linear(right, 0, right + radius, 0, stops))
    for x, start_x in ((left, left - reach), (right, right)):
        for y, start_y in ((top, top - reach), (bottom, bottom)):
            canvas.fillRect(QRectF(start_x, start_y, reach, reach), radial(x, y, radius, stops))


# ------------------------------------------------------- on whole device pixels


def hairline(frame: Frame) -> float:
    """The thinnest line: a pixel as the widget counts them, in whole device
    pixels, or it would be a blur of two."""
    return max(1, int(frame.scale / frame.unit + 0.01)) / frame.scale


def whole(frame: Frame, units: float, least: int = 1) -> float:
    """`units`, rounded to device pixels, at least `least` of them."""
    return max(least, round(units * frame.scale)) / frame.scale


def crisp(frame: Frame, bar: Bar, width: float = 0.0) -> Bar:
    """`bar`, moved by less than a pixel so that a line of `width` along its
    outline, or its edge without any, fills whole device pixels."""
    rect, half = bar.rect, width / 2
    left, top = (whole(frame, v - half, 0) + half for v in (rect.left(), rect.top()))
    right, bottom = (whole(frame, v + half, 0) - half for v in (rect.right(), rect.bottom()))
    radius = min(bar.radius, (bottom - top) / 2)
    if bar.top == bar.bottom:  # a pill stays one
        radius = (bottom - top) / 2
    return Bar(left + radius, right - radius, top + radius, bottom - radius, radius)


def crisp_rect(frame: Frame, left: float, top: float, width: float, height: float) -> QRectF:
    """The rectangle with its edges on whole device pixels: a thin line half a
    pixel off is twice as thick and half as bright."""
    scale = frame.scale
    x0, y0 = round(left * scale), round(top * scale)
    x1, y1 = round((left + width) * scale), round((top + height) * scale)
    return QRectF(x0 / scale, y0 / scale, max(1, x1 - x0) / scale, max(1, y1 - y0) / scale)


def room_around(frame: Frame, bar: Bar, width: float, height: float) -> float:
    """Units from the outline of `bar` to the outermost pixel, which stays
    empty. A window has whole pixels: scaled to 125 % it can be a part of one
    smaller than what is drawn in it."""
    scale = frame.scale
    right, bottom = (min(units, round(units * scale) / scale) for units in (width, height))
    return (min(bar.left, bar.top, right - bar.right, bottom - bar.bottom)
            - bar.radius - 1.0 / scale)
