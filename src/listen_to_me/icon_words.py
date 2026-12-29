"""The words on the wide icon shapes: what `Caption` wants to be read, the number
of a download and the clock, and how one thing follows the other.

`RunningWords` is all that `icon_wide.py` needs. A single text with everything
that moves in it is a `Flow` (`icon_words_flow.py`).
"""

from __future__ import annotations

import math
from typing import TYPE_CHECKING

from PySide6.QtCore import QRect
from PySide6.QtGui import QColor, QFont, QFontMetricsF, QImage, QPainter

from .icon_anim import PROCESSING, IconAnimation, fade, smoothstep
from .icon_caption import DONE, HINT, LIVE, LOAD, WORK, Caption, Words
from .icon_paint import linear, painting
from .icon_words_flow import READ, STILL, TAIL, Flow
from .icon_words_page import AROUND, LEAST_LETTERS, LINE_HEIGHT, Slot
from .icon_words_print import BLEED, Grid, Ink, Number, blank
from .icon_words_stage import veil

if TYPE_CHECKING:
    from .icon_wide import Places

_LINE_LETTERS, _CARD_LETTERS, _LOAD_LETTERS = 14.0, 13.0, 12.6
_LINE_CLOCK, _CARD_CLOCK, _LEAST_CLOCK = 14.0, 16.0, 12.0
_TITLE = 1.2  # size of the bold line of a card against the one below it
_BELOW_TITLE = 0.86  # how strong the line below it is
_BESIDE_MIC = 21.0  # units from the middle of a card's microphone to the words
_MUCH_SMALLER = 0.92  # a download's words may shrink to this share of their size
_BESIDE_NUMBER = 4.5  # units between the number of a download and the words
BEFORE_CLOCK = 9.0  # units between the clock and what is left of it, with the one after it

_IN_SECONDS, _OUT_SECONDS, _WAIT_SECONDS = 0.09, 0.05, 0.14  # time constants of the fades
_CLOCK_SECONDS = 0.08  # … and of the clock's room
_IN_THE_WAY = 0.2  # as long as the last text is that strong, the next one waits
_LEAST_COVERED = 2.0  # s a transcript stays at least while a download covers it
# The light that passes over words that are transcribed, in widths of the room:
# how far it goes in a second and in a round, where that starts, and how far the
# light reaches to either side.
_LIGHT_SPEED, _LIGHT_ROUND, _LIGHT_START, _LIGHT_REACH = 0.62, 1.5, -0.25, 0.26


class _Layer:
    """One thing the icon says, from when it comes in until it is gone."""

    def __init__(self, words: Words, ink: Ink, card: bool, settled: bool) -> None:
        self.kind, self.words = words.kind, words
        manner = {LIVE: TAIL, DONE: READ}.get(words.kind, STILL)
        texts = [words.title, words.text] if card and words.kind == HINT else [words.text]
        self.flows = [Flow(manner, text, ink, settled) for text in texts]
        # Of a download, or how long the transcription takes.
        self.number: Number | None = None
        self.number_at = (0.0, 0.0)  # its left end and its middle
        if words.kind == LOAD:
            size = _TITLE * _CARD_LETTERS if card else _LOAD_LETTERS
            self.number = Number(ink, size, LEAST_LETTERS, QFont.Weight.Bold, words.title)
        elif words.kind == WORK:
            self.number = Number(ink, _LINE_CLOCK, _LEAST_CLOCK, QFont.Weight.DemiBold)
        self.out = False
        self.strength = float(settled)
        self.number_strength = float(words.kind == LOAD)
        self.waiting = float(words.kind == WORK)  # how much the light is needed to read it

    def takes(self, words: Words) -> bool:
        """Go on with `words` if that is the same thing."""
        flow = self.flows[-1]
        if self.kind == LIVE and words.kind == DONE and not flow.cut_off:
            self.kind = DONE  # it stands where a transcript starts
            flow.read(words.text)
        elif self.kind != words.kind:
            return False
        elif self.kind == LIVE:
            flow.tell(words.text)
        elif self.kind == LOAD and words.text == self.words.text:
            self.number.text = words.title
        else:
            return words == self.words
        self.words = words
        return True

    @property
    def moving(self) -> bool:
        return (self.out or self.strength < 1.0 or 0.0 < self.waiting < 1.0
                or 0.0 < self.number_strength < 1.0 or any(flow.moving for flow in self.flows))

    def step(self, seconds: float, speed: float, transcribing: bool, may_come: bool) -> None:
        if self.strength or may_come:  # it has not begun while it waits for its turn
            for flow in self.flows:
                flow.step(seconds, speed)
        if self.out:
            self.strength = _toward(self.strength, 0.0, seconds, _OUT_SECONDS)
            return  # else it would light up while it goes
        self.strength = _toward(self.strength, float(may_come), seconds, _IN_SECONDS)
        waits = float(transcribing and self.kind in (LIVE, WORK))
        self.waiting = _toward(self.waiting, waits, seconds, _WAIT_SECONDS)
        if self.kind == WORK:
            self.number_strength = _toward(self.number_strength, float(bool(self.number.text)),
                                           seconds, _IN_SECONDS)

    def draw(self, canvas: QPainter, opacity: float) -> None:
        for flow in self.flows:
            flow.draw(canvas, opacity)
        if self.number:
            self.number.draw(canvas, *self.number_at, opacity * self.number_strength)


