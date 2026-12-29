"""Pixels for the wide shapes of the floating icon: a picture that a shape is
filled with, lines that sit on the grid of the screen, and outlines of many
points."""

from __future__ import annotations

import math
import struct
from collections.abc import Callable, Hashable, Sequence

from PySide6.QtCore import QByteArray, QDataStream, QRectF
from PySide6.QtGui import QBrush, QImage, QPainter, QPolygonF, QTransform

from .icon_paint import Frame, painting
from .icon_wide_paint import Bar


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


def polygon(xs: Sequence[float], ys: Sequence[float]) -> QPolygonF:
    """The points `xs`/`ys`. Read from a stream: one `QPointF` after the other
    takes six times as long, which is most of the cost of a line that moves."""
    count = len(xs)
    flat = [0.0] * (2 * count)
    flat[::2], flat[1::2] = xs, ys
    points = QPolygonF()
    QDataStream(QByteArray(struct.pack(f">I{2 * count}d", count, *flat))) >> points
    return points


class Sheet:
    """A picture of its own, `width` x `height` units large, that a shape on
    the canvas is filled with. What ends at the outline of the icon is painted
    here first: one fill has a soft edge for all of it, and costs a fraction of
    painting each part through a clip.

    `density` is its number of pixels per unit, 0 stands for the screen's. A
    picture without any edges looks the same with one, and is cheaper."""

    def __init__(self, width: float, height: float, density: float = 0.0,
                 form: QImage.Format = QImage.Format.Format_ARGB32_Premultiplied) -> None:
        self._width, self._height = width, height
        self._density, self._form = density, form
        self._kept: tuple[float, Hashable] | None = None
        self._image = QImage()

    def picture(self, frame: Frame, draw: Callable[[QPainter], None],
                version: Hashable = None) -> QImage:
        """The picture as `draw` paints it. It is kept until its `version` (None:
        it differs in every frame) or the resolution changes."""
        scale = self._density or frame.scale
        if version is None or self._kept != (scale, version):
            size = (math.ceil(units * scale - 0.001) for units in (self._width, self._height))
            if self._kept is None or self._kept[0] != scale:
                self._image = QImage(*size, self._form)
            self._kept = scale, version
            self._image.fill(0)
            with painting(self._image) as canvas:
                canvas.setRenderHint(QPainter.RenderHint.Antialiasing)
                canvas.scale(scale, scale)
                draw(canvas)
        return self._image

    def brush(self, frame: Frame, draw: Callable[[QPainter], None],
              version: Hashable = None) -> QBrush:
        """The same as a brush for the canvas of `frame`."""
        brush = QBrush(self.picture(frame, draw, version))
        scale = self._density or frame.scale
        brush.setTransform(QTransform.fromScale(1.0 / scale, 1.0 / scale))
        return brush
