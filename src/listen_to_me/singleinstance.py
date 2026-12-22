"""Single-instance guard plus a tiny loopback "show yourself" channel.

Why the guard is no longer the TCP port bind it used to be: on Windows
machines with Hyper-V/WSL/Docker, chunks of the ephemeral port range are
reserved as "administered port exclusions" (`netsh int ipv4 show
excludedportrange`). A bind() inside such a range can fail although nothing
is running — the app then refused to start, silently in a --windowed build —
or, worse, *succeed for several processes at once*, which let several
instances run side by side. Kernel primitives have exact semantics instead:
a named mutex on Windows, an flock()-ed file in the config dir on POSIX.

The loopback socket remains, but only as the channel through which a second
launch tells the running instance to show itself (settings window + overlay
re-assert). Losing the port degrades that ping — never the guard itself.

Qt-free by design so the guard is exercisable by the headless self-test.
"""

from __future__ import annotations

import logging
import os
import socket
import sys
import threading
import time
from collections.abc import Callable
from pathlib import Path
from typing import IO

log = logging.getLogger(__name__)

PORT = 52697  # the former lock port, now only the activate-ping channel
_MUTEX_NAME = "ListenToMe.SingleInstance"
_LOCK_FILENAME = "instance.lock"
# The token identifies our own app on the port: anything else that happens to
# own or probe the port (port scanners, a foreign app) never triggers a ping.
_ACTIVATE_TOKEN = b"LISTEN-TO-ME ACTIVATE\n"
_PING_TIMEOUT = 2.0
_ERROR_ALREADY_EXISTS = 183
_ASFW_ANY = 0xFFFFFFFF


def _set_address_reuse(server: socket.socket) -> None:
    """Address handling for the activation listener — a different option per
    platform, because ``SO_REUSEADDR`` does not mean the same thing on both.

    POSIX: it only lets us re-bind a port that a lingering ``TIME_WAIT`` entry
    from the previous run still holds. Two *live* listeners on the same
    address still collide (that would take ``SO_REUSEPORT``), so this removes
    a restart annoyance and grants nothing else.

    Windows: the very same option is the permissive one — it lets an unrelated
    process bind a port we are already listening on and take our connections
    over. ``SO_EXCLUSIVEADDRUSE`` is the option that expresses "mine alone"
    there, so that is what Windows gets; setting ``SO_REUSEADDR`` instead
    would hand the activation channel to whoever asks for it.

    Best effort by design: a rejected option must not stop the bind, and the
    single-instance guarantee does not rest here at all — the guard is the
    named mutex / ``flock()`` in ``acquire()``, and this socket is only the
    "show yourself" channel.
    """
    try:
        if sys.platform == "win32":
            server.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        else:
            server.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    except (OSError, AttributeError):
        log.debug("could not set the address option on the activation socket", exc_info=True)


def _read_activate_token(conn: socket.socket) -> bool:
    """Read the activation token under one deadline for the whole handshake.

    ``settimeout()`` bounds a single ``recv()``, not the exchange: a peer that
    dribbles one byte just under the timeout renews it on every call and can
    hold the connection open for as long as it cares to. The accept loop is
    deliberately serial — a later launch must not race an earlier one — so a
    single such peer is enough to keep every genuine "show yourself" ping from
    ever being served. Any local process can open that connection, since the
    listener is reachable by everything on the loopback interface.

    An absolute deadline bounds the handshake as a whole instead. A real ping
    writes the token in one ``sendall`` and answers well inside it, so nothing
    about the legitimate path changes.

    Returns True only for the exact token. That exact-match is also what keeps
    a browser from forging a ping at this port on a malicious page's behalf:
    every HTTP request starts with its method and URL, never with our token.
    """
    deadline = time.monotonic() + _PING_TIMEOUT
    data = b""
    while len(data) < len(_ACTIVATE_TOKEN):
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            return False  # out of time — treat it as foreign, not as a ping
        conn.settimeout(remaining)
        try:
            chunk = conn.recv(len(_ACTIVATE_TOKEN) - len(data))
        except TimeoutError:
            return False
        if not chunk:
            break  # peer closed early
        data += chunk
    return data == _ACTIVATE_TOKEN


