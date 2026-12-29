"""How the words of the wide icon shapes move, as plain numbers (no Qt): the
way from where one is to its place, how fast it goes, and which words stay when
the text changes."""

from __future__ import annotations

import math
from difflib import SequenceMatcher

SOFT_START, SOFT_END = 0.15, 0.35  # s: how long a movement takes to get going and to stop
_RAMPS = (SOFT_START + SOFT_END) / 2.0

# One line, in units per second: the pace of what is added, and a transcript's.
_PACE = 110.0
_READ_PACE = (48.0, 110.0)
_CATCH_UP = 2.0  # s: what a round of the recogniser adds has run in before the next
_CATCH_UP_AHEAD = 0.4  # s more than the last addition took to come, where words come singly
# Two lines, in seconds per line that goes up.
ROW_SECONDS = 0.5
_ROW_BEAT = (0.3, 0.7)
_READ_BEAT = (1.1, 2.0)
_READ_ALL = 5.6  # s a transcript takes to run through, within these limits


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

    def again(self, ratio: float, now: float, way: float | None = None) -> Slide:
        """The rest of it in larger or smaller pixels, over `way` if that is
        known."""
        way = self.left(now) * ratio if way is None else way
        return Slide(way, self.speed(now) * ratio, self.end - now, now)


def _between(value: float, limits: tuple[float, float]) -> float:
    return max(limits[0], min(limits[1], value))


def run_seconds(units: float, since: float | None) -> float:
    """How long the only line takes to run on by `units`. `since`: how long ago
    the last words were added, None for a transcript that is read."""
    if since is None:
        return _RAMPS + units / _between(units / _READ_ALL, _READ_PACE)
    most = min(_CATCH_UP, since + _CATCH_UP_AHEAD)
    return max(SOFT_START + SOFT_END, min(most, _RAMPS + units / _PACE))


def row_beat(rows: int, reads: bool) -> float:
    """How long after one line the next one goes up, when there are `rows` in
    all to go. `reads`: they belong to a transcript."""
    everything, limits = (_READ_ALL, _READ_BEAT) if reads else (_CATCH_UP, _ROW_BEAT)
    return _between(everything / max(1, rows), limits)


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
