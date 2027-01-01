"""The model dropdown of a hosted engine: every model with its stars, what it
costs, how it does live text and whether it is the recommended one, and a
"Compatible only" filter above the list (ADR-0015).

A `QComboBox` for the closed state, the keyboard and the forms it stands in;
the list that opens is a popup of its own, because Qt's has no room for a
filter. Both show the same item model. What a model is — speech-to-text or
not, how many stars — is `cloud_providers.models`' answer, not this module's.
"""

from __future__ import annotations

from PySide6.QtCore import QEvent, QModelIndex, QPoint, QRect, QSize, Qt, Signal
from PySide6.QtGui import QColor, QPainter, QPalette
from PySide6.QtWidgets import (
    QAbstractItemView,
    QCheckBox,
    QComboBox,
    QFrame,
    QHBoxLayout,
    QLabel,
    QListView,
    QStyle,
    QStyledItemDelegate,
    QStyleOptionComboBox,
    QStylePainter,
    QVBoxLayout,
)

from . import theme
from .cloud_providers import OTHER, CloudModel
from .widgets import InfoButton

COMPATIBLE_TIP = (
    "Hides models that cannot turn a recording into text. LiteLLM says what a model "
    "does; otherwise the app goes by its name."
)
_BADGE = "Recommended"
_STAR, _DOLLAR = "★", "$"
_MODEL_ROLE = Qt.ItemDataRole.UserRole
_GAP = 12
_MAX_ROWS = 9
_MIN_POPUP_WIDTH = 680  # a name as long as Voxtral's, with its note and the badge


def _spoken(model: CloudModel) -> str:
    """What a row says beside the name, for a screen reader: stars and cost are
    painted, not text."""
    stars = f"{model.stars} of 3 stars" if model.stars else ""
    if not stars and model.kind != OTHER:
        stars = "not rated"
    cost = f"cost {model.cost} of 3" if model.cost else ""
    recommended = _BADGE.lower() if model.recommended else ""
    return ", ".join(filter(None, (recommended, stars, cost, model.note)))


def _bold(font):
    font.setWeight(font.Weight.DemiBold)
    return font


