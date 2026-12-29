"""How the letters on the wide icon shapes look: the ink of a style, pictures of
letters in device pixels, and the numbers that count on the icon."""

from __future__ import annotations

import math
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from typing import NamedTuple

from PySide6.QtCore import QPointF, Qt
from PySide6.QtGui import QColor, QFont, QFontMetricsF, QImage, QPainter

from .icon_paint import WHITE, Rgb, color, painting

BLEED = 1.5  # units around the letters: a halo and round letters reach out that far
_HALO = 2.6  # width in units of the line around the letters that makes the halo
_SHADE_DROP = 0.8  # units the dark copy lies below the letters
_SHADE: Rgb = (3.0, 4.0, 14.0)


@dataclass(frozen=True)
class Ink:
    """How the words of a style look."""

    color: Rgb = WHITE
    weight: QFont.Weight = QFont.Weight.DemiBold
    glow: float = 0.0  # strength of a halo in the same colour around the letters
    shade: float = 0.0  # strength of a dark copy right below them
    waiting: float = 0.72  # how strong they stay while the light passes over them


class Grid(NamedTuple):
    """The pixels a text is set for. Known once the icon was painted, and
    another one on a screen with another scaling."""

    font: QFont  # only its family counts
    unit: float  # widget pixels per unit
    scale: float  # device pixels per unit

    def pixels(self, units: float, least: float) -> int:
        """Size of letters in device pixels: `units`, but at least `least`
        pixels as the widget counts them."""
        return max(math.ceil(least * self.scale / self.unit - 0.001), round(units * self.scale))

    def letters(self, pixels: int, weight: QFont.Weight) -> QFont:
        font = QFont(self.font)
        font.setPixelSize(pixels)
        font.setWeight(weight)
        return font


def blank(width: int, height: int) -> QImage:
    """An empty picture in device pixels."""
    image = QImage(max(1, width), max(1, height), QImage.Format.Format_ARGB32_Premultiplied)
    image.fill(Qt.GlobalColor.transparent)
    return image


def _tinted(letters: QImage, spots: Iterable[tuple[int, int]], tint: QColor) -> QImage:
    """Copies of `letters` at `spots`, all in one colour."""
    image = blank(letters.width(), letters.height())
    with painting(image) as painter:
        for x, y in spots:
            painter.drawImage(x, y, letters)
        painter.setCompositionMode(QPainter.CompositionMode.CompositionMode_SourceIn)
        painter.fillRect(image.rect(), tint)
    return image


def printed(width: int, height: int, scale: float, ink: Ink,
            write: Callable[[QPainter], None]) -> QImage:
    """A picture of what `write` writes, in the ink of the style with all that
    lies behind the letters."""
    letters = blank(width, height)
    with painting(letters) as painter:
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(color(ink.color))
        write(painter)
    behind = []
    if ink.glow:
        # The letters shifted all round, which looks like a line around them
        # and takes a twentieth of the time.
        reach = _HALO / 2.0 * scale
        count = max(8, math.ceil(math.pi * reach))
        turns = (i * math.tau / count for i in range(count))
        ring = [(round(reach * math.cos(turn)), round(reach * math.sin(turn))) for turn in turns]
        behind.append(_tinted(letters, ring, color(ink.color, ink.glow)))
    if ink.shade:
        drop = max(1, round(_SHADE_DROP * scale))
        behind.append(_tinted(letters, [(0, drop)], color(_SHADE, ink.shade)))
    if behind:
        with painting(letters) as painter:
            painter.setCompositionMode(QPainter.CompositionMode.CompositionMode_DestinationOver)
            for image in behind:
                painter.drawImage(0, 0, image)
    return letters


class Number:
    """A clock or a percentage in letters of `size` units, at least `least` px.
    Its digits stand in cells of equal width, so that it does not wobble while
    it counts. `fit` comes before anything else."""

    def __init__(self, ink: Ink, size: float, least: float, weight: QFont.Weight,
                 text: str = "") -> None:
        self.text = text
        self._ink, self._size, self._least, self._weight = ink, size, least, weight
        self._drawn: str | None = None  # what is in the picture
        self._picture = QImage()

    def fit(self, grid: Grid) -> None:
        self._scale, self._drawn = grid.scale, None
        self._font = grid.letters(grid.pixels(self._size, self._least), self._weight)
        self._metrics = QFontMetricsF(self._font)
        self._cell = round(max(map(self._metrics.horizontalAdvance, "0123456789")))
        self._bleed = math.ceil(BLEED * grid.scale)
        self._above = math.ceil(self._metrics.ascent()) + self._bleed

    def _room(self, sign: str) -> int:
        if sign.isdigit():
            return self._cell
        return round(self._metrics.horizontalAdvance(sign) * (1.15 if sign == ":" else 1.0))

    def width(self, text: str | None = None) -> float:
        """How many units it takes, or another `text` in its place."""
        return sum(map(self._room, self.text if text is None else text)) / self._scale

    def draw(self, canvas: QPainter, left: float, middle: float, opacity: float,
             seen: float = 0.0) -> None:
        """Paint it from `left` on, in units, on a canvas that counts in device
        pixels, and only what is right of `seen`."""
        if not self.text or opacity <= 0.0:
            return
        if self.text != self._drawn:
            self._drawn, self._picture = self.text, self._printed()
        x = round(left * self._scale) - self._bleed
        y = round(middle * self._scale + self._metrics.capHeight() / 2.0) - self._above
        hidden = max(0, round(seen * self._scale) - x)
        canvas.setOpacity(opacity)
        canvas.drawImage(x + hidden, y, self._picture, hidden, 0)

    def _printed(self) -> QImage:
        spots, x = [], self._bleed
        for sign in self.text:
            room = self._room(sign)
            aside = (room - self._metrics.horizontalAdvance(sign)) / 2.0
            spots.append((QPointF(x + aside, self._above), sign))
            x += room

        def write(painter: QPainter) -> None:
            painter.setFont(self._font)
            for spot, sign in spots:
                painter.drawText(spot, sign)

        height = self._above + math.ceil(self._metrics.descent()) + self._bleed
        return printed(x + self._bleed, height, self._scale, self._ink, write)
