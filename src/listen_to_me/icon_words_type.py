"""How a text of the wide icon shapes is set: its lines and words in device
pixels, and the pictures of the lines that are kept.

A text comes from a recogniser, so it can hold anything, in any script. Qt lays
it out (`QTextLayout`), which gets mixed directions, joined letters and signs of
several code points right. Qt counts in UTF-16 units there, and so does this
module.
"""

from __future__ import annotations

import math
import unicodedata
from typing import NamedTuple

from PySide6.QtCore import QPointF, Qt, QTextBoundaryFinder
from PySide6.QtGui import QFont, QImage, QTextLayout, QTextLine, QTextOption

from .icon_words_print import BLEED, Ink, printed

_ENDLESS = 1e6  # px: a line that is not wrapped

# ------------------------------------------------------------------- the text


def plain(text: str) -> str:
    """`text` in one line, without anything that is not a sign to be read:
    control characters and halves of a surrogate pair."""
    text = text.encode("utf-16-le", "surrogatepass").decode("utf-16-le", "replace")
    return " ".join("".join(" " if unicodedata.category(c) == "Cc" else c for c in text).split())


def runs_left(text: str) -> bool:
    """Whether the first letter with a direction belongs to a script that is
    written from right to left. That decides for the whole text."""
    sides = (unicodedata.bidirectional(c) for c in text)
    return next((side != "L" for side in sides if side in ("L", "R", "AL")), False)


class Span(NamedTuple):
    """A word in the text: where it starts and ends, and itself."""

    start: int
    end: int
    text: str


