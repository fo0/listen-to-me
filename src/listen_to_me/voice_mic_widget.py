"""Animated microphone icon for the floating overlay (issue #10, #573, #576).

The widget keeps the time and says what is going on; what that looks like is up
to the painter of the chosen style (`icon_look_*.py`), which reads the shared
animation state (`icon_anim.py`). In a wide shape (`icon_wide_*.py`) the icon
also shows words (`icon_caption.py`); the round one is told them and has no
use for them.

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

from PySide6.QtCore import QSize, Qt, QTimer, Signal, Slot
from PySide6.QtWidgets import QWidget

from .icon_anim import IconAnimation, clamp01
from .icon_caption import Caption
from .icon_look_classic import ClassicLook
from .icon_look_fancy import FancyLook
from .icon_look_modern import ModernLook
from .icon_look_standard import StandardLook
from .icon_paint import painting
from .icon_shapes import DEFAULT_ICON_SHAPE, ROUND, icon_shape
from .icon_styles import DEFAULT_ICON_STYLE, icon_style
from .icon_wide_classic import ClassicWide
from .icon_wide_fancy import FancyWide
from .icon_wide_modern import ModernWide
from .icon_wide_standard import StandardWide

_TICK_MS_RECORDING = 16  # ~60 fps while the icon follows the live levels or words run
_TICK_MS_IDLE = 33  # ~30 fps is plenty for the slow idle shimmer

# One painter per entry of `icon_styles.ICON_STYLES` (the self-test compares).
LOOKS = {
    "standard": StandardLook,
    "classic": ClassicLook,
    "modern": ModernLook,
    "fancy": FancyLook,
}
WIDE_LOOKS = {
    "standard": StandardWide,
    "classic": ClassicWide,
    "modern": ModernWide,
    "fancy": FancyWide,
}


class VoiceMicWidget(QWidget):
    """Animated microphone/equalizer icon. See the module doc for integration."""

    # The finished transcript has been shown to its end, or is gone for another
    # reason: `shows_transcript` is False again.
    transcript_over = Signal()

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)

        self.anim = IconAnimation()
        self.caption = Caption()
        self.icon_style = DEFAULT_ICON_STYLE
        self.icon_shape = DEFAULT_ICON_SHAPE
        self._look = LOOKS[DEFAULT_ICON_STYLE]()
        # Opacity the whole icon is painted at (1.0 = solid). The floating icon
        # fades itself while idle when `overlay.fade_when_idle` is on.
        self._opacity = 1.0

        self._timer = QTimer(self)
        self._timer.timeout.connect(self._on_tick)

    def sizeHint(self) -> QSize:
        return QSize(160, 160)

    # ------------------------------------------------------------ public API

    def set_icon_style(self, stored) -> None:
        """Draw the icon in the style `stored` stands for (`overlay.style`, see
        `icon_styles.icon_style`) from the next frame on. The state, the levels
        and a running download stay."""
        style = icon_style(stored)
        if style != self.icon_style:
            self.icon_style = style
            self._change_look()

    def set_icon_shape(self, stored) -> None:
        """Draw the icon in the shape `stored` stands for (`overlay.shape`, see
        `icon_shapes.icon_shape`). Whoever owns the widget gives it the size
        that goes with it (`icon_shapes.icon_box`)."""
        shape = icon_shape(stored)
        if shape != self.icon_shape:
            self.icon_shape = shape
            if shape == ROUND:
                self.drop_transcript()
            self._change_look()

    def _change_look(self) -> None:
        # Only the painter in use exists: the others hold no layers and compute
        # nothing.
        if self.icon_shape == ROUND:
            self._look = LOOKS[self.icon_style]()
        else:
            self._look = WIDE_LOOKS[self.icon_style](self.icon_shape, self.caption, self.anim)
        self.update()

    def set_recording(self, active: bool) -> None:
        """True while a take runs. The start of one ends whatever was to be
        read of the last."""
        if active and not self.anim.recording:
            self.drop_transcript()
            self.caption.begin_take()
        self.anim.recording = active
        self._keep_pace()

    def set_opacity(self, value: float) -> None:
        """Paint the whole icon at `value` (0.0-1.0). Painted, not a window
        attribute: the floating icon's window flags are what its watchdog
        guards, and this must not touch them."""
        value = clamp01(value)
        if value != self._opacity:
            self._opacity = value
            self.update()

    def set_processing(self, active: bool) -> None:
        """True while transcribing. A file and a recording from the History have
        no take before them: what was to be read of the last one ends here."""
        if active and not self.anim.processing:
            self.drop_transcript()
        self.anim.processing = active

    def set_progress(self, fraction: float | None, active: bool = True, label: str = "") -> None:
        """Show a running download on the icon (#110).

        `fraction` 0.0-1.0 draws how far it is and puts the percentage where
        the mic glyph normally sits — at 64 px a number is the only thing that
        actually reads. `None` while `active` means the total size is unknown,
        which draws a rotating sweep and no number: a percentage nobody can
        compute must not be invented. `active=False` ends the display and the
        icon goes back to its state animation. A wide icon says what it is, by
        `label` (`App.progress`).
        """
        self.anim.set_progress(fraction, active)
        if active:
            self.caption.set_loading(label)
        self.update()

    @Slot(float, float, float)
    def set_levels(self, low: float, mid: float, high: float) -> None:
        """Feed the current band energy, 0.0-1.0 per frequency band.
        Being a slot, it can be connected to a Signal(float, float, float)."""
        self.set_levels_full(low, mid, high, (low + mid + high) / 3.0)

    def set_levels_full(self, low: float, mid: float, high: float, volume: float) -> None:
        self.anim.set_levels(low, mid, high, volume)

    # ------------------------------------------------- words of the wide shapes

    @property
    def tells_text(self) -> bool:
        """Whether the icon shows live text and transcript itself."""
        return self.icon_shape != ROUND and self.caption.tells

    def set_tells_text(self, tells: bool) -> None:
        """Whether a wide icon shows what was said. Else it has only the voice
        and the clock, and words of its own such as "Transcribing…"."""
        self.caption.tells = tells
        if not tells:
            self.caption.set_live("")
            self.drop_transcript()

    def set_text_speed(self, speed: float) -> None:
        """How fast text runs through a wide icon, against the usual pace."""
        self.caption.speed = speed

    def set_idle_words(self, hotkey: str, paused: bool = False) -> None:
        """What an icon at rest says: the hotkey as it is to be read ("" for
        none), or that it is paused."""
        self.caption.hotkey, self.caption.paused = hotkey, bool(paused)

    def set_live_text(self, text: str, stopped: bool = False) -> None:
        """All that was understood of the running take so far. It stays while
        the take is transcribed; without any the icon shows the voice and the
        clock. `stopped`: nothing more comes, which the icon says behind it for
        as long as the take runs."""
        self.caption.set_live(text, stopped)

    def set_clock(self, text: str | None) -> None:
        """How long the take runs, or its transcription, as it is to be read."""
        self.caption.clock = text

    def set_transcript(self, text: str, seconds: float) -> None:
        """Show the finished transcript for `seconds`, longer if it takes longer
        to run through. The round icon has no room for it and ignores it, like a
        hidden one and one that does not tell what was said."""
        if self.icon_shape != ROUND and self._timer.isActive():
            self.caption.set_transcript(text, seconds)

    @property
    def shows_transcript(self) -> bool:
        return self.caption.has_transcript

    def drop_transcript(self) -> None:
        """Nobody waits for the finished transcript any more."""
        if self.caption.has_transcript:
            self.caption.drop_transcript()
            self.transcript_over.emit()

    # ------------------------------------------------------ internal animation

    def showEvent(self, event) -> None:
        super().showEvent(event)
        self._timer.start(_TICK_MS_IDLE)
        self._keep_pace()

    def hideEvent(self, event) -> None:
        super().hideEvent(event)
        # The transcript stays: the floating icon is hidden and shown again when
        # its window needs a repair.
        self._timer.stop()

    def _keep_pace(self) -> None:
        """Faster while the picture moves with the voice or words run."""
        lively = self.anim.recording or (self.icon_shape != ROUND and self._look.moving)
        pace = _TICK_MS_RECORDING if lively else _TICK_MS_IDLE
        if self._timer.isActive() and self._timer.interval() != pace:
            self._timer.start(pace)

    def _on_tick(self) -> None:
        self.anim.tick()
        if self.icon_shape != ROUND:
            had_transcript = self.caption.has_transcript
            self._look.advance(self.anim)
            if had_transcript and not self.caption.has_transcript:
                self.transcript_over.emit()
        self._keep_pace()
        self.update()

    def paintEvent(self, event) -> None:
        with painting(self) as painter:
            self._look.paint(painter, self.width(), self.height(), self.anim, self._opacity)
