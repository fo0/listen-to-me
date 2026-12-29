"""The self-test's checks for `icon_text.py`, `icon_text_row.py` and
`bubble_place.py` (#581), wired up in `selftest.py`: whether a wide icon shows the
transcript itself and how fast, from the config to the icon and in Settings →
Overlay, and the bubble beside an icon that does not."""

from __future__ import annotations

import itertools
import json
import tempfile
import time
from pathlib import Path

from .selftest_icon_shapes import _SIZES, _overlay
from .selftest_icon_style_row import _focus, _point, _voiced, _window

_KEYS = ("icon_transcript", "icon_text_speed")


def stored_values_reach_icon_and_page() -> None:
    """The icon and the page read the same out of config.json, whatever a
    hand-edit made of it: a speed out of range is the nearest one that is not,
    anything else that cannot be used is the default, for that one value."""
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
        with _overlay(shape="card", **stored) as (overlay, stub, _saved):
            mic = overlay.win.mic
            assert (mic.tells_text, mic.caption.speed) == (tells, speed / 100), stored
            stub.cfg["overlay"].update({_KEYS[0]: not tells, _KEYS[1]: 125})
            overlay.apply_size()
            assert (mic.tells_text, mic.caption.speed) == (not tells, 1.25), (stored, "saved")
        with _window(show=False, shape="card", **stored) as (window, _stub):
            row = window.icon_text_row
            assert tuple(row.values()[key] for key in _KEYS) == (tells, speed), stored
            assert row.number.text() == f"{speed / 100:g}×", (stored, row.number.text())
            assert not window._is_dirty(), stored


def _contrast(label) -> int:
    """How far the text of `label` stands out from what it is drawn on."""
    from PySide6.QtCore import QPoint, QRect

    window = label.window()
    picture = window.grab(QRect(label.mapTo(window, QPoint(0, 0)), label.size())).toImage()
    ground = picture.pixelColor(0, 0).lightness()
    return max(abs(picture.pixelColor(x, y).lightness() - ground)
               for x in range(picture.width()) for y in range(picture.height()))


def row_sets_both_values() -> None:
    """A check box and a slider in steps of a quarter, unsaved until Apply. With
    the round icon none of it can be used, without the text not the speed, and
    the labels show that too, in either colour scheme."""
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QLabel

    from . import theme
    from .selftest import _fake_pynput, _scheme_sheets

    with _fake_pynput(), _window(shape="line") as (window, stub):
        row, (round_, line, card) = window.icon_text_row, window.icon_shape_row.tiles
        page = window.stack.currentWidget()
        labels = {label.text(): label for label in page.findChildren(QLabel)}
        assert not window._is_dirty() and row.values() == {_KEYS[0]: True, _KEYS[1]: 100}

        places = set()
        for percent in range(row.slider.minimum(), row.slider.maximum() + 1):
            row.slider.setValue(percent)
            value = row.slider.value()
            assert value % 25 == 0 and abs(value - percent) <= 12.5, (percent, value)
            assert row.number.text() == f"{value / 100:g}×", row.number.text()
            row.layout().activate()
            places.add(row.slider.geometry().getRect())
        assert (percent, len(places)) == (300, 1), ("the slider moves with its value", places)
        for start, key, end in ((100, "Right", 125), (100, "Left", 75), (100, "PageUp", 200),
                                (300, "PageDown", 200), (110, "Right", 125), (50, "Left", 50)):
            row.slider.setValue(start)
            QTest.keyClick(row.slider, getattr(Qt.Key, f"Key_{key}"))
            assert row.slider.value() == end, (start, key, row.slider.value())

        def usable() -> tuple[bool, ...]:
            texts = ("Icon text:", "Speed:", row.number.text())
            shown = [row.box.isEnabled(), row.slider.isEnabled()]
            return (*shown, *(labels[text].isEnabled() for text in texts))

        row.slider.setValue(150)
        labels[row.number.text()] = row.number
        for shape, transcript, expected in (
            (line, True, (True,) * 5), (card, True, (True,) * 5), (round_, True, (False,) * 5),
            (card, False, (True, False, True, False, False)), (round_, False, (False,) * 5),
            (line, False, (True, False, True, False, False)),
        ):
            shape.click()
            row.box.setChecked(transcript)
            assert usable() == expected, (shape.text(), transcript, usable())
        for scheme, palette, sheet in _scheme_sheets():
            window.setPalette(theme._palette(palette))
            window.setStyleSheet(sheet)
            off, on = (_contrast(labels[text]) for text in ("Speed:", "Icon text:"))
            assert 20 < off < on * 0.7, (scheme, off, on, "looks as if it could be used")

        assert window._is_dirty() and stub.cfg["overlay"][_KEYS[0]] is True, "in force unsaved"
        assert window._apply_values() and not window._is_dirty()
        stored = json.loads(stub.cfg.path.read_text(encoding="utf-8"))["overlay"]
        assert [stored[key] for key in _KEYS] == [False, 150], stored
        for part in (row.box, row.slider):
            _role, name, tip = _voiced(part)
            assert "floating icon" in name and tip and "\n" not in tip, (name, tip)


