"""The self-test's checks for `icon_shape_row.py` and `icon_style_row.py`, wired
up in `selftest.py`: the "Icon shape" and "Icon style" rows, what the previews
play, and how a style gets to the floating icon.

How a style is drawn is checked elsewhere; here it is the style and the shape a
widget was given."""

from __future__ import annotations

import contextlib
import json
import tempfile
import time
import types
from pathlib import Path

from .selftest_icon_style_fit import (
    another_shape_or_size_keeps_the_page, tiles_fit_the_page, tooltip_covers_no_tile,
)

STYLES = ["standard", "classic", "modern", "fancy"]
SHAPES = ["round", "line", "card"]


@contextlib.contextmanager
def _window(show: bool = True, **overlay):
    """(the settings window on its Overlay page, the stub app), with `overlay`
    written into the config first."""
    from PySide6.QtCore import Qt

    from .selftest import _delete_now, _StubApp, _themed_qapp
    from .settings_ui import SettingsWindow

    app = _themed_qapp()
    with tempfile.TemporaryDirectory() as tmp:
        stub = _StubApp(Path(tmp))
        stub.cfg["overlay"].update(overlay)
        window = SettingsWindow(stub)
        window._screen_clamped = True  # its own size, on the small screen of a release too
        try:
            # On a real desktop the pointer may rest where the window opens. The
            # events that the checks send themselves still arrive.
            for row in (window.icon_shape_row, window.icon_text_row, window.icon_style_row):
                row.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
            if show:
                window.show()
                window._show_page("Overlay")
                app.processEvents()
            yield window, stub
        finally:
            _delete_now(app, window)


def _point(tile, on: bool) -> None:
    """The pointer comes to `tile`, or leaves it."""
    from PySide6.QtCore import QEvent, QPointF
    from PySide6.QtGui import QEnterEvent
    from PySide6.QtWidgets import QApplication

    at = QPointF(5, 5)
    QApplication.sendEvent(tile, QEnterEvent(at, at, at) if on else QEvent(QEvent.Type.Leave))


def _focus(tile, on: bool, reason: str = "Tab") -> None:
    from PySide6.QtCore import QEvent, Qt
    from PySide6.QtGui import QFocusEvent
    from PySide6.QtWidgets import QApplication

    kind = QEvent.Type.FocusIn if on else QEvent.Type.FocusOut
    why = getattr(Qt.FocusReason, f"{reason}FocusReason")
    QApplication.sendEvent(tile, QFocusEvent(kind, why))


def _voiced(button) -> tuple:
    """(role, name, description) as a screen reader gets them for `button`.

    Plain values: the interface goes with its widget, and PySide takes a wrapper
    still kept then for the next object at that address. An event filter got one
    in place of an event or a widget now and then, and the run failed or crashed."""
    from PySide6.QtGui import QAccessible

    voice = QAccessible.queryAccessibleInterface(button)
    return voice.role(), voice.text(QAccessible.Text.Name), voice.text(QAccessible.Text.Description)


def style_is_chosen_by_tile() -> None:
    """Four radio buttons in the order of `ICON_STYLES`, one of them selected;
    the choice is an unsaved change until Apply writes it, and what the config
    holds and nothing can draw shows, and saves, as Standard."""
    from PySide6.QtGui import QAccessible

    from .config import DEFAULTS
    from .icon_styles import ICON_STYLES
    from .selftest import _fake_pynput

    assert DEFAULTS["overlay"]["style"] == "standard"
    with _fake_pynput(), _window(show=False) as (window, stub):
        row = window.icon_style_row
        assert [(tile.value, tile.text()) for tile in row.tiles] == ICON_STYLES
        assert [tile.icon.icon_style for tile in row.tiles] == STYLES == [v for v, _ in ICON_STYLES]
        assert row.value() == "standard" and not window._is_dirty()
        for tile in row.tiles:
            tile.click()
            assert [t for t in row.tiles if t.isChecked()] == [tile], tile.text()
            assert window._collect()["overlay"]["style"] == tile.value
            assert window._is_dirty() == (tile.value != "standard"), tile.text()
            assert window._unsaved_timer.isActive(), "the footer does not hear of the change"
            tip = tile.toolTip()
            assert tip and "\n" not in tip, tip
            assert _voiced(tile) == (QAccessible.Role.RadioButton, tile.text(), tip), _voiced(tile)
        row.tiles[-1].click()  # the selected one stays selected
        assert row.value() == "fancy" and window._apply_values() and not window._is_dirty()
        stored = json.loads(stub.cfg.path.read_text(encoding="utf-8"))
        assert stored["overlay"]["style"] == "fancy", stored["overlay"]
    for value, shown in (("modern", "modern"), ("Neon", "standard"), (None, "standard")):
        with _window(show=False, style=value) as (window, _stub):
            assert window.icon_style_row.value() == shown, value
            assert window._collect()["overlay"]["style"] == shown, value


