"""A button that is greyed out while what it started runs."""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QAbstractButton, QWidget


class BusyButton:
    """Greys `button` out and back in without losing the user's place.

    Qt moves the keyboard focus on when the focused button is disabled, and
    leaves it there. Where it went is noted and the button gets it back, but only
    while it still sits there: a user who moved on meanwhile stays where they
    are."""

    def __init__(self, button: QAbstractButton):
        self._button = button
        self._moved_to: QWidget | None = None

    def set_busy(self, busy: bool) -> None:
        button = self._button
        if busy != button.isEnabled():
            return  # as it is already
        window = button.window()
        if busy:
            focused = window.focusWidget() is button
            button.setEnabled(False)
            self._moved_to = window.focusWidget() if focused else None
            return
        button.setEnabled(True)
        moved_to, self._moved_to = self._moved_to, None
        if moved_to is not None and window.focusWidget() is moved_to:
            button.setFocus(Qt.FocusReason.OtherFocusReason)
