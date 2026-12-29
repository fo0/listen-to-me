"""The modern style as a bar: a flat tile in one colour per state, the words on a
deeper tone of it.

On the line the voice stands as five bars where the microphone was, as in the
round icon; a card shows its last seconds in a strip below the words. Both give
it the words' place while there are none.
"""

from __future__ import annotations

import math
from functools import lru_cache

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QPainter, QPolygonF

from .icon_anim import (
    IDLE, PROCESSING, PROGRESS, RECORDING, IconAnimation, clamp01, lerp, smoothstep,
)
from .icon_look_modern import (
    BOTTOM, CORNERS, TOP, draw_glyph, outline, stroke_outline, waveform_share,
)
from .icon_paint import WHITE, Rgb, by_mode, color, disc, linear, mix, per_mode, pill, radial, rgb
from .icon_shapes import CARD, LINE
from .icon_wide import WIDTH, Ink, Places, WideLook
from .icon_wide_paint import Bar, crisp_rect, room_around
from .icon_wide_sheet import Sheet

_BODY = {
    LINE: Bar(17.0, 175.0, 17.0, 27.0, 13.0),
    CARD: Bar(22.0, 170.0, 22.0, 42.0, 18.0),
}
# The deeper tone under the words, at the top and at the bottom.
_DEEP = per_mode("#4259dc", "#cf2347", "#b44407", "#2059e0")
_DEEPER = per_mode("#2f42b6", "#a3143a", "#953503", "#173fa8")
# A download fills the line from the left: the part to come and the part that
# is there, each at the top and at the bottom; and the same while a take runs.
_LEVEL = tuple(map(rgb, ("#1c3f98", "#122a6b", "#2a66e8", "#1c4fcf")))
_LEVEL_TAKE = tuple(map(rgb, ("#7c1230", "#560b22", "#d3264b", "#ac173e")))

_SWELL = 0.6  # units the tile grows on each side at full volume
_BREATH = 0.1  # … and at rest, to and fro
_WAVE_WAY = 2.6  # units a line travels away from the tile
_WAVE_WIDTH = 1.45
_STEPS = 64  # per unit: outlines that differ less are not told apart
_BAND = 0.2  # half the width of the light that stands for "size unknown"


@lru_cache(maxsize=256)
def _outline_of(bar: Bar, steps: int) -> QPolygonF:
    left, right, top, bottom, radius = bar
    radius += steps / _STEPS
    points = outline(CORNERS)
    quarter = (points.size() - 1) // 4
    middles = (QPointF(right, top), QPointF(right, bottom), QPointF(left, bottom),
               QPointF(left, top))
    return QPolygonF([
        middle + points[i] * radius
        for corner, middle in enumerate(middles)
        for i in range(corner * quarter, (corner + 1) * quarter + 1)
    ])


def _tile(bar: Bar, extra: float = 0.0) -> QPolygonF:
    """The outline of `bar`, `extra` units larger on each side: the corners of
    the round icon's tile with straight lines between them."""
    return _outline_of(bar, round(extra * _STEPS))


