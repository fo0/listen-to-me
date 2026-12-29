"""Speech-to-text by a hosted provider: OpenAI, Google Gemini or a LiteLLM
proxy (ADR-0015).

The same surface as the local engines, so `App` need not know which one it
holds — with nothing to download, to load or to unload. The requests are in
`cloud_client`, the connections of the models that stream in `cloud_stream`;
here is what makes a take out of them: the WAV, the cut of a long recording and
the hints a server turned out not to take. The live text of a running take is
`cloud_live`'s, whose words are the beginning of the final text.
"""

from __future__ import annotations

import io
import logging
import threading
import wave
from collections.abc import Callable

from . import cloud_providers, speech_pauses
from .audio import SAMPLE_RATE
from .cloud_client import list_models, transcribe
from .cloud_dialects import joined
from .cloud_errors import KEY, REJECTED, UNREACHABLE, CloudError, GivenUp
from .cloud_stream import Stream
from .config import clamp_setting
from .failed_takes_wav import pcm16
from .fillers import EMPTY_TRANSCRIPT, is_filler
from .hallucination import implausible_reason
from .prompt_window import prompt_tail

log = logging.getLogger(__name__)

# The longest piece sent at once. OpenAI takes 25 MB, Google 20 MB as base64;
# five minutes are 9.6 MB, or 12.8 MB in base64. Cut at the quietest tenth of a
# second of the last 20 before that, so that no word is cut in two. The last
# piece may be a little longer: a rest of a few words is no recording, and
# OpenAI refuses one below a tenth of a second.
_PIECE_S = 300
_CUT_WITHIN_S = 20
_LAST_PIECE_S = 310
_QUIET_FRAME = SAMPLE_RATE // 10
# Seconds to wait for an answer when there is no fallback engine to go on with:
# giving up early would gain nothing then.
_PATIENCE_S = 30.0


def answer_within(cfg) -> float:
    """Seconds a provider may stay silent before it counts as unreachable."""
    section = cfg["vram_fallback"]
    value = clamp_setting(
        "vram_fallback.cloud_timeout_seconds", section["cloud_timeout_seconds"], 3, 120
    )
    return float(value) if section["enabled"] else max(float(value), _PATIENCE_S)


def pieces(audio) -> list:
    """`audio` in parts of about `_PIECE_S` at the most."""
    found, start = [], 0
    while len(audio) - start > _LAST_PIECE_S * SAMPLE_RATE:
        end = start + _PIECE_S * SAMPLE_RATE
        cut = quiet_spot(audio, end - _CUT_WITHIN_S * SAMPLE_RATE, end)
        found.append(audio[start:cut])
        start = cut
    return [*found, audio[start:]]


def quiet_spot(audio, start: int, end: int) -> int:
    """The middle of the quietest tenth of a second between two frames."""
    frames = range(start, end - _QUIET_FRAME + 1, _QUIET_FRAME)
    quietest = min(frames, key=lambda at: _loudness(audio[at : at + _QUIET_FRAME]))
    return quietest + _QUIET_FRAME // 2


def _loudness(frame) -> float:
    try:
        return float(abs(frame).sum())  # numpy, what a take is
    except TypeError:
        return float(sum(map(abs, frame)))


def wav_bytes(audio) -> bytes:
    """Float samples as the WAV file that is sent."""
    out = io.BytesIO()
    with wave.open(out, "wb") as file:
        file.setnchannels(1)
        file.setsampwidth(2)
        file.setframerate(SAMPLE_RATE)
        file.writeframes(pcm16(audio))
    return out.getvalue()


