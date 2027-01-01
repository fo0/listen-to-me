"""Sections that open on demand: a quiet header row that folds the options
below it away, and the helpers that let "Find a setting" reach into them."""

from __future__ import annotations

import math

from PySide6.QtCore import QPointF, QRect, QSize, Qt, Signal
from PySide6.QtGui import QColor, QFont, QFontMetricsF, QKeyEvent, QPainter, QPen
from PySide6.QtWidgets import (
    QAbstractButton,
    QSizePolicy,
    QStyle,
    QStyleOptionToolButton,
    QStylePainter,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from . import theme

# The chevron takes the place of a check box's indicator (border, width and
# spacing in theme.py), so the title starts where a card's option labels do.
_CHEVRON_X = 1
_CHEVRON_WIDTH = 17
_TITLE_X = _CHEVRON_X + _CHEVRON_WIDTH + 8
_SUMMARY_GAP = 10
_RIGHT_PADDING = 8
_VERTICAL_PADDING = 5
_MIN_TITLE_CHARS = 10


def _advance(font: QFont, text: str) -> int:
    """Whole pixels `text` needs: the rounded-down width of QFontMetrics makes
    `elidedText` cut a title that fits."""
    return math.ceil(QFontMetricsF(font).horizontalAdvance(text))


def _elided(font: QFont, text: str, width: int) -> str:
    return QFontMetricsF(font).elidedText(text, Qt.TextElideMode.ElideRight, width)


def paint_chevron(
    painter: QPainter, at: QPointF, color: QColor, *, opened: bool,
    size: float = 4.0, width: float = 1.7,
) -> None:
    """The mark of something that opens in place, centred on `at`: it points to
    the right while closed and down while open. `size` is half its length."""
    x, y, long, short = at.x(), at.y(), size, size / 2
    if opened:
        points = [(x - long, y - short), (x, y + short), (x + long, y - short)]
    else:
        points = [(x - short, y - long), (x + short, y), (x - short, y + long)]
    painter.save()
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    painter.setPen(
        QPen(color, width, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap,
             Qt.PenJoinStyle.RoundJoin)
    )
    painter.drawPolyline([QPointF(*point) for point in points])
    painter.restore()


def click_on_enter(button: QAbstractButton, event: QKeyEvent) -> bool:
    """Press `button` with Enter, which a button ignores and which would then
    press the dialog's default one — Save, in the settings window. False for any
    other key."""
    if event.key() not in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
        return False
    event.accept()
    if not event.isAutoRepeat():
        button.click()
    return True


class Expandable:
    """Mixin for a widget with a part that can be folded away.

    A widget that builds its own header names the part it hides `content`, like
    `Collapsible` does: that is how `shown_when_open` tells an option folded
    away from one that is hidden for a reason of its own."""

    def is_expanded(self) -> bool:
        raise NotImplementedError

    def set_expanded(self, on: bool) -> None:
        raise NotImplementedError


class _Header(QToolButton):
    """The row that opens and closes a section: chevron, title, summary.

    Painted here rather than built from labels: one control for mouse, keyboard
    and screen reader, sharp at any display scale, and the colours are read on
    every paint, so a light/dark switch needs no registration."""

    def __init__(self, title: str, parent: QWidget):
        super().__init__(parent)
        self._title = title
        self._summary = ""
        self._expanded = False
        self.setProperty("role", "collapse")
        self.setText(title.replace("&", "&&"))  # no mnemonic: the title is plain text
        self.setAccessibleName(title)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)

    def show_state(self, expanded: bool, summary: str) -> None:
        self._expanded, self._summary = expanded, summary
        state = "Expanded" if expanded else "Collapsed"
        self.setAccessibleDescription(f"{state}, {summary}" if summary else state)
        self._sync_tooltip()
        self.update()

    def _title_font(self) -> QFont:
        font = QFont(self.font())
        font.setWeight(QFont.Weight.DemiBold)
        return font

    def _text_rects(self) -> tuple[QRect, QRect]:
        """Where the title and the summary go; the title has the first claim."""
        room = max(0, self.width() - _TITLE_X - _RIGHT_PADDING)
        wanted = _advance(self._title_font(), self._title)
        title = QRect(_TITLE_X, 0, min(wanted, room), self.height())
        left = title.right() + 1 + _SUMMARY_GAP
        return title, QRect(left, 0, max(0, _TITLE_X + room - left), self.height())

    def _shown_texts(self) -> tuple[str, str]:
        """Title and summary as painted, cut to the room they have."""
        title, summary = self._text_rects()
        return (
            _elided(self._title_font(), self._title, title.width()),
            "" if self._expanded else _elided(self.font(), self._summary, summary.width()),
        )

    def _sync_tooltip(self) -> None:
        """The full summary, only where the row had to cut it off."""
        cut = not self._expanded and self._shown_texts()[1] != self._summary
        self.setToolTip(self._summary if cut else "")

    def sizeHint(self) -> QSize:  # noqa: N802 (Qt naming)
        self.ensurePolished()
        font = self._title_font()
        text = math.ceil(QFontMetricsF(font).height())
        return QSize(
            _TITLE_X + _advance(font, self._title) + _RIGHT_PADDING,
            max(text, _CHEVRON_WIDTH) + 2 * _VERTICAL_PADDING,
        )

    def minimumSizeHint(self) -> QSize:  # noqa: N802 (Qt naming)
        # Never the summary, and not all of a long title: a page does not
        # scroll sideways, so what a row insists on is cut off the cards.
        hint = self.sizeHint()
        least = _TITLE_X + _MIN_TITLE_CHARS * self.fontMetrics().averageCharWidth()
        return QSize(min(hint.width(), least + _RIGHT_PADDING), hint.height())

    def resizeEvent(self, event) -> None:  # noqa: N802 (Qt naming)
        super().resizeEvent(event)
        self._sync_tooltip()

    def keyPressEvent(self, event: QKeyEvent) -> None:  # noqa: N802 (Qt naming)
        if not click_on_enter(self, event):
            super().keyPressEvent(event)

    def paintEvent(self, _event) -> None:  # noqa: N802 (Qt naming)
        painter = QStylePainter(self)
        option = QStyleOptionToolButton()
        self.initStyleOption(option)
        option.text = ""  # the style draws the hover surface and the focus ring only
        painter.drawComplexControl(QStyle.ComplexControl.CC_ToolButton, option)

        colors = theme.tokens()
        enabled = self.isEnabled()
        text = QColor(colors["text" if enabled else "disabled"])
        muted = QColor(colors["muted" if enabled else "disabled"])
        at = QPointF(_CHEVRON_X + _CHEVRON_WIDTH / 2, self.height() / 2)
        paint_chevron(painter, at, muted, opened=self._expanded)

        align = Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter
        align |= Qt.TextFlag.TextSingleLine | Qt.TextFlag.TextDontClip
        fonts = (self._title_font(), self.font())
        for shown, rect, font, color in zip(
            self._shown_texts(), self._text_rects(), fonts, (text, muted)
        ):
            painter.setFont(font)
            painter.setPen(color)
            painter.drawText(rect, align, shown)


