"""What the floating icon is doing at this moment, as plain numbers (no Qt).

Every style is drawn from the same animation state: the smoothed microphone
levels, how much each mode counts right now (they cross-fade) and a few angles
that run at a speed of their own. Keeping it apart from the drawing means that
a change of style takes the state, the levels and a running download along,
and that a style which is not in use computes nothing.
"""

from __future__ import annotations

import math
import random
import time
from collections import deque

IDLE = "idle"
RECORDING = "recording"
PROCESSING = "processing"
PROGRESS = "progress"
MODES = (IDLE, RECORDING, PROCESSING, PROGRESS)

_LEVELS_FRESH_SECONDS = 0.35  # external levels older than this -> simulation
_FADE_SECONDS = 0.11  # time constant of the cross-fade between two modes
# A fade never quite arrives by itself. Ending it here is not visible, and it
# is what lets a style keep the colours and layers of a mode between frames.
_FADE_DONE = 0.004
_PEAK_FALL = 0.35  # per second: how fast the held peak sinks after a loud word
_SWEEP_SPEED = 2.0  # rad/s of the sweep that stands for "size unknown"
BEAT_SECONDS = 0.06  # of the levels a take leaves behind, see `beats`
_BEATS = 72  # more than any style shows


def clamp01(v: float) -> float:
    return 0.0 if v < 0.0 else (1.0 if v > 1.0 else v)


def lerp(a: float, b: float, k: float) -> float:
    return a + (b - a) * k


def smoothstep(start: float, end: float, v: float) -> float:
    """0 below `start`, 1 above `end`, with a soft way in between."""
    k = clamp01((v - start) / (end - start))
    return k * k * (3.0 - 2.0 * k)


def progress_label(fraction: float | None) -> str:
    """The number in the middle of the icon. Rounded down like the tooltip
    (`progress.progress_text`), so the two never disagree and "100%" means
    done. An unknown size has no number."""
    return "…" if fraction is None else f"{int(fraction * 100)}%"


def fade(weight: float, target: float, step: float) -> float:
    """`weight` one `step` (0-1) closer to `target`, and there at last."""
    weight += (target - weight) * step
    return target if abs(target - weight) < _FADE_DONE else weight


