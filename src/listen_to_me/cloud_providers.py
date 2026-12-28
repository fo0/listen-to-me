"""The hosted speech-to-text providers: what they are called, which models they
have and which of those the app recommends (ADR-0015).

Data and pure functions only — the requests are in `cloud_client`, the engine
is `transcriber_cloud.CloudTranscriber`. Qt-free, stdlib only.

A provider is a value of ``cfg["backend"]`` like the local engines are. Its
connection (key, server address) is stored once, in ``cfg["cloud"][provider]``,
and shared by the main and the fallback engine; the model is ``cloud_model``
beside the other engine keys.
"""

from __future__ import annotations

import ipaddress
import re
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date
from urllib.parse import urlsplit

from . import netutil

OPENAI = "openai"
GOOGLE = "google"
LITELLM = "litellm"

# (backend id, label shown in the dropdowns), like `choices.BACKENDS`.
CLOUD_BACKENDS = [
    (OPENAI, "OpenAI"),
    (GOOGLE, "Google Gemini"),
    (LITELLM, "LiteLLM"),
]
_NAMES = dict(CLOUD_BACKENDS)

# Where a provider lives. LiteLLM is the user's own proxy: its address is the
# `base_url` of its connection. The same entry works for any other server that
# speaks OpenAI's /v1/audio/transcriptions.
_BASE_URLS = {
    OPENAI: "https://api.openai.com",
    GOOGLE: "https://generativelanguage.googleapis.com",
}

# What a model is good for, as far as the app can tell.
SPEECH = "speech"  # turns a recording into text
OTHER = "other"  # known to do something else (chat, live streams, …)
UNKNOWN = "unknown"  # a name of the user's own that nothing explains


@dataclass(frozen=True)
class Rating:
    """What the app knows about a speech-to-text model: the stars, the price in
    US dollars per hour of audio (None: not looked up) and who makes it."""

    stars: int
    price: float | None
    maker: str
    retires: date | None = None


_RETIRES_2027_02_26 = date(2027, 2, 26)

# Stars: the word error rate in the Artificial Analysis speech-to-text
# benchmark (AA-WER, non-streaming, mostly English), read on 2026-12-28 with
# the prices: 3 = below 2.5 %, 2 = below 4 %, 1 = higher, or about to retire.
# In the order of that rate: the first one a server offers is the
# recommendation there. A model that is not in here is simply not rated.
RATINGS = {
    "voxtral-mini-transcribe-3.1": Rating(3, 0.21, "Mistral"),
    "gemini-transcribe-1": Rating(3, 0.19, "Google"),
    "gemini-3.5-transcribe": Rating(2, 0.30, "Google"),
    "gpt-transcribe": Rating(2, 0.27, "OpenAI"),
    "whisper-large-v3-turbo": Rating(1, 0.04, "Groq"),
    "gpt-4o-transcribe": Rating(1, None, "OpenAI", _RETIRES_2027_02_26),
    "gpt-4o-mini-transcribe": Rating(1, None, "OpenAI", _RETIRES_2027_02_26),
    "whisper-1": Rating(1, None, "OpenAI", _RETIRES_2027_02_26),
}
STARS_TIP = (
    "Stars: word error rate in the Artificial Analysis speech-to-text benchmark, "
    "which is mostly English. 3 = below 2.5 %, 2 = below 4 %, 1 = higher or "
    "retiring soon."
)

# What the dropdown lists before the provider was asked, best first.
_BUILT_IN = {
    OPENAI: ("gpt-transcribe", "gpt-4o-transcribe", "gpt-4o-mini-transcribe", "whisper-1"),
    GOOGLE: ("gemini-transcribe-1", "gemini-3.5-transcribe"),
    LITELLM: (),
}

# A speech-to-text model by its name, for a server that does not say what a
# model does. The second pattern wins: "gemini-transcribe-live-1" only takes
# live streams, and "…-diarize" needs parameters of its own.
_SPEECH_NAME = re.compile(
    r"transcri|whisper|speech-to-text|scribe|parakeet|canary|(^|[-_/.])(stt|asr)([-_/.]|$)"
)
_LIVE_NAME = re.compile(r"(^|[-_/.])(live|realtime|streaming)([-_/.]|$)")
_OTHER_NAME = re.compile(r"translat|diari[sz]|(^|[-_/.])tts([-_/.]|$)")
_DATED = re.compile(r"-\d{4}-\d{2}-\d{2}$")

