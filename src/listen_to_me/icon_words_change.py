"""What a change of the text means for the words on the wide icon shapes: which
one was which, who leads, who is pushed aside, who comes in when. `Flow` in
`icon_words_flow.py` puts it together."""

from __future__ import annotations

import math
from collections import Counter
from collections.abc import Callable
from itertools import groupby, pairwise
from typing import NamedTuple

from .icon_words_motion import Slide
from .icon_words_type import Line, Word

FADE_SECONDS = 0.18  # a word comes in or goes
_NEXT_WORD = 0.07  # s until the next one of several begins to come in
_ALL_WORDS = 0.6  # s after which the last of them does at the latest
_PUSH_SECONDS = 0.5  # a word makes room for a longer one
_ROOM_SECONDS = 0.12  # … which waits so long, else it would lie on the others
_NOTHING = 0.05  # px nobody sees

Push = tuple[Slide, Slide]  # sideways and up


class Run(NamedTuple):
    """Words side by side that move and fade together."""

    line: Line
    row: int
    near: int
    far: int
    left: float
    right: float
    born: float
    push: Push | None


def joined(words: list[Word], lines: list[Line], now: float) -> list[Run]:
    """`words` as few runs as possible."""
    runs: list[Run] = []
    for word in sorted(words, key=lambda word: (word.line, word.near)):
        born = word.born if word.born > now - FADE_SECONDS else -math.inf
        last = runs[-1] if runs else None
        if last and (last.row, last.far, last.born, last.push) == (word.line, word.near, born,
                                                                   word.push):
            runs[-1] = last._replace(far=word.far, right=max(last.right, word.right))
        else:
            runs.append(Run(lines[word.line], word.line, word.near, word.far,
                            word.left, word.right, born, word.push))
    return runs


def twins_of(before: list[Word], after: list[Word],
             stay: dict[int, int]) -> list[tuple[Word, Word]]:
    """Every word that stays, with the one it was; `stay` says which word of the
    text was which. One that has to change its line is not among them: it does
    not fly there but comes in anew."""
    old = {(word.span, word.part): word for word in before}
    twins = [(word, old[stay[word.span], word.part]) for word in after
             if (stay.get(word.span), word.part) in old]
    lines: dict[int, Counter] = {}
    for word, twin in twins:
        lines.setdefault(word.line, Counter())[twin.line] += 1
    return [(word, twin) for word, twin in twins
            if twin.line == lines[word.line].most_common(1)[0][0]]


def leader(ways: list[float]) -> int:
    """Which word sets the pace: the last one, beside what was added. Not one
    that is alone with its way, it may be the same word by chance."""
    order = range(len(ways) - 1, -1, -1)
    often = Counter(round(way) for way in ways)
    return next((i for i in order if often[round(ways[i])] > 1), order[0])


def pushed(old: Push | None, aside: tuple[float, float], now: float,
           shared: dict[tuple, Push]) -> Push | None:
    """The way of a word that is `aside` of its place while the text moves.
    Words with the same way share one (`shared`), so they can be drawn as one."""
    if max(map(abs, aside)) < _NOTHING:
        return None
    if old and all(abs(slide.left(now) - way) < _NOTHING for slide, way in zip(old, aside)):
        return old
    key = (id(old), *(round(way * 32) for way in aside))
    if key not in shared:
        speeds = [slide.speed(now) for slide in old] if old else [0.0, 0.0]
        shared[key] = tuple(
            Slide(way, speed, _PUSH_SECONDS, now) for way, speed in zip(aside, speeds)
        )
    return shared[key]


def come_in(words: list[Word], stay: set[int], now: float,
            in_sight: Callable[[Word], bool]) -> None:
    """Let the words that do not `stay` (ids) fade in. Those side by side do so
    one after the other, and move with the word they follow."""
    beside = set(stay)
    for one, word in pairwise(words):
        if id(one) in beside and id(word) not in beside and one.line == word.line:
            word.push = one.push
            beside.add(id(word))
    for one, word in pairwise(words[::-1]):
        if id(one) in beside and id(word) not in beside and one.line == word.line:
            # At the start of a line it has its place, and pushes the others.
            if one.push and abs(one.push[1].left(now)) > _NOTHING:
                word.push = Slide(0.0, 0.0, _PUSH_SECONDS, now), one.push[1]
            beside.add(id(word))
    blocks = [list(block) for _, block in groupby(words, key=lambda word: id(word) in stay)]
    for block, after in zip(blocks, [*blocks[1:], []]):
        if id(block[0]) in stay:
            continue
        aside = after and after[0].line == block[-1].line and after[0].push is not block[-1].push
        later = _ROOM_SECONDS if aside else 0.0
        seen = [in_sight(word) for word in block]
        step = min(_NEXT_WORD, _ALL_WORDS / max(1, sum(seen) - 1))
        for word, counts in zip(block, seen):
            word.born = now + later
            later += step * counts