class ModernWide(WideLook):
    INK = Ink(waiting=0.92)
    PLACES = {
        LINE: Places(mic=(24.0, 22.0, 0.74), words=(43.5, 179.0, 22.0), number=11.5),
        CARD: Places(mic=(27.0, 32.0, 0.9), words=(15.0, 177.0, 24.5), load=24.5,
                     strip=(15.0, 177.0, 49.4, 10.5)),
    }

    def __init__(self, shape: str, *args) -> None:
        super().__init__(shape, *args)
        self._bar = _BODY[shape]
        self._sheet = Sheet(WIDTH, self.height)

    def _draw(self, canvas: QPainter, anim: IconAnimation) -> None:
        weights, outside = anim.weights, anim.outside
        extra = (_SWELL * outside[RECORDING] * anim.volume
                 + _BREATH * weights[IDLE] * math.sin(anim.t * 1.4))
        self._draw_waves(canvas, anim, extra)
        self.frame.layer(canvas, "shadow", None, self._draw_shadow)
        self._draw_tile(canvas, anim, _tile(self._bar, extra))
        self._draw_rim(canvas, extra)
        if self.card:
            self._draw_strip(canvas, anim)
        glyph = (1.0 - weights[PROGRESS]) * (self.ready if self.card else 1.0)
        if glyph > 0.02:
            x, y, zoom = self.places.mic
            canvas.save()
            canvas.translate(x, y)
            canvas.scale(zoom, zoom)
            canvas.setOpacity(glyph)
            draw_glyph(canvas, anim, 0.0 if self.card else waveform_share(anim))
            canvas.restore()
        if not self.card and self.fill > 0.02:
            left, right, middle = self.room
            canvas.setOpacity(self.fill * 0.95)
            _draw_history(canvas, anim, (left, right, middle, 21.0), 2.3, 4.1)
        canvas.setOpacity(1.0)

    # -------------------------------------------------------------- the tile

    def _draw_waves(self, canvas: QPainter, anim: IconAnimation, extra: float) -> None:
        """Two lines that leave the tile while someone speaks."""
        loud = anim.outside[RECORDING] * smoothstep(0.02, 0.3, anim.peak)
        if loud < 0.02:
            return
        ink = mix(by_mode(anim.outside, TOP), by_mode(anim.outside, BOTTOM), 0.35)
        end = room_around(self.frame, self._bar, WIDTH, self.height) - _WAVE_WIDTH / 2.0
        for offset in (0.0, 0.5):
            way = (anim.t * 0.75 + offset) % 1.0
            # It leaves outside the tile, so it has to come up softly.
            strength = loud * (1.0 - way) ** 2 * smoothstep(0.0, 0.14, way)
            if strength > 0.01:
                stroke_outline(canvas, _tile(self._bar, min(extra + 0.6 + way * _WAVE_WAY, end)),
                               color(ink, 0.75 * strength), _WAVE_WIDTH)

    def _draw_shadow(self, layer: QPainter) -> None:
        down = 0.8
        most = room_around(self.frame, self._bar, WIDTH, self.height) - down
        layer.translate(0.0, down)
        for reach, alpha in ((2.8, 0.06), (2.0, 0.07), (1.0, 0.08)):
            stroke_outline(layer, _tile(self._bar), color((8, 10, 20), alpha),
                           2.0 * min(reach, most))

    def _draw_tile(self, canvas: QPainter, anim: IconAnimation, tile: QPolygonF) -> None:
        bar, progress, filling = self._bar.rect, anim.progress, anim.weights[PROGRESS]
        level = None
        if filling and not self.card and progress is not None:
            level = round(bar.width() * progress * self.frame.scale) / self.frame.scale
        canvas.setPen(Qt.PenStyle.NoPen)
        canvas.setBrush(self._sheet.brush(
            self.frame, lambda sheet: self._paint_tile(sheet, anim, level),
            (*anim.weights.values(), anim.take, level),
        ))
        canvas.drawPolygon(tile)
        if filling > 0.02 and not self.card and progress is None:
            middle = bar.left() + bar.width() * lerp(-_BAND, 1.0 + _BAND, anim.sweep / math.tau)
            reach = bar.width() * _BAND
            ink = mix(_LEVEL[2], _LEVEL_TAKE[2], anim.take)
            canvas.setBrush(linear(middle - reach, 0, middle + reach, 0, [
                (0.0, color(ink, 0.0)), (0.35, color(ink, 0.9 * filling)),
                (0.65, color(ink, 0.9 * filling)), (1.0, color(ink, 0.0)),
            ]))
            canvas.drawPolygon(tile)

    def _paint_tile(self, sheet: QPainter, anim: IconAnimation, level: float | None) -> None:
        """What the tile is filled with, up to its largest outline."""
        outside, progress = anim.outside, anim.weights[PROGRESS]
        light, dark = by_mode(outside, TOP), by_mode(outside, BOTTOM)
        deep, deeper = by_mode(outside, _DEEP), by_mode(outside, _DEEPER)
        bar = self._bar.rect
        everything = QRectF(0.0, 0.0, WIDTH, self.height)

        def down(*stops: tuple[float, Rgb]) -> None:
            sheet.fillRect(everything, linear(0, bar.top(), 0, bar.bottom(),
                                              [(at, color(ink)) for at, ink in stops]))

        if self.card:
            under = mix(deep, deeper, 0.62)  # the words
            down((0.0, mix(deep, deeper, 0.2)), (0.45, under), (0.74, under),
                 (1.0, mix(light, dark, 0.62)))
        else:
            # Bright on the microphone's side, deeper under the words.
            down((0.0, deep), (1.0, deeper))
            way = (self.places.words[0] - 5.0 - bar.left()) / 1.12
            middle, strong = mix(deep, deeper, 0.35), 1.0 - 0.8 * progress
            sheet.fillRect(everything, linear(
                bar.left(), bar.top(), bar.left() + way, bar.top() + way * 0.35, [
                    (0.0, color(light, strong)),
                    (0.36, color(mix(light, dark, 0.62), 0.97 * strong)),
                    (0.62, color(mix(dark, middle, 0.3), 0.72 * strong)),
                    (0.84, color(mix(dark, middle, 0.75), 0.24 * strong)),
                    (1.0, color(middle, 0.0)),
                ]))
            if progress > 0.02:
                sheet.setOpacity(progress)
                tones = [mix(*pair, anim.take) for pair in zip(_LEVEL, _LEVEL_TAKE)]
                down((0.0, tones[0]), (1.0, tones[1]))
                if level is not None:
                    done = QRectF(0.0, 0.0, bar.left() + level, self.height)
                    sheet.fillRect(done, linear(0, bar.top(), 0, bar.bottom(), [
                        (0.0, color(tones[2])), (1.0, color(tones[3])),
                    ]))
                    if 0.0 < level < bar.width():
                        end = crisp_rect(self.frame, done.right() - 0.6, 0.0, 0.6, self.height)
                        sheet.fillRect(end, color(WHITE, 0.16))
                sheet.setOpacity(1.0)
        shine = (0.13 if self.card else 0.24) * (1.0 - 0.95 * progress)
        sheet.fillRect(everything, radial(
            self.places.mic[0] - 6.0, -2.0 if self.card else -14.0, 44.0,
            [(0.0, color(WHITE, shine)), (1.0, color(WHITE, 0.0))],
        ))

    def _draw_rim(self, canvas: QPainter, extra: float) -> None:
        """Light from above on the edge of the tile."""
        bar = self._bar.rect
        stroke_outline(
            canvas, _tile(self._bar, extra - 0.45),
            linear(0, bar.top() - extra, 0, bar.bottom() + extra, [
                (0.0, color(WHITE, 0.42)), (0.35, color(WHITE, 0.05)), (1.0, QColor(0, 0, 0, 36)),
            ]), 0.9,
        )

    # ------------------------------------------------- below the words of a card

    def _draw_strip(self, canvas: QPainter, anim: IconAnimation) -> None:
        weights, voiceless = anim.weights, 1.0 - self.fill
        left, right, middle, height = self.places.strip
        if weights[RECORDING] > 0.02:  # the voice, or in the words' place
            canvas.setOpacity(weights[RECORDING] * 0.92)
            _, room_right, room_middle = self.room
            _draw_history(canvas, anim, (
                left + 1.0, lerp(right - 1.0, room_right, self.making_way),
                lerp(room_middle, middle, voiceless), lerp(34.0, height, voiceless),
            ), lerp(2.5, 1.9, voiceless), lerp(4.3, 3.5, voiceless))
        if weights[PROCESSING] > 0.02:
            for i in range(24):
                hop = max(0.0, math.sin(anim.t * 5.2 - i * 0.55)) ** 3
                canvas.setOpacity(weights[PROCESSING] * (0.5 + 0.5 * hop))
                disc(canvas, 1.25 + 0.75 * hop, color(WHITE),
                     left + 2.0 + i * (right - left - 4.0) / 23.0, middle - hop * 2.6)
        after = weights[IDLE] * (1.0 - self.ready)  # words, and nobody speaks
        if after > 0.02:
            canvas.setOpacity(after * 0.42)
            _rod(canvas, crisp_rect(self.frame, left, middle - 0.9, right - left, 1.8), WHITE)
        if weights[PROGRESS] > 0.02:
            canvas.setOpacity(weights[PROGRESS] * 0.42)
            track = crisp_rect(self.frame, left, middle - 2.6, right - left, 5.2)
            _rod(canvas, track, mix((8, 20, 60), (60, 6, 20), anim.take))
            dot, shown, start, end = track.height(), weights[PROGRESS], 0.0, anim.progress
            if end is None:  # a piece that runs through, again and again
                end = lerp(0.0, 1.0 + 2 * _BAND, anim.sweep / math.tau)
                start, end = max(0.0, end - 2 * _BAND), min(1.0, end)
                shown *= min(1.0, track.width() * (end - start) / dot)
            canvas.setOpacity(shown)
            # At least a dot, at either end of the track.
            wide = max(dot, track.width() * (end - start))
            _rod(canvas, QRectF(min(track.left() + track.width() * start, track.right() - dot),
                                track.top(), wide, dot), WHITE)


def _rod(canvas: QPainter, rect: QRectF, ink: Rgb) -> None:
    canvas.setPen(Qt.PenStyle.NoPen)
    canvas.setBrush(color(ink))
    canvas.drawRoundedRect(rect, rect.height() / 2.0, rect.height() / 2.0)


def _draw_history(canvas: QPainter, anim: IconAnimation, room: tuple[float, float, float, float],
                  width: float, gap: float) -> None:
    """How loud the last seconds were, as bars in `room` (left end, right end,
    middle, height of the loudest). They glide: a new one grows at the right
    end, the oldest shrinks away at the left one."""
    left, right, middle, height = room
    canvas.setPen(Qt.PenStyle.NoPen)
    canvas.setBrush(color(WHITE))
    for i, level in enumerate(anim.beats):
        way = (i + anim.beat) * gap
        if way > right - left:
            break
        grown = min(1.0, way / gap) * clamp01((right - left - way) / 14.0)
        pill(canvas, right - way, middle, width * min(1.0, 0.35 + grown),
             max(width * min(1.0, grown + 0.2), height * level**0.8 * grown))
