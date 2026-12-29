"""The fancy style as a bar: a glass capsule with moving light in it.

Drawn from the back to the front: an aura, the dark glass with four clouds of
light, darkened where the words lie; the voice as three ribbons where the
microphone was, or in a strip below the words of a card (a whirl of light while
transcribing, liquid light that rises with a download); the shine of the glass,
a coloured rim and sparks.
"""

from __future__ import annotations

import math

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QImage, QPainter, QPen

from .icon_anim import (
    IDLE, PROCESSING, PROGRESS, RECORDING, IconAnimation, lerp, smoothstep,
)
from .icon_look_fancy import draw_mic, draw_shade, draw_whirl
from .icon_paint import WHITE, color, disc, linear, radial
from .icon_shapes import CARD, LINE
from .icon_wide import WIDTH, Ink, Places, WideLook
from .icon_wide_fancy_light import (
    OVER, PLUS, Aura, WideTints, draw_level, draw_ribbons, paint_clouds, paint_edge, paint_ring,
    paint_shine, paint_veil,
)
from .icon_wide_paint import Bar, Track, around, room_around
from .icon_wide_sheet import Sheet

_BODY = {
    LINE: Bar(21.6, 170.4, 22.0, 22.0, 17.4),
    CARD: Bar(24.8, 167.2, 24.8, 39.2, 20.0),
}
# What is darkened behind the words, its soft edge included.
_VEIL = {
    LINE: Bar(48.0, 181.0, 17.6, 26.4, 15.0),
    CARD: Bar(18.0, 174.0, 12.0, 37.0, 16.0),
}
_GROWTH = 0.4  # of what the ball of the round icon grows with the voice
_EDGE_STEPS = 3  # per unit: sizes of the capsule the edge of the glass is kept for
_TAIL = 0.3  # share of the rim the light covers that stands for "size unknown"
# (angle offset, speed, size, seed): twelve sparks, no two in step.
_SPARKS = [
    (i * 2.4, 0.4 * (0.9 + 0.13 * (i % 3)), 0.72 * (0.65 + 0.5 * size), i * 1.9)
    for i, size in enumerate(
        (0.78, 0.56, 0.98, 0.92, 0.82, 0.95, 0.75, 0.65, 0.21, 0.94, 0.12, 0.83))
]


