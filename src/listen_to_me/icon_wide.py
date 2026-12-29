"""The icon as a bar with text in it (`overlay.shape`): what the styles share.

Laid out in the units of the round styles, 1/64 of the icon size, with the
origin in the top left corner: 192 x 44 with one line, 192 x 64 with two. A
style (`icon_wide_*.py`) draws its body, the voice and the microphone in
`_draw`; the words, the number of a download and the clock go on top here.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

from PySide6.QtGui import QPainter

from .icon_anim import IconAnimation, fade
from .icon_caption import HINT, Caption
from .icon_paint import Frame
from .icon_shapes import CARD, LINE
from .icon_words import BEFORE_CLOCK, RunningWords
from .icon_words_print import Ink  # the styles take it from here

WIDTH = 192.0
HEIGHTS = {LINE: 44.0, CARD: 64.0}

_LONGEST_STEP = 0.1  # s: after a pause everything goes on from where it was
_SETTLE_SECONDS = 0.1  # time constant of `ready` and `fill`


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
        self._words = RunningWords(caption, self.INK, self.places, self.card, anim)
        self._at = anim.t
        self._follow(1.0)

    # ------------------------------------------------------------- for a style

    def _draw(self, canvas: QPainter, anim: IconAnimation) -> None:
        """Draw the body, the voice and the microphone. The words come on top."""
        raise NotImplementedError

    @property
    def room(self) -> tuple[float, float, float]:
        """Left end, right end and middle of the voice in the words' place: the
        clock stands to the right of it."""
        left, right, middle = self.places.words
        right -= self._words.clock_width + BEFORE_CLOCK
        return (left, right, 32.0) if self.card else (left - 1.0, right, middle)

    @property
    def making_way(self) -> float:
        """From 0 to 1 like `fill` but ahead of it: how far the voice of a card,
        which goes up from the strip below the words to their `room`, has left
        the place of the clock. That comes after it."""
        return 1.0 - (1.0 - self.fill) ** 3

    # ------------------------------------------------------------ for the icon

    @property
    def moving(self) -> bool:
        """Whether the words are on their way: the icon draws faster then."""
        return self._words.moving

    def advance(self, anim: IconAnimation) -> None:
        # The clock of the checks can be set back.
        dt = min(max(0.0, anim.t - self._at), _LONGEST_STEP)
        self._at = anim.t
        self._words.advance(anim, dt, self.fill)
        self._follow(1.0 - math.exp(-dt / _SETTLE_SECONDS))

    def _follow(self, step: float) -> None:
        self.ready = fade(self.ready, float(self._words.kind == HINT), step)
        self.fill = fade(self.fill, float(self._words.kind is None), step)

    def paint(self, painter: QPainter, width: float, height: float, anim: IconAnimation,
              opacity: float) -> None:
        def draw(canvas: QPainter) -> None:
            self._words.fit(canvas.font(), self.frame.unit, self.frame.scale)
            self._draw(canvas, anim)
            self._words.draw(canvas, anim.t, self.fill)

        self.frame.paint(painter, width, height, opacity, draw)
