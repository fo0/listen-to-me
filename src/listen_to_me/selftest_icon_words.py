"""The self-test's checks for the words on the wide icon shapes (#576), wired up
in `selftest.py`: they stay where they are while a recogniser rewrites them, run
no faster than one can read, and stand still when nothing happens. Most of them
measure painted pixels, on an icon that shows nothing but its words."""

from __future__ import annotations

import math
import types

from .selftest_icon_styles import _icon, _picture

_TICK = 1 / 60
# Upright strokes close together: a word is as strong as `_strength` all over.
_WORD, _WORD_FROM_RIGHT = "HHHH", "דדדד"
_OFFER = "Please check the offer by Friday and let me know so we can plan the handover."
_ENDLESS = "Donaudampfschifffahrtsgesellschaftskapitänsmütze" * 3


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
    _wait(widget, 4)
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
            _wait(widget, 3)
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
            _wait(widget, 3)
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
    _wait(widget, 4)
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
    seen = None
    for i, words in enumerate(rounds):
        widget.set_live_text(" ".join(words))
        way = []
        for _ in _frames(widget, 2.5):
            now = _columns(widget)
            way.append(_moved(seen, now) / 2 if seen else 0.0)  # in units
            seen = now
        assert max(way[-12:]) == 0.0, (i, "it is still running when the next words come", way)
        if not i:
            continue
        assert way[0] <= 0.5 and min(way) >= 0.0, (i, "it jumps or runs back", way)
        assert max(way) <= 3.0, (i, "too fast to be read", way)
        assert max(abs(a - b) for a, b in zip(way, way[1:])) <= 1.0, (i, "it jerks", way)
        assert sum(way) > 40, (i, "it does not run", way)
    # The next words come while the last ones still run in: no stop, no jerk.
    way, more = [], "Before lunch we talk about the shape of the icon and the colours".split()
    for count in range(3, len(more) + 1, 3):
        widget.set_live_text(" ".join(rounds[-1] + more[:count]))
        for _ in _frames(widget, 0.8):
            now = _columns(widget)
            way.append(_moved(seen, now) / 2)
            seen = now
    assert min(way[20:]) > 0.0, ("it stops", way)
    assert max(abs(a - b) for a, b in zip(way, way[1:])) <= 1.0, ("it jerks", way)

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
        _wait(widget, 4)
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
        assert not widget._look.moving, (i, "the card does not come to rest")
        assert flow._top == max(0, len(_lines(widget)) - 2), (i, "the last line is missing")
        assert all(b - a >= 0.29 for a, b in zip(ups, ups[1:])), (i, "rows race", ups)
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