class RunningWords:
    """All that is read on an icon. `advance` once per tick, then `fit` and
    `draw` for every picture of it."""

    def __init__(self, caption: Caption, ink: Ink, places: Places, card: bool,
                 anim: IconAnimation) -> None:
        self._caption, self._ink, self._places, self._card = caption, ink, places, card
        self._grid = Grid(QFont(), 1.0, 1.0)  # a guess until the icon is painted
        self._seen = False  # whether it was
        self._layers: list[_Layer] = []
        self._covered = 0.0  # s for which something else has been in a transcript's place
        self._clock = Number(ink, _CARD_CLOCK if card else _LINE_CLOCK, _LEAST_CLOCK,
                             QFont.Weight.DemiBold)
        self._clock.fit(self._grid)
        self._bench = QImage()  # where words are put together with the light
        self._follow(anim, settled=True)
        self.clock_width = self._clock.width()  # in units, on its way to what the clock needs

    # ------------------------------------------------------------ what is read

    @property
    def kind(self) -> str | None:
        """What is to be read now, see `icon_caption.py`. None: nothing."""
        return None if not self._layers or self._layers[-1].out else self._layers[-1].kind

    @property
    def moving(self) -> bool:
        """Whether words are on their way or fade. The light that passes over
        them does not count, it is as good at half the rate."""
        return (self.clock_width != self._clock.width()
                or any(layer.moving for layer in self._layers))

    def advance(self, anim: IconAnimation, seconds: float, voice: float) -> None:
        transcribing = anim.mode == PROCESSING
        for layer in self._layers:
            free = layer.out or all(other.strength <= _IN_THE_WAY for other in self._layers
                                    if other.out)
            layer.step(seconds, self._caption.speed, transcribing, free or layer.strength > 0.0)
        self._layers = [layer for layer in self._layers if layer.strength or not layer.out]
        self._end_transcript(seconds)
        self._follow(anim, settled=False)
        # The clock's room changes softly, but not while there is no clock.
        self.clock_width = self._clock.width() if not voice else _toward(
            self.clock_width, self._clock.width(), seconds, _CLOCK_SECONDS
        )

    def _end_transcript(self, seconds: float) -> None:
        if not self._caption.has_transcript:
            self._covered = 0.0
        elif self.kind == DONE:
            if self._layers[-1].flows[-1].has_been_read(self._caption.seconds):
                self._caption.drop_transcript()
        else:  # nobody waits for it any more when a download is over
            self._covered += seconds
            if self._covered > max(_LEAST_COVERED, self._caption.seconds):
                self._caption.drop_transcript()

    def _follow(self, anim: IconAnimation, settled: bool) -> None:
        wanted = self._caption.wanted(anim, self._card)
        clock = self._caption.clock_text(anim)
        last = self._layers[-1] if self._layers and not self._layers[-1].out else None
        if last and not (wanted and last.takes(wanted)):
            last.out, last = True, None
        if wanted and not last:
            last = _Layer(wanted, self._ink, self._card, settled)
            self._layers.append(last)
            self._arrange(last)
        if wanted is None:
            self._clock.text = clock or ""
        elif wanted.kind == WORK and (clock or "") != last.number.text:
            if not last.number.text:
                last.number_strength = float(settled)
            last.number.text = clock or ""
            self._arrange(last)

    # ---------------------------------------------------------- where it stands

    def fit(self, font: QFont, unit: float, scale: float) -> None:
        """Set everything for a canvas on which a unit is `unit` px of the widget
        and `scale` of the device. Nothing happens if it is the same as before."""
        grid, seen, self._seen = Grid(font, unit, scale), self._seen, True
        if grid == self._grid:
            return
        still = self.clock_width == self._clock.width()
        self._grid = grid
        self._clock.fit(grid)
        if still:
            self.clock_width = self._clock.width()
        for layer in self._layers:
            self._arrange(layer, seen)

    def _arrange(self, layer: _Layer, seen: bool = True) -> None:
        grid, places, number = self._grid, self._places, layer.number
        left, right, middle = places.words
        letters = _CARD_LETTERS if self._card else _LINE_LETTERS
        text = Slot(left, right, middle, letters, self._ink.weight)
        if number:
            number.fit(grid)
        if layer.kind in (LIVE, DONE):
            slots = [text._replace(rows=2 if self._card else 1)]
        elif layer.kind == WORK:
            layer.number_at = right - 1.0 - number.width(), middle
            free = number.width() + BEFORE_CLOCK if number.text else 0.0
            slots = [text._replace(right=right - free, spill=free)]
        elif self._card:
            slots = self._pair(layer, text)
        else:
            slots = [text]
            if layer.kind == LOAD:
                layer.number_at = places.number, middle
                left = places.number + number.width("100%") + _BESIDE_NUMBER
                slots = [text._replace(left=left, size=_LOAD_LETTERS)]
                self._shorten(layer, slots[0])
        for flow, slot in zip(layer.flows, slots, strict=True):
            flow.fit(grid, slot, seen)

    def _pair(self, layer: _Layer, text: Slot) -> list[Slot]:
        """The two lines of a card that rests or loads: a bold one above, which
        for a download is its number."""
        grid, places = self._grid, self._places
        size = grid.pixels(text.size, LEAST_LETTERS) / grid.scale
        loads = layer.kind == LOAD
        middle = places.load if loads else places.rest
        above, below = middle - 0.52 * size * LINE_HEIGHT, middle + 0.56 * size * LINE_HEIGHT
        text = text._replace(middle=below, weight=QFont.Weight.Medium, strength=_BELOW_TITLE)
        if loads:
            layer.number_at = text.left, above
            return [text]
        text = text._replace(left=places.mic[0] + _BESIDE_MIC)
        return [text._replace(middle=above, size=_TITLE * size, weight=QFont.Weight.Bold,
                              strength=1.0), text]

    def _shorten(self, layer: _Layer, slot: Slot) -> None:
        """Beside its number a download keeps only the first word if the letters
        had to be much smaller for all of them, or too small to read."""
        grid = self._grid
        pixels, least = (grid.pixels(size, LEAST_LETTERS) for size in (slot.size, 0.0))
        font = grid.letters(pixels, slot.weight)
        full = layer.words.text
        wide = QFontMetricsF(font).horizontalAdvance(full) / grid.scale
        narrow = max(_MUCH_SMALLER, least / pixels) * wide
        text = full if narrow <= slot.right - slot.left else full.partition(" ")[0]
        if text != layer.flows[0].text:
            layer.flows = [Flow(STILL, text, self._ink)]

    # -------------------------------------------------------------- the picture

    def draw(self, canvas: QPainter, t: float, voice: float) -> None:
        """Paint the words. `voice` says how much of their place the voice has:
        the clock comes once it has nearly all of it."""
        before = canvas.opacity()
        canvas.setWorldMatrixEnabled(False)
        for layer in self._layers:
            if layer.strength and layer.waiting:
                self._draw_lit(canvas, layer, t, before)
            elif layer.strength:
                layer.draw(canvas, before * layer.strength)
        _left, right, middle = self._places.words
        right -= 1.0
        self._clock.draw(canvas, right - self._clock.width(), 32.0 if self._card else middle,
                         before * smoothstep(0.45, 1.0, voice), right - self.clock_width)
        canvas.setWorldMatrixEnabled(True)
        canvas.setOpacity(before)

    def _draw_lit(self, canvas: QPainter, layer: _Layer, t: float, opacity: float) -> None:
        """Paint words that are dimmed but for a light that passes over them."""
        scale = self._grid.scale
        left, right, middle = self._places.words
        letters = self._grid.pixels(_CARD_LETTERS if self._card else _LINE_LETTERS, LEAST_LETTERS)
        half = letters * (AROUND + (LINE_HEIGHT / 2.0 if self._card else 0.0))
        area = QRect(math.floor((left - BLEED) * scale), math.floor(middle * scale - half),
                     math.ceil((right - left + 2 * BLEED) * scale) + 1, math.ceil(2 * half) + 1)
        if self._bench.size() != area.size():
            self._bench = blank(area.width(), area.height())
        with painting(self._bench) as bench:
            bench.setCompositionMode(QPainter.CompositionMode.CompositionMode_Source)
            bench.fillRect(self._bench.rect(), QColor(0, 0, 0, 0))
            bench.setCompositionMode(QPainter.CompositionMode.CompositionMode_SourceOver)
            bench.translate(-area.topLeft())
            layer.draw(bench, 1.0)
            wide = right - left
            light = left + (t * _LIGHT_SPEED % _LIGHT_ROUND + _LIGHT_START) * wide
            reach = _LIGHT_REACH * wide
            dim = layer.waiting * (1.0 - self._ink.waiting)
            stops = [
                (0.5 + i / 12.0, veil(1.0 - dim * (1.0 - (1.0 - abs(i) / 6.0) ** 1.5)))
                for i in range(-6, 7)
            ]
            bench.setOpacity(1.0)
            bench.setCompositionMode(QPainter.CompositionMode.CompositionMode_DestinationIn)
            bench.fillRect(area, linear((light - reach) * scale, 0, (light + reach) * scale, 0,
                                        stops))
        canvas.setOpacity(opacity * layer.strength)
        canvas.drawImage(area.topLeft(), self._bench)


def _toward(value: float, target: float, seconds: float, constant: float) -> float:
    """`value` after `seconds` on its way to `target`, and there at last."""
    return fade(value, target, 1.0 - math.exp(-seconds / constant))
