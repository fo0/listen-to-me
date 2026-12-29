"""A text on the wide icon shapes that moves through its room, one or two lines
high: a hint stands, what is understood so far grows, a transcript runs through.

Every word has a place on the screen. Whatever changes, the text, its room or
the scaling of the screen, a word that stays is where it was at that moment and
goes on from there to its new place. So all movement is one `Slide` that the
whole text shares, and one more for words that a correction pushes aside.

The pace is the same for every text (`icon_words_motion.py`). People speak
faster than that: once live text has fallen too far behind, the newest words
take the place of those in sight, instead of running faster.
"""

from __future__ import annotations

import math

from .icon_words_change import FADE_SECONDS, Push, come_in, leader, pushed, twins_of
from .icon_words_motion import (
    CHANGE_SECONDS,
    end_rest,
    first_rest,
    in_reach,
    row_beat,
    rows_at_once,
    same_words,
)
from .icon_words_page import Page, Slot
from .icon_words_print import Grid, Ink
from .icon_words_scene import Place, Scene
from .icon_words_type import Word, plain, words_of

STILL = "still"  # stands at its beginning, smaller if it is too long
TAIL = "tail"  # grows, its end is seen
READ = "read"  # runs from its beginning to its end

_RUN_BACK = 1 / 3  # how much of its room the only line leaves empty at most
_FLIES = 1.6  # … and how many lines words go up or down at most, before they come in anew
_TOO_FAR = 1.5  # live text is too far behind with that many times what is `in_reach`


