"""The self-test's checks for how fast words run through the wide icon shapes
(#581), wired up in `selftest.py`: at one even pace, whatever the length of the
text, at the speed that is set, and what becomes of live text that comes faster
than that. The tools are those of `selftest_icon_words.py`."""

from __future__ import annotations

from collections.abc import Iterable
from itertools import groupby, pairwise, product
from typing import NamedTuple

from .selftest_icon_words import (
    _OFFER,
    _TICK,
    _WORD,
    _bare,
    _columns,
    _flow,
    _frames,
    _lines_off,
    _moved,
    _strength,
    _wait,
)

_PACE = 40.0  # units per second at the usual speed
_SPEEDS = 0.5, 1.0, 3.0  # the slowest one that can be set, the usual and the fastest
_LONG = " ".join([_OFFER] * 8)  # more than runs through any icon
_LONG_WORDS = (
    "Die Datenschutzgrundverordnung verpflichtet Verantwortliche außerdem, "
    "Verarbeitungstätigkeiten nachvollziehbar aufzuzeichnen, technische Schutzmaßnahmen "
    "regelmäßig weiterzuentwickeln und Aufsichtsbehörden unverzüglich über "
    "Sicherheitsverletzungen zu informieren, sobald es sie gibt."
)
_SPOKEN = (
    "Good morning everybody I would like to go through the plan for the next two weeks On Monday "
    "we finish the new icons and show them to the team After that we collect the comments and by "
    "Wednesday every one of them has an answer"
).split()
# How it is understood: so many words more, every so many seconds, and how many in all.
_ROUNDS, _WORDS, _SLOW = (7, 2.5, 37), (1, 0.3, 37), (1, 1.3, 16)


def _quick(shape: str, speed: float):
    """An icon that shows nothing but words, at `speed`."""
    widget = _bare(shape)
    widget.show()
    widget.set_text_speed(speed)
    return widget


def _behind(widget) -> float:
    """How much of the text is still to come in, in units of the only line or in
    lines of a card."""
    flow = _flow(widget)
    page = flow._page
    if page.rows > 1:
        return page.over - flow._top + flow._off(flow._slide)[1] / page.pitch
    start = flow._seen_at(page.words[-1])[0] - page.words[-1].left  # of the line
    return (start + page.over) / page.grid.scale


def _until_over(widget, text: str, tick: float):
    """Show `text` as a finished one, frame by frame until it is over."""
    over = []
    widget.transcript_over.connect(lambda: over.append(True))
    _wait(widget, 0.1)
    widget.set_transcript(text, 1)
    for at in _frames(widget, 60, tick):
        if over:
            return
        yield at
    raise AssertionError("it never ends")


def finished_text_runs_at_one_even_pace() -> None:
    """It rests at its beginning, runs at the pace that is set however long it
    is, and its last words stand long enough to be read. While it runs the icon
    draws as often as in a take, or it would stutter."""
    from .voice_mic_widget import _TICK_MS_IDLE, _TICK_MS_RECORDING

    for speed, text in ((1.0, _OFFER), *((speed, _LONG) for speed in _SPEEDS)):
        widget, tick = _quick("line", speed), 0.1 / max(1.0, speed)
        seen, way, rates, strong = None, [], [], []
        for _ in _until_over(widget, text, tick):
            seen, was = _columns(widget), seen
            way.append(_moved(was, seen) if was else 0)  # half units
            rates.append(widget._timer.interval())
            strong = _strength(widget) if not way[-1] else strong
        way[:4] = [0] * 4  # there the words of the icon at rest go
        runs = [i for i, step in enumerate(way) if step]
        first, last, soft = runs[0], runs[-1], round(0.5 / tick)
        assert 1.1 < first * tick < 1.6, (speed, "rests at its beginning for", first * tick)
        rest = (len(way) - last) * tick
        assert -0.1 < rest - max(1.2, 2.0 / speed) < 0.6, (speed, "rests at its end for", rest)
        assert max(strong[-12:]) > 200, (speed, "its end was never seen")
        steady = way[first + soft : last - soft]
        pace = sum(steady) / len(steady) / 2.0 / tick
        assert abs(pace / (_PACE * speed) - 1.0) < 0.02, (speed, len(text), "runs at", pace)
        assert max(steady) - min(steady) <= 2, (speed, len(text), "is not even", steady)
        assert set(rates[first + 1 : last - 1]) == {_TICK_MS_RECORDING}, (speed, set(rates))
        assert rates[first - 4] == rates[-1] == _TICK_MS_IDLE, "at rest it draws less often"

        widget, ups, top = _quick("card", speed), [], 0
        for at in _until_over(widget, text, 0.05):
            if _flow(widget)._top != top:
                top = _flow(widget)._top
                ups.append(at)
        stands, rest = max(1.2, 3.0 / speed), at - ups[-1]
        # Its first line can be read as long as those after it.
        assert 0.0 < ups[0] - stands < 0.2, (speed, "the first line stands for", ups[0])
        assert all(abs(b - a - 3.0 / speed) < 0.08 for a, b in pairwise(ups)), (speed, ups)
        assert -0.1 < rest - stands < 0.7, (speed, "rests at its end for", rest)


