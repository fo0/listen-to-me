"""The fancy style of the floating icon: a glass ball with moving light in it.

Drawn from the back to the front: an aura, the dark ball with four blobs of
light that add up, the voice as three ribbons (a whirl while transcribing, water
that rises with a download), the glass on top, a coloured rim and sparks.
"""

from __future__ import annotations

import math

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import (
    QBrush, QColor, QConicalGradient, QImage, QPainter, QPainterPath, QPolygonF, QTransform,
)

from .icon_anim import (
    IDLE, PROCESSING, PROGRESS, RECORDING, IconAnimation, lerp, progress_label, smoothstep,
)
from .icon_paint import (
    CENTER, WHITE, Frame, Number, Rgb, by_mode, color, disc, linear, mic_stand, mix, per_mode,
    radial, ring, round_pen,
)

_LIGHTS = (
    per_mode("#6a4dff", "#ff2454", "#ffb21f", "#2f7bff"),
    per_mode("#12c7e8", "#ff6a1f", "#ff7a18", "#19b8ff"),
    per_mode("#16d08a", "#e8309c", "#ffd873", "#3ce0d0"),
    per_mode("#ff5e8a", "#ffb03a", "#ff9d2e", "#6a5bff"),
)
_BASE = per_mode("#101240", "#2e0512", "#2c1504", "#04122e")

_MAX_RADIUS = 27.0  # of the ball, at full volume
_AURA_OFFSET = 3.5  # how far the lobes of the aura sit off the middle
_PLUS = QPainter.CompositionMode.CompositionMode_Plus
_OVER = QPainter.CompositionMode.CompositionMode_SourceOver

_RIBBON_POINTS = 40
_RIBBON_X = [-1.0 + 2.0 * i / _RIBBON_POINTS for i in range(_RIBBON_POINTS + 1)]
_RIBBON_SHAPE = [max(0.0, 1.0 - x * x) ** 1.6 for x in _RIBBON_X]
_RIBBON_WAVES = (1.05, 1.6, 2.3)

# One arm of the whirl, in radii of the ball.
_WHIRL_ARM = QPolygonF([
    QPointF(math.cos(-3.0 * f) * (0.06 + 0.92 * f), math.sin(-3.0 * f) * (0.06 + 0.92 * f))
    for f in (i / 28 for i in range(29))
])
# (angle offset, speed, size, seed): eight sparks, no two in step.
_SPARKS = [
    (i * 2.4, 0.9 + 0.13 * (i % 3), 0.65 + 0.5 * size, i * 1.9)
    for i, size in enumerate((0.78, 0.56, 0.98, 0.92, 0.82, 0.95, 0.75, 0.65))
]


def _spot(tint: Rgb, stops: tuple[tuple[float, float], ...]) -> QBrush:
    """A round light of radius 1 around the origin."""
    return radial(0, 0, 1, [(at, color(tint, alpha)) for at, alpha in stops])


class _Tints:
    """The colours of one mode (or of a moment between two) as ready brushes.
    Kept while the mode lasts, which is nearly always."""

    def __init__(self, weights: dict[str, float]) -> None:
        lights = [by_mode(weights, table) for table in _LIGHTS]
        self.base = color(by_mode(weights, _BASE))
        self.aura = [_spot(c, ((0, 1), (0.64, 0.8), (1, 0))) for c in lights[:3]]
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
            rim.setColorAt(i / 4, color(mix(lights[light], WHITE, 0.35), 0.95))
        self.rim = QBrush(rim)
        self.sparks = [(color(c, 0.35), color(mix(c, WHITE, 0.6))) for c in lights]


