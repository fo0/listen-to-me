"""Puts lines of text together in one picture while they move, fade and leave
through a soft end. Everything in device pixels."""

from __future__ import annotations

import math
from collections.abc import Iterable
from typing import NamedTuple

from PySide6.QtCore import QRect, Qt
from PySide6.QtGui import QColor, QImage, QPainter

from .icon_paint import linear, painting
from .icon_words_print import blank
from .icon_words_type import Line

_MODES = QPainter.CompositionMode


class Piece(NamedTuple):
    """Part of a line: the pixels `near` to `far` of it, the point the line is
    counted from at `x`, its baseline at `y`."""

    line: Line
    near: int
    far: int
    x: float
    y: float
    strength: float


class Stage:
    """A picture of `width` x `height`. Nothing is drawn beyond it."""

    def __init__(self, width: int, height: int) -> None:
        self.image = blank(width, height)
        self._bench = QImage()  # where a piece is made that moves or fades

    def show(self, pieces: Iterable[Piece]) -> None:
        self.image.fill(Qt.GlobalColor.transparent)
        with painting(self.image) as view:
            # Words that take the place of others may lie on them for a moment.
            # Added up, the letters both have in common keep their brightness.
            view.setCompositionMode(_MODES.CompositionMode_Plus)
            for piece in pieces:
                self._put(view, *piece)

    def rest(self) -> None:
        """Nothing moves any more: only the picture itself is needed."""
        self._bench = QImage()

    def _put(self, view: QPainter, line: Line, near: int, far: int, x: float, y: float,
             strength: float) -> None:
        near = max(near, math.floor(-x) - 1)
        far = min(far, math.ceil(self.image.width() - x) + 1)
        if near >= far or strength <= 0.0:
            return
        picture, start = line.picture(near, far)
        source = QRect(near - start, 0, far - near, picture.height())
        x, y = x + near, y - line.above
        left, top = math.floor(x), math.floor(y)
        right, low = x - left, y - top
        if strength >= 1.0 and not right and not low:
            view.drawImage(left, top, picture, *source.getRect())
            return
        # Between two pixels: a mean of the picture on either side.
        around = [
            (across, down, share)
            for across, k in ((0, 1.0 - right), (1, right))
            for down, share in ((0, k * (1.0 - low)), (1, k * low))
            if share > 0.002
        ]
        area = QRect(0, 0, source.width() + 1, source.height() + 1)
        if self._bench.width() < area.width() or self._bench.height() < area.height():
            self._bench = blank(area.width(), area.height())
        with painting(self._bench) as bench:
            bench.setCompositionMode(_MODES.CompositionMode_Source)
            bench.fillRect(area, Qt.GlobalColor.transparent)
            total = 1.0 - strength  # what stays of the empty ground
            for across, down, share in around:
                total += share * strength
                bench.setOpacity(share * strength / total)
                bench.drawImage(across, down, picture, *source.getRect())
        view.drawImage(left, top, self._bench, *area.getRect())

    def soften(self, left: float, right: float, fade: float, soft: tuple[float, float]) -> None:
        """Let the picture run out softly at `left` and `right`, over `fade`
        pixels and as far as `soft` says for either end (0-1)."""
        if not any(soft):
            return
        fade = min(fade, (right - left) / 2.0)
        height = self.image.height()
        with painting(self.image) as view:
            view.setCompositionMode(_MODES.CompositionMode_DestinationIn)
            for end, inwards, much in ((left, fade, soft[0]), (right, -fade, soft[1])):
                if much:
                    stops = [(0.0, veil(1.0 - much)), (1.0, veil(1.0))]
                    rim = 0 if inwards > 0 else self.image.width()
                    edges = sorted((rim, round(end + inwards)))
                    view.fillRect(edges[0], 0, edges[1] - edges[0], height,
                                  linear(end, 0, end + inwards, 0, stops))


def veil(strength: float) -> QColor:
    """What leaves that much of a picture with `DestinationIn`."""
    return QColor(0, 0, 0, round(255 * strength))
