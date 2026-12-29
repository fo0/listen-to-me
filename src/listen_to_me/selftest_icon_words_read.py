"""The self-test's checks for what the wide icon shapes say (#576), wired up in
`selftest.py`: which text when, that it can be read, a transcript to its end,
and that none harms the icon. How the words move while one speaks is up to
`selftest_icon_words.py`, whose tools these checks use too."""

from __future__ import annotations

import math

from .selftest_icon_styles import _picture
from .selftest_icon_words import (
    _OFFER,
    _TICK,
    _WORD,
    _bare,
    _columns,
    _flow,
    _frames,
    _moved,
    _room,
    _said,
    _strength,
    _wait,
)

_ENDLESS = "Donaudampfschifffahrtsgesellschaftskapitänsmütze" * 3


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
    widget.set_progress(0.42, active=True, label="Downloading model large-v3")
    assert says() == ((LOAD, "42%", "Downloading model"), None)
    # The next download is not taken for this one, even if it follows at once.
    model = look._words._layers[-1]
    widget.set_progress(0.43, active=True, label="Downloading model large-v3")
    assert says()[0][1] == "43%" and look._words._layers[-1] is model and not model.out
    widget.set_progress(None, active=True, label="Downloading update v2026.12.29.38")
    assert says() == ((LOAD, "…", "Downloading update"), None)
    assert model.out and look._words._layers[-1].flows[0].text == "Downloading update"
    widget.set_progress(0.42, active=True)
    assert says() == ((LOAD, "42%", "Downloading"), None)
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
    widget.set_progress(None, active=False)

    # An icon that keeps what was said to itself has the voice, the clock and
    # its own words. Switched off in between, it is quiet at once.
    over = []
    widget.transcript_over.connect(lambda: over.append(True))
    widget.set_transcript("Yes, gladly!", 1)
    widget.set_tells_text(False)
    assert over and says()[0][0] == HINT
    widget.set_recording(True)
    widget.set_live_text("Yes, gladly", stopped=True)
    assert says() == (None, "0:00")
    widget.set_recording(False)
    widget.set_processing(True)
    assert says() == ((WORK, "", "Transcribing…"), None)
    widget.set_transcript("Yes, gladly!", 1)
    widget.set_processing(False)
    assert says()[0][0] == HINT and not widget.shows_transcript
    widget.set_tells_text(True)
    widget.set_recording(True)
    widget.set_live_text("Yes, gladly")
    assert says() == ((LIVE, "", "Yes, gladly"), None)
    widget.set_tells_text(False)
    assert says() == (None, "0:00")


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
    ("transcript on the icon can be read to its end", transcript_can_be_read_to_its_end),
    ("too long a hotkey ends softly on the icon", too_long_a_hotkey_ends_softly),
    ("voice on the icon makes room for the clock", voice_makes_room_for_the_clock),
    ("words at rest on the icon are still and sharp", words_at_rest_are_still_and_sharp),
    ("light passes over the words of a take that is transcribed",
     light_passes_over_words_that_wait),
    ("icon knows what is to be read", caption_knows_what_is_to_be_read),
    ("no text harms the icon", no_text_harms_the_icon),
]
