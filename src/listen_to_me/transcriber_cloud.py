"""Speech-to-text by a hosted provider: OpenAI, Google Gemini or a LiteLLM
proxy (ADR-0015).

The same surface as the local engines, so `App` need not know which one it
holds — with nothing to download, to load or to unload. The requests are in
`cloud_client`; here is what makes a take out of them: the WAV, the cut of a
long recording and the hints a server turned out not to take.
"""

from __future__ import annotations

import io
import logging
import threading
import wave

from . import cloud_providers
from .audio import SAMPLE_RATE
from .cloud_client import KEY, REJECTED, CloudError, list_models, transcribe
from .config import clamp_setting
from .failed_takes_wav import pcm16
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
        frames = range(end - _CUT_WITHIN_S * SAMPLE_RATE, end - _QUIET_FRAME + 1, _QUIET_FRAME)
        cut = min(frames, key=lambda at: _loudness(audio[at : at + _QUIET_FRAME]))
        found.append(audio[start : cut + _QUIET_FRAME // 2])
        start = cut + _QUIET_FRAME // 2
    return [*found, audio[start:]]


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
        # Read once: a save in the middle of a long take changes the next one.
        self.used = _backend, conn, model = self.settings()
        with self._use_lock:
            texts = [self._piece(piece, conn, model) for piece in pieces(audio)]
        text = " ".join(filter(None, texts))
        log.info(
            "transcribed %.1fs -> %d chars (%s)", len(audio) / SAMPLE_RATE, len(text), self.backend
        )
        return text

    def ping(self) -> None:
        """Ask the provider for its models: raises `CloudError` when it cannot
        be used. Sends no recording and costs nothing."""
        self.ensure_loaded()
        conn = cloud_providers.connection(self.cfg, self.backend)
        list_models(self.backend, conn, answer_within(self.cfg))

    def preview(self, audio) -> None:
        """Nothing while the recording runs: every look at it would be another
        paid request."""
        return None

    def _problem(self) -> tuple[str, str] | None:
        conn = cloud_providers.connection(self.cfg, self.backend)
        return cloud_providers.problem(self.backend, conn, self._model())

    def _model(self) -> str:
        name = str(self.cfg["cloud_model"] or "").strip()
        return name or cloud_providers.default_model(self.backend)

    def _piece(self, audio, conn: dict, model: str) -> str:
        where = (cloud_providers.base_url(self.backend, conn), model)
        language = self.cfg["language"]
        hints = {
            "language": "" if language == "auto" else str(language or ""),
            "prompt": prompt_tail(self.cfg["initial_prompt"]),
        }
        if where in self._no_hints:
            hints = {}
        wav = wav_bytes(audio)
        limits = {"within": answer_within(self.cfg), "seconds": len(audio) / SAMPLE_RATE}
        self.last_prompt = hints.get("prompt", "")
        try:
            return transcribe(self.backend, conn, model, wav, **limits, **hints)
        except CloudError as exc:
            if not any(hints.values()) or exc.status not in (400, 422):
                raise
            # A model without a language or a prompt refuses the whole request
            # for it, each server in words of its own.
            log.info("%s — asking again without language and prompt", exc)
            self.last_prompt = ""
            text = transcribe(self.backend, conn, model, wav, **limits)
            self._no_hints.add(where)
            return text
