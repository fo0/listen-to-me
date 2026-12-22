"""Transcribe with a second engine while the graphics card's memory is nearly
full (#524).

The engine on Settings → Engine is the *primary* one. With `vram_fallback`
enabled a background check reads the card's VRAM usage every few seconds; at or
above the threshold the app switches to the *fallback* engine — typically an
Intel NPU or the CPU — and unloads the primary model, so its memory goes to
whichever program filled the card. Below the threshold again, it returns.

Three parts, in the order they are used:

- `FallbackConfig` — the config as the fallback engine reads it.
- `Switch` — the pure decision, with the hysteresis that keeps it from
  flipping back and forth.
- `EngineFallback` — owns both transcribers and the check thread, and swaps
  `App.transcriber` on the main thread while the app is idle.

Qt-free. The thread never touches the app beyond `App.post`.
"""

from __future__ import annotations

import logging
import threading

from . import netutil, vram
from .config import clamp_setting
from .transcriber import create_transcriber

log = logging.getLogger(__name__)

# The App event the check thread posts; its payload is whether the fallback
# engine should be the active one.
EVENT = "engine_fallback"

# The keys that make an engine. The fallback engine reads these from the
# `vram_fallback` section and everything else — language, prompt, beam size,
# model folder, CPU threads — from the config proper.
ENGINE_KEYS = (
    "backend",
    "model",
    "device",
    "compute_type",
    "openvino_device",
    "openvino_precision",
    "parakeet_model",
    "parakeet_quantization",
)

# Percentage points the usage must stay below the threshold before the app
# returns to the primary engine, and for how many readings in a row. One
# reading above the threshold is enough to leave: a full card fails a model
# load, a late return only costs speed.
RETURN_MARGIN = 5.0
RETURN_READINGS = 3
# Readings after which a learned `Switch.released` that alone blocks the way
# back is halved (ten minutes at the default interval).
FORGET_READINGS = 120

_STATE_IDLE = "idle"  # app.STATE_IDLE — app.py imports this module


class FallbackConfig:
    """`cfg` as the fallback engine reads it: `ENGINE_KEYS` come from the
    `vram_fallback` section, every other key from `cfg` itself. Read live, so
    a saved change reaches the transcriber on its next use like any other."""

    # For a transcriber whose message names a setting: the fallback engine's
    # are fields of their own on the Engine page.
    is_fallback = True

    def __init__(self, cfg):
        self._cfg = cfg

    def __getitem__(self, key: str):
        if key in ENGINE_KEYS:
            return self._cfg["vram_fallback"][key]
        return self._cfg[key]


def running_config(app):
    """The config as the engine transcribing right now reads it: `app.cfg`, or
    its `FallbackConfig` while the fallback engine runs. Whatever names or
    describes the *running* engine asks here — `app.cfg["backend"]` and
    `app.cfg["model"]` are the main engine, running or not (#534). getattr:
    the tray and the settings window run on stubs without a transcriber."""
    cfg = getattr(getattr(app, "transcriber", None), "cfg", None)
    return app.cfg if cfg is None else cfg


def enabled(cfg) -> bool:
    return bool(cfg["vram_fallback"]["enabled"])


def threshold(cfg) -> float:
    """The usage in percent at which the fallback engine takes over."""
    value = cfg["vram_fallback"]["threshold_percent"]
    return float(clamp_setting("vram_fallback.threshold_percent", value, 10, 99))


def interval(cfg) -> float:
    """Seconds between two readings."""
    value = cfg["vram_fallback"]["interval_seconds"]
    return float(clamp_setting("vram_fallback.interval_seconds", value, 1, 600))


def describe_engine(cfg) -> str:
    """One short line naming the engine `cfg` selects, e.g.
    "openvino · small · npu" — for the notification and the status line."""
    backend = cfg["backend"]
    if backend == "openvino":
        return f"openvino · {cfg['model']} · {cfg['openvino_device']}"
    if backend == "parakeet":
        return f"parakeet · {cfg['parakeet_model']} · {cfg['device']}"
    return f"{backend} · {cfg['model']} · {cfg['device']}"


