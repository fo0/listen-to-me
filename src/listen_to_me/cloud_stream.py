"""One open connection to a hosted speech-to-text model: the recording goes out
while it is still being made, and its text comes back meanwhile (ADR-0016).

`Stream` is one turn over one WebSocket: `open`, `send` as often as there is
audio, `finish` for the final text, `close`. Two dialects: OpenAI's realtime
transcription, which LiteLLM passes on, and Google's Live API.

The rules of `cloud_client` hold here, too: the audio goes to the configured
server and nowhere else (Qt follows no redirect in a handshake), no proxy is
asked for a server on this PC, no error carries the API key. Google keeps the
audio of a session that can be resumed, so resumption is never asked for.

Everything runs on the thread that calls. Qt delivers what arrived while
`pump` runs its event loop there, and `close` takes every Qt object down on
that thread: one left to the garbage collector could go on any other, which
ends in a crash. Qt is imported by the first connection.
"""

from __future__ import annotations

import base64
import json
import logging
import os
import re
import threading
import time
from collections import deque
from collections.abc import Callable
from urllib.parse import unquote, urlsplit

from . import cloud_client, cloud_providers, netutil
from .audio import SAMPLE_RATE
from .cloud_client import REJECTED, UNREACHABLE, CloudError
from .cloud_dialects import dialect, meaning, refused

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
_MAX_MESSAGE_BYTES = 4 * 1024 * 1024
_MAX_TEXT_CHARS = 500_000


class GivenUp(Exception):
    """Nobody wants the text any more: the take was cancelled, live text was
    switched off in the middle of it, or the app quits."""