def transcript_can_be_read_to_its_end() -> None:
    """It rests at its beginning, runs at a pace one can follow, and stays at its
    end before the icon says that it is over. While it runs the icon draws as
    often as in a take, or it would stutter."""
    from .voice_mic_widget import _TICK_MS_IDLE, _TICK_MS_RECORDING

    over = []
    for text in (_OFFER, f"{_OFFER} {_OFFER} {_OFFER}"):
        widget = _bare("line")
        widget.show()
        widget.transcript_over.connect(lambda: over.append(True))
        _wait(widget, 0.1)
        over.clear()
        widget.set_transcript(text, 1)
        way, seen, ticks = [], [], []
        for _ in _frames(widget, 30):
            if over:
                break
            seen.append(_columns(widget))
            ticks.append(widget._timer.interval())
            # Over four frames, or rounding to whole pixels makes it faster.
            way.append(_moved(seen[max(0, len(seen) - 5)], seen[-1], 30) / 2)  # in units
            strong = _strength(widget)
        assert over, "it never ends"
        runs = [i for i, step in enumerate(way) if step and i > 20]
        first, last = runs[0] * _TICK, runs[-1] * _TICK
        assert 0.85 < first < 1.3, ("rest at the beginning", first)
        assert len(way) * _TICK - last >= 1.15, ("rest at the end", len(way) * _TICK - last)
        assert max(strong[-12:]) > 200, "its end was never seen"
        paces = [way[i] * 60 / 4 for i in range(runs[0] + 20, runs[-1] - 30)]
        assert 44 <= min(paces) <= max(paces) <= 116, (round(min(paces)), round(max(paces)))
        assert set(ticks[runs[0] + 2 : runs[-1] - 4]) == {_TICK_MS_RECORDING}, set(ticks)
        assert ticks[runs[0] - 8] == ticks[-1] == _TICK_MS_IDLE, "at rest it draws less often"

        widget = _bare("card")
        widget.show()
        widget.transcript_over.connect(lambda: over.append(True))
        _wait(widget, 0.1)
        over.clear()
        widget.set_transcript(text, 1)
        ups, top = [], 0
        for at in _frames(widget, 40):
            if over:
                break
            if _flow(widget)._top != top:
                ups.append(at)
                top = _flow(widget)._top
        gaps = [b - a for a, b in zip(ups, ups[1:])]
        assert ups[0] > 0.85 and at - ups[-1] >= 1.6, ("rest", ups, at)
        assert all(1.08 <= gap <= 2.02 for gap in gaps), ("pace of the rows", gaps)

    # All that was understood so far was in sight, but there is more: that runs
    # from its beginning too.
    widget = _bare("line")
    widget.show()
    widget.set_recording(True)
    widget.set_live_text(_WORD)
    _wait(widget, 1)
    widget.set_transcript(f"{_WORD} {_OFFER}", 1)
    widget.set_recording(False)
    _wait(widget, 0.8)
    assert min(_strength(widget)[2:20]) > 250, "it does not start at its beginning"

    # Its end was in sight: that goes before the beginning comes in, without a
    # jump, and never can two texts be read on top of each other.
    for shape in ("line", "card"):
        widget = _said(shape, f"{_OFFER} {_OFFER} {_OFFER}")
        widget.show()
        before = _columns(widget)
        widget.set_transcript(f"{_OFFER} {_OFFER} {_OFFER}", 1)
        widget.set_recording(False)
        for _ in _frames(widget, 0.8):
            now, was = _columns(widget), before
            before = now
            jump = sum(map(abs, map(int.__sub__, now, was))) / max(sum(was), sum(now))
            assert jump < 0.5, (shape, "the transcript is there at once", jump)
            seen = sorted(layer.strength for layer in widget._look._words._layers)
            assert not seen[:-1] or seen[-2] < 0.25, (shape, "two texts at once", seen)

    # The text so far was all of it: it only gets bright again, and the time the
    # app wants is kept.
    for shape in ("line", "card"):
        widget = _bare(shape)
        widget.show()
        widget.transcript_over.connect(lambda: over.append(True))
        widget.set_recording(True)
        widget.set_live_text(f"{_WORD} {_WORD}")
        _wait(widget, 1)
        bright = [x for x, strong in enumerate(_strength(widget)) if strong > 250]
        widget.set_recording(False)
        widget.set_processing(True)
        _wait(widget, 1)
        over.clear()
        widget.set_transcript(f"{_WORD} {_WORD}", 4)
        widget.set_processing(False)
        for at in _frames(widget, 6):
            if over:
                break
            seen = _strength(widget)
            assert min(seen[x] for x in bright) > 175, (shape, at, "it fades or moves")
        assert over and 3.95 < at < 4.2, (shape, "over after", at)


