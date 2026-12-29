"""The standard style of the floating icon: a microphone in a wavy ring.

A native port of the HTML/SVG animation this design came from (issue #10):
- wavy, irregular ring outline: several overlaid sine harmonics plus a slowly
  drifting random phase jitter, drawn as a smoothed closed Catmull-Rom curve
- three frequency bands (low/mid/high), each cycling through its own 3-hue
  palette; the share each band gets on the ring (QConicalGradient) follows the
  measured band energy — idle the shares shimmer gently on their own, with
  real input the measured distribution takes over
- soft white glow behind the icon; the whole icon pulses with the volume
  (barely when idle, clearly while voice is coming in)

The pixel amplitudes below were tuned on a 160 px canvas and are scaled to the
actual size of the icon.
"""

from __future__ import annotations

import math

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QConicalGradient, QPainter, QPainterPath, QRadialGradient

from .icon_anim import IconAnimation, clamp01, progress_label, smoothstep
from .icon_paint import fit_font, mic_stand, round_pen
from .icons import COLORS

_REFERENCE_SIZE = 160.0  # px canvas the ring/pulse amplitudes were tuned on

_BANDS = (
    # (hues, seconds per hue, speed and phase of the idle shimmer) low to high
    ((250.0, 270.0, 220.0), 19.0, 0.9, 0.4),
    ((150.0, 175.0, 195.0), 23.0, 0.75, 2.5),
    ((20.0, 45.0, 5.0), 27.0, 1.05, 4.8),
)

HARMONICS = (
    # (freq, weight, speed, phase)
    (2, 1.0, 0.45, 0.3),
    (3, 0.8, -0.32, 2.0),
    (5, 0.5, 0.58, 4.1),
    (7, 0.25, -0.7, 1.1),
)
HARMONIC_WEIGHT_SUM = sum(h[1] for h in HARMONICS)
_RING_STEPS = 96


def _cycle_hue(palette: tuple[float, ...], t: float, period: float) -> float:
    """The hue at `t` on the way through the palette, by the shorter arc."""
    pos = (t / period) % len(palette)
    idx = int(pos)
    a, b = palette[idx], palette[(idx + 1) % len(palette)]
    diff = ((b - a + 540.0) % 360.0) - 180.0
    return (a + diff * (pos - idx)) % 360.0


def _ring_points(cx: float, cy: float, base_r: float, amp_scale: float,
                 bulk_rotation: float, t: float, jitter: float) -> list[tuple[float, float]]:
    radii = []
    for i in range(_RING_STEPS):
        angle = (i / _RING_STEPS) * 2.0 * math.pi
        s = 0.0
        for freq, w, speed, phase in HARMONICS:
            s += w * math.sin(freq * angle + t * speed + phase + jitter * freq * 0.25)
        radii.append(base_r + (s / HARMONIC_WEIGHT_SUM) * amp_scale)

    for _ in range(2):
        radii = [
            radii[i - 1] * 0.25 + r * 0.5 + radii[(i + 1) % _RING_STEPS] * 0.25
            for i, r in enumerate(radii)
        ]

    points = []
    for i, r in enumerate(radii):
        angle = (i / _RING_STEPS) * 2.0 * math.pi + bulk_rotation
        points.append((cx + r * math.cos(angle), cy + r * math.sin(angle)))
    return points


def curve_through(points: list[tuple[float, float]]) -> QPainterPath:
    """A Catmull-Rom curve from the second of `points` to the last but one: the
    two at the ends only bend it."""
    path = QPainterPath()
    path.moveTo(*points[1])
    for p0, p1, p2, p3 in zip(points, points[1:], points[2:], points[3:]):
        # Plain numbers: a QPointF each would take four times as long.
        path.cubicTo(p1[0] + (p2[0] - p0[0]) / 6.0, p1[1] + (p2[1] - p0[1]) / 6.0,
                     p2[0] - (p3[0] - p1[0]) / 6.0, p2[1] - (p3[1] - p1[1]) / 6.0, *p2)
    return path


