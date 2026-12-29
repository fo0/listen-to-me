"""The self-test's checks for the styles of the floating icon (#573), wired up in
`selftest.py`. They look at the painted pixels: a style that is stored but not
drawn, or a layer that shines through, passes every check of an attribute."""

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
_VOICE_UNDER_A_DOWNLOAD = {"standard": 20.0, "classic": 0.9, "modern": 4.0, "fancy": 12.0}


def _run(widget, steps: int, level: float = 0.5) -> None:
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


def _bring(widget, state: str, level: float = 0.5, progress: float | None = 0.42):
    """Tell the icon to go to `state`, wait until it is there, and stop it at
    one certain moment."""
    recording, processing, download = _TOLD[state]
    widget.set_recording(recording)
    widget.set_processing(processing)
    widget.set_progress(progress, active=download)
    _run(widget, 60, level)
    anim = widget.anim
    anim.t, anim.spin, anim.counter_spin, anim.phase, anim.jitter = 4.4, 4.0, -3.0, 13.6, 0.0
    return widget


def _icon(style: str, state: str, size: int = 64, **told):
    """A new icon in `style`, brought to `state`."""
    from .selftest import _ensure_qapp
    from .voice_mic_widget import VoiceMicWidget

    _ensure_qapp()
    widget = VoiceMicWidget()
    widget.setFixedSize(size, size)
    widget.set_icon_style(style)
    return _bring(widget, state, **told)


def _picture(widget, ratio: float = 1.0) -> tuple[bytes, int]:
    """What the icon paints, as bytes (blue, green, red, alpha per pixel, the
    colours multiplied by alpha) and the edge length."""
    from PySide6.QtCore import QPoint
    from PySide6.QtGui import QImage, QRegion

    edge = math.ceil(widget.width() * ratio)
    image = QImage(edge, edge, QImage.Format.Format_ARGB32_Premultiplied)
    image.setDevicePixelRatio(ratio)
    image.fill(0)
    widget.render(image, QPoint(0, 0), QRegion(), widget.RenderFlag(0))
    return bytes(image.constBits()), edge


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


def _layered() -> list[str]:
    """The styles that fade as one picture."""
    return [style for style in _styles() if style != "standard"]


def every_style_has_its_own_painter() -> None:
    """Settings offers what `ICON_STYLES` lists, so each of them must be drawn,
    and by a painter of its own. A painter exists only while it is in use."""
    from .voice_mic_widget import LOOKS

    assert list(LOOKS) == _styles(), (list(LOOKS), _styles())
    assert len(set(LOOKS.values())) == len(LOOKS), "two styles share a painter"
    for style in _styles():
        widget = _icon(style, "idle")
        assert widget.icon_style == style and type(widget._look) is LOOKS[style], style


def styles_and_states_look_different() -> None:
    """The icon is there to say what the app is doing, so its four states differ
    in every style, and no two styles look the same in any state."""
    pictures = {
        (style, state): _picture(_icon(style, state))[0]
        for style, state in itertools.product(_styles(), _STATES)
    }
    for (one, a), (other, b) in itertools.combinations(pictures.items(), 2):
        if one[0] == other[0] or one[1] == other[1]:
            assert _difference(a, b) > 2.0, (one, other, _difference(a, b))


