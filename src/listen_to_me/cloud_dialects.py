"""What is said on an open connection to a hosted speech-to-text model, and
what the answers mean (ADR-0016): OpenAI's realtime transcription, which LiteLLM
passes on, and Google's Live API. `cloud_stream` carries it. Qt-free.

Google keeps the audio of a session that can be resumed, so no session asks
for that here.
"""

from __future__ import annotations

import base64
import re
import time
from urllib.parse import quote

from . import cloud_client
from .audio import SAMPLE_RATE
from .cloud_client import BUSY, KEY, REJECTED, UNREACHABLE, CloudError
from .cloud_providers import GOOGLE, LITELLM
from .failed_takes_wav import pcm16

_OPENAI_RATE = 24000  # the only rate OpenAI takes
# How long Google may still send text after the end of the turn, the second while
# its last word was only a guess.
_LATE_TEXT_S = (1.0, 3.0)
# The scripts that put no space between words: Thai, Lao, Burmese, Khmer, Chinese
# and Japanese with their punctuation. Korean has spaces.
_UNSPACED = re.compile(
    "[\u0e00-\u0eff\u1000-\u109f\u1780-\u17ff\u19e0-\u19ff\ua9e0-\ua9ff\uaa60-\uaa7f"
    "\u2e80-\u2fdf\u3001-\u312f\u31a0-\u31ff\u3400-\u4dbf\u4e00-\u9fff\uf900-\ufaff"
    "\uff01-\uff9f\U00020000-\U0003ffff]"
)

# What a server means by the code or the words it ends a session with.
_MEANINGS = (
    (KEY, re.compile(r"api[ _-]?key|authenticat|credential|permission|unauthorized|forbidden")),
    (BUSY, re.compile(r"quota|rate.?limit|exhausted|billing")),
    (UNREACHABLE, re.compile(
        r"server_error|internal|unavailable|overloaded|deadline|time[d ]*out|expired|inactiv"
    )),
)  # fmt: skip


def joined(parts) -> str:
    """The text that came in `parts`: a space goes between two of them, unless
    both sides are of a script without any."""
    text = ""
    for part in filter(None, map(str.strip, parts)):
        together = text and _UNSPACED.match(text[-1]) and _UNSPACED.match(part)
        text += part if together or not text else f" {part}"
    return text


def meaning(said: str) -> str:
    """The kind of the failure `said` is about, "" when it does not say."""
    said = said.lower()
    return next((kind for kind, words in _MEANINGS if words.search(said)), "")


def refused(who: str, kind: str, detail: str, secrets: tuple[str, ...]) -> CloudError:
    """What ended a session. One that refuses what it was asked for is what an
    HTTP 400 is to a request: the engine asks again without the hints."""
    if kind == KEY and re.search("(?i)key|token", detail):
        detail = ""  # it says no more, and often quotes a part of the key
    error = cloud_client.refusal(who, kind, detail, secrets)
    if kind == REJECTED:
        error.status = 400
    return error


class _Dialect:
    """What is said on a connection, and what the answers mean. `settled` is
    whether the turn is over, `done` whether its text is there as well."""

    path = ""  # behind the server address
    always_accepts = True  # whether the server is sure to say so

    def __init__(self, provider, who, secrets, model, language, prompt):
        self._provider, self._who, self._secrets = provider, who, secrets
        self._model, self._language, self._prompt = model, language, prompt
        self.accepted = self.leaving = self._ended = False

    def _error(self, error) -> CloudError:
        """The `CloudError` for an error the server sent as a message."""
        error = error if isinstance(error, dict) else {"message": error}
        code = f"{error.get('type') or ''} {error.get('code') or ''}".strip()
        detail = str(error.get("message") or "")
        # The words only where there is no code: they may quote the prompt.
        return refused(self._who, meaning(code or detail) or REJECTED, detail, self._secrets)

    def beginning(self) -> list[dict]:
        """What goes out between the agreement and the audio."""
        return []


