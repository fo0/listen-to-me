"""The self-test's checks for the words on the wide icon shapes (#576) while one
speaks, wired up in `selftest.py`: they stay where they are when a recogniser
rewrites them, and run no faster than one can read. Most of them measure painted
pixels, on an icon that shows nothing but its words. What the icon says when is
up to `selftest_icon_words_read.py`, how fast text runs at which speed to
`selftest_icon_words_pace.py`."""

from __future__ import annotations

import math
import types

from .selftest_icon_styles import _icon, _picture

_TICK = 1 / 60
# Upright strokes close together: a word is as strong as `_strength` all over.
_WORD, _WORD_FROM_RIGHT = "HHHH", "דדדד"
_OFFER = "Please check the offer by Friday and let me know so we can plan the handover."


# ------------------------------------------------------------------ the tools

def _bare(shape: str, size: int = 64, ink=None):
    """An icon at rest on which only the words are painted, plainly or in `ink`."""
    from .icon_wide import Ink, WideLook
    from .icon_wide_standard import StandardWide

    class Bare(WideLook):
        INK = ink or Ink()
        PLACES = StandardWide.PLACES

        def _draw(self, canvas, anim) -> None:
            pass

    widget = _icon("standard", "idle", size, shape)
    widget._look = Bare(shape, widget.caption, widget.anim)
    _picture(widget, 2.0)  # the words are laid out for the screen it was painted on
    return widget


def _frames(widget, seconds: float, tick: float = _TICK, level: float = 0.5):
    """Let the icon run for `seconds` on a clock of its own, frame by frame."""
    from . import icon_anim

    anim, real = widget.anim, icon_anim.time
    now = anim._t0 + anim.t
    icon_anim.time = types.SimpleNamespace(perf_counter=lambda: now)
    try:
        for i in range(round(seconds / tick)):
            now += tick
            widget.set_levels_full(level, level, level, level)
            widget._on_tick()
            yield i * tick
    finally:
        icon_anim.time = real


def _wait(widget, seconds: float, level: float = 0.5) -> None:
    for _ in _frames(widget, seconds, level=level):
        pass


def _flow(widget):
    """The text that is to be read now."""
    return widget._look._words._layers[-1].flows[-1]


def _lines_off(widget) -> float:
    """How many lines the whole text is above or below its place."""
    flow = _flow(widget)
    return abs(flow._off(flow._slide)[1]) / flow._page.pitch


def _come_to_rest(widget) -> None:
    """Let the icon run until all its words are where they have to go."""
    _wait(widget, 0.5)  # what is new to it
    for _ in _frames(widget, 30):
        if not widget._look.moving and not _flow(widget)._waits:
            return
    raise AssertionError("the words do not come to rest")


def _room(widget, ratio: float) -> tuple[int, int]:
    """The words' place, in pixels of a picture."""
    left, right, _middle = widget._look.places.words
    scale = widget.width() * ratio / 192.0
    return round(left * scale), math.floor(right * scale)


def _strength(widget, ratio: float = 2.0) -> list[int]:
    """How strong the words are in each column of their place: the brightest
    pixel in it or right beside it, where a letter may leave a gap."""
    data, wide = _picture(widget, ratio)
    left, right = _room(widget, ratio)
    columns = [max(data[4 * x + 3 :: 4 * wide]) for x in range(left, right)]
    return [max(columns[max(0, x - 3) : x + 4]) for x in range(len(columns))]


def _columns(widget, ratio: float = 2.0) -> list[int]:
    """How much is written in each column of the words' place."""
    data, wide = _picture(widget, ratio)
    left, right = _room(widget, ratio)
    return [sum(data[4 * x + 3 :: 4 * wide]) for x in range(left, right)]


def _moved(before: list[int], after: list[int], most: int = 12) -> int:
    """How far the text went to the left between two pictures, in pixels. The
    ends of the room do not count: there words come and go."""
    near, far = len(before) // 4, 3 * len(before) // 4
    return min(range(-most, most + 1), key=lambda way: (sum(
        abs(a - b) for a, b in zip(before[near:far], after[near - way : far - way])
    ), abs(way)))


def _lines(widget) -> list[list[str]]:
    """The words of each line, in sight or not."""
    page = _flow(widget)._page
    return [[word.text for word in page.words if word.line == row]
            for row in range(len(page.lines))]


