"""The words of a text on the wide icon shapes at one moment: where each of them
is seen, how strong, and the picture of that."""

from __future__ import annotations

import math
from collections.abc import Iterator
from typing import NamedTuple

from PySide6.QtGui import QPainter

from .icon_anim import clamp01, fade
from .icon_words_change import FADE_SECONDS, Push, Run, joined
from .icon_words_motion import Slide, go_up, line_pace, run
from .icon_words_page import Page
from .icon_words_print import BLEED
from .icon_words_stage import Piece, Stage
from .icon_words_type import Word

_SOFT_SECONDS = 0.06  # time constant of a soft end that comes or goes
_SOFT_END = 15.0  # units it is long

Place = tuple[float, float]


class _Ghost(NamedTuple):
    """Words that are no longer in the text: they fade away on their course."""

    run: Run
    rest: Place
    slide: Slide | None
    strength: float
    since: float


class Scene:
    """A page with its words on their way. `_slide` is how far the whole text
    still has to go, along the line or up, and a word may have a `push` of its
    own on top. What goes where and when is up to `Flow`."""

    def __init__(self, at_end: bool) -> None:
        self._page: Page | None = None
        self._at_end = at_end  # one line: which end of the text is to be seen
        self._top = 0  # two lines: the first one that is to be seen
        self._now = 0.0
        self._until = 0.0  # when everything that moves or fades has arrived
        self._full = 0.0  # when the last word is there in full
        self._slide: Slide | None = None
        self._arrived = 0.0  # when it is where it has to go
        self._speed = 1.0  # how fast it runs, against the usual pace
        self._runs: list[Run] = []
        self._ghosts: list[_Ghost] = []
        self._soft = self._cut = (0.0, 0.0)  # how soft either end is, and is to be
        self._stage: Stage | None = None
        self._stale = True  # whether the picture has to be made anew

    @property
    def moving(self) -> bool:
        return self._now < self._until or self._soft != self._cut

    # ------------------------------------------------------------------ places

    def _rest(self, row: int) -> tuple[int, int]:
        return self._page.rest(row, self._top, self._at_end)

    def _rests(self) -> list[Place]:
        return [self._rest(row) for row in range(len(self._page.lines))]

    def _off(self, slide: Slide | None, push: Push | None = None) -> Place:
        """How far something is from its place at this moment."""
        way = slide.left(self._now) if slide else 0.0
        x, y = (way, 0.0) if self._page.rows == 1 else (0.0, way)
        return (x + push[0].left(self._now), y + push[1].left(self._now)) if push else (x, y)

    def _seen_at(self, word: Word) -> Place:
        """Where a word starts on the screen."""
        (x, y), (dx, dy) = self._rest(word.line), self._off(self._slide, word.push)
        return x + dx + self._page.edge(word), y + dy

    def _in_sight(self, word: Word) -> bool:
        x, y = self._seen_at(word)
        return self._page.strength(y) > 0.0 and -0.1 < x / self._page.room < 1.1

    # ------------------------------------------------------- the way of the text

    def _under_way(self) -> tuple[float, float]:
        """How far the whole text is from its place, and how fast it goes there."""
        slide = self._slide
        return (slide.left(self._now), slide.speed(self._now)) if slide else (0.0, 0.0)

    def _glide(self, way: float, speed: float) -> None:
        """Bring the whole text to its place, which is `way` off."""
        if abs(way - self._under_way()[0]) < 0.02:
            return  # it is on its way there
        if self._page.rows > 1:
            self._follow(go_up(way, speed, self._now))
        else:
            self._run(way, speed)

    def _run(self, way: float, speed: float) -> None:
        pace = line_pace(self._speed) * self._page.grid.scale
        self._follow(run(way, speed, pace, self._now))

    def _follow(self, slide: Slide) -> None:
        self._slide, self._arrived = slide, slide.end
        self._until = max(self._until, slide.end)

    def _run_at(self, speed: float) -> None:
        """Another pace from now on, also for a line that is running."""
        self._speed = speed
        if self._page.rows == 1 and self._slide and self._now < self._slide.end:
            self._run(*self._under_way())
            self._join()

    # ------------------------------------------------------------ what happens

    def _turned(self, snap: bool) -> None:
        """The page is laid out for another room, or with `snap` another scaling."""
        self._join()
        if snap:
            self._soft = self._cut
        self._stage = None

    def _go_on(self, seconds: float, moved: bool) -> None:
        """`seconds` are over. `moved`: something was moving until then."""
        if not moved and not self.moving:
            return
        self._stale = True
        self._ghosts = [ghost for ghost in self._ghosts
                        if self._now - ghost.since < FADE_SECONDS]
        if self._now >= self._until:
            self._settle()
        elif self._now - seconds < self._full <= self._now:
            self._join()
        self._cut = self._cuts()
        step = 1.0 - math.exp(-seconds / _SOFT_SECONDS)
        self._soft = tuple(fade(soft, cut, step) for soft, cut in zip(self._soft, self._cut))

    def _haunt(self, words: list[Word], page: Page, rests: list[Place],
               slide: Slide | None) -> None:
        """Let `words` of an old page fade away."""
        for run in joined(words, page.lines, self._now):
            strength = clamp01((self._now - run.born) / FADE_SECONDS)
            if strength:
                self._ghosts.append(_Ghost(run, rests[run.row], slide, strength, self._now))

    def _join(self) -> None:
        """Something is another word or another way now: put the words together
        that go together."""
        self._stale = True
        words = self._page.words
        self._runs = joined(words, self._page.lines, self._now)
        self._full = max((word.born for word in words), default=0.0) + FADE_SECONDS
        ends = [slide.end for run in self._runs if run.push for slide in run.push]
        ends += [ghost.since + FADE_SECONDS for ghost in self._ghosts[-1:]]
        ends += [self._slide.end] if self._slide else []
        self._until = max([self._full, *ends])
        self._cut = self._cuts()

    def _settle(self) -> None:
        """All have arrived: they are one again, and what is out of sight goes."""
        self._slide, self._ghosts = None, []
        for word in self._page.words:
            word.push = None
        self._join()
        for row, line in enumerate(self._page.lines):
            if not self._page.strength(self._rest(row)[1]):
                line.forget()

    def _cuts(self) -> tuple[float, float]:
        """Where something is cut off at this moment: that end is to be soft."""
        page = self._page
        if page.rows > 1 or not self._runs:
            return 0.0, 0.0
        x = self._rest(0)[0]
        ways = [(run, x + self._off(self._slide, run.push)[0]) for run in self._runs]
        slack = max(1.0, 0.3 * page.grid.scale)  # a round letter reaches out that far
        return (float(min(way + run.left for run, way in ways) < -slack),
                float(max(way + run.right for run, way in ways) > page.room + slack))

    # ------------------------------------------------------------- the picture

    def draw(self, canvas: QPainter, opacity: float) -> None:
        """Paint the text on a canvas that counts in device pixels."""
        page, scale = self._page, self._page.grid.scale
        bleed = math.ceil(BLEED * scale)
        if self._stage is None:
            self._stage = Stage(page.room + 2 * bleed + math.ceil(page.slot.spill * scale),
                                page.height)
        if self._stale:
            self._stale = False
            self._stage.show(self._pieces(bleed))
            self._stage.soften(bleed, bleed + page.room, _SOFT_END * scale, self._soft)
            if not self.moving:
                self._stage.rest()
        canvas.setOpacity(opacity * page.slot.strength)
        canvas.drawImage(page.left - bleed, page.base - page.sky, self._stage.image)

    def _pieces(self, bleed: int) -> Iterator[Piece]:
        def piece(run: Run, rest: Place, slide: Slide | None, strength: float) -> Piece:
            dx, dy = self._off(slide, run.push)
            y = rest[1] + dy
            return Piece(run.line, run.near, run.far, rest[0] + dx + bleed, y + self._page.sky,
                         strength * self._page.strength(y))

        for ghost in self._ghosts:
            gone = clamp01((self._now - ghost.since) / FADE_SECONDS)
            yield piece(ghost.run, ghost.rest, ghost.slide, ghost.strength * (1.0 - gone))
        for run in self._runs:
            yield piece(run, self._rest(run.row), self._slide,
                        clamp01((self._now - run.born) / FADE_SECONDS))
