"""Audible start/stop cues for a recording — short tones rendered as WAV.

``winsound.Beep`` drives the output at full scale with a hard on/off edge,
which is what made the old cue shrill. The cues here are rendered once per
process from a few sine partials with a soft attack, an exponential decay and
a faded tail, normalised to a moderate peak level, and played from memory with
``winsound.PlaySound``. Pure Python (``math`` / ``struct`` / ``wave``): no
numpy import on the recording hot path. Qt-free.
"""

from __future__ import annotations

import functools
import io
import logging
import math
import struct
import sys
import threading
import wave
from typing import NamedTuple

log = logging.getLogger(__name__)

RATE = 44100
_ATTACK = 0.008  # seconds of raised-cosine fade-in — no click at the onset
_RELEASE = 0.015  # seconds of raised-cosine fade-out at the end of a note


class Note(NamedTuple):
    at: float  # offset into the cue, seconds
    hz: float  # pitch at the start of the note
    to_hz: float  # pitch at its end — equal to hz for a steady tone
    length: float  # seconds, release included
    decay: float  # exponential decay time constant, seconds
    partials: tuple[tuple[float, float], ...] = ((1.0, 1.0),)  # (ratio, amplitude)


class Style(NamedTuple):
    label: str
    start: tuple[Note, ...]
    stop: tuple[Note, ...]
    level: float  # peak amplitude, 0..1 of full scale


_WARM = ((1.0, 1.0), (2.0, 0.12))
_BELL = ((1.0, 1.0), (2.0, 0.18), (3.0, 0.06), (4.2, 0.03))

STYLES: dict[str, Style] = {
    # One warm, round tone; stop sits a fourth below start.
    "soft": Style(
        "Soft tone",
        start=(Note(0.0, 587.33, 587.33, 0.20, 0.075, _WARM),),
        stop=(Note(0.0, 440.0, 440.0, 0.20, 0.075, _WARM),),
        level=0.22,
    ),
    # Two bell notes, a fifth apart: rising to start, falling to stop.
    "chime": Style(
        "Two-note chime",
        start=(
            Note(0.0, 523.25, 523.25, 0.22, 0.090, _BELL),
            Note(0.09, 783.99, 783.99, 0.30, 0.120, _BELL),
        ),
        stop=(
            Note(0.0, 783.99, 783.99, 0.22, 0.090, _BELL),
            Note(0.09, 523.25, 523.25, 0.30, 0.120, _BELL),
        ),
        level=0.20,
    ),
    # A short pitch glide, like a drop: up to start, down to stop.
    "pop": Style(
        "Drop",
        start=(Note(0.0, 360.0, 720.0, 0.12, 0.060, _WARM),),
        stop=(Note(0.0, 720.0, 360.0, 0.12, 0.060, _WARM),),
        level=0.25,
    ),
}


def _render(notes: tuple[Note, ...], level: float) -> bytes:
    count = int(max(n.at + n.length for n in notes) * RATE) + 1
    buf = [0.0] * count
    for n in notes:
        first = int(n.at * RATE)
        length = int(n.length * RATE)
        norm = sum(a for _, a in n.partials)
        ratio = n.to_hz / n.hz
        phase = 0.0
        for i in range(length):
            t = i / RATE
            # Exponential glide: equal steps in pitch, not in Hz.
            phase += 2.0 * math.pi * n.hz * ratio ** (i / length) / RATE
            env = math.exp(-t / n.decay)
            if t < _ATTACK:
                env *= 0.5 - 0.5 * math.cos(math.pi * t / _ATTACK)
            rest = n.length - t
            if rest < _RELEASE:
                env *= 0.5 - 0.5 * math.cos(math.pi * max(rest, 0.0) / _RELEASE)
            sample = sum(a * math.sin(r * phase) for r, a in n.partials) / norm
            buf[first + i] += sample * env
    peak = max(abs(v) for v in buf) or 1.0
    scale = level / peak * 32767.0
    frames = struct.pack(f"<{count}h", *(int(round(v * scale)) for v in buf))
    out = io.BytesIO()
    with wave.open(out, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(RATE)
        w.writeframes(frames)
    return out.getvalue()


@functools.lru_cache(maxsize=None)
def wav(style: str, cue: str) -> bytes:
    """The WAV bytes of one cue (``"start"`` / ``"stop"``) of a style; an
    unknown style falls back to the first one."""
    s = STYLES.get(style) or next(iter(STYLES.values()))
    return _render(s.start if cue == "start" else s.stop, s.level)


def play(style: str, cue: str) -> None:
    """Play a cue without blocking the caller. Windows only (winsound);
    a failure is logged at debug level and otherwise ignored."""
    if sys.platform != "win32":
        return

    def run() -> None:
        try:
            import winsound

            # SND_ASYNC is refused together with SND_MEMORY, hence the thread.
            winsound.PlaySound(wav(style, cue), winsound.SND_MEMORY | winsound.SND_NODEFAULT)
        except Exception:
            log.debug("could not play the %s cue (%s)", cue, style, exc_info=True)

    threading.Thread(target=run, name="cue", daemon=True).start()
