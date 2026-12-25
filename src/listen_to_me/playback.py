"""Playing a kept recording back, from Settings → History (#506).

`failed_takes` keeps the audio of every take for a few days, and the History
page offers it on each row: hearing a recording is how to tell whether a
transcript is wrong or the take itself was (a muted microphone, the wrong
device, a meeting that never reached the loopback).

One recording at a time, on the default output device, never blocking the
window: the wav is opened and the stream started on a worker thread, and
PortAudio pulls the samples on its own thread, read from the file a block at a
time — an hour-long take is never held in memory as a whole. Neither touches
Qt — the end of a playback is posted to the app's event queue (`EVENT`,
handled by `App._handle` on the main thread, which calls `Player.finished`),
and a recording that is gone or a device that cannot be opened is reported
through `notify`, never raised on the main thread.

PortAudio does not resample: the stream is opened at the device's default rate
(what a WASAPI shared-mode device insists on) and the 16 kHz recording is
converted on the way (`resample.Resampler`, block by block inside the
callback, so an hour-long take is never held at 48 kHz in memory). At equal
rates no numpy is needed, which is how the self-test plays a recording through
a fake `sounddevice` module on a runner that installs neither.

Qt-free; `sounddevice` is imported on the first playback.
"""

from __future__ import annotations

import logging
import threading
from array import array
from pathlib import Path
from typing import Callable

from . import device_scan
from . import failed_takes_wav as wav
from .audio import SAMPLE_RATE

log = logging.getLogger(__name__)

# The app event a finished playback posts; its payload is the playback's token.
EVENT = "playback_done"

GONE_MESSAGE = "That recording is no longer kept — it expired or was deleted."
UNREADABLE_MESSAGE = "Could not read that recording — see the log file."
DEVICE_MESSAGE = (
    "Could not play the recording — the audio output device could not be opened. "
    "See the log file."
)

_BLOCK = 4096  # 16 kHz samples converted per refill of the stream's buffer


def _as_bytes(block) -> bytes:
    """Float samples as native float32 bytes — what a "float32" PortAudio
    stream reads. A numpy array or an ``array("f")`` (`failed_takes_wav`)."""
    if hasattr(block, "astype"):
        return block.astype("float32", copy=False).tobytes()
    return array("f", block).tobytes()


class _Feed:
    """The bytes a playback stream reads: the recording, read from its open
    wav (`failed_takes_wav.open_reader`) and converted to the device's rate
    one block at a time."""

    def __init__(self, reader, rate: int):
        self._reader = reader
        self._ended = False  # the whole file is read, or the feed was closed
        self._pending = bytearray()
        self._resampler = None
        if rate != SAMPLE_RATE:
            from .resample import Resampler  # numpy, which the app ships

            self._resampler = Resampler(SAMPLE_RATE, rate)
        self._flushed = self._resampler is None

    def read(self, size: int) -> bytes:
        """Up to `size` bytes; fewer only at the end of the recording."""
        while len(self._pending) < size and not (self._ended and self._flushed):
            if not self._ended:
                try:
                    block = wav.samples(self._reader.readframes(_BLOCK))
                except Exception:
                    # On PortAudio's thread: a file that stops reading ends
                    # the playback early instead of raising there.
                    log.warning("could not read the recording being played", exc_info=True)
                    block = ()
                if not len(block):
                    self._ended = True
                    continue
                if self._resampler is not None:
                    block = self._resampler.process(block)
                self._pending += _as_bytes(block)
            else:
                self._pending += _as_bytes(self._resampler.flush())
                self._flushed = True
        chunk = bytes(self._pending[:size])
        del self._pending[:size]
        return chunk

    def close(self) -> None:
        """Close the wav — once its stream is closed; a read after this ends
        the recording instead of raising."""
        self._ended = self._flushed = True
        self._pending.clear()
        try:
            self._reader.close()
        except Exception:
            log.debug("could not close the recording being played", exc_info=True)


def _output_rate(sd) -> int:
    """The default output device's own sample rate."""
    info = sd.query_devices(kind="output")
    rate = int(round(float(info["default_samplerate"])))
    return rate if rate > 0 else SAMPLE_RATE


def _close(stream, feed: _Feed | None = None) -> None:
    """Close a playback stream, then the recording it read from."""
    try:
        _close_stream(stream)
    finally:
        if feed is not None:
            feed.close()


def _close_stream(stream) -> None:
    if stream is None:
        return
    try:
        stream.close(ignore_errors=True)
    except TypeError:  # a stream without the keyword
        try:
            stream.close()
        except Exception:
            log.debug("could not close the playback stream", exc_info=True)
    except Exception:
        log.debug("could not close the playback stream", exc_info=True)


