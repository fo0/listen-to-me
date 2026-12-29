"""Drawing helpers the styles of the floating icon share.

The styles other than the standard one draw on a canvas of 64 x 64 units with
the origin in the middle, whatever the size of the icon on the screen is; the
wide shapes (`icon_wide.py`) use the same units on a longer canvas. `Frame`
provides that canvas and keeps the layers that look the same in every frame, so
that only what really moves is drawn 30 to 60 times a second.
"""

from __future__ import annotations

import math
from collections.abc import Callable, Hashable, Iterable, Iterator
from contextlib import contextmanager

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import (
    QBrush,
    QColor,
    QFont,
    QFontMetrics,
    QFontMetricsF,
    QGradient,
    QImage,
    QLinearGradient,
    QPaintDevice,
    QPainter,
    QPainterPath,
    QPen,
    QRadialGradient,
)

from .icon_anim import MODES

UNITS = 64.0  # edge of the canvas the styles are drawn on
CENTER = QPointF(0.0, 0.0)

Rgb = tuple[float, float, float]
Stops = Iterable[tuple[float, QColor]]
WHITE: Rgb = (255.0, 255.0, 255.0)

# ------------------------------------------------------------------- colours


def rgb(value: str) -> Rgb:
    """A "#rrggbb" colour as numbers that can be mixed."""
    return tuple(float(int(value[i:i + 2], 16)) for i in (1, 3, 5))


def mix(a: Rgb, b: Rgb, k: float) -> Rgb:
    return tuple(x + (y - x) * k for x, y in zip(a, b))


def color(c: Rgb, alpha: float = 1.0) -> QColor:
    return QColor(*(int(v + 0.5) for v in c), int(max(0.0, min(1.0, alpha)) * 255 + 0.5))


def per_mode(idle: str, recording: str, processing: str, progress: str) -> dict[str, Rgb]:
    """One colour per mode, for `by_mode`."""
    return dict(zip(MODES, map(rgb, (idle, recording, processing, progress))))


def by_mode(weights: dict[str, float], colors: dict[str, Rgb]) -> Rgb:
    """The colour between two modes while they cross-fade."""
    total = sum(weights.values()) or 1.0
    return tuple(
        sum(weights[mode] * colors[mode][i] for mode in MODES) / total for i in range(3)
    )


# --------------------------------------------------------- painters and strokes


@contextmanager
def painting(device: QPaintDevice) -> Iterator[QPainter]:
    """A painter on `device` that is closed whatever happens: one that is still
    open when its device goes takes the whole process down, so not even an
    error in a style may leave one."""
    painter = QPainter(device)
    try:
        yield painter
    finally:
        painter.end()


def _filled(gradient: QGradient, stops: Stops) -> QBrush:
    # setStops() instead of setColorAt(): the latter sorts the colours in one
    # at a time, which is most of the cost of a small gradient.
    gradient.setStops(list(stops))
    return QBrush(gradient)


def radial(x: float, y: float, radius: float, stops: Stops) -> QBrush:
    return _filled(QRadialGradient(QPointF(x, y), radius), stops)


def linear(x0: float, y0: float, x1: float, y1: float, stops: Stops) -> QBrush:
    return _filled(QLinearGradient(x0, y0, x1, y1), stops)


def disc(painter: QPainter, radius: float, brush: QBrush | QColor,
         x: float = 0.0, y: float = 0.0) -> None:
    painter.setPen(Qt.PenStyle.NoPen)
    painter.setBrush(brush)
    painter.drawEllipse(QPointF(x, y), radius, radius)


def round_pen(ink: QBrush | QColor, width: float) -> QPen:
    return QPen(QBrush(ink), width, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap,
                Qt.PenJoinStyle.RoundJoin)


