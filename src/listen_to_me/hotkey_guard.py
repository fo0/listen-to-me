"""Keeps the recording hotkeys away from the controls of the app's own windows.

The global listener only watches the keyboard, so the window in front gets the
keys of a hotkey too, and a Qt button takes a Space whatever modifiers are
held. With one of the app's windows in front the default Ctrl+Alt+Space thus
pressed the focused control as well: "Don't insert", and the dictation the same
press had just ended was gone (#534).

One filter in front of all controls instead of a check in each of them. It sits
on the window that has the keyboard, not on the application, where Python would
be asked about every paint, timer and mouse move of the process.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable

from PySide6.QtCore import QEvent, QObject, Qt
from PySide6.QtWidgets import QApplication

from .keymap import combo_tokens, key_token
from .widgets import HotkeyCaptureDialog

_CTRL, _ALT = Qt.KeyboardModifier.ControlModifier, Qt.KeyboardModifier.AltModifier
_SHIFT, _META = Qt.KeyboardModifier.ShiftModifier, Qt.KeyboardModifier.MetaModifier
# As in hotkeys._REPEATS_WITHIN_S: the first repeat of a held key comes within a
# fraction of a second unless the user slowed it down.
_REPEATS_WITHIN_MS = 2000
_MODIFIERS = {"<ctrl>": _CTRL, "<alt>": _ALT, "<shift>": _SHIFT, "<cmd>": _META}


class HotkeyGuard(QObject):
    """Swallows the key presses that belong to one of `combos()`, which is
    asked on every press: the settings change them at runtime, and a paused
    hotkey is still a hotkey.

    Swallowed are the press, its auto-repeats and the ShortcutOverride ahead of
    each, which would otherwise look for a shortcut or a mnemonic. Not the
    modifiers, which operate nothing by themselves, and never a release: it
    does nothing to a control that saw no press, while a button that did see
    one would stay down without it.

    Two receivers still get them. The dialog that captures a hotkey, and an
    editable field when the press types a character: a German Ctrl+Alt+E is the
    € of AltGr+E, and no event tells the two apart.
    """

    def __init__(self, qapp: QApplication, combos: Callable[[], Iterable[str]]):
        super().__init__(qapp)
        self._combos = combos
        # The keys whose press was swallowed, by scan code, since the key code
        # changes with the modifiers: (time of the last event, came up with it).
        self._swallowed: dict[int, tuple[int, bool]] = {}
        qapp.focusWindowChanged.connect(self._watch)
        self._watch(qapp.focusWindow())

    def _watch(self, window) -> None:
        if window is not None:
            window.installEventFilter(self)  # once per window, however often

    def eventFilter(self, window, event) -> bool:  # noqa: N802 (Qt naming)
        kind = event.type()
        if kind in (QEvent.Type.KeyPress, QEvent.Type.ShortcutOverride):
            key = event.nativeScanCode() or event.key()
            # The modifiers may come up first; the repeats that follow are
            # still those of the hotkey, not a held Space.
            if not (self._still_down(key, event) or self._is_hotkey(event)):
                self._swallowed.pop(key, None)
                return False
            self._swallowed[key] = event.timestamp(), False
            event.accept()  # an ignored override goes on to the shortcuts
            return True
        if kind == QEvent.Type.KeyRelease:
            key = event.nativeScanCode() or event.key()
            if key in self._swallowed:
                self._swallowed[key] = event.timestamp(), not event.isAutoRepeat()
        return False

    def _still_down(self, key: int, event) -> bool:
        """Whether this press only repeats one swallowed before.

        Qt's own mark does not tell. On Windows a repeat arrives as a new press,
        without a release before it, once a modifier came up since the last one.
        On X11 repeats are pairs of a release and a press with the same time,
        and about one pair in twenty is not marked. So the key is down until it
        really comes up, and that release is not lost: it is, when another
        program has the keyboard by then, and the key counts as up once it has
        been silent for longer than any repeat takes to come."""
        if key not in self._swallowed:
            return False
        last, up = self._swallowed[key]
        if up:
            return event.timestamp() == last != 0  # 0: an event without a time
        return event.isAutoRepeat() or event.timestamp() - last <= _REPEATS_WITHIN_MS

    def _is_hotkey(self, event) -> bool:
        """Whether this press completes a hotkey and is not wanted as a key.
        Further modifiers do not matter, as they do not to the listener."""
        token = key_token(event.key(), event.text())
        held = {name for name, flag in _MODIFIERS.items() if event.modifiers() & flag}
        if token is None or not any(
            keys == {token} and modifiers <= held
            for modifiers, keys in map(combo_tokens, self._combos())
        ):
            return False
        if isinstance(QApplication.activeWindow(), HotkeyCaptureDialog):
            return False
        field = QApplication.focusWidget()
        editable = field is not None and field.testAttribute(
            Qt.WidgetAttribute.WA_InputMethodEnabled
        )
        return not (editable and self._types(event))

    @staticmethod
    def _types(event) -> bool:
        """Whether an editable field takes this press for a character: alone or
        with Shift, or with AltGr, which is Ctrl+Alt on Windows. A blank with
        Ctrl+Alt is the hotkey; nobody types one that way."""
        text, chord = event.text(), event.modifiers() & (_CTRL | _ALT | _META)
        if not text or not text.isprintable():
            return False
        return not chord or (chord == _CTRL | _ALT and not text.isspace())