def _paint_badge(painter: QPainter, right: int, area: QRect, fill: str = "accent_soft") -> int:
    """The "Recommended" pill, ending at `right`; returns where it begins."""
    tokens = theme.tokens()
    painter.save()
    font = _bold(painter.font())
    font.setPointSizeF(max(7.0, font.pointSizeF() - 1.5))
    painter.setFont(font)
    metrics = painter.fontMetrics()
    width, height = metrics.horizontalAdvance(_BADGE) + 10, metrics.height() + 2
    pill = QRect(right - width, area.center().y() - height // 2 + 1, width, height)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    painter.setPen(Qt.PenStyle.NoPen)
    painter.setBrush(QColor(tokens[fill]))
    painter.drawRoundedRect(pill, 4, 4)
    painter.setPen(QColor(tokens["accent_text"]))
    painter.drawText(pill, Qt.AlignmentFlag.AlignCenter, _BADGE)
    painter.restore()
    return pill.left()


_LEFT = Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter


def _marks_width(metrics, mark: str) -> int:
    return 3 * (metrics.horizontalAdvance(mark) + 1)


def _paint_marks(
    painter: QPainter, right: int, area: QRect, mark: str, count: int, token: str, empty: str
) -> int:
    """Three marks ending at `right`, `count` of them in the color `token`, the
    rest in `empty`; returns where they begin."""
    tokens, width = theme.tokens(), _marks_width(painter.fontMetrics(), mark)
    left, step = right - width, width // 3
    for index in range(3):
        painter.setPen(QColor(tokens[token if index < count else empty]))
        painter.drawText(QRect(left + index * step, area.top(), step, area.height()), _LEFT, mark)
    return left


def _paint_stars(
    painter: QPainter, right: int, area: QRect, model: CloudModel, empty: str = "border"
) -> int:
    """Its stars ending at `right`, or "not rated"; returns where they begin."""
    if model.stars:
        return _paint_marks(painter, right, area, _STAR, model.stars, "warning", empty)
    text = "not rated"
    width = painter.fontMetrics().horizontalAdvance(text)
    painter.setPen(QColor(theme.tokens()["muted"]))
    painter.drawText(QRect(right - width, area.top(), width, area.height()), _LEFT, text)
    return right - width


def _paint_cost(
    painter: QPainter, right: int, area: QRect, model: CloudModel, empty: str = "border"
) -> int:
    """What it costs, ending at `right`; nothing while the app does not know."""
    return _paint_marks(painter, right, area, _DOLLAR, model.cost, "success", empty)


def _badge_width(metrics) -> int:
    return metrics.horizontalAdvance(_BADGE) + 10


class _RowDelegate(QStyledItemDelegate):
    """Name, note, stars, cost and badge of one model, in columns."""

    def sizeHint(self, option, index) -> QSize:  # noqa: N802 (Qt naming)
        return QSize(_MIN_POPUP_WIDTH, option.fontMetrics.height() + 16)

    def paint(self, painter, option, index) -> None:
        model = index.data(_MODEL_ROLE)
        if model is None:
            return super().paint(painter, option, index)
        tokens = theme.tokens()
        state = option.state
        enabled = bool(state & QStyle.StateFlag.State_Enabled)
        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        area = option.rect.adjusted(2, 1, -2, -1)
        selected = tokens["accent_soft"]
        if enabled and state & QStyle.StateFlag.State_Selected:
            fill = selected
        elif enabled and state & QStyle.StateFlag.State_MouseOver:
            fill = tokens["hover"]
        else:
            fill = ""
        if fill:
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(fill))
            painter.drawRoundedRect(area, 6, 6)
        inner = area.adjusted(8, 0, -8, 0)
        right = inner.right()
        painter.setFont(option.font)
        slot = _badge_width(option.fontMetrics)
        if model.recommended:
            # On the selected row the pill would be the color of the row.
            _paint_badge(painter, right, inner, "accent_soft" if fill != selected else "base")
        right -= slot + _GAP // 2
        if model.kind != OTHER:  # nothing to rate: the note takes the room
            empty = "disabled" if fill else "border"  # which the fill would swallow
            if model.cost:
                _paint_cost(painter, right, inner, model, empty)
            right -= _marks_width(option.fontMetrics, _DOLLAR) + _GAP // 2
            right = _paint_stars(painter, right, inner, model, empty)
        right -= _GAP
        name_font = _bold(painter.font()) if enabled else painter.font()
        painter.setFont(name_font)
        metrics = painter.fontMetrics()
        room = right - inner.left()
        name = metrics.elidedText(model.id, Qt.TextElideMode.ElideMiddle, room)
        painter.setPen(QColor(tokens["text"] if enabled else tokens["muted"]))
        painter.drawText(QRect(inner.left(), inner.top(), room, inner.height()), _LEFT, name)
        left = inner.left() + metrics.horizontalAdvance(name) + _GAP
        painter.setFont(option.font)
        painter.setPen(QColor(tokens["warning" if model.retiring else "muted"]))
        if right - left > 30:
            note = option.fontMetrics.elidedText(
                model.note, Qt.TextElideMode.ElideRight, right - left
            )
            painter.drawText(
                QRect(left, inner.top(), right - left, inner.height()), _LEFT, note
            )
        painter.restore()