def ring(painter: QPainter, radius: float, width: float, ink: QBrush | QColor,
         turn: float = 0.0) -> None:
    """A circle around the middle; `turn` (rad, clockwise) moves the colours of
    a conical gradient without making a new one for every frame."""
    painter.save()
    painter.rotate(math.degrees(turn) % 360.0)
    painter.setPen(QPen(QBrush(ink), width))
    painter.setBrush(Qt.BrushStyle.NoBrush)
    painter.drawEllipse(CENTER, radius, radius)
    painter.restore()


def pill(painter: QPainter, x: float, y: float, width: float, height: float) -> None:
    """A bar with round ends around x/y, in the brush that is set."""
    radius = min(width, height) / 2.0
    painter.drawRoundedRect(
        QRectF(x - width / 2.0, y - height / 2.0, width, height), radius, radius
    )


def mic_stand(radius: float, center_y: float, inset: float, stem_end: float,
              foot_y: float, foot: float) -> QPainterPath:
    """The lines under a microphone's capsule: the arc that holds it (short of
    a half circle by `inset` rad at both ends), the stem from its lowest point
    and the foot (0 = none). Three lines of their own, to be stroked and never
    filled: going on from an end of the arc, the stem would cross the glyph."""
    holder = QRectF(-radius, center_y - radius, 2 * radius, 2 * radius)
    start = 180.0 + math.degrees(inset)
    path = QPainterPath()
    path.arcMoveTo(holder, start)
    path.arcTo(holder, start, 180.0 - 2.0 * math.degrees(inset))
    path.moveTo(0.0, center_y + radius)
    path.lineTo(0.0, stem_end)
    if foot:
        path.moveTo(-foot, foot_y)
        path.lineTo(foot, foot_y)
    return path


# ---------------------------------------------------------------- the number


def fit_font(font: QFont, text: str, pixels: int, available: float) -> QFont:
    """`font` in bold, shrunk until `text` fits: "100%" is a third wider than
    "7%", and a clipped number is worse than a small one."""
    font.setBold(True)
    while True:
        font.setPixelSize(pixels)
        if pixels <= 6 or QFontMetrics(font).horizontalAdvance(text) <= available:
            return font
        pixels -= 1


def _draw_number(layer: QPainter, scale: float, text: str, height: float, available: float,
                 shade: float) -> None:
    # The font is chosen in whole pixels: a scaled one would lose its crisp edges.
    layer.scale(1.0 / scale, 1.0 / scale)
    font = fit_font(QFont(layer.font()), text, max(6, int(height * scale)), available * scale)
    metrics = QFontMetricsF(font)
    # Centred by what is seen, not by the line, which keeps room for letters
    # below it. All digits share one height, so the number does not hop while
    # it counts; the dots are centred as dots.
    seen = metrics.tightBoundingRect("0" if text[:1].isdigit() else text)
    start = QPointF(-metrics.horizontalAdvance(text) / 2.0, -seen.center().y())
    if shade:
        outline = QPainterPath()
        outline.addText(start, font, text)
        layer.setBrush(Qt.BrushStyle.NoBrush)
        for width, share in ((5.0, 0.25), (3.4, 0.4), (1.8, 0.6)):  # soft on the outside
            layer.setPen(round_pen(color((0, 0, 0), share * shade), width * scale))
            layer.drawPath(outline)
    layer.setFont(font)
    layer.setPen(color(WHITE))
    layer.drawText(start, text)


# ------------------------------------------------------------------ the frame