def _said(shape: str, text: str, ratio: float = 2.0, ink=None):
    """An icon at rest that has never said anything but `text`."""
    widget = _bare(shape, ink=ink)
    widget.set_recording(True)
    widget.set_live_text(text)
    _picture(widget, ratio)
    _come_to_rest(widget)
    return widget


def _fresh(shape: str, text: str, ratio: float = 2.0) -> bytes:
    """What an icon paints that has never said anything but `text`."""
    return _picture(_said(shape, text, ratio), ratio)[0]


# ----------------------------------------------------------------- the checks


def a_line_starts_at_one_end_and_keeps_the_other() -> None:
    """What was said first stands at the start of the line. Once there is more
    than fits, the last words stand at its end and the others leave softly. In
    a script from right to left it is the other way round, and a word of the
    other direction has its place there like every other."""
    for sign, word, other in ((1, _WORD, _WORD_FROM_RIGHT), (-1, _WORD_FROM_RIGHT, _WORD)):
        widget = _bare("line")
        widget.set_recording(True)
        widget.set_live_text(word)
        _wait(widget, 1)
        seen = _strength(widget)[::sign]
        assert min(seen[2:20]) > 250, (word, "does not start at the end of the room", seen[:20])
        assert not any(seen[len(seen) // 2 :]), (word, "reaches too far")

        widget.set_live_text(f"{word} {word}")
        frames = [_strength(widget)[::sign] for _ in _frames(widget, 0.4)]
        end = max(x for x, strong in enumerate(frames[-1]) if strong > 250)
        assert frames[1][end - 4] < 100, (word, "a new word is there at once")
        assert frames[-1][end - 4] > 250, (word, "a new word does not come in")
        assert min(min(seen[2:20]) for seen in frames) > 250, (word, "the first word flickers")

        gap = frames[-1].index(0)
        first = _columns(widget)[::sign][:gap]
        widget.set_live_text(f"{word} {word}!!!")
        for _ in _frames(widget, 0.4):
            assert _columns(widget)[::sign][:gap] == first, (word, "the next word lies on it")
        widget.set_live_text(word)
        way = [max(_strength(widget)[::sign][gap:]) for _ in _frames(widget, 0.4)]
        assert max(a - b for a, b in zip([255, *way], way)) < 80, (word, "it does not fade", way)
        assert not way[-1], (word, "the last word stays", way)
        widget.set_live_text(f"{word} {other}")
        _wait(widget, 1)
        ink = sum(_columns(widget))
        alone = [sum(_columns(_said("line", one))) for one in (word, other)]
        assert abs(ink - sum(alone)) < 0.04 * ink, (word, other, "are not both there", ink, alone)

        for last in (other, word):
            widget.set_live_text(" ".join([word] * 8 + [last]))
            _come_to_rest(widget)
            seen = _strength(widget)[::sign]
            assert min(seen[-20:-2]) > 250, (word, last, "is not at the end", seen[-20:])
        # 15 units are 30 pixels here.
        assert seen[1] < 40 and 60 < max(seen[10:20]) < 200 < max(seen[32:60]), (
            word, "no soft end", seen[:60])

        # Of several new words one comes after the other.
        widget.set_live_text("")
        _wait(widget, 1)
        widget.set_live_text(" ".join([word[0]] * 4))
        frames = [_strength(widget)[::sign] for _ in _frames(widget, 0.6)]
        there = [x for x, strong in enumerate(frames[-1]) if strong > 250]
        came = [next(i for i, seen in enumerate(frames) if seen[x] > 128)
                for x in (there[0], there[-1])]
        assert came[1] >= came[0] + 3, (word, "all come at once", came)


def corrected_text_keeps_its_place() -> None:
    """The recogniser sends the whole text again and again. What was there
    before stays where it is on the screen, and only what comes after a longer
    word is pushed along, from where it was."""
    widget = _bare("line")
    widget.set_recording(True)
    widget.set_live_text("so we six go")
    _wait(widget, 1)
    before, picture = _columns(widget), _picture(widget, 2.0)
    widget.set_live_text("so  we six go ")
    _wait(widget, _TICK)
    assert not widget._look.moving and _picture(widget, 2.0) == picture, "the same text moves"

    widget.set_live_text("so we seven go")
    frames = [_columns(widget) for _ in _frames(widget, 1)]
    words = {word.text: word for word in _flow(widget)._page.words}
    start = int(words["seven"].left) - 3
    assert all(frame[:start] == before[:start] for frame in frames), "the words before it move"
    jump = sum(map(abs, map(int.__sub__, frames[0], before))) / sum(before)
    assert jump < 0.05, ("the words after it jump", jump)
    assert frames[-1] != before

    # Said word by word, corrected or told at once: in the end it looks the same.
    # On a card too, one word in front does not push the others to the next line.
    said = ["one two", "well one two", "well one two and three four, five, six"]
    for shape, texts in (("card", said[:2]), ("line", [*said, "well one two of six", "a nine"])):
        widget = _bare(shape)
        widget.set_recording(True)
        for text in texts:
            widget.set_live_text(text)
            _picture(widget, 2.0)
            _come_to_rest(widget)
            assert _picture(widget, 2.0)[0] == _fresh(shape, text), (shape, text)

    # A new word at the start of a line comes in there, not from outside the room.
    widget = _bare("card")
    widget.set_recording(True)
    widget.set_live_text("go home")
    _wait(widget, 1)
    widget.set_live_text("Tomorrow go home")
    for _ in _frames(widget, 1):
        data, wide = _picture(widget, 2.0)
        outside = [max(data[4 * x + 3 :: 4 * wide]) for x in range(_room(widget, 2.0)[0] - 1)]
        assert not max(outside), ("the first word comes from outside", outside)

    # Corrected in several places, the words after the last one do not even blink.
    widget = _bare("line")
    widget.set_recording(True)
    widget.set_live_text(f"{_OFFER} {_WORD}")
    _come_to_rest(widget)
    widget.set_live_text(f"{_OFFER} {_WORD}".replace("check", "read").replace("plan", "do"))
    frames = [_strength(widget)[-20:-2] for _ in _frames(widget, 1.5)]
    assert min(map(min, frames)) > 180, ("the last word blinks", frames)


def rounds_of_a_recogniser_can_be_read_along() -> None:
    """How the text of a local engine comes: some new words at once every 2.5 s,
    a correction here and there, and the beginning missing at each round."""
    said = ("Good morning everybody I would like to go through the plan for the next two weeks On "
            "Monday we finish the new icons and show them to the team After that we collect the "
            "comments and by Wednesday every one of them has an answer").split()
    rounds = [said[max(0, end - 18) : end] for end in (7, 14, 20, 29, 36, 44)]
    rounds[3] = ["weeks." if word == "weeks" else "a" if word == "two" else word
                 for word in rounds[3]]

    widget = _bare("line")
    widget.set_recording(True)

    def ways(seconds: float) -> list[float]:
        """How far the words go from frame to frame, in units, but for the time
        in which the newest come in at the place of others."""
        found, seen = [], _columns(widget)
        for _ in _frames(widget, seconds):
            seen, was = _columns(widget), seen
            if _flow(widget)._now - _flow(widget)._changed > 0.7:
                found.append(_moved(was, seen) / 2)
        return found

    for i, words in enumerate(rounds):
        widget.set_live_text(" ".join(words))
        way = ways(2.5)
        assert way[0] <= 0.5 and min(way) >= 0.0, (i, "it jumps or runs back", way)
        # At 40 units a second it is two thirds of a unit.
        assert max(way) <= 1.0, (i, "too fast to be read", way)
        assert sum(way) > 40, (i, "it does not run", way)
        # The first words are there from their beginning, and take their time.
        assert not i or max(way[-12:]) == 0.0, (i, "still running when the next words come", way)
    # The next words come while the last ones still run in: no stop, no jerk.
    way, more = [0.5], "Before lunch we talk about the shape of the icon and the colours".split()
    for count in range(3, len(more) + 1, 3):
        widget.set_live_text(" ".join(rounds[-1] + more[:count]))
        way += ways(0.8)
    assert 0.5 <= min(way[20:]) and max(way) <= 1.0, ("it stops or jerks", way)

    # Only a capital is another: the word goes over into it without a gap.
    widget = _said("line", "HH hHHH HH")
    word = _flow(widget)._page.words[1]
    widget.set_live_text("HH HHHH HH")
    for _ in _frames(widget, 0.5):
        seen = min(_strength(widget)[int(word.left) + 4 : int(word.right) - 12])
        assert seen > 100, ("a word that got a capital is gone meanwhile", seen)

    # A word that is far from where it was does not run across those that come
    # in between: it comes in where it is now.
    text = "so go"
    while (page := _flow(_said("line", text))._page).words[-1].left < 0.55 * page.room:
        text = f"so {text}"
    widget = _said("line", "go")
    widget.set_live_text(text)
    places = {round(_flow(widget)._seen_at(_flow(widget)._page.words[-1])[0])
              for _ in _frames(widget, 0.5)}
    assert not _flow(widget).cut_off and len(places) == 1, ("a word runs across", places)

    # What was corrected and has faded away is not kept until the talking stops.
    for count in range(20):
        widget.set_live_text(" ".join([*more, *map(str, range(count)), "or", "so"]))
        _wait(widget, 0.3)
        flow = _flow(widget)
        assert widget._look.moving, "nothing runs"
        assert all(flow._now - ghost.since < 0.5 for ghost in flow._ghosts), "it is still kept"

    # The end is taken back, all that was in sight or all but a short word: the
    # line is not empty until the rest has run in from outside.
    for said, more, stopped in ((_OFFER, " Thank you all for watching and see you again", False),
                                (f"{_OFFER} It is at 5", "", True)):
        widget = _said("line", said + more)
        widget.set_live_text(said + more, stopped=stopped)
        _come_to_rest(widget)
        widget.set_live_text(said)
        full = sum(_columns(_said("line", said)))
        ink = [sum(_columns(widget)) / full for _ in _frames(widget, 2)]
        empty = sum(one < 0.4 for one in ink) * _TICK
        assert empty < 0.25 and ink[-1] > 0.98, (said, "is empty for", empty, ink)

    widget = _bare("card")
    widget.set_recording(True)
    for i, words in enumerate(rounds):
        flow = _flow(widget)
        old, top = _lines(widget), flow._top
        before = _columns(widget)
        widget.set_live_text(" ".join(words))
        ups, last = [], None
        for at in _frames(widget, 2.5):
            flow = _flow(widget)
            if last is None and i:
                jump = sum(map(abs, map(int.__sub__, _columns(widget), before)))
                assert jump < 0.1 * sum(before), (i, "the card jumps", jump, sum(before))
                assert not top or not set(old[top]) <= set(words) or old[top][0] in [
                    line[0] for line in _lines(widget)
                ], (i, "broken anew", old, _lines(widget))
            elif last is not None and flow._top != last:
                ups.append(at)
            last = flow._top
        assert flow._top >= len(_lines(widget)) - 3, (i, "the last lines are missing")
        assert all(b - a >= 1.45 for a, b in zip(ups, ups[1:])), (i, "rows race", ups)
    _come_to_rest(widget)
    # Words more above the two lines in sight do not wrap those anew, not even
    # when one of them needs a line for itself.
    lines, before = _lines(widget), _picture(widget, 2.0)
    count = len(lines)
    while len(_lines(widget)) == count:
        lines[-3].insert(1, "so")
        widget.set_live_text(" ".join(word for line in lines for word in line))
        _wait(widget, 1)
        assert _lines(widget)[-2:] == lines[-2:], ("wrapped anew", lines, _lines(widget))
        assert _picture(widget, 2.0) == before, "lines out of sight move those in sight"


def card_never_breaks_a_line_anew() -> None:
    """Words that come later do not move those of the lines above, and a line
    on its own stands in the middle of the two."""
    widget = _bare("card")
    widget.set_recording(True)
    words, lines = (_OFFER + " " + _OFFER).split(), []
    for count in range(1, len(words) + 1):
        widget.set_live_text(" ".join(words[:count]))
        _wait(widget, 0.7)
        now = _lines(widget)
        assert now[: len(lines) - 1] == lines[:-1], ("broken anew", lines, now)
        lines = now
        data, wide = _picture(widget, 2.0)
        rows = [max(data[4 * wide * y + 3 : 4 * wide * (y + 1) : 4]) for y in range(128)]
        inked = [y for y, strong in enumerate(rows) if strong > 128]
        middle = (inked[0] + inked[-1]) / 4  # in units
        off = middle - widget._look.places.words[2]
        assert abs(off) < 3, (count, "is not in the middle", off, inked)
        assert (inked[-1] - inked[0] < 30) == (len(now) == 1), (count, now, inked)

    # One word more in front, and another has to go down to the next line. It
    # comes in there: nothing flies from one line to the other.
    page = _flow(_said("card", "llll"))._page
    long = "l" * int(0.46 * page.room / (page.words[0].right / 4))
    widget = _said("card", f"{long} then {long} a b")
    widget.set_live_text(f"{long} {long} then {long} a b")
    for _ in _frames(widget, 1):
        flow = _flow(widget)
        rows = [flow._seen_at(word)[1] - word.line * flow._page.pitch for word in flow._page.words]
        assert max(rows) - min(rows) < 2, ("a word flies to the next line", _lines(widget), rows)
    assert _lines(widget) == [[long, long], ["then", long, "a", "b"]], _lines(widget)


def words_keep_their_place_on_another_screen() -> None:
    """Moved to a monitor with another scaling, or made larger, the icon goes on
    with every word in sight where it was."""
    for shape in ("line", "card"):
        widget = _bare(shape)
        widget.set_recording(True)
        widget.set_live_text("Hello, please")
        _picture(widget, 1.0)
        _wait(widget, 1)
        widget.set_live_text(f"Hello, {_OFFER}")
        moving = compared = 0
        for ratio in (1.5, 1.0, 1.25, 2.0):
            _wait(widget, 0.12)
            flow = _flow(widget)
            places = []
            for now in (flow._page.grid.scale, ratio):
                _picture(widget, now)
                assert flow._page.grid.scale == now, "not laid out for the new screen"
                lines = [(line[0], len(flow._page.lines)) for line in _lines(widget)]
                places.append([
                    (*(way / now for way in flow._seen_at(word)), lines[word.line],
                     flow._page.edge(word) / now) for word in flow._page.words
                ])
            moving += widget._look.moving
            row = flow._page.pitch / ratio
            # Letters come in whole pixels, so a line may have to break earlier …
            seen = [(was, is_now) for was, is_now in zip(*places)
                    if -13 <= was[0] <= 141 and was[2] == is_now[2]]
            compared += len(seen)
            # … and is longer or shorter by a bit, which the words in sight share.
            longer = [is_now[3] - was[3] for was, is_now in seen] or [0]
            most = max(longer) - min(longer) + 1
            for was, is_now in seen:
                assert abs(was[0] - is_now[0]) < most and abs(was[1] - is_now[1]) < 0.2 * row, (
                    shape, ratio, most, was, is_now)
        assert moving > 1 and compared > 3, (shape, "nothing to compare", moving, compared)
        _come_to_rest(widget)
        if shape == "line":  # a card keeps the line breaks it had
            assert _picture(widget, 2.0)[0] == _fresh(shape, f"Hello, {_OFFER}"), (
                "not what an icon there would show")

    # At rest too the upper line stays where it is, also if the text above or
    # below it needs a line more on the new screen. That one comes in softly.
    words = _OFFER.split()
    for count in range(5, len(words) + 1):
        text = " ".join(words[:count])
        widget = _bare("card")
        widget.set_recording(True)
        widget.set_live_text(text)
        for ratio in (1.0, 1.5, 1.25):
            before = _lines(widget)[_flow(widget)._top][0]
            _picture(widget, ratio)
            if ratio == 1.0:
                _wait(widget, 1)
                continue
            flow, starts = _flow(widget), [line[0] for line in _lines(widget)]
            assert starts[flow._top] == before, (text, ratio, "wrapped anew", before, starts)
            _come_to_rest(widget)
            assert flow._top == max(0, len(starts) - 2), (text, ratio, "the end is missing")


LIGHT_CHECKS = [
    ("a line of words starts at one end and keeps the other",
     a_line_starts_at_one_end_and_keeps_the_other),
    ("corrected words on the icon keep their place", corrected_text_keeps_its_place),
    ("a recogniser's rounds can be read along on the icon",
     rounds_of_a_recogniser_can_be_read_along),
    ("card never breaks a line of words anew", card_never_breaks_a_line_anew),
    ("words on the icon keep their place on another screen",
     words_keep_their_place_on_another_screen),
]
