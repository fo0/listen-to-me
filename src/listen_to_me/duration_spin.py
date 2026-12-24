"""The number field for a length of time: keeps seconds, reads "1 min 30 s"."""

from __future__ import annotations

import re

from PySide6.QtCore import QSize
from PySide6.QtGui import QValidator
from PySide6.QtWidgets import QSpinBox, QWidget

from .choices import duration_label

_PART = re.compile(r"\s*(\d+(?:[.,]\d+)?)\s*([a-z]*)")
_CLOCK = re.compile(r"(?:(\d+):)?(\d+):([0-5]?\d)")
_UNITS = {
    **dict.fromkeys(("h", "hr", "hrs", "hour", "hours"), 3600),
    **dict.fromkeys(("m", "min", "mins", "minute", "minutes"), 60),
    **dict.fromkeys(("s", "sec", "secs", "second", "seconds"), 1),
}
# From here on the arrows move by whole minutes, below by ten seconds.
_MINUTE_STEPS_FROM = 120


def parse_duration(text: str, *, minutes: bool) -> float | None:
    """The seconds in "90 s", "1 min 30 s", "1:30", "1 h" or "1,5 min", None
    for anything else. A number without a unit counts as `minutes` or seconds —
    after another part ("1 min 30") as the next smaller unit."""
    text = text.strip().lower()
    clock = _CLOCK.fullmatch(text)
    if clock:
        hours, mins, secs = (float(part or 0) for part in clock.groups())
        return hours * 3600 + mins * 60 + secs
    total, at, unit = 0.0, 0, None
    while at < len(text):
        part = _PART.match(text, at)
        if part is None:
            return None
        number, name = part.groups()
        if name:
            unit = _UNITS.get(name)
        elif unit is None:
            unit = 60 if minutes else 1
        else:
            unit = 60 if unit == 3600 else 1
        if unit is None:
            return None
        total += float(number.replace(",", ".")) * unit
        at = part.end()
    return total if text else None


class DurationSpinBox(QSpinBox):
    """`value()` is in seconds; what the user types may name its units.

    Every text counts at once, so a shortcut that saves mid-word never stores
    something else than the field will show: too much or too little is the
    nearest limit, nonsense the value from before the typing."""

    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        # The value when the typing began, None while nobody types: what a bare
        # number means must not change with the digits already entered.
        self._before: int | None = None
        # textEdited arrives before the textChanged that makes Qt read the text.
        self.lineEdit().textEdited.connect(self._begin_typing)
        self.editingFinished.connect(self._end_typing)

    def _begin_typing(self) -> None:
        if self._before is None:
            self._before = self.value()

    def _end_typing(self) -> None:
        self._before = None

    def textFromValue(self, value: int) -> str:  # noqa: N802 (Qt naming)
        return duration_label(value)

    def valueFromText(self, text: str) -> int:  # noqa: N802 (Qt naming)
        before = self.value() if self._before is None else self._before
        seconds = parse_duration(text, minutes=before >= 60)
        if seconds is None:
            return before
        if seconds > self.maximum():
            # "300" cannot be minutes any more: seconds, as the field once took
            # them. Units in the text leave nothing to reread.
            seconds = parse_duration(text, minutes=False)
        return round(min(max(seconds, self.minimum()), self.maximum()))

    def validate(self, text: str, pos: int) -> tuple:
        return QValidator.State.Acceptable, text, pos

    def stepBy(self, steps: int) -> None:  # noqa: N802 (Qt naming)
        value = self.value()
        for _ in range(abs(steps)):
            if steps > 0:
                size = 60 if value >= _MINUTE_STEPS_FROM else 10
                value = (value // size + 1) * size
            else:
                size = 60 if value > _MINUTE_STEPS_FROM else 10
                value = (-(-value // size) - 1) * size
        self._end_typing()
        self.setValue(value)  # keeps to the range
        self.selectAll()

    def _roomy(self, hint: QSize) -> QSize:
        """Qt measures the texts of both limits only — "10 s" and "1 h"."""
        metrics = self.fontMetrics()
        measured, needed = (
            max(metrics.horizontalAdvance(duration_label(value)) for value in values)
            for values in ((self.minimum(), self.maximum()), (59 * 60 + 50,))
        )
        return QSize(hint.width() + max(0, needed - measured), hint.height())

    def sizeHint(self) -> QSize:  # noqa: N802 (Qt naming)
        return self._roomy(super().sizeHint())

    def minimumSizeHint(self) -> QSize:  # noqa: N802 (Qt naming)
        return self._roomy(super().minimumSizeHint())