class IconAnimation:
    """The animation state of one floating icon. `tick()` moves it on."""

    def __init__(self) -> None:
        self.recording = False
        self.processing = False
        self.progress_active = False
        # 0.0-1.0, None = size unknown. Keeps the last value once the download
        # is over: the number is still seen while it fades out.
        self.progress: float | None = None

        self.t = 0.0  # seconds since the icon was made
        self.volume = 0.0
        self.low = 0.0
        self.mid = 0.0
        self.high = 0.0
        self.peak = 0.0  # highest volume of the last moments, sinks slowly
        self.spin = 0.0  # rad, turns faster while there is something to do
        # Turns against `spin`, and along with it while transcribing. An angle
        # of its own: `spin` times a changing factor would whip around by
        # hundreds of turns once the app has run for a while.
        self.counter_spin = 0.0
        self.phase = 0.0  # rad, the travelling of a wave
        self.jitter = 0.0  # slow random drift, so that no motion repeats
        self.weights = {mode: float(mode == IDLE) for mode in MODES}
        self.take = 0.0  # like a weight: a take runs, seen or under a download
        # How loud the take was so far, one value per beat, the newest first,
        # and how much of the next beat is over (0-1).
        self.beats: deque[float] = deque(maxlen=_BEATS)
        self.beat = 0.0

        self._t0 = time.perf_counter()
        self._levels = (0.0, 0.0, 0.0, 0.0)
        self._levels_time = -999.0
        self._jitter_target = 0.0
        self._next_jitter_time = 0.0
        self._beats_seen: int | None = None  # of the running take
        self._loudest = 0.0  # since the last beat

    @property
    def mode(self) -> str:
        """The mode that is shown. A running download wins: the first take of all
        starts it, and nothing comes of that take until the model is there."""
        if self.progress_active:
            return PROGRESS
        if self.processing:
            return PROCESSING
        return RECORDING if self.recording else IDLE

    @property
    def outside(self) -> dict[str, float]:
        """`weights` for whatever surrounds the display of a download. It stays
        with a take that runs meanwhile: an icon that listens has to say so."""
        covered = self.weights[PROGRESS] * self.take
        return {
            **self.weights,
            RECORDING: self.weights[RECORDING] + covered,
            PROGRESS: self.weights[PROGRESS] - covered,
        }

    @property
    def sweep(self) -> float:
        """Angle (rad) of the sweep that circles while a size is unknown."""
        return self.t * _SWEEP_SPEED % math.tau

    def set_progress(self, fraction: float | None, active: bool) -> None:
        self.progress_active = bool(active)
        if self.progress_active:
            self.progress = None if fraction is None else clamp01(float(fraction))

    def set_levels(self, low: float, mid: float, high: float, volume: float) -> None:
        self._levels = (clamp01(low), clamp01(mid), clamp01(high), clamp01(volume))
        self._levels_time = time.perf_counter()

    def tick(self) -> None:
        now = time.perf_counter()
        t = now - self._t0
        dt = max(0.0, t - self.t)
        self.t = t

        low, mid, high, volume = self._target_levels(now, t)
        self.volume += (volume - self.volume) * 0.2
        self.low += (low - self.low) * 0.15
        self.mid += (mid - self.mid) * 0.15
        self.high += (high - self.high) * 0.15
        self.peak = max(self.volume, self.peak - dt * _PEAK_FALL)

        self._fade_modes(dt)
        self._note_beats(dt)
        recording, processing = self.take, self.weights[PROCESSING]
        turn = dt * (0.35 + 1.5 * recording * (0.4 + self.volume) + 3.4 * processing)
        self.spin += turn
        self.counter_spin += turn * lerp(-0.75, 1.0, processing)
        self.phase += dt * lerp(1.1, 5.5, recording)

        if t > self._next_jitter_time:
            self._jitter_target = (random.random() - 0.5) * 4.0
            self._next_jitter_time = t + 2.5 + random.random() * 3.5
        self.jitter += (self._jitter_target - self.jitter) * 0.01

    def _target_levels(self, now: float, t: float) -> tuple[float, float, float, float]:
        if not self.recording:
            return 0.0, 0.0, 0.0, 0.0
        if now - self._levels_time < _LEVELS_FRESH_SECONDS:
            return self._levels
        # gentle simulation so the icon stays lively even without a connected
        # level source
        return (
            0.4 + 0.3 * math.sin(t * 1.1),
            0.4 + 0.3 * math.sin(t * 1.6 + 1),
            0.4 + 0.3 * math.sin(t * 2.3 + 2),
            0.35 + 0.3 * abs(math.sin(t * 1.8)),
        )

    def _fade_modes(self, dt: float) -> None:
        shown = self.mode
        step = 1.0 - math.exp(-dt / _FADE_SECONDS)
        for mode, weight in self.weights.items():
            self.weights[mode] = fade(weight, float(mode == shown), step)
        self.take = fade(self.take, float(self.recording and not self.processing), step)

    def _note_beats(self, dt: float) -> None:
        if not self.recording:  # what the last take left is still seen while it fades
            self._beats_seen = None
            return
        if self._beats_seen is None:
            self._beats_seen, self.beat, self._loudest = 0, 0.0, 0.0
            self.beats.clear()
        self._loudest = max(self._loudest, self.volume)
        self.beat += min(dt / BEAT_SECONDS, _BEATS)
        while self.beat >= 1.0:
            self.beat -= 1.0
            self._beats_seen += 1
            # The level changes slowly from beat to beat. Scattered a little,
            # neighbours differ like syllables; always in the same way, so that
            # equal takes look equal.
            scatter = self._beats_seen * 0.618034 % 1.0
            self.beats.appendleft(clamp01(self._loudest * (0.5 + 0.85 * scatter)))
            self._loudest = self.volume