class Flow(Scene):
    """One text in its room. `fit` comes before anything else and whenever room
    or scaling may have changed, `step` once per tick, `draw` as often as asked."""

    def __init__(self, manner: str, text: str, ink: Ink, settled: bool = True) -> None:
        """`settled`: a growing text has been here all along and shows its end.
        Else it comes in from its beginning."""
        super().__init__(at_end=manner == TAIL)
        self.manner, self._ink, self._settled = manner, ink, settled
        self.text = plain(text)
        self._spans = words_of(self.text)
        self._told = -math.inf  # when the text changed
        self._since = math.inf  # … and how long after the last time
        self._changed = 0.0  # when all that is in sight came in at once
        self._went_up = -math.inf  # two lines: when the last one did
        self._began = 0.0  # when a transcript came in

    # ----------------------------------------------------------- what is known

    @property
    def cut_off(self) -> bool:
        """Whether some of the text has no room, whatever is seen of it now."""
        return self._page.over > 0

    @property
    def _waits(self) -> bool:
        """Whether there is more to come than is on its way."""
        if self._page.rows > 1:
            return self._page.over > self._top
        return self.manner == READ and not self._at_end and self.cut_off

    def has_been_read(self, seconds: float) -> bool:
        """Whether a transcript has run to its end and could be read there, and
        was there for `seconds` in all."""
        rest = end_rest(self._page.rows, self._speed)
        return not self._waits and self._now >= max(self._began + seconds, self._arrived + rest)

    # -------------------------------------------------------- room and scaling

    def fit(self, grid: Grid, slot: Slot, seen: bool = True) -> None:
        """`seen`: the text has been painted as it was fitted last. Else its
        lines may be broken anew."""
        before = self._page
        if before is None:
            self._page = Page(self.text, self._spans, grid, slot, self._ink, self.manner == STILL)
            self._begin()
        elif (grid, slot) == (before.grid, before.slot):
            return
        else:
            self._refit(before, grid, slot, seen)
        self._turned(snap=before is None or grid != before.grid)

    def _begin(self) -> None:
        if self.manner == TAIL and self._settled:
            self._top = self._page.over
        elif self.manner == TAIL:
            if self._page.rows == 1:
                self._glide(-self._page.over * self._page.forth, 0.0)
            self._told = self._went_up = self._now
            self._come_in(set())

    def _refit(self, before: Page, grid: Grid, slot: Slot, seen: bool) -> None:
        rests = self._rests()
        first = next((word.span for word in before.words if word.line == self._top), 0)
        seen_at = {(word.span, word.part): self._seen_at(word)[0] for word in before.words
                   if self._in_sight(word)}
        at_end = not self._waits
        starts = frozenset(self._spans[span].start for span in before.starts if seen)
        page = self._page = Page(self.text, self._spans, grid, slot, self._ink,
                                 self.manner == STILL, starts,
                                 self._spans[first].start if seen and first else None)
        if page.rows > 1:
            line = next((word.line for word in page.words if word.span >= first), 0)
            self._top = page.over if at_end and not seen else min(line, page.over)
        if grid == before.grid and before.pixels != page.pixels:
            self._haunt(before.words, before, rests, self._slide)
            for word in page.words:  # not on top of the larger letters
                word.born = self._now + FADE_SECONDS / 2.0
            return
        # The same words in larger or smaller pixels: every movement goes on.
        ratio = grid.scale / before.grid.scale
        pushes = {id(word.push): tuple(slide.again(ratio, self._now) for slide in word.push)
                  for word in before.words if word.push}
        old = {(word.span, word.part): word for word in before.words}
        for word in page.words:
            twin = old.get((word.span, word.part)) or old[word.span, 0]
            word.born, word.push = twin.born, pushes.get(id(twin.push))
        self._ghosts = []
        if self._slide:
            # Letters come in whole pixels, so a line is not longer by just that
            # ratio: what counts is where a word was that is in sight.
            way = next((seen_at[key] * ratio - self._rest(0)[0] - self._off(None, word.push)[0]
                        - page.edge(word) for word in page.words
                        if (key := (word.span, word.part)) in seen_at), None)
            if page.rows > 1 or way is None:
                self._follow(self._slide.again(ratio, self._now))
            else:
                self._run(way, self._slide.speed(self._now) * ratio)

    # ---------------------------------------------------------------- the text

    def read(self, text: str) -> None:
        """The text is finished and runs as a transcript from now on. Only for
        one of which nothing was cut off: it stands at its beginning."""
        self.manner, self._at_end = READ, False
        self._began = self._arrived = self._now
        self.tell(text)

    def tell(self, text: str) -> None:
        """The text as it is now. The same one again changes nothing."""
        text = plain(text)
        if text == self.text:
            return
        before, slide, top, gone = self._page, self._slide, self._top, self._off(self._slide)
        seen = {id(word): self._seen_at(word) for word in before.words}
        rests = self._rests()
        spans = words_of(text)
        stay = same_words([span.text for span in self._spans], [span.text for span in spans])
        starts = {old: spans[new].start for new, old in stay.items() if old in before.starts}
        # What is in sight is not wrapped anew because of something above it.
        first = next((word.span for word in before.words if word.line == top), None)
        page = self._page = Page(text, spans, before.grid, before.slot, self._ink,
                                 self.manner == STILL, frozenset(starts.values()),
                                 starts.get(first))
        self.text, self._spans = text, spans
        twins = twins_of(before.words, page.words, stay)
        if page.rows > 1 and self.manner == TAIL:
            # The line that is read keeps its row, whatever is gone before it.
            tops = [top + word.line - old.line for word, old in twins
                    if before.strength(seen[id(old)][1])]
            self._top = max(0, min(tops[-1], page.over)) if tops else page.over
        ways = []
        for word, old in twins:
            (x, y), (now_x, now_y) = self._rest(word.line), seen[id(old)]
            ways.append((now_x - x - page.edge(word), now_y - y))
        # A text that fits the only line stands there, and only makes room in between.
        if (before.over or page.over or page.rows > 1) and not self._lead_on(twins, ways):
            twins, ways = [], []
        if not twins:
            self._changed = self._went_up = self._now
        kept = self._go_on_from(twins, ways)
        if self._slide:  # what is no longer there goes along with the text
            slide, way = self._slide, self._off(self._slide)
            rests = [(x + gone[0] - way[0], y + gone[1] - way[1]) for x, y in rests]
        self._haunt([word for word in before.words if id(word) not in kept], before, rests, slide)
        self._since, self._told = self._now - self._told, self._now
        self._join()

    def _lead_on(self, twins: list[tuple[Word, Word]], ways: list[Place]) -> bool:
        """Bring the whole text to its place, as the words do that are `ways`
        from theirs and stand beside what was added. False if there is none that
        can: then all words come in anew."""
        axis = int(self._page.rows > 1)
        lead = leader([way[axis] for way in ways]) if ways else 0
        if not ways or self._too_far(ways[lead][axis]):
            self._slide = None
            return False
        push = twins[lead][1].push
        self._glide(ways[lead][axis], sum(
            slide.speed(self._now) for slide in (self._slide, push and push[axis]) if slide
        ))
        return True

    def _too_far(self, way: float) -> bool:
        """Whether there would be little to read, or only lines that race by, until
        a text that is `way` off is at its place: its end was taken back, or what
        was in sight is gone."""
        page = self._page
        if page.rows > 1:
            return abs(way) > _FLIES * page.pitch
        back = way * page.forth
        return max(back, -back - page.over * self._at_end) > _RUN_BACK * page.room

    def _go_on_from(self, twins: list[tuple[Word, Word]], ways: list[Place]) -> set[int]:
        """Let every word that stays go on from where it is, `ways` from its
        place, and the others come in. Returns the old ones (ids) that stay."""
        page, (gone_x, gone_y) = self._page, self._off(self._slide)
        shared: dict[tuple, Push] = {}
        stay, kept = set(), set()
        for (word, old), (x, y) in zip(twins, ways):
            aside = x - gone_x, y - gone_y
            if abs(aside[0]) > page.room / 2 or abs(aside[1]) > _FLIES * page.pitch:
                continue  # it would fly across the others
            word.push = pushed(old.push, aside, self._now, shared)
            stay.add(id(word))
            if word.text == old.text:
                word.born = old.born
                kept.add(id(old))
            else:  # corrected: the new one comes in where the old one goes
                word.born = self._now
        self._come_in(stay)
        return kept

    def _come_in(self, stay: set[int], later: float = 0.0) -> None:
        come_in(self._page.words, stay, self._now + later, self._in_sight)

    # ---------------------------------------------------------------- the time

    def step(self, seconds: float, speed: float) -> None:
        """`seconds` are over. `speed`: how fast it runs, against the usual pace."""
        moved = self.moving
        if speed != self._speed:
            self._run_at(speed)
        self._now += seconds
        if self._page.rows > 1:
            if self._waits and self._now >= self._next_row:
                self._rows_up()
        elif self.manner == TAIL:
            self._keep_up()
        elif self._waits and self._now >= self._began + first_rest(1, self._speed):
            way, speed = self._under_way()
            self._at_end = True
            self._glide(way - self._page.over * self._page.forth, speed)
        self._go_on(seconds, moved)

    @property
    def _next_row(self) -> float:
        """When the next line may go up."""
        reads = self.manner == READ
        first = self._began + first_rest(2, self._speed) if reads else 0.0
        return max(first, self._went_up + row_beat(reads, self._speed))

    def _rows_up(self) -> None:
        """One line more, or the last ones at once if live text is too far behind."""
        rows = rows_at_once(self._page.over - self._top, self._speed) if self.manner == TAIL else 1
        self._went_up = self._now
        if rows > 1 and self._may_change:
            self._change(self._top + rows, 0.0)
            return
        way, speed = self._under_way()
        self._top += 1
        self._glide(way + self._page.pitch, speed)

    def _keep_up(self) -> None:
        """Let the newest words come in if the only line of live text has fallen
        behind by more than its room, and cannot make up for that either."""
        page, reach = self._page, in_reach(self._since, self._speed) * self._page.grid.scale
        way, _speed = self._under_way()
        if abs(way) > max(page.room, _TOO_FAR * reach) and self._may_change:
            self._change(0, -reach * page.forth)

    @property
    def _may_change(self) -> bool:
        return self._now >= self._changed + CHANGE_SECONDS

    def _change(self, top: int, way: float) -> None:
        """Let other words of the text take the place of those in sight: `top` is
        the first line then, or `way` what the only one still has to run."""
        rests, speed = self._rests(), self._under_way()[1]
        self._haunt(self._page.words, self._page, rests, self._slide)
        for word in self._page.words:
            word.push = None
        self._top, self._slide, self._changed = top, None, self._now
        if way:
            self._run(way, speed)
        self._come_in(set(), FADE_SECONDS / 2.0)  # not on top of the old ones
        self._join()
