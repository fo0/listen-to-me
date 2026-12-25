"""Transcribe an audio or video file (Settings → History → "Transcribe a file…").

A voice memo or a recorded call is a take that only was not recorded here: once
`load` has turned the file into the samples a recorder delivers, it goes through
`App._process` like any other — kept for a retry, transcribed by the engine in
use, stored in the history. What sets it apart is `FileTake`: its text never
goes to the cursor, which is wherever the user has moved on to by then.

PyAV does the decoding, the library faster-whisper reads files with and
therefore always installed next to it; every backend gets the same samples.
"""

from __future__ import annotations

import logging
import threading
from pathlib import Path

from .audio import MAX_RECORDING_SECONDS, SAMPLE_RATE
from .choices import duration_label

log = logging.getLogger(__name__)

# What the file dialog lists first; "All files" is there for the rest, since
# the content decides what can be read, not the name.
DIALOG_FILTER = (
    "Audio and video (*.mp3 *.m4a *.aac *.wav *.flac *.ogg *.opus *.wma *.webm "
    "*.mp4 *.mkv *.mov *.avi);;All files (*)"
)
BUSY = "Finish the current recording first, then transcribe the file."
HISTORY_OFF = (
    "The transcript of a file goes to the history, which is off — switch it on in "
    "Settings → History."
)


class Unusable(ValueError):
    """Why a file cannot be transcribed, worded for the user."""


class FileTake(threading.Event):
    """The "Don't insert this transcript" flag of a take read from a file: set
    from the start, and it knows the file to name in the notification."""

    def __init__(self, path):
        super().__init__()
        self.path = Path(path)
        self.set()


def load(path):
    """The first audio track of `path` as mono float32 samples at `SAMPLE_RATE`.

    `Unusable` for a file without one or longer than any recording this app
    makes. Given up as soon as it is over that limit: a file need not say how
    long it is, and a day of audio would not fit into memory."""
    import av
    import numpy as np

    pieces, frames, broken = [], 0, 0
    with av.open(str(path)) as container:
        if not container.streams.audio:
            raise Unusable("it has no audio track")
        resampler = av.AudioResampler(format="s16", layout="mono", rate=SAMPLE_RATE)
        for packet in container.demux(container.streams.audio[0]):
            try:
                decoded = packet.decode()
            except av.error.InvalidDataError:
                broken += 1  # a tag or a damaged spot; the rest is still good
                continue
            for frame in decoded:
                frame.pts = None  # gaps in the time stamps are none in the sound
                for piece in resampler.resample(frame):
                    pieces.append(piece.to_ndarray().reshape(-1))
                    frames += pieces[-1].size
            if frames > MAX_RECORDING_SECONDS * SAMPLE_RATE:
                raise Unusable(f"it is longer than {duration_label(MAX_RECORDING_SECONDS)}")
        if frames:
            pieces += [piece.to_ndarray().reshape(-1) for piece in resampler.resample(None)]
    if broken:
        log.warning("%d damaged packets skipped in the audio file", broken)
    if not frames:
        raise Unusable("its audio track is empty or damaged")
    samples = np.concatenate(pieces)[: MAX_RECORDING_SECONDS * SAMPLE_RATE]
    return samples.astype(np.float32) / 32768.0


def load_error_message(path, exc: BaseException) -> str:
    """Why `load` failed. PyAV's own errors are no sentence for a user ("[Errno
    1094995529] Invalid data found when processing input"); the log has them."""
    name = Path(path).name
    if isinstance(exc, Unusable):
        return f"“{name}” was not transcribed — {exc}."
    if isinstance(exc, (FileNotFoundError, PermissionError)):
        return f"“{name}” was not transcribed — the file could not be opened."
    return f"“{name}” was not transcribed — it could not be read as audio. See the log file."


def done_message(take: FileTake, unstored: str = "") -> str:
    """The transcript is there. `unstored`: what became of one the history did
    not take (`failed_takes_flow.unwritten_note`)."""
    if unstored:
        return f"The transcript of “{take.path.name}” {unstored}"
    return f"“{take.path.name}” is transcribed — the transcript is in Settings → History."
