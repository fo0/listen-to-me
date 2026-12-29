"""The self-test's checks for what the wide icon shapes draw around their words
(#576), wired up in `selftest.py`: the voice, the clock and a download each keep
to their place, and one state turns into the other without a jump."""

from __future__ import annotations

import itertools

from .icon_shapes import CARD, LINE
from .selftest_icon_styles import _TOLD, _difference, _icon, _picture, _run, _stop, _styles
from .selftest_icon_words import _frames, _wait

_SAID = "Please check the offer by Friday"
_LEVELS = 0.0, 0.9


def _kinds() -> list[tuple[str, str]]:
    return [(style, shape) for shape in (LINE, CARD) for style in _styles()]


def _part(picture: tuple[bytes, int], *box: float) -> bytes:
    """What a picture shows in `box`: left, right, top and bottom in units."""
    data, wide = picture
    left, right, top, bottom = (round(units * wide / 192) for units in box)
    return b"".join(
        data[4 * (y * wide + left) : 4 * (y * wide + right)] for y in range(top, bottom)
    )


def _farthest(a: bytes, b: bytes) -> int:
    """How much the pixel changes that changes most, 0 to 255."""
    return max(abs(x - y) for x, y in zip(a, b, strict=True))


def _take(style: str, shape: str, level: float, words: str = ""):
    """An icon in a take of twelve seconds, and what was understood of it."""
    widget = _icon(style, "recording", shape=shape, level=level)
    widget.set_clock("0:12")
    widget.set_live_text(words)
    return _stop(_run(widget, 60, level))


def _changes(widget, state: str, ratio: float = 1.0, box=(0, 192, 0, 44)):
    """How much each picture on the way to `state` differs from the one before
    it, and the last one from the first."""
    _wait(widget, 0.05, 0.0)  # `_stop` moved one clock of the icon, not all of them
    recording, processing, download = _TOLD[state]
    widget.set_recording(recording)
    widget.set_processing(processing)
    widget.set_progress(widget.anim.progress, active=download)
    seen = [_part(_picture(widget, ratio), *box)]
    for _ in _frames(widget, 0.8, level=0.0):
        seen.append(_part(_picture(widget, ratio), *box))
    return [_difference(a, b) for a, b in itertools.pairwise(seen)], _difference(seen[0], seen[-1])


# ----------------------------------------------------------------- the checks


def voice_keeps_to_its_place() -> None:
    """Without words the voice fills their place up to the clock, and that is
    not touched. With words it is seen beside or below them."""
    for style, shape in _kinds():
        icons = [_take(style, shape, level) for level in _LEVELS]
        shown = [_picture(widget) for widget in icons]
        look = icons[0]._look
        (left, end, middle), right = look.room, look.places.words[1]
        for i in range(4):
            quarter = (left + (end - left) * i / 4, left + (end - left) * (i + 1) / 4)
            seen = _difference(*(_part(p, *quarter, middle - 8, middle + 8) for p in shown))
            assert seen > 7.0, (style, shape, "no voice in this quarter", i, seen)
        off = _farthest(*(_part(p, end + 4, right, middle - 8, middle + 8) for p in shown))
        assert off < 60, (style, shape, "the voice reaches the clock", off)

        shown = [_picture(_take(style, shape, level, _SAID)) for level in _LEVELS]
        beside = look.places.words[0]
        for box in ([(0, beside, 0, 22), (0, beside, 22, 44)] if shape == LINE
                    else [(0, 192, 48, 64)]):
            seen = _difference(*(_part(p, *box) for p in shown))
            assert seen > 5.0, (style, shape, "no voice beside the words", box, seen)

        # What is said about a download has the inside of the icon for itself.
        shown = [_picture(_icon(style, "recording, download", shape=shape, level=level))
                 for level in _LEVELS]
        off = _farthest(*(_part(p, 24, 168, 12, look.height - 12) for p in shown))
        assert off < 60, (style, shape, "the voice reaches a download", off)


def voice_leaves_before_the_clock_comes() -> None:
    """From the strip below the words the voice of a card goes up into their
    place, as far as the clock: out of the way before that can be seen."""
    for (style, shape), words in itertools.product(_kinds(), (_SAID, "")):
        ways = []
        for level in _LEVELS:
            if words:
                widget = _take(style, shape, level, words)
                _wait(widget, 0.05, level)
                widget.set_live_text("")
            else:
                widget = _icon(style, "idle", shape=shape)
                _wait(widget, 0.05, level)
                widget.set_recording(True)
                widget.set_clock("0:12")
            look = widget._look
            right, middle = look.places.words[1], look.room[2]
            box = look.room[1] + 4, right, middle - 8, middle + 8
            ways.append([_part(_picture(widget), *box)
                         for _ in _frames(widget, 0.5, level=level) if look.fill > 0.5])
        for silent, loud in zip(*ways, strict=True):
            off = _farthest(silent, loud)
            assert off < 110, (style, shape, words, "the voice is under the clock", off)