def shape_is_chosen_by_button() -> None:
    """Three radio buttons in the order of `ICON_SHAPES`, one of them chosen; the
    previews change along at once and keep their style, the config changes with
    Apply, and a stored value that is no shape shows, and saves, as Round."""
    from PySide6.QtGui import QAccessible

    from .icon_shapes import ICON_SHAPES
    from .selftest import _fake_pynput

    with _fake_pynput(), _window(show=False, style="classic") as (window, stub):
        row, styles = window.icon_shape_row, window.icon_style_row
        assert [(button.value, button.text()) for button in row.tiles] == ICON_SHAPES
        assert [value for value, _name in ICON_SHAPES] == SHAPES
        assert row.value() == "round" and not window._is_dirty()
        for button in reversed(row.tiles):
            button.click()
            assert [b for b in row.tiles if b.isChecked()] == [button], button.text()
            assert window._collect()["overlay"]["shape"] == button.value
            assert window._is_dirty() == (button.value != "round"), button.text()
            assert {tile.icon.icon_shape for tile in styles.tiles} == {button.value}
            assert styles.value() == "classic", "the shape changed the style"
            tip = row.tiles[0].toolTip()
            assert window.chk_o_live.text() in tip, tip
            assert _voiced(button) == (QAccessible.Role.RadioButton, button.text(), tip), (
                _voiced(button))
        row.tiles[2].click()
        assert window._apply_values() and not window._is_dirty()
        stored = json.loads(stub.cfg.path.read_text(encoding="utf-8"))
        assert stored["overlay"]["shape"] == "card", stored["overlay"]
    for value, shown in (("line", "line"), ("hexagon", "round"), (None, "round"), ([], "round")):
        with _window(show=False, shape=value) as (window, _stub):
            assert window.icon_shape_row.value() == shown, value
            assert {tile.icon.icon_shape for tile in window.icon_style_row.tiles} == {shown}, value
            assert window._collect()["overlay"]["shape"] == shown, value


def only_the_tile_looked_at_records() -> None:
    """The preview under the pointer or the keyboard focus records, on levels
    that sound like speech, and no other, in every shape."""
    from .icon_style_speech import speech

    for shape in SHAPES:
        _only_one_records(shape)

    loud = [sum(speech(i / 100)) for i in range(6000)]
    assert all(0 <= v <= 1 for i in range(600) for v in speech(i / 10))
    assert max(loud[:30]) > 0.5, "a preview opens on a pause"
    voiced = [i for i, level in enumerate(loud) if level > 0.05]
    assert 0.5 < len(voiced) / len(loud) < 0.95, "no pauses, or little else"
    peaks = sum(loud[i - 1] < loud[i] >= loud[i + 1] for i in voiced[1:-1])
    assert 3 < peaks / (len(voiced) / 100) < 5, "not the pace of speech"