class Frame:
    """The canvas of one icon: a picture in device pixels.

    A frame is finished here and then put on the screen in one piece. That is
    what makes the fade of the idle icon right (faded one by one, the layers
    would shine through each other), and it lets every kept layer be copied
    pixel by pixel, which is several times faster than drawing or scaling it.
    """

    def __init__(self, width: float = UNITS, height: float = UNITS,
                 left: float = -UNITS / 2.0, top: float = -UNITS / 2.0) -> None:
        """A canvas of `width` x `height` units whose top left corner is at
        `left`/`top`. Without any: the round icon's, its origin in the middle."""
        self._width, self._height = width, height
        self._left, self._top = left, top
        self.unit = 0.0  # pixels per unit as the widget counts them
        self.scale = 0.0  # device pixels per unit
        # How far from the middle the round icon may be drawn, in units: the
        # outermost pixel stays empty, or it would look cut off.
        self.reach = 0.0
        self._image = QImage()
        self._layers: dict[str, tuple[Hashable, QImage]] = {}

    def paint(self, painter: QPainter, width: float, height: float, opacity: float,
              draw: Callable[[QPainter], None]) -> None:
        """Let `draw` paint the picture, then put it in the middle of
        `width` x `height` with `opacity`."""
        # The edge the round icon would have here, whatever the shape is.
        size = min(width * UNITS / self._width, height * UNITS / self._height)
        # Read from the painter, not from the widget: a picture of the icon can
        # be asked for in another resolution than the screen's.
        ratio = painter.deviceTransform().m11()
        scale = size * ratio / UNITS
        wide, high = (math.ceil(units * scale - 0.001) for units in (self._width, self._height))
        if wide < 1 or high < 1:
            return
        if self.scale != scale:
            # Another size, or a screen with another scaling: every kept layer
            # was made for the old one.
            self.unit, self.scale = size / UNITS, scale
            self.reach = UNITS / 2.0 - 1.0 / self.scale
            self._layers.clear()
            self._image = QImage(wide, high, QImage.Format.Format_ARGB32_Premultiplied)
        self._image.setDevicePixelRatio(1.0)
        self._image.fill(Qt.GlobalColor.transparent)
        self._draw_on(self._image, draw, painter.font())
        self._image.setDevicePixelRatio(ratio)
        painter.setOpacity(opacity)
        painter.drawImage(
            QPointF((width - self._width * size / UNITS) / 2.0,
                    (height - self._height * size / UNITS) / 2.0),
            self._image,
        )

    def _draw_on(self, image: QImage, draw: Callable[[QPainter], None], font: QFont) -> None:
        with painting(image) as canvas:
            canvas.setFont(font)
            canvas.setRenderHint(QPainter.RenderHint.Antialiasing)
            canvas.translate(-self._left * self.scale, -self._top * self.scale)
            canvas.scale(self.scale, self.scale)
            draw(canvas)

    def layer(self, canvas: QPainter, name: str, version: Hashable,
              draw: Callable[[QPainter], None], opacity: float = 1.0, zoom: float = 1.0) -> None:
        """Paint the layer `name`, drawn by `draw` once and kept until its
        `version` or the resolution changes. `zoom` is for soft layers that
        breathe with the icon: a scaled copy loses the crispness of an edge."""
        kept = self._layers.get(name)
        if kept is None or kept[0] != version:
            image = QImage(self._image.size(), self._image.format())
            image.fill(Qt.GlobalColor.transparent)
            self._draw_on(image, draw, canvas.font())
            kept = self._layers[name] = (version, image)
        before = canvas.opacity()
        canvas.setOpacity(before * opacity)
        canvas.setWorldMatrixEnabled(False)
        if zoom == 1.0:
            canvas.drawImage(0, 0, kept[1])
        else:
            shrunk = self.scale * (1.0 - zoom) / 2.0
            canvas.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
            canvas.drawImage(
                QRectF(self._width * shrunk, self._height * shrunk,
                       self._image.width() * zoom, self._image.height() * zoom),
                kept[1],
            )
            canvas.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, False)
        canvas.setWorldMatrixEnabled(True)
        canvas.setOpacity(before)

    def number(self, canvas: QPainter, text: str, height: float, available: float,
               opacity: float = 1.0, shade: float = 0.0) -> None:
        """`text` in white in the middle, at most `height` units high and
        `available` units wide. `shade` (0-1) darkens what is right around it:
        without it the number of a download is hard to read on a light colour."""
        self.layer(
            canvas, "number", (text, canvas.font().key()),
            lambda layer: _draw_number(layer, self.scale, text, height, available, shade), opacity,
        )
