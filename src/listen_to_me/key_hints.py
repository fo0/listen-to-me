"""What the controls say about the two optional keys: the cancel hotkey
(`cancel_key.py`) and the re-insert hotkey (`insert_last.py`).

Both are set once in Settings → General and were named nowhere else, so a
forgotten one could only be looked up there. Only a key that is listened for
right now is named: a paused or refused one does nothing. Qt-free.
"""

from __future__ import annotations

from .keymap import hotkey_label


def _live_key(app, listener: str) -> str:
    """The key the app's `listener` waits for right now, "" for none. getattr:
    the self-test's App stubs have neither listener."""
    return hotkey_label(getattr(getattr(app, listener, None), "combo", ""))


def with_cancel_key(app, tooltip: str) -> str:
    """`tooltip` of a control that discards the running take, with its key.

    "Any other app": Esc in a window or menu of this one closes that instead."""
    key = _live_key(app, "cancel_key")
    return f"{tooltip} In any other app, {key} does the same." if key else tooltip


def with_cancel_key_short(app, status: str) -> str:
    """The same for the floating icon's status line of a running take."""
    key = _live_key(app, "cancel_key")
    return f"{status} · {key} discards it" if key else status


def with_insert_last_key(app, tooltip: str) -> str:
    """`tooltip` of "Copy last transcript", with the key that saves the paste.
    Not during a take: the app refuses the key then."""
    key = _live_key(app, "insert_last") if app.state == "idle" else ""
    return f"{tooltip} {key} inserts it at the cursor again." if key else tooltip