class OpenAi(_Dialect):
    """OpenAI's realtime transcription, without its detection of pauses: the
    whole turn is one item, and the end of the take ends it."""

    always_accepts = False

    def __init__(self, *args):
        super().__init__(*args)
        from .resample import Resampler

        self.path = "/v1/realtime?intent=transcription"
        if self._provider == LITELLM:
            named = quote(self._model, safe="")
            self.path = f"/v1/realtime?model={named}&intent=transcription"
        self._resampler = Resampler(SAMPLE_RATE, _OPENAI_RATE)
        self._items: dict[str, str] = {}  # by id, in the order they began
        self._final: set[str] = set()

    def signature(self, key: str) -> tuple[bytes, str]:
        return b"Authorization", f"Bearer {key}"

    def greeting(self) -> dict:
        # The name behind the proxy's "openai/": this goes through to OpenAI.
        options: dict = {"model": self._model.rsplit("/", 1)[-1], "delay": "medium"}
        if self._language:
            options["languages"] = [self._language]
        if self._prompt:
            options["prompt"] = self._prompt
            words = cloud_client.terms(self._prompt)
            words = [word for word in words if not re.search(r"[<>\r\n]", word)]
            if words:
                options["keywords"] = words
        audio = {
            "format": {"type": "audio/pcm", "rate": _OPENAI_RATE},
            "transcription": options,
            "turn_detection": None,
        }
        return {
            "type": "session.update",
            "session": {"type": "transcription", "audio": {"input": audio}},
        }

    def audio(self, block) -> dict:
        data = base64.b64encode(pcm16(self._resampler.process(block))).decode("ascii")
        return {"type": "input_audio_buffer.append", "audio": data}

    def ending(self) -> dict:
        self._ended = True
        return {"type": "input_audio_buffer.commit"}

    def take(self, message: dict) -> None:
        kind = str(message.get("type") or "")
        item = str(message.get("item_id") or "")
        if kind == "session.updated":
            self.accepted = True
        elif kind == "error" or kind.endswith("input_audio_transcription.failed"):
            raise self._error(message.get("error"))
        elif kind == "input_audio_buffer.committed":
            self._items.setdefault(item, "")
        elif kind.endswith("input_audio_transcription.delta") and item not in self._final:
            self._items[item] = self._items.get(item, "") + str(message.get("delta") or "")
        elif kind.endswith("input_audio_transcription.completed"):
            self._items[item] = str(message.get("transcript") or "")
            self._final.add(item)

    @property
    def text(self) -> str:
        return joined(self._items.values())

    @property
    def settled(self) -> bool:
        return self._ended and bool(self._items) and self._final >= self._items.keys()

    done = settled


class Google(_Dialect):
    """Google's Live API with the start and the end of the turn told by the
    app. Word for word: its other mode takes what is said for instructions."""

    path = (
        "/ws/google.ai.generativelanguage.v1beta.GenerativeService.BidiGenerateContent"
    )

    def __init__(self, *args):
        super().__init__(*args)
        self._segments: list[str] = []
        self._partial = ""
        self._turn_over = self._heard_out = False
        self._over_at: float | None = None

    def signature(self, key: str) -> tuple[bytes, str]:
        return b"x-goog-api-key", key

    def greeting(self) -> dict:
        options: dict = {}
        if self._language in cloud_client._GOOGLE_LANGUAGES:
            options["languageCodes"] = [cloud_client._GOOGLE_LANGUAGES[self._language]]
        words = cloud_client.terms(self._prompt)
        if words:
            options["customVocabulary"] = words
        return {"setup": {
            "model": f"models/{self._model.removeprefix('models/')}",
            "generationConfig": {"responseModalities": ["TEXT"]},
            "realtimeInputConfig": {"automaticActivityDetection": {"disabled": True}},
            "inputAudioTranscription": options,
        }}  # fmt: skip

    def beginning(self) -> list[dict]:
        return [{"realtimeInput": {"activityStart": {}}}]

    def audio(self, block) -> dict:
        data = base64.b64encode(pcm16(block)).decode("ascii")
        kind = f"audio/pcm;rate={SAMPLE_RATE}"
        return {"realtimeInput": {"audio": {"data": data, "mimeType": kind}}}

    def ending(self) -> dict:
        self._ended, self._over_at = True, None
        self._turn_over = self._heard_out = False
        return {"realtimeInput": {"activityEnd": {}}}

    def take(self, message: dict) -> None:
        if "setupComplete" in message:
            self.accepted = True
        if "goAway" in message:
            self.leaving = True
        if message.get("error"):
            raise self._error(message["error"])
        content = message.get("serverContent")
        if not isinstance(content, dict):
            return
        guess, segment = map(content.get, ("interimInputTranscription", "inputTranscription"))
        if isinstance(guess, dict):
            self._partial = str(guess.get("text") or "")
        if isinstance(segment, dict):
            self._segments.append(str(segment.get("text") or ""))
            self._partial = ""
            self._heard_out = self._ended and bool(self._segments[-1].strip())
        if content.get("turnComplete"):
            self._turn_over = True
        over = self._turn_over or content.get("generationComplete")
        if over and self._over_at is None:
            self._over_at = time.monotonic()

    @property
    def text(self) -> str:
        return joined((*self._segments, self._partial))

    @property
    def settled(self) -> bool:
        return self._ended and self._over_at is not None

    @property
    def done(self) -> bool:
        # The text has no fixed place in the order of the messages: the last
        # words may come after the turn is said to be over.
        if not self.settled:
            return False
        if self._turn_over and self._heard_out and not self._partial:
            return True
        return time.monotonic() - self._over_at >= _LATE_TEXT_S[bool(self._partial)]


def dialect(provider: str, *args) -> _Dialect:
    """The one `provider` speaks."""
    return (Google if provider == GOOGLE else OpenAi)(provider, *args)
