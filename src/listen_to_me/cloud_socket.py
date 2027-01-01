"""The way of a live connection to a hosted provider (`cloud_stream`): which
address it goes to and through which proxy, whom it trusts, and what becomes of
the answer to its handshake (ADR-0016).

The rules of `cloud_client` hold here, too: the audio goes to the configured
server and nowhere else (Qt follows no redirect in a handshake), no proxy is
asked for a server on this PC, no error carries the API key.

And one of its own. Qt answers a 401 by itself: to "NTLM" or "Negotiate" with the
login of the Windows user, which any server could ask for. That cannot be switched
off, so Qt does not get to see the answer to the handshake before `_judge` has
found it to be an agreement. A proxy that asks for such a login does get it: it is
the one the system names, and every browser on the PC does the same.

A `Line` is created, used and hung up on one thread. Qt is imported by the first.
"""

from __future__ import annotations

import base64
import functools
import logging
import os
import re
import time
from collections import deque
from urllib.parse import unquote, urlsplit

from . import cloud_client, cloud_providers, netutil
from .cloud_dialects import meaning, refused
from .cloud_errors import (
    REJECTED,
    UNREACHABLE,
    CloudError,
    TimedOut,
    one_line,
    refused_status,
    unexpected,
)

log = logging.getLogger(__name__)

_HANDSHAKE_TICK_S = 0.005  # how often the answer to the handshake is looked for
_STATUS_BYTES = 13  # "HTTP/1.1 101" and what follows
_GOODBYE_BYTES = 16 * 1024
_MAX_MESSAGE_BYTES = 4 * 1024 * 1024