def too_long_a_hotkey_ends_softly() -> None:
    """It gets smaller first, but nobody can read less than 11 px; and what is
    still too long leaves softly instead of running out of the icon."""
    for shape in ("line", "card"):
        for size, ratio in ((48, 1.0), (48, 2.0), (64, 1.5)):
            widget = _bare(shape, size)
            sizes = []
            for hotkey in ("F9", "HHHHH+HHHHHHHHHHHHH+HHHHHHHHHHHHHHHHHHHHHHHHHHHHH"):
                widget.set_idle_words(hotkey)
                _picture(widget, ratio)
                _wait(widget, 1)
                data, wide = _picture(widget, ratio)
                sizes.append(_flow(widget)._page.pixels / ratio)
            assert 10.9 < sizes[1] < 11.8, (shape, size, ratio, sizes)
            assert sizes[0] > sizes[1] or size == 48, (shape, size, ratio, sizes)
            seen = [max(data[4 * x + 3 :: 4 * wide]) for x in range(wide)]
            _left, end = _room(widget, ratio)
            assert not any(seen[end + math.ceil(size * ratio / 40) :]), (shape, size, "runs out")
            assert max(seen[end - 3 : end]) < 90 < 200 < max(seen[end // 2 : end - 20]), (
                shape, size, ratio, "is cut off", seen[end - 30 : end])

    # Beside the number of a download there is not always room for all the words.
    # Then it is one of them, not all in smaller letters or without their end.
    for size, ratio in ((48, 1.0), (64, 2.0)):
        widget = _bare("line", size)
        widget.set_progress(0.42, active=True)
        _picture(widget, ratio)
        _wait(widget, 1)
        text, page = _flow(widget).text, _flow(widget)._page
        wanted = max(11.0, page.slot.size * size / 64) * ratio
        assert " " not in text or page.over < 0.03 * page.room and page.pixels > 0.9 * wanted - 1, (
            size, ratio, text, page.over, page.pixels, wanted)


def voice_makes_room_for_the_clock() -> None:
    """The clock needs more room after nine minutes and after an hour. The voice
    to the left of it gives way without a jump, and they never overlap. Digits
    are of equal width: the clock does not wobble."""
    for shape in ("line", "card"):
        widget = _bare(shape)
        widget.set_recording(True)
        widget.set_clock("0:00")
        _picture(widget, 2.0)
        _wait(widget, 1)
        ends, starts = [widget._look.room[1]], []
        for clock in ("0:59", "1:00", "1:11", "9:59", "10:00", "59:59", "1:00:00", "1:11:11"):
            widget.set_clock(clock)
            for _ in _frames(widget, 0.8):
                ends.append(widget._look.room[1])
                data, wide = _picture(widget, 2.0)
                first = next(x for x in range(wide) if any(data[4 * x + 3 :: 4 * wide]))
                assert first / 2 > ends[-1] + 4, (shape, clock, "lies on the voice", first / 2)
            starts.append((round(ends[-1], 3), first / 2))
        steps = [a - b for a, b in zip(ends, ends[1:])]
        assert min(steps) >= 0.0 and max(steps) < 4.5, (shape, "jumps", max(steps))
        rooms = [end for end, _first in starts]
        assert len(set(rooms[:4])) == len(set(rooms[4:6])) == len(set(rooms[6:])) == 1, (
            shape, "wobbles", rooms)
        assert rooms[3] - rooms[4] > 6 and rooms[5] - rooms[6] > 9, (shape, rooms)
        # Between the voice and the first digit, which has some air around it.
        assert all(6 < first - end < 13 for end, first in starts), (shape, starts)


def _inked(data: bytes, wide: int) -> tuple[bytes, int, int]:
    """The strength of the pixels in the smallest box around all that is
    painted, with its width and height."""
    alpha = data[3::4]
    high = len(alpha) // wide
    rows = [y for y in range(high) if any(alpha[y * wide : (y + 1) * wide])]
    columns = [x for x in range(wide) if any(alpha[x::wide])]
    left, right = columns[0], columns[-1] + 1
    return (b"".join(alpha[y * wide + left : y * wide + right]
                     for y in range(rows[0], rows[-1] + 1)),
            right - left, rows[-1] + 1 - rows[0])


def words_at_rest_are_still_and_sharp() -> None:
    """At rest nothing is laid out or put together again, the icon may draw at
    its slow pace, and the letters are as sharp as painted directly, at every
    scaling of Windows. They come to rest without a last hop."""
    from PySide6.QtGui import QFont, QImage, QPainter

    from .icon_wide import Ink

    for ratio in (1.0, 1.25, 1.5, 1.75, 2.0):
        widget = _bare("line")
        widget.set_recording(True)
        widget.set_live_text("Friday")
        _picture(widget, ratio)
        for word in ("Friday, and", "Friday, and let"):
            widget.set_live_text(word)
            _wait(widget, 0.5)
        picture = _picture(widget, ratio)
        flow = _flow(widget)
        kept = flow._page, flow._stage.image.cacheKey()
        for _ in _frames(widget, 0.5):
            assert not widget._look.moving, (ratio, "still moves")
            assert _picture(widget, ratio) == picture, (ratio, "another picture")
        assert kept == (flow._page, flow._stage.image.cacheKey()), (ratio, "made anew")

        font = QFont(widget.font())
        font.setPixelSize(flow._page.pixels)
        font.setWeight(widget._look.INK.weight)
        image = QImage(picture[1], 200, QImage.Format.Format_ARGB32_Premultiplied)
        image.fill(0)
        painter = QPainter(image)
        painter.setPen("white")
        painter.setFont(font)
        painter.drawText(20, 100, "Friday, and let")
        painter.end()
        (seen, *box), (drawn, *direct) = _inked(*picture), _inked(bytes(image.constBits()),
                                                                 picture[1])
        assert box == direct, (ratio, box, direct)
        worst = max(abs(a - b) for a, b in zip(seen, drawn))
        assert worst <= 8, (ratio, "not as sharp as painted directly", worst)

        widget.set_live_text(f"Friday, and let {_OFFER} {_OFFER}")
        last, still = None, False
        for _ in _frames(widget, 4):
            now = _strength(widget, ratio)
            if last and not widget._look.moving and not still:
                still = True
                hop = max(abs(a - b) for a, b in zip(last, now))
                assert hop <= 40, (ratio, "a last hop", hop)
            last = now
        assert still, (ratio, "never comes to rest")
        # Of a long text only the part around the room is kept.
        size = sum(line._picture.sizeInBytes() for line in flow._page.lines if line._picture)
        assert size + flow._stage.image.sizeInBytes() < 300_000, (ratio, size)

    # On a card no more than the two lines in sight, whatever was seen before.
    widget = _said("card", _OFFER)
    widget.set_live_text(" ".join([_OFFER] * 3))
    for _ in _frames(widget, 4):
        _picture(widget, 2.0)
    kept = [row for row, line in enumerate(_flow(widget)._page.lines) if line._picture]
    assert kept == [_flow(widget)._top, _flow(widget)._top + 1], ("lines that are gone", kept)

    # What the ink of a style has around the letters is painted: a halo on all
    # sides, a shade below.
    plain = _inked(*_picture(_said("line", _WORD), 2.0))
    halo = _inked(*_picture(_said("line", _WORD, ink=Ink(glow=0.5)), 2.0))
    shade = _inked(*_picture(_said("line", _WORD, ink=Ink(shade=0.5)), 2.0))
    assert halo[1] >= plain[1] + 2 and halo[2] >= plain[2] + 2, ("no halo", halo[1:], plain[1:])
    assert shade[1] == plain[1] and shade[2] > plain[2], ("no shade", shade[1:], plain[1:])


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
        _wait(widget, 5)
        assert not widget._look.moving, (shape, "does not come to rest")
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
            _wait(widget, 1)
            assert flow._top == max(0, len(starts) - 2), (text, ratio, "the end is missing")


def light_passes_over_words_that_wait() -> None:
    """While a take is transcribed its words are dimmed, and a light runs over
    them in reading direction."""
    widget = _bare("line")
    widget.set_recording(True)
    widget.set_live_text(" ".join([_WORD] * 9))
    _wait(widget, 3)
    widget.set_recording(False)
    widget.set_processing(True)
    _wait(widget, 1.5)
    assert not widget._look.moving, "the light alone needs no faster pace"
    for beam in (0.4, 0.6, 0.8):
        widget.anim.t = (beam + 0.25) / 0.62
        seen = _strength(widget)
        lit = [x / len(seen) for x, strong in enumerate(seen) if strong > 235]
        assert lit and abs((lit[0] + lit[-1]) / 2 - beam) < 0.1, (beam, "light at", lit)
        dim = {strong for x, strong in enumerate(seen)
               if strong and x > 40 and abs(x / len(seen) - beam) > 0.27}
        assert 183 - 3 <= max(dim) <= 183 + 3, (beam, "dimmed to", max(dim))

    # "Transcribing…" leaves room for the clock.
    widget.set_live_text("")
    widget.set_clock("10:00")
    _wait(widget, 1)
    _picture(widget, 2.0)
    _wait(widget, 1)
    seen = "".join("x" if strong else " " for strong in _strength(widget)).rstrip()
    word, _gap, clock = seen.rpartition(" " * 10)
    assert len(word) > 100 and 60 < len(clock) < 100, (seen, "the clock lies on the word")


def caption_knows_what_is_to_be_read() -> None:
    """What the icon says in every state, and what wins if there is more than
    one thing to say."""
    from .icon_caption import DONE, HINT, LIVE, LOAD, WORK

    widget = _bare("card")
    widget.show()
    caption, anim, look = widget.caption, widget.anim, widget._look

    def says() -> tuple:
        _wait(widget, _TICK)
        words = caption.wanted(anim, True)
        assert look._words.kind == (words and words.kind), "the icon says something else"
        return words and (words.kind, words.title, words.text), caption.clock_text(anim)

    widget.set_idle_words("F9")
    assert says() == ((HINT, "Ready", "F9"), None)
    widget.set_idle_words("")
    assert says() == ((HINT, "Ready", "Click to record"), None)
    widget.set_idle_words("F9", paused=True)
    assert says() == ((HINT, "Hotkey paused", "Click to record"), None)
    assert caption.wanted(anim, False).text == "Hotkey paused"
    widget.set_recording(True)
    assert says() == (None, "0:00")
    widget.set_clock("0:01")
    assert says() == (None, "0:01")
    widget.set_live_text("Yes,\n  gladly")
    assert says() == ((LIVE, "", "Yes, gladly"), None)
    widget.set_live_text("Yes, gladly", stopped=True)
    assert says() == ((LIVE, "", "Yes, gladly (live text stopped)"), None)
    # Too long a text loses its beginning, but not up to the only blank in it.
    widget.set_live_text("日本語のテキストは続きます" * 30 + " はい")
    assert len(says()[0][2]) > 200 and says()[0][2].endswith(" はい"), says()
    widget.set_live_text("Yes,\n  gladly")
    widget.set_progress(0.42, active=True)
    assert says() == ((LOAD, "42%", "Downloading model"), None)
    widget.set_progress(None, active=False)
    widget.set_recording(False)
    widget.set_processing(True)
    assert says() == ((LIVE, "", "Yes, gladly"), "0:01") or says()[0][0] == LIVE
    widget.set_transcript("Yes, gladly!", 1)  # before the app is done
    assert says() == ((DONE, "", "Yes, gladly!"), None)
    widget.set_processing(False)
    assert says() == ((DONE, "", "Yes, gladly!"), None)
    widget.set_recording(True)
    assert says() == (None, "0:00"), "a new take forgets the last one"
    widget.set_recording(False)
    widget.set_processing(True)
    assert says() == ((WORK, "", "Transcribing…"), None)
    widget.set_clock("0:01")
    assert says() == ((WORK, "", "Transcribing…"), "0:01")
    widget.set_processing(False)
    assert says()[0] == (HINT, "Hotkey paused", "Click to record")
    # A download covers a transcript. It must not come up minutes later.
    widget.set_transcript("Yes, gladly!", 1)
    widget.set_progress(0.42, active=True)
    assert says()[0][0] == LOAD and widget.shows_transcript
    _wait(widget, 4)
    assert not widget.shows_transcript


def no_text_harms_the_icon() -> None:
    """Whatever a recogniser sends, and whenever: nothing raises, nothing is
    painted outside the words' place, and the icon comes to rest."""
    from .icon_words_type import plain

    assert plain(" a\x00\x07b\t\ud83dc ") == "a b \ufffdc", ascii(plain(" a\x00\x07b\t\ud83dc "))
    texts = [
        "", "  \n", "\x00\x07", "\ud83d", "a\udc00b", "\u202eabc", "\u200f e\u0301 \ufffd",
        "\u200f \ufffd e\u0301 \u200f e\u0301 \ufffd", _ENDLESS, f"Yes, {_ENDLESS} no", "H" * 240,
        "日本語のテキストは空白なしで続きますので改行はどこでもできます。" * 3, "👩‍👩‍👧 🇩🇪 " * 30,
        "abc العرض 123 שלום def " * 6, "word " * 48, "a", "नमस्ते दुनिया " * 9, "\u0300\u0300 x",
    ]
    for shape in ("line", "card"):
        widget = _bare(shape)
        widget.show()
        widget.set_recording(True)
        left, right, middle = (2 * place for place in widget._look.places.words)
        reach = 30 if shape == "line" else 44
        for i, text in enumerate(texts + texts[::-3]):
            widget.set_live_text(text)
            _wait(widget, 0.15)
            if i % 4 == 3:
                widget.set_recording(False)
                widget.set_processing(True)
                _wait(widget, 0.1)
                widget.set_transcript(text, 1)
                _wait(widget, 0.1)
                widget.set_processing(False)
                _wait(widget, 0.1)
                widget.set_recording(True)
            elif i % 4 == 1:
                widget.set_progress(0.4, active=True)
                _wait(widget, 0.1)
                widget.set_progress(None, active=False)
            _wait(widget, 0.3)
            data, wide = _picture(widget, 2.0)
            alpha = data[3::4]
            high = len(alpha) // wide
            beside = [x for x in range(wide) if not left - 4 <= x <= right + 4
                      and any(alpha[x::wide])]
            above = [y for y in range(high) if abs(y - middle) > reach
                     and any(alpha[y * wide : (y + 1) * wide])]
            assert not beside and not above, (shape, ascii(text[:40]), beside[:3], above[:3])
        _wait(widget, 3)
        assert not widget._look.moving, (shape, "does not come to rest")


LIGHT_CHECKS = [
    ("a line of words starts at one end and keeps the other",
     a_line_starts_at_one_end_and_keeps_the_other),
    ("corrected words on the icon keep their place", corrected_text_keeps_its_place),
    ("a recogniser's rounds can be read along on the icon",
     rounds_of_a_recogniser_can_be_read_along),
    ("card never breaks a line of words anew", card_never_breaks_a_line_anew),
    ("transcript on the icon can be read to its end", transcript_can_be_read_to_its_end),
    ("too long a hotkey ends softly on the icon", too_long_a_hotkey_ends_softly),
    ("voice on the icon makes room for the clock", voice_makes_room_for_the_clock),
    ("words at rest on the icon are still and sharp", words_at_rest_are_still_and_sharp),
    ("words on the icon keep their place on another screen",
     words_keep_their_place_on_another_screen),
    ("light passes over the words of a take that is transcribed",
     light_passes_over_words_that_wait),
    ("icon knows what is to be read", caption_knows_what_is_to_be_read),
    ("no text harms the icon", no_text_harms_the_icon),
]