def _only_one_records(shape: str) -> None:
    """It rests when the pointer or the focus is gone, and all of them once the
    page is hidden."""
    from PySide6.QtCore import QTimer

    with _window(show=False, shape=shape) as (window, _stub):
        row = window.icon_style_row
        standard, classic, modern, _fancy = row.tiles

        def levels(seconds: float) -> dict[str, tuple]:
            """What each preview was last told, `seconds` into the speech."""
            row.preview._began = time.monotonic() - seconds
            row.preview._feed.timeout.emit()
            return {tile.value: tile.icon.anim._levels for tile in row.tiles}

        def expect(style: str | None, when: str) -> None:
            expected = [style] if style else []
            on = [tile.value for tile in row.tiles if tile.icon.anim.recording]
            assert on == expected, (when, on)
            assert row.preview._feed.isActive() == bool(style), when
            one, other = levels(0.1), levels(0.3)
            moved = [name for name in STYLES if one[name] != other[name]]
            assert moved == expected, (when, "fed", moved)

        def running() -> list[str]:
            timers = [(t.value, t.icon.findChildren(QTimer)) for t in row.tiles]
            return [style for style, found in timers if any(timer.isActive() for timer in found)]

        assert not running(), "the previews run on a page nobody has opened"
        window.show()
        window._show_page("Overlay")
        assert running() == STYLES, running()
        expect(None, "opened")
        _point(classic, True)
        expect("classic", "pointer on Classic")
        assert row.value() == "standard", "pointing selected a style"
        _point(classic, False)
        _point(modern, True)
        expect("modern", "pointer moved on")
        _point(modern, False)
        expect(None, "pointer gone")
        _focus(standard, True)
        expect("standard", "focus on Standard")
        _point(classic, True)
        expect("classic", "focus on Standard, pointer on Classic")
        _point(classic, False)
        expect("standard", "pointer gone again")
        _focus(standard, False, "ActiveWindow")
        expect(None, "another window in front")
        _focus(standard, True, "ActiveWindow")
        expect("standard", "the window in front again")
        _focus(standard, False)
        expect(None, "focus gone")
        _point(modern, True)
        _focus(modern, True, "Mouse")
        _point(modern, False)
        expect(None, "clicked, then the pointer gone")
        _focus(modern, False, "ActiveWindow")
        _focus(modern, True, "ActiveWindow")
        expect(None, "clicked, then away and back")
        _point(modern, True)
        window._show_page("General")
        assert not running(), running()
        expect(None, "page hidden")


def wide_previews_play_a_take_as_set() -> None:
    """A wide preview shows what the settings on the page let the icon show: the
    clock and the voice, the words one after another only with the live preview,
    the finished text only with its switch and for the time set there, and then
    the next take. The round one just goes on recording."""
    from .icon_style_speech import SENTENCE, take

    ends = [t / 20 for t in range(2000) if take(t / 20)[0] != take((t + 1) / 20)[0]]
    spoken, transcribed = ends
    for shape in SHAPES:
        for live in (True, False):
            for transcript in (True, False):
                with _window(shape=shape, live_preview=live, show_preview=transcript,
                             preview_seconds=9) as (window, _stub):
                    tile = window.icon_style_row.tiles[1]
                    preview, icon = window.icon_style_row.preview, tile.icon
                    when = (shape, live, transcript)

                    def at(seconds: float) -> str:
                        preview._began = time.monotonic() - seconds
                        preview._feed.timeout.emit()
                        return icon.anim.mode

                    _point(tile, True)
                    if shape == "round":
                        assert {at(t) for t in (0.5, spoken + 1, transcribed + 9)} == {"recording"}
                        assert icon.caption.live == "" and icon.caption.clock is None, when
                        continue
                    assert at(0.5) == "recording" and icon.caption.live == "", when
                    assert icon.caption.clock == "0:00", when
                    heard = []
                    for step in range(int(spoken * 10)):
                        assert at(step / 10) == "recording", (when, step)
                        heard.append(icon.caption.live)
                    assert icon.caption.clock == f"0:0{int(spoken - 0.1)}", when
                    texts = list(dict.fromkeys(heard))
                    if live:
                        words = SENTENCE.split()
                        assert texts == [" ".join(words[:n]) for n in range(len(words) + 1)], texts
                    else:
                        assert texts == [""], (when, texts)
                    assert at(spoken + 0.1) == "processing" and not icon.shows_transcript, when
                    assert icon.caption.live == (SENTENCE if live else ""), when
                    assert at(transcribed + 0.1) == "idle", when
                    assert icon.shows_transcript == transcript, when
                    if transcript:
                        assert icon.caption.seconds == 9, (when, icon.caption.seconds)
                        assert at(transcribed + 60) == "idle" and icon.shows_transcript, when
                        assert time.monotonic() - preview._began > transcribed, (
                            when, "the next take began before the icon had shown it all",
                        )
                        icon.drop_transcript()
                    # At rest for a moment, then from the start.
                    preview._feed.timeout.emit()
                    assert -2 < time.monotonic() - preview._began < -0.5, when
                    preview._feed.timeout.emit()
                    assert icon.anim.mode == "idle" and not icon.shows_transcript, when
                    assert at(0.1) == "recording" and icon.caption.live == "", when
                    at(transcribed + 0.1)
                    _point(tile, False)
                    assert icon.anim.mode == "idle" and not icon.shows_transcript, when


