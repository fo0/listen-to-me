"""Settings → Overlay → "Icon shape": three buttons, each with a small drawing of
the shape, above the styles that `icon_style_row.py` shows in it."""

from __future__ import annotations

from PySide6.QtCore import QPointF, QRectF, QSize, Qt
from PySide6.QtGui import QColor, QPainter, QPen
from PySide6.QtWidgets import QFormLayout, QLabel, QSizePolicy

from .icon_paint import mic_stand
from .icon_shapes import CARD, ICON_SHAPES, ROUND, icon_shape
from .option_tile import OptionRow, OptionTile
from .settings_search import SEARCH_TERMS

_TOOLTIP = (
    "One line and Two lines can show the text in the icon itself: when a recording is "
    "transcribed, and while you speak only with “Live transcript preview while "
    "recording” below."
)

_GAP = 8  # px between two buttons
_LEFT, _BETWEEN, _RIGHT = 11, 9, 13  # px beside the drawing and the name
_AROUND = 8  # px above and below the name, which makes it as high as a dropdown
_DRAWING = 30  # px the drawing has, whatever the shape: the names keep their place
_LINE = 1.4  # px of its lines, rounded to whole pixels of the screen
# Width and height of each drawing, and its lines of text: from the left, y, width.
_ROUND_SIZE = 18
_BAR, _BAR_TEXT = (30, 11), ((6, 5, 18),)
_CARD, _CARD_TEXT = (30, 17), ((6, 5, 18), (6, 10, 12))


class ShapeButton(OptionTile):
    RADIUS = 8  # of the dropdowns and buttons around it

    def sizeHint(self) -> QSize:  # noqa: N802 (Qt naming)
        fm = self.fontMetrics()
        width = _LEFT + _DRAWING + _BETWEEN + fm.horizontalAdvance(self.text()) + _RIGHT
        return QSize(width, fm.height() + 2 * _AROUND)

    def paint_option(self, painter: QPainter, colors: dict) -> None:
        name = self.rect().adjusted(_LEFT + _DRAWING + _BETWEEN, 0, 0, 0)
        painter.drawText(name, Qt.AlignmentFlag.AlignVCenter, self.text())
        ink = QColor(colors["accent_text" if self.isChecked() else "muted"])
        middle = QPointF(_LEFT + _DRAWING / 2, self.height() / 2)
        if self.value == ROUND:
            _draw_round(painter, middle, ink)
        else:
            size, text = (_CARD, _CARD_TEXT) if self.value == CARD else (_BAR, _BAR_TEXT)
            _draw_bar(painter, middle, ink, size, text)


def _draw_round(painter: QPainter, middle: QPointF, ink: QColor) -> None:
    painter.save()
    painter.translate(middle)
    painter.setPen(QPen(ink, _LINE))
    painter.setBrush(Qt.BrushStyle.NoBrush)
    radius = (_ROUND_SIZE - _LINE) / 2
    painter.drawEllipse(QPointF(0, 0), radius, radius)
    painter.setPen(QPen(ink, 1.1, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
    painter.drawPath(mic_stand(3.2, -0.1, 0.0, 4.8, 4.8, 1.6))
    painter.setPen(Qt.PenStyle.NoPen)
    painter.setBrush(ink)
    painter.drawRoundedRect(QRectF(-1.7, -5.0, 3.4, 6.4), 1.7, 1.7)
    painter.restore()


def _draw_bar(painter: QPainter, middle: QPointF, ink: QColor, size, text) -> None:
    """In whole pixels of the screen: at 125 or 150 % the straight lines would
    lie between two of them and blur."""
    to_screen = painter.deviceTransform()
    scale = to_screen.m11()
    line = max(1, round(_LINE * scale))
    width, height = (round(side * scale) for side in size)
    corner = to_screen.map(middle) - QPointF(width / 2, height / 2)
    painter.save()
    painter.scale(1 / scale, 1 / scale)
    painter.translate(
        round(corner.x()) - to_screen.dx(), round(corner.y()) - to_screen.dy()
    )
    painter.setPen(QPen(ink, line))
    painter.setBrush(Qt.BrushStyle.NoBrush)
    radius = 4 * scale
    painter.drawRoundedRect(
        QRectF(line / 2, line / 2, width - line, height - line), radius, radius
    )
    for x, y, length in text:
        painter.fillRect(round(x * scale), round(y * scale), round(length * scale), line, ink)
    painter.restore()


class IconShapeRow(OptionRow):
    """The row; `value()` is the chosen shape, `add_to_form` puts it in place."""

    def __init__(self, shape):
        """`shape` is `overlay.shape` as stored."""
        super().__init__()
        self.setAccessibleName("Icon shape")
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        # The names are on the buttons, which the search does not list one by one.
        names = [name for _value, name in ICON_SHAPES]
        self.setProperty(SEARCH_TERMS, " ".join([*names, "wide", "text"]))
        self._label: QLabel | None = None
        self._take(
            [ShapeButton(value, name, _TOOLTIP, self) for value, name in ICON_SHAPES],
            icon_shape(shape),  # so a hand-edited value shows what is drawn
        )
        self.arrange()

    def add_to_form(self, form: QFormLayout) -> None:
        self._label = QLabel("Icon shape:")
        self._label.setBuddy(self)
        form.addRow(self._label, self)
        self.arrange()

    def arrange(self) -> None:
        x = 0
        for button in self.tiles:
            size = button.sizeHint()
            button.setGeometry(x, 0, size.width(), size.height())
            x += size.width() + _GAP
        self.setFixedHeight(self.sizeHint().height())
        if self._label is not None:
            # As high as the buttons, the label centres itself beside them.
            self._label.setMinimumHeight(self.height())
        self.updateGeometry()

    def sizeHint(self) -> QSize:  # noqa: N802 (Qt naming)
        last = self.tiles[-1].geometry()
        return QSize(last.right() + 1, last.height())

    def minimumSizeHint(self) -> QSize:  # noqa: N802 (Qt naming)
        return self.sizeHint()