def ring_colors(anim: IconAnimation) -> list[tuple[float, QColor]]:
    """The gradient around the ring: one stretch per band, sharing the ring by
    their energy, with soft transitions in between."""
    t = anim.t
    mix = smoothstep(0.0, 0.12, anim.volume)  # shimmer -> measured

    colors = []
    for (hues, period, speed, phase), energy in zip(_BANDS, (anim.low, anim.mid, anim.high)):
        idle = 52 + 12 * math.sin(t * speed + phase)
        lightness = idle * (1 - mix) + (45 + energy * 30) * mix
        hue = _cycle_hue(hues, t, period)
        colors.append(QColor.fromHslF((hue % 360) / 360.0, 0.75, clamp01(lightness / 100.0)))
    low, mid, high = colors

    idle_amp = 0.06
    share_low_idle = 1.0 / 3.0 + idle_amp * math.sin(t * (2 * math.pi / 15) + 0.4)
    share_mid_idle = 1.0 / 3.0 + idle_amp * math.sin(t * (2 * math.pi / 18) + 2.8)

    eps = 0.08
    raw_low = anim.low + eps
    raw_mid = anim.mid + eps
    raw_high = anim.high + eps
    sum_e = raw_low + raw_mid + raw_high
    share_low = share_low_idle * (1 - mix) + raw_low / sum_e * mix
    share_mid = share_mid_idle * (1 - mix) + raw_mid / sum_e * mix

    b1raw = share_low * 100.0
    b2raw = (share_low + share_mid) * 100.0
    tw = max(1.5, min(9.0, b1raw * 0.4, (b2raw - b1raw) * 0.4, (100.0 - b2raw) * 0.4))
    b1a = max(0.1, b1raw - tw)
    b1b = min(99.8, b1raw + tw)
    b2a = max(b1b + 0.1, b2raw - tw)
    b2b = min(99.9, b2raw + tw)
    wrap_start = min(99.95, 100.0 - tw)
    return [
        (0.0, low),
        (b1a / 100.0, low),
        (b1b / 100.0, mid),
        (b2a / 100.0, mid),
        (b2b / 100.0, high),
        (wrap_start / 100.0, high),
        (1.0, low),
    ]


def draw_microphone(painter: QPainter, unit: float, ink: QColor, least: float = 1.2) -> None:
    """The glyph around the origin, 21 `unit` high, no line thinner than `least`."""
    painter.setPen(Qt.PenStyle.NoPen)
    painter.setBrush(ink)
    painter.drawRoundedRect(
        QRectF(-4 * unit, -11 * unit, 8 * unit, 14 * unit), 4 * unit, 4 * unit
    )
    painter.setPen(round_pen(ink, max(least, unit * 1.6)))
    painter.setBrush(Qt.BrushStyle.NoBrush)
    painter.drawPath(mic_stand(7 * unit, -2 * unit, 0.0, 10 * unit, 10 * unit, 5 * unit))


