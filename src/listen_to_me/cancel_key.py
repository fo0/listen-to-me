"""The key that discards a running dictation (the `cancel_hotkey` setting, empty
by default).

Starting and stopping a take is one key press, but discarding one meant the
tray menu or the floating icon's: whoever started by mistake or got stuck
halfway let the take end and deleted the text again.

A listener of its own rather than a third `Hotkeys`: it runs only while a
microphone take does, so the key is not even looked at the rest of the day, and
it is stricter. A hotkey fires whatever else is held; this one throws words
away, so a further modifier makes it another program's shortcut (Ctrl+Shift+Esc
opens the Task Manager), and a modifier it never saw go down counts only with
proof. The program in front gets the key as well; a listener cannot keep it to
itself.

What can be such a key is decided here too, once for Settings, for a config
edited by hand and for the listener: `problem`. A clash with a mute keybind is
looked for in Settings only: `mute_keybind_problem`.
"""

from __future__ import annotations

import logging
import sys
import time
from collections.abc import Callable, Mapping

from .hotkeys import (
    _RECHECK_AFTER_S,
    Hotkeys,
    _chord_keys,
    _modifier_keys,
    _name_alt_under_shift,
)
from .injector import held_keys

log = logging.getLogger(__name__)

_ESC = "<esc>"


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


# ------------------------------------------------------- what can be the key


def migrate(stored: dict) -> None:
    """Turn the check box "Esc cancels the recording" of older versions into the
    key it stood for, in the values read from config.json."""
    if stored.pop("esc_cancels", None) in (True, 1):  # config._coerce took a 1 as well
        stored.setdefault("cancel_hotkey", _ESC)


def problem(combo: str, hotkeys: Mapping[str, str]) -> str:
    """Why `combo` cannot cancel a dictation, for the user to read, or "" when
    it can; an empty one is off. `hotkeys` are the recording hotkeys by the
    name of their source. Raises where pynput cannot be imported."""
    from .keymap import allowed_standalone, combo_tokens, pretty_keys, readable_keys

    combo = str(combo or "").strip()
    if not combo:
        return ""
    if "<alt_gr>" in combo.lower():  # combo_tokens takes it for an Alt
        return "AltGr types characters. Use Ctrl, Alt or Win instead."
    if not Hotkeys.validate(combo):
        return f"“{readable_keys(combo)}” is not a valid combination."
    modifiers, keys = combo_tokens(combo)
    if len(keys) != 1:
        return "Needs exactly one key besides Ctrl, Alt, Shift and Win."
    (key,) = keys
    # With Shift alone it is still typing: a capital C, a Shift+Backspace.
    if modifiers <= {"<shift>"} and key != _ESC and not allowed_standalone(key):
        return (
            f"“{readable_keys(combo)}” would discard the dictation while you type. "
            "Add Ctrl, Alt or Win, or use an F-key."
        )
    for source, hotkey in hotkeys.items():
        if key in combo_tokens(hotkey)[1]:
            return f"“{' '.join(pretty_keys(key))}” is already part of the {source} hotkey."
    return ""


def mute_keybind_problem(cancel: str, keybind: str, mode: str) -> str:
    """Why the app a mute target stands for cannot have this keybind next to the
    cancel hotkey, or "" when it can."""
    from .keymap import combo_tokens, readable_keys

    own = combo_tokens(cancel.strip())
    if not own[1]:
        return ""
    theirs = combo_tokens(keybind.strip())
    if own == theirs:
        return (
            "is the cancel hotkey as well — cancelling a recording would also switch "
            "that app's mute."
        )
    if mode == "hold" and own[1] & theirs[1]:
        return (
            "stays pressed during the whole recording — the cancel hotkey "
            f"({readable_keys(cancel)}) could not be pressed."
        )
    return ""


def _problem_in(cfg) -> str:
    """`problem` for a whole config. Mute keybinds are compared in Settings only."""
    hotkeys = {"microphone": cfg["hotkey"], "system audio": cfg["system_audio"]["hotkey"]}
    return problem(cfg["cancel_hotkey"], hotkeys)


def report_problem(app) -> None:
    """Say once per combination that the stored cancel hotkey cannot work.

    Settings refuses such a key, but config.json can be edited by hand and the
    setup wizard can pick the same key for the dictation. Called with every
    registration of the hotkeys, like `app._register_system_hotkey`. getattr:
    stubs borrow `App._register_hotkey`."""
    listener = getattr(app, "cancel_key", None)
    if listener is None:
        return
    combo = app.cfg["cancel_hotkey"]
    try:
        reason = _problem_in(app.cfg)
    except Exception:  # no pynput: the dictation hotkey has said so already
        log.debug("could not check the cancel hotkey %r", combo, exc_info=True)
        return
    if not reason:
        listener.reported = None
        return
    log.warning("cancel hotkey %r cannot work: %s", combo, reason)
    if listener.reported != combo:
        listener.reported = combo
        # Forced: the key does nothing until it is changed, and the user would
        # find out in the middle of the dictation it was meant to discard.
        app.notify(
            f"The cancel hotkey is off: {reason} Change it in Settings → General.",
            force=True,
        )


