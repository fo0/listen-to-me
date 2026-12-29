"""The self-test's checks for the styles and shapes of the floating icon (#573,
#576), wired up in `selftest.py`. They look at the painted pixels: a style that
is stored but not drawn, or a layer that shines through, passes every check of
an attribute."""

from __future__ import annotations

import contextlib
import itertools
import math
import types

# What the app tells the icon: a take is recorded, it is transcribed, something
# is downloaded. The first dictation of all starts the download of its model.
_TOLD = {
    "idle": (False, False, False),
    "recording": (True, False, False),
    "processing": (False, True, False),
    "download": (False, False, True),
    "recording, download": (True, False, True),
    "processing, download": (False, True, True),
}
_STATES = list(_TOLD)[:4]
_FADED = 0.4
# About half of what the voice changes in the picture of a download, see
# `icon_shows_what_it_is_told`: a part of the icon that stands still is noticed.
_VOICE_UNDER_A_DOWNLOAD = {
    "round": {"standard": 20.0, "classic": 0.9, "modern": 4.0, "fancy": 12.0},
    "line": {"standard": 5.8, "classic": 2.7, "modern": 4.7, "fancy": 7.0},
    "card": {"standard": 4.1, "classic": 2.1, "modern": 4.0, "fancy": 5.0},
}
# More than the digits alone change between 10 % and 90 %: they are smaller
# against a wide shape, and so is what shows the progress beside them.
_PROGRESS = {"round": 8.0, "line": 3.3, "card": 4.0}


def _run(widget, steps: int, level: float = 0.5):
    """Let the animation run for `steps` of 50 ms on a clock of its own, fed
    with levels as often as the app does it."""
    from . import icon_anim

    anim, real = widget.anim, icon_anim.time
    now = anim._t0 + anim.t
    icon_anim.time = types.SimpleNamespace(perf_counter=lambda: now)
    try:
        for _ in range(steps):
            now += 0.05
            widget.set_levels_full(level * 1.1, level * 0.9, level * 0.7, level)
            widget._on_tick()
    finally:
        icon_anim.time = real
    return widget


def _bring(widget, state: str, level: float = 0.5, progress: float | None = 0.42):
    """Tell the icon to go to `state`, wait until it is there, and stop it at
    one certain moment."""
    recording, processing, download = _TOLD[state]
    widget.set_recording(recording)
    widget.set_processing(processing)
    widget.set_progress(progress, active=download)
    _run(widget, 60, level)
    return _stop(widget)


def _stop(widget):
    """Bring everything that turns or travels to one certain moment."""
    anim = widget.anim
    anim.t, anim.spin, anim.counter_spin, anim.phase, anim.jitter = 4.4, 4.0, -3.0, 13.6, 0.0
    return widget


def _icon(style: str, state: str, size: int = 64, shape: str = "round", **told):
    """A new icon in `style` and `shape`, brought to `state`."""
    from .icon_shapes import icon_box
    from .selftest import _ensure_qapp
    from .voice_mic_widget import VoiceMicWidget

    _ensure_qapp()
    widget = VoiceMicWidget()
    widget.setFixedSize(*icon_box(shape, size))
    widget.set_icon_style(style)
    widget.set_icon_shape(shape)
    widget.set_idle_words("Ctrl+Alt+Space")
    return _bring(widget, state, **told)


def _picture(widget, ratio: float = 1.0) -> tuple[bytes, int]:
    """What the icon paints, as bytes (blue, green, red, alpha per pixel, the
    colours multiplied by alpha) and the pixels in a row of it."""
    from PySide6.QtCore import QPoint
    from PySide6.QtGui import QImage, QRegion

    wide, high = (math.ceil(px * ratio) for px in (widget.width(), widget.height()))
    image = QImage(wide, high, QImage.Format.Format_ARGB32_Premultiplied)
    image.setDevicePixelRatio(ratio)
    image.fill(0)
    widget.render(image, QPoint(0, 0), QRegion(), widget.RenderFlag(0))
    return bytes(image.constBits()), wide


def _difference(a: bytes, b: bytes) -> float:
    """Mean difference per channel, 0 to 255."""
    assert len(a) == len(b)
    return sum(abs(x - y) for x, y in zip(a, b)) / len(a)


