"""The standard style as a bar: a dark plate with words in it, and the wavy,
colourful ring as a line around it.

During a download the line turns into its progress. When a take runs meanwhile,
that line keeps moving with the voice, and what is left of the way is red.
"""

from __future__ import annotations

import math
from functools import lru_cache

from PySide6.QtCore import Qt
from PySide6.QtGui import QColor, QFont, QPainter, QPen

from .icon_anim import PROGRESS, RECORDING, IconAnimation, lerp
from .icon_caption import Caption
from .icon_look_standard import draw_microphone, ring_colors
from .icon_paint import (
    WHITE,
    by_mode,
    color,
    disc,
    linear,
    mix,
    per_mode,
    rgb,
)
from .icon_shapes import CARD, LINE
from .icon_wide import Ink, Places, WideLook
from .icon_wide_paint import Bar, around, crisp, hairline, soft_bar, whole
from .icon_wide_ring import Line, draw_line, inside, ring, ring_color, stretch
from .icons import COLORS

_RING = {
    LINE: Bar(23.0, 169.0, 22.0, 22.0, 16.6),
    CARD: Bar(21.8, 170.2, 20.5, 40.0, 16.6),
}
# The soft shadow runs out before the window ends, or it looks cut off.
_SHADOW = {
    LINE: Bar(23.0, 169.0, 22.0, 22.0, 21.2),
    CARD: Bar(24.0, 168.0, 24.0, 40.0, 23.2),
}
_GAP = {LINE: 4.0, CARD: 4.2}  # between the plate and the ring
_CARD_LIFT = 4.4  # the plate of a card ends this much higher: the microphone needs room
_SWING = {LINE: 3.6, CARD: 5.4}  # most that the waves of the loudest voice reach
_CORNER = (15.8, 54.0, 0.47)  # of a card, where the microphone goes when words come
_TRACK_WIDER = 0.3  # radius of a download's track against the ring's
_SWEEP = 0.25  # share of the track that is lit while the size is unknown
_SWEEP_SPEED = 80.0 / 360.0  # rounds per second, as in the round icon

_PLATE, _EDGE, _CORNER_EDGE = rgb("#1c1c1e"), rgb("#3a3a3c"), rgb("#4a4a4d")
_TRACK, _TRACK_TAKE = rgb("#6b6f78"), (rgb("#8f3a41"), rgb("#ff5d61"))
_GLYPH = per_mode("#f2f2f2", COLORS["recording"], COLORS["processing"], "#f2f2f2")
_BACKING, _TRACK_BACKING = QColor(16, 18, 24, 88), QColor(20, 22, 30, 110)

# The voice in the words' place: wavelength, speed, phase and size per band.
_VOICE = ((19.0, 0.9, 0.0, 0.62), (11.5, 1.5, 1.9, 0.5), (7.6, 2.2, 3.8, 0.36))
_VOICE_STEP = 2.2  # units from point to point


@lru_cache(maxsize=2)
def _voice_spots(left: float, right: float) -> list[tuple[float, ...]]:
    """Per point of the voice line: where it is, how far the line may leave the
    middle there, and the sine and cosine of every band."""
    count = max(2, round((right - left) / _VOICE_STEP))
    spots = []
    for i in range(count + 1):
        way = (right - left) * i / count
        angles = [way / length * math.pi * 1.02 for length, *_ in _VOICE]
        spots.append((left + way, max(0.0, math.sin(math.pi * i / count)) ** 0.7,
                      *(f(angle) for angle in angles for f in (math.sin, math.cos))))
    return spots


