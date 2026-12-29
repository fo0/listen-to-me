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
from dataclasses import dataclass, replace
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
OTHER = "other"  # known to do something else (chat, a stream of its own, …)
UNKNOWN = "unknown"  # a name of the user's own that nothing explains

# How a model shows its words while the recording still runs (ADR-0016).
STREAM = "stream"  # word by word, over one open connection (`cloud_stream`)
PAUSES = "pauses"  # a phrase at a time: the app sends one in a pause of the speaker


@dataclass(frozen=True)
class Rating:
    """What the app knows about a speech-to-text model: the stars, the price in
    US dollars per hour of audio, who makes it and how it does live text."""

    stars: int
    price: float
    maker: str
    retires: date | None = None
    live: str = PAUSES


_RETIRES_2027_02_26 = date(2027, 2, 26)

# Stars: the word error rate in the Artificial Analysis speech-to-text
# benchmark (AA-WER, for the STREAM models AA-WER Streaming over the same
# recordings, mostly English), read on 2026-12-29 with the prices: 3 = below
# 2.5 %, 2 = below 4 %, 1 = higher, or about to retire. In the order of that
# rate, which decides between equal stars. A model that is not in here is
# simply not rated.
RATINGS = {
    "voxtral-mini-transcribe-3.1": Rating(3, 0.21, "Mistral"),
    "gemini-transcribe-1": Rating(3, 0.19, "Google"),
    "gemini-transcribe-live-1": Rating(3, 0.38, "Google", live=STREAM),
    "gemini-3.5-transcribe": Rating(2, 0.30, "Google"),
    "gpt-transcribe": Rating(2, 0.27, "OpenAI"),
    "gpt-live-transcribe": Rating(2, 1.02, "OpenAI", live=STREAM),
    "whisper-large-v3-turbo": Rating(1, 0.04, "Groq"),
    "gpt-4o-transcribe": Rating(1, 0.36, "OpenAI", _RETIRES_2027_02_26),
    "gpt-4o-mini-transcribe": Rating(1, 0.18, "OpenAI", _RETIRES_2027_02_26),
    "whisper-1": Rating(1, 0.36, "OpenAI", _RETIRES_2027_02_26),
}
# The STREAM models the app can talk to, by the provider that offers them.
_STREAMS = {
    OPENAI: ("gpt-live-transcribe",),
    LITELLM: ("gpt-live-transcribe",),
    GOOGLE: ("gemini-transcribe-live-1",),
}
# Up to how many US dollars per hour of audio a model shows one or two "$".
_CHEAP, _MEDIUM = 0.30, 0.60
RATING_TIP = (
    "★ Quality: word error rate in the Artificial Analysis speech-to-text benchmark, "
    "which is mostly English. 3 = below 2.5 %, 2 = below 4 %, 1 = higher or "
    "retiring soon.\n"
    f"$ Cost per hour of speech: 1 = up to ${_CHEAP:.2f}, 2 = up to ${_MEDIUM:.2f}, "
    "3 = more.\n"
    "Full stream: with live text on, the words appear while you speak.\n"
    "Partial stream: with live text on, they appear a phrase at a time, about five seconds "
    "or longer. The price doubles only if the whole recording is sent again at the end."
)

# What the dropdown lists before the provider was asked, best first.
_BUILT_IN = {
    OPENAI: (
        "gpt-transcribe",
        "gpt-live-transcribe",
        "gpt-4o-transcribe",
        "gpt-4o-mini-transcribe",
        "whisper-1",
    ),
    GOOGLE: ("gemini-transcribe-1", "gemini-transcribe-live-1", "gemini-3.5-transcribe"),
    LITELLM: (),
}

# A speech-to-text model by its name, for a server that does not say what a
# model does. The second pattern wins: such a model only takes live streams, and
# the ones the app can talk to are in `_STREAMS`. "…-diarize" needs parameters
# of its own.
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
    cost: int = 0  # 1 to 3, 0 = not known
    live: str = PAUSES


def is_cloud(backend) -> bool:
    return backend in _NAMES


def provider_name(provider: str) -> str:
    """"OpenAI", "Google Gemini", "LiteLLM" — for notifications and labels."""
    return _NAMES.get(provider, provider)


def base_model(model_id: str) -> str:
    """The bare name of a model: no "openai/" or "models/" in front of it, no
    release date behind it."""
    return _DATED.sub("", model_id.strip().lower().rsplit("/", 1)[-1])


def streams(provider: str, model_id: str) -> bool:
    """Whether the app reaches `model_id` over an open connection. By the name
    alone, which is all the engine has: an alias of a proxy that says nothing
    of the model behind it is not one."""
    return base_model(model_id) in _STREAMS.get(provider, ())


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


def _is_broken(url: str) -> bool:
    """Whether something stands in `url` that no address has: a line break or a
    space from the clipboard, a character nobody sees. `urlsplit` drops some of
    them silently and then names a host that was never entered."""
    return any(char.isspace() or not char.isprintable() for char in url)


