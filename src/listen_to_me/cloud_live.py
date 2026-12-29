"""The words of a take while it is being recorded, from a hosted engine
(ADR-0016). `start` puts a worker beside the take when live text is on; which of
two kinds is the model's doing alone (`cloud_providers.streams`):

- `LiveStream`: the recording goes out as it is made, over one open connection,
  and the words come back one by one. That connection also has the final text:
  `CloudTranscriber.transcribe` takes the stream over at the end of the take, and
  sends the recording again only if the connection broke.
- `phrases`: whenever the speaker pauses, what was said since the last time is
  sent as a recording of its own, for the bubble alone. The final text still
  comes from the whole recording.

What fails here ends the live text, and the end of the take goes its usual way.
But every phrase counts towards the number of requests the provider allows in a
minute and in a day, and the take needs one of them, too. That is why phrases keep
a distance (`_APART_S`), and why a noise is none. Qt-free.
"""

from __future__ import annotations

import hashlib
import logging
import threading
import time
from collections import deque

from . import cloud_providers, transcriber_cloud
from .audio import SAMPLE_RATE
from .cloud_dialects import joined
from .cloud_errors import KEY, REJECTED, CloudError, GivenUp, TimedOut
from .cloud_stream import BLOCK, SHORTEST, Stream
from .diagnostics import _SILENT_PEAK, block_peaks
from .engine_fallback_config import live_preview
from .failed_takes_wav import pcm16
from .silence_trim import speech_bounds

log = logging.getLogger(__name__)

_STATE_PROCESSING = "processing"  # app.STATE_PROCESSING — app.py imports this module
_TICK_S = 0.05  # how often the recording is asked for more
# Between the beginnings of two phrase requests: Google's free tier allows 30
# requests a minute.
_APART_S = 5.0
# In blocks of a tenth of a second, which is what `block_peaks` measures.
_PAUSE = 6  # quiet for so long, a phrase is over
_PAD = 3  # kept around a phrase, for a soft first or last sound
_SHORTEST = 10  # a phrase
_SILENCE = 30  # without speech for so long, nothing of it is worth keeping
_SPOKEN = 3  # loud for so long without a gap: a key click or a knock is not
_LONGEST = 150  # a phrase without a pause
_CUT_WITHIN = 50  # the end of such a one, where its quietest spot is looked for
_LOUD = 0.1  # the peak of a tenth of a second that is speech in any room
_DIGEST_FRAMES = 60 * SAMPLE_RATE


def start(app, take: int) -> bool:
    """Have the take that has just begun show its words, on the main thread.
    False for an engine on this PC, which has `App._live_preview_loop`."""
    transcriber = getattr(app, "transcriber", None)  # the self-test's stubs have none
    if not cloud_providers.is_cloud(getattr(transcriber, "backend", None)):
        return False
    if not transcriber.loaded or not _takes(app, transcriber):
        return True
    backend, _conn, model = transcriber.settings()
    if cloud_providers.streams(backend, model):
        LiveStream(app, take, transcriber).start()
    else:
        threading.Thread(
            target=phrases, args=(app, take, transcriber), name="live-phrases", daemon=True
        ).start()
    return True


def _running(app, take: int, transcriber, used: tuple) -> bool:
    """Whether the take is still recorded and its words are wanted: a save in
    the middle of it may have switched them off, or changed the engine or what
    `used` says it is reached with."""
    return (
        app._take_active(take)
        and not app._quitting
        and live_preview(app)
        and _takes(app, transcriber)
        and transcriber.settings() == used
    )


def _takes(app, transcriber) -> bool:
    """Whether a take that ends now goes to `transcriber`: not once another
    engine is in its place, or known to stand in for it."""
    fallback = getattr(app, "engine_fallback", None)
    return app.transcriber is transcriber and (
        fallback is None or fallback.engine_for_take(transcriber) is transcriber
    )


# --------------------------------------------------------------------- levels