class TimedOut(CloudError):
    """The provider used up the time it has. To ask it again at once would cost
    the user the same wait once more."""

    def __init__(self, message: str):
        super().__init__(message, UNREACHABLE)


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
        self._provider, self._conn, self._within = provider, conn, within
        self._who = cloud_providers.provider_name(provider)
        self._secrets = cloud_client.secrets_of(provider, conn)
        self._wanted = wanted
        self._dialect = dialect(provider, self._who, self._secrets, model, language, prompt)
        self._loop = self._timer = self._socket = None
        self._inbox: deque = deque()
        self._connected = self._untrusted = self._draining = False
        self._broken: tuple[str, int, str] | None = None  # error, close code, reason
        self._began = 0.0  # when the connection was asked for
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
        try:
            request = self._prepare()
        except CloudError:
            raise
        except Exception as exc:
            text = netutil.describe_traceback(exc, self._secrets)
            log.debug("could not prepare the connection:\n%s", text)
            reason = netutil.describe_error(exc, self._secrets)
            kind = REJECTED if isinstance(exc, ValueError) else UNREACHABLE
            raise CloudError(f"{self._who}: {reason}", kind) from None
        self._began = time.monotonic()
        self._socket.open(request)
        self._wait(lambda: self._connected, connect)
        self._say(self._dialect.greeting())
        if self._dialect.always_accepts:
            self._wait(lambda: self._dialect.accepted, max(_ACCEPT_S, self._within))
        else:
            self._wait(lambda: self._dialect.accepted, _ACCEPT_S, required=False)
        for message in self._dialect.beginning():
            self._say(message)

    def send(self, audio) -> None:
        """Hand over the next samples of the recording."""
        for at in range(0, len(audio), BLOCK):
            block = audio[at : at + BLOCK]
            self._say(self._dialect.audio(block))
            self._sent += len(block)
            if self._socket.bytesToWrite() > _MAX_WAITING_BYTES:
                self._drain(_MAX_WAITING_BYTES // 2)

    def finish(self) -> str:
        """End the turn and wait for its final text."""
        if self._sent < SHORTEST:
            return ""
        self._say(self._dialect.ending())
        self._drain(0)
        self._wait(
            lambda: self._dialect.done or (self._broken is not None and self._dialect.settled),
            self._within + self._sent / SAMPLE_RATE / 4,
        )
        return self.text

    def close(self) -> None:
        """Hang up, at any time: what was not sent yet stays here."""
        import shiboken6

        try:
            if self._socket is not None:
                if self._dialect.settled and self._broken is None:
                    self._socket.close()  # says goodbye; everything is through
                self._socket.abort()
        finally:
            for thing in (self._socket, self._timer, self._loop):
                if thing is not None:
                    shiboken6.delete(thing)
            self._socket = self._timer = self._loop = None
            with _changed:
                _open.discard(self)
                _changed.notify_all()

    def pump(self, seconds: float) -> None:
        """Let the connection work until something arrived, `seconds` at most."""
        if not self._inbox and self._broken is None:
            self._timer.start(max(1, int(seconds * 1000)))
            self._loop.exec()
            self._timer.stop()
        while self._inbox:
            message = cloud_client._parsed(self._inbox.popleft())
            if not isinstance(message, dict):
                raise cloud_client.unexpected(self._who)
            self._dialect.take(message)
            if len(self._dialect.text) > _MAX_TEXT_CHARS:
                raise CloudError(f"{self._who} sent more text than anybody can say", REJECTED)
        self._check()

    # ------------------------------------------------------------- the waits

    def _check(self) -> None:
        if _closing.is_set() or not self._wanted():
            raise GivenUp
        if self._broken is not None and not self._dialect.settled:
            raise self._failure(*self._broken)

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
        left = self._socket.bytesToWrite()
        self._draining = True
        try:
            while left > limit:
                self.pump(_SLICE_S)
                now, waiting = time.monotonic(), self._socket.bytesToWrite()
                if waiting < left:
                    moved = now
                left = waiting
                blocked = self._blocked + now - began
                if now - moved > self._within or (
                    blocked > self._within + self._sent / SAMPLE_RATE
                ):
                    raise TimedOut(f"{self._who} took the recording too slowly")
        finally:
            self._draining = False
            self._blocked += time.monotonic() - began

    def _say(self, message: dict) -> None:
        self._socket.sendTextMessage(json.dumps(message))

    # ------------------------------------------------------- the connection

    def _prepare(self):
        """The Qt objects, on this thread, and the request to connect with."""
        from PySide6.QtCore import QEventLoop, QTimer, QUrl
        from PySide6.QtNetwork import QNetworkRequest
        from PySide6.QtWebSockets import QWebSocket

        base = cloud_providers.base_url(self._provider, self._conn)
        typed, _, host = urlsplit(base).netloc.rpartition("@")
        behind = base.partition("://")[2][len(urlsplit(base).netloc):]
        secure = base.lower().startswith("https")
        address = f"{host}{behind}{self._dialect.path}"
        url = QUrl(f"{'wss' if secure else 'ws'}://{address}")
        if not url.isValid():
            raise CloudError(f"{self._who}: the server address is not a usable URL", REJECTED)
        request = QNetworkRequest(url)
        key = self._conn.get("api_key") or ""
        if key:
            name, value = self._dialect.signature(key)
            request.setRawHeader(name, value.encode("latin-1"))
        elif typed:
            user, _, password = typed.partition(":")
            login = f"{unquote(user)}:{unquote(password)}".encode("latin-1", "replace")
            request.setRawHeader(b"Authorization", b"Basic " + base64.b64encode(login))

        # The loop first: it brings the event dispatcher a plain thread lacks.
        self._loop, self._timer = QEventLoop(), QTimer()
        self._timer.setSingleShot(True)
        self._timer.timeout.connect(self._loop.quit)
        self._socket = socket = QWebSocket()
        socket.setMaxAllowedIncomingMessageSize(_MAX_MESSAGE_BYTES)
        socket.setMaxAllowedIncomingFrameSize(_MAX_MESSAGE_BYTES)
        if cloud_providers.on_this_pc(self._provider, self._conn):
            socket.setProxy(_direct())
        else:
            socket.setProxy(_proxy(f"{'https' if secure else 'http'}://{address}", self._who))
        if secure:
            socket.setSslConfiguration(_tls())
        socket.connected.connect(self._on_connected)
        socket.textMessageReceived.connect(self._on_text)
        socket.binaryMessageReceived.connect(self._on_binary)
        socket.bytesWritten.connect(self._on_written)
        socket.sslErrors.connect(self._on_untrusted)
        socket.errorOccurred.connect(self._on_broken)
        socket.disconnected.connect(self._on_broken)
        return request

    # Called by Qt in the middle of `pump`: they only note what happened.

    def _on_connected(self) -> None:
        self._connected = True
        self._loop.quit()

    def _on_text(self, message: str) -> None:
        self._inbox.append(message)
        self._loop.quit()

    def _on_binary(self, message) -> None:
        self._inbox.append(bytes(message.data()))
        self._loop.quit()

    def _on_written(self, _count: int) -> None:
        if self._draining:
            self._loop.quit()

    def _on_untrusted(self, _errors) -> None:
        self._untrusted = True  # and Qt ends the connection for it

    def _on_broken(self, _error=None) -> None:
        if self._broken is None:
            socket = self._socket
            self._broken = (socket.errorString(), socket.closeCode().value, socket.closeReason())
        self._loop.quit()

    def _failure(self, error: str, code: int, reason: str) -> CloudError:
        """The `CloudError` for a connection that ended by itself."""
        shown = netutil.redact(f"{error} ({code} {reason})", self._secrets)
        log.debug("the connection to %s ended: %s", self._who, shown)
        if not self._connected:
            # Qt has no field for the answer to the handshake, only its text.
            answer = re.search(r"http status code: (\d{3})", error)
            if answer is not None and int(answer[1]) >= 300:
                return cloud_client.refused_status(self._who, int(answer[1]), "", self._secrets)
            if "WWW-Authenticate" in error or "requires authentication" in error:
                return cloud_client.refused_status(self._who, 401, "", self._secrets)
            if re.search("processHandshake|handshake request", error):
                return cloud_client.unexpected(self._who)
            text = f"{self._who}: {self._no_way(error)}"
            # The system gives up on a dead host by itself, perhaps before `open`.
            if time.monotonic() - self._began > cloud_client._MIN_CONNECT_S:
                return TimedOut(text)
            return CloudError(text, UNREACHABLE)
        if reason:
            # 1007 and 1008 are about what was sent, the others about the server.
            kind = meaning(reason) or (REJECTED if code in (1007, 1008) else UNREACHABLE)
            return refused(self._who, kind, reason, self._secrets)
        return CloudError(f"{self._who} closed the connection", UNREACHABLE)

    def _no_way(self, error: str) -> str:
        """The sentence a request gets that did not reach the server either."""
        try:
            from requests import exceptions
        except ImportError:
            return netutil.describe_error(OSError(error), self._secrets)
        kind = exceptions.SSLError if self._untrusted else exceptions.ConnectionError
        return netutil.describe_error(kind(error), self._secrets)


# ---------------------------------------------------------------- the way out


def _direct():
    from PySide6.QtNetwork import QNetworkProxy

    return QNetworkProxy(QNetworkProxy.ProxyType.NoProxy)


def _proxy(url: str, who: str):
    """The proxy `requests` takes for `url`: Qt has a way of its own to find
    one, and the same server must not be reached by two."""
    from PySide6.QtNetwork import QNetworkProxy
    from requests.utils import get_environ_proxies, select_proxy

    found = select_proxy(url, get_environ_proxies(url))
    if not found:
        return _direct()
    parts = urlsplit(found if "://" in found else f"http://{found}")
    kinds = {
        "http": (QNetworkProxy.ProxyType.HttpProxy, 80),
        "socks5": (QNetworkProxy.ProxyType.Socks5Proxy, 1080),
        "socks5h": (QNetworkProxy.ProxyType.Socks5Proxy, 1080),
    }
    if parts.scheme not in kinds:
        raise CloudError(
            f"{who}: this model cannot be reached through a proxy with an "
            f"{parts.scheme}:// address",
            REJECTED,
        )
    kind, port = kinds[parts.scheme]
    return QNetworkProxy(
        kind, parts.hostname or "", parts.port or port,
        unquote(parts.username or ""), unquote(parts.password or ""),
    )  # fmt: skip


def _tls():
    """Certificates checked as for a request: not at all while the switch for
    corporate proxies is on, else also against the bundle `requests` is told
    of by its variables."""
    from PySide6.QtNetwork import QSsl, QSslConfiguration, QSslSocket

    config = QSslConfiguration.defaultConfiguration()
    if not netutil.verify():
        config.setPeerVerifyMode(QSslSocket.PeerVerifyMode.VerifyNone)
        return config
    config.setPeerVerifyMode(QSslSocket.PeerVerifyMode.VerifyPeer)
    bundle = os.environ.get("REQUESTS_CA_BUNDLE") or os.environ.get("CURL_CA_BUNDLE")
    if bundle:
        from PySide6.QtNetwork import QSslCertificate

        files = [bundle]
        if os.path.isdir(bundle):
            files = [os.path.join(bundle, name) for name in sorted(os.listdir(bundle))]
        for file in files:
            config.addCaCertificates(
                file, QSsl.EncodingFormat.Pem, QSslCertificate.PatternSyntax.FixedString
            )
    return config
