"""Transcribe with a second engine while the main one cannot be used.

The engine on Settings → Engine is the *primary* one. With `vram_fallback`
enabled the app switches to the *fallback* engine and back again by itself, for
the reason that fits the primary one:

- A local engine while the graphics card's memory is nearly full (#524). A
  background check reads the usage every few seconds; at or above the threshold
  the fallback engine — typically an Intel NPU or the CPU — takes over and the
  primary model is unloaded, so its memory goes to whichever program filled the
  card. Below the threshold again, the app returns.
- A hosted one while its provider does not answer (#567). The take that finds
  out is transcribed by the fallback engine right away (`stand_in`), and so is
  every later one until the provider answers again.

The parts, each in its own module:

- `engine_fallback_config` — the config as the fallback engine reads it.
- `vram_switch` — the decision for a full card.
- `cloud_outage` — the wait for a provider that does not answer.
- `EngineFallback` (here) — owns both transcribers and the check thread, and
  swaps `App.transcriber` on the main thread while the app is idle.

Qt-free. The thread never touches the app beyond `App.post` and `App.notify`.
"""

from __future__ import annotations

import logging
import threading

from . import cloud_providers, netutil, vram
from .cloud_client import KEY, CloudError
from .cloud_outage import OutageWatch
from .engine_fallback_config import (
    ENGINE_KEYS,
    FallbackConfig,
    describe_engine,
    describe_transcriber,
    enabled,
    interval,
    retry_interval,
    running_config,
    threshold,
)
from .transcriber import create_transcriber
from .vram_switch import FORGET_READINGS, RETURN_MARGIN, RETURN_READINGS, Switch

__all__ = [
    "ENGINE_KEYS", "EVENT", "FORGET_READINGS", "RETURN_MARGIN", "RETURN_READINGS",
    "EngineFallback", "FallbackConfig", "Switch", "describe_engine",
    "describe_transcriber", "enabled", "running_config", "threshold",
]  # fmt: skip

log = logging.getLogger(__name__)

# The App event the check thread posts; its payload is whether the fallback
# engine should be the active one.
EVENT = "engine_fallback"

_STATE_IDLE = "idle"  # app.STATE_IDLE — app.py imports this module
# Seconds until a switch that a running take holds up is asked for again.
_PENDING_S = 1.0