def wide_icons_change_softly() -> None:
    """No picture brings much of the way from one state to the other at once,
    not even where a line sits on whole pixels. Nor does the microphone vanish."""
    ways = [*itertools.pairwise(["idle", "recording", "processing", "idle", "download",
                                 "recording, download", "download", "idle"])]
    for style, shape in _kinds():
        for before, after in ways:
            widget = _icon(style, before, 48, shape, level=0.0, progress=0.4)
            steps, whole = _changes(widget, after, box=(0, 192, 0, widget._look.height))
            assert max(steps) < 0.45 * whole, (
                style, shape, before, after, "a jump", max(steps), whole)
        if (style, shape) == ("standard", CARD):  # there it moves into a corner
            continue
        widget = _icon(style, "idle", shape=shape, level=0.0)
        x, y, size = widget._look.places.mic
        box = x - 8 * size, x + 8 * size, y - 11 * size, y + 11 * size
        steps, whole = _changes(widget, "recording", box=box)
        assert max(steps) < 0.45 * whole, (style, shape, "the microphone", max(steps), whole)


def second_take_starts_like_the_first() -> None:
    """Nothing of a loud take is left when the next one starts."""
    for style, shape in _kinds():
        shown = []
        for before in (0, 60):
            widget = _icon(style, "idle", shape=shape, level=0.0)
            widget.set_recording(before > 0)
            _run(widget, before, 0.9)
            widget.set_recording(False)
            _run(widget, 160 - before, 0.0)
            widget.set_recording(True)
            widget.set_clock("0:00")
            shown.append(_picture(_stop(_run(widget, 4, 0.0)))[0])
        assert _difference(*shown) < 0.05, (style, shape, _difference(*shown))


def bars_show_what_was_said() -> None:
    """The bars of the modern icon are high where it was loud and low where it
    was not, and glide on with the time instead of hopping."""
    for shape in (LINE, CARD):
        for one, other in ((0.9, 0.1), (0.1, 0.9)):
            widget = _icon("modern", "recording", shape=shape, level=one)
            widget.set_clock("0:12")
            _run(_run(widget, 40, one), 16, other)
            left, end, middle = widget._look.room
            half, shown = (left + end) / 2, _picture(widget)
            older, newer = (
                sum(value > 200 for value in _part(shown, *ends, middle - 18, middle + 18)[1::4])
                for ends in ((left, half), (half, end))
            )
            loud, quiet = (older, newer) if one > other else (newer, older)
            assert loud > 1.7 * quiet, (shape, one, other, loud, quiet)
        widget = _take("modern", shape, 0.5)
        _wait(widget, 0.05)
        seen = []
        for _ in _frames(widget, 0.4):
            seen.append(_part(_picture(widget), left, end, middle - 18, middle + 18))
        steps = [_difference(a, b) for a, b in itertools.pairwise(seen)]
        assert 0.0 < max(steps) < 2.0 * min(steps), (shape, "it hops", min(steps), max(steps))


def lights_of_the_classic_icon_stay_put() -> None:
    """A wider clock takes lights away at the end of the row, the others do not
    move. And the lamp on the frame says that the icon listens."""
    for shape in (LINE, CARD):
        for size, ratio in ((48, 1.0), (64, 1.0), (64, 1.5)):
            widget = _icon("classic", "recording", size, shape, level=0.0)
            widget.set_clock("9:59")
            _run(widget, 20, 0.0)
            left, end, middle = widget._look.room
            row = left, end - 40, middle - 4, middle + 4
            before = _part(_picture(widget, ratio), *row)
            for clock in ("10:00", "1:00:00", "0:00"):
                widget.set_clock(clock)
                for _ in _frames(widget, 0.5, level=0.0):
                    off = _farthest(before, _part(_picture(widget, ratio), *row))
                    assert off < 8, (shape, size, ratio, clock, "the lights move", off)
        middle = widget._look.height / 2
        dark, lit = (
            _part(_picture(_icon("classic", state, shape=shape, level=0.0)),
                  3, 8, middle - 3, middle + 3)
            for state in ("idle", "recording")
        )
        redder = sum(lit[2::4]) - sum(dark[2::4])
        assert redder > 40 * len(lit) / 4, (shape, "the lamp is not lit", redder)


def download_starts_at_the_top_of_the_standard_icon() -> None:
    """The line around the icon goes clockwise from the middle of its top edge."""
    for shape in (LINE, CARD):
        shown = [_picture(_icon("standard", "download", shape=shape, progress=progress))
                 for progress in (0.02, 0.12)]
        bottom = 44 if shape == LINE else 64
        for box, seen in (((96, 192, 0, 10), True), ((96, 192, 10, bottom), False),
                          ((66, 95, 0, bottom), False)):  # left of that is the number
            change = _difference(*(_part(p, *box) for p in shown))
            assert (change > 2.0) if seen else (change < 0.05), (shape, box, change)


LIGHT_CHECKS = [
    ("voice on a wide icon keeps to its place", voice_keeps_to_its_place),
    ("voice on a wide icon leaves before the clock comes", voice_leaves_before_the_clock_comes),
    ("wide icons change softly", wide_icons_change_softly),
    ("second take on a wide icon starts like the first", second_take_starts_like_the_first),
    ("modern icon's bars show what was said", bars_show_what_was_said),
    ("classic icon's lights stay put", lights_of_the_classic_icon_stay_put),
    ("standard icon's download starts at the top", download_starts_at_the_top_of_the_standard_icon),
]
