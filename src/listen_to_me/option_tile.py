"""A row of options that are drawn, one of them chosen: the shape and the style
of the floating icon in Settings → Overlay.

To the arrow keys and to a screen reader the options are radio buttons. A row
makes its `OptionTile`s, hands them to `_take`, and places them itself.
"""

from __future__ import annotations

from PySide6.QtCore import QEvent, QPoint, QRectF, Qt, Signal
from PySide6.QtGui import QColor, QPainter, QPen
from PySide6.QtWidgets import QAbstractButton, QToolTip, QWidget

from .theme import ACCENT, tokens

_RING = 4  # px the keyboard outline and the space inside it take
# The focus comes and goes with the window or a menu: neither is the user's move.
_NOT_MOVED = (Qt.FocusReason.ActiveWindowFocusReason, Qt.FocusReason.PopupFocusReason)


class KeyFocus:
    """Whether the keyboard brought the focus. A click leaves it behind too, and
    what a preview shows then must come to rest when the pointer goes."""

    def __init__(self) -> None:
        self.on = self._by_key = False

    def came(self, reason: Qt.FocusReason) -> None:
        if reason not in _NOT_MOVED:
            self._by_key = reason != Qt.FocusReason.MouseFocusReason
        self.on = self._by_key

    def went(self) -> None:
        self.on = False

    def pressed(self) -> None:
        """A key arrived: from here on it is the keyboard's, clicked or not."""
        self.on = self._by_key = True


class OptionTile(QAbstractButton):
    """One option. Checkable and exclusive, which is what makes it a radio button."""

    RADIUS = 10

    def __init__(self, value: str, name: str, tooltip: str, row: "OptionRow"):
        super().__init__(row)
        self.value = value
        self._row = row
        self.pointed = False
        self._focus = KeyFocus()
        self.setText(name)
        self.setToolTip(tooltip)
        self.setCheckable(True)
        self.setAutoExclusive(True)
        self.setFocusPolicy(Qt.FocusPolicy.ClickFocus)
        self.setCursor(Qt.CursorShape.PointingHandCursor)

    @property
    def keyed(self) -> bool:
        """Whether it has the focus, by the keyboard."""
        return self._focus.on

    def paint_option(self, painter: QPainter, colors: dict) -> None:
        """Draw what the option is, on top of its frame."""
        raise NotImplementedError

    def event(self, event) -> bool:
        if event.type() == QEvent.Type.ToolTip:
            # Below the tiles: at the pointer it would lie on what is to be
            # looked at. Qt adds the height of the pointer, which is 16 pixels
            # of the screen or more.
            pointer = int(16 / self.devicePixelRatioF())
            below = QPoint(0, self._row.height() - self.y() - pointer)
            QToolTip.showText(self.mapToGlobal(below), self.toolTip(), self)
            return True
        return super().event(event)

    def changeEvent(self, event) -> None:  # noqa: N802 (Qt naming)
        super().changeEvent(event)
        if event.type() == QEvent.Type.FontChange:
            self._row.arrange()

    def enterEvent(self, event) -> None:  # noqa: N802 (Qt naming)
        super().enterEvent(event)
        self.pointed = True
        self._row.looked_at(self)

    def leaveEvent(self, event) -> None:  # noqa: N802 (Qt naming)
        super().leaveEvent(event)
        self.pointed = False
        self._row.looked_at()

    def focusInEvent(self, event) -> None:  # noqa: N802 (Qt naming)
        super().focusInEvent(event)
        self._focus.came(event.reason())
        self._row.looked_at(self if self.keyed else None)

    def focusOutEvent(self, event) -> None:  # noqa: N802 (Qt naming)
        super().focusOutEvent(event)
        self._focus.went()
        self._row.looked_at()

    def paintEvent(self, _event) -> None:  # noqa: N802 (Qt naming)
        colors = tokens()  # on every paint, so a light/dark switch needs no code
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        rect, radius = QRectF(self.rect()), float(self.RADIUS)
        if self.keyed:
            # Inside the tile: outside it, the edges of the row would cut it off.
            self._frame(p, rect, radius, 2, colors["accent_text"])
            rect.adjust(_RING, _RING, -_RING, -_RING)
            radius -= _RING
        if self.isChecked():
            self._frame(p, rect, radius, 2, ACCENT, colors["accent_soft"])
        else:
            fill = colors["hover"] if self.pointed else None
            self._frame(p, rect, radius, 1, colors["border"], fill)
        p.setPen(QColor(colors["text"]))
        self.paint_option(p, colors)

    @staticmethod
    def _frame(p, rect: QRectF, radius: float, width: int, color: str, fill=None) -> None:
        """A rounded border of `width` px that lies inside `rect`."""
        half = width / 2
        p.setPen(QPen(QColor(color), width))
        p.setBrush(QColor(fill) if fill else Qt.BrushStyle.NoBrush)
        p.drawRoundedRect(rect.adjusted(half, half, -half, -half), radius - half, radius - half)


class OptionRow(QWidget):
    """The options side by side; `value()` is the chosen one."""

    changed = Signal()  # another option was chosen

    def __init__(self) -> None:
        super().__init__()
        self.tiles: list = []
        # Focusable itself, or "Find a setting" would go to the first tile
        # instead of the chosen one, which the proxy below stands for. Before
        # the proxy: it would be given the policy instead.
        self.setFocusPolicy(Qt.FocusPolicy.ClickFocus)

    def _take(self, tiles: list, chosen: str) -> None:
        self.tiles = tiles
        for tile in tiles:
            tile.toggled.connect(self._selected)
        next(tile for tile in tiles if tile.value == chosen).setChecked(True)

    def value(self) -> str:
        return self.current().value

    def current(self) -> OptionTile:
        return next(tile for tile in self.tiles if tile.isChecked())

    def arrange(self) -> None:
        """Place the tiles: the row or its font has changed."""
        raise NotImplementedError

    def looked_at(self, _tile: OptionTile | None = None) -> None:
        """The pointer or the keyboard focus came to `_tile`. None: it left one."""
        for tile in self.tiles:
            tile.update()

    def _selected(self, on: bool) -> None:
        # Tab enters at the chosen tile only (Qt sees to that no earlier than
        # the first focus), the arrow keys do the rest.
        for tile in self.tiles:
            checked = tile.isChecked()
            tile.setFocusPolicy(
                Qt.FocusPolicy.StrongFocus if checked else Qt.FocusPolicy.ClickFocus
            )
            if checked:
                self.setFocusProxy(tile)
        if on:
            self.changed.emit()

    def hideEvent(self, event) -> None:  # noqa: N802 (Qt naming)
        # A page that goes away tells the pointer nothing.
        super().hideEvent(event)
        for tile in self.tiles:
            tile.pointed = False
        self.looked_at()