# --------------------------------------------------------------- the listener


class CancelKey:
    """`on_cancel(take)` runs on the listener's thread, for a press that is
    meant for the take `arm` was called with."""

    def __init__(
        self,
        on_cancel: Callable[[int], None],
        app_holds: Callable[[set], bool] = lambda keys: False,
        hotkey_held: Callable[[], bool] = lambda: False,
        own_ui: Callable[[], bool] = own_ui_in_front,
    ):
        """`app_holds` tells whether the app itself has these keys down for a
        mute target, as it does for `Hotkeys`, and `hotkey_held` whether a
        hold-mode dictation hotkey is down right now (`Hotkeys.held`)."""
        self._on_cancel, self._app_holds = on_cancel, app_holds
        self._hotkey_held, self._own_ui = hotkey_held, own_ui
        self._listener = None
        # The combination it listens for right now, "" while it does not.
        self.combo = ""
        # The combination `report_problem` last complained about.
        self.reported: str | None = None
        # Esc without a modifier closes the app's own menus and windows; no
        # other key does. Whether one is open is looked up ahead of the key
        # press: the listener's thread must not ask Qt, and by the time the main
        # thread hears of the Esc, the menu or window it closed is gone.
        self._plain_esc = False
        self._own_ui_open = False

    def arm(self, take: int, cfg) -> None:
        """Listen for the length of `take`, unless the key is off or cannot
        work (`report_problem` tells the user)."""
        self.disarm()
        combo = str(cfg["cancel_hotkey"] or "").strip()
        if not combo or _problem_in(cfg):
            return
        from pynput import keyboard

        from .keymap import combo_tokens

        every_modifier = _modifier_keys(keyboard)
        chord = set(_chord_keys(combo))
        wanted = chord & every_modifier
        (cancel,) = chord - wanted
        # A hold-mode hotkey was pressed before this listener started, so it
        # never sees these go down.
        hotkey, hold = str(cfg["hotkey"] or ""), cfg["hotkey_mode"] == "hold"
        hotkeys_own = (
            set(_chord_keys(hotkey)) & every_modifier
            if hold and Hotkeys.validate(hotkey)
            else set()
        )
        down: dict = {}  # modifier → when it was last pressed

        def polled(name) -> bool | None:
            """Whether Windows has the modifier `name` down; None elsewhere."""
            sides = (key for key in every_modifier if listener.canonical(key) == name)
            held = held_keys({key.value.vk for key in sides})
            return None if held is None else bool(held)

        def meant() -> bool:
            """Whether the modifiers are exactly the ones of the combination."""
            # The release of a key gets lost while the lock screen or an elevated
            # window has the keyboard. As in Hotkeys._forget_released, one just
            # pressed is taken at its word.
            before = time.monotonic() - _RECHECK_AFTER_S
            for name in [name for name, since in down.items() if since <= before]:
                if polled(name) is False:
                    del down[name]
            # Not when the take was started from the tray: nothing is held then.
            held = hotkeys_own if hotkeys_own and self._hotkey_held() else set()
            extra = down.keys() - wanted - held
            if extra and not self._app_holds(extra):
                return False
            unseen = wanted - down.keys() - held
            # Still held from the press that started a toggle-mode take. Without
            # proof they are up: a "c" that is only typed must not discard it.
            return all(polled(name) for name in unseen)

        # Synthesized keys count: a Caps Lock remapped to Esc arrives as one.
        # Not those the app sends itself, whose mute keybind may share the key.
        def pressed(key) -> None:
            name = listener.canonical(key)
            if name in every_modifier:
                down[name] = time.monotonic()
            elif name == cancel and not self._own_ui_open:
                if not self._app_holds({cancel}) and meant():
                    self._on_cancel(take)

        def released(key) -> None:
            down.pop(listener.canonical(key), None)

        self._plain_esc = combo_tokens(combo) == (set(), {_ESC})
        self._own_ui_open = self._plain_esc and self._own_ui()
        listener = keyboard.Listener(on_press=pressed, on_release=released)
        if sys.platform not in ("win32", "darwin"):
            _name_alt_under_shift(listener, keyboard.Key.alt)
        listener.start()
        self._listener, self.combo = listener, combo

    def tick(self) -> None:
        """From `App._poll`, every 100 ms: see `_own_ui_open`."""
        if self._listener is not None:
            self._own_ui_open = self._plain_esc and self._own_ui()

    def disarm(self) -> None:
        listener, self._listener = self._listener, None
        self.combo = ""
        if listener is not None:
            try:
                listener.stop()
            except Exception:
                log.debug("could not stop listening for the cancel key", exc_info=True)
