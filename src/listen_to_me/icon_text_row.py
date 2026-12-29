"""Settings → Overlay → "Icon text": whether a wide icon shows the transcript
itself, and how fast the text runs there. Below the shapes of `icon_shape_row.py`:
the round icon has no text, and nothing to set here."""

from __future__ import annotations

from PySide6.QtCore import QEvent, Qt, Signal
from PySide6.QtWidgets import QCheckBox, QFormLayout, QHBoxLayout, QLabel, QSlider, QWidget

from .icon_shape_row import IconShapeRow
from .icon_shapes import ROUND
from .icon_text import FASTEST, SLOWEST, icon_text
from .option_tile import KeyFocus
from .qtutil import pin_width
from .settings_search import SEARCH_TERMS

_STEP = 25  # percent
_PAGE = 4  # steps
_TOOLTIP = (
    "The live text and the finished one, in the icon itself. Only with One line and "
    "Two lines. Off, the icon has just its animation and the bubble below shows the text."
)
_SPEED_TOOLTIP = "How fast the text runs through the icon."


def _times(percent: int) -> str:
    return f"{percent / 100:g}×"


class IconTextRow(QWidget):
    """The row; `values()` is what it is set to, `add_to_form` puts it in place."""

    changed = Signal()
    looked_at = Signal()  # `in_use` may have changed

    def __init__(self, ocfg, shape_row: IconShapeRow):
        """`ocfg` is the `overlay` section as stored; the row is in use with the
        wide shapes of `shape_row` only."""
        super().__init__()
        self._shape_row = shape_row
        self._pointed = False
        self._focus = KeyFocus()
        self._label: QLabel | None = None
        self.setAccessibleName("Icon text")
        self.setProperty(SEARCH_TERMS, "speed slow fast animation transcript live")
        tells, speed = icon_text(ocfg)

        self.box = QCheckBox("Show the transcript")
        self.box.setChecked(tells)
        self.box.setToolTip(_TOOLTIP)
        self.box.setAccessibleName("Show the transcript in the floating icon")
        self.slider = QSlider(Qt.Orientation.Horizontal)
        self.slider.setRange(SLOWEST, FASTEST)
        self.slider.setSingleStep(_STEP)
        self.slider.setPageStep(_PAGE * _STEP)
        self.slider.setValue(speed)
        self.slider.setToolTip(_SPEED_TOOLTIP)
        self.slider.setAccessibleName("Speed of the text in the floating icon, in percent")
        name = QLabel("Speed:")
        name.setBuddy(self.slider)
        self.number = QLabel(_times(speed))
        # Room for the widest one, so the slider does not move with its value.
        pin_width(self.number, *map(_times, range(SLOWEST, FASTEST + 1, _STEP)))
        self._speed_parts = (name, self.slider, self.number)

        row = QHBoxLayout(self)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(8)
        row.addWidget(self.box)
        row.addSpacing(8)
        for part in self._speed_parts:
            row.addWidget(part, int(part is self.slider))

        for part in (self.box, self.slider):
            part.installEventFilter(self)
        self.box.toggled.connect(self._switched)
        self.slider.valueChanged.connect(self._slid)
        self.slider.sliderReleased.connect(self.looked_at)
        shape_row.changed.connect(self._enable)
        self._enable()

    def add_to_form(self, form: QFormLayout) -> None:
        self._label = QLabel("Icon text:")
        self._label.setBuddy(self)
        form.addRow(self._label, self)
        self._enable()

    def values(self) -> dict:
        """The two values for the `overlay` section of the config."""
        return {"icon_transcript": self.box.isChecked(), "icon_text_speed": self.slider.value()}

    @property
    def in_use(self) -> bool:
        """Whether it has an effect and the pointer or the keyboard is on it. A
        drag may leave it: it goes on for as long as the button is held."""
        used = self._pointed or self._focus.on or self.slider.isSliderDown()
        return used and self.isEnabled() and self.isVisible()

    def _enable(self) -> None:
        wide = self._shape_row.value() != ROUND
        self.setEnabled(wide)
        if self._label is not None:
            self._label.setEnabled(wide)
        for part in self._speed_parts:
            part.setEnabled(self.box.isChecked())

    def _switched(self, _on: bool) -> None:
        self._enable()
        self.changed.emit()

    def _slid(self, percent: int) -> None:
        step = round(percent / _STEP) * _STEP
        if step != percent:  # the mouse drags it anywhere
            self.slider.setValue(step)
            return
        self.number.setText(_times(percent))
        self.changed.emit()

    # ---------------------------------------------------------- pointer and focus

    def _look(self, pointed: bool) -> None:
        self._pointed = pointed
        self.looked_at.emit()

    def enterEvent(self, event) -> None:  # noqa: N802 (Qt naming)
        super().enterEvent(event)
        self._look(True)

    def leaveEvent(self, event) -> None:  # noqa: N802 (Qt naming)
        super().leaveEvent(event)
        self._look(False)

    def hideEvent(self, event) -> None:  # noqa: N802 (Qt naming)
        # A page that goes away tells the pointer nothing.
        super().hideEvent(event)
        self._look(False)

    def eventFilter(self, part, event) -> bool:  # noqa: N802 (Qt naming)
        kind, before = event.type(), self._focus.on
        if kind == QEvent.Type.FocusIn:
            self._focus.came(event.reason())
        elif kind == QEvent.Type.FocusOut:
            self._focus.went()
        elif kind == QEvent.Type.KeyPress:
            self._focus.pressed()
        if self._focus.on != before:
            self.looked_at.emit()
        return super().eventFilter(part, event)