def previews_name_the_hotkey() -> None:
    """At rest a preview says the hotkey of the General page, also one that is
    not saved yet, and nothing where there is none."""
    with _window(show=False, shape="card") as (window, _stub):
        def named() -> set[str]:
            return {tile.icon.caption.hotkey for tile in window.icon_style_row.tiles}

        assert named() == {"Ctrl+Alt+Space"}, named()
        window.hotkey_edit.set_combo("<shift>+<f9>")
        assert named() == {"Shift+F9"}, named()
        window.hotkey_edit.set_combo("")
        assert named() == {""}, named()


def previews_follow_the_size_at_once() -> None:
    """"Icon size" resizes the previews while it is still unsaved, in every
    shape; the floating icon waits for Apply."""
    from .icon_shapes import icon_box
    from .overlay import Overlay, icon_size

    for shape in SHAPES:
        with _window(size="small", shape=shape) as (window, stub):
            row, combo = window.icon_style_row, window.icon_size_combo
            overlay = Overlay(stub)
            try:
                before = overlay.win.size()
                for size in ("small", "large", "normal"):
                    combo.setCurrentIndex(combo.findData(size))
                    drawn = {(t.icon.width(), t.icon.height()) for t in row.tiles}
                    assert drawn == {icon_box(shape, icon_size(size))}, (shape, size, drawn)
                    assert overlay.win.size() == before, "changed without Apply"
            finally:
                overlay.destroy()


def keyboard_moves_the_selection() -> str | None:
    """Tab stops once in either row, at the chosen option, and at both controls of
    the row between them; the arrow keys choose its neighbour. A style then
    plays, a shape changes the previews."""
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QApplication

    with _window(style="classic", shape="line") as (window, _stub):
        row, shapes = window.icon_style_row, window.icon_shape_row
        text = window.icon_text_row
        window.activateWindow()
        window.icon_size_combo.setFocus()
        QApplication.processEvents()
        if QApplication.focusWidget() is not window.icon_size_combo:
            return "not checked: the window could not take the focus here"

        def press(key: str):
            QTest.keyClick(QApplication.focusWidget(), getattr(Qt.Key, f"Key_{key}"))
            return QApplication.focusWidget()

        # Backwards first: Qt puts that right itself once a tile had the focus.
        assert press("Backtab") is row.tiles[1], "not entered at the selected tile"
        assert press("Backtab") is text.slider and press("Backtab") is text.box
        assert row.preview.icon is row.tiles[1].icon, "the text does not play"
        assert press("Backtab") is shapes.tiles[1], "not to the chosen shape"
        assert shapes.tiles[1].keyed and row.preview.icon is None, "no focus ring"
        assert press("Backtab") is window.chk_o_fade, "a second stop"
        assert press("Tab") is shapes.tiles[1], "Tab does not enter at the chosen shape"
        # Two tiles a line for a wide icon: the arrow keys go up and down as well.
        assert press("Tab") is text.box and press("Tab") is text.slider
        assert press("Tab") is row.tiles[1]
        for key, style in (("Down", "fancy"), ("Left", "modern"), ("Up", "standard"),
                           ("Right", "classic")):
            assert press(key).value == style == row.value(), (key, row.value())
        assert [press("Backtab") for _ in range(3)] == [text.slider, text.box, shapes.tiles[1]]
        for key, shape in (("Right", "card"), ("Right", "card"), ("Left", "line"),
                           ("Left", "round"), ("Left", "round")):
            assert press(key).value == shape == shapes.value(), (key, shapes.value())
            assert row.tiles[0].icon.icon_shape == shape, key
        assert press("Tab") is row.tiles[1], "Tab does not enter at the selected tile"
        assert row.preview.icon is row.tiles[1].icon
        assert press("Tab") is window.icon_size_combo, "Tab stops at a second tile"
        assert press("Backtab") is row.tiles[1]
        for key, style in (("Right", "modern"), ("Right", "fancy"), ("Right", "fancy"),
                           ("Left", "modern"), ("Left", "classic"), ("Left", "standard")):
            assert press(key).value == style == row.value(), (key, row.value())
            assert row.preview.icon is row.current().icon, key
        assert press("Backtab") is shapes.tiles[0]
    return None