def finished_text_ends_within_half_a_minute() -> None:
    """At a slow speed less of it runs through, at a fast one not more. The signs
    of Japanese are twice as wide as letters, and the long words of German leave
    much of a card empty."""
    japanese = "日本語のテキストは空白なしで続きますので改行はどこでもできます。" * 9
    for shape in ("line", "card"):
        for text in (_LONG, _LONG_WORDS, japanese):
            took = [list(_until_over(_quick(shape, speed), text, 0.1))[-1] for speed in _SPEEDS]
            assert max(took) < 35.0, (shape, text[:9], "takes", took)
            if text is _LONG:
                assert min(took[:2]) > 15.0 and took[2] > 6.0, (shape, "is cut too short", took)
                assert took[2] < 0.6 * took[1], (shape, "more runs through", took)


class _Seen(NamedTuple):
    """What one frame of live text showed."""

    text: str
    behind: float
    columns: list[int]


def _spoken(widget, comes: tuple[int, float, int]) -> list[_Seen]:
    """Let `_SPOKEN` be understood bit by bit, the way a recogniser sends it: the
    beginning is missing after a while. All frames until the words are at rest."""
    count, every, words = comes
    widget.set_recording(True)
    _columns(widget, 1.0)  # from now on the words are laid out for this scaling
    seen, known, due = [], 0, 0.0
    for at in _frames(widget, 60):
        if known:
            seen.append(_Seen(_flow(widget).text, _behind(widget), _columns(widget, 1.0)))
        if at >= due and known < words:
            known, due = min(words, known + count), due + every
            widget.set_live_text(" ".join(_SPOKEN[max(0, known - 18) : known]))
        elif known == words and not widget._look.moving and not seen[-1].behind:
            return seen
    raise AssertionError("the end of the text is missing")


def _changes(seen: list[_Seen], usual: float) -> list[int]:
    """The frames in which other words of the same text took the place of those
    in sight: it went on by more than the `usual`."""
    return [i for i, (was, now) in enumerate(pairwise(seen), 1)
            if was.text == now.text and was.behind - now.behind > usual]


def _fades(seen: list[_Seen], i: int) -> bool:
    """Whether the words of frame `i` took the place of others softly."""
    def differ(a: _Seen, b: _Seen) -> float:
        return sum(map(abs, map(int.__sub__, a.columns, b.columns))) / sum(a.columns)

    # What runs is another picture every time, though not much of one.
    return differ(seen[i - 1], seen[i]) < differ(seen[i - 2], seen[i - 1]) + 0.25


def _longest(those: Iterable[bool]) -> int:
    """How many in a row are true at most."""
    return max((len(list(row)) for true, row in groupby(those) if true), default=0)


def _ran(seen: list[_Seen]) -> list[float]:
    """How far the text went on from each frame to the next in which it was the
    same."""
    return [was.behind - now.behind for was, now in pairwise(seen) if was.text == now.text]


