"""Where a recording can be cut while it is still being made: in a pause of the
speaker, or at the quietest spot where there is none (`cloud_live`, ADR-0016).

Everything is counted in blocks of a tenth of a second. How loud one is, is its
mean (RMS) and not its peak: over a fan or a hiss, single samples of the noise
reach the peaks of a quiet voice, while the mean of the noise hardly moves. Qt-free;
numpy inside `measure`, the rest works on the `levels` that returned.
"""

from __future__ import annotations

from .audio import SAMPLE_RATE
from .diagnostics import _SILENT_PEAK
from .silence_trim import speech_bounds

BLOCK = SAMPLE_RATE // 10
_RUN = 3  # loud for so long, somebody speaks: a key click or a knock is shorter
_SHORT = 2  # and this is the shortest word there is, for what would leave it out
_PAD = 3  # kept of a silence beside what can be heard, for a soft first or last sound
# How much louder than the noise of the room the loudest sound is that lasts.
_NOTHING = 1.3  # below: the noise alone, with clicks and knocks at the most
_APART = 2.0  # above: a pause can be told from speech
_MAX_OVER_NOISE = 3.0  # what is louder than the noise by so much is no pause
_FLOOR = 0.002  # and nothing below this is speech in any room

# The model hears each piece on its own, so late is better than early: from so many
# blocks on, a piece ends in a pause of so many.
_PAUSES = ((50, 8), (150, 5))
_LONGEST = 250  # without a pause, it ends at the quietest spot of the last
_SEARCH = 100
_NOBODY = 2400  # and this is how long nobody has to speak for the same


def measure(audio, whole: bool = False) -> list[tuple[float, float]]:
    """(mean, peak) of every block of `audio`, the last one filled up with
    silence. That one passes for a quieter room: with `whole` the blocks are
    counted from the end, and what is too much is left out at the beginning."""
    import numpy as np

    samples = np.abs(np.asarray(audio, dtype="float32"))
    if whole:
        samples = samples[len(samples) % BLOCK :]
    blocks = np.pad(samples, (0, -len(samples) % BLOCK)).reshape(-1, BLOCK)
    means = np.sqrt(np.mean(np.square(blocks), axis=1, dtype="float64"))
    return list(zip(means.tolist(), blocks.max(axis=1).tolist()))


def _lasting(levels, run: int) -> list[float]:
    """The loudness that every `run` blocks in a row have at the least."""
    means = [mean for mean, _peak in levels]
    return [min(means[at : at + run]) for at in range(len(means) - run + 1)]


def _noise(levels) -> float:
    """The loudness of the room: that of the quietest tenth of `levels`."""
    return sorted(mean for mean, _peak in levels)[len(levels) // 10]


def _contrast(levels) -> float:
    """How often the loudest sound that lasts is as loud as the room."""
    loudest = max(_lasting(levels, _RUN), default=0.0)
    return loudest / max(_noise(levels), _FLOOR / _MAX_OVER_NOISE) if loudest >= _FLOOR else 0.0


def somebody_speaks(levels) -> bool:
    """Whether more is in `levels` than the noise of the room."""
    return bool(levels) and _contrast(levels) >= _NOTHING


def is_room_alone(levels) -> bool:
    """Whether not even a short word is in `levels`, which begin in a pause. In
    doubt it is one: this decides what is left out of the text. The floor is a low
    one, for a quiet microphone: only the click of a key in a silent room stays
    below it."""
    room = _noise(levels) if levels else 0.0
    return max(_lasting(levels, _SHORT), default=0.0) <= max(_FLOOR / 2, _NOTHING * room)


def is_quiet_moment(levels) -> bool:
    """Whether the last block is as quiet as it gets between two words, however
    loud the room is."""
    return somebody_speaks(levels) and levels[-1][0] <= _noise(levels)


def quiet_for(levels) -> int:
    """For how many blocks nobody has spoken; 0 where that cannot be told."""
    contrast = _contrast(levels) if levels else 0.0
    if contrast < _APART:
        return 0
    # Between the two on a scale of ratios, so never above the speech itself.
    line = max(_noise(levels), _FLOOR / _MAX_OVER_NOISE) * min(contrast**0.5, _MAX_OVER_NOISE)
    bounds = speech_bounds([mean for mean, _peak in levels], floor=line)
    return 0 if bounds is None else len(levels) - 1 - bounds[1]


def next_cut(levels) -> tuple[int, bool] | None:
    """After how many of the blocks the first piece of a running recording
    ends, and whether that is in the middle of a pause. None while it goes on:
    too short, in the middle of a sentence, or nobody has spoken yet."""
    longest = _LONGEST if somebody_speaks(levels) else _NOBODY
    quiet = quiet_for(levels)
    if any(len(levels) >= after and quiet >= enough for after, enough in _PAUSES):
        return len(levels) - quiet // 2, True
    if len(levels) < longest:
        return None
    # A single quiet block may be a "p" or a "t" in the middle of a word.
    starts = range(len(levels) - _SEARCH, len(levels) - _RUN + 1)
    quietest = min(starts, key=lambda at: max(mean for mean, _peak in levels[at : at + _RUN]))
    return quietest + _RUN // 2, False


def audible(levels) -> tuple[int, int] | None:
    """(begin, end) of the blocks without the silence at either end, by the
    app's own measure for a microphone that hears nothing. None: all silent."""
    heard = [at for at, (_mean, peak) in enumerate(levels) if peak >= _SILENT_PEAK]
    if not heard:
        return None
    return max(0, heard[0] - _PAD), min(len(levels), heard[-1] + 1 + _PAD)