def words_of(text: str) -> list[Span]:
    """The words of a `plain` text. One ends wherever a line may be broken, so
    scripts without spaces come sign by sign."""
    raw = text.encode("utf-16-le")
    finder = QTextBoundaryFinder(QTextBoundaryFinder.BoundaryType.Line, text)
    found, start = [], 0
    while (end := finder.toNextBoundary()) > 0:
        word = raw[2 * start:2 * end].decode("utf-16-le", "replace").rstrip(" ")
        if word:
            found.append(Span(start, start + len(word.encode("utf-16-le")) // 2, word))
        start = end
    return found


class Line:
    """One line of a text. Its pixels are counted from where it is read from,
    its left end, or the right one of a text from right to left: that point is
    a whole pixel, and what comes in later does not move the words before it."""

    def __init__(self, setting: Setting, line: QTextLine, left: float, right: float) -> None:
        self._setting, self._line = setting, line
        self.zero = right if setting.rtl else left  # in the pixels of the layout
        self.left, self.right = left - self.zero, right - self.zero
        # What a picture of the whole line would cover.
        self.near = math.floor(self.left) - setting.bleed
        self.far = math.ceil(self.right) + setting.bleed
        self.above = math.ceil(line.ascent()) + setting.bleed  # rows over the baseline
        self._picture: QImage | None = None
        self._from = self._to = 0

    @property
    def width(self) -> float:
        return self.right - self.left

    def picture(self, near: int, far: int) -> tuple[QImage, int]:
        """A picture with the pixels `near` to `far` of the line in it, and the
        pixel it starts with. It reaches a bit further, so that a running line
        does not need a new one all the time, but never holds all of a long
        one."""
        near, far = max(near, self.near), min(far, self.far)
        if self._picture is None or near < self._from or far > self._to:
            spare = self._setting.spare
            self._from, self._to = max(near - spare, self.near), min(far + spare, self.far)
            self._picture = self._printed(self._from, self._to)
        return self._picture, self._from

    def forget(self) -> None:
        """Drop the picture of a line that is out of sight."""
        self._picture = None

    def _printed(self, near: int, far: int) -> QImage:
        line, setting = self._line, self._setting
        start = QPointF(-self.zero - near, self.above - line.ascent())

        height = self.above + math.ceil(line.descent()) + setting.bleed
        return printed(far - near, height, setting.scale, setting.ink,
                       lambda painter: line.draw(painter, start))


# ------------------------------------------------------------------ the layout


class Word:
    """A word as it is set, or the part of a long one that is on one line."""

    __slots__ = ("born", "far", "left", "line", "near", "part", "push", "right", "span", "text")

    def __init__(self, text: str | tuple, span: int, part: int, line: int, left: float,
                 right: float) -> None:
        self.text, self.line = text, line  # of a part: the whole word, and which part
        self.span, self.part = span, part  # which word of the text, and which part of it
        self.left, self.right = left, right  # its edges, counted like those of the line
        self.near = self.far = 0  # the pixels of the line's picture that are its own
        self.born = -math.inf  # when it began to come in
        self.push = None  # a way of its own to its place, see `icon_words_flow.py`


class Setting:
    """A text that is laid out: `lines` and `words`, which are in reading order."""

    def __init__(self, text: str, spans: list[Span], font: QFont, scale: float, ink: Ink,
                 room: int, wraps: bool, breaks: frozenset[int] = frozenset(),
                 firm: int | None = None) -> None:
        """`room` is the width of a line. With `wraps` the text goes on in the
        next one, `breaks` says where lines are to start if possible, and `firm`
        where one does in any case."""
        self.rtl = runs_left(text)
        self.pixels, self.scale, self.ink = font.pixelSize(), scale, ink
        self.bleed = math.ceil(BLEED * scale)
        self.spare = room // 2
        self.lines: list[Line] = []
        self.words: list[Word] = []
        self.starts: set[int] = set()  # the words that lines start with, but the first
        self._layout = QTextLayout(text, font)
        option = QTextOption(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignAbsolute)
        option.setTextDirection(Qt.LayoutDirection.RightToLeft if self.rtl
                                else Qt.LayoutDirection.LeftToRight)
        option.setWrapMode(QTextOption.WrapMode.WrapAtWordBoundaryOrAnywhere if wraps
                           else QTextOption.WrapMode.NoWrap)
        self._layout.setTextOption(option)
        self._layout.setCacheEnabled(True)
        self._layout.beginLayout()
        rows = self._broken(room if wraps else _ENDLESS, sorted(breaks), firm)
        self._layout.endLayout()
        for row in rows:
            self._add(row, spans)

    def _broken(self, room: float, breaks: list[int], firm: int | None) -> list[QTextLine]:
        rows: list[QTextLine] = []
        in_step = True  # the line starts where one started before
        while (row := self._layout.createLine()).isValid():
            row.setLineWidth(room)
            start = row.textStart()
            end = start + row.textLength()
            zero = row.cursorToX(start)[0]
            # Where a word had to go down to the next line, that one is filled
            # up again instead of being left nearly empty.
            kept = next((at for at in breaks if start < at < end and (
                in_step or at == firm or abs(row.cursorToX(at)[0] - zero) > room / 2
            )), None)
            if kept is not None:
                columns = kept - start
                row.setNumColumns(columns)
                # A ligature counts as one, so this can be more than was meant.
                while columns > 1 and row.textLength() > kept - start:
                    columns -= 1
                    row.setNumColumns(columns)
                end = start + row.textLength()
            in_step = end in breaks
            rows.append(row)
        return rows

    def _add(self, row: QTextLine, spans: list[Span]) -> None:
        start = row.textStart()
        end = start + row.textLength()
        words = []
        for i, span in enumerate(spans):
            first, last = max(span.start, start), min(span.end, end)
            if first >= last:
                continue
            # Where the direction of writing changes, `cursorToX` answers for the
            # word beside it.
            boxes = [run.boundingRect() for run in row.glyphRuns(first, last - first)]
            left = min((box.left() for box in boxes), default=row.cursorToX(first)[0])
            right = max((box.right() for box in boxes), default=left)
            goes_on = first > span.start
            part = self.words[-1].part + 1 if goes_on and self.words else 0
            text = span.text if last - first == span.end - span.start else (span.text, part)
            words.append(Word(text, i, part, len(self.lines), left, right))
        if not words:
            return
        if self.lines and not words[0].part:
            self.starts.add(words[0].span)
        line = Line(self, row, min(w.left for w in words), max(w.right for w in words))
        self.lines.append(line)
        self.words += words
        # Every pixel of the line belongs to one word, cut in the gaps between.
        across = sorted(words, key=lambda word: (word.left, word.right))
        cut = line.near
        for i, word in enumerate(across):
            word.left -= line.zero
            word.right -= line.zero
            word.near = cut
            if i + 1 < len(across):
                beside = across[i + 1].left - line.zero
                cut = max(cut, round((word.right + beside) / 2))
            else:
                cut = line.far
            word.far = cut