class _Popup(QFrame):
    """The open list: the filter on top, the models below."""

    def __init__(self, combo: CloudModelCombo):
        super().__init__(combo, Qt.WindowType.Popup)
        self.setProperty("card", "popup")
        # The click that closes it must not open it again at once.
        self.setAttribute(Qt.WidgetAttribute.WA_NoMouseReplay)
        self._combo = combo
        layout = QVBoxLayout(self)
        layout.setContentsMargins(6, 6, 6, 6)
        layout.setSpacing(4)
        head = QHBoxLayout()
        head.setContentsMargins(8, 0, 8, 0)
        head.setSpacing(4)
        self.compatible = QCheckBox("Compatible only")
        self.compatible.setChecked(True)
        self.compatible.toggled.connect(self.arrange)
        head.addWidget(self.compatible)
        head.addWidget(InfoButton(COMPATIBLE_TIP, accessible_name="About compatible models"))
        head.addStretch(1)
        self.count = QLabel("")
        self.count.setProperty("role", "hint")
        head.addWidget(self.count)
        layout.addLayout(head)
        self.view = QListView()
        self.view.setProperty("role", "popup-list")
        self.view.setAccessibleName("Models")
        self.view.setModel(combo.model())
        self.view.setItemDelegate(_RowDelegate(self.view))
        self.view.setMouseTracking(True)
        self.view.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.view.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.view.setFrameShape(QFrame.Shape.NoFrame)
        self.view.clicked.connect(self._pick)
        self.view.installEventFilter(self)
        layout.addWidget(self.view)

    def arrange(self, *_args) -> None:
        """Hide the rows the filter leaves out, count the rest, and take the
        size and the place that fit them."""
        combo = self._combo
        total, shown = combo.count(), 0
        for row in range(total):
            model = combo.itemData(row, _MODEL_ROLE)
            hidden = self.compatible.isChecked() and model.kind == OTHER
            self.view.setRowHidden(row, hidden)
            shown += not hidden
        self.count.setText(combo.state_text or f"{shown} of {total} models")
        row_height = self.view.sizeHintForRow(0) if total else 0
        self.view.setVisible(shown > 0)
        below = combo.mapToGlobal(QPoint(0, combo.height() + 2))
        above = below.y() - combo.height() - 4
        screen = combo.screen().availableGeometry()
        rooms = screen.bottom() - below.y(), above - screen.top()
        rows = max(1, min(shown, _MAX_ROWS))
        while True:
            self.view.setFixedHeight(rows * row_height + 2)
            self.layout().activate()
            height = self.layout().totalSizeHint().height()
            if height <= max(rooms) or rows == 1:
                break
            rows -= 1  # the rest scrolls
        width = min(max(combo.width(), _MIN_POPUP_WIDTH), screen.width())
        y = below.y() if height <= rooms[0] else above - height
        y = max(screen.top(), min(y, screen.bottom() - height))
        x = max(screen.left(), min(below.x(), screen.right() - width))
        self.setGeometry(x, y, width, height)

    def _pick(self, index: QModelIndex) -> None:
        if index.isValid() and index.flags() & Qt.ItemFlag.ItemIsEnabled:
            self.hide()
            if index.row() != self._combo.currentIndex():
                # The same one again is no new choice: live text that was
                # switched off for it since stays off.
                self._combo.setCurrentIndex(index.row())
                self._combo.activated.emit(self._combo.currentIndex())
            self._combo.setFocus(Qt.FocusReason.PopupFocusReason)

    def eventFilter(self, obj, event) -> bool:  # noqa: N802 (Qt naming)
        if event.type() == QEvent.Type.KeyPress and event.key() in (
            Qt.Key.Key_Return, Qt.Key.Key_Enter, Qt.Key.Key_Space,
        ):
            self._pick(self.view.currentIndex())
            return True
        return super().eventFilter(obj, event)

    def keyPressEvent(self, event) -> None:  # noqa: N802 (Qt naming)
        if event.key() == Qt.Key.Key_Escape:
            self.hide()
            self._combo.setFocus(Qt.FocusReason.PopupFocusReason)
            return
        super().keyPressEvent(event)


