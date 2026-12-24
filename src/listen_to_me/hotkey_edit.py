"""The text field for a key combination: reads "Ctrl + Alt + Space", keeps the
spelling config.json stores ("<ctrl>+<alt>+<space>")."""

from __future__ import annotations

import logging

from PySide6.QtWidgets import QLineEdit, QWidget

from .hotkeys import Hotkeys
from .keymap import parse_keys, readable_keys

log = logging.getLogger(__name__)


class HotkeyEdit(QLineEdit):
    """A line edit whose value is `combo()`, not `text()`."""

    def __init__(self, combo: str = "", parent: QWidget | None = None):
        super().__init__(parent)
        self._combo = ""
        # The text that stands for _combo; None once only the text counts.
        self._shown: str | None = ""
        self.textEdited.connect(self._on_edited)
        self.editingFinished.connect(self._settle)
        self.set_combo(combo)

    def combo(self) -> str:
        """The stored spelling. Exactly what `set_combo` got while the field
        still shows it: "<ctrl_l>" reads "Ctrl" like "<ctrl>" does, and saving
        an untouched field must not rewrite one into the other."""
        text = self.text()
        return self._combo if text == self._shown else parse_keys(text)

    def set_combo(self, combo: str) -> None:
        # Before the text: the textChanged listeners ask for combo().
        self._combo = str(combo or "")
        self._shown = readable_keys(self._combo) if self._combo.strip() else ""
        if self.text() != self._shown:
            self.setText(self._shown)

    def _on_edited(self) -> None:
        # A stored value shown as it is was not usable. Once the user is at it
        # the text counts, or typing the very same thing would not help.
        if self._shown == self._combo:
            self._shown = None

    def _settle(self) -> None:
        """A finished valid combination takes the readable form; anything else
        stays as typed, for the user to correct."""
        combo = self.combo()
        try:
            valid = Hotkeys.validate(combo.strip())
        except Exception:  # parsing needs pynput, which a headless run cannot import
            log.debug("could not check the hotkey %r", combo, exc_info=True)
            return
        if valid:
            self.set_combo(combo)