def floating_icon_takes_the_style_with_apply() -> None:
    """The real icon wears the saved style from the start, a new one with Apply
    and Standard after a factory reset; its state, its levels and a running
    download stay."""
    from .app import App
    from .overlay import Overlay
    from .selftest import _delete_now, _ensure_qapp, _fake_pynput

    def nothing(*_args, **_kwargs):
        pass

    with _fake_pynput(), _window(style="classic") as (window, stub):
        overlay = Overlay(stub)
        try:
            mic = overlay.win.mic
            assert mic.icon_style == "classic", "not in force at the start"

            def shown() -> tuple:
                anim = mic.anim
                return anim.recording, anim.progress_active, anim.progress, anim._levels

            overlay.set_state("recording")
            overlay.set_progress(0.4, "Downloading the model, 40 %")
            mic.set_levels(0.5, 0.4, 0.3)
            before = shown()
            assert before[:3] == (True, True, 0.4) and before[3][0] == 0.5, before

            # The parts of App that a save and a reset go through, on the stub.
            for name in ("engine_fallback", "failed_takes", "tray"):
                setattr(stub, name, types.SimpleNamespace(
                    sync=nothing, set_retention_days=nothing, purge_expired=nothing,
                    set_state=nothing, hotkey_paused=False,
                ))
            stub.overlay, stub.state = overlay, "recording"
            stub._sync_autostart = stub.notify = nothing
            stub._quitting = stub._resetting = False
            stub._onboard_after_reset = nothing
            stub.apply_settings = lambda: App.apply_settings(stub)

            tile = window.icon_style_row.tiles[2]
            tile.click()
            assert mic.icon_style == "classic", "changed without Apply"
            window._apply()
            assert mic.icon_style == "modern", "Apply did not reach the icon"
            assert shown() == before, shown()
            restarted = Overlay(stub)
            try:
                assert restarted.win.mic.icon_style == "modern"
            finally:
                restarted.destroy()
            App._factory_reset(stub)
            assert mic.icon_style == "standard", "the factory reset did not reach the icon"
            assert shown() == before, shown()
            _ensure_qapp().processEvents()
        finally:
            overlay.destroy()
            _delete_now(_ensure_qapp())


def search_finds_the_icon_style() -> None:
    """"Find a setting" knows the rows by their labels, by their options and by
    words for them: in the list, in what a screen reader hears of it and for
    Enter, which lands on the chosen option."""
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QApplication

    with _window(style="fancy", shape="card") as (window, _stub):
        search, row = window.settings_search, window.icon_style_row
        field = window.settings_search_edit
        window._show_page("General")
        search.refresh()

        def typed(term: str) -> list[str]:
            field.clear()
            QTest.keyClicks(field, term)
            listed = search._model.stringList()
            spoken = field.accessibleDescription()
            assert spoken.startswith(f"{len(listed)} " if listed else "No "), (term, spoken)
            return listed

        for term in ("icon style", "classic", "Modern", "fancy", "standard", "look"):
            assert "Icon style — Overlay" in typed(term), term
        assert "Icon style — Overlay" not in typed("classic engine")
        assert typed("glass look fancy") == [] and typed("fancy look") == ["Icon style — Overlay"]
        QTest.keyClick(field, Qt.Key.Key_Return)
        QApplication.processEvents()
        assert window.stack.currentIndex() == window._page_index["Overlay"]
        assert window.focusWidget() is row.tiles[3], window.focusWidget()
        for term in ("shape", "round", "one line", "Two lines", "wide", "text"):
            assert "Icon shape — Overlay" in typed(term), term
        assert typed("wide shape") == ["Icon shape — Overlay"]
        QTest.keyClick(field, Qt.Key.Key_Return)
        QApplication.processEvents()
        assert window.focusWidget() is window.icon_shape_row.tiles[2], window.focusWidget()


LIGHT_CHECKS = [
    ("icon style is chosen by tile", style_is_chosen_by_tile),
    ("icon shape is chosen by button", shape_is_chosen_by_button),
    ("only the icon style looked at records", only_the_tile_looked_at_records),
    ("wide icon previews play a take as set", wide_previews_play_a_take_as_set),
    ("icon previews name the hotkey", previews_name_the_hotkey),
    ("icon previews follow the size at once", previews_follow_the_size_at_once),
    ("arrow keys move the icon shape and style", keyboard_moves_the_selection),
    ("floating icon takes the style with Apply", floating_icon_takes_the_style_with_apply),
    ("icon style tiles fit the page", tiles_fit_the_page),
    ("another icon shape or size keeps the page", another_shape_or_size_keeps_the_page),
    ("tooltip covers no icon style tile", tooltip_covers_no_tile),
    ("settings search finds the icon style", search_finds_the_icon_style),
]