class CloudModelCombo(QComboBox):
    """See the module docstring. Read with `model_id()`, filled with
    `set_models()`; `opened` fires before the list shows, for whoever has a
    fresher one."""

    opened = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.state_text = ""  # instead of the count: "Loading…"
        self._popup: _Popup | None = None
        self.setPlaceholderText("Choose a model")
        self.currentIndexChanged.connect(self._describe_closed)

    # ------------------------------------------------------------- the models

    def model_id(self) -> str:
        model = self._current()
        return model.id if model is not None else ""

    def set_models(self, models: list[CloudModel], selected: str) -> None:
        """List `models` and select the one called `selected`. For "" that is
        the first one the app has a rating for, the recommended one that is."""
        before = self.model_id()
        blocked = self.blockSignals(True)
        try:
            self.clear()
            for model in models:
                self.addItem(model.id)
                row = self.count() - 1
                self._describe_row(row, model)
                if model.kind == OTHER:
                    self.model().item(row).setEnabled(False)
            wanted = selected or next(
                (model.id for model in models if model.kind != OTHER and model.stars), ""
            )
            self.setCurrentIndex(self.findText(wanted) if wanted else -1)
        finally:
            self.blockSignals(blocked)
        if self.model_id() != before:
            self.currentIndexChanged.emit(self.currentIndex())
        self._describe_closed()  # the same model may have another rating now
        self.update()
        self._refresh_popup()

    def renew_models(self, models: list[CloudModel]) -> None:
        """What is said about the listed models has changed, not which they are:
        each stays in its place until the next `set_models`."""
        by_id = {model.id: model for model in models}
        for row in range(self.count()):
            model = by_id.get(self.itemText(row))
            if model is not None:
                self._describe_row(row, model)
        self._describe_closed()
        self.update()

    def _describe_row(self, row: int, model: CloudModel) -> None:
        self.setItemData(row, model, _MODEL_ROLE)
        spoken = f"{model.id}, {_spoken(model)}".removesuffix(", ")
        self.setItemData(row, spoken, Qt.ItemDataRole.AccessibleTextRole)

    def _describe_closed(self, *_args) -> None:
        """Closed, the value is the bare name: what is painted beside it, and the
        note of the open list, go into the description."""
        model = self._current()
        self.setAccessibleDescription(_spoken(model) if model is not None else "")

    def set_state_text(self, text: str) -> None:
        """Say `text` where the open list has its count; "" for the count."""
        self.state_text = text
        self._refresh_popup()

    def _current(self) -> CloudModel | None:
        return self.currentData(_MODEL_ROLE) if self.currentIndex() >= 0 else None

    # --------------------------------------------------------------- the list

    def _refresh_popup(self) -> None:
        if self._popup is not None and self._popup.isVisible():
            self._popup.arrange()
            self._show_current()

    def _show_current(self) -> None:
        view = self._popup.view
        view.setCurrentIndex(self.model().index(self.currentIndex(), 0))
        view.scrollTo(view.currentIndex())

    def showPopup(self) -> None:  # noqa: N802 (Qt naming)
        if self._popup is None:
            self._popup = _Popup(self)
        self.opened.emit()
        self._popup.arrange()
        self._popup.show()
        self._show_current()
        self._popup.view.setFocus(Qt.FocusReason.PopupFocusReason)

    def hidePopup(self) -> None:  # noqa: N802 (Qt naming)
        if self._popup is not None:
            self._popup.hide()
        super().hidePopup()

    # ------------------------------------------------------- the closed state

    def paintEvent(self, _event) -> None:  # noqa: N802 (Qt naming)
        painter = QStylePainter(self)
        option = QStyleOptionComboBox()
        self.initStyleOption(option)
        option.currentText = ""
        painter.drawComplexControl(QStyle.ComplexControl.CC_ComboBox, option)
        area = self.style().subControlRect(
            QStyle.ComplexControl.CC_ComboBox,
            option,
            QStyle.SubControl.SC_ComboBoxEditField,
            self,
        )
        model = self._current()
        text, right = self.placeholderText(), area.right()
        color = self.palette().color(QPalette.ColorRole.PlaceholderText)
        if model is not None:
            text, color = model.id, QColor(theme.tokens()["text"])
            right = self._paint_rating(painter, area, model) - _GAP
        if not self.isEnabled():
            color = QColor(theme.tokens()["disabled"])
        painter.setPen(color)
        room = right - area.left()
        shown = painter.fontMetrics().elidedText(text, Qt.TextElideMode.ElideMiddle, room)
        painter.drawText(QRect(area.left(), area.top(), room, area.height()), _LEFT, shown)

    @staticmethod
    def _paint_rating(painter: QPainter, area: QRect, model: CloudModel) -> int:
        """Badge, cost and stars from the right, without those the name leaves
        no room for; returns where they begin."""
        metrics = painter.fontMetrics()
        parts = []
        if model.recommended:
            parts.append((_paint_badge, _badge_width(metrics), ()))
        if model.cost:
            parts.append((_paint_cost, _marks_width(metrics, _DOLLAR), (model,)))
        if model.kind != OTHER:
            width = _marks_width(metrics, _STAR) if model.stars else (
                metrics.horizontalAdvance("not rated")
            )
            parts.append((_paint_stars, width, (model,)))
        room = area.width() - _GAP - metrics.horizontalAdvance(model.id)
        while parts and sum(width + _GAP // 2 for _paint, width, _args in parts) > room:
            del parts[0]  # the badge first: the open list has it as well
        right = area.right() + _GAP // 2
        for paint, _width, args in parts:
            right = paint(painter, right - _GAP // 2, area, *args)
        return right