class Collapsible(QWidget, Expandable):
    """A titled section that opens on demand.

    `content` comes without a layout; the caller installs one (zero margins put
    its options on the header's left edge)."""

    toggled = Signal(bool)

    def __init__(self, title: str, *, expanded: bool = False, parent: QWidget | None = None):
        super().__init__(parent)
        self._title = title
        self._summary = ""
        self._expanded = bool(expanded)
        self.header = _Header(title, self)
        self.content = QWidget(self)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(6)
        layout.addWidget(self.header)
        layout.addWidget(self.content)
        self.content.setVisible(self._expanded)
        self.header.show_state(self._expanded, self._summary)
        self.header.clicked.connect(self._toggle)

    def title(self) -> str:
        return self._title

    def set_summary(self, text: str) -> None:
        """Short muted text right of the title, shown while folded."""
        self._summary = " ".join(str(text or "").split())
        self.header.show_state(self._expanded, self._summary)

    def is_expanded(self) -> bool:
        return self._expanded

    def set_expanded(self, on: bool) -> None:
        on = bool(on)
        if on == self._expanded:
            return
        if not on:
            # Before hiding: Qt would pass the focus on to whatever comes next.
            # The window's focus widget, which it keeps while it is inactive.
            focus = self.window().focusWidget()
            if focus is not None and self.content.isAncestorOf(focus):
                self.header.setFocus(Qt.FocusReason.OtherFocusReason)
        self._expanded = on
        self.content.setVisible(on)
        self.header.show_state(on, self._summary)
        self.toggled.emit(on)

    def _toggle(self) -> None:
        self.set_expanded(not self._expanded)


def reveal(widget: QWidget) -> None:
    """Open every folded Expandable around `widget`, outermost first."""
    around = []
    parent = widget.parentWidget()
    while parent is not None:
        if isinstance(parent, Expandable):
            around.append(parent)
        parent = parent.parentWidget()
    for section in reversed(around):
        if not section.is_expanded():
            section.set_expanded(True)


def shown_when_open(widget: QWidget, page: QWidget) -> bool:
    """Whether `widget` is on `page` once the folded sections around it are open:
    hidden only by them counts as shown, hidden by anything else does not."""
    current = widget
    while current is not None and current is not page:
        if current.isHidden() and not _folded_away(current, page):
            return False
        current = current.parentWidget()
    return True


def _folded_away(hidden: QWidget, page: QWidget) -> bool:
    """Whether `hidden` is the part a folded Expandable around it hides."""
    parent = hidden.parentWidget()
    while parent is not None and parent is not page:
        if isinstance(parent, Expandable):
            content = getattr(parent, "content", None)
            # Without a `content` to compare with, the outermost hidden part is it.
            return not parent.is_expanded() and (content is None or content is hidden)
        if parent.isHidden():
            return False
        parent = parent.parentWidget()
    return False
