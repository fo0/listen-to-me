"""Esc cancels a running dictation (the `esc_cancels` setting, off by default).

Starting and stopping a take is one key press, but discarding one meant the
tray menu or the floating icon's: whoever started by mistake or got stuck
halfway let the take end and deleted the text again.

A listener of its own rather than a third `Hotkeys`: it runs only while a
microphone take does, so an Esc is not even looked at the rest of the day, and
it has a question of its own to answer — whose Esc is this? Not one pressed
together with a modifier (Ctrl+Shift+Esc opens the Task Manager), except for
those a hold-mode hotkey keeps down for as long as the take lasts, and not one
that closes a menu or a window of this app. The program in front gets the key
as well; a listener cannot keep it to itself.
"""

from __future__ import annotations

import logging
from collections.abc import Callable

from .hotkeys import _chord_keys, _modifier_keys

log = logging.getLogger(__name__)


def own_ui_in_front() -> bool:
    """Whether Esc goes to this app itself: one of its menus is open or one of
    its windows has the keyboard. Main thread only. The floating icon never
    takes the keyboard, and a tray icon embedded as a window of its own only
    seems to (`qtutil.own_window_takes_no_text`)."""
    from PySide6.QtCore import Qt
    from PySide6.QtWidgets import QApplication

    if QApplication.activePopupWidget() is not None:
        return True
    window = QApplication.activeWindow()
    return window is not None and not (
        window.windowFlags() & Qt.WindowType.BypassWindowManagerHint
    )


class EscCancel:
    """`on_escape(take)` runs on the listener's thread, for an Esc that is
    meant for the take `arm` was called with."""

    def __init__(
        self,
        on_escape: Callable[[int], None],
        app_holds: Callable[[set], bool] = lambda keys: False,
        own_ui: Callable[[], bool] = own_ui_in_front,
    ):
        """`app_holds` tells whether the app itself has these keys down for a
        mute target, as it does for `Hotkeys`: a push-to-mute keybind stays
        pressed as long as the take runs."""
        self._on_escape, self._app_holds, self._own_ui = on_escape, app_holds, own_ui
        self._listener = None
        # Looked up ahead of the key press: the listener's thread must not ask
        # Qt, and by the time the main thread hears of the Esc, the menu or
        # window it closed is gone.
        self._own_ui_open = False

    def arm(self, take: int, hotkey: str, hold: bool) -> None:
        """Listen for the length of `take`. `hotkey` is the one that started
        it; one that contains Esc keeps the key for itself."""
        from pynput import keyboard

        self.disarm()
        escape = keyboard.Key.esc
        own = set(_chord_keys(hotkey))
        if escape.value.vk in {getattr(key, "vk", None) for key in own}:
            log.info("Esc is part of the hotkey — it does not cancel the recording")
            return
        modifiers = _modifier_keys(keyboard)
        expected = own if hold else set()
        down: set = set()

        # Synthesized keys count: a Caps Lock remapped to Esc arrives as one.
        def pressed(key) -> None:
            name = listener.canonical(key)
            if name in modifiers:
                down.add(name)
            elif key == escape and not self._own_ui_open:
                extra = down - expected
                if not extra or self._app_holds(extra):
                    self._on_escape(take)

        def released(key) -> None:
            down.discard(listener.canonical(key))

        self._own_ui_open = self._own_ui()
        listener = keyboard.Listener(on_press=pressed, on_release=released)
        listener.start()
        self._listener = listener

    def tick(self) -> None:
        """From `App._poll`, every 100 ms: see `_own_ui_open`."""
        if self._listener is not None:
            self._own_ui_open = self._own_ui()

    def disarm(self) -> None:
        listener, self._listener = self._listener, None
        if listener is not None:
            try:
                listener.stop()
            except Exception:
                log.debug("could not stop listening for Esc", exc_info=True)