class Line:
    """One WebSocket with its event loop: what came in is in `inbox`."""

    def __init__(self, provider: str, conn: dict, who: str, secrets: tuple[str, ...]):
        self._provider, self._conn = provider, conn
        self._who, self._secrets = who, secrets
        self._loop = self._timer = self._socket = None
        self._tcp = None  # what Qt reads from, until the handshake is answered
        self._gate = None  # what hears that the connection stands
        self._held = False  # whether it is kept from reading
        self._status: int | None = None  # of that answer
        self._began = 0.0
        self._untrusted = self._draining = False
        self._broken: tuple[str, int, str] | None = None  # error, close code, reason
        self.connected = False
        self.inbox: deque = deque()

    @property
    def broken(self) -> bool:
        return self._broken is not None

    @property
    def waiting(self) -> int:
        """Bytes handed over and not sent yet."""
        return self._socket.bytesToWrite()

    def open(self, path: str, signature: tuple[bytes, str] | None) -> None:
        """Ask for the connection: `connected` or `broken` once it is decided."""
        try:
            self._prepare(path, signature)
        except CloudError:
            raise
        except Exception as exc:
            text = netutil.describe_traceback(exc, self._secrets)
            log.debug("could not prepare the connection:\n%s", text)
            reason = netutil.describe_error(exc, self._secrets)
            kind = REJECTED if isinstance(exc, ValueError) else UNREACHABLE
            raise CloudError(f"{self._who}: {reason}", kind) from None

    def work(self, seconds: float, until_sent: bool = False) -> None:
        """Let the connection work until something arrived, or with
        `until_sent` until something went out, `seconds` at most."""
        if self._held:
            seconds = min(seconds, _HANDSHAKE_TICK_S)
        self._draining = until_sent
        self._timer.start(max(1, int(seconds * 1000)))
        self._loop.exec()
        self._timer.stop()
        if self._held:
            self._judge()

    def say(self, text: str) -> None:
        self._socket.sendTextMessage(text)

    def hang_up(self, goodbye: bool) -> None:
        """At any time: what was not sent yet stays here. Takes every Qt object
        down on this thread: one left to the garbage collector could go on any
        other, which ends in a crash."""
        import shiboken6

        try:
            if self._socket is not None:
                if goodbye and not self.broken:
                    self._socket.close()
                self._socket.abort()
        finally:
            for thing in (self._socket, self._gate, self._timer, self._loop):
                if thing is not None:
                    shiboken6.delete(thing)
            self._socket = self._gate = self._timer = self._loop = self._tcp = None
            self._held = False

    def failure(self) -> CloudError:
        """The `CloudError` for a connection that ended by itself."""
        error, code, reason = self._broken
        shown = one_line(f"{error} ({code} {reason})", self._secrets)
        log.debug("the connection to %s ended: %s", self._who, shown)
        if not self.connected:
            if self._status is None:
                text = f"{self._who}: {self._no_way(error)}"
                # The system gives up on a dead host by itself, perhaps before `Stream`.
                if time.monotonic() - self._began > cloud_client._MIN_CONNECT_S:
                    return TimedOut(text)
                return CloudError(text, UNREACHABLE)
            if self._status >= 300:
                return refused_status(self._who, self._status, "", self._secrets)
            return unexpected(self._who)
        if reason:
            # 1007 and 1008 are about what was sent, the others about the server.
            kind = meaning(reason) or (REJECTED if code in (1007, 1008) else UNREACHABLE)
            return refused(self._who, kind, reason, self._secrets)
        return CloudError(f"{self._who} closed the connection", UNREACHABLE)

    # ------------------------------------------------------------- the opening

    def _prepare(self, path: str, signature: tuple[bytes, str] | None) -> None:
        from PySide6.QtCore import QEventLoop, Qt, QTimer, QUrl
        from PySide6.QtNetwork import QNetworkRequest, QSslSocket, QTcpSocket
        from PySide6.QtWebSockets import QWebSocket

        base = cloud_providers.base_url(self._provider, self._conn)
        # Host and path from one reading: `urlsplit` drops the line break of a
        # pasted address, and a second look at the raw text found another host.
        parts = urlsplit(base)
        typed, _, host = parts.netloc.rpartition("@")
        secure = parts.scheme == "https"
        address = f"{host}{parts.path}{path}"
        url = QUrl(f"{'wss' if secure else 'ws'}://{address}")
        if cloud_providers._is_broken(base) or not host or not url.isValid():
            raise CloudError(f"{self._who}: the server address is not a usable URL", REJECTED)
        request = QNetworkRequest(url)
        if signature is not None:
            name, value = signature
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
        else:  # so that the end of the connection waits behind it, too
            socket.setReadBufferSize(_STATUS_BYTES)
        socket.connected.connect(self._on_connected)
        socket.textMessageReceived.connect(self._on_text)
        socket.binaryMessageReceived.connect(self._on_binary)
        socket.sslErrors.connect(self._on_untrusted)
        socket.errorOccurred.connect(self._on_broken)
        socket.disconnected.connect(self._on_broken)

        self._began = time.monotonic()
        socket.open(request)
        kind, only = QSslSocket if secure else QTcpSocket, Qt.FindChildOption.FindDirectChildrenOnly
        self._tcp = socket.findChild(kind, options=only)
        if self._tcp is None:  # nothing was sent yet
            raise CloudError(f"{self._who}: this version of Qt cannot be used for it", REJECTED)
        socket.bytesWritten.connect(self._on_written)
        # Qt's own slot is the first of the signal and hands the request over.
        # Later is too late: a server may answer before it has read anything.
        self._gate = _gate_class()(self._hold)
        (self._tcp.encrypted if secure else self._tcp.connected).connect(self._gate.shut)
        # A connection to this PC may stand at once.
        if not secure and self._tcp.state() == QTcpSocket.SocketState.ConnectedState:
            self._hold()

    def _hold(self) -> None:
        """The connection stands: from here on Qt hears nothing of what the
        server says, until `_judge` lets it."""
        self._held = True
        self._tcp.blockSignals(True)
        self._loop.quit()  # from here on `work` looks for the answer itself

    def _judge(self) -> None:
        from PySide6.QtNetwork import QAbstractSocket

        tcp = self._tcp
        head = bytes(tcp.peek(_STATUS_BYTES).data())
        gone = tcp.state() != QAbstractSocket.SocketState.ConnectedState
        if len(head) < _STATUS_BYTES:
            if gone:
                self._broken = (tcp.errorString(), 0, "")
            return
        answer = re.fullmatch(rb"HTTP/\d\.\d (\d{3})[ \r]", head)
        self._status = int(answer[1]) if answer else 0
        if self._status != 101:
            self._broken = (f"HTTP status {self._status}", 0, "")
            return
        if gone:
            # Qt takes no agreement from a connection that is over, so the reason
            # the server hung up for is read here, if it is all that it said.
            self.connected = True
            _, _, frame = bytes(tcp.peek(_GOODBYE_BYTES).data()).partition(b"\r\n\r\n")
            code, reason = 0, ""
            if len(frame) >= 4 and frame[0] == 0x88 and 2 <= frame[1] <= 125:
                code = int.from_bytes(frame[2:4], "big")
                reason = frame[4 : 2 + frame[1]].decode("utf-8", "replace")
            self._broken = ("", code, reason)
            return
        self._held = False
        tcp.blockSignals(False)
        self._socket.setReadBufferSize(0)
        tcp.readyRead.emit()

    def _no_way(self, error: str) -> str:
        """The sentence a request gets that did not reach the server either."""
        try:
            from requests import exceptions
        except ImportError:
            return netutil.describe_error(OSError(error), self._secrets)
        kind = exceptions.SSLError if self._untrusted else exceptions.ConnectionError
        return netutil.describe_error(kind(error), self._secrets)

    # Called by Qt in the middle of `work`: they only note what happened.

    def _on_connected(self) -> None:
        self.connected = True
        self._loop.quit()

    def _on_text(self, message: str) -> None:
        self.inbox.append(message)
        self._loop.quit()

    def _on_binary(self, message) -> None:
        self.inbox.append(bytes(message.data()))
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


@functools.cache
def _gate_class():
    """The slot of a Qt object. For any other, PySide adds a connection of its
    own, and Qt writes a warning when it cuts that together with the socket."""
    from PySide6.QtCore import QObject

    class Gate(QObject):
        def __init__(self, shut):
            super().__init__()
            self._shut = shut

        def shut(self) -> None:
            self._shut()

    return Gate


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
    corporate proxies is on, else against the bundle `requests` is told of by
    its variables, and nothing but that."""
    from PySide6.QtNetwork import QSsl, QSslCertificate, QSslConfiguration, QSslSocket

    config = QSslConfiguration.defaultConfiguration()
    if not netutil.verify():
        config.setPeerVerifyMode(QSslSocket.PeerVerifyMode.VerifyNone)
        return config
    config.setPeerVerifyMode(QSslSocket.PeerVerifyMode.VerifyPeer)
    bundle = os.environ.get("REQUESTS_CA_BUNDLE") or os.environ.get("CURL_CA_BUNDLE")
    if bundle:
        files = [bundle]
        if os.path.isdir(bundle):
            files = [os.path.join(bundle, name) for name in sorted(os.listdir(bundle))]
        kind, plain = QSsl.EncodingFormat.Pem, QSslCertificate.PatternSyntax.FixedString
        config.setCaCertificates(
            [found for file in files for found in QSslCertificate.fromPath(file, kind, plain)]
        )
    return config
