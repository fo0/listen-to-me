"""Plays a made-up take (`icon_style_speech.py`) on one of the icons in
Settings → Overlay → "Icon style". No microphone and no engine is used for it.

The round icon keeps recording. One with text in it goes through the whole take
as the app would show it, and then through the next one.
"""

from __future__ import annotations

import time
from collections.abc import Callable
from dataclasses import dataclass

from PySide6.QtCore import QObject, QTimer

from .icon_anim import PROCESSING, RECORDING
from .icon_shapes import ROUND
from .icon_style_speech import SENTENCE, speech, take
from .tray import format_duration
from .voice_mic_widget import VoiceMicWidget

_FEED_MS = 50  # how often the floating icon gets levels too (overlay._LEVEL_POLL_MS)
_PAUSE = 1.2  # s at rest between two takes


@dataclass(frozen=True)
class Shown:
    """What the settings on the page let an icon show of a take."""

    live: bool = False  # the words while they are spoken
    transcript: bool = True  # the finished text …
    seconds: float = 6.0  # … and for how long


class TakePreview(QObject):
    """`play(icon)` plays on that icon and lets the one before come to rest."""

    def __init__(self, parent: QObject):
        super().__init__(parent)
        self.icon: VoiceMicWidget | None = None  # the one that plays
        self.shown: Callable[[], Shown] = Shown  # asked while a take runs
        self._began = 0.0
        self._finished = False  # the finished text of this take was handed over
        self._feed = QTimer(self)
        self._feed.setInterval(_FEED_MS)
        self._feed.timeout.connect(self._go_on)

    def play(self, icon: VoiceMicWidget | None) -> None:
        if icon is self.icon:
            return
        if self.icon is not None:
            self.icon.set_recording(False)
            self.icon.set_processing(False)
            self.icon.set_transcript("", 0)
        self.icon = icon
        if icon is None:
            self._feed.stop()
            return
        self._began, self._finished = time.monotonic(), False
        self._go_on()
        self._feed.start()

    def _go_on(self) -> None:
        icon, seconds = self.icon, time.monotonic() - self._began
        if icon is None:
            return
        icon.set_levels(*speech(seconds))
        if icon.icon_shape == ROUND:
            icon.set_recording(True)
            return
        mode, words = take(seconds)
        icon.set_recording(mode == RECORDING)
        if mode == RECORDING:
            icon.set_clock(format_duration(seconds))
            if self.shown().live:
                icon.set_live_text(words)
        elif mode == PROCESSING:
            icon.set_clock(None)
            icon.set_processing(True)
        elif seconds > 0:
            self._finish(icon, seconds)

    def _finish(self, icon: VoiceMicWidget, seconds: float) -> None:
        """The transcript stays as long as the icon needs to show it, and only
        then the next take begins."""
        if not self._finished:
            self._finished = True
            shown = self.shown()
            if shown.transcript:
                icon.set_transcript(SENTENCE, shown.seconds)
            icon.set_processing(False)
        elif not icon.shows_transcript:
            self._finished = False
            self._began += seconds + _PAUSE