# LiteLLM's `model_info.mode` for speech-to-text, and how the others read.
_SPEECH_MODE = "audio_transcription"
_MODE_NOTES = {
    "chat": "Chat",
    "responses": "Chat",
    "completion": "Text",
    "embedding": "Embedding",
    "audio_speech": "Text-to-speech",
    "image_generation": "Images",
    "video_generation": "Video",
    "realtime": "Live streams only",
    "rerank": "Reranking",
    "moderation": "Moderation",
}


@dataclass(frozen=True)
class CloudModel:
    """One row of a model dropdown."""

    id: str
    kind: str = SPEECH
    stars: int = 0  # 0 = not rated
    note: str = ""
    recommended: bool = False
    retiring: bool = False


def is_cloud(backend) -> bool:
    return backend in _NAMES


def provider_name(provider: str) -> str:
    """"OpenAI", "Google Gemini", "LiteLLM" — for notifications and labels."""
    return _NAMES.get(provider, provider)


def base_model(model_id: str) -> str:
    """The bare name of a model: no "openai/" or "models/" in front of it, no
    release date behind it."""
    return _DATED.sub("", model_id.strip().lower().rsplit("/", 1)[-1])


def default_model(provider: str) -> str:
    """The model an empty `cloud_model` stands for. "" for LiteLLM, which only
    has what its administrator put there."""
    built_in = _BUILT_IN.get(provider, ())
    return built_in[0] if built_in else ""


def selected_model(cfg) -> str:
    """The model of the cloud engine `cfg` selects, the default resolved."""
    return str(cfg["cloud_model"] or "").strip() or default_model(cfg["backend"])


# ---------------------------------------------------------------- connection


def connection(cfg, provider: str) -> dict:
    """The stored `{"api_key": …, "base_url": …}` of `provider`, as the strings
    they are sent as; {} for a config without the section."""
    try:
        stored = cfg["cloud"][provider]
    except (KeyError, TypeError):
        return {}
    if not isinstance(stored, dict):
        return {}
    return {key: str(value or "").strip() for key, value in stored.items()}


def base_url(provider: str, conn: dict) -> str:
    """The root the endpoints hang off, without a trailing slash or "/v1": a
    LiteLLM address is copied with either."""
    url = _BASE_URLS.get(provider) or str(conn.get("base_url") or "").strip()
    return re.sub(r"/v1$", "", url.rstrip("/"))


def server_name(provider: str, conn: dict) -> str:
    """The host the recordings go to, for the line that names it. "" while no
    usable address is entered."""
    url = base_url(provider, conn)
    if netutil.host_is_doubtful(url):
        return ""
    try:
        parts = urlsplit(url)
        host = parts.hostname or ""
        host = f"[{host}]" if ":" in host else host  # an IPv6 address
        return f"{host}:{parts.port}" if host and parts.port else host
    except ValueError:  # a port that is none, a bracket that never closes
        return ""


def on_this_pc(provider: str, conn: dict) -> bool:
    """Whether the server of `conn` runs on this PC, going by its address."""
    try:
        host = urlsplit(base_url(provider, conn)).hostname or ""
    except ValueError:
        return False
    if host == "localhost" or host.endswith(".localhost"):
        return True
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False  # a name, not an address


def travels_in_clear(provider: str, conn: dict) -> bool:
    """Whether key and recordings leave this PC unencrypted: plain http to
    anything but the PC itself."""
    plain = base_url(provider, conn).lower().startswith("http://")
    return plain and not on_this_pc(provider, conn)


def problem(provider: str, conn: dict, model: str) -> tuple[str, str] | None:
    """Why no request can go out, as `(field, reason)` — or None. The settings
    window asks on Save, the engine before every take, since a hand-edited
    config.json never passed the window. The reason never shows the value."""
    if provider == LITELLM:
        url = conn.get("base_url") or ""
        if not url:
            return ("base_url", "no server address is set")
        if not url.lower().startswith(("http://", "https://")):
            return ("base_url", "the server address must start with http:// or https://")
        if not server_name(provider, conn):
            return ("base_url", "the server address is not a usable URL")
    key = conn.get("api_key") or ""
    if not key and provider != LITELLM:  # a proxy may run without one
        return ("api_key", "no API key is set")
    if any(ord(char) < 32 or 127 <= ord(char) < 160 or ord(char) > 255 for char in key):
        return (
            "api_key",
            "the API key contains a character that cannot be sent (a line break, for "
            "example) — enter it again",
        )
    if not model:
        return ("model", "no model is selected")
    return None