def live_text_keeps_its_pace_and_keeps_up() -> None:
    """However fast one speaks, the words run no faster than finished text. When
    they fall too far behind, the newest ones softly take their place: not too
    often, and never does the icon show for long what was said long ago."""
    for speed, comes in [*product(_SPEEDS, (_ROUNDS, _WORDS)), (1.0, _SLOW)]:
        widget, step = _quick("line", speed), _PACE * speed * _TICK
        seen, about = _spoken(widget, comes), (speed, comes)
        left, right, _middle = widget._look.places.words
        changes = _changes(seen, step * 1.05)
        ran = [way for way in _ran(seen) if way <= step * 1.05]
        assert min(ran) > -0.01, (*about, "runs back", min(ran))
        assert max(ran) > 0.98 * step, (*about, "never gets to its pace", max(ran))
        jerk = max(abs(a - b) for a, b in pairwise(ran)) / step
        assert jerk < 0.4, (*about, "jerks", jerk)
        far = _longest(one.behind > right - left for one in seen) * _TICK
        # Where the words come singly the next ones are not far.
        assert far < (0.6 if comes == _WORDS else 2.0), (*about, "is far behind for", far)
        still = _longest(one.behind == 0.0 for one in seen[-round(3 / _TICK) :]) * _TICK
        assert still < 1.1, (*about, "moves on when all is in for", still)

        assert all(seen[i - 1].behind > right - left for i in changes), (*about, "changes early")
        assert all((b - a) * _TICK > 1.45 for a, b in pairwise(changes)), (*about, changes)
        assert all(_fades(seen, i) for i in changes), (*about, "changes at once", changes)
        assert comes != _SLOW or not changes, (*about, "one can speak that slowly", changes)
        full = next(i for i, one in enumerate(seen) if one.behind)
        dark = _longest(sum(one.columns) < 0.35 * sum(seen[-1].columns)
                        for one in seen[full:]) * _TICK
        assert dark < 0.4, (*about, "is nearly empty for", dark)

    # Many words at once, and right after such a change many more, and then none
    # for a while: each time the last of them are in sight as soon as the others
    # have been there long enough.
    widget = _quick("line", 1.0)
    widget.set_recording(True)
    widget.set_live_text(_OFFER)
    _wait(widget, 1.4)
    assert _behind(widget) > right - left, "the first words do not stay long enough"
    _wait(widget, 0.4)
    assert _behind(widget) < right - left, ("is far behind", _behind(widget))
    widget.set_live_text(f"{_OFFER} {_OFFER}")
    _wait(widget, 0.2)
    assert _behind(widget) > right - left, "it does not stay long enough"
    _wait(widget, 1.4)
    assert _behind(widget) < right - left, ("is still far behind", _behind(widget))


def live_text_on_a_card_goes_up_in_step() -> None:
    """One line after the other, and not two at once: when too many wait, the
    last two softly take the place of those in sight."""
    for speed, comes in [*product(_SPEEDS, (_ROUNDS, _WORDS)), (1.0, _SLOW)]:
        widget, about = _quick("card", speed), (speed, comes)
        seen = _spoken(widget, comes)
        ran = _ran(seen)
        assert min(ran) > -0.01, (*about, "goes back", min(ran))
        waits = _longest(one.behind >= 2 for one in seen) * _TICK
        assert waits < (1.75 if comes == _WORDS else 2.3), (*about, "two lines wait for", waits)
        changes = _changes(seen, 0.9)
        assert all(_fades(seen, i) for i in changes), (*about, "changes at once", changes)
        rests = [one.behind == round(one.behind) for one in seen]
        ups = [i for i, one in enumerate(seen[:-1]) if rests[i] and one.text == seen[i + 1].text
               and one.behind > seen[i + 1].behind]
        gaps = [(b - a) * _TICK for a, b in pairwise(ups)]
        least = max(0.5, 1.5 / speed) - 0.1
        assert all(gap > least for gap in gaps), (*about, "lines race", gaps)
        early = [i for i in changes if speed >= 1.0 and seen[i - 1].behind < 3]
        assert not early, (*about, "the lines could go up one by one", early)

    # The first ones stay as long as those after them.
    widget = _quick("card", 1.0)
    widget.set_recording(True)
    widget.set_live_text(_OFFER)
    stays = next(at for at in _frames(widget, 3) if _flow(widget)._top)
    assert stays > 1.4, ("the first line stays for", stays)


def newest_words_come_in_softly() -> None:
    """The old ones fade on their way, and only then come the new ones. Marks
    that hardly show take the place of words here, and the other way round."""
    words, marks = " ".join(_SPOKEN[:20]), " ".join("." * 60)
    for old, new in ((words, marks), (marks, words)):
        widget = _quick("line", 1.0)
        widget.set_recording(True)
        widget.set_live_text(f"{old} {new}")
        _wait(widget, 1.3)
        for _ in _frames(widget, 0.5):
            if _flow(widget)._changed:
                break
            before = _columns(widget)
        assert _flow(widget)._changed, "the newest words do not come"
        _wait(widget, 5 * _TICK)
        after = _columns(widget)
        ink = sum(after) / sum(before)
        assert 0.4 < ink < 0.8, (old[:4], "the old ones go too fast, or new ones come", ink)
        if old == words:
            # At the usual pace it is 8 pixels in 6 frames.
            way = _moved([round(strong * ink) for strong in before], after)
            assert 6 <= way <= 10, ("they stop while they go", way)
        _wait(widget, 1.0)
        assert (sum(_columns(widget)) > 2 * sum(before)) == (new == words), (new[:4], "is missing")


