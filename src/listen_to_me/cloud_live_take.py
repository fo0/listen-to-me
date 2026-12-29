"""What the two kinds of live text (`cloud_live`) have in common: a worker beside
one take, which `CloudTranscriber.transcribe` claims once the take is over, and the
proof that both mean the same recording (ADR-0016). Qt-free.
"""

from __future__ import annotations

import hashlib
import logging
import threading

from .audio import SAMPLE_RATE
from .cloud_errors import CloudError, GivenUp
from .engine_fallback_config import live_preview
from .failed_takes_wav import pcm16

log = logging.getLogger(__name__)

_STATE_PROCESSING = "processing"  # app.STATE_PROCESSING — app.py imports cloud_live
_TICK_S = 0.05  # how often the recording is asked for more
_DIGEST_FRAMES = 60 * SAMPLE_RATE

# The parts of a transcript, each with the hints it was asked for with, and up to
# which frame of the recording they reach.
Heard = tuple[list[tuple[str, dict]], int]


def takes(app, transcriber) -> bool:
    """Whether a take that ends now goes to `transcriber`: not once another
    engine is in its place, or known to stand in for it."""
    fallback = getattr(app, "engine_fallback", None)
    return app.transcriber is transcriber and (
        fallback is None or fallback.engine_for_take(transcriber) is transcriber
    )


class LiveTake:
    """The live text of one take, with a thread of its own. A kind has `_work`,
    which sends the recording and shows its words, `_heard` with what came of
    it, and `_is_answer`."""

    thread_name = ""

    def __init__(self, app, take: int, transcriber):
        self._app, self._take, self._transcriber = app, take, transcriber
        self.used = transcriber.settings()  # what the recording is sent with
        self.kept = True  # whether its words are the text of the take
        # Whether what this failed with is the answer to the take, instead of a
        # reason to send at once what is missing.
        self.final = False
        self._sent = 0  # frames of the recording
        self._digest = hashlib.blake2b()  # of these frames
        self._sending = threading.Lock()  # guards the two
        self._shown = ""
        self._recording = None  # all of it, once the take is over
        self._claimed = threading.Event()
        self._failure: CloudError | None = None
        self._done = threading.Event()
        self._thread = threading.Thread(target=self._run, name=self.thread_name, daemon=True)

    def start(self) -> None:
        if self.kept:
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

    def finish(self, audio) -> Heard | None:
        """What is known of `audio`, once everything under way has arrived.
        None when that is nothing; raises a failure that is `final`."""
        self._recording = audio
        self._claimed.set()
        while not self._done.wait(1.0):
            if not self._thread.is_alive():
                return None
        # What the provider is reached with may have been changed since.
        if self.final and self.used == self._transcriber.settings():
            raise self._failure from None
        return self._heard()

    # ---------------------------------------------------------------- the worker

    def _work(self) -> None:
        raise NotImplementedError

    def _heard(self) -> Heard | None:
        raise NotImplementedError

    def _is_answer(self, exc: CloudError) -> bool:
        """Whether to send the same once more would end the same way."""
        raise NotImplementedError

    def _run(self) -> None:
        try:
            self._work()
        except GivenUp:
            pass
        except CloudError as exc:
            log.info("no more live text for this take: %s", exc)
            self.final, self._failure = self._is_answer(exc), exc
            self._say_it_stopped(f": {exc.brief.partition('. ')[0]}")
        except Exception:
            log.exception("the live text of this take failed")
            self._say_it_stopped("")
        self._done.set()
        if self.kept:
            # The end of the take asks how it went. No later one may.
            while self._failure is not None or self._heard() is not None:
                if self._claimed.wait(2 * _TICK_S) or not self._claimable():
                    break
            self._transcriber.detach_live(self)

    def _cover(self, audio) -> None:
        """`audio` is the next that is sent, or known to be silent."""
        with self._sending:
            self._digest.update(pcm16(audio))
            self._sent += len(audio)

    def _claimable(self) -> bool:
        """Whether the take is still recorded, or over and about to claim
        this. Cancelled or too short, the app is idle by then; and with
        another engine, server, key or model, all of it goes there."""
        app, transcriber = self._app, self._transcriber
        if app._quitting:
            return False
        if self._claimed.is_set():
            return True
        if not takes(app, transcriber) or transcriber.settings() != self.used:
            return False
        return app._take_active(self._take) or (
            app.state == _STATE_PROCESSING and app._recording_id == self._take
        )

    def _running(self) -> bool:
        """Whether the take is still recorded and its words are to be seen: a
        save in the middle of it may have switched them off."""
        app = self._app
        return app._take_active(self._take) and live_preview(app) and self._claimable()

    def _show(self, text: str) -> None:
        if text != self._shown and self._running():
            self._shown = text
            self._app.post("preview_text", text)

    def _say_it_stopped(self, why: str) -> None:
        """Else the bubble would stand still on its last words. At the end,
        because it shows the end of a long text; and for the bubble alone."""
        if self._running():
            note = f"(live text stopped{why} — still recording)"
            self._app.post("preview_text", f"{self._shown}\n{note}".lstrip())
