"""The self-test's checks for `icon_text.py` and `bubble_place.py` (#581), wired up
in `selftest.py`: whether a wide icon shows the transcript itself and how fast,
from the config to the icon, and the bubble beside an icon that does not."""

from __future__ import annotations

import itertools
import json
import tempfile
from pathlib import Path

from .selftest_icon_shapes import _SIZES, _overlay

_KEYS = ("icon_transcript", "icon_text_speed")


def stored_values_reach_the_icon() -> None:
    """A hand-edit of config.json costs no more than its own value: a speed out of range is the nearest one that is not,
    anything else that cannot be used is the default."""
    from .config import DEFAULTS, Config
    from .icon_text import icon_text

    assert [DEFAULTS["overlay"][key] for key in _KEYS] == [True, 100]
    cases = (
        ({}, (True, 100)), ({_KEYS[0]: False, _KEYS[1]: 175}, (False, 175)),
        ({_KEYS[0]: 0, _KEYS[1]: "250"}, (False, 250)), ({_KEYS[1]: 110}, (True, 110)),
        ({_KEYS[1]: 49}, (True, 50)), ({_KEYS[1]: -(10**400)}, (True, 50)),
        ({_KEYS[1]: 1e300}, (True, 300)), ({_KEYS[0]: "off", _KEYS[1]: 200}, (True, 200)),
        *(({_KEYS[0]: bad, _KEYS[1]: bad}, (True, 100))
          for bad in (None, "fast", [], {"a": 1}, float("nan"), float("inf"))),
        ({_KEYS[0]: False, _KEYS[1]: True}, (False, 100)),
    )
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "config.json"
        for stored, expected in cases:
            assert icon_text(stored) == expected, (stored, icon_text(stored))
            path.write_text(json.dumps({"overlay": stored}), encoding="utf-8")
            loaded = Config(path=path)["overlay"]
            assert icon_text(loaded) == expected, (stored, icon_text(loaded))
    for stored, (tells, speed) in (cases[1], cases[3], cases[5], cases[8]):
        with _overlay(shape="card", **stored) as (overlay, _stub, _saved):
            mic = overlay.win.mic
            assert (mic.tells_text, mic.caption.speed) == (tells, speed / 100), stored


def bubble_keeps_clear_of_the_icon() -> None:
    """Beside a wide icon without text the bubble is next to it, never on it and
    whole on the screen: in every corner, at every edge and in the middle, also
    with a text that fits neither below the icon nor above it. Dragged along, it
    changes its side."""
    from PySide6.QtCore import QRect

    from .icon_shapes import icon_box
    from .selftest_icon_shapes import _become

    # Low, so that a long text is too high in the middle, whatever the font. As
    # wide as a small screen.
    screen = QRect(0, 0, 1024, 420)
    texts = ("Yes.", "Please check the offer by Friday. " * 40, "確認してください" * 80)
    beside = 0
    with _overlay(icon_transcript=False) as (overlay, stub, _saved):
        overlay.set_visible(True)
        overlay._screen_geometry = lambda at=None: screen
        for size, shape in itertools.product(_SIZES, ("line", "card")):
            _become(overlay, stub, shape, size)
            width, height = icon_box(shape, _SIZES[size])
            right, bottom = screen.width() - width, screen.height() - height
            for text in texts:
                for show in (overlay.flash, overlay.show_live):
                    overlay.win.move(0, 0)
                    show(text)
                    for x, y in itertools.product(
                        (0, right // 2, right), (0, bottom // 3, bottom // 2, bottom)
                    ):
                        overlay.win.move(x, y)
                        overlay.reposition_bubble()
                        icon, bubble = overlay.win.geometry(), overlay.bubble.geometry()
                        case = (size, shape, text[:6], icon.getRect(), bubble.getRect())
                        assert overlay.bubble.isVisible() and screen.contains(bubble), case
                        assert not bubble.intersects(icon), (case, "it lies on the icon")
                        assert bubble.intersects(icon.adjusted(-9, -9, 9, 9)), (case, "far off")
                        beside += bubble.top() <= icon.bottom() and bubble.bottom() >= icon.top()
    assert beside, "no text was too high for below and above"


LIGHT_CHECKS = [
    ("icon text settings reach the icon", stored_values_reach_the_icon),
    ("bubble keeps clear of a wide icon", bubble_keeps_clear_of_the_icon),
]
