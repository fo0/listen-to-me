"""How the words of the wide icon shapes move, as plain numbers (no Qt): the
way from where one is to its place, how fast it goes, and which words stay when
the text changes."""

from __future__ import annotations

import math
from difflib import SequenceMatcher

SOFT_START, SOFT_END = 0.15, 0.35  # s: how long a movement takes to get going and to stop
_RAMPS = (SOFT_START + SOFT_END) / 2.0

# All of these are for the usual speed, and nothing runs faster because there is
# more to run.
_PACE = 40.0  # one line: units per second
_READ_BEAT, _LIVE_BEAT = 3.0, 1.5  # two lines: s from one that goes up to the next
_ROW_SECONDS = 0.5  # … which takes so long, at every speed

_BEFORE_READING = 1.2  # s the only line of a finished text rests at its beginning …
_AFTER_READING = 2.0  # … and at its end …
_LEAST_REST = 1.2  # … but no text less than this

# Live text can fall behind what is said. Then the newest words take the place
# of those in sight.
CHANGE_SECONDS = 1.5  # what came in stays at least that long before the next such change
_UNTIL_NEXT = 2.0  # s until more words come: from a recogniser that sends rounds …
_NEXT_AHEAD = 0.4  # … or that much more than the last ones took, where they come singly
_SOON = 2.5  # s in which the lines that have not gone up yet are to follow


def _smooth(k: float) -> float:
    return k * k * (3.0 - 2.0 * k)


def _covered(k: float) -> float:
    """The area under `_smooth` from 0 to `k`: half of the square at 1."""
    return k * k * k * (1.0 - k / 2.0)


class Slide:
    """A movement that ends at 0: soft start, even pace, soft end, there after
    `seconds` and never beyond it. It goes on from the `speed` it finds, so a
    new one can take over from the last at any time without a jerk."""

    def __init__(self, way: float, speed: float, seconds: float, now: float) -> None:
        """`way`: how far it is off at `now`. `speed`: how fast that shrinks."""
        seconds = max(seconds, SOFT_START + SOFT_END)
        if way * speed > 0.0:  # faster than this it could not stop in time
            speed = math.copysign(min(abs(speed), 2.0 * abs(way) / SOFT_START), way)
        self.way, self._speed = way, speed
        self._pace = (way - speed * SOFT_START / 2.0) / (seconds - _RAMPS)
        self._start, self.end = now, now + seconds

    def left(self, now: float) -> float:
        """How far it is off at `now`."""
        gone, rest = now - self._start, self.end - now
        if rest <= 0.0:
            return 0.0
        if gone < SOFT_START:
            gained = (self._pace - self._speed) * SOFT_START * _covered(gone / SOFT_START)
            return self.way - self._speed * gone - gained
        if rest >= SOFT_END:
            return self._pace * (rest - SOFT_END / 2.0)
        k = 1.0 - rest / SOFT_END
        return self._pace * SOFT_END * (0.5 - k + _covered(k))

    def speed(self, now: float) -> float:
        gone, rest = now - self._start, self.end - now
        if rest <= 0.0:
            return 0.0
        if gone < SOFT_START:
            return self._speed + (self._pace - self._speed) * _smooth(gone / SOFT_START)
        return self._pace * (1.0 - _smooth(max(0.0, 1.0 - rest / SOFT_END)))

    def again(self, ratio: float, now: float) -> Slide:
        """The rest of it in larger or smaller pixels."""
        return Slide(self.left(now) * ratio, self.speed(now) * ratio, self.end - now, now)


def run(way: float, speed: float, pace: float, now: float) -> Slide:
    """A `Slide` that takes as long as it needs at `pace`."""
    along = math.copysign(1.0, way) * speed
    along = min(along, 2.0 * abs(way) / SOFT_START)  # as `Slide` does
    return Slide(way, speed, _RAMPS + (abs(way) - along * SOFT_START / 2.0) / pace, now)


def go_up(way: float, speed: float, now: float) -> Slide:
    """A `Slide` of the lines to their next place."""
    return Slide(way, speed, _ROW_SECONDS, now)


def line_pace(speed: float) -> float:
    """How many units the only line runs in a second."""
    return _PACE * speed


def row_beat(reads: bool, speed: float) -> float:
    """How long after one line the next one goes up. `reads`: they belong to a
    finished text."""
    return max(_ROW_SECONDS, (_READ_BEAT if reads else _LIVE_BEAT) / speed)


def first_rest(rows: int, speed: float) -> float:
    """How long a finished text rests at its beginning. The first of two lines is
    out of sight after one move, so it stands as long as the last."""
    return end_rest(rows, speed) if rows > 1 else _BEFORE_READING


def end_rest(rows: int, speed: float) -> float:
    """How long the last words of a finished text stand."""
    return max(_LEAST_REST, row_beat(True, speed) if rows > 1 else _AFTER_READING / speed)


def in_reach(since: float, speed: float) -> float:
    """How many units of live text run by before the next words are expected,
    when the last ones took `since` to come."""
    return line_pace(speed) * min(_UNTIL_NEXT, since + _NEXT_AHEAD)


def rows_at_once(waiting: int, speed: float) -> int:
    """How many of the lines `waiting` below a card with live text have to go up
    at once, so that the others follow soon enough one by one."""
    return max(1, waiting - int(_SOON / row_beat(False, speed)))


def _core(word: str) -> str:
    """What makes it the same word: neither capitals nor marks."""
    return "".join(sign for sign in word.casefold() if sign.isalnum()) or word


def same_words(old: list[str], new: list[str]) -> dict[int, int]:
    """Which word of `new` was which one of `old`. A recogniser sends the whole
    text again, corrects it here and there and forgets its beginning, so the
    longest part that both have in common counts first: where the same words are
    said twice, they are not taken for each other."""
    matcher = SequenceMatcher(None, *([_core(word) for word in words] for words in (old, new)),
                              autojunk=False)
    return {block.b + i: block.a + i
            for block in matcher.get_matching_blocks() for i in range(block.size)}