class SingleInstance:
    """Holds the OS-level claim for the process lifetime and (optionally)
    serves activation pings from later launches."""

    def __init__(self, port: int, mutex_handle: int | None = None, lock_file: IO | None = None):
        self._port = port
        self._mutex = mutex_handle  # Windows: kernel mutex HANDLE
        self._lock_file = lock_file  # POSIX: open + flock()-ed file object
        self._server: socket.socket | None = None

    def start_server(self, on_activate: Callable[[], None]) -> int | None:
        """Listen for activation pings from later launches.

        `on_activate` runs on the accept thread — pass something thread-safe
        (e.g. ``lambda: app.post("activate")``). Returns the bound port, or
        None when the port or a socket is unavailable (the guard itself still
        holds)."""
        try:
            server = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        except OSError as exc:
            # No socket at all (descriptor limit, a blocked Winsock): the same
            # degraded ping as a taken port — never an exception out of startup.
            log.warning(
                "cannot create the activation socket (%s) — a second launch "
                "cannot bring this instance to the front",
                exc,
            )
            return None
        _set_address_reuse(server)
        try:
            server.bind(("127.0.0.1", self._port))
            server.listen(2)
        except OSError:
            log.warning(
                "activation port %d is unavailable (reserved or in use) — a "
                "second launch cannot bring this instance to the front",
                self._port,
            )
            try:
                server.close()
            except OSError:
                pass
            return None
        self._server = server
        threading.Thread(
            target=self._serve, args=(server, on_activate), name="single-instance", daemon=True
        ).start()
        return server.getsockname()[1]

    @staticmethod
    def _serve(server: socket.socket, on_activate) -> None:
        while True:
            try:
                conn, _ = server.accept()
            except OSError:
                return  # socket closed by release() / interpreter teardown
            try:
                if _read_activate_token(conn):
                    # A fresh timeout for the reply: the read above may have
                    # spent the deadline down to near zero, and that value
                    # would otherwise make sendall() fail on a slow-but-honest
                    # ping.
                    conn.settimeout(_PING_TIMEOUT)
                    conn.sendall(b"OK\n")
                    on_activate()
                else:
                    log.debug("ignoring a foreign connection on the activation port")
            except Exception:
                log.debug("handling an activation ping failed", exc_info=True)
            finally:
                try:
                    conn.close()
                except OSError:
                    pass

    def release(self) -> None:
        """Free the claim early (used by tests; at runtime the OS releases
        everything when the process exits)."""
        if self._server is not None:
            try:
                self._server.close()
            except OSError:
                pass
            self._server = None
        if self._lock_file is not None:
            try:
                self._lock_file.close()
            except OSError:
                pass
            self._lock_file = None
        if self._mutex is not None:
            try:
                import ctypes

                ctypes.WinDLL("kernel32", use_last_error=True).CloseHandle(self._mutex)
            except Exception:
                log.debug("closing the instance mutex failed", exc_info=True)
            self._mutex = None


def acquire(
    port: int = PORT,
    lock_dir: Path | None = None,
    mutex_name: str = _MUTEX_NAME,
) -> SingleInstance | None:
    """Claim single-instance ownership (keep the returned object alive for the
    whole process). Returns None when another instance already owns the claim —
    that instance has then been pinged to show itself.

    If the OS primitive itself is unavailable (mutex creation or lock-file open
    failed — both pathological), the app still starts, just unguarded: refusing
    to run at all would be the worse failure mode for a desktop tool.
    """
    if sys.platform == "win32":
        mutex = _acquire_mutex(mutex_name)
        if mutex is None:
            notify_running_instance(port)
            return None
        return SingleInstance(port, mutex_handle=mutex or None)
    lock_file = _acquire_lock_file(lock_dir)
    if lock_file is None:
        notify_running_instance(port)
        return None
    return SingleInstance(port, lock_file=lock_file or None)