def live_text_is_always_in_sight() -> None:
    """When all that was in sight is cut off, the newest words come in at once.
    So they do when all is corrected, and then they stay as long as any."""
    said = " ".join(_SPOKEN)
    for shape in ("line", "card"):
        widget = _quick(shape, 1.0)
        widget.set_recording(True)
        widget.set_live_text(said)
        _wait(widget, 0.6)
        full = sum(_columns(widget, 1.0))
        widget.set_live_text(f"{said} {_OFFER}")  # a phrase that is late
        ink, lines = [], []
        for _ in _frames(widget, 1.0):
            ink.append(sum(_columns(widget, 1.0)))
            lines.append(_lines_off(widget))
        dark = _longest(some < 0.35 * full for some in ink) * _TICK
        assert dark < 0.4, (shape, "is nearly empty for", dark)
        assert max(lines) < 2.0, (shape, "lines race by", max(lines))

        widget.set_live_text(_WORD)
        _wait(widget, 2.0)
        widget.set_live_text(_OFFER)
        _wait(widget, 0.3)
        widget.set_live_text(" ".join([_OFFER, *_SPOKEN[:25]]))
        _wait(widget, _TICK)
        behind, runs = _behind(widget), 1.1 * _PACE * (shape == "line")
        _wait(widget, 1.1)
        assert behind - _behind(widget) <= runs, (shape, "does not stay", behind, _behind(widget))
        _wait(widget, 0.3)
        assert behind - _behind(widget) > 2 * runs, (shape, "stays", behind, _behind(widget))


def new_speed_counts_at_once() -> None:
    """Also for text that is running: it goes on from where it is, without a jump
    or a jerk. That is what the slider in the settings does."""
    slider = [(0.5 + i / 24, _TICK) for i in range(60)]  # another speed at every frame
    for live in (False, True):
        widget = _quick("line", 1.0)
        widget.set_recording(live)
        if live:
            widget.set_live_text(_OFFER)
        else:
            widget.set_transcript(_LONG, 1)
        _wait(widget, 1.7)
        behind, last = _behind(widget), 1.0
        for speed, seconds in [(0.5, 0.3), (1.0, 0.3), *([] if live else [(3.0, 0.3), (0.5, 0.3),
                                                                          *slider, (3.0, 0.3)])]:
            widget.set_text_speed(speed)
            ways = []
            for _ in _frames(widget, seconds):
                behind, was = _behind(widget), behind
                ways.append((was - behind) / _TICK / _PACE)
            low, high = sorted((last, speed))
            assert low - 0.01 < min(ways) and max(ways) < high + 0.01, (live, speed, ways)
            jerk = max(abs(a - b) for a, b in pairwise([last, *ways]))
            assert jerk < 0.3 * (high - low) + 0.01, (live, speed, "jerks", ways)
            last = ways[-1]
        assert abs(last - speed) < 0.01, (live, "runs at", last)

    # The next line of a card comes sooner or later.
    for speed, due in ((3.0, 1.0), (0.5, 6.0)):
        widget = _quick("card", 1.0)
        widget.set_transcript(_LONG, 1)
        next(at for at in _frames(widget, 9) if _flow(widget)._top)
        _wait(widget, 0.8)
        widget.set_text_speed(speed)
        after = next(at for at in _frames(widget, 9) if _flow(widget)._top == 2)
        assert abs(0.8 + after - due) < 0.05, (speed, "the next line comes after", after)


LIGHT_CHECKS = [
    ("finished text runs through the icon at one even pace", finished_text_runs_at_one_even_pace),
    ("finished text on the icon ends within half a minute",
     finished_text_ends_within_half_a_minute),
    ("live text on the icon keeps its pace and keeps up", live_text_keeps_its_pace_and_keeps_up),
    ("live text on a card goes up in step", live_text_on_a_card_goes_up_in_step),
    ("newest words on the icon come in softly", newest_words_come_in_softly),
    ("live text on the icon is always in sight", live_text_is_always_in_sight),
    ("new speed of the text on the icon counts at once", new_speed_counts_at_once),
]