class CloudTranscriber:
    """One hosted engine. `cfg` is read for every take, like the local ones do."""

    def __init__(self, cfg):
        self.cfg = cfg
        self.backend = cfg["backend"]
        # What the model read of the initial prompt in the last take, for the
        # check whether it only repeated it (`app._process`).
        self.last_prompt = ""
        # The (server, model) that refused a request for its hints and took it
        # without them. Kept for the session, so only one take pays for it.
        self._no_hints: set[tuple[str, str]] = set()
        self.used = self.settings()  # what the last take was sent with
        self._use_lock = threading.Lock()  # one take at a time, like the others
        # The live text of the take that is being recorded (`cloud_live`).
        self._live = None
        self._live_lock = threading.Lock()

    @property
    def loaded(self) -> bool:
        """Whether a take can start right away. There is no model to load, so
        this is whether the settings are complete — and still name this
        provider: a save may have replaced it under a running take."""
        return self.cfg["backend"] == self.backend and self._problem() is None

    @property
    def runtime(self) -> tuple[str, str] | None:
        """No device and no precision to show."""
        return None

    def settings(self) -> tuple:
        """What the provider is reached with now, to tell whether it changed."""
        conn = cloud_providers.connection(self.cfg, self.backend)
        return (self.backend, conn, self._model())

    def unload(self) -> str:
        return "not_loaded"

    def ensure_loaded(self, notify=None, progress=None) -> None:
        """Raise `CloudError` when no request can go out — before the take,
        and without asking the provider."""
        problem = self._problem()
        if problem is not None:
            field, reason = problem
            who = cloud_providers.provider_name(self.backend)
            kind = KEY if field == "api_key" else REJECTED
            self.used = self.settings()
            raise CloudError(f"{who}: {reason} (Settings → Engine)", kind)

    def transcribe(self, audio, notify=None, progress=None) -> str:
        self.ensure_loaded()
        with self._use_lock:
            heard = self._heard_live(audio)
            if heard is not None:
                parts, reached = heard
                parts += self._rest(audio[reached:])
            else:
                # Read once: a save in the middle of a long take changes the next one.
                self.used = _backend, conn, model = self.settings()
                streams = cloud_providers.streams(self.backend, model)
                send = self._streamed if streams else self._piece
                parts = [send(piece, conn, model) for piece in pieces(audio)]
            self.last_prompt = parts[-1][1].get("prompt", "") if parts else ""
            text = joined(part for part, _hints in parts)
        log.info(
            "transcribed %.1fs -> %d chars (%s)", len(audio) / SAMPLE_RATE, len(text), self.backend
        )
        return text

    def _heard_live(self, audio) -> tuple[list[tuple[str, dict]], int] | None:
        """What was understood of `audio` while it was recorded, in parts, and
        up to which frame. None for nothing: the whole recording is sent then,
        unless that could only end the same way (`LiveTake.final`)."""
        with self._live_lock:
            live = self._live
            if live is None or live.used != self.settings() or not live.recorded(audio):
                return None
            self._live = None
        self.used = live.used
        return live.finish(audio)

    def _rest(self, audio) -> list[tuple[str, dict]]:
        """The end of a take, behind what was understood while it was
        recorded, without the silence around it."""
        bounds = speech_pauses.audible(speech_pauses.measure(audio)) if len(audio) else None
        if bounds is None:
            return []
        begin, end = (at * speech_pauses.BLOCK for at in bounds)
        _backend, conn, model = self.used
        return [self.phrase(piece, conn, model) for piece in pieces(audio[begin:end])]

    def attach_live(self, live) -> None:
        """`live` is the live text of the take that begins now."""
        with self._live_lock:
            self._live = live

    def detach_live(self, live) -> None:
        with self._live_lock:
            if self._live is live:
                self._live = None

    def ping(self) -> None:
        """Ask the provider for its models: raises `CloudError` when it cannot
        be used. Sends no recording and costs nothing."""
        self.ensure_loaded()
        conn = cloud_providers.connection(self.cfg, self.backend)
        list_models(self.backend, conn, answer_within(self.cfg))

    def preview(self, audio) -> None:
        """Nothing: looking at the same words again and again, as the preview
        of a local engine does, would be paid for each time. `cloud_live` sends
        every word once."""
        return None

    def phrase(
        self, audio, conn: dict, model: str, wanted: Callable[[], bool] = lambda: True
    ) -> tuple[str, dict]:
        """`_piece` for a few seconds of a take: "" for what the model makes up
        when it hears no speech. The app looks for that only in the whole text.
        `GivenUp` once `wanted` says no."""
        text, hints = self._piece(audio, conn, model, wanted)
        filler = self.cfg["filler_filter"] and is_filler(text, self.cfg["filler_phrases"])
        if filler == EMPTY_TRANSCRIPT:
            return "", hints
        if not speech_pauses.somebody_speaks(speech_pauses.measure(audio, whole=True)) and (
            filler or implausible_reason(text, None, hints.get("prompt", ""))
        ):
            log.info("left out a phrase without speech: %d chars", len(text))
            return "", hints
        return text, hints

    def open_stream(self, conn: dict, model: str, wanted=lambda: True) -> tuple[Stream, dict]:
        """An open connection, and the hints it was opened with."""

        def connect(**hints) -> Stream:
            within = answer_within(self.cfg)
            stream = Stream(self.backend, conn, model, within=within, wanted=wanted, **hints)
            try:
                stream.open()
            except BaseException:
                stream.close()
                raise
            return stream

        return self._with_hints(conn, model, connect)

    def _problem(self) -> tuple[str, str] | None:
        conn = cloud_providers.connection(self.cfg, self.backend)
        return cloud_providers.problem(self.backend, conn, self._model())

    def _model(self) -> str:
        name = str(self.cfg["cloud_model"] or "").strip()
        return name or cloud_providers.default_model(self.backend)

    def _streamed(self, audio, conn: dict, model: str) -> tuple[str, dict]:
        """`_piece` for a model that only takes a connection."""

        def send(**hints) -> str:
            within = answer_within(self.cfg)
            stream = Stream(self.backend, conn, model, within=within, **hints)
            try:
                stream.open()
                stream.send(audio)
                return stream.finish()
            except GivenUp:
                who = cloud_providers.provider_name(self.backend)
                raise CloudError(f"{who}: the app is closing", UNREACHABLE) from None
            finally:
                stream.close()

        return self._with_hints(conn, model, send)

    def _piece(
        self, audio, conn: dict, model: str, wanted: Callable[[], bool] = lambda: True
    ) -> tuple[str, dict]:
        """The text of `audio`, and the hints it was sent with."""
        wav = wav_bytes(audio)
        seconds = len(audio) / SAMPLE_RATE
        limits = {"within": answer_within(self.cfg), "seconds": seconds, "wanted": wanted}
        return self._with_hints(
            conn,
            model,
            lambda **hints: transcribe(self.backend, conn, model, wav, **limits, **hints),
        )

    def _with_hints(self, conn: dict, model: str, send):
        """What `send` answers to the language and the prompt, and which of
        them it was given: a server that refuses them is asked without."""
        where = (cloud_providers.base_url(self.backend, conn), model)
        language = self.cfg["language"]
        hints = {
            "language": "" if language == "auto" else str(language or ""),
            "prompt": prompt_tail(self.cfg["initial_prompt"]),
        }
        if where in self._no_hints:
            hints = {}
        try:
            return send(**hints), hints
        except CloudError as exc:
            if not any(hints.values()) or exc.status not in (400, 422):
                raise
            # A model without a language or a prompt refuses the whole request
            # for it, each server in words of its own.
            log.info("%s — asking again without language and prompt", exc)
            answer = send()
            self._no_hints.add(where)
            return answer, {}
