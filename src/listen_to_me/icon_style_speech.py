"""The made-up take that the previews of Settings → Overlay → "Icon style" play:
how the voice sounds and what is understood of it, as plain functions of the
time. No Qt."""

from __future__ import annotations

import math

from .icon_anim import IDLE, PROCESSING, RECORDING

# More than the two lines of the widest icon hold, so that it runs through both.
SENTENCE = "Please send me the final offer by Friday and book a room for the meeting on Monday."
_WORDS = SENTENCE.split()
_FIRST_WORD = 1.2  # s: nothing is understood before, the voice has the icon
_PER_WORD = 0.32  # s
_SPOKEN = _FIRST_WORD + _PER_WORD * len(_WORDS) + 0.4  # s the recording runs
_TRANSCRIBED = _SPOKEN + 1.4  # s until the finished text is there

_SYLLABLES = 4.0  # per second
_START = 14.7  # where a phrase begins: a preview must not open on a pause


def _hash(n: float) -> float:
    x = math.sin(n * 127.1 + 311.7) * 43758.5453
    return x - math.floor(x)


def _noise(x: float) -> float:
    """Smooth noise, 0.0-1.0: the same for the same `x`."""
    start = math.floor(x)
    f = x - start
    here = _hash(start)
    return here + (_hash(start + 1) - here) * f * f * (3 - 2 * f)


def speech(seconds: float) -> tuple[float, float, float]:
    """Levels (low, mid, high) of someone who began to talk `seconds` ago:
    phrases with pauses between them, and syllables."""
    t = _START + seconds
    x = min(1.0, max(0.0, (_noise(t * 0.62 + 3.1) - 0.16) / 0.24))
    phrase = x * x * (3 - 2 * x)
    syllable = abs(math.sin(math.pi * (t * _SYLLABLES + 0.7 * _noise(t * 1.1)))) ** 0.75
    loud = phrase * (0.3 + 0.7 * syllable) * (0.7 + 0.3 * _noise(t * 2.3 + 9))
    return (
        loud * (0.5 + 0.5 * _noise(t * 3.1 + 20)),
        loud * (0.4 + 0.6 * _noise(t * 4.7 + 40)),
        loud * (0.2 + 0.8 * _noise(t * 6.1 + 60)),
    )


def take(seconds: float) -> tuple[str, str]:
    """What a take that began `seconds` ago does (a mode of `icon_anim`: idle
    before it and after it), and the words understood of it so far."""
    if not 0 <= seconds < _TRANSCRIBED:
        return IDLE, ""
    count = max(0, math.floor((seconds - _FIRST_WORD) / _PER_WORD) + 1)
    return RECORDING if seconds < _SPOKEN else PROCESSING, " ".join(_WORDS[:count])