def previews_show_what_the_row_sets() -> None:
    """Every preview has the text and the speed of the row at once. While the
    pointer or the focus is on the row the selected one plays: the finished text
    over and over, without a take before it and whatever the page says about
    showing it; without the text, a take. Another speed does not start it anew."""
    from .selftest_icon_words import _wait

    for shape, focus in itertools.product(("line", "card"), (False, True)):
        with _window(shape=shape, style="modern", show_preview=False, live_preview=True,
                     preview_seconds=60) as (window, _stub):
            row, styles = window.icon_text_row, window.icon_style_row
            preview, icon, other = styles.preview, styles.tiles[2].icon, styles.tiles[0]
            case = (shape, focus)

            def look(on: bool) -> None:
                if focus:
                    _focus(row.slider, on)
                else:
                    _point(row, on)

            def point_at_other(on: bool) -> None:
                if not focus:
                    _point(row, not on)
                _point(other, on)

            def after(seconds: float) -> str:
                preview._began = time.monotonic() - seconds
                preview._feed.timeout.emit()
                return icon.anim.mode

            look(True)
            assert preview.icon is icon and after(0.1) == "idle" and icon.shows_transcript, case
            began = preview._began
            for percent in (300, 50, 200):
                row.slider.setValue(percent)
                speeds = {tile.icon.caption.speed for tile in styles.tiles}
                assert speeds == {percent / 100}, (case, speeds)
                assert preview._began == began and icon.shows_transcript, (case, "started anew")
            row.slider.setValue(300)
            _wait(icon, 45)  # far below the display time of the page
            assert not icon.shows_transcript, (case, "it stays, and does not run again")
            preview._feed.timeout.emit()
            assert -2 < time.monotonic() - preview._began < -0.5, (case, "no pause")
            assert after(0.1) == "idle" and icon.shows_transcript, (case, "only once")

            row.box.setChecked(False)
            assert not any(tile.icon.tells_text for tile in styles.tiles), case
            assert preview.icon is icon and not icon.shows_transcript, case
            assert after(5.0) == "recording" and icon.caption.live == "", case
            assert after(60.0) == "idle" and not icon.shows_transcript, case
            point_at_other(True)
            assert after(5.0) == "idle" and other.icon.anim.mode == "recording", (
                case, "the style pointed at does not play a take")
            point_at_other(False)
            assert preview.icon is icon, case
            row.box.setChecked(True)
            assert after(0.1) == "idle" and icon.shows_transcript, case
            look(False)
            assert preview.icon is None and not icon.shows_transcript, (case, "goes on")

            look(True)
            point_at_other(True)
            assert after(5.0) == "idle" and other.icon.anim.mode == "recording", (
                case, "only its text")
            point_at_other(False)
            window._show_page("General")
            assert preview.icon is None, (case, "plays on a page out of sight")
            window._show_page("Overlay")
            look(False)
            window.icon_shape_row.tiles[0].click()
            look(True)
            assert preview.icon is None, (case, "the round icon has no text")