def _alike(a: bytes, b: bytes) -> bool:
    """The same picture but for rounding: a glyph drawn for the first time may
    differ by 1 of 255 in a few pixels."""
    return _difference(a, b) < 0.05


def _redness(picture: bytes) -> float:
    """How much more red than blue there is, per pixel."""
    return (sum(picture[2::4]) - sum(picture[0::4])) / (len(picture) // 4)


def _styles() -> list[str]:
    from .icon_styles import ICON_STYLES

    return [value for value, _label in ICON_STYLES]


def _shapes() -> list[str]:
    from .icon_shapes import ICON_SHAPES

    return [value for value, _label in ICON_SHAPES]


def _kinds() -> list[tuple[str, str]]:
    """Every style in every shape, as (style, shape)."""
    return [(style, shape) for shape in _shapes() for style in _styles()]


def _layered() -> list[tuple[str, str]]:
    """The kinds that are finished as one picture before they are shown."""
    return [kind for kind in _kinds() if kind != ("standard", "round")]


def every_style_has_its_own_painter() -> None:
    """Settings offers what `ICON_STYLES` lists, so each of them must be drawn,
    and by a painter of its own. A painter exists only while it is in use."""
    from .voice_mic_widget import LOOKS, WIDE_LOOKS

    for looks in (LOOKS, WIDE_LOOKS):
        assert list(looks) == _styles(), (list(looks), _styles())
        assert len(set(looks.values())) == len(looks), "two styles share a painter"
    for style, shape in _kinds():
        widget = _icon(style, "idle", shape=shape)
        painter = (LOOKS if shape == "round" else WIDE_LOOKS)[style]
        assert (widget.icon_style, widget.icon_shape) == (style, shape), (style, shape)
        assert type(widget._look) is painter, (style, shape, type(widget._look))


def styles_and_states_look_different() -> None:
    """The icon is there to say what the app is doing, so its four states differ
    in every style, and no two styles look the same in any state."""
    for shape in _shapes():
        pictures = {
            (style, state): _picture(_icon(style, state, shape=shape))[0]
            for style, state in itertools.product(_styles(), _STATES)
        }
        for (one, a), (other, b) in itertools.combinations(pictures.items(), 2):
            if one[0] == other[0] or one[1] == other[1]:
                assert _difference(a, b) > 2.0, (shape, one, other, _difference(a, b))


def icon_shows_what_it_is_told() -> None:
    """From the calls of the app to the pixels: every state is reached from
    another one with nothing left of that; an icon that waits moves; the voice
    and a download show how much; and one that listens says so under a download
    too."""
    for style, shape in _kinds():
        kind = f"{style}, {shape}"

        def picture(state: str, **told) -> bytes:
            return _picture(_icon(style, state, shape=shape, **told))[0]

        widget = _icon(style, "idle", shape=shape)
        for state in [*_TOLD, "idle"]:
            _picture(widget)
            shown = _picture(_bring(widget, state))[0]
            assert _alike(shown, picture(state)), (kind, state, "something is left of the last")
            if state in ("idle", "processing"):  # no voice, no number to move it
                _run(widget, 8)
                assert _picture(widget)[0] != shown, (kind, state, "it stands still")
        assert _alike(picture("processing, download"), picture("download")), kind

        both = "recording, download"
        for what, one, other, enough in (
            ("voice", ("recording", {"level": 0.0}), ("recording", {"level": 0.9}), 5.0),
            ("progress", ("download", {"progress": 0.1}), ("download", {"progress": 0.9}),
             _PROGRESS[shape]),
            ("voice under a download", (both, {"level": 0.0}), (both, {"level": 0.9}),
             _VOICE_UNDER_A_DOWNLOAD[shape][style]),
        ):
            a, b = (picture(state, **told) for state, told in (one, other))
            assert _difference(a, b) > enough, (kind, what, "is not seen", _difference(a, b))
        if style != "standard":  # there the voice alone tells of the take
            redder = _redness(picture(both, level=0.0)) - _redness(picture("download"))
            assert redder > 5.0, (kind, "a silent take under a download is not seen", redder)


def nothing_is_cut_off_at_the_edge() -> None:
    """At full volume the icon is at its largest and still leaves the outermost
    pixel empty, and so does what a download draws there. One widget goes
    through all sizes and screen scalings here: a layer kept from the one
    before would be too large, or blurred.

    Not the round standard icon: its ring reaches the edge at a volume that
    stays near the maximum, and it is to look the way it always has."""
    from .icon_shapes import icon_box

    def picture(widget, ratio: float, *what) -> bytes:
        data, edge = _picture(widget, ratio)
        alpha = data[3::4]
        border = alpha[:edge] + alpha[-edge:] + alpha[::edge] + alpha[edge - 1::edge]
        # 1 of 255 is rounding, not something that goes on outside.
        assert max(border) <= 1, (*what, max(border))
        assert max(alpha) > 250, (*what, "nothing is drawn")
        return data

    sizes = ((48, 1.0), (64, 1.25), (64, 1.0), (96, 1.5), (96, 2.0), (48, 1.75), (64, 1.75))
    for style, shape in _layered():
        kind = f"{style}, {shape}"
        if shape == "round":  # small letters and lines do not shrink with a wide one
            small, large = _icon(style, "recording", 48), _icon(style, "recording", 96)
            assert _picture(small, 2.0) == _picture(large), (kind, "not in the screen's pixels")
        # A light runs along the outside while the size of a download is unknown,
        # and a take makes the icon large.
        for state, screens in (("recording", sizes), ("recording, download", sizes[:2])):
            moved = _icon(style, state, shape=shape, progress=None)
            anim = moved.anim
            anim.low = anim.mid = anim.high = anim.volume = anim.peak = 1.0
            for size, ratio in screens:
                told = (kind, state, size, ratio)
                moved.setFixedSize(*icon_box(shape, size))
                for step in range(6):
                    anim.t = 4.4 + step * 0.23  # the lines around the tile on their way out
                    anim.spin = 4.0 + step * 0.35
                    data = picture(moved, ratio, *told, step)
                fresh = _icon(style, state, size, shape, progress=None)
                fresh.anim = anim
                assert _alike(data, _picture(fresh, ratio)[0]), (*told, "a layer is stale")
        for state in ("download", "recording, download"):
            _bring(moved, state, 1.0)
            for size, ratio in sizes:
                moved.setFixedSize(*icon_box(shape, size))
                picture(moved, ratio, kind, state, size, ratio)


def standard_microphone_is_symmetrical() -> None:
    """The stem goes straight down from the arc. It used to start at the arc's
    left end, which filled a wedge on one side of the glyph (#573)."""
    size = 160
    data, edge = _picture(_icon("standard", "idle", size))
    unit = size * 0.2 / 12  # the glyph is drawn on a disc 12 units in radius
    left, right = round(size / 2 - 8 * unit), size // 2
    for y in range(round(size / 2 - 11 * unit), round(size / 2 + 11 * unit)):
        for x in range(left, right):
            here, there = (4 * (y * edge + column) for column in (x, edge - 1 - x))
            worst = max(abs(data[here + i] - data[there + i]) for i in range(4))
            assert worst < 24, (x, y, worst)
    gap = 4 * (round(size / 2 + 3.6 * unit) * edge + size // 2)
    assert max(data[gap:gap + 3]) < 80, "the arc is filled up to the capsule"


def fade_applies_to_the_finished_picture() -> None:
    """A faded icon is the solid one, see-through: faded one by one, its layers
    would shine through each other and end up more opaque than asked for."""
    for (style, shape), state in itertools.product(_layered(), _STATES):
        widget = _icon(style, state, shape=shape)
        solid = _picture(widget)[0]
        widget.set_opacity(_FADED)
        faded = _picture(widget)[0]
        highest = max(faded[3::4])
        assert max(solid[3::4]) == 255
        assert highest <= round(255 * _FADED) + 1, (style, shape, state, highest)
        worst = max(abs(a * _FADED - b) for a, b in zip(solid, faded))
        assert worst <= 2.0, (style, shape, state, worst)


def _boxes(widget, wide: int) -> dict[str, tuple[int, int, int, int]]:
    """Where the number of a download stands, where all the words do, and where
    those of the icon at rest do: left, right, top and bottom in a picture that
    is `wide` pixels wide."""
    if widget.icon_shape == "round":
        middle = tuple(round(wide * share) for share in (0.2, 0.8, 0.32, 0.68))
        return {"number": middle, "words": middle, "hint": middle}
    places = widget._look.places
    left, right, middle = places.words
    if widget.icon_shape == "line":
        number = places.number, places.number + 28, middle - 8, middle + 8
        words = hint = left, right, middle - 8, middle + 8
    else:
        number = left, left + 40, places.load - 18, places.load
        words = left, right, middle - 18, middle + 18
        # Not the microphone beside them: its grille is no writing.
        hint = places.mic[0] + 20, right, places.rest - 18, places.rest + 18
    return {
        name: tuple(round(units * wide / 192) for units in box)
        for name, box in (("number", number), ("words", words), ("hint", hint))
    }


def _text_height(widget) -> int:
    """Rows between the first and the last nearly white pixel where the number
    of a download stands."""
    data, wide = _picture(widget)
    left, right, top, bottom = _boxes(widget, wide)["number"]
    rows = [
        y for y in range(top, bottom)
        if any(min(data[4 * (y * wide + x):][:3]) > 185 for x in range(left, right))
    ]
    return rows[-1] - rows[0] + 1 if rows else 0


def unknown_download_size_is_no_number() -> None:
    """Nobody knows how far a download of unknown size is: the icon shows dots
    and something that circles, never a number, a level or what it was before."""
    for style, shape in _kinds():
        kind = f"{style}, {shape}"
        widget = _icon(style, "download", 96, shape, progress=None)
        first = _picture(widget)[0]
        known = _icon(style, "download", 96, shape)
        assert _text_height(known) >= 12, (kind, "the number is missing", _text_height(known))
        assert 0 < _text_height(widget) <= 8, (kind, _text_height(widget), "not three dots")
        known.set_progress(None)
        _stop(_run(known, 1))  # the words follow with the next tick
        assert _alike(_picture(known)[0], first), (kind, "the last number is still shown")
        widget.anim.t += 0.8
        assert _difference(first, _picture(widget)[0]) > 1.0, (kind, "it stands still")


_LINEAR = [v / 3294.6 if v <= 10 else ((v / 255 + 0.055) / 1.055) ** 2.4 for v in range(256)]


def _contrast(widget, where: str, parts: int = 1) -> float:
    """The contrast between the strokes in the box `where` and what is right
    beside them, of all but the worst few pixels. With several `parts` that of
    the worst one: something must be written in each, bright or dim."""
    data, wide = _picture(widget, 2.0)
    light = [
        0.0722 * _LINEAR[blue] + 0.7152 * _LINEAR[green] + 0.2126 * _LINEAR[red]
        for blue, green, red in zip(data[0::4], data[1::4], data[2::4], strict=True)
    ]
    left, right, top, bottom = _boxes(widget, wide)[where]

    def around(at: int, reach: int) -> list[float]:
        starts = range(at - reach * (wide + 1), at + reach * wide, wide)
        return [value for start in starts for value in light[start : start + 2 * reach + 1]]

    worst = []
    for part in range(parts):
        near, far = (left + (right - left) * i // parts for i in (part, part + 1))
        spots = [y * wide + x for y in range(top, bottom) for x in range(near, far)]
        stroke = 0.8 * max(light[at] for at in spots)
        # The shine on a display is no writing.
        assert stroke > 0.1, (where, part, "nothing is written there")
        contrast = sorted(
            (max(beside) + 0.05) / (min(beside) + 0.05)
            for beside in (
                around(at, 3) for at in spots
                if light[at] > stroke > min(around(at, 1))
            )
        )
        assert len(contrast) > 100 // parts, (where, part, "nothing is written there")
        # All but a few: where a stroke meets a curve, a pixel is half of either.
        worst.append(contrast[len(contrast) // 50])
    return min(worst)


def number_and_words_can_be_read() -> None:
    """Right beside the letters it is dark enough for a contrast of 4.5:1: on
    water and on a light tile too, with and without a take around a download,
    and while the light passes over words that are still transcribed."""
    for (style, shape), state, progress in itertools.product(
        _kinds(), ("download", "recording, download"), (0.07, 0.42, 0.55, 1.0)
    ):
        widget = _icon(style, state, 96, shape, level=0.9, progress=progress)
        for where in ("number",) if shape == "round" else ("number", "words"):
            contrast = _contrast(widget, where)
            assert contrast >= 4.5, (style, shape, state, progress, where, round(contrast, 2))
    for (style, shape), state in itertools.product(_kinds(), ("idle", "recording", "processing")):
        if shape == "round":
            continue
        widget = _icon(style, state, 96, shape, level=0.9)
        # So short that every part of the room has some, whatever the letters are like.
        widget.set_text_speed(3.0)
        widget.set_live_text("so it is up to us to do it as it is on " * (1 + (shape == "card")))
        _run(widget, 60, 0.9)  # until they are all in
        for step in range(5):
            _run(widget, 5, 0.9)
            contrast = (_contrast(widget, "hint") if state == "idle"
                        else _contrast(widget, "words", 6))
            assert contrast >= 4.5, (style, shape, state, step, round(contrast, 2))


def failed_drawing_leaves_no_painter_open() -> None:
    """An error in a style costs one frame. The traceback still holds the
    painter then, and one that is open when its picture goes ends the app."""
    from PySide6.QtGui import QImage

    from .icon_paint import painting

    image = QImage(8, 8, QImage.Format.Format_ARGB32_Premultiplied)
    with contextlib.suppress(ValueError), painting(image) as painter:
        raise ValueError
    left_open = painter.isActive() and painter.end()  # closed here, or this run ends too
    assert not left_open


def changing_the_look_keeps_the_state() -> None:
    """Settings applies style and shape while a take or a download may be
    running."""
    from .icon_shapes import icon_box

    styles, shapes = ([*names, names[0]] for names in (_styles(), _shapes()))
    changes = [
        *((a, b, shape, shape) for shape in _shapes() for a, b in itertools.pairwise(styles)),
        *((style, style, a, b) for style in _styles() for a, b in itertools.pairwise(shapes)),
    ]
    for state, change in itertools.product(_STATES, changes):
        before, after, shape, other = change
        widget = _icon(before, state, shape=shape)
        _picture(widget)
        widget.setFixedSize(*icon_box(other, 64))
        widget.set_icon_style(after)
        widget.set_icon_shape(other)
        expected = _icon(after, state, shape=other)
        assert _alike(_picture(widget)[0], _picture(expected)[0]), (state, change)


def hidden_icon_does_not_tick() -> None:
    """The animation runs only while someone can see it, whatever happens to
    the state meanwhile."""
    for style, shape in _kinds():
        widget = _icon(style, "idle", shape=shape)
        assert not widget._timer.isActive()
        widget.show()
        assert widget._timer.isActive(), (style, shape, "a visible icon stands still")
        widget.hide()
        widget.set_recording(True)
        widget.set_levels(0.5, 0.5, 0.5)
        widget.set_live_text("Please check the offer")
        widget.set_transcript("Please check the offer.", 6)
        widget.set_icon_style(_styles()[0])
        widget.set_icon_shape(_shapes()[0])
        assert not widget._timer.isActive(), (style, shape, "a hidden icon is animated")
        assert not widget.shows_transcript, (style, shape, "nobody can read that")
        widget.deleteLater()


LIGHT_CHECKS = [
    ("every icon style has its own painter", every_style_has_its_own_painter),
    ("icon styles and states look different", styles_and_states_look_different),
    ("icon shows what it is told", icon_shows_what_it_is_told),
    ("no icon style is cut off at the edge", nothing_is_cut_off_at_the_edge),
    ("standard icon's microphone is symmetrical", standard_microphone_is_symmetrical),
    ("icon fade applies to the finished picture", fade_applies_to_the_finished_picture),
    ("unknown download size is no number on the icon", unknown_download_size_is_no_number),
    ("number and words can be read on the icon", number_and_words_can_be_read),
    ("failed drawing leaves no painter open", failed_drawing_leaves_no_painter_open),
    ("changing the icon's look keeps the state", changing_the_look_keeps_the_state),
    ("hidden icon does not tick", hidden_icon_does_not_tick),
]
