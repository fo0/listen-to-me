"""Message boxes that show their text as it is.

QMessageBox decides by the look of a text whether it is HTML. Several boxes of
the settings window quote what the user typed or dictated, so a mute keybind
"<b>" vanished from "… is not a valid combination" and set the rest in bold.
"""

from __future__ import annotations

from PySide6.QtGui import Qt
from PySide6.QtWidgets import QMessageBox


def _literal(text: str) -> str:
    """`text` for a box to show unchanged. Written as HTML only where Qt would
    read it as such: a box lays the two kinds out differently."""
    return Qt.convertFromPlainText(text) if Qt.mightBeRichText(text) else text


class PlainMessageBox(QMessageBox):
    """QMessageBox whose one-call boxes take plain text."""

    @staticmethod
    def question(parent, title, text, *buttons):
        return QMessageBox.question(parent, title, _literal(text), *buttons)

    @staticmethod
    def information(parent, title, text, *buttons):
        return QMessageBox.information(parent, title, _literal(text), *buttons)

    @staticmethod
    def warning(parent, title, text, *buttons):
        return QMessageBox.warning(parent, title, _literal(text), *buttons)

    @staticmethod
    def critical(parent, title, text, *buttons):
        return QMessageBox.critical(parent, title, _literal(text), *buttons)
