"""A text of the wide icon shapes in its room: how large it is written there and
where its lines come to rest.

Everything in device pixels, x from the left end of the room and y from the
baseline of its first line. A line at rest stands on whole pixels.
"""

from __future__ import annotations

import math
from typing import NamedTuple

from PySide6.QtGui import QFont, QFontMetricsF

from .icon_anim import clamp01
from .icon_words_print import Grid, Ink
from .icon_words_type import Setting, Span, Word

LEAST_LETTERS = 11.0  # px, however small the icon is
LINE_HEIGHT = 1.22  # of the size of the letters
AROUND = 0.92  # … that is drawn over and below the middle of a line


class Slot(NamedTuple):
    """The room of a text, in units, and how it is written there."""

    left: float
    right: float
    middle: float  # of the height
    size: float  # of the letters
    weight: QFont.Weight
    rows: int = 1
    strength: float = 1.0
    spill: float = 0.0  # how far it may still be seen beyond `right` while that end gets soft


class Page:
    """A text laid out for one room and one scaling."""

    def __init__(self, text: str, spans: list[Span], grid: Grid, slot: Slot, ink: Ink,
                 shrinks: bool, breaks: frozenset[int] = frozenset(),
                 firm: int | None = None) -> None:
        """One that `shrinks` gets smaller letters until it fits or they are too
        small to read. For `breaks` and `firm` see `Setting`."""
        self.grid, self.slot, self.rows = grid, slot, slot.rows
        self.left = round(slot.left * grid.scale)  # of the room, from the left end of the icon
        self.room = max(1, math.floor(slot.right * grid.scale) - self.left)
        pixels, least = (grid.pixels(size, LEAST_LETTERS) for size in (slot.size, 0.0))
        while True:
            font = grid.letters(pixels, slot.weight)
            setting = Setting(text, spans, font, grid.scale, ink, self.room, self.rows > 1,
                              breaks, firm)
            self.lines, self.words, self.starts = setting.lines, setting.words, setting.starts
            self.rtl, self.pixels = setting.rtl, pixels
            if not shrinks or not self.over or pixels <= least:
                break
            pixels = max(least, min(pixels - 1, int(pixels * self.room / self.lines[0].width)))
        self.pitch = round(pixels * LINE_HEIGHT)  # from one line to the next
        middle = slot.middle * grid.scale - (self.rows - 1) * self.pitch / 2.0
        self.base = round(middle + QFontMetricsF(font).capHeight() / 2.0)
        self.sky = self.base - round(middle - AROUND * pixels)  # rows drawn over the baseline
        self.height = round(2 * AROUND * pixels + (self.rows - 1) * self.pitch)

    @property
    def over(self) -> int:
        """How much there is to run through: pixels of a line, or lines."""
        if self.rows > 1:
            return max(0, len(self.lines) - self.rows)
        return max(0, math.ceil(self.lines[0].width) - self.room) if self.lines else 0

    @property
    def forth(self) -> int:
        """Which way a line goes when it runs on."""
        return 1 if self.rtl else -1

    def edge(self, word: Word) -> float:
        """Where in its line a word starts."""
        return word.right if self.rtl else word.left

    def rest(self, row: int, top: int, at_end: bool) -> tuple[int, int]:
        """Where the point a line is counted from comes to rest: the only line
        shows its beginning or its end, of several `top` is the first in sight."""
        x = self.room if self.rtl else 0
        if self.rows == 1:
            return x + at_end * self.over * self.forth, 0
        alone = self.pitch // 2 if len(self.lines) == 1 else 0
        return x, (row - top) * self.pitch + alone

    def strength(self, y: float) -> float:
        """How strong a line at `y` is: one that comes from below or goes up
        fades meanwhile."""
        if self.rows == 1:
            return 1.0
        row = y / self.pitch
        return clamp01(1.0 + row * 1.7) * clamp01(1.0 - (row - self.rows + 1) * 2.7)
