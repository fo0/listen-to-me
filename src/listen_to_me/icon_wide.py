"""The icon as a bar with text in it (`overlay.shape`): what the styles share.

Laid out in the units of the round styles, 1/64 of the icon size, with the
origin in the top left corner: 192 x 44 with one line, 192 x 64 with two. A
style (`icon_wide_*.py`) draws its body, the voice and the microphone in
`_draw`; the words, the number of a download and the clock go on top here.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

from PySide6.QtCore import QPointF, Qt
from PySide6.QtGui import QColor, QFont, QFontMetricsF, QPainter

from .icon_anim import PROGRESS, IconAnimation, fade, progress_label
from .icon_caption import HINT, LIVE, LOAD, Caption, Words
from .icon_paint import WHITE, Frame, Rgb, color
from .icon_shapes import CARD, LINE

WIDTH = 192.0
HEIGHTS = {LINE: 44.0, CARD: 64.0}

_LEAST_PIXELS = 11.0  # no letter is smaller, however small the icon is
_LINE_FONT, _CARD_FONT, _NUMBER_FONT = 14.0, 13.0, 12.6
_LINE_CLOCK, _CARD_CLOCK = 14.0, 16.0
_LINE_HEIGHT = 1.22
_TITLE = 1.2  # size of the bold line of a card against the one below it
_TITLE_REST = 0.86  # how strong the line below it is
_LONGEST_STEP = 0.1  # s: after a pause the words go on from where they were
_SETTLE_SECONDS = 0.1  # time constant of `ready` and `fill`


@dataclass(frozen=True)
class Ink:
    """How the words of a style look."""

    color: Rgb = WHITE
    weight: QFont.Weight = QFont.Weight.DemiBold
    glow: float = 0.0  # strength of a halo in the same colour around the letters
    shade: float = 0.0  # strength of a dark copy right below them
    waiting: float = 0.72  # how strong they stay while the light passes over them


@dataclass(frozen=True)
class Places:
    """Where things sit in one style and shape, in units."""

    mic: tuple[float, float, float]  # x, y, and its size against the round icon's
    words: tuple[float, float, float]  # left end, right end, middle of the height
    number: float = 0.0  # left end of a download's number on the line
    rest: float = 32.0  # middle of the two lines of a card at rest
    load: float = 32.0  # … and of the two that tell of a download
    # left end, right end, middle, height of what a card shows below the words
    strip: tuple[float, float, float, float] = (0.0, 0.0, 0.0, 0.0)


class WideLook:
    """Painter of one style in one of the wide shapes: `advance` moves it on,
    once per tick, `paint` only draws. A new one starts in the state the
    animation and the caption are in, as if it had been there all along.

    A style names its `INK` and `PLACES` and draws everything but the words in
    `_draw`, from the animation state and the fields below.
    """

    INK = Ink()
    PLACES: dict[str, Places] = {}

    def __init__(self, shape: str, caption: Caption, anim: IconAnimation) -> None:
        self.card = shape == CARD
        self.height = HEIGHTS[shape]
        self.places = self.PLACES[shape]
        self.frame = Frame(WIDTH, self.height, 0.0, 0.0)
        # Both run from 0 to 1 and back, like the weights of the modes.
        self.ready = 0.0  # at rest: a card has room for a large microphone then
        self.fill = 0.0  # nothing to be read: the voice has the words' `room`
        self.words: Words | None = None
        self.clock: str | None = None
        self._caption = caption
        self._at = anim.t
        self._follow(anim, 1.0)

    # ------------------------------------------------------------- for a style

    def _draw(self, canvas: QPainter, anim: IconAnimation) -> None:
        """Draw the body, the voice and the microphone. The words come on top."""
        raise NotImplementedError

    @property
    def room(self) -> tuple[float, float, float]:
        """Left end, right end and middle of the voice in the words' place: the
        clock stands to the right of it."""
        left, right, middle = self.places.words
        size = self._pixels(_CARD_CLOCK if self.card else _LINE_CLOCK, 12.0)
        clock = 1.02 * sum(_cell(sign) for sign in self.clock or "0:00") * size
        return (left - (0.0 if self.card else 1.0), right - clock - 9.0,
                32.0 if self.card else middle)

    # ------------------------------------------------------------ for the icon

    @property
    def moving(self) -> bool:
        """Whether the words are on their way: the icon draws faster then."""
        return False

    def advance(self, anim: IconAnimation) -> None:
        dt = min(max(0.0, anim.t - self._at), _LONGEST_STEP)
        self._at = anim.t
        self._follow(anim, 1.0 - math.exp(-dt / _SETTLE_SECONDS))

    def paint(self, painter: QPainter, width: float, height: float, anim: IconAnimation,
              opacity: float) -> None:
        def draw(canvas: QPainter) -> None:
            self._draw(canvas, anim)
            self._draw_words(canvas, anim)

        self.frame.paint(painter, width, height, opacity, draw)

    # ------------------------------------------------------------------- words

    def _follow(self, anim: IconAnimation, step: float) -> None:
        self.words = self._caption.wanted(anim, self.card)
        self.clock = self._caption.clock_text(anim)
        resting = self.words is not None and self.words.kind == HINT
        self.ready = fade(self.ready, float(resting), step)
        self.fill = fade(self.fill, float(self.words is None), step)

    def _pixels(self, units: float, least: float = _LEAST_PIXELS) -> float:
        """`units`, or what `least` pixels are if that is more."""
        return max(units, least / (self.frame.unit or 1.0))

    def _draw_words(self, canvas: QPainter, anim: IconAnimation) -> None:
        # Still words, cut off where they do not fit: `icon_words.py` is to
        # come and brings the running ones.
        left, right, middle = self.places.words
        ink, words, weights = self.INK, self.words, anim.weights
        size = self._pixels(_CARD_FONT if self.card else _LINE_FONT)
        if words is None:
            clock = self._pixels(_CARD_CLOCK if self.card else _LINE_CLOCK, 12.0)
            _put(canvas, self.frame, self.clock or "", right - 1.0,
                 32.0 if self.card else middle, clock, QFont.Weight.DemiBold, color(ink.color),
                 to_left=True)
        elif self.card and words.title:
            start = left if words.kind == LOAD else self.places.mic[0] + 21.0
            middle = self.places.load if words.kind == LOAD else self.places.rest
            _put(canvas, self.frame, words.title, start, middle - size * _LINE_HEIGHT * 0.52,
                 size * _TITLE, QFont.Weight.Bold, color(ink.color))
            _put(canvas, self.frame, words.text, start, middle + size * _LINE_HEIGHT * 0.56,
                 size, QFont.Weight.Medium, color(ink.color, _TITLE_REST))
        else:
            tail = words.kind == LIVE
            start = left
            if words.kind == LOAD:
                size = self._pixels(_NUMBER_FONT)
                _put(canvas, self.frame, progress_label(anim.progress), self.places.number,
                     middle, size, QFont.Weight.Bold, color(ink.color, weights[PROGRESS]))
                start = self.places.number + 33.0
            _put(canvas, self.frame, words.text, start, middle, size, ink.weight,
                 color(ink.color), room=right - start, tail=tail)


def _cell(sign: str) -> float:
    """Room of one sign of the clock: digits of equal width, so that it does
    not wobble while it counts."""
    return 0.33 if sign == ":" else 0.65


def _put(canvas: QPainter, frame: Frame, text: str, x: float, middle: float, size: float,
         weight: QFont.Weight, ink: QColor, room: float = 0.0, tail: bool = False,
         to_left: bool = False) -> None:
    scale = frame.scale
    font = QFont(canvas.font())
    font.setPixelSize(max(1, round(size * scale)))
    font.setWeight(weight)
    metrics = QFontMetricsF(font)
    if room:
        text = metrics.elidedText(
            text, Qt.TextElideMode.ElideLeft if tail else Qt.TextElideMode.ElideRight,
            room * scale,
        )
    canvas.save()
    canvas.scale(1.0 / scale, 1.0 / scale)
    canvas.setFont(font)
    canvas.setPen(ink)
    start = x * scale - (metrics.horizontalAdvance(text) if to_left else 0.0)
    canvas.drawText(QPointF(start, middle * scale + metrics.capHeight() / 2.0), text)
    canvas.restore()

