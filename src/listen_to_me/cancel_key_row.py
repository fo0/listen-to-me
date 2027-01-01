"""Settings → General → "Cancel hotkey" and "Re-insert hotkey": the field with
its key picker and the reason under it why a key cannot be the one. What the keys
do, and which keys can, is in `cancel_key.py` and `insert_last.py`.
"""

from __future__ import annotations

import logging
from collections.abc import Callable

from PySide6.QtCore import Qt
from PySide6.QtGui import QKeyEvent
from PySide6.QtWidgets import QFormLayout, QHBoxLayout, QLabel, QPushButton, QWidget

from . import cancel_key, insert_last
from .hotkey_edit import HotkeyEdit
from .keymap import MOD_ORDER
from .qtutil import elastic_label
from .widgets import ALT_GR, HotkeyCaptureDialog, make_label_with_info

log = logging.getLogger(__name__)

_INFO = (
    "Discards the running dictation and inserts nothing, like “Cancel recording” in the "
    "tray menu, from any application. The application in front gets the key as well, so Esc "
    "may close a dialog there. In hold mode prefer an F-key: with Alt held down, Windows "
    "switches windows on Esc. Esc in a window or menu of this app does not cancel. A system "
    "audio recording is never cancelled this way."
)
_TOOLTIP = (
    "The key that discards a dictation while you record. Leave it EMPTY to switch it off. "
    "Type it like “Esc”, “F8” or “Ctrl + Alt + C”, or click “Change…” and press the key."
)


class CancelKeyCaptureDialog(HotkeyCaptureDialog):
    """The key picker with two rules the other way round: Esc is a key like any
    other, so only the button closes the dialog without one, and modifiers alone
    are never enough, so there is nothing to confirm."""

    _HOW_TO = "Press the key, e.g. Esc, F8 or Ctrl + Alt + C."
    # Without Shift, which is not enough here (`cancel_key.problem`).
    _needs_modifier = "Add a modifier — Ctrl / Alt / Win — or use an F-key"

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Set cancel hotkey")
        self._instruction.setText(self._HOW_TO)
        self._ok_button.hide()
        self._cancel_button.setToolTip("Close without changing the hotkey.")

    def _on_press(self, e: QKeyEvent) -> None:
        if int(e.key()) != int(Qt.Key.Key_Escape):
            super()._on_press(e)
        elif self._alt_gr:
            self._refuse(ALT_GR)
        elif not e.isAutoRepeat():
            self._take("+".join([m for m in MOD_ORDER if m in self._held] + ["<esc>"]))

    def _update_display(self) -> None:
        # Let go again, modifiers are forgotten: Enter confirms them otherwise.
        self._captured = list(self._held)
        super()._update_display()
        self._instruction.setText(self._HOW_TO)


class CancelKeyRow(QWidget):
    """The row; `edit` holds the combination, `add_to_form` puts it in place."""

    NAME, INFO, TOOLTIP = "Cancel hotkey", _INFO, _TOOLTIP
    EMPTY = "Empty — no key cancels a recording"
    PICKER: type[HotkeyCaptureDialog] = CancelKeyCaptureDialog
    _check = staticmethod(cancel_key.problem)

    def __init__(self, combo: str, capture: Callable[[type[HotkeyCaptureDialog]], str | None]):
        """`capture` opens a key picker with the hotkeys paused."""
        super().__init__()
        self._capture = capture
        self._hotkeys: dict[str, HotkeyEdit] = {}
        self._form: QFormLayout | None = None
        self.edit = HotkeyEdit(combo)
        self.edit.setToolTip(self.TOOLTIP)
        self.edit.setAccessibleName(self.NAME)
        self.edit.setPlaceholderText(self.EMPTY)
        self.edit.setClearButtonEnabled(True)
        self.button = QPushButton("Change…")
        self.button.setAutoDefault(False)
        self.button.setAccessibleName(f"Change {self.NAME.lower()}")
        self.button.setToolTip("Records the next key you press — no typing needed.")
        self.button.clicked.connect(self._pick)
        row = QHBoxLayout(self)
        row.setContentsMargins(0, 0, 0, 0)
        row.addWidget(self.edit, 1)
        row.addWidget(self.button)
        self.error = QLabel()
        self.error.setProperty("role", "error")
        self.error.setTextFormat(Qt.TextFormat.PlainText)  # it quotes what was typed
        elastic_label(self.error)  # as wide as the row, wrapping only then
        self.edit.textChanged.connect(self.refresh)

    def add_to_form(self, form: QFormLayout) -> None:
        form.addRow(make_label_with_info(f"{self.NAME}:", self.INFO, buddy=self.edit), self)
        form.addRow("", self.error)
        self._form = form
        self.refresh()

    def watch(self, source: str, edit: HotkeyEdit) -> None:
        """Compare with the hotkey in `edit` from now on."""
        self._hotkeys[source] = edit
        edit.textChanged.connect(self.refresh)
        self.refresh()

    def problem(self) -> str:
        """Why the key in the field cannot work, "" when it can or is empty."""
        hotkeys = {source: edit.combo().strip() for source, edit in self._hotkeys.items()}
        try:
            return self._check(self.edit.combo(), hotkeys)
        except Exception:
            # Parsing needs pynput, which a headless run cannot import: staying
            # quiet beats calling a key broken because we could not look.
            log.debug("could not check the %s", self.NAME.lower(), exc_info=True)
            return ""

    def refresh(self) -> None:
        """Show the reason under the field, and on it for a screen reader."""
        reason = self.problem()
        self.error.setText(reason)
        self.edit.setAccessibleDescription(reason)
        if self._form is not None:
            self._form.setRowVisible(self.error, bool(reason))

    def _pick(self) -> None:
        combo = self._capture(self.PICKER)
        if combo:
            self.edit.set_combo(combo)


class InsertLastRow(CancelKeyRow):
    """The same row for the key that inserts the last transcript again."""

    NAME = "Re-insert hotkey"
    INFO = (
        "Inserts the newest transcript of the history at the cursor once more, from any "
        "application: after a paste that went to the wrong window, or to have the same text "
        "in a second place. The application in front gets the key as well, so pick one it "
        "does not use."
    )
    TOOLTIP = (
        "The key that inserts the last transcript again. Leave it EMPTY to switch it off. "
        "Type it like “F8” or “Ctrl + Alt + I”, or click “Change…” and press the keys."
    )
    EMPTY = "Empty — no key inserts the last transcript again"
    PICKER = HotkeyCaptureDialog
    _check = staticmethod(insert_last.problem)
