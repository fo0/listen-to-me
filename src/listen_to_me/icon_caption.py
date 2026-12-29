"""What an icon with text in it has to say at this moment: plain text, no Qt.

`Caption` keeps what the app told the icon, `wanted` picks from it. How the
words get in, move and fit is up to `icon_words.py`.
"""

from __future__ import annotations

import unicodedata
from dataclasses import dataclass

from .history import preview_text
from .icon_anim import PROCESSING, PROGRESS, RECORDING, IconAnimation, progress_label

HINT = "hint"  # at rest: how a take is started
LIVE = "live"  # what was understood so far
WORK = "work"  # transcribing, and nothing was understood before
DONE = "done"  # the finished transcript
LOAD = "load"  # something is downloaded

TRANSCRIBING = "Transcribing…"  # the word of `tray.transcribing_label`
_CLICK = "Click to record"
_PAUSED = "Hotkey paused"
_DOWNLOADING = "Downloading"
_NO_TIME = "0:00"  # until the first second of a take is over
_STOPPED = "(live text stopped)"  # short enough to be read at rest

# How much of a finished transcript runs through the icon, per line or card, for
# about half a minute at most: long words, as in German, leave the lines of a
# card half empty. It says that something was understood; the whole text went to
# the cursor.
_LINE_CHARS = 160
_CARD_CHARS = 180
_LIVE_CHARS = 240  # more than any icon shows: the rest is long out of sight


@dataclass(frozen=True)
class Words:
    """What is to be read. `title` is the bold line above `text` on a card that
    rests or loads; the line shows it in front, and only for a download."""

    kind: str
    text: str
    title: str = ""


def _one_line(text: str) -> str:
    return " ".join(text.split())


def _tail(text: str) -> str:
    """The end of `text`, from the start of a word."""
    if len(text) <= _LIVE_CHARS:
        return text
    tail = text[-_LIVE_CHARS:]
    cut, _blank, rest = tail.partition(" ")
    # Japanese has blanks only here and there: not everything before one is a word.
    return rest if rest and len(cut) < _LIVE_CHARS // 4 else tail


def _opening(text: str, chars: float) -> str:
    """The beginning of `text`, as long as `chars` letters: the signs of Chinese,
    Japanese and Korean are twice as wide."""
    start = text[:round(chars)]
    wide = sum(unicodedata.east_asian_width(sign) in "FW" for sign in start)
    return preview_text(text, round(chars / (1.0 + wide / max(1, len(start)))), 1)[0]


class Caption:
    """What one icon was told. `begin_take` forgets the last take."""

    def __init__(self) -> None:
        self.tells = True  # whether the icon shows what was said, else only that it was
        self.speed = 1.0  # of text that runs, against the usual pace
        self.hotkey = ""  # as it is to be read, "" = none
        self.paused = False
        self.loads = _DOWNLOADING  # what is downloaded, in two words
        self.live = ""  # what was understood so far
        self.stopped = False  # nothing more comes of it, though the take goes on
        self.clock: str | None = None  # how long the take or its transcription runs
        self.seconds = 0.0  # how long the transcript is to be seen at least
        self._opening = ("", "")  # of the transcript, for a line and for a card

    def begin_take(self) -> None:
        self.set_live("")
        self.clock = None
        self.drop_transcript()

    def set_loading(self, label: str) -> None:
        """`label` begins with what it is, "Downloading model large-v3": there is
        no room for the name, and the tooltip has it."""
        self.loads = " ".join(label.split()[:2]) or _DOWNLOADING

    def set_live(self, text: str, stopped: bool = False) -> None:
        if self.tells:
            self.live, self.stopped = _tail(_one_line(text)), stopped
        else:
            self.live, self.stopped = "", False

    def set_transcript(self, text: str, seconds: float) -> None:
        text = _one_line(text) if self.tells else ""
        slower = min(1.0, self.speed)  # a slower one would run on and on
        self._opening = (_opening(text, slower * _LINE_CHARS), _opening(text, slower * _CARD_CHARS))
        self.seconds = max(0.0, float(seconds))

    def drop_transcript(self) -> None:
        self._opening = ("", "")

    @property
    def has_transcript(self) -> bool:
        return bool(self._opening[0])

    def wanted(self, anim: IconAnimation, card: bool) -> Words | None:
        """The words for this moment on a card or on a line. None: there is
        nothing to be read, the voice and the clock take the room."""
        if anim.mode == PROGRESS:
            return Words(LOAD, self.loads, progress_label(anim.progress))
        if anim.mode == RECORDING:
            live = f"{self.live} {_STOPPED}".strip() if self.stopped else self.live
            return Words(LIVE, live) if live else None
        # The transcript arrives a moment before the app is done transcribing.
        if self.has_transcript:
            return Words(DONE, self._opening[card])
        if anim.mode == PROCESSING:
            return Words(LIVE, self.live) if self.live else Words(WORK, TRANSCRIBING)
        if self.paused:
            return Words(HINT, _CLICK, _PAUSED) if card else Words(HINT, _PAUSED)
        return Words(HINT, self.hotkey or _CLICK, "Ready")

    def clock_text(self, anim: IconAnimation) -> str | None:
        """The clock beside the voice, or beside "Transcribing…" once the app
        counts that too."""
        wanted = self.wanted(anim, card=False)
        if wanted is None:
            return self.clock or _NO_TIME
        return self.clock if wanted.kind == WORK else None