def _speech(peaks) -> tuple[int, int] | None:
    """(first, last) block of `peaks` with speech in it. The noise of the room
    is what the quietest tenth of them is like, so that a quiet microphone is
    heard and a loud fan is not; the rule is `speech_bounds`' own."""
    peaks = list(peaks)
    if not peaks:
        return None
    noise = sorted(peaks)[len(peaks) // 10]
    return speech_bounds(peaks, relative=0.1, floor=max(_SILENT_PEAK, min(3 * noise, _LOUD)))


def _spoken(peaks) -> bool:
    """Whether somebody speaks in `peaks`, rather than only clicks and knocks."""
    runs = zip(*(peaks[at:] for at in range(_SPOKEN)))
    return _speech(map(min, runs)) is not None


def _quiet_for(peaks) -> int:
    """For how many blocks nobody has spoken."""
    bounds = _speech(peaks)
    return len(peaks) if bounds is None else len(peaks) - 1 - bounds[1]


# --------------------------------------------------------------------- stream


class LiveStream:
    """The connection beside one take, with a thread of its own.

    One connection carries about five minutes: Google ends a session after ten,
    and a turn that has no end is a risk everywhere. It then ends in a pause,
    and the next one goes on from there; the recorder keeps everything, so
    nothing is lost in between."""

    def __init__(self, app, take: int, transcriber):
        self._app, self._take, self._transcriber = app, take, transcriber
        self.used = transcriber.settings()  # what the recording is sent with
        self.hints: dict | None = None  # of the last connection that stood
        # Whether what this failed with is the answer to the take, instead of a
        # reason to send the recording again at once.
        self.final = False
        self._sent = 0  # frames of the recording, over all connections
        self._digest = hashlib.blake2b()  # of these frames
        self._sending = threading.Lock()  # guards the two
        self._shown = ""
        self._recording = None  # all of it, once the take is over
        self._claimed = threading.Event()
        self._text: str | None = None
        self._failure: CloudError | None = None
        self._done = threading.Event()
        self._thread = threading.Thread(target=self._run, name="live-stream", daemon=True)

    def start(self) -> None:
        self._transcriber.attach_live(self)
        self._thread.start()

    # ---------------------------------------------- the thread of the finished take

    def recorded(self, audio) -> bool:
        """Whether `audio` is the recording of this take: complete, and
        beginning with what was sent."""
        if self._app._take_active(self._take):
            return False
        with self._sending:
            sent, digest = self._sent, self._digest.digest()
        if len(audio) < sent:
            return False
        found = hashlib.blake2b()
        for at in range(0, sent, _DIGEST_FRAMES):
            found.update(pcm16(audio[at : min(at + _DIGEST_FRAMES, sent)]))
        return found.digest() == digest

    def finish(self, audio) -> str | None:
        """The text of `audio`, whose rest is sent now. None when the
        connection was given up; raises what it failed with."""
        self._recording = audio
        self._claimed.set()
        while not self._done.wait(1.0):
            if not self._thread.is_alive():
                return None
        if self._failure is not None:
            raise self._failure from None
        return self._text

    # ---------------------------------------------------------------- the worker

    def _run(self) -> None:
        try:
            self._text = self._stream()
        except GivenUp:
            pass
        except CloudError as exc:
            log.info("no more live text for this take: %s", exc)
            # Waited for in vain after the take, or refused before any of it was
            # sent: once more would bring the same, after the same wait.
            self.final = (
                self._claimed.is_set() if isinstance(exc, TimedOut)
                else self.hints is None and exc.kind in (KEY, REJECTED)
            )
            self._failure = exc
        except Exception:
            log.exception("the live text of this take failed")
        self._done.set()
        # The end of the take asks how it went. No later one may.
        while not self._claimed.wait(2 * _TICK_S) and self._wanted():
            pass
        self._transcriber.detach_live(self)

    def _wanted(self) -> bool:
        """Whether the take is still recorded, or over and about to claim
        this. Cancelled or too short, the app is idle by then."""
        app = self._app
        if app._quitting:
            return False
        if self._claimed.is_set():
            return True
        if not _takes(app, self._transcriber) or self._transcriber.settings() != self.used:
            return False
        if app._take_active(self._take):
            return live_preview(app)
        return app.state == _STATE_PROCESSING and app._recording_id == self._take

    def _stream(self) -> str:
        _backend, conn, model = self.used
        texts: list[str] = []
        while True:
            stream, self.hints = self._transcriber.open_stream(conn, model, self._wanted)
            try:
                self._feed(stream, texts)
                texts.append(stream.finish())
            finally:
                stream.close()
            self._show(texts)
            if not self._goes_on():
                return joined(texts)

    def _feed(self, stream: Stream, texts: list[str]) -> None:
        """Send the recording as it grows, until this connection has carried
        enough of it or the take is over."""
        began = self._sent
        peaks: deque[float] = deque(maxlen=_LONGEST)
        while True:
            whole = self._recording
            audio = self._waiting(whole)
            rest = float("inf") if whole is None else len(whole) - began
            for at in range(0, len(audio), BLOCK):
                block = audio[at : at + BLOCK]
                stream.send(block)
                with self._sending:
                    self._digest.update(pcm16(block))
                    self._sent += len(block)
                peaks.append(block_peaks(block)[0][0])
                if self._enough((self._sent - began) / SAMPLE_RATE, rest / SAMPLE_RATE, peaks):
                    return
            if whole is not None:
                return
            stream.pump(_TICK_S)
            self._show([*texts, stream.text])
            if stream.leaving and self._sent - began >= SHORTEST:
                return

    @staticmethod
    def _enough(seconds: float, rest: float, peaks) -> bool:
        """Whether a connection that has carried `seconds` ends here: in the
        limits of `transcriber_cloud.pieces`, at the first pause there is.
        What was sent cannot be cut any more, so towards the end the first
        quiet moment does instead of the quietest one."""
        longest = transcriber_cloud._PIECE_S
        if (
            seconds < longest - transcriber_cloud._CUT_WITHIN_S
            or rest <= transcriber_cloud._LAST_PIECE_S
        ):
            return False
        quiet = _quiet_for(peaks)
        return (
            quiet >= _PAUSE
            or (seconds >= longest and quiet > 0)
            or seconds >= transcriber_cloud._LAST_PIECE_S
        )

    def _waiting(self, whole):
        """What is recorded and not sent yet, in whole blocks until the end."""
        if whole is not None:
            return whole[self._sent :]
        if not self._app._take_active(self._take):
            return ()  # between the end of the recording and `finish`
        audio = self._app.recorder.snapshot(start_frame=self._sent)
        return audio[: len(audio) // BLOCK * BLOCK]

    def _goes_on(self) -> bool:
        """Whether there is more of the take than what was sent: waits until
        it is known."""
        while True:
            whole = self._recording
            if len(self._waiting(whole)) >= SHORTEST:
                return True
            if whole is not None:
                return False
            if not self._wanted():
                raise GivenUp
            self._claimed.wait(_TICK_S)

    def _show(self, texts: list[str]) -> None:
        text = joined(texts)
        if text != self._shown and _running(
            self._app, self._take, self._transcriber, self.used
        ):
            self._shown = text
            self._app.post("preview_text", text)


# -------------------------------------------------------------------- phrases


def next_phrase(audio) -> tuple[int, int, int] | None:
    """Where the first finished phrase of `audio` begins and ends, and from
    where on to look for the next one. An empty one for a stretch without
    speech, None while the speaker is not through."""
    peaks = [peak for peak, _seconds in block_peaks(audio[: len(audio) // BLOCK * BLOCK])]
    bounds = _speech(peaks)
    if bounds is None or not _spoken(peaks):
        # The end may be the start of a word.
        return (0, 0, (len(peaks) - _SHORTEST) * BLOCK) if len(peaks) >= _SILENCE else None
    first = max(0, bounds[0] - _PAD)
    if len(peaks) - 1 - bounds[1] >= _PAUSE:
        end = min(len(peaks), max(bounds[1] + 1 + _PAD, first + _SHORTEST))
        if end - first < _SHORTEST:
            return None  # a mere "Yes": a little of the pause makes it long enough
        return first * BLOCK, end * BLOCK, end * BLOCK
    if len(peaks) - first >= _LONGEST:
        end = len(peaks) * BLOCK
        cut = transcriber_cloud.quiet_spot(audio, end - _CUT_WITHIN * BLOCK, end)
        return first * BLOCK, cut, cut
    return None


def phrases(app, take: int, transcriber) -> None:
    """Worker thread: send each phrase of the take once it is spoken, and show
    them all."""
    used = _backend, conn, model = transcriber.settings()
    start, due, shown = 0, 0.0, []
    try:
        while _running(app, take, transcriber, used):
            time.sleep(2 * _TICK_S)
            if time.monotonic() < due:
                continue  # what is said meanwhile goes into the next phrase
            audio = app.recorder.snapshot(start_frame=start)
            found = next_phrase(audio) if _running(app, take, transcriber, used) else None
            if found is None:
                continue
            begin, end, behind = found
            start += behind
            if end == begin:
                continue
            due = time.monotonic() + _APART_S
            text = transcriber.phrase(
                audio[begin:end], conn, model, lambda: _running(app, take, transcriber, used)
            )
            if text and _running(app, take, transcriber, used):
                shown.append(text)
                app.post("preview_text", joined(shown))
    except GivenUp:
        pass
    except CloudError as exc:
        log.info("no more live text for this take: %s", exc)
    except Exception:
        log.exception("the live text of this take failed")
