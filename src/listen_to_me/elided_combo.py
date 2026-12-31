"""An "…" where a closed dropdown is too narrow for its entry.

Qt cuts the text off there, in the middle of a letter if need be, and nothing
says that there is more. An event filter and no subclass: every dropdown that
`qtutil.elastic_combo` lets shrink needs it, wherever it was made.
"""

from __future__ import annotations

from PySide6.QtCore import QEvent, QObject, Qt
from PySide6.QtWidgets import QComboBox, QStyle, QStyleOptionComboBox, QStylePainter


class _Elider(QObject):
    def eventFilter(self, combo, event) -> bool:  # noqa: N802 (Qt naming)
        if event.type() != QEvent.Type.Paint or combo.isEditable():
            return False
        option = QStyleOptionComboBox()
        combo.initStyleOption(option)
        shown = shown_text(combo, option)
        if shown == option.currentText:
            return False  # it fits: Qt paints it
        option.currentText = shown
        painter = QStylePainter(combo)
        painter.drawComplexControl(QStyle.ComplexControl.CC_ComboBox, option)
        painter.drawControl(QStyle.ControlElement.CE_ComboBoxLabel, option)
        painter.end()
        return True


def shown_text(combo: QComboBox, option: QStyleOptionComboBox) -> str:
    """The text of `option` as far as the closed `combo` has room for it."""
    area = combo.style().subControlRect(
        QStyle.ComplexControl.CC_ComboBox,
        option,
        QStyle.SubControl.SC_ComboBoxEditField,
        combo,
    )
    room = area.width() - 2  # the pixel the style leaves free on either side
    return option.fontMetrics.elidedText(option.currentText, Qt.TextElideMode.ElideRight, room)


def elide_closed(combo: QComboBox) -> None:
    """Once per combo. One of a class of its own paints its text itself
    (`cloud_model_combo`)."""
    if type(combo) is QComboBox and combo.findChild(_Elider) is None:
        combo.installEventFilter(_Elider(combo))