class FancyLook:
    def __init__(self) -> None:
        self._frame = Frame()
        self._number = Number()
        self._tints_key: tuple[float, ...] = ()
        self._tints: _Tints | None = None
        # The aura and the blobs have no edges anywhere. Painted at one pixel
        # per unit and scaled up they look the same and cost a tenth.
        self._aura = QImage(64, 64, QImage.Format.Format_ARGB32_Premultiplied)
        self._blobs = QImage(56, 56, QImage.Format.Format_RGB32)

    def paint(self, painter: QPainter, width: float, height: float, anim: IconAnimation,
              opacity: float) -> None:
        key = tuple(anim.weights.values())
        if key != self._tints_key:
            self._tints_key, self._tints = key, _Tints(anim.weights)
        self._frame.paint(painter, width, height, opacity, lambda canvas: self._draw(canvas, anim))

    def _draw(self, canvas: QPainter, anim: IconAnimation) -> None:
        weights, tints = anim.weights, self._tints
        recording, processing = weights[RECORDING], weights[PROCESSING]
        radius = (23.4 + recording * (0.6 + 3.0 * anim.volume)
                  + weights[IDLE] * 0.35 * math.sin(anim.t * 1.3))
        canvas.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        self._paint_aura(anim)
        canvas.drawImage(QRectF(-32, -32, 64, 64), self._aura)
        disc(canvas, radius + 0.8, QColor(6, 8, 20, 140))

        ball = QPainterPath()
        ball.addEllipse(CENTER, radius, radius)
        canvas.save()
        canvas.setClipPath(ball)
        self._paint_blobs(anim, radius)
        canvas.drawImage(QRectF(-28, -28, 56, 56), self._blobs)
        canvas.setCompositionMode(_PLUS)
        if processing > 0.02:
            self._draw_whirl(canvas, anim, radius, processing)
        self._draw_ribbons(canvas, anim, radius)
        canvas.setCompositionMode(_OVER)
        if weights[PROGRESS] > 0.02:
            self._draw_water(canvas, anim, radius, weights[PROGRESS])
        self._frame.layer(canvas, "glass", tints.sheen, self._draw_glass,
                          zoom=radius / _MAX_RADIUS)
        canvas.restore()

        ring(canvas, radius - 0.2, 1.5, tints.rim, turn=anim.spin)
        self._draw_sparks(canvas, anim, radius)
        if weights[IDLE] > 0.02:
            self._frame.layer(canvas, "shade", None, _draw_shade, weights[IDLE])
            self._frame.layer(canvas, "mic", None, _draw_mic, weights[IDLE])
        if weights[PROGRESS] > 0.02:
            if anim.progress is None:
                self._draw_sweep(canvas, anim.sweep, radius, weights[PROGRESS])
            self._number.paint(canvas, self._frame.scale, progress_label(anim.progress), 15.5, 36,
                               color(WHITE, weights[PROGRESS]))

    def _paint_aura(self, anim: IconAnimation) -> None:
        """One lobe per band, turning around the ball."""
        self._aura.fill(Qt.GlobalColor.transparent)
        soft = QPainter(self._aura)
        recording = anim.weights[RECORDING]
        soft.setOpacity(0.2 + recording * (0.12 + 0.55 * anim.volume)
                        + anim.weights[PROCESSING] * 0.18)
        # Half a unit less than there is room for: scaling up spreads it.
        size = self._frame.reach - 0.5 - _AURA_OFFSET
        for i, brush in enumerate(self._tints.aura):
            angle = anim.spin * 0.8 + i * math.tau / 3
            _soft_spot(soft, brush, 32 + math.cos(angle) * _AURA_OFFSET,
                       32 + math.sin(angle) * _AURA_OFFSET, size)
        soft.end()

    def _paint_blobs(self, anim: IconAnimation, radius: float) -> None:
        self._blobs.fill(self._tints.base)
        soft = QPainter(self._blobs)
        soft.setCompositionMode(_PLUS)
        recording, processing = anim.weights[RECORDING], anim.weights[PROCESSING]
        for i, level in enumerate((anim.low, anim.mid, anim.high, anim.volume)):
            angle = (anim.counter_spin if i % 2 else anim.spin) + i * 1.75
            away = (radius * (0.5 + 0.12 * math.sin(anim.t * (0.7 + i * 0.23) + i))
                    * lerp(1.0, 0.75, processing))
            size = radius * (0.92 + 0.1 * math.sin(anim.t * 0.9 + i * 2) + 0.3 * level * recording)
            soft.setOpacity(0.8 + 0.2 * level * recording)
            _soft_spot(soft, self._tints.blobs[i], 28 + math.cos(angle) * away,
                       28 + math.sin(angle) * away * lerp(0.9, 1.0, processing), size)
        soft.end()

    def _draw_whirl(self, canvas: QPainter, anim: IconAnimation, radius: float,
                    strength: float) -> None:
        scale = self._frame.scale
        glow = radial(0, 0, radius * scale, [
            (0.0, QColor(255, 250, 232)), (0.45, QColor(255, 214, 120, 217)),
            (1.0, QColor(255, 150, 40, 0)),
        ])
        canvas.save()
        canvas.scale(1.0 / scale, 1.0 / scale)
        for i in range(3):
            turn = QTransform.fromScale(radius * scale, radius * scale)
            turn.rotateRadians(anim.spin * 1.35 + i * math.tau / 3)
            arm = turn.map(_WHIRL_ARM)
            for alpha, width in ((0.34, 7.0), (0.95, 2.0)):
                canvas.setOpacity(alpha * strength)
                canvas.setPen(round_pen(glow, width * scale))
                canvas.drawPolyline(arm)
        canvas.restore()
        canvas.setOpacity(strength)
        disc(canvas, radius * 0.42, radial(0, 0, radius * 0.42, [
            (0.0, QColor(255, 250, 235)), (0.35, QColor(255, 228, 150, 153)),
            (1.0, QColor(255, 190, 90, 0)),
        ]))
        canvas.setOpacity(1.0)

    def _draw_ribbons(self, canvas: QPainter, anim: IconAnimation, radius: float) -> None:
        """The voice, one ribbon per band. Idle they lie nearly still."""
        recording, calm = anim.weights[RECORDING], anim.weights[IDLE] * 0.42
        shown = max(recording, calm)
        if shown <= 0.02:
            return
        # In device pixels: Qt takes twice as long for a wide line it has to
        # scale on the way.
        scale = self._frame.scale
        reach = radius * scale
        stretch = QTransform.fromScale(reach, reach)
        canvas.save()
        canvas.scale(1.0 / scale, 1.0 / scale)
        for i, level in enumerate((anim.low, anim.mid, anim.high)):
            height = reach * (recording * (0.1 + 0.95 * level) + calm * 0.42)
            turns = math.pi * _RIBBON_WAVES[i]
            phase = (-1 if i % 2 else 1) * anim.phase * (1 + i * 0.29) + i * 2
            line = QPolygonF([
                QPointF(x * reach, height * shape * math.sin(x * turns + phase))
                for x, shape in zip(_RIBBON_X, _RIBBON_SHAPE)
            ])
            glow, core = (QBrush(brush) for brush in self._tints.ribbons[i])
            for brush, alpha, width in (
                (glow, 0.34, 4.8),
                (core, 0.95 if recording > calm else 0.665, lerp(1.0, 1.6, recording)),
            ):
                brush.setTransform(stretch)
                canvas.setOpacity(alpha * shown)
                canvas.setPen(round_pen(brush, width * scale))
                canvas.drawPolyline(line)
        canvas.restore()

    def _draw_water(self, canvas: QPainter, anim: IconAnimation, radius: float,
                    strength: float) -> None:
        canvas.setOpacity(strength)
        canvas.setPen(Qt.PenStyle.NoPen)
        canvas.setBrush(QColor(3, 8, 26, 140))
        canvas.drawRect(QRectF(-radius, -radius, 2 * radius, 2 * radius))
        if anim.progress is not None:
            # Below the ball at 0 % and above it at 100 %, or the waves would
            # show a little water in the one and a gap in the other.
            top = (radius * (1.0 - 2.0 * anim.progress)
                   + 2.9 * (1.0 - smoothstep(0.0, 0.05, anim.progress))
                   - 1.5 * smoothstep(0.95, 1.0, anim.progress))
            for lift, alpha, shift in ((-1.4, 0.5, 1.7), (0.0, 1.0, 0.0)):
                surface = [
                    QPointF(x, top + lift + 1.5 * math.sin(x * 0.2 + anim.t * 3.1 + shift))
                    for x in (radius * (i / 12.0 - 1.0) for i in range(25))
                ]
                canvas.setBrush(linear(0, top, 0, radius, [
                    (0.0, color((92, 205, 255), alpha)), (1.0, color((28, 92, 240), alpha)),
                ]))
                canvas.drawPolygon(
                    QPolygonF([QPointF(-radius, radius), *surface, QPointF(radius, radius)])
                )
        canvas.setOpacity(1.0)

    def _draw_glass(self, layer: QPainter) -> None:
        """Dark edge, sheen and the light from below, for the largest ball. The
        clip of the ball gives it its edge."""
        radius = _MAX_RADIUS
        disc(layer, radius + 2, radial(0, 0, radius, [
            (0.0, QColor(0, 0, 0, 0)), (0.7, QColor(0, 0, 0, 0)), (1.0, QColor(2, 3, 14, 122)),
        ]))
        sheen, high = self._tints.sheen, radius * 0.72
        layer.save()
        layer.translate(-radius * 0.08, -radius * 0.52)
        layer.scale(1.0, 0.56)
        disc(layer, high, linear(0, -high, 0, high, [
            (0.0, color(sheen, 0.56)), (0.55, color(sheen, 0.1)), (1.0, color(sheen, 0.0)),
        ]))
        layer.restore()
        disc(layer, radius + 2, radial(radius * 0.25, radius * 0.95, radius * 0.75, [
            (0.0, color(WHITE, 0.26)), (1.0, color(WHITE, 0.0)),
        ]))

    def _draw_sparks(self, canvas: QPainter, anim: IconAnimation, radius: float) -> None:
        shown = (anim.weights[RECORDING] * smoothstep(0.12, 0.5, anim.peak)
                 + anim.weights[PROCESSING] * 0.8)
        if shown <= 0.02:
            return
        canvas.setOpacity(min(1.0, shown))
        for i, (offset, speed, size, seed) in enumerate(_SPARKS):
            angle = anim.spin * speed + offset
            away = min(self._frame.reach - 2.2 * size,
                       radius + 1.5 + 3.0 * (0.5 + 0.5 * math.sin(anim.t * 2.2 + seed)))
            x, y = math.cos(angle) * away, math.sin(angle) * away
            glow, core = self._tints.sparks[i % 4]
            disc(canvas, size * 2.2, glow, x, y)
            disc(canvas, size, core, x, y)
        canvas.setOpacity(1.0)

    def _draw_sweep(self, canvas: QPainter, angle: float, radius: float, strength: float) -> None:
        """A light that runs around the rim: a download of unknown size. Water
        would claim a level."""
        tail = QConicalGradient(CENTER, 0.0)
        for at, alpha in ((0.0, 1.0), (0.4, 0.0), (0.99, 0.0), (1.0, 1.0)):
            tail.setColorAt(at, color((205, 240, 255), alpha))
        radius -= 0.2
        x, y = math.cos(angle) * radius, math.sin(angle) * radius
        canvas.setOpacity(strength)
        ring(canvas, radius, 2.4, QBrush(tail), turn=angle)
        disc(canvas, 3.4, color((92, 205, 255), 0.45), x, y)
        disc(canvas, 1.7, color(WHITE), x, y)
        canvas.setOpacity(1.0)


def _soft_spot(soft: QPainter, brush: QBrush, x: float, y: float, radius: float) -> None:
    soft.setTransform(QTransform(radius, 0, 0, radius, x, y))
    # The brush is empty from 1 on, so a square needs no edge of its own.
    soft.fillRect(QRectF(-1, -1, 2, 2), brush)


def _draw_shade(layer: QPainter) -> None:
    """Dims the lights behind the microphone."""
    disc(layer, 17.0, radial(0, -1, 17, [
        (0.0, QColor(5, 7, 30, 158)), (0.55, QColor(5, 7, 30, 107)), (1.0, QColor(5, 7, 30, 0)),
    ]))


def _draw_mic(layer: QPainter) -> None:
    layer.setPen(Qt.PenStyle.NoPen)
    layer.setBrush(QColor(255, 255, 255))
    layer.drawRoundedRect(QRectF(-4.5, -13.2, 9.0, 15.8), 4.5, 4.5)
    layer.setBrush(Qt.BrushStyle.NoBrush)
    layer.setPen(round_pen(QColor(255, 255, 255), 2.5))
    layer.drawPath(mic_stand(8.3, -2.8, 0.05, 10.2, 10.6, 4.8))
