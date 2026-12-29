"""The classic style of the floating icon: a studio microphone on a spun-metal
knob, with a ring of LEDs around it that shows the level.

Everything but the LEDs, the red rim and the glow of a take looks the same in
every frame and is kept as a picture.
"""

from __future__ import annotations

import math

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import (
    QColor,
    QConicalGradient,
    QPainter,
    QPainterPath,
    QPainterPathStroker,
    QPen,
)

from .icon_anim import (
    IDLE,
    PROCESSING,
    PROGRESS,
    RECORDING,
    IconAnimation,
    clamp01,
    progress_label,
    smoothstep,
)
from .icon_paint import (
    WHITE,
    Frame,
    Rgb,
    by_mode,
    color,
    disc,
    linear,
    mic_stand,
    mix,
    per_mode,
    radial,
    rgb,
    ring,
    round_pen,
)

_FIT = 0.94  # keeps the soft shadow around the knob inside the icon
GLYPH = per_mode("#eef0f4", "#ff5a5c", "#ffb43a", "#eef0f4")

_LEDS = 24
_STEP = math.tau / _LEDS
GREEN, YELLOW, RED = rgb("#35d07f"), rgb("#ffc233"), rgb("#ff4a4f")
IDLE_LIGHT, AMBER, BLUE = rgb("#b9cdf0"), rgb("#ffae33"), rgb("#4a9bff")


def _arc_shape(radius: float, angle: float, half: float, width: float) -> QPainterPath:
    """A piece of a ring as an area. Filling it takes half as long as drawing
    the arc with a pen, 72 times per frame."""
    box = QRectF(-radius, -radius, 2 * radius, 2 * radius)
    start, sweep = math.degrees(-angle - half), math.degrees(2 * half)
    line = QPainterPath()
    line.arcMoveTo(box, start)
    line.arcTo(box, start, sweep)
    pen = QPainterPathStroker()
    pen.setCapStyle(Qt.PenCapStyle.FlatCap)
    pen.setWidth(width)
    pen.setCurveThreshold(0.02)
    return pen.createStroke(line)


class _Led:
    """One light: where it sits and what it is made of."""

    def __init__(self, index: int) -> None:
        self.angle = math.tau / 4 + (index + 0.5) * _STEP  # from the bottom, clockwise
        # Level it stands for: grows from the bottom up on both sides.
        self.height = min(index, _LEDS - 1 - index) / (_LEDS / 2 - 1)
        self.heat = GREEN if self.height < 0.55 else YELLOW if self.height < 0.8 else RED
        # Share of a download it stands for, clockwise from the top.
        self.share = (self.angle + math.tau / 4) % math.tau / math.tau
        half = _STEP * 0.35
        self.glow = _arc_shape(25.1, self.angle, half * 1.25, 6.0)
        self.body = _arc_shape(25.1, self.angle, half, 3.7)
        self.shine = _arc_shape(25.6, self.angle, half * 0.7, 1.1)


def meter_level(loudness: float) -> float:
    """How far up a chain of LEDs is lit: soft speech is to show too."""
    return clamp01(loudness ** 0.72 * 1.12)


def _comet(angle: float, head: float) -> float:
    """How bright a light at `angle` is in the tail behind `head`."""
    return (1.0 - (head - angle) % math.tau / math.tau) ** 3.2


def draw_microphone(layer: QPainter, tint: Rgb, scale: float) -> None:
    """The microphone around the origin; `scale` is device pixels per unit."""
    layer.translate(0.0, -0.9)
    shadow, dark = QColor(0, 0, 0, 115), color(mix(tint, (20, 22, 28), 0.34))
    stand = mic_stand(9.0, -1.2, 0.12, 12.6, 12.8, 5.4)
    layer.setBrush(Qt.BrushStyle.NoBrush)
    for pen in (round_pen(shadow, 4.2), round_pen(color(tint), 2.3)):
        layer.setPen(pen)
        layer.drawPath(stand)
    layer.setPen(Qt.PenStyle.NoPen)
    layer.setBrush(shadow)
    layer.drawRoundedRect(QRectF(-5.6, -14.4, 11.2, 19.0), 5.6, 5.6)
    body = QPainterPath()
    body.addRoundedRect(QRectF(-5.0, -13.8, 10.0, 17.8), 5.0, 5.0)
    layer.fillPath(body, linear(-5.4, 0, 5.4, 0, [
        (0.0, dark), (0.32, color(mix(tint, WHITE, 0.55))), (0.62, color(tint)), (1.0, dark),
    ]))
    # The slots of the grille. Four of them run into each other on a small icon.
    small = scale < 56.0 / 64.0
    layer.setClipPath(body)
    layer.setPen(QPen(QColor(12, 14, 18, 140), 1.3 if small else 1.1,
                      Qt.PenStyle.SolidLine, Qt.PenCapStyle.FlatCap))
    for y in (-9.6, -6.4, -3.2) if small else (-10.6, -8.1, -5.6, -3.1):
        layer.drawLine(QPointF(-5.0, y), QPointF(5.0, y))


