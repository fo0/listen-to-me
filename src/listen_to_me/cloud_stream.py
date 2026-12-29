"""One open connection to a hosted speech-to-text model: the recording goes out
while it is still being made, and its text comes back meanwhile (ADR-0016).

`Stream` is one turn over one WebSocket: `open`, `send` as often as there is
audio, `finish` for the final text, `close`. Two dialects (`cloud_dialects`):
OpenAI's realtime transcription, which LiteLLM passes on, and Google's Live API.
`cloud_socket` is the connection itself, with the rules for where it goes.

Here are the limits, too: a server that is slow, silent or never done talking
costs neither the take nor the app. Everything runs on the thread that calls. Qt
delivers what arrived while `pump` runs its event loop there.
"""

from __future__ import annotations

import json
import logging
import threading
import time
from collections.abc import Callable

from . import cloud_client, cloud_providers
from .audio import SAMPLE_RATE
from .cloud_dialects import dialect
from .cloud_errors import REJECTED, CloudError, GivenUp, TimedOut, secrets_of, unexpected
from .cloud_socket import Line

log = logging.getLogger(__name__)

BLOCK = SAMPLE_RATE // 10  # samples in one message
# The shortest turn. OpenAI refuses one below a tenth of a second, and exactly that
# is a sample short of it once it is resampled.
SHORTEST = BLOCK * 11 // 10
_SLICE_S = 0.1  # how often a wait asks whether anybody still wants the text
# How long to wait for the word that the session is as asked for. LiteLLM may
# not pass it on, and what a server refuses comes back at once.
_ACCEPT_S = 2.0
_MAX_WAITING_BYTES = 1024 * 1024  # of a recording handed to Qt and not sent yet
# Far more than anybody can say in the five minutes a turn lasts.
_MAX_TEXT_CHARS = 100_000
_MAX_MESSAGES = 50_000

_closing = threading.Event()
_changed = threading.Condition()
_open: set[Stream] = set()


def shut_down(patience: float = 2.0) -> None:
    """End every connection, each on its own thread, and wait until they are
    gone: Qt is taken down next (`App._quit`)."""
    _closing.set()
    with _changed:
        if not _changed.wait_for(lambda: not _open, patience):
            log.warning("quitting while a connection to a cloud engine is still open")


class Stream:
    """One turn. Everything but the constructor may raise `CloudError`, and
    `GivenUp` as soon as `wanted` says no. `within` is how long the server may
    stay silent, as for a request."""

    def __init__(
        self, provider: str, conn: dict, model: str, *, within: float,
        language: str = "", prompt: str = "", wanted: Callable[[], bool] = lambda: True,
    ):  # fmt: skip
        self._key, self._within, self._wanted = conn.get("api_key") or "", within, wanted
        self._who = who = cloud_providers.provider_name(provider)
        secrets = (*secrets_of(provider, conn), *cloud_client.quotable(prompt))
        self._dialect = dialect(provider, who, secrets, model, language, prompt)
        self._line = Line(provider, conn, who, secrets)
        self._messages = 0
        self._sent = 0  # samples
        self._blocked = 0.0  # seconds spent waiting for the line to take them

    @property
    def text(self) -> str:
        """What is understood so far."""
        return cloud_client._spoken(self._dialect.text)

    @property
    def leaving(self) -> bool:
        """Whether the server has announced that it closes the connection."""
        return self._dialect.leaving

    # -------------------------------------------------------------- the turn

    def open(self) -> None:
        """Connect and agree on the session; returns once audio can go out."""
        with _changed:
            _open.add(self)
        if _closing.is_set():
            raise GivenUp
        connect = max(2 * cloud_client._MIN_CONNECT_S, self._within)
        said = self._dialect
        self._line.open(said.path, said.signature(self._key) if self._key else None)
        self._wait(lambda: self._line.connected, connect)
        self._say(said.greeting())
        if said.always_accepts:
            self._wait(lambda: said.accepted, max(_ACCEPT_S, self._within))
        else:
            self._wait(lambda: said.accepted, _ACCEPT_S, required=False)
        for message in said.beginning():
            self._say(message)

    def send(self, audio) -> None:
        """Hand over the next samples of the recording."""
        for at in range(0, len(audio), BLOCK):
            block = audio[at : at + BLOCK]
            self._say(self._dialect.audio(block))
            self._sent += len(block)
            if self._line.waiting > _MAX_WAITING_BYTES:
                self._drain(_MAX_WAITING_BYTES // 2)

    def finish(self) -> str:
        """End the turn and wait for its final text."""
        if self._sent < SHORTEST:
            return ""
        self._say(self._dialect.ending())
        self._drain(0)
        self._wait(
            lambda: self._dialect.done or (self._line.broken and self._dialect.settled),
            self._within + self._sent / SAMPLE_RATE / 4,
        )
        return self.text

    def close(self) -> None:
        """Hang up, at any time. With a goodbye once everything is through."""
        try:
            self._line.hang_up(goodbye=self._dialect.settled)
        finally:
            with _changed:
                _open.discard(self)
                _changed.notify_all()

    def pump(self, seconds: float, until_sent: bool = False) -> None:
        """Let the connection work until something arrived, `seconds` at most."""
        until = time.monotonic() + seconds
        inbox = self._line.inbox
        if not inbox and not self._line.broken:
            self._line.work(seconds, until_sent)
        while inbox:
            self._hear(inbox.popleft())
            # A server that talks without end must not keep this from the rest.
            if time.monotonic() >= until or self._unwanted():
                break
        # Even the answers to its pings pile up at a server that reads nothing.
        if self._line.waiting > 2 * _MAX_WAITING_BYTES:
            raise TimedOut(f"{self._who} took the recording too slowly")
        self._check()

    def _hear(self, raw: str | bytes) -> None:
        self._messages += 1
        message = cloud_client._parsed(raw)
        if not isinstance(message, dict):
            raise unexpected(self._who)
        self._dialect.take(message)
        if self._dialect.size > _MAX_TEXT_CHARS or self._messages > _MAX_MESSAGES:
            raise CloudError(f"{self._who} sent more text than anybody can say", REJECTED)

    # ------------------------------------------------------------- the waits

    def _unwanted(self) -> bool:
        return _closing.is_set() or not self._wanted()

    def _check(self) -> None:
        if self._unwanted():
            raise GivenUp
        # Not before its last words are read: they say why it ended.
        if self._line.broken and not self._line.inbox and not self._dialect.settled:
            raise self._line.failure()

    def _wait(self, ready: Callable[[], bool], seconds: float, required: bool = True) -> None:
        deadline = time.monotonic() + seconds
        self._check()
        while not ready():
            left = deadline - time.monotonic()
            if left <= 0:
                if required:
                    raise TimedOut(f"{self._who} did not answer in time")
                return
            self.pump(min(left, _SLICE_S))

    def _drain(self, limit: int) -> None:
        """Wait until no more than `limit` bytes are left to send. A line that
        takes nothing for as long as a server may stay silent is dead, and one
        that needs longer than the recording is too slow."""
        began = moved = time.monotonic()
        left = self._line.waiting
        try:
            while left > limit:
                self.pump(_SLICE_S, until_sent=True)
                now, waiting = time.monotonic(), self._line.waiting
                if waiting < left:
                    moved = now
                left = waiting
                blocked = self._blocked + now - began
                if now - moved > self._within or (
                    blocked > self._within + self._sent / SAMPLE_RATE
                ):
                    raise TimedOut(f"{self._who} took the recording too slowly")
        finally:
            self._blocked += time.monotonic() - began

    def _say(self, message: dict) -> None:
        self._line.say(json.dumps(message))