def icon_shows_what_it_is_told() -> None:
    """From the calls of the app to the pixels: every state is reached from
    another one with nothing left of that; an icon that waits moves; the voice
    and a download show how much; and one that listens says so under a download
    too."""
    for style in _styles():
        def picture(state: str, **told) -> bytes:
            return _picture(_icon(style, state, **told))[0]

        widget = _icon(style, "idle")
        for state in [*_TOLD, "idle"]:
            _picture(widget)
            shown = _picture(_bring(widget, state))[0]
            assert _alike(shown, picture(state)), (style, state, "something is left of the last")
            if state in ("idle", "processing"):  # no voice, no number to move it
                _run(widget, 8)
                assert _picture(widget)[0] != shown, (style, state, "it stands still")
        assert _alike(picture("processing, download"), picture("download")), style

        both = "recording, download"
        for what, one, other, enough in (
            ("voice", ("recording", {"level": 0.0}), ("recording", {"level": 0.9}), 5.0),
            ("progress", ("download", {"progress": 0.1}), ("download", {"progress": 0.9}), 8.0),
            ("voice under a download", (both, {"level": 0.0}), (both, {"level": 0.9}),
             _VOICE_UNDER_A_DOWNLOAD[style]),
        ):
            a, b = (picture(state, **told) for state, told in (one, other))
            assert _difference(a, b) > enough, (style, what, "is not seen", _difference(a, b))
        if style != "standard":  # there the voice alone tells of the take
            redder = _redness(picture(both, level=0.0)) - _redness(picture("download"))
            assert redder > 5.0, (style, "a silent take under a download is not seen", redder)


def nothing_is_cut_off_at_the_edge() -> None:
    """At full volume the icon is at its largest and still leaves the outermost
    pixel empty. One widget goes through all sizes and screen scalings here: a
    layer kept from the one before would be too large, or blurred.

    Not the standard style: its ring reaches the edge at a volume that stays
    near the maximum, and it is to look the way it always has."""
    for style in _layered():
        small, large = _icon(style, "recording", 48), _icon(style, "recording", 96)
        assert _picture(small, 2.0) == _picture(large), (style, "not in the screen's pixels")
        moved = _icon(style, "recording")
        anim = moved.anim
        anim.low = anim.mid = anim.high = anim.volume = anim.peak = 1.0
        for size, ratio in ((48, 1.0), (64, 1.25), (64, 1.0), (96, 1.5), (96, 2.0), (48, 1.75)):
            moved.setFixedSize(size, size)
            for step in range(6):
                anim.t = 4.4 + step * 0.23  # the lines around the tile on their way out
                anim.spin = 4.0 + step * 0.35
                data, edge = _picture(moved, ratio)
                alpha = data[3::4]
                border = (alpha[:edge] + alpha[-edge:] + alpha[::edge]
                          + alpha[edge - 1::edge])
                # 1 of 255 is rounding, not something that goes on outside.
                assert max(border) <= 1, (style, size, ratio, step, max(border))
                assert max(alpha) > 250, (style, size, ratio, "nothing is drawn")
            fresh = _icon(style, "recording", size)
            fresh.anim = anim
            assert data == _picture(fresh, ratio)[0], (style, size, ratio, "a layer is stale")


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
    for style, state in itertools.product(_layered(), _STATES):
        widget = _icon(style, state)
        solid = _picture(widget)[0]
        widget.set_opacity(_FADED)
        faded = _picture(widget)[0]
        assert max(solid[3::4]) == 255
        assert max(faded[3::4]) <= round(255 * _FADED) + 1, (style, state, max(faded[3::4]))
        worst = max(abs(a * _FADED - b) for a, b in zip(solid, faded))
        assert worst <= 2.0, (style, state, worst)


def _text_height(picture: tuple[bytes, int]) -> int:
    """Rows between the first and the last nearly white pixel in the middle of
    the icon, which is where the number stands."""
    data, edge = picture
    near, far = round(edge * 0.32), round(edge * 0.68)
    rows = [
        y for y in range(near, far)
        if any(min(data[4 * (y * edge + x):][:3]) > 225 for x in range(near, far))
    ]
    return rows[-1] - rows[0] + 1 if rows else 0