# -------------------------------------------------------------------- models


def _rating(*names: str) -> Rating | None:
    for name in names:
        rating = RATINGS.get(base_model(name)) if name else None
        if rating is not None:
            return rating
    return None


def _day(when: date) -> str:
    return f"{when.day} {when:%b %Y}"


def _describe(provider: str, model_id: str, mode, runs: str, today: date) -> CloudModel:
    """`model_id` as a row. `mode` is what the server says the model does, or
    None; `runs` the model behind an alias of a proxy, or ""."""
    rating = _rating(model_id, runs)
    if rating is not None and mode in (None, "", _SPEECH_MODE):
        if rating.retires is not None and today >= rating.retires:
            return CloudModel(model_id, OTHER, note=f"Shut down on {_day(rating.retires)}")
        parts = [rating.maker] if provider == LITELLM else []
        if rating.retires is not None:
            parts.append(f"retires {_day(rating.retires)}")
        elif rating.price is not None:
            parts.append(f"about ${rating.price:.2f} / h")
        note = ", ".join(parts)
        return CloudModel(
            model_id,
            SPEECH,
            rating.stars,
            note[:1].upper() + note[1:] if rating.retires else note,
            retiring=rating.retires is not None,
        )
    names = f"{model_id} {runs}".lower()
    if mode and mode != _SPEECH_MODE:
        note = _MODE_NOTES.get(str(mode), str(mode).replace("_", " ").capitalize())
        return CloudModel(model_id, OTHER, note=note)
    if _LIVE_NAME.search(names):
        return CloudModel(model_id, OTHER, note="Live streams only")
    if mode == _SPEECH_MODE:
        return CloudModel(model_id, SPEECH, note="Speech-to-text")
    if _OTHER_NAME.search(names):
        return CloudModel(model_id, OTHER, note="Not for dictation")
    if _SPEECH_NAME.search(names):
        return CloudModel(model_id, SPEECH, note="Speech-to-text, by its name")
    if provider == LITELLM:
        return CloudModel(model_id, UNKNOWN, note="The server does not say what it does")
    return CloudModel(model_id, OTHER, note="Not for transcription")


def models(
    provider: str, listed: Iterable[tuple] | None = None, today: date | None = None
) -> list[CloudModel]:
    """The rows for `provider`: speech-to-text first, best rated first, one of
    them marked as recommended. `listed` is what `cloud_client.list_models`
    returned — `(id, mode or None, model behind it or "")` — or None before the
    provider was asked, which leaves the built-in list."""
    today = today or date.today()
    if listed is None:
        listed = [(name, None, "") for name in _BUILT_IN.get(provider, ())]
    rows: dict[str, CloudModel] = {}
    behind: dict[str, str] = {}
    for model_id, mode, runs in listed:
        # A proxy lists one name once per deployment behind it.
        if model_id and model_id not in rows:
            rows[model_id] = _describe(provider, model_id, mode, runs, today)
            behind[model_id] = runs
    order = list(RATINGS)

    def rank(row: CloudModel) -> tuple:
        known = next(
            (order.index(name) for name in map(base_model, (row.id, behind[row.id]))
             if name in RATINGS),
            len(order),
        )
        return ((SPEECH, UNKNOWN, OTHER).index(row.kind), -row.stars, known, row.id.lower())

    result = sorted(rows.values(), key=rank)
    if result and result[0].kind == SPEECH and result[0].stars >= 2:
        first = result[0]
        result[0] = CloudModel(first.id, first.kind, first.stars, first.note, True, first.retiring)
    return result


def describe(cfg) -> str:
    """"OpenAI · gpt-transcribe" — the engine `cfg` selects, in one line."""
    return f"{provider_name(cfg['backend'])} · {selected_model(cfg) or 'no model'}"