class StandardLook:
    """Painter of the standard style. The fade goes to every single layer."""

    def paint(self, painter: QPainter, width: float, height: float, anim: IconAnimation,
              opacity: float) -> None:
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setOpacity(opacity)

        cx, cy = width / 2.0, height / 2.0
        size = min(width, height) or _REFERENCE_SIZE
        if anim.recording:
            scale = 1.0 + anim.volume * 0.253
        else:
            scale = 1.0 + 0.015 * math.sin(anim.t * 1.3)
        painter.translate(cx, cy)
        painter.scale(scale, scale)
        painter.translate(-cx, -cy)

        self._paint_glow(painter, cx, cy, size)
        self._paint_ring(painter, cx, cy, size, scale, anim, opacity)
        if anim.progress_active:
            self._paint_progress(painter, cx, cy, size, anim)
        else:
            self._paint_mic(painter, cx, cy, size, anim)

    def _paint_glow(self, painter: QPainter, cx: float, cy: float, size: float) -> None:
        glow_r = size * 0.34
        halo = QRadialGradient(QPointF(cx, cy), glow_r)
        halo.setColorAt(0.0, QColor(15, 18, 28, 36))
        halo.setColorAt(0.62, QColor(15, 18, 28, 22))
        halo.setColorAt(0.88, QColor(15, 18, 28, 0))
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(halo)
        painter.drawEllipse(QPointF(cx, cy), glow_r, glow_r)

        glow = QRadialGradient(QPointF(cx, cy), size * 0.325)
        glow.setColorAt(0.0, QColor(255, 255, 255, 71))
        glow.setColorAt(0.45, QColor(255, 255, 255, 26))
        glow.setColorAt(0.72, QColor(255, 255, 255, 0))
        painter.setBrush(glow)
        painter.drawEllipse(QPointF(cx, cy), size * 0.325, size * 0.325)

    def _paint_ring(self, painter: QPainter, cx: float, cy: float, size: float, scale: float,
                    anim: IconAnimation, opacity: float) -> None:
        t = anim.t
        size_scale = size / _REFERENCE_SIZE
        ring_width = max(2.0, size * 0.019)
        base_r = size * 0.275
        if anim.recording:
            noise = (math.sin(t * 0.37) * 0.5 + math.sin(t * 0.71 + 1.3) * 0.3
                     + math.sin(t * 1.53 + 2.1) * 0.2)
            amp_scale = 5.0 + anim.volume * 16.0 * (0.75 + 0.25 * (noise + 1.0))
        else:
            amp_scale = 3.0
        # Cap the deflection so ring + volume pulse + pen never leave the
        # widget — at full volume the tuned amplitudes would otherwise clip a
        # couple of pixels at the window edge.
        max_amp = (min(cx, cy) - ring_width / 2.0 - 0.5) / scale - base_r
        amp_scale = min(amp_scale * size_scale, max(0.0, max_amp))
        points = _ring_points(cx, cy, base_r, amp_scale, t * 0.28, t, anim.jitter)
        path = curve_through([points[-1], *points, *points[:2]])
        path.closeSubpath()

        # Subtle dark backing stroke keeps the coloured ring crisp over
        # bright white applications without looking heavy on dark ones.
        painter.setPen(round_pen(QColor(16, 18, 24, 88), ring_width + 2.0))
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawPath(path)

        gradient = QConicalGradient(QPointF(cx, cy), t * 40.0)
        for pos, color in ring_colors(anim):
            gradient.setColorAt(clamp01(pos), color)
        painter.setPen(round_pen(gradient, ring_width))
        painter.setOpacity(0.95 * opacity)
        painter.drawPath(path)
        painter.setOpacity(opacity)

    def _paint_progress(self, painter: QPainter, cx: float, cy: float, size: float,
                        anim: IconAnimation) -> None:
        """Draw the download state over the ring: a track with a progress arc
        in the app colour, and the percentage on a dark plate in the middle.

        The plate replaces the mic glyph rather than sharing the space with it:
        the whole icon is 64 px, and a number squeezed in beside a microphone
        is unreadable at that size while the ring, the glow and the pulse
        already say which app this is.
        """
        track_r = size * 0.325
        width = max(3.0, size * 0.055)
        rect = QRectF(cx - track_r, cy - track_r, track_r * 2, track_r * 2)

        # Dark-alpha backing keeps the track visible over bright white windows
        # while staying subtle on dark desktops.
        painter.setPen(round_pen(QColor(20, 22, 30, 110), width + 2.0))
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawEllipse(rect)
        painter.setPen(round_pen(QColor(255, 255, 255, 68), width))
        painter.drawEllipse(rect)

        painter.setPen(round_pen(QColor(COLORS["app"]), width))
        # Qt angles are 1/16°, counter-clockwise from 3 o'clock: start at 12
        # o'clock (90°) and sweep negative so the arc grows clockwise, the way
        # every other progress ring does.
        if anim.progress is None:
            # Unknown total: a sweep that circles instead of a bar that lies.
            start = 90.0 - (anim.t * 40.0 * 2.0) % 360.0
            painter.drawArc(rect, int(start * 16), int(-90 * 16))
        elif anim.progress > 0:
            painter.drawArc(rect, int(90 * 16), int(-360 * anim.progress * 16))

        plate_r = track_r - width * 0.75
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(28, 28, 30))
        painter.drawEllipse(QPointF(cx, cy), plate_r, plate_r)

        text = progress_label(anim.progress)
        painter.setFont(fit_font(painter.font(), text, max(6, int(size * 0.26)), plate_r * 1.8))
        painter.setPen(QColor(242, 242, 242))
        painter.drawText(
            QRectF(cx - plate_r, cy - plate_r, plate_r * 2, plate_r * 2),
            int(Qt.AlignmentFlag.AlignCenter),
            text,
        )

    def _paint_mic(self, painter: QPainter, cx: float, cy: float, size: float,
                   anim: IconAnimation) -> None:
        mic_r = size * 0.2
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(28, 28, 30))
        painter.drawEllipse(QPointF(cx, cy), mic_r, mic_r)
        painter.setPen(round_pen(QColor(58, 58, 60), 1.0))
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawEllipse(QPointF(cx, cy), mic_r, mic_r)

        # Tint the mic glyph per state: yellow while transcribing, red while
        # recording (mirrors the tray/icon COLORS), plain white when idle.
        if anim.processing:
            glyph_color = QColor(COLORS["processing"])
        elif anim.recording:
            glyph_color = QColor(COLORS["recording"])
        else:
            glyph_color = QColor(242, 242, 242)
        painter.translate(cx, cy)
        draw_microphone(painter, mic_r / 12.0, glyph_color)
        painter.translate(-cx, -cy)