def unknown_download_size_is_no_number() -> None:
    """Nobody knows how far a download of unknown size is: the icon shows dots
    and something that circles, never a number, a level or what it was before."""
    for style in _styles():
        widget = _icon(style, "download", 96, progress=None)
        first = _picture(widget)
        known = _icon(style, "download", 96)
        assert _text_height(_picture(known)) >= 12, (style, "the number is missing")
        assert 0 < _text_height(first) <= 8, (style, _text_height(first), "not three dots")
        known.set_progress(None)
        assert _alike(_picture(known)[0], first[0]), (style, "the last number is still shown")
        widget.anim.t += 0.8
        assert _difference(first[0], _picture(widget)[0]) > 1.0, (style, "it stands still")


def number_can_be_read() -> None:
    """Right beside the white digits it is dark enough for a contrast of 4.5:1,
    on water and on a light tile too, with and without a take around them."""
    linear = [v / 3294.6 if v <= 10 else ((v / 255 + 0.055) / 1.055) ** 2.4 for v in range(256)]
    for style, state, progress in itertools.product(
        _styles(), ("download", "recording, download"), (0.07, 0.42, 0.55, 1.0)
    ):
        data, edge = _picture(_icon(style, state, 96, level=0.9, progress=progress), 2.0)
        light = [
            0.0722 * linear[blue] + 0.7152 * linear[green] + 0.2126 * linear[red]
            for blue, green, red in zip(data[0::4], data[1::4], data[2::4], strict=True)
        ]

        def darkest(at: int, reach: int) -> float:
            """The least light within `reach` pixels of the one at `at`."""
            starts = range(at - reach * (edge + 1), at + reach * edge, edge)
            return min(min(light[start : start + 2 * reach + 1]) for start in starts)

        contrast = sorted(
            (light[at] + 0.05) / (darkest(at, 3) + 0.05)
            for y in range(round(edge * 0.32), round(edge * 0.68))
            for at in range(y * edge + edge // 5, (y + 1) * edge - edge // 5)
            if light[at] > 0.8 > darkest(at, 1)
        )
        assert len(contrast) > 100, (style, state, progress, "the number is missing")
        # All but a few: where a stroke meets a curve, a pixel is half of either.
        least = contrast[len(contrast) // 50]
        assert least >= 4.5, (style, state, progress, round(least, 2))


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


def changing_the_style_keeps_the_state() -> None:
    """Settings applies the style while a take or a download may be running."""
    for state in _STATES:
        for before, after in itertools.pairwise([*_styles(), _styles()[0]]):
            widget, expected = _icon(before, state), _icon(after, state)
            _picture(widget)
            widget.set_icon_style(after)
            assert _alike(_picture(widget)[0], _picture(expected)[0]), (state, before, after)


def hidden_icon_does_not_tick() -> None:
    """The animation runs only while someone can see it, whatever happens to
    the state meanwhile."""
    for style in _styles():
        widget = _icon(style, "idle")
        assert not widget._timer.isActive()
        widget.show()
        assert widget._timer.isActive(), (style, "a visible icon stands still")
        widget.hide()
        widget.set_recording(True)
        widget.set_levels(0.5, 0.5, 0.5)
        widget.set_icon_style(_styles()[0])
        assert not widget._timer.isActive(), (style, "a hidden icon is animated")
        widget.deleteLater()


LIGHT_CHECKS = [
    ("every icon style has its own painter", every_style_has_its_own_painter),
    ("icon styles and states look different", styles_and_states_look_different),
    ("icon shows what it is told", icon_shows_what_it_is_told),
    ("no icon style is cut off at the edge", nothing_is_cut_off_at_the_edge),
    ("standard icon's microphone is symmetrical", standard_microphone_is_symmetrical),
    ("icon fade applies to the finished picture", fade_applies_to_the_finished_picture),
    ("unknown download size is no number on the icon", unknown_download_size_is_no_number),
    ("number of a download can be read on the icon", number_can_be_read),
    ("failed drawing leaves no painter open", failed_drawing_leaves_no_painter_open),
    ("changing the icon style keeps the state", changing_the_style_keeps_the_state),
    ("hidden icon does not tick", hidden_icon_does_not_tick),
]
