"""Audible start/stop cues for a recording — short tones rendered as WAV.

``winsound.Beep`` drives the output at full scale with a hard on/off edge,
which is what made the old cue shrill. It stays available as the "classic"
style. The other styles are rendered from a few low sine partials with a slow
attack, a long exponential decay and a faded tail, normalised to a peak level
the volume setting scales, and played from memory with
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

# Every partial stays below ~1.3 kHz, so 22.05 kHz is ample and halves the
# render time of the pure-Python synth.
RATE = 22050

CLASSIC = "classic"  # winsound.Beep, exactly as before — volume does not apply
DEFAULT_STYLE = "warm"
DEFAULT_VOLUME = 50  # percent; a style's own level is its peak at this volume
_CLASSIC_HZ = {"start": 880, "stop": 520}
_CLASSIC_MS = 120


class Note(NamedTuple):
    at: float  # offset into the cue, seconds
    hz: float  # pitch at the start of the note
    to_hz: float  # pitch at its end — equal to hz for a steady tone
    length: float  # seconds, release included
    decay: float  # exponential decay time constant, seconds
    partials: tuple[tuple[float, float], ...] = ((1.0, 1.0),)  # (ratio, amplitude)
    attack: float = 0.03  # raised-cosine fade-in, seconds
    release: float = 0.06  # raised-cosine fade-out at the end, seconds


class Style(NamedTuple):
    label: str
    start: tuple[Note, ...]
    stop: tuple[Note, ...]
    level: float  # peak amplitude (0..1 of full scale) at DEFAULT_VOLUME


# Fundamental, a soft octave and a slightly detuned copy that beats slowly —
# that beat is what makes a sine sound warm instead of clinical.
_WARM = ((1.0, 1.0), (2.0, 0.18), (3.0, 0.03), (1.003, 0.35))
# A soft mallet: fundamental plus the faint 4th partial of a marimba bar.
_WOOD = ((1.0, 1.0), (2.0, 0.10), (3.93, 0.05))
_PAD = ((1.0, 1.0), (2.0, 0.12), (1.004, 0.5))

G4, E4, D4, C4, A4 = 392.0, 329.63, 293.66, 261.63, 440.0


def _strum(notes: tuple[float, ...], gap: float, **kw) -> tuple[Note, ...]:
    return tuple(Note(i * gap, hz, hz, **kw) for i, hz in enumerate(notes))


STYLES: dict[str, Style] = {
    # One warm, round tone with a slow swell; stop sits a fourth lower.
    "warm": Style(
        "Warm tone",
        start=(Note(0.0, G4, G4, 0.55, 0.20, _WARM, attack=0.035),),
        stop=(Note(0.0, D4, D4, 0.55, 0.20, _WARM, attack=0.035),),
        level=0.25,
    ),
    # Two soft wooden notes, a fourth apart: up to start, down to stop.
    "marimba": Style(
        "Soft marimba",
        start=_strum((E4, A4), 0.17, length=0.45, decay=0.16, partials=_WOOD, attack=0.012),
        stop=_strum((A4, E4), 0.17, length=0.45, decay=0.16, partials=_WOOD, attack=0.012),
        level=0.25,
    ),
    # A slowly strummed C major chord: upwards to start, downwards to stop.
    "glow": Style(
        "Glow chord",
        start=_strum((C4, E4, G4), 0.07, length=0.60, decay=0.30, partials=_PAD, attack=0.06),
        stop=_strum((G4, E4, C4), 0.07, length=0.60, decay=0.30, partials=_PAD, attack=0.06),
        level=0.22,
    ),
}

# Settings order: the synthesized styles first, the old beep last.
CHOICES: tuple[tuple[str, str], ...] = tuple(
    (key, s.label) for key, s in STYLES.items()
) + ((CLASSIC, "Classic beep"),)


def _fade(x: float, width: float) -> float:
    return 0.5 - 0.5 * math.cos(math.pi * max(x, 0.0) / width) if x < width else 1.0


def _render(notes: tuple[Note, ...], peak_level: float) -> bytes:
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
            env = math.exp(-t / n.decay) * _fade(t, n.attack) * _fade(n.length - t, n.release)
            sample = sum(a * math.sin(r * phase) for r, a in n.partials) / norm
            buf[first + i] += sample * env
    peak = max(abs(v) for v in buf) or 1.0
    scale = peak_level / peak * 32767.0
    frames = struct.pack(f"<{count}h", *(int(round(v * scale)) for v in buf))
    out = io.BytesIO()
    with wave.open(out, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(RATE)
        w.writeframes(frames)
    return out.getvalue()


def clamp_volume(volume) -> int:
    try:
        return max(0, min(100, int(volume)))
    except (TypeError, ValueError):
        return DEFAULT_VOLUME


@functools.lru_cache(maxsize=32)
def wav(style: str, cue: str, volume: int = DEFAULT_VOLUME) -> bytes:
    """The WAV bytes of one cue (``"start"`` / ``"stop"``) of a synthesized
    style at a volume of 0–100 %. An unknown style — ``CLASSIC`` included,
    which has no WAV — falls back to ``DEFAULT_STYLE``."""
    s = STYLES.get(style) or STYLES[DEFAULT_STYLE]
    level = min(0.95, s.level * clamp_volume(volume) / DEFAULT_VOLUME)
    return _render(s.start if cue == "start" else s.stop, level)


def play(style: str, cue: str, volume: int = DEFAULT_VOLUME) -> None:
    """Play a cue without blocking the caller. Windows only (winsound); a
    failure is logged at debug level and otherwise ignored."""
    if sys.platform != "win32":
        return
    volume = clamp_volume(volume)
    if style != CLASSIC and volume == 0:
        return

    def run() -> None:
        try:
            import winsound

            if style == CLASSIC:
                winsound.Beep(_CLASSIC_HZ.get(cue, 520), _CLASSIC_MS)
                return
            # SND_ASYNC is refused together with SND_MEMORY, hence the thread.
            winsound.PlaySound(
                wav(style, cue, volume), winsound.SND_MEMORY | winsound.SND_NODEFAULT
            )
        except Exception:
            log.debug("could not play the %s cue (%s)", cue, style, exc_info=True)

    threading.Thread(target=run, name="cue", daemon=True).start()
