"""The modern style of the floating icon: a flat tile in one colour per state.

The microphone's capsule is the middle bar of the waveform a take shows, so
going from idle to recording turns the one into the other.
"""

from __future__ import annotations

import math
from functools import lru_cache

from PySide6.QtCore import QPointF, Qt
from PySide6.QtGui import QBrush, QColor, QPainter, QPen, QPolygonF

from .icon_anim import (
    IDLE,
    PROCESSING,
    PROGRESS,
    RECORDING,
    IconAnimation,
    clamp01,
    lerp,
    progress_label,
    smoothstep,
)
from .icon_paint import (
    WHITE,
    Frame,
    by_mode,
    color,
    linear,
    mic_stand,
    mix,
    per_mode,
    pill,
    radial,
    round_pen,
)

TOP = per_mode("#6d88ff", "#ff6d6a", "#ffbd55", "#58adff")
BOTTOM = per_mode("#3a52d4", "#d9264a", "#ec7f10", "#2563eb")

_HALF = 23.6  # half the edge of the tile at rest
_SHADOW_REACH = _HALF + 7.4  # lowest edge of the shadow
_RIM = _HALF + 3.9  # the line around the tile that shows a download
CORNERS = 4.4  # exponent of the superellipse: 2 is a circle, more is squarer
_POINTS = 72


@lru_cache(maxsize=None)
def outline(exponent: float) -> QPolygonF:
    """A square with round corners from -1 to 1 (a superellipse), closed,
    clockwise from the middle of the top edge."""
    points = []
    for i in range(_POINTS + 1):
        angle = i / _POINTS * math.tau - math.tau / 4
        x, y = math.cos(angle), math.sin(angle)
        points.append(QPointF(
            math.copysign(abs(x) ** (2.0 / exponent), x),
            math.copysign(abs(y) ** (2.0 / exponent), y),
        ))
    return QPolygonF(points)


class _Rim:
    """The line around the tile, to be drawn from one share of its length to
    another. Measured along the line: by angle, a download would run fast
    through the corners and crawl along the edges."""

    def __init__(self) -> None:
        self._points = [point * _RIM for point in outline(CORNERS)]
        self._shares = [0.0]
        for a, b in zip(self._points, self._points[1:]):
            step = math.hypot(b.x() - a.x(), b.y() - a.y())
            self._shares.append(self._shares[-1] + step)
        self._shares = [share / self._shares[-1] for share in self._shares]

    def _at(self, share: float) -> QPointF:
        for i, end in enumerate(self._shares[1:]):
            if share <= end:
                start = self._shares[i]
                k = (share - start) / (end - start)
                return self._points[i] * (1.0 - k) + self._points[i + 1] * k
        return self._points[-1]

    def part(self, start: float, end: float) -> QPolygonF:
        """The piece from `start` (below 1) to `end`, at most one round, across
        the top if need be."""
        points = [self._at(start)]
        for turn in (0.0, 1.0):
            points += [
                point for point, share in zip(self._points[:-1], self._shares)
                if start < share + turn < end
            ]
        points.append(self._at(end - 1.0 if end > 1.0 else end))
        return QPolygonF(points)


class ModernLook:
    def __init__(self) -> None:
        self._frame = Frame()
        self._rim = _Rim()

    def paint(self, painter: QPainter, width: float, height: float, anim: IconAnimation,
              opacity: float) -> None:
        self._frame.paint(painter, width, height, opacity, lambda canvas: self._draw(canvas, anim))

    def _draw(self, canvas: QPainter, anim: IconAnimation) -> None:
        weights, outside = anim.weights, anim.outside
        half = _HALF * (
            1.0
            + 0.05 * outside[RECORDING] * anim.volume
            + 0.008 * weights[IDLE] * math.sin(anim.t * 1.4)
        )
        top, bottom = by_mode(outside, TOP), by_mode(outside, BOTTOM)

        self._draw_waves(canvas, anim, half, color(mix(top, bottom, 0.35)))
        self._frame.layer(canvas, "shadow", None, _draw_shadow,
                          zoom=min(half / _HALF, self._frame.reach / _SHADOW_REACH))
        self._draw_tile(canvas, half, color(top), color(bottom))
        progress = weights[PROGRESS]
        if progress < 0.98:
            canvas.setOpacity(1.0 - progress)
            draw_glyph(canvas, anim, waveform_share(anim))
        if progress > 0.02:
            canvas.setOpacity(progress)
            self._draw_progress(canvas, anim, color(mix(bottom, (10, 14, 26), 0.35), 0.45))
        canvas.setOpacity(1.0)

    def _draw_waves(self, canvas: QPainter, anim: IconAnimation, half: float,
                    ink: QColor) -> None:
        """Two lines that leave the tile while someone speaks."""
        loud = anim.weights[RECORDING] * smoothstep(0.02, 0.3, anim.peak)
        if loud < 0.02:
            return
        end = self._frame.reach - 0.9
        for offset in (0.0, 0.5):
            way = (anim.t * 0.75 + offset) % 1.0
            strength = loud * (1.0 - way) ** 2
            if strength > 0.01:
                ink.setAlphaF(0.75 * strength)
                # Rounder on the way out, in a dozen steps: too small to be
                # seen, few enough to keep the outline of each.
                exponent = CORNERS - round(way * 12.0) * 0.05
                _stroke(canvas, exponent, min(half + 0.6 + way * 6.6, end), ink, 1.8)

    def _draw_tile(self, canvas: QPainter, half: float, top: QColor, bottom: QColor) -> None:
        canvas.save()
        canvas.scale(half, half)
        canvas.setPen(Qt.PenStyle.NoPen)
        for brush in (
            linear(-0.7, -1, 0.7, 1, [(0.0, top), (1.0, bottom)]),
            radial(-6 / _HALF, -34 / _HALF, 44 / _HALF, [
                (0.0, color(WHITE, 0.24)), (1.0, color(WHITE, 0.0)),
            ]),
        ):
            canvas.setBrush(brush)
            canvas.drawPolygon(outline(CORNERS))
        canvas.restore()
        _stroke(canvas, CORNERS, half - 0.45, linear(0, -half, 0, half, [
            (0.0, color(WHITE, 0.42)), (0.35, color(WHITE, 0.05)), (1.0, QColor(0, 0, 0, 36)),
        ]), 0.9)

    def _draw_progress(self, canvas: QPainter, anim: IconAnimation, track: QColor) -> None:
        self._frame.number(canvas, progress_label(anim.progress), 16.5, 35, shade=0.3)
        _stroke(canvas, CORNERS, _RIM, track, 3.4)
        if anim.progress is None:
            start = anim.sweep / math.tau
            line = self._rim.part(start, start + 0.25)
        else:
            line = self._rim.part(0.0, max(0.001, anim.progress))  # a dot at 0 %
        # Mitred like all of this outline, see `stroke_outline`.
        canvas.setPen(QPen(QColor("#6db8ff"), 2.6, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap,
                           Qt.PenJoinStyle.MiterJoin))
        # Closed at 100 %: two round ends on each other leave a notch.
        (canvas.drawPolygon if anim.progress == 1.0 else canvas.drawPolyline)(line)