class Player:
    """Plays one kept recording at a time. `play`, `stop` and `finished` are
    for the main thread; `post(kind, payload)` and `notify(message)` must be
    safe from any thread (`App.post`, `App.notify`)."""

    def __init__(
        self,
        post: Callable[[str, object], None],
        notify: Callable[[str], None],
        sounddevice=None,
    ):
        self._post = post
        self._notify = notify
        self._sd = sounddevice  # the module; imported on first use when None
        self._lock = threading.Lock()
        self._token = 0
        self._current: int | None = None  # the playback loading or playing
        self._stream = None
        self._feed: _Feed | None = None  # the open recording `_stream` reads
        self._on_done: Callable[[], None] | None = None

    @property
    def playing(self) -> bool:
        """Whether a recording is loading or playing."""
        with self._lock:
            return self._current is not None

    def play(self, path, on_done: Callable[[], None] | None = None) -> int:
        """Start playing the wav at `path` (None: a recording that is gone);
        its token. Stops a playback that is running first. `on_done` is called
        on the main thread exactly once, when this playback ends by itself, is
        stopped, or could not start (after the notification saying why)."""
        self.stop()
        with self._lock:
            self._token += 1
            token = self._current = self._token
            self._on_done = on_done
        if path is None:
            self._fail(token, GONE_MESSAGE)
            return token
        try:
            threading.Thread(
                target=self._open, args=(token, Path(path)), name="playback", daemon=True
            ).start()
        except Exception:
            log.exception("could not start the playback thread")
            self._fail(token, DEVICE_MESSAGE)
        return token

    def stop(self) -> None:
        """Stop the playback (a no-op when none runs) and call its `on_done`."""
        with self._lock:
            ended = self._detach()
        self._end(*ended)

    def finished(self, token) -> None:
        """The playback `token` ended by itself (`EVENT`, on the main thread).
        Ignored when it was stopped or replaced since."""
        with self._lock:
            if token is None or token != self._current:
                return
            ended = self._detach()
        self._end(*ended)

    def _detach(self) -> tuple:
        """Take the current playback out of the player, for `_end`, which the
        caller runs once it has let go of `self._lock`."""
        ended = self._stream, self._feed, self._on_done
        self._stream = self._feed = self._on_done = self._current = None
        return ended

    def _end(self, stream, feed: _Feed | None, on_done) -> None:
        _close(stream, feed)
        self._done(on_done)

    # ------------------------------------------------- internal (other threads)

    @staticmethod
    def _done(on_done) -> None:
        if on_done is None:
            return
        try:
            on_done()
        except Exception:
            log.exception("a playback's end handler failed")

    def _wanted(self, token: int) -> bool:
        with self._lock:
            return token == self._current

    def _fail(self, token: int, message: str) -> None:
        """Say why playback `token` could not start, and end it — unless it
        was stopped meanwhile, which needs no word."""
        if not self._wanted(token):
            return
        self._notify(message)
        self._post(EVENT, token)

    def _sounddevice(self):
        if self._sd is None:
            import sounddevice

            self._sd = sounddevice
        return self._sd

    @device_scan.in_use()
    def _open(self, token: int, path: Path) -> None:
        """Worker thread: open the recording and the stream, start it."""
        try:
            reader = wav.open_reader(path)
        except FileNotFoundError:
            self._fail(token, GONE_MESSAGE)
            return
        except Exception:
            log.warning("could not read the recording %s", path.name, exc_info=True)
            self._fail(token, UNREADABLE_MESSAGE)
            return
        if not self._wanted(token):
            reader.close()
            return
        try:
            sd = self._sounddevice()
            rate = _output_rate(sd)
            feed = _Feed(reader, rate)
            stop = sd.CallbackStop

            def callback(outdata, _frames, _time, _status) -> None:
                size = len(outdata)
                chunk = feed.read(size)
                outdata[: len(chunk)] = chunk
                if len(chunk) < size:
                    outdata[len(chunk) :] = b"\x00" * (size - len(chunk))
                    raise stop

            stream = sd.RawOutputStream(
                samplerate=rate,
                channels=1,
                dtype="float32",
                callback=callback,
                finished_callback=lambda: self._post(EVENT, token),
            )
            device_scan.hold(stream)
        except Exception:
            log.exception("could not open the audio output to play a recording")
            reader.close()
            self._fail(token, DEVICE_MESSAGE)
            return
        problem = False
        unused = feed  # not `feed` itself: the callback reads that name
        with self._lock:
            # Started under the lock: a `stop` in between would otherwise
            # close the stream this is about to start.
            if token == self._current:
                try:
                    stream.start()
                    self._stream, stream = stream, None
                    self._feed, unused = feed, None
                except Exception:
                    log.exception("could not start playing a recording")
                    problem = True
        _close(stream, unused)  # one that was stopped before it started, or failed
        if problem:
            self._fail(token, DEVICE_MESSAGE)