def click_leaves_the_preview_at_rest() -> None:
    """After a click on the row the focus stays there, and the text goes on for
    as long as the pointer does, or a drag that began there. A key is the
    keyboard's move, also after a click."""
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest

    for name in ("box", "slider"):
        with _window(shape="card") as (window, _stub):
            row, preview = window.icon_text_row, window.icon_style_row.preview
            part = getattr(row, name)

            def expect(plays: bool, when: str) -> None:
                assert (preview.icon is not None) == plays, (name, when)

            _point(row, True)
            _focus(part, True, "Mouse")
            expect(True, "clicked")
            _point(row, False)
            expect(False, "clicked, then the pointer gone")
            _focus(part, False, "ActiveWindow")
            _focus(part, True, "ActiveWindow")
            expect(False, "clicked, then away and back")
            QTest.keyClick(part, Qt.Key.Key_Right)
            expect(True, "a key after a click")
            _focus(part, False, "ActiveWindow")
            expect(False, "another window in front")
            _focus(part, True, "ActiveWindow")
            expect(True, "the window in front again")
            _focus(part, False)
            expect(False, "focus gone")

            _point(row, True)
            row.slider.setSliderDown(True)
            _point(row, False)
            row.slider.setValue(200)
            expect(True, "dragged out of the row")
            row.slider.setSliderDown(False)
            expect(False, "let go outside")


def bubble_keeps_clear_of_the_icon() -> None:
    """Beside a wide icon without text the bubble is next to it, never on it and
    whole on the screen: in every corner, at every edge and in the middle, also
    with a text that fits neither below the icon nor above it. Dragged along, it
    changes its side. The round icon's lies where it always did."""
    from PySide6.QtCore import QRect

    from .overlay import icon_bubble_position
    from .selftest_icon_shapes import _become

    # Low, so that a long text is too high in the middle, whatever the font. As
    # wide as a small screen; the second one is left of and above the first.
    screens = QRect(0, 0, 1024, 420), QRect(-1024, -500, 1024, 420)
    texts = ("Yes.", "Please check the offer by Friday. " * 40, "確認してください" * 80)
    crowded = dict.fromkeys(itertools.product(range(2), ("round", "line", "card")), 0)
    with _overlay(icon_transcript=False) as (overlay, stub, _saved):
        overlay.set_visible(True)
        for (index, shape), size in itertools.product(crowded, _SIZES):
            screen = screens[index]
            overlay._screen_geometry = lambda at=None, screen=screen: screen
            _become(overlay, stub, shape, size)
            right = screen.width() - overlay.win.width()
            bottom = screen.height() - overlay.win.height()
            for text, show in itertools.product(texts, (overlay.flash, overlay.show_live)):
                overlay.win.move(screen.topLeft())
                show(text)
                for x, y in itertools.product(
                    (0, right // 2, right), (0, bottom // 3, bottom // 2, bottom)
                ):
                    overlay.win.move(screen.x() + x, screen.y() + y)
                    overlay.reposition_bubble()
                    icon, bubble = overlay.win.geometry(), overlay.bubble.geometry()
                    case = (size, shape, text[:6], icon.getRect(), bubble.getRect())
                    usual = QRect(*icon_bubble_position(
                        icon.x(), icon.y(), bubble.width(), bubble.height(), screen,
                        icon.width(), icon.height(),
                    ), bubble.width(), bubble.height())
                    crowded[index, shape] += usual.intersects(icon)
                    assert overlay.bubble.isVisible() and screen.contains(bubble), case
                    if shape == "round" or not usual.intersects(icon):
                        assert bubble == usual, (case, usual.getRect(), "moved without need")
                        continue
                    assert not bubble.intersects(icon), (case, "it lies on the icon")
                    assert bubble.intersects(icon.adjusted(-9, -9, 9, 9)), (case, "far off")
    assert all(crowded.values()), ("no text was too high for below and above", crowded)


def search_finds_the_row() -> None:
    """"Find a setting" leads to it by what one would call it."""
    with _window(shape="line") as (window, _stub):
        search = window.settings_search
        search.refresh()
        for term in ("speed", "slow", "fast", "text", "transcript", "animation", "icon text"):
            assert "Icon text — Overlay" in search._matches(term), term
        window._go_to_setting("Overlay", search._index["Icon text — Overlay"][1])
        assert window.focusWidget() is window.icon_text_row.box, window.focusWidget()


LIGHT_CHECKS = [
    ("icon text settings reach icon and page", stored_values_reach_icon_and_page),
    ("icon text row sets both values", row_sets_both_values),
    ("icon previews show what the icon text row sets", previews_show_what_the_row_sets),
    ("icon previews rest after a click on the icon text", click_leaves_the_preview_at_rest),
    ("bubble keeps clear of a wide icon", bubble_keeps_clear_of_the_icon),
    ("settings search finds the icon text", search_finds_the_row),
]