class StandardWide(WideLook):
    INK = Ink(rgb("#f2f2f2"), QFont.Weight.Medium)
    PLACES = {
        LINE: Places(mic=(23.5, 22.0, 0.82), words=(40.0, 177.0, 22.0), number=13.0),
        CARD: Places(mic=(27.0, 29.0, 0.84), words=(15.5, 176.5, 27.8), rest=28.0, load=31.5),
    }

    def __init__(self, shape: str, caption: Caption, anim: IconAnimation) -> None:
        super().__init__(shape, caption, anim)
        self._bar, self._shadow = _RING[shape], _SHADOW[shape]
        self._gap, self._swing = _GAP[shape], _SWING[shape]

    def _draw(self, canvas: QPainter, anim: IconAnimation) -> None:
        frame, loading = self.frame, anim.weights[PROGRESS]
        shadow, dot = self._shadow, 1.0 / frame.scale
        frame.layer(canvas, "shadow", None, lambda layer: soft_bar(
            layer, frame, shadow._replace(radius=min(shadow.radius, shadow.top - dot)),
            [(0.0, QColor(15, 18, 28, 41)), (0.72, QColor(15, 18, 28, 28)),
             (1.0, QColor(15, 18, 28, 0))],
        ))
        for name, draw, share in (
            ("ring", self._draw_ring, 1.0 - loading), ("track", self._draw_track, loading),
        ):
            if share > 0.98:
                draw(canvas, anim)
            elif share > 0.02:  # finished first, or its dark edge would shine through
                frame.layer(canvas, name, anim.t, lambda layer, draw=draw: draw(layer, anim),
                            share)
        tint, calm = by_mode(anim.outside, _GLYPH), anim.outside[PROGRESS]

        def draw_front(layer: QPainter) -> None:
            self._draw_plate(layer, loading, calm)
            self._draw_mic(layer, color(tint), loading, calm)

        frame.layer(canvas, "front", (loading, calm, self.ready, tint), draw_front)
        if self.fill > 0.02:
            self._draw_voice(canvas, anim)

    # ----------------------------------------------------- the line around it

    def _margin(self, width: float, waves: float = 1.0) -> float:
        """From the middle of a line of `width` to the end of the canvas: its
        dark edge and an empty device pixel are to fit in between, and what the
        curve swings beyond its points."""
        return width / 2 + 1.0 / self.frame.unit + 1.0 / self.frame.scale + 0.3 * waves

    def _ring(self, anim: IconAnimation, bar: Bar, width: float, moved: float = 1.0) -> Line:
        """The ring around `bar` as a line of `width` at this moment, or `moved`
        of its way there (0 = no waves)."""
        t, take = anim.t, anim.outside[RECORDING]
        drift = (math.sin(t * 0.37) * 0.5 + math.sin(t * 0.71 + 1.3) * 0.3
                 + math.sin(t * 1.53 + 2.1) * 0.2)
        loud = min(self._swing, 2.0 + anim.volume * 6.4 * (0.75 + 0.25 * (drift + 1.0)))
        return ring(
            anim, bar, self.height, self.frame.scale, self._margin(width, moved),
            inner=max(0.2, self._gap - width / 2 - 1.0),
            swing=moved * lerp(1.2, loud, take), push=moved * 1.04 * anim.volume * take,
        )

    def _draw_ring(self, canvas: QPainter, anim: IconAnimation) -> None:
        pixel = 1.0 / self.frame.unit
        width = max(2.0 * pixel, 1.216)
        bar = inside(self._bar, self.height, self._margin(width))
        draw_line(canvas, self._ring(anim, bar, width),
                  (_BACKING, width + 2.0 * pixel),
                  (around(bar, ring_color(anim), 32), width))

    def _track(self, take: float) -> tuple[Bar, float]:
        """Where a download's line runs, and its width."""
        if 0.0 < take < 1.0:  # softly from one to the other, both sit on whole pixels
            (still, wide), (moved, narrow) = self._track(0.0), self._track(1.0)
            return Bar(*(lerp(a, b, take) for a, b in zip(still, moved))), lerp(wide, narrow, take)
        frame, bar = self.frame, self._bar
        # Narrower during a take: the waves need the room.
        width = whole(frame, max(3.0 / frame.unit, 3.2) * lerp(1.0, 0.75, take))
        margin = self._margin(width, take) + 0.5 / frame.scale
        bar = inside(bar._replace(radius=bar.radius + _TRACK_WIDER), self.height, margin)
        return crisp(frame, bar, width), width

    def _draw_track(self, canvas: QPainter, anim: IconAnimation) -> None:
        """How far a download is, clockwise from the middle of the top."""
        frame, pixel = self.frame, 1.0 / self.frame.unit
        take = anim.outside[RECORDING]
        bar, width = self._track(take)
        line = self._ring(anim, bar, width, take)
        quiet, loud = _TRACK_TAKE
        tint = mix(_TRACK, mix(quiet, loud, min(1.0, 1.5 * anim.volume)), take)
        inks = (_TRACK_BACKING, width + 2.0 * pixel), (color(tint), width)
        if take > 0.0:
            draw_line(canvas, line, *inks)
        else:
            def draw_way(layer: QPainter) -> None:
                layer.setBrush(Qt.BrushStyle.NoBrush)
                for ink, wide in inks:
                    layer.setPen(QPen(ink, wide))
                    layer.drawPath(bar.path)

            frame.layer(canvas, "way", None, draw_way)
        done = QColor(COLORS["app"]), width
        if anim.progress is None:
            draw_line(canvas, stretch(line, 0.75 + anim.t * _SWEEP_SPEED, _SWEEP), done)
        elif anim.progress >= 1.0:
            draw_line(canvas, line, done)
        elif anim.progress > 0.002:
            draw_line(canvas, stretch(line, 0.75, anim.progress), done)

    # ------------------------------------------------------- the plate and the voice

    # `loading` runs to 1 with a download, `calm` only if no take runs meanwhile.

    def _draw_plate(self, canvas: QPainter, loading: float, calm: float) -> None:
        frame, bar, gap = self.frame, self._bar, self._gap
        if self.card:
            bar = bar._replace(bottom=bar.bottom - _CARD_LIFT)
        if loading:
            # A download's track stays in place and leaves the plate more room.
            track, width = self._track(1.0 - calm)
            bar = Bar(*(lerp(a, b, loading) for a, b in zip(bar, track)))
            gap = lerp(gap, max(2.6, width / 2 + 0.4), calm)
        line = hairline(frame)
        outer = crisp(frame, bar._replace(radius=bar.radius - gap + line / 2))
        canvas.fillPath(outer.path, color(mix(_EDGE, _PLATE, loading)))
        canvas.fillPath(outer._replace(radius=outer.radius - line).path, color(_PLATE))

    def _draw_mic(self, canvas: QPainter, ink: QColor, loading: float, calm: float) -> None:
        pixel = 1.0 / self.frame.unit
        x, y, size = self.places.mic
        # The number of a download stands in its place on the line. In the
        # corner of a card it stays while a take runs.
        shown = 1.0 - loading
        if self.card:
            shown = 1.0 - calm
            aside = 1.0 - self.ready
            x, y, size = (lerp(a, b, aside) for a, b in zip((x, y, size), _CORNER))
            # The words of a download stand lower than others: out of their way.
            x -= 4.3 * loading
            if aside > 0.02 and shown > 0.02:
                canvas.setOpacity(aside * shown)
                disc(canvas, 7.1 + pixel / 2, color(_CORNER_EDGE), x, y)
                disc(canvas, 7.1 - pixel / 2, color(_PLATE), x, y)
        if shown > 0.02:
            canvas.setOpacity(shown)
            canvas.translate(x, y)
            draw_microphone(canvas, size * 12.8 / 12.0, ink, 1.2 * pixel)

    def _draw_voice(self, canvas: QPainter, anim: IconAnimation) -> None:
        """The voice as a line in the words' place, and a faint one behind it."""
        left, right, middle = self.room
        low, mid, high = (mix(ink.getRgb()[:3], WHITE, k) for (_at, ink), k in zip(
            ring_colors(anim)[1::2], (0.32, 0.12, 0.12)))
        ink = linear(left, 0, right, 0, [
            (0.0, color(low)), (0.5, color(mid)), (1.0, color(high)),
        ])
        pixel = 1.0 / self.frame.unit
        reach = 13.0 if self.card else 9.5
        canvas.setOpacity(self.fill)
        spots = _voice_spots(left, right)
        for lag, size, tint, width in (
            (0.75, 0.62, color(mix(_PLATE, mid, 0.4)), 1.2),
            (0.0, 1.0, ink, max(1.9, 1.6 * pixel)),
        ):
            terms = []
            for (_length, speed, phase, weight), energy in zip(
                    _VOICE, (anim.low, anim.mid, anim.high)):
                at = phase - (anim.phase - lag) * speed
                weight *= 1.15 * (0.1 + 1.15 * energy)
                terms += weight * math.cos(at), weight * math.sin(at)
            a, b, c, d, e, f = terms
            points = [
                (x, middle + reach * size * envelope * math.tanh(
                    a * s1 + b * c1 + c * s2 + d * c2 + e * s3 + f * c3))
                for x, envelope, s1, c1, s2, c2, s3, c3 in spots
            ]
            draw_line(canvas, Line(points), (tint, width))
        canvas.setOpacity(1.0)
