"""The words of a take while it is being recorded, from a hosted engine
(ADR-0016). `start` puts a worker beside the take when live text is on; which of
two kinds is the model's doing alone (`cloud_providers.streams`):

- `LiveStream`: the recording goes out as it is made, over one open connection,
  and the words come back one by one.
- `LivePhrases`: what was said since the last time is sent as a recording of its
  own, in a pause of the speaker (`speech_pauses`).

Either way every second of the recording is paid for once: what is understood so
far is the beginning of the final text, and `CloudTranscriber.transcribe` sends
only the rest at the end of the take (`cloud_live_take`). A stream that broke is
the exception, and so are the phrases with `cloud_final_pass`: the whole
recording is sent then. Qt-free.
"""

from __future__ import annotations

from collections import deque

from . import cloud_providers, speech_pauses, transcriber_cloud
from .audio import SAMPLE_RATE
from .cloud_dialects import joined
from .cloud_errors import KEY, REJECTED, CloudError, GivenUp, TimedOut
from .cloud_live_take import _TICK_S, Heard, LiveTake, takes
from .cloud_stream import BLOCK, SHORTEST, Stream
from .engine_fallback_config import live_preview

_PAUSE = 6  # blocks: where a connection may end
_LOOK_BACK = 150  # blocks: what tells how loud the room is


def start(app, take: int) -> bool:
    """Have the take that has just begun show its words, on the main thread.
    False for an engine on this PC, which has `App._live_preview_loop`."""
    transcriber = getattr(app, "transcriber", None)  # the self-test's stubs have none
    if not cloud_providers.is_cloud(getattr(transcriber, "backend", None)):
        return False
    if transcriber.loaded and takes(app, transcriber):
        backend, _conn, model = transcriber.settings()
        kind = LiveStream if cloud_providers.streams(backend, model) else LivePhrases
        kind(app, take, transcriber).start()
        _say_it_is_sent(app, backend)
    return True


def _say_it_is_sent(app, backend: str) -> None:
    """Once per config, with the first take that is sent before it is over: until
    #569 the switch did nothing with a hosted engine. Without notifications nobody
    would see it, so it then stays to be said."""
    cfg = app.cfg
    if cfg["overlay"]["live_preview_cloud_told"] or not cfg["notifications"]:
        return
    # The Engine page has the switch for a hosted main engine only.
    page = "Engine" if cloud_providers.is_cloud(cfg["backend"]) else "Overlay"
    app.notify(
        f"Live text is on: {cloud_providers.provider_name(backend)} gets your words "
        "while you speak, also of a recording you cancel. Switch it off under "
        f"Settings → {page}."
    )
    cfg["overlay"]["live_preview_cloud_told"] = True
    cfg.save()  # logs its own failure


