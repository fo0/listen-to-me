"""Animated microphone icon for the floating overlay (issue #10, #573).

The widget keeps the time and says what is going on; what that looks like is up
to the painter of the chosen style (`icon_look_*.py`), which reads the shared
animation state (`icon_anim.py`).

The widget does NOT capture the microphone itself. Drive it from outside:

    widget.set_recording(True)         # when recording starts
    widget.set_levels(low, mid, high)  # periodically, each 0.0-1.0
    widget.set_recording(False)        # when recording stops -> back to idle

While recording without fresh external levels it falls back to a gentle
simulation so it stays lively even if the level source drops out. set_levels
is a Qt slot, so a worker thread can drive it through a queued
Signal(float, float, float) connection instead of calling it directly.
"""

from __future__ import annotations

from PySide6.QtCore import QSize, Qt, QTimer, Slot
from PySide6.QtGui import QPainter
from PySide6.QtWidgets import QWidget

from .icon_anim import IconAnimation, clamp01
from .icon_look_classic import ClassicLook
from .icon_look_fancy import FancyLook
from .icon_look_modern import ModernLook
from .icon_look_standard import StandardLook
from .icon_styles import DEFAULT_ICON_STYLE, icon_style

_TICK_MS_RECORDING = 16  # ~60 fps while the icon follows the live levels
_TICK_MS_IDLE = 33  # ~30 fps is plenty for the slow idle shimmer

# One painter per entry of `icon_styles.ICON_STYLES` (the self-test compares).
LOOKS = {
    "standard": StandardLook,
    "classic": ClassicLook,
    "modern": ModernLook,
    "fancy": FancyLook,
}


class VoiceMicWidget(QWidget):
    """Animated microphone/equalizer icon. See the module doc for integration."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)

        self.anim = IconAnimation()
        self.icon_style = DEFAULT_ICON_STYLE
        self._look = LOOKS[DEFAULT_ICON_STYLE]()
        # Opacity the whole icon is painted at (1.0 = solid). The floating icon
        # fades itself while idle when `overlay.fade_when_idle` is on.
        self._opacity = 1.0

        self._timer = QTimer(self)
        self._timer.timeout.connect(self._on_tick)

    def sizeHint(self) -> QSize:
        return QSize(160, 160)

    # ------------------------------------------------------------ public API

    def set_icon_style(self, style: str) -> None:
        """Draw the icon in `style`, a value of `icon_styles.ICON_STYLES`, from
        the next frame on. The state, the levels and a running download stay."""
        style = icon_style(style)
        if style != self.icon_style:
            self.icon_style = style
            # Only the painter in use exists: the others hold no layers and
            # compute nothing.
            self._look = LOOKS[style]()
            self.update()

    def set_recording(self, active: bool) -> None:
        """True when recording starts, False to return to the idle shimmer.
        While recording the mic glyph is tinted red (unless transcribing)."""
        self.anim.recording = active
        if self._timer.isActive():
            self._timer.start(_TICK_MS_RECORDING if active else _TICK_MS_IDLE)

    def set_opacity(self, value: float) -> None:
        """Paint the whole icon at `value` (0.0-1.0). Painted, not a window
        attribute: the floating icon's window flags are what its watchdog
        guards, and this must not touch them."""
        value = clamp01(value)
        if value != self._opacity:
            self._opacity = value
            self.update()

    def set_processing(self, active: bool) -> None:
        """Tint the mic glyph in the processing color while transcribing."""
        self.anim.processing = active

    def set_progress(self, fraction: float | None, active: bool = True) -> None:
        """Show a running download on the icon (#110).

        `fraction` 0.0-1.0 draws how far it is and puts the percentage where
        the mic glyph normally sits — at 64 px a number is the only thing that
        actually reads. `None` while `active` means the total size is unknown,
        which draws a rotating sweep and no number: a percentage nobody can
        compute must not be invented. `active=False` ends the display and the
        icon goes back to its state animation.
        """
        self.anim.set_progress(fraction, active)
        self.update()

    @Slot(float, float, float)
    def set_levels(self, low: float, mid: float, high: float) -> None:
        """Feed the current band energy, 0.0-1.0 per frequency band.
        Being a slot, it can be connected to a Signal(float, float, float)."""
        self.set_levels_full(low, mid, high, (low + mid + high) / 3.0)

    def set_levels_full(self, low: float, mid: float, high: float, volume: float) -> None:
        self.anim.set_levels(low, mid, high, volume)

    # ------------------------------------------------------ internal animation

    def showEvent(self, event) -> None:
        super().showEvent(event)
        self._timer.start(_TICK_MS_RECORDING if self.anim.recording else _TICK_MS_IDLE)

    def hideEvent(self, event) -> None:
        super().hideEvent(event)
        self._timer.stop()

    def _on_tick(self) -> None:
        self.anim.tick()
        self.update()

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        try:
            self._look.paint(painter, self.width(), self.height(), self.anim, self._opacity)
        finally:
            # A painter that is still open when its device goes takes the whole
            # process down, so not even an error in a style may leave one.
            painter.end()
