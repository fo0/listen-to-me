"""A hosted engine that does not answer, and the wait until it does (#567).

`OutageWatch` remembers it, so that no further take runs into it, and asks from
time to time whether it is back. The question is the provider's list of models:
it carries no recording and costs nothing. It is asked only during an outage —
as long as takes work, nobody but them talks to the provider.

A provider can list its models and still refuse to transcribe (a used-up quota,
a proxy whose upstream is down). The next take then finds that out, and the wait
doubles until one works again, so the app does not jump to and fro every minute.

Qt-free. `engine_fallback.EngineFallback` owns the watch and acts on it.
"""

from __future__ import annotations

import logging
import threading
import time

from . import cloud_providers
from .cloud_client import BUSY, KEY, REJECTED, CloudError

log = logging.getLogger(__name__)

_LONGEST_WAIT_S = 1800.0

# (now, since a time) — completed by the provider's name in front.
_WORDS = {
    BUSY: ("is at its limit for this key", "has been at its limit since"),
    KEY: ("did not accept the API key", "has not accepted the API key since"),
}
_NO_ANSWER = ("does not answer", "has not answered since")


class Outage:
    """One hosted engine that failed, and when it is asked again."""

    def __init__(self, transcriber, kind: str, wait: float):
        self.transcriber = transcriber
        self.settings = _settings(transcriber)
        self.kind = kind
        self.since = time.time()
        self.wait = wait
        self.due = time.monotonic() + wait

    @property
    def provider(self) -> str:
        return cloud_providers.provider_name(self.transcriber.backend)

    def seconds_left(self) -> float:
        return max(0.0, self.due - time.monotonic())

    def reason(self) -> str:
        """"OpenAI does not answer"."""
        return f"{self.provider} {_WORDS.get(self.kind, _NO_ANSWER)[0]}"

    def since_text(self) -> str:
        """"OpenAI has not answered since 14:05"."""
        at = time.strftime("%H:%M", time.localtime(self.since))
        return f"{self.provider} {_WORDS.get(self.kind, _NO_ANSWER)[1]} {at}"


class OutageWatch:
    """At most one outage at a time: of the engine that would be the active one
    otherwise. Called by the worker of a take, the check thread and the main
    thread."""

    def __init__(self):
        self.current: Outage | None = None
        self._in_a_row = 0  # outages since the last take a hosted engine did
        self._lock = threading.Lock()

    def begin(self, transcriber, exc: CloudError, wait: float) -> Outage:
        """`transcriber` just failed a take with `exc`; ask again in `wait`
        seconds, or later when it came back and failed again before."""
        with self._lock:
            wait = min(wait * 2 ** min(self._in_a_row, 10), max(wait, _LONGEST_WAIT_S))
            self._in_a_row += 1
            self.current = outage = Outage(transcriber, exc.kind, wait)
        log.warning("%s — asking again in %.0f s", exc, wait)
        return outage

    def worked(self) -> None:
        """A hosted engine did a take: the next outage starts from the front."""
        with self._lock:
            self._in_a_row = 0

    def forget(self) -> None:
        with self._lock:
            self.current = None
            self._in_a_row = 0

    def forget_changed(self, *engines) -> None:
        """Drop an outage that says nothing about `engines`, the ones in use,
        any more: replaced, or with a new key, address or model."""
        outage = self.current
        if outage is None:
            return
        known = any(engine is outage.transcriber for engine in engines)
        if not known or _settings(outage.transcriber) != outage.settings:
            self.forget()

    def ask_now(self) -> None:
        with self._lock:
            if self.current is not None:
                self.current.due = 0.0

    def check(self) -> None:
        """Ask the provider if it is time to — on the check thread, since this
        waits for the answer. An answer ends the outage."""
        outage = self.current
        if outage is None or outage.seconds_left() > 0:
            return
        try:
            outage.transcriber.ping()
        except CloudError as exc:
            # A server that refuses the question is there again.
            if exc.kind != REJECTED:
                log.debug("still no use: %s", exc)
                with self._lock:
                    outage.kind = exc.kind
                    outage.due = time.monotonic() + outage.wait
                return
        log.info("%s answers again", outage.provider)
        with self._lock:
            if self.current is outage:  # a save may have ended it meanwhile
                self.current = None


def _settings(transcriber) -> tuple:
    """What a hosted engine is reached with."""
    cfg, backend = transcriber.cfg, transcriber.backend
    return (backend, cloud_providers.connection(cfg, backend), str(cfg["cloud_model"] or ""))
