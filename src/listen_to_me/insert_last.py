"""The key that inserts the last transcript once more (the `insert_last_hotkey`
setting, empty by default).

A paste that landed in the wrong window, or a text wanted in a second place,
meant "Copy last transcript" in the tray menu, back to the window and Ctrl+V.

What can be such a key is decided here, for Settings and for a config edited by
hand: `problem`. Qt-free.
"""

from __future__ import annotations

import logging
import sys
import threading
import time
from collections.abc import Mapping

from . import cancel_key
from .hotkeys import Hotkeys

log = logging.getLogger(__name__)

# Off Windows nobody can ask whether a key is still down (`held_keys`), and the
# Ctrl+V or the typing must not run into the rest of the combination.
_LET_GO_S = 0.0 if sys.platform == "win32" else 0.2


def problem(combo: str, hotkeys: Mapping[str, str]) -> str:
    """Why `combo` cannot insert the last transcript, for the user to read, or ""
    when it can; an empty one is off. `hotkeys` are the app's others by name.
    Raises where pynput cannot be imported."""
    from .keymap import allowed_standalone, combo_tokens, readable_keys

    modifiers, keys = combo_tokens(str(combo or "").strip())
    if len(keys) == 1:
        if modifiers <= {"<shift>"} and not allowed_standalone(*keys):
            return (
                f"“{readable_keys(combo)}” would insert it while you type. "
                "Add Ctrl, Alt or Win, or use an F-key."
            )
        if keys == {"v"} and modifiers in ({"<ctrl>"}, {"<cmd>"}):
            return f"“{readable_keys(combo)}” is how the app itself pastes."
    return cancel_key.problem(combo, hotkeys)


class InsertLast:
    """The listener and the thread that inserts. Main thread only."""

    def __init__(self, app):
        self._app = app
        # On the release: the Ctrl+V must not meet the combination still held.
        self._keys = Hotkeys(lambda: None, lambda: app.post("insert_last", None))
        self._worker: threading.Thread | None = None
        # The combination it listens for, "" while it does not.
        self.combo = ""
        # The combination the user was last told about.
        self._reported = ""

    def register(self) -> None:
        """Listen, unless the key is off or cannot work. Settings refuses such a
        key, but config.json can be edited by hand. Said once per combination,
        since this runs with every registration of the recording hotkeys."""
        self.stop()
        cfg = self._app.cfg
        combo = str(cfg["insert_last_hotkey"] or "").strip()
        others = {
            "microphone": cfg["hotkey"],
            "system audio": cfg["system_audio"]["hotkey"],
            "cancel": cfg["cancel_hotkey"],
        }
        try:
            reason = problem(combo, others)
            if combo and not reason:
                self._keys.register(combo, mode="hold")
                self.combo = combo
        except Exception:
            log.exception("could not register the re-insert hotkey %r", combo)
            reason = "it could not be registered."
        if reason and self._reported != combo:
            self._app.notify(
                f"The re-insert hotkey is off: {reason} Change it in Settings → General.",
                force=True,
            )
        self._reported = combo if reason else ""

    def stop(self) -> None:
        self._keys.stop()
        self.combo = ""

    def insert(self, text: str) -> None:
        """Insert `text` like a fresh transcript. Off the main thread, which the
        waiting for keys and clipboard would block; one at a time."""
        if self._worker is not None and self._worker.is_alive():
            return

        def work() -> None:
            time.sleep(_LET_GO_S)
            self._app._insert_transcript(text)

        self._worker = threading.Thread(target=work, name="insert-last", daemon=True)
        self._worker.start()