def describe_transcriber(transcriber) -> str:
    """`describe_engine` for an engine in use. One whose device failed runs on
    the CPU for the rest of the session, but its notice comes only once, so
    every later line has to say it too (#534)."""
    text = describe_engine(transcriber.cfg)
    if getattr(transcriber, "_forced_cpu", False):
        text += " failed, running on the CPU"
    return text


class Switch:
    """Decides which engine should run, one VRAM reading at a time.

    The threshold applies to the card's total usage, the app's own model
    included — that is the number that says whether the card runs full.

    The way back needs the app's own share, though. Unloading the primary
    model lowers the usage; returning as soon as the usage is below the
    threshold would load it again, cross the threshold again and flip forever.
    So `released` records how many percentage points the unload freed, and the
    app only returns once `usage + released` — the usage with the primary
    model back on the card — stays `RETURN_MARGIN` below the threshold for
    `RETURN_READINGS` readings.

    `released` is measured, so it can be wrong: another program that frees
    memory in the same moment is counted as the app's own share. A value that
    alone holds the way back shut — the card itself is free enough — is
    therefore halved every `FORGET_READINGS` readings, so a wrong one costs
    time on the fallback engine, never the main engine for good.
    """

    def __init__(self):
        self.released = 0.0
        self._peak: float | None = None
        self._calm = 0
        self._held = 0

    def switched(self, percent: float | None, primary_loaded: bool) -> None:
        """The fallback engine just became the active one, at the usage
        `percent`. Only a loaded primary model can release anything; a switch
        made before it was ever loaded keeps what was learned last."""
        self._peak = percent if primary_loaded else None
        self._calm = self._held = 0

    def update(self, percent: float, limit: float, active: bool, primary_loaded: bool) -> bool:
        """Take the reading `percent` against the threshold `limit`; returns
        whether the fallback engine should be the active one. `active` is
        whether it is right now, `primary_loaded` whether the primary model is
        still on the card."""
        if not active:
            # Nothing is remembered here: a switch that is due but waits for a
            # running take is simply not due any more once the usage drops.
            self._calm = 0
            return percent >= limit
        if self._peak is not None:
            if primary_loaded:
                # Still unloading (a take is finishing on it): the usage says
                # nothing about the way back yet.
                return True
            self.released = max(0.0, self._peak - percent)
            self._peak = None
        free = limit - RETURN_MARGIN
        if percent + self.released <= free:
            self._calm += 1
            self._held = 0
        else:
            self._calm = 0
            self._held = self._held + 1 if percent <= free else 0
            if self._held >= FORGET_READINGS:
                self.released /= 2
                self._held = 0
        return self._calm < RETURN_READINGS