class FancyWide(WideLook):
    INK = Ink(shade=0.5, waiting=0.86)
    PLACES = {
        LINE: Places(mic=(23.5, 22.0, 0.74), words=(45.0, 178.0, 22.0), number=13.0),
        CARD: Places(mic=(27.0, 32.0, 0.86), words=(16.0, 176.0, 24.5),
                     strip=(10.0, 182.0, 49.5, 6.4)),
    }

    def __init__(self, shape: str, *args) -> None:
        super().__init__(shape, *args)
        self._bar, self._veil = _BODY[shape], _VEIL[shape]
        self._track = Track(self._bar)
        self._everything = QRectF(0.0, 0.0, WIDTH, self.height)
        self._aura = Aura(WIDTH, self.height, self._bar)
        self._clouds = Sheet(WIDTH, self.height, 1.0, QImage.Format.Format_RGB32)
        self._inside = Sheet(WIDTH, self.height)
        self._key: tuple[float, ...] = ()
        self._tints: WideTints | None = None

    def _draw(self, canvas: QPainter, anim: IconAnimation) -> None:
        key = (*anim.weights.values(), anim.take)
        if key != self._key:
            self._key, self._tints = key, WideTints(anim)
        weights, outside, tints, bar = anim.weights, anim.outside, self._tints, self._bar
        growth = _GROWTH * (outside[RECORDING] * (0.6 + 3.0 * anim.volume)
                            + weights[IDLE] * 0.35 * math.sin(anim.t * 1.3))
        reach = room_around(self.frame, bar, WIDTH, self.height)

        canvas.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        self._aura.draw(canvas, self.frame, tints, key, anim.spin, reach, (
            0.2 + outside[RECORDING] * (0.12 + 0.55 * anim.volume) + weights[PROCESSING] * 0.18))
        canvas.setPen(Qt.PenStyle.NoPen)
        canvas.setBrush(QColor(6, 8, 20, 140))
        canvas.drawPath(self._grown(growth + 0.8).path)
        canvas.setBrush(self._inside.brush(
            self.frame, lambda inside: self._paint_inside(inside, anim, growth)))
        canvas.drawPath(self._grown(growth).path)

        canvas.setPen(QPen(around(bar, lambda q: tints.rim_at(q - anim.spin / math.tau), 36), 1.35))
        canvas.setBrush(Qt.BrushStyle.NoBrush)
        canvas.drawPath(self._grown(growth - 0.2).path)
        self._draw_sparks(canvas, anim, growth, reach)
        if weights[PROGRESS] > 0.02 and anim.progress is None:
            self._draw_sweep(canvas, anim.sweep / math.tau, growth, reach, weights[PROGRESS])
        mic = self.ready if self.card else weights[IDLE]
        if mic > 0.02:
            self.frame.layer(canvas, "mic", None, self._draw_mic, mic)

    def _grown(self, extra: float) -> Bar:
        return self._bar._replace(radius=self._bar.radius + extra)

    # ------------------------------------------------------ behind the glass

    def _paint_inside(self, inside: QPainter, anim: IconAnimation, growth: float) -> None:
        """All that is seen through the glass, painted beyond its outline."""
        weights, tints, frame = anim.weights, self._tints, self.frame
        loading, processing = weights[PROGRESS], weights[PROCESSING]
        inside.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        inside.drawImage(self._everything, self._clouds.picture(
            frame, lambda soft: self._paint_clouds(soft, anim, growth)))
        if loading > 0.02 and anim.progress is not None:
            draw_level(inside, anim.t, self._grown(growth).rect, anim.progress, loading)

        veil = lerp(1.0, 0.4 if self.card else 0.35, self.fill) * (
            1.0 - loading * (0.3 if self.card else 0.6))
        frame.layer(inside, "veil", (self._key, processing), lambda layer: paint_veil(
            layer, frame, tints, self._veil, processing), veil)
        if self.fill > 0.02:
            self._shade_clock(inside)
        inside.setCompositionMode(PLUS)
        if self.card:
            self._draw_strip(inside, anim)
        else:
            self._draw_voice(inside, anim, growth)
        inside.setCompositionMode(OVER)
        # Kept for a few sizes: too little between two of them to be seen.
        step = round(growth * _EDGE_STEPS)
        frame.layer(inside, f"edge {step}", None, lambda layer: paint_edge(
            layer, frame, self._grown(step / _EDGE_STEPS)))
        frame.layer(inside, "shine", self._key, lambda layer: paint_shine(
            layer, tints, self._bar, self.card))

    def _paint_clouds(self, soft: QPainter, anim: IconAnimation, growth: float) -> None:
        soft.fillRect(self._everything, self._tints.back)
        size = 24.0 if self.card else self._bar.radius + growth
        paint_clouds(soft, anim, self._tints, self._bar, size, 0.9 if self.card else 1.0)
        if anim.weights[PROGRESS] > 0.02:
            soft.fillRect(self._everything, color((3, 8, 26), 0.62 * anim.weights[PROGRESS]))

    def _shade_clock(self, inside: QPainter) -> None:
        """The clock stands at the end of the voice, on glass as dark as that."""
        start, end, dark = self.room[1] - 16.0, self._everything.right(), self._tints.dark
        inside.setOpacity(self.fill)
        inside.fillRect(QRectF(start, 0.0, end - start, self.height), linear(start, 0, end, 0, [
            (0.0, color(dark, 0.0)), (22.0 / (end - start), color(dark, 0.6)),
            (1.0, color(dark, 0.5)),
        ]))
        inside.setOpacity(1.0)

    def _draw_voice(self, inside: QPainter, anim: IconAnimation, growth: float) -> None:
        """The line: ribbons, or a whirl of light, where the microphone was.
        Without words the ribbons stretch over their place."""
        weights, tints = anim.weights, self._tints
        x, y, _ = self.places.mic
        lit = (1.0 - weights[PROGRESS]) * (1.0 - self.fill)
        if lit > 0.02:  # a light of its own, round where the dark begins
            radius = self.places.words[0] - x + 1.0
            inside.setCompositionMode(OVER)
            self.frame.layer(inside, "ring", self._key, lambda layer: paint_ring(
                layer, tints, x, y, radius * 1.75), lit)
            inside.setCompositionMode(PLUS)
            inside.setOpacity(lit * (0.7 - 0.45 * weights[RECORDING]))
            inside.fillRect(QRectF(x - radius, y - radius, 2 * radius, 2 * radius), radial(
                x + 4.0 * math.cos(anim.spin), y + 3.0 * math.sin(anim.spin), radius - 4.0,
                tints.spot))
            inside.setOpacity(1.0)
        if weights[PROCESSING] > 0.02:
            inside.save()
            inside.translate(x, y)
            draw_whirl(inside, self.frame.scale, anim.spin, 16.4, weights[PROCESSING], 0.7)
            inside.restore()
        shown = (weights[RECORDING] + weights[IDLE] * 0.42) * (1.0 - weights[PROGRESS])
        if shown > 0.02:
            right = lerp(x + 20.0, self.room[1] + 4.0, self.fill)
            draw_ribbons(inside, self.frame.scale, tints, anim, (x - 18.5, right, y),
                         (self._bar.radius + growth) * lerp(1.0, 0.92, self.fill), 0.86, 42.0,
                         shown)

    def _draw_strip(self, inside: QPainter, anim: IconAnimation) -> None:
        """The card: ribbons below the words, or in their place."""
        weights = anim.weights
        left, right, middle, height = self.places.strip
        shown = (weights[RECORDING] + 0.9 * weights[PROCESSING]
                 + 0.5 * weights[IDLE] * (1.0 - self.ready)) * (1.0 - weights[PROGRESS])
        if shown > 0.02:
            draw_ribbons(inside, self.frame.scale, self._tints, anim, (
                left, lerp(right, self.room[1] + 1.5, self.making_way),
                lerp(middle, self.room[2], self.fill),
            ), lerp(height, 21.0, self.fill), lerp(0.72, 1.0, self.fill), 40.0, shown)

    # --------------------------------------------------------- on the outside

    def _draw_sparks(self, canvas: QPainter, anim: IconAnimation, growth: float,
                     reach: float) -> None:
        shown = (anim.outside[RECORDING] * smoothstep(0.12, 0.5, anim.peak)
                 + anim.weights[PROCESSING] * 0.8)
        if shown <= 0.02:
            return
        canvas.setOpacity(min(1.0, shown))
        for i, (offset, speed, size, seed) in enumerate(_SPARKS):
            spot = self._track.at((anim.spin * speed + offset) / math.tau)
            away = min(reach - 2.2 * size,
                       growth + 0.72 * (1.5 + 3.0 * (0.5 + 0.5 * math.sin(anim.t * 2.2 + seed))))
            x, y = spot.x + spot.out_x * away, spot.y + spot.out_y * away
            glow, core = self._tints.sparks[i % 4]
            disc(canvas, size * 2.2, glow, x, y)
            disc(canvas, size, core, x, y)
        canvas.setOpacity(1.0)

    def _draw_sweep(self, canvas: QPainter, share: float, growth: float, reach: float,
                    strength: float) -> None:
        """A light that runs around the rim: a download of unknown size. A level
        would claim to know how far it is."""
        def tail(at: float) -> QColor:
            return color((205, 240, 255), 1.0 - (share - at) % 1.0 / _TAIL)

        canvas.setOpacity(strength)
        canvas.setPen(QPen(around(self._bar, tail, 60), 2.2))
        canvas.setBrush(Qt.BrushStyle.NoBrush)
        canvas.drawPath(self._grown(growth - 0.2).path)
        spot, away = self._track.at(share), growth - 0.2
        x, y = spot.x + spot.out_x * away, spot.y + spot.out_y * away
        disc(canvas, min(3.0, reach - away), color((92, 205, 255), 0.45), x, y)
        disc(canvas, 1.5, color(WHITE), x, y)
        canvas.setOpacity(1.0)

    def _draw_mic(self, layer: QPainter) -> None:
        x, y, zoom = self.places.mic
        layer.translate(QPointF(x, y))
        layer.scale(zoom, zoom)
        if not self.card:
            draw_shade(layer)
        draw_mic(layer)