def server_name(provider: str, conn: dict) -> str:
    """The host the recordings go to, for the line that names it. "" while no
    usable address is entered."""
    url = base_url(provider, conn)
    if _is_broken(url) or netutil.host_is_doubtful(url):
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
    url = base_url(provider, conn)
    try:
        host = "" if _is_broken(url) else urlsplit(url).hostname or ""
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
        url = str(conn.get("base_url") or "").strip()
        if not url:
            return ("base_url", "no server address is set")
        if _is_broken(url):
            return ("base_url", "the server address contains a space or a line break")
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


def _price(rating: Rating, sent_again: bool) -> float:
    """US dollars per hour of speech. A model without a stream is paid twice when
    the recording goes out again (`cloud_final_pass`) after its phrases did."""
    return rating.price * (2 if sent_again and rating.live == PAUSES else 1)


def _cost(price: float) -> int:
    return 1 if price <= _CHEAP else 2 if price <= _MEDIUM else 3


def _describe(
    provider: str,
    model_id: str,
    mode,
    runs: str,
    today: date,
    live_text: bool,
    final_pass: bool,
) -> CloudModel:
    """`model_id` as a row. `mode` is what the server says the model does, or
    None; `runs` the model behind an alias of a proxy, or ""."""
    rating = _rating(model_id, runs)
    stream = streams(provider, model_id)
    if rating is not None and (stream or mode in (None, "", _SPEECH_MODE)):
        if rating.retires is not None and today >= rating.retires:
            return CloudModel(model_id, OTHER, note=f"Shut down on {_day(rating.retires)}")
        if rating.live == STREAM and not stream:
            behind = base_model(runs)
            named = f"Name it {behind} to use it" if streams(provider, behind) else ""
            return CloudModel(model_id, OTHER, note=named or _MODE_NOTES["realtime"])
        price = _price(rating, live_text and final_pass)
        if rating.retires is not None:
            parts = [f"Retires {_day(rating.retires)}"]
        elif stream:
            parts = ["Full stream", f"about ${price:.2f} / h"]
        elif live_text:
            parts = ["Partial stream", f"about ${price:.2f} / h"]
        else:
            parts = [f"About ${price:.2f} / h"]
        return CloudModel(
            model_id,
            SPEECH,
            rating.stars,
            ", ".join([*parts, rating.maker] if provider == LITELLM else parts),
            retiring=rating.retires is not None,
            cost=_cost(price),
            live=rating.live,
        )
    names = f"{model_id} {runs}".lower()
    if mode and mode != _SPEECH_MODE:
        note = _MODE_NOTES.get(str(mode), str(mode).replace("_", " ").capitalize())
        return CloudModel(model_id, OTHER, note=note)
    if _LIVE_NAME.search(names):
        return CloudModel(model_id, OTHER, note=_MODE_NOTES["realtime"])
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
    provider: str,
    listed: Iterable[tuple] | None = None,
    today: date | None = None,
    live_text: bool = False,
    final_pass: bool = False,
) -> list[CloudModel]:
    """The rows for `provider`: speech-to-text first, best rated first, one of
    them marked as recommended. `listed` is what `cloud_client.list_models`
    returned — `(id, mode or None, model behind it or "")` — or None before the
    provider was asked, which leaves the built-in list.

    `live_text` says whether the text is to appear while the recording runs;
    between equal stars the cheaper model is first then, and of two that cost the
    same the one with a stream. `final_pass` is `cloud_final_pass` of the config,
    which doubles the cost of live text for a model without one."""
    today = today or date.today()
    if listed is None:
        listed = [(name, None, "") for name in _BUILT_IN.get(provider, ())]
    rows: dict[str, CloudModel] = {}
    behind: dict[str, str] = {}
    for model_id, mode, runs in listed:
        # A proxy lists one name once per deployment behind it.
        if model_id and model_id not in rows:
            rows[model_id] = _describe(
                provider, model_id, mode, runs, today, live_text, final_pass
            )
            behind[model_id] = runs
    order = list(RATINGS)

    def rank(row: CloudModel) -> tuple:
        known = next(
            (order.index(name) for name in map(base_model, (row.id, behind[row.id]))
             if name in RATINGS),
            len(order),
        )
        live = (row.cost, row.live != STREAM) if live_text else ()
        kind = (SPEECH, UNKNOWN, OTHER).index(row.kind)
        return (kind, -row.stars, *live, known, row.id.lower())

    result = sorted(rows.values(), key=rank)
    if result and result[0].kind == SPEECH and result[0].stars >= 2:
        result[0] = replace(result[0], recommended=True)
    return result


def describe(cfg) -> str:
    """"OpenAI · gpt-transcribe" — the engine `cfg` selects, in one line."""
    return f"{provider_name(cfg['backend'])} · {selected_model(cfg) or 'no model'}"