class ClassicLook:
    def __init__(self) -> None:
        self._frame = Frame()
        self._leds = [_Led(i) for i in range(_LEDS)]

    def paint(self, painter: QPainter, width: float, height: float, anim: IconAnimation,
              opacity: float) -> None:
        self._frame.paint(painter, width, height, opacity, lambda canvas: self._draw(canvas, anim))

    def _draw(self, canvas: QPainter, anim: IconAnimation) -> None:
        frame, weights = self._frame, anim.weights
        canvas.scale(_FIT, _FIT)
        frame.layer(canvas, "knob", None, self._draw_knob)
        take = anim.outside[RECORDING]
        if take > 0.02:
            ring(canvas, 29.0, 1.3, color((255, 74, 79), 0.95 * take))
        self._draw_leds(canvas, anim)

        tint, progress = by_mode(weights, GLYPH), weights[PROGRESS]
        # Under a download the glow is all that moves with the voice.
        hot = (take * (0.35 + (0.5 + 0.4 * progress) * anim.volume)
               + weights[PROCESSING] * 0.35)
        if hot > 0.01:
            glow = by_mode(anim.outside, GLYPH)
            disc(canvas, 20.0, radial(0, -1, 20, [
                (0.0, color(glow, 0.5 * hot)), (1.0, color(glow, 0.0)),
            ]))
        if progress < 0.98:
            def draw_mic(layer: QPainter) -> None:
                layer.scale(_FIT, _FIT)
                draw_microphone(layer, tint, frame.scale)

            frame.layer(canvas, "mic", tint, draw_mic, 1.0 - progress)
        if progress > 0.02:
            frame.number(canvas, progress_label(anim.progress), 15 * _FIT, 33 * _FIT, progress)

    def _draw_leds(self, canvas: QPainter, anim: IconAnimation) -> None:
        weights = anim.weights
        idle, recording = weights[IDLE], weights[RECORDING]
        processing, progress = weights[PROCESSING], weights[PROGRESS]
        level, peak = meter_level(anim.volume), meter_level(anim.peak)
        gap = 2.0 / _LEDS
        for led in self._leds:
            light: list[tuple[Rgb, float]] = []
            if idle > 0.01:
                wave = (0.5 + 0.5 * math.cos(led.angle - anim.t * 0.9)) ** 2
                light.append((IDLE_LIGHT, idle * (0.3 + 0.24 * wave)))
            if recording > 0.01:
                lit = smoothstep(led.height - gap * 0.6, led.height + gap * 0.6, level)
                if peak > 0.12 and abs(peak - led.height) < gap * 0.55:
                    lit = max(lit, 0.85)  # the held peak: one light that stays behind
                light.append((led.heat, recording * lit))
            if processing > 0.01:
                light.append((AMBER, processing * _comet(led.angle, anim.spin * 0.9)))
            if progress > 0.01:
                if anim.progress is None:
                    lit = _comet(led.angle, anim.sweep)
                else:
                    # A little beyond both ends, so that nothing glows at 0 %
                    # and the last light is on at 100 %.
                    done = anim.progress * 1.03 - 0.02
                    lit = smoothstep(led.share - 0.03, led.share + 0.012, done)
                light.append((BLUE, progress * lit))
            strength = sum(share for _tint, share in light)
            if strength > 0.02:
                tint = tuple(
                    sum(c[i] * share for c, share in light) / strength for i in range(3)
                )
                strength = min(1.0, strength)
                canvas.fillPath(led.glow, color(tint, 0.22 * strength))
                canvas.fillPath(led.body, color(tint, strength))
                canvas.fillPath(led.shine, color(mix(tint, WHITE, 0.65), 0.75 * strength))

    def _draw_knob(self, layer: QPainter) -> None:
        layer.scale(_FIT, _FIT)
        disc(layer, 32.0, radial(0, 0.8, 31.2, [
            (0.0, QColor(0, 0, 0, 128)), (0.9, QColor(0, 0, 0, 115)), (1.0, QColor(0, 0, 0, 0)),
        ]))
        disc(layer, 29.6, linear(0, -30, 0, 30, [
            (0.0, QColor("#4a4e58")), (0.5, QColor("#24262c")), (1.0, QColor("#111216")),
        ]))
        ring(layer, 29.2, 0.8, linear(0, -30, 0, 30, [
            (0.0, color(WHITE, 0.5)), (0.45, color(WHITE, 0.06)), (1.0, color(WHITE, 0.12)),
        ]))
        ring(layer, 25.1, 6.2, QColor("#090a0c"))
        for led in self._leds:
            layer.fillPath(led.body, QColor("#23262d"))

        disc(layer, 21.4, linear(0, -21, 0, 21, [
            (0.0, QColor("#3d4048")), (1.0, QColor("#17181c")),
        ]))
        # Light on spun metal: brighter in the directions the grooves reflect.
        metal = QConicalGradient(QPointF(0, 0), math.degrees(0.5))
        for turn, alpha in ((0.0, 0.17), (0.13, 0.02), (0.25, 0.1), (0.37, 0.02), (0.5, 0.17),
                            (0.63, 0.02), (0.75, 0.1), (0.87, 0.02), (1.0, 0.17)):
            metal.setColorAt(1.0 - turn, color(WHITE, alpha))
        disc(layer, 21.4, metal)
        ring(layer, 21.0, 0.8, linear(0, -21, 0, 21, [
            (0.0, color(WHITE, 0.42)), (0.5, color(WHITE, 0.05)), (1.0, QColor(0, 0, 0, 128)),
        ]))
