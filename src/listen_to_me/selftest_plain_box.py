"""The self-test's check for `plain_box.py`, wired up in `selftest.py`."""

from __future__ import annotations


def message_boxes_show_typed_text() -> None:
    """A box of the settings window shows what the user typed letter by letter,
    also what Qt takes for HTML: a mute keybind "<b>" was missing from the
    message that refuses it. Any other text reaches the box untouched."""
    from PySide6.QtCore import QTimer
    from PySide6.QtGui import QTextDocument
    from PySide6.QtWidgets import QApplication, QLabel

    from . import settings_ui
    from .selftest import _ensure_qapp

    _ensure_qapp()
    box, shown = settings_ui.QMessageBox, []

    def read() -> None:
        """Note the box that is open, as text and as its label has it."""
        opened = QApplication.activeModalWidget()
        text = opened.findChild(QLabel, "qt_msgbox_label").text()
        document = QTextDocument()
        document.setHtml(text)
        shown.append((text, document.toPlainText()))
        opened.done(0)

    for ask in (box.question, box.information, box.warning, box.critical):
        for typed in ("<b>", "<i>OBS</i> & co", "<ctrl>+<b>", "Ctrl + M", "a < b"):
            message = f"“{typed}” is not a valid combination.\n\nClick “Change…”."
            shown.clear()
            QTimer.singleShot(0, read)
            ask(None, "Listen To Me", message, box.StandardButton.Ok)
            ((text, rendered),) = shown
            assert text == message or rendered.split() == message.split(), (typed, text)
            assert (text == message) == (typed not in ("<b>", "<i>OBS</i> & co")), (typed, text)