class EngineFallback:
    """Owns the primary and the fallback transcriber and keeps
    `app.transcriber` pointing at the one that should run.

    `sync()` and `apply()` run on the main thread, `stand_in()` on the worker
    of a take; the check thread reads the VRAM or asks the provider, and posts
    `EVENT`. `read` returns a `vram.Reading` or raises `vram.Unavailable` — the
    self-test passes its own.
    """

    def __init__(self, app, read=vram.read):
        self.app = app
        self._read = read
        self.primary = app.transcriber
        self.fallback = None
        self.reading: vram.Reading | None = None
        self.problem: str | None = None
        self._switch = Switch()
        self._outages = OutageWatch()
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
            hosted = self._hosted
            self.primary = create_transcriber(cfg)
            if hosted or self._hosted:
                self._back_to_primary()  # what made it switch is no reason now
        if not enabled(cfg):
            self._stop_thread()
            self._back_to_primary()
            self.fallback = None
            with self._lock:
                # No thread is left to ask a busy one again: dropping the
                # reference frees its model once the worker on it is done.
                self._leftover = []
                self._broken = None
            self._outages.forget()
            self.app.transcriber = self.primary
            return
        with self._lock:
            if self._broken is not None and self._broken != _engine_keys(cfg):
                self._broken = None  # a changed fallback engine gets a new try
        view = FallbackConfig(cfg)
        if self.fallback is None or self.fallback.backend != view["backend"]:
            self._retire(self.fallback)
            self.fallback = create_transcriber(view)
        self._outages.forget_changed(self.primary, self.fallback)
        if self._hosted and self._active and self._outages.current is None:
            self._back_to_primary()  # a new key, say: tried by the next take
        self.app.transcriber = self.fallback if self._active else self.primary
        self._start_thread()
        self._poke.set()  # a changed interval or threshold counts from now

    @property
    def _hosted(self) -> bool:
        """Whether a provider's outage is what the switch is about, and not
        the graphics memory."""
        return cloud_providers.is_cloud(self.primary.backend)

    def _back_to_primary(self) -> None:
        """Forget why the fallback engine ran, whatever the app is doing."""
        self._retire(self.fallback)
        self._active = False
        with self._lock:
            self._switch = Switch()
            self.reading = None
            self.problem = None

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
        outage = self._outages.current
        with self._lock:
            reading, broken = self.reading, self._broken is not None
        if want_fallback and broken:
            return False
        if self._hosted:
            if not broken and want_fallback != (outage is not None):
                return False  # asked for before the provider answered, or failed again
        elif want_fallback and (
            outage is not None or reading is None or reading.percent < threshold(self.app.cfg)
        ):
            return False  # asked for at a usage that is gone by now
        old, new = (
            (self.primary, self.fallback) if want_fallback else (self.fallback, self.primary)
        )
        was_loaded = _is_loaded(old)
        self.app.transcriber = new
        self._active = want_fallback
        if want_fallback and not self._hosted:
            # Settings' test copy of the main model takes as much of the card
            # as the model itself (#534). With both going at once the drop in
            # usage is no measure of the main model alone — the switch keeps
            # what it learned before. Nothing to free on the way back: a test
            # while the fallback engine runs gives its copy up when it ends.
            copy_leaves = self.app.unload_test_copy()
            with self._lock:
                self._switch.switched(reading.percent, was_loaded and not copy_leaves)
        self._retire(old)
        if self._hosted:
            if want_fallback or broken:
                # `stand_in` or `take_failed` said why already.
                log.info("switched to the %s engine", "fallback" if want_fallback else "main")
                return True
            message = f"{_provider(new)} answers again — back on the main engine."
        elif want_fallback:
            message = (
                f"Graphics memory is {reading.percent:.0f} % full — transcribing with the "
                f"fallback engine ({describe_transcriber(self.fallback)}) "
                "until it frees up."
            )
        elif broken or outage is not None:
            return True  # `take_failed` or `stand_in` said why already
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
        whose model did not load fails every take for as long as the main one
        cannot be used, so the app goes back to the main engine, says so once
        and leaves the fallback engine off until it is changed in Settings. A
        model that loaded and then failed one take is no reason to."""
        transcriber = self.app.transcriber if transcriber is None else transcriber
        if self.fallback is None or transcriber is not self.fallback:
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
        self.app.post(EVENT, False)
        self._poke.set()  # refused while the take runs: the thread asks again

    def stand_in(self, exc: BaseException, transcriber):
        """A take failed on `transcriber` — on that take's thread. When that is
        a hosted engine, the engine that transcribes the take instead, with the
        user told so; None when there is none, or the failure is another one.

        A provider that does not answer, or does not accept the key, fails the
        next take as well: the app stays off it until it answers again. One
        that refused this recording is asked for the next one as usual. When
        the hosted engine is the fallback of a local one, the main engine is
        what stands in."""
        other = self._other(transcriber) if isinstance(exc, CloudError) else None
        if other is None:
            return None
        name = "the main engine"
        if other is not self.primary:
            name = f"the fallback engine ({describe_transcriber(other)})"
        # A save during the take may have changed what the provider is reached
        # with: the failure says nothing about the new settings then.
        if (exc.outage or exc.kind == KEY) and transcriber.used == transcriber.settings():
            outage = self._outages.begin(transcriber, exc, retry_interval(self.app.cfg))
            until = "the key is changed in Settings" if exc.kind == KEY else "it answers again"
            message = f"{outage.reason()} — transcribing with {name} until {until}."
            self._poke.set()  # the switch itself follows once the take is over
        else:
            message = f"{exc}. This recording is transcribed with {name}."
            log.warning("%s", message)
        self.app.notify(message)
        return other

    def engine_for_take(self, transcriber):
        """The engine a take that is about to run on `transcriber` runs on: the
        other one when that one is known not to answer. The switch waits for
        the app to be idle, which a quick next recording can be ahead of."""
        outage = self._outages.current
        if outage is None or outage.transcriber is not transcriber:
            return transcriber
        return self._other(transcriber) or transcriber

    def _other(self, transcriber):
        """What stands in for the hosted engine `transcriber`, or None: the
        fallback engine for the main one, and a local main engine for the
        fallback one. Two hosted engines have nothing behind the second."""
        with self._lock:
            broken = self._broken is not None
        if self.fallback is None:
            return None
        if transcriber is self.primary:
            return None if broken else self.fallback
        return self.primary if transcriber is self.fallback and not self._hosted else None

    def take_worked(self, transcriber) -> None:
        """A take was transcribed by `transcriber` — any thread."""
        self._outages.worked(transcriber)

    @property
    def waiting(self) -> bool:
        """Whether a provider is being waited for (`ask_now` has a use)."""
        return self._outages.current is not None

    def ask_now(self) -> None:
        """Ask the provider that did not answer right away, not when due."""
        self._outages.ask_now()
        self._poke.set()

    def stop(self) -> None:
        """End the check thread — on quit."""
        self._stop_thread()

    def status_text(self) -> str:
        """What the Engine page shows under the fallback settings."""
        if not enabled(self.app.cfg):
            return "Off."
        outage = self._outages.current
        engine = "Fallback engine" if self._active else "Main engine"
        broken = ""
        if self._broken is not None:
            broken = " The fallback engine could not load; change it to try again."
        if self._hosted:
            since = f"{outage.since_text()}. " if outage is not None else ""
            return f"{since}{engine} active.{broken}"
        with self._lock:
            reading, problem = self.reading, self.problem
        if problem:
            return f"Cannot read the graphics memory: {problem}. The main engine stays active."
        if reading is None:
            return "Waiting for the first reading…"
        total = reading.total / 1024**3
        text = (
            f"Graphics memory: {reading.percent:.0f} % of {total:.1f} GB in use — "
            f"{engine.lower()} active.{broken}"
        )
        if outage is not None:
            text += f" {outage.since_text()}."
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
            target=self._run, args=(self._stop, self._poke), name="fallback-check", daemon=True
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
                log.exception("the check for the fallback engine failed")
            poke.wait(self._pause())
            poke.clear()

    def _pause(self) -> float | None:
        """Seconds until the next `tick`; None for "not before it is poked"."""
        if not self._hosted:
            return interval(self.app.cfg)
        outage = self._outages.current
        if self._leftover or self._active != (outage is not None and self._broken is None):
            return _PENDING_S  # a running take holds something up
        return None if outage is None else outage.seconds_left()

    def tick(self) -> None:
        """One look: at the provider that did not answer, if it is time to ask
        it again, and at the graphics memory if the main engine is a local one.
        Asks the main thread for a switch if one is due, and retries the
        unloads that were refused."""
        self._outages.check()
        if self._hosted:
            want = self._outages.current is not None and self._broken is None
            if want != self._active:
                self.app.post(EVENT, want)
            self._retry_unloads()
            return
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
        if self._broken is not None or self._outages.current is not None:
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
    view = FallbackConfig(cfg)
    connection = cloud_providers.connection(cfg, view["backend"])
    return (*(view[key] for key in ENGINE_KEYS), tuple(sorted(connection.items())))


def _provider(transcriber) -> str:
    return cloud_providers.provider_name(transcriber.backend)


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