def notify_running_instance(port: int = PORT) -> bool:
    """Ask the already-running instance to show itself. True when it
    acknowledged the ping (best effort — the caller exits either way)."""
    try:
        with socket.create_connection(("127.0.0.1", port), timeout=_PING_TIMEOUT) as conn:
            _hand_over_foreground()  # before the ping: the answer to it is the window
            conn.settimeout(_PING_TIMEOUT)
            conn.sendall(_ACTIVATE_TOKEN)
            reply = b""
            while len(reply) < 3:
                chunk = conn.recv(3 - len(reply))
                if not chunk:
                    break
                reply += chunk
            return reply == b"OK\n"
    except OSError:
        log.debug("could not ping the running instance", exc_info=True)
        return False


def _hand_over_foreground() -> None:
    """Windows: let the running instance put its window in front.

    Only the process the user has just started may do that, and that is this
    one — without its leave the window stayed behind the others and its taskbar
    button flashed (#534).

    Granted to any process (ASFW_ANY), not to the running one's id: neither the
    mutex nor the socket tells that id, and the parent process of the one-file
    exe, which is the one that can be found by its name, is its bootloader and
    owns no window. The leave ends with the user's next click or key press.
    """
    if sys.platform != "win32":
        return
    try:
        import ctypes

        allow = ctypes.WinDLL("user32", use_last_error=True).AllowSetForegroundWindow
        allow.argtypes, allow.restype = (ctypes.c_uint32,), ctypes.c_int
        if not allow(_ASFW_ANY):
            log.debug("could not hand over the foreground (error %d)", ctypes.get_last_error())
    except Exception:
        log.debug("could not hand over the foreground", exc_info=True)


def _acquire_mutex(name: str):
    """Windows named mutex — the canonical single-instance primitive, immune
    to the port-reservation quirks that broke the socket lock. Returns the
    handle (claimed), None (another process holds it), or 0 (API failure —
    run unguarded)."""
    import ctypes
    import ctypes.wintypes

    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.CreateMutexW.restype = ctypes.wintypes.HANDLE
    kernel32.CreateMutexW.argtypes = (
        ctypes.wintypes.LPVOID,
        ctypes.wintypes.BOOL,
        ctypes.wintypes.LPCWSTR,
    )
    kernel32.CloseHandle.argtypes = (ctypes.wintypes.HANDLE,)
    handle = kernel32.CreateMutexW(None, False, name)
    if not handle:
        log.warning(
            "CreateMutexW failed (error %d) — running without the single-instance guard",
            ctypes.get_last_error(),
        )
        return 0
    if ctypes.get_last_error() == _ERROR_ALREADY_EXISTS:
        kernel32.CloseHandle(handle)
        return None
    return handle


def _acquire_lock_file(lock_dir: Path | None):
    """POSIX: exclusive flock() on a file in the config dir. The kernel drops
    the lock when the process dies, so a crash never leaves a stale claim.
    Returns the open file (claimed), None (another process holds it), or 0
    (file unusable — run unguarded)."""
    import fcntl

    from .config import config_dir

    directory = lock_dir if lock_dir is not None else config_dir()
    path = directory / _LOCK_FILENAME
    try:
        directory.mkdir(parents=True, exist_ok=True)
        # "a+" so opening never truncates the holder's pid note below.
        handle = open(path, "a+", encoding="utf-8")
    except OSError:
        log.warning("cannot open %s — running without the single-instance guard", path)
        return 0
    try:
        fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        handle.close()
        return None  # genuinely held by another process
    except OSError:
        # flock itself unsupported here (e.g. an NFS home without lockd):
        # never mistake that for "already running" — start unguarded instead.
        handle.close()
        log.warning("flock on %s unavailable — running without the single-instance guard", path)
        return 0
    try:  # a pid note for humans debugging a stuck lock; irrelevant to the lock
        handle.seek(0)
        handle.truncate()
        handle.write(str(os.getpid()))
        handle.flush()
    except OSError:
        pass
    return handle