class LiveStream(LiveTake):
    """The connection beside one take.

    One connection carries about five minutes: Google ends a session after ten,
    and a turn that has no end is a risk everywhere. It then ends in a pause,
    and the next one goes on from there; the recorder keeps everything, so
    nothing is lost in between."""

    thread_name = "live-stream"

    def __init__(self, app, take: int, transcriber):
        super().__init__(app, take, transcriber)
        self.hints: dict | None = None  # of the last connection that stood
        self._text: str | None = None

    def _heard(self) -> Heard | None:
        if self._text is None:
            return None
        # Up to the end: what was not sent is too short for the server.
        return [(self._text, self.hints or {})], len(self._recording)

    def _is_answer(self, exc: CloudError) -> bool:
        # Waited for in vain after the take, or refused before any of it was sent.
        if isinstance(exc, TimedOut):
            return self._claimed.is_set()
        return self.hints is None and exc.kind in (KEY, REJECTED)

    def _wanted(self) -> bool:
        """Whether to go on sending: also between the end of the take and
        `finish`, but not once the switch is off in the middle of it."""
        return self._claimable() and (
            self._claimed.is_set()
            or not self._app._take_active(self._take)
            or live_preview(self._app)
        )

    def _work(self) -> None:
        _backend, conn, model = self.used
        texts: list[str] = []
        while True:
            stream, self.hints = self._transcriber.open_stream(conn, model, self._wanted)
            try:
                self._feed(stream, texts)
                texts.append(stream.finish())
            finally:
                stream.close()
            self._show(joined(texts))
            if not self._goes_on():
                self._text = joined(texts)
                return

    def _feed(self, stream: Stream, texts: list[str]) -> None:
        """Send the recording as it grows, until this connection has carried
        enough of it or the take is over."""
        began = self._sent
        levels: deque = deque(maxlen=_LOOK_BACK)
        while True:
            whole = self._recording
            audio = self._waiting(whole)
            rest = float("inf") if whole is None else len(whole) - began
            for at in range(0, len(audio), BLOCK):
                block = audio[at : at + BLOCK]
                stream.send(block)
                self._cover(block)
                levels += speech_pauses.measure(block)
                if self._enough((self._sent - began) / SAMPLE_RATE, rest / SAMPLE_RATE, levels):
                    return
            if whole is not None:
                return
            stream.pump(_TICK_S)
            self._show(joined([*texts, stream.text]))
            if stream.leaving and self._sent - began >= SHORTEST:
                return

    @staticmethod
    def _enough(seconds: float, rest: float, levels) -> bool:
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
        levels = list(levels)
        return (
            speech_pauses.quiet_for(levels) >= _PAUSE
            or (seconds >= longest and speech_pauses.is_quiet_moment(levels))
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


class LivePhrases(LiveTake):
    """The requests beside one take, one after the other. Each has the words
    since the last cut, and no cut leaves anything out but silence. The first
    failure ends them: what follows the last cut that was understood is sent
    at the end of the take."""

    thread_name = "live-phrases"

    def __init__(self, app, take: int, transcriber):
        super().__init__(app, take, transcriber)
        self.kept = not transcriber.cfg["cloud_final_pass"]
        self._parts: list[tuple[str, dict]] = []
        self._reached = 0  # the frame up to which these are the text
        self._in_pause = False  # whether that is one

    def _heard(self) -> Heard | None:
        if not self._reached:
            return None
        rest = () if self._recording is None else self._recording[self._reached :]
        # Who takes a moment to end the take leaves the noise of the room behind
        # the last word: a request to wait for, and words made up for it. Only a
        # rest that begins in a pause shows how loud that noise is.
        if self._in_pause and len(rest):
            if speech_pauses.is_room_alone(speech_pauses.measure(rest, whole=True)):
                return list(self._parts), len(self._recording)
        return list(self._parts), self._reached

    def _is_answer(self, exc: CloudError) -> bool:
        # What is refused about one phrase need not be about the next: that one
        # is longer, and a refusal costs nothing.
        return exc.kind == KEY or (isinstance(exc, TimedOut) and self._claimed.is_set())

    def _work(self) -> None:
        _backend, conn, model = self.used
        # A phrase that is on its way when the take ends is a part of the result.
        wanted = self._claimable if self.kept else self._running
        size, snapshot = speech_pauses.BLOCK, self._app.recorder.snapshot
        levels: list = []  # of the recording from the last cut on
        while self._running():
            self._claimed.wait(2 * _TICK_S)
            audio = snapshot(start_frame=self._sent + len(levels) * size)
            if self._running():
                levels += speech_pauses.measure(audio[: len(audio) // size * size])
            found = speech_pauses.next_cut(levels)
            if found is None:
                continue
            cut, in_pause = found
            audio = snapshot(start_frame=self._sent)[: cut * size]
            if not self._running():
                return  # perhaps it is not this take any more
            bounds, levels = speech_pauses.audible(levels[:cut]), levels[cut:]
            self._cover(audio)
            if bounds is not None:
                begin, end = bounds
                piece = audio[begin * size : end * size]
                self._parts.append(self._transcriber.phrase(piece, conn, model, wanted))
            self._reached, self._in_pause = self._sent, in_pause
            self._show(joined(text for text, _hints in self._parts))