def waveform_share(anim: IconAnimation) -> float:
    """How far the microphone has turned into the five bars (0-1)."""
    busy = anim.weights[RECORDING] + anim.weights[PROCESSING]
    return busy / (busy + anim.weights[IDLE] or 1.0)


def draw_glyph(canvas: QPainter, anim: IconAnimation, run: float) -> None:
    """The microphone (`run` 0), whose capsule becomes the middle one of the
    five bars of a waveform (`run` 1); while transcribing they are dots."""
    processing = anim.weights[PROCESSING] if run else 0.0
    dots = processing / (run or 1.0)
    opacity = canvas.opacity()
    canvas.setPen(Qt.PenStyle.NoPen)
    canvas.setBrush(QColor(255, 255, 255))
    energy = (anim.low * 0.72, anim.mid * 0.95, anim.low * 1.2, anim.mid * 1.02,
              anim.high * 0.9)
    for i, level in enumerate(energy):
        wobble = 0.42 + 0.58 * (0.5 + 0.5 * math.sin(anim.t * (8.3 + i * 1.9) + i * 2.3))
        hop = processing * max(0.0, math.sin(anim.t * 5.2 - i * 0.8)) ** 2
        dot = 4.9 + hop * 0.9
        height = lerp(5.4 + 30.0 * clamp01(level * wobble * 1.45), dot, dots)
        width = lerp(4.2, dot, dots)
        y, shown = -hop * 6.5, run
        if i == 2:  # the capsule
            height, width = lerp(17.0, height, run), lerp(9.4, width, run)
            y, shown = y + lerp(-4.7, 0.0, run), 1.0
        if shown > 0.02:
            canvas.setOpacity(opacity * shown * (1.0 - processing * 0.34 * (1.0 - hop)))
            pill(canvas, (i - 2) * 7.1, y, width, max(height, width))
    if run < 0.98:
        canvas.save()
        canvas.setOpacity(opacity * (1.0 - run))
        zoom = lerp(1.0, 0.8, run)
        canvas.scale(zoom, zoom)
        canvas.setPen(round_pen(QColor(255, 255, 255), 2.7))
        canvas.setBrush(Qt.BrushStyle.NoBrush)
        canvas.drawPath(mic_stand(9.0, -3.0, 0.02, 12.2, 0.0, 0.0))
        canvas.restore()


def stroke_outline(canvas: QPainter, points: QPolygonF, ink: QBrush | QColor,
                   width: float) -> None:
    # Mitred: the corners between 72 short lines are too flat to be seen, while
    # rounding each of them takes twice as long and leaves a tick where the two
    # lines are almost straight.
    canvas.setPen(QPen(QBrush(ink), width, Qt.PenStyle.SolidLine, Qt.PenCapStyle.FlatCap,
                       Qt.PenJoinStyle.MiterJoin))
    canvas.setBrush(Qt.BrushStyle.NoBrush)
    canvas.drawPolygon(points)


def _stroke(canvas: QPainter, exponent: float, half: float, ink: QBrush | QColor,
            width: float) -> None:
    stroke_outline(canvas, QPolygonF([point * half for point in outline(exponent)]), ink, width)


def _draw_shadow(layer: QPainter) -> None:
    """A soft shadow out of six lines, one wider than the other."""
    layer.translate(0.0, 1.4)
    for reach, alpha in ((6, 0.022), (5, 0.028), (4, 0.034), (3, 0.042), (2, 0.05), (1, 0.06)):
        _stroke(layer, CORNERS, _HALF, color((8, 10, 20), alpha), 2.0 * reach)