class EngineFallback:
    """Owns the primary and the fallback transcriber and keeps
    `app.transcriber` pointing at the one that should run.

    `sync()` and `apply()` run on the main thread; the check thread only reads
    the VRAM, feeds `Switch` and posts `EVENT`. `read` returns a
    `vram.Reading` or raises `vram.Unavailable` — the self-test passes its own.
    """

    def __init__(self, app, read=vram.read):
        self.app = app
        self._read = read
        self.primary = app.transcriber
        self.fallback = None
        self.reading: vram.Reading | None = None
        self.problem: str | None = None
        self._switch = Switch()
        self._active = False  # whether app.transcriber is the fallback engine
        self._lock = threading.Lock()
        # Held around every swap and every unload of a replaced transcriber,
        # so the check thread never unloads the one that just became active.
        self._swap = threading.RLock()
        self._stop = threading.Event()
        self._poke = threading.Event()
        self._thread: threading.Thread | None = None
        self._leftover: list = []  # replaced transcribers still holding a model
        self._reported: set[str] = set()
        # The fallback engine settings whose model could not load: kept off
        # until the fallback engine is changed in Settings.
        self._broken: tuple | None = None

    # ------------------------------------------------------------ main thread

    @property
    def active(self) -> bool:
        """Whether the fallback engine is the one transcribing right now."""
        return self._active

    def sync(self) -> None:
        """Bring both transcribers and the check thread in line with the
        config: at startup and after every save. A changed backend needs a
        fresh instance; a worker thread that still holds the old one finishes
        on it harmlessly."""
        with self._swap:
            self._sync()

    def _sync(self) -> None:
        cfg = self.app.cfg
        if self.primary.backend != cfg["backend"]:
            self._retire(self.primary)
            self.primary = create_transcriber(cfg)
        if not enabled(cfg):
            self._stop_thread()
            self._retire(self.fallback)
            self.fallback = None
            self._active = False
            with self._lock:
                # No thread is left to ask a busy one again: dropping the
                # reference frees its model once the worker on it is done.
                self._leftover = []
                self._switch = Switch()
                self.reading = None
                self.problem = None
                self._broken = None
            self.app.transcriber = self.primary
            return
        with self._lock:
            if self._broken is not None and self._broken != _engine_keys(cfg):
                self._broken = None  # a changed fallback engine gets a new try
        view = FallbackConfig(cfg)
        if self.fallback is None or self.fallback.backend != view["backend"]:
            self._retire(self.fallback)
            self.fallback = create_transcriber(view)
        self.app.transcriber = self.fallback if self._active else self.primary
        self._start_thread()
        self._poke.set()  # a changed interval or threshold counts from now

    def apply(self, want_fallback: bool) -> bool:
        """Make the fallback engine (or the primary one) the active engine —
        the handler of `EVENT`; returns whether it switched. Does nothing
        while a take is recording or being transcribed: the check thread asks
        again on its next reading."""
        with self._swap:
            return self._apply(want_fallback)

    def _apply(self, want_fallback: bool) -> bool:
        if self.fallback is None or want_fallback == self._active:
            return False
        if self.app.state != _STATE_IDLE:
            return False
        with self._lock:
            reading, broken = self.reading, self._broken is not None
        if want_fallback and broken:
            return False
        if want_fallback and (reading is None or reading.percent < threshold(self.app.cfg)):
            return False  # asked for at a usage that is gone by now
        old, new = (
            (self.primary, self.fallback) if want_fallback else (self.fallback, self.primary)
        )
        was_loaded = _is_loaded(old)
        self.app.transcriber = new
        self._active = want_fallback
        if want_fallback:
            # Settings' test copy of the main model takes as much of the card
            # as the model itself (#534). With both going at once the drop in
            # usage is no measure of the main model alone — the switch keeps
            # what it learned before. Nothing to free on the way back: a test
            # while the fallback engine runs gives its copy up when it ends.
            copy_leaves = self.app.unload_test_copy()
            with self._lock:
                self._switch.switched(reading.percent, was_loaded and not copy_leaves)
        self._retire(old)
        if want_fallback:
            message = (
                f"Graphics memory is {reading.percent:.0f} % full — transcribing with the "
                f"fallback engine ({describe_transcriber(self.fallback)}) "
                "until it frees up."
            )
        elif broken:
            return True  # `take_failed` said why already
        elif reading:
            message = "Graphics memory is free again — back on the main engine."
        else:
            message = "Back on the main engine."
        log.info("%s", message)
        self.app.notify(message)
        # The new engine is not loaded here: its model loads when the next
        # recording starts, like any model — a switch only frees memory.
        return True

    def take_failed(self, exc: BaseException, transcriber=None) -> None:
        """A take failed on `transcriber` (default: the active one, which a
        save may have replaced meanwhile) — any thread. A fallback engine
        whose model did not load fails every take for as long as the card
        stays full, so the app goes back to the main engine, says so once and
        leaves the fallback engine off until it is changed in Settings. A
        model that loaded and then failed one take is no reason to."""
        transcriber = self.app.transcriber if transcriber is None else transcriber
        if not self._active or transcriber is not self.fallback:
            return
        if _is_loaded(self.fallback):
            return
        with self._lock:
            if self._broken is not None:
                return
            self._broken = _engine_keys(self.app.cfg)
        message = (
            f"The fallback engine could not load ({netutil.redact(str(exc))}) — back on the "
            "main engine until the fallback engine is changed in Settings."
        )
        log.warning("%s", message)
        self.app.notify(message)
        self.app.post(EVENT, False)  # applied once the take is over

    def stop(self) -> None:
        """End the check thread — on quit."""
        self._stop_thread()

    def status_text(self) -> str:
        """What the Engine page shows under the fallback settings."""
        if not enabled(self.app.cfg):
            return "Off."
        with self._lock:
            reading, problem = self.reading, self.problem
        if problem:
            return f"Cannot read the graphics memory: {problem}. The main engine stays active."
        if reading is None:
            return "Waiting for the first reading…"
        engine = "fallback engine" if self._active else "main engine"
        total = reading.total / 1024**3
        text = (
            f"Graphics memory: {reading.percent:.0f} % of {total:.1f} GB in use — "
            f"{engine} active."
        )
        if self._broken is not None:
            text += " The fallback engine could not load; change it to try again."
        with self._lock:
            released = self._switch.released
        if self._active and released >= 1:
            # Why a card that reads as free does not bring the main engine back.
            text += (
                f" The main model takes about {released:.0f} % itself; the app "
                "returns once that much is free below the threshold."
            )
        return text

    def _retire(self, transcriber) -> None:
        """Free the model of a transcriber that is no longer the active one.
        One a take or a warm-up may still run on is left alone here and asked
        again by the check thread — `sync()` runs on every save, whatever the
        app is doing."""
        if transcriber is None:
            return
        if self.app.state == _STATE_IDLE and _unload(transcriber) != "busy":
            return
        with self._lock:
            self._leftover.append(transcriber)

    def _start_thread(self) -> None:
        if self._thread is not None and self._thread.is_alive():
            return
        self._stop, self._poke = threading.Event(), threading.Event()
        self._thread = threading.Thread(
            target=self._run, args=(self._stop, self._poke), name="vram-check", daemon=True
        )
        self._thread.start()

    def _stop_thread(self) -> None:
        self._stop.set()
        self._poke.set()
        self._thread = None

    # ----------------------------------------------------------- check thread

    def _run(self, stop: threading.Event, poke: threading.Event) -> None:
        while not stop.is_set():
            try:
                self.tick()
            except Exception:
                log.exception("the graphics memory check failed")
            poke.wait(interval(self.app.cfg))
            poke.clear()

    def tick(self) -> None:
        """One reading: decide, ask the main thread for a switch if one is
        due, and retry the unloads that were refused."""
        cfg = self.app.cfg
        try:
            reading = self._read()
        except vram.Unavailable as exc:
            self._no_reading(str(exc))
            return
        with self._lock:
            unloading = self.primary in self._leftover
        # Once the fallback engine is active the primary model counts as on
        # the card only while its unload is still pending — an unload that
        # failed outright must not hold the way back shut forever.
        primary_loaded = _is_loaded(self.primary) and (not self._active or unloading)
        with self._lock:
            self.reading, self.problem = reading, None
            want = self._switch.update(
                reading.percent, threshold(cfg), self._active, primary_loaded
            )
        if self._broken is not None:
            want = False
        if want != self._active:
            self.app.post(EVENT, want)
        self._retry_unloads()

    def _no_reading(self, reason: str) -> None:
        """Without a reading nothing justifies the fallback engine: the app
        goes back to (or stays on) the primary one, and says so once."""
        with self._lock:
            self.reading, self.problem = None, reason
            self._switch = Switch()
        if self._active:
            self.app.post(EVENT, False)
        if reason not in self._reported:
            self._reported.add(reason)
            log.warning("cannot read the graphics memory: %s", reason)
            self.app.notify(
                f"Cannot read the graphics memory ({reason}) — the fallback "
                "engine stays off."
            )

    def _retry_unloads(self) -> None:
        with self._swap:
            if self.app.state != _STATE_IDLE:
                return
            with self._lock:
                pending, self._leftover = self._leftover, []
            still = [
                transcriber
                for transcriber in pending
                if transcriber is not self.app.transcriber and _unload(transcriber) == "busy"
            ]
            if still:
                with self._lock:
                    self._leftover.extend(still)


def _engine_keys(cfg) -> tuple:
    """The fallback engine's settings, to tell whether they changed."""
    return tuple(cfg["vram_fallback"][key] for key in ENGINE_KEYS)


def _is_loaded(transcriber) -> bool:
    try:
        return bool(transcriber.loaded)
    except Exception:
        log.debug("could not check whether the model is loaded", exc_info=True)
        return False


def _unload(transcriber) -> str:
    try:
        return transcriber.unload()
    except Exception:
        log.exception("could not unload the transcription model")
        return "failed"
