"""The requests to a hosted speech-to-text provider: list its models, and turn
one recording into text (ADR-0015).

One function per question, every failure a `CloudError` (`cloud_errors`) whose
`kind` says what it means for the fallback engine. Three dialects: OpenAI's
``/v1/audio/transcriptions`` (LiteLLM and other compatible servers speak it,
too) and Google's ``/v1beta/interactions``.

Three rules hold for every request here:

- The recording goes to the configured server and nowhere else: no redirect is
  followed, and no proxy is asked for a server on this PC.
- Google keeps an interaction for 55 days unless told otherwise, so
  ``"store": false`` is part of every request to it.
- No error carries the API key or the initial prompt, not even one the server
  quotes back, and none has the exception it came from attached: a traceback in
  the log would show what that one says.

Qt-free; `requests` is imported by the first request, not at startup.
"""

from __future__ import annotations

import base64
import io
import json
import logging
import re
import threading
import time
from collections.abc import Callable

from . import cloud_providers, netutil
from .cloud_errors import (  # the kinds for everyone who asks this module
    BUSY,
    KEY,
    REJECTED,
    UNREACHABLE,
    CloudError,
    GivenUp,
    TimedOut,
    refusal,
    refused_status,
    secrets_of,
    unexpected,
)
from .cloud_providers import GOOGLE, LITELLM
from .http_body import read_body

log = logging.getLogger(__name__)

# How much of an answer is ever read. A long transcript is a few hundred KiB;
# a LiteLLM proxy with a thousand models describes them in a few MiB.
_MAX_ANSWER_BYTES = 16 * 1024 * 1024
_MIN_CONNECT_S = 3.0
_SLICE_S = 0.1  # how often a wait asks whether anybody still wants the answer
_MAX_PAGES = 10  # of Google's model list, 1000 names each
_MAX_NAME_CHARS = 200

# Google wants a region with the language. Without an entry here the language
# is left for the model to recognise.
_GOOGLE_LANGUAGES = {
    "de": "de-DE", "en": "en-US", "fr": "fr-FR", "es": "es-US", "it": "it-IT",
    "pt": "pt-BR", "nl": "nl-NL", "pl": "pl-PL", "cs": "cs-CZ", "sk": "sk-SK",
    "hu": "hu-HU", "ro": "ro-RO", "bg": "bg-BG", "el": "el-GR", "sv": "sv-SE",
    "da": "da-DK", "no": "nb-NO", "fi": "fi-FI", "ru": "ru-RU", "uk": "uk-UA",
    "tr": "tr-TR", "ar": "ar-EG", "he": "he-IL", "hi": "hi-IN", "id": "id-ID",
    "vi": "vi-VN", "th": "th-TH", "zh": "cmn-Hans-CN", "ja": "ja-JP", "ko": "ko-KR",
    "ca": "ca-ES", "hr": "hr-HR", "sl": "sl-SI", "sr": "sr-RS",
}  # fmt: skip
# Google takes terms, not a text to go on from: what of the prompt reads as one.
_MAX_TERMS = 1000
_MAX_TERM_CHARS = 60
_TERM_SEPARATORS = re.compile(r"[,;\n，、；]")
# What nobody can have said: control characters but line breaks and tabs, halves
# of a character, which no file can store, and what is there to show a text as
# another one than it is, overrides of the direction of writing and invisible
# "tag" letters. The joiners and marks that Persian, Hindi or an emoji need stay.
_UNSPOKEN = re.compile(
    "[\x00-\x08\x0b-\x1f\x7f-\x9f\u202a-\u202e\u2066-\u2069\ud800-\udfff\U000e0000-\U000e007f]"
)


class _Upload(io.BytesIO):
    """A request body that gives up at `deadline`. Handed to `requests` as a
    stream, so that the timeout counts for each block and not for the whole
    recording, which a slow line needs longer for. `begun` is set by the first
    block, which goes out once the connection stands."""

    def __init__(self, body: bytes, deadline: float, who: str, begun: threading.Event):
        super().__init__(body)
        self.deadline, self._who, self._begun = deadline, who, begun

    def read(self, size: int | None = -1) -> bytes:
        self._begun.set()
        if time.monotonic() > self.deadline:
            raise TimedOut(f"{self._who} took the recording too slowly")
        return super().read(size)


# ------------------------------------------------------------------- requests


def _in_time(work, who: str, begun: threading.Event, connect: float, total: float, wanted):
    """What `work` returns or raises — or a `TimedOut` when `begun` is not set
    within `connect` seconds, or the whole takes longer than `total`, and a
    `GivenUp` as soon as `wanted` says no. `requests` limits single waits only:
    a name lookup, one address tried after the other or headers that arrive
    byte by byte can take any time. What is given up on ends on its own thread,
    and nobody hears of it."""
    result: list = []
    finished = threading.Event()

    def run() -> None:
        try:
            result.append((work(), None))
        except BaseException as exc:
            result.append((None, exc))
        finished.set()

    if not wanted():
        raise GivenUp
    began = time.monotonic()
    threading.Thread(target=run, name="cloud-request", daemon=True).start()
    while True:
        left = began + (total if begun.is_set() else connect) - time.monotonic()
        if finished.wait(min(max(0.0, left), _SLICE_S)):
            break
        if left <= 0:
            raise TimedOut(f"{who} did not answer in time")
        if not wanted():
            raise GivenUp
    answer, error = result[0]
    if error is not None:
        raise error
    return answer


def _request(
    provider: str,
    conn: dict,
    path: str,
    *,
    within: float,
    body: bytes | None = None,
    content_type: str = "",
    seconds: float = 0.0,
    prompt: str = "",
    wanted: Callable[[], bool] = lambda: True,
):
    """The parsed JSON answer to a GET, or to a POST of `body`. `within` is
    how long the server may stay silent, `seconds` the length of the recording
    in `body`: uploading and transcribing it may take longer accordingly.
    `prompt` is what of the user's words is in `body`, for errors that quote it."""
    import requests

    who = cloud_providers.provider_name(provider)
    key = conn.get("api_key") or ""
    secrets = (*secrets_of(provider, conn), *quotable(prompt))

    def sign(request):
        # As `auth`, so that an entry in ~/.netrc cannot take the key's place.
        name, value = ("x-goog-api-key", key) if provider == GOOGLE else (
            "Authorization", f"Bearer {key}"
        )
        request.headers[name] = value
        return request

    # An uncompressed answer: see http_body on why.
    headers = {"Accept-Encoding": "identity"}
    answer = within + seconds / 4
    # A host often has two addresses, tried in turn: time for a dead first one.
    connect = max(2 * _MIN_CONNECT_S, within)
    patient_until = time.monotonic() + within
    uploaded_by = patient_until + connect + seconds
    begun = threading.Event()
    if body is not None:
        headers["Content-Type"] = content_type
        body = _Upload(body, uploaded_by, who, begun)
    # A server on this PC is asked directly, whatever the system's proxy is.
    direct = {"http": "", "https": ""} if cloud_providers.on_this_pc(provider, conn) else None

    def cut_off(text: str) -> CloudError:
        late = time.monotonic() >= patient_until
        return TimedOut(text) if late else CloudError(text, UNREACHABLE)

    def exchange():
        response = requests.request(
            "GET" if body is None else "POST",
            cloud_providers.base_url(provider, conn) + path,
            data=body,
            headers=headers,
            auth=sign if key else None,
            timeout=(connect / 2, answer),
            proxies=direct,
            verify=netutil.verify(),
            stream=True,
            allow_redirects=False,
        )
        try:
            return response, read_body(
                response, uploaded_by + answer, _MAX_ANSWER_BYTES, who, cut_off
            )
        finally:
            response.close()

    # A question without a body has no sign of life before its answer.
    total = uploaded_by + answer - time.monotonic() if body is not None else 2 * connect
    try:
        response, raw = _in_time(
            exchange, who, begun, connect if body is not None else total, total, wanted
        )
    except (CloudError, GivenUp) as exc:
        if body is not None:
            body.deadline = 0.0  # stop an upload that was given up on
        raise exc from None
    except Exception as exc:
        # Not only what `requests` raises: an address it cannot take apart or
        # a missing certificate bundle arrive as they are. The ones that are a
        # ValueError are about the address.
        kind = REJECTED if isinstance(exc, ValueError) else UNREACHABLE
        log.debug("the request failed:\n%s", netutil.describe_traceback(exc, secrets))
        text = f"{who}: {netutil.describe_error(exc, secrets)}"
        late = isinstance(exc, requests.exceptions.Timeout)
        raise (TimedOut(text) if late else CloudError(text, kind)) from None
    if response.status_code != 200:
        raise _refusal(who, response, raw, secrets)
    answered = _parsed(raw)
    if answered is None:
        raise unexpected(who)
    return answered


def _parsed(raw: bytes | str):
    """The JSON in `raw`, or None when it is none."""
    try:
        return json.loads(raw)
    except (ValueError, RecursionError):  # the second: nested without end
        return None


def _refusal(who: str, response, raw: bytes, secrets: tuple[str, ...]) -> CloudError:
    """The `CloudError` for an answer with any other status than 200."""
    status = response.status_code
    code, detail = _error_text(raw)
    # Google answers a wrong key with a plain 400.
    if "API_KEY_INVALID" in code:
        return refusal(who, KEY, "", secrets, status)
    return refused_status(who, status, detail, secrets, response.headers.get("location"))


def _error_text(raw: bytes) -> tuple[str, str]:
    """The error code and the message in an error body, as far as it has them.
    A proxy's HTML page says nothing the status does not."""
    data = _parsed(raw)
    if isinstance(data, list) and data:  # Google wraps some errors in a list
        data = data[0]
    error = data.get("error", data) if isinstance(data, dict) else {}
    if not isinstance(error, dict):
        return "", str(error)
    code = str(error.get("code") or "")
    details = error.get("details")
    for detail in details if isinstance(details, list) else ():
        if isinstance(detail, dict) and detail.get("reason"):
            code = str(detail["reason"])
    message = str(error.get("message") or error.get("detail") or "")
    # LiteLLM quotes its own errors as the text of a dict.
    quoted = re.fullmatch(r"\{'error': (['\"])(.*)\1\}", message, re.DOTALL)
    return code, quoted[2] if quoted else message


# --------------------------------------------------------------------- models


def list_models(provider: str, conn: dict, within: float) -> list[tuple[str, str | None, str]]:
    """What the provider offers this key, as `(id, what it does, model behind
    it)` for `cloud_providers.models` — the second None and the third "" where
    the server does not say. Costs nothing, so it is also the test of the
    connection."""
    found = _listed_models(provider, conn, within)
    # A name that cannot be shown or stored as it is belongs to no real model.
    return [row for row in found if row[0].isprintable() and len(row[0]) <= _MAX_NAME_CHARS]


def _listed_models(
    provider: str, conn: dict, within: float
) -> list[tuple[str, str | None, str]]:
    if provider == GOOGLE:
        return _google_models(conn, within)
    if provider == LITELLM:
        try:
            return _litellm_models(conn, within)
        except CloudError as exc:
            # Another OpenAI-compatible server, or a key without that right.
            if exc.kind == UNREACHABLE or exc.status == 401:
                raise
            log.debug("no /model/info (%s) — asking /v1/models", exc)
    rows = _rows(_request(provider, conn, "/v1/models", within=within), "data")
    return [(_text(row.get("id")) or "", _text(row.get("mode")), "") for row in rows]


def _litellm_models(conn: dict, within: float) -> list[tuple[str, str | None, str]]:
    found = []
    for row in _rows(_request(LITELLM, conn, "/model/info", within=within), "data"):
        info, params = row.get("model_info"), row.get("litellm_params")
        mode = info.get("mode") if isinstance(info, dict) else None
        behind = params.get("model") if isinstance(params, dict) else None
        name = _text(row.get("model_name")) or ""
        found.append((name, _text(mode), _text(behind) or ""))
    return found


def _google_models(conn: dict, within: float) -> list[tuple[str, str | None, str]]:
    from urllib.parse import quote

    found, token = [], ""
    for _page in range(_MAX_PAGES):
        path = "/v1beta/models?pageSize=1000" + (f"&pageToken={quote(token)}" if token else "")
        answer = _request(GOOGLE, conn, path, within=within)
        for row in _rows(answer, "models"):
            name = _text(row.get("name")) or ""
            found.append((name.removeprefix("models/"), None, ""))
        token = str(answer.get("nextPageToken") or "")
        if not token:
            break
    return found


def _rows(answer, key: str) -> list[dict]:
    rows = answer.get(key) if isinstance(answer, dict) else None
    if not isinstance(rows, list):
        raise CloudError("the server did not send a list of models", REJECTED)
    return [row for row in rows if isinstance(row, dict)]


def _text(value) -> str | None:
    return value if isinstance(value, str) and value else None


# -------------------------------------------------------------- transcription


def terms(prompt: str) -> list[str]:
    """The words and names of an initial prompt, for a provider that takes a
    vocabulary. A sentence in it is no term and left out."""
    found = (part.strip().strip(".") for part in _TERM_SEPARATORS.split(prompt))
    unique = dict.fromkeys(term for term in found if 0 < len(term) <= _MAX_TERM_CHARS)
    return list(unique)[:_MAX_TERMS]


def quotable(prompt: str) -> tuple[str, ...]:
    """What a server may quote of `prompt` in an error, for `netutil.redact`:
    the user's own words belong into no log. Nothing below four characters,
    which would blank out half of a message."""
    return tuple(part for part in (prompt.strip(), *terms(prompt)) if len(part) >= 4)


def transcribe(
    provider: str,
    conn: dict,
    model: str,
    wav: bytes,
    *,
    within: float,
    seconds: float,
    language: str = "",
    prompt: str = "",
    wanted: Callable[[], bool] = lambda: True,
) -> str:
    """The text of `wav`, a recording of `seconds`. `language` is a code of
    `choices.LANGUAGES`, "" to let the model recognise it. Once `wanted` says
    no, nothing more is sent and `GivenUp` is raised."""
    limits = {"within": within, "seconds": seconds, "prompt": prompt, "wanted": wanted}
    if provider == GOOGLE:
        return _google_transcribe(conn, model, wav, language, prompt, limits)
    from urllib3.filepost import encode_multipart_formdata

    fields: list[tuple] = [("file", ("recording.wav", wav, "audio/wav")), ("model", model)]
    if language:
        # gpt-transcribe wants a list, every other model the one field.
        listed = cloud_providers.base_model(model) == "gpt-transcribe"
        fields.append(("languages[]" if listed else "language", language))
    if prompt:
        fields.append(("prompt", prompt))
    body, content_type = encode_multipart_formdata(fields)
    path = "/v1/audio/transcriptions"
    answer = _request(provider, conn, path, body=body, content_type=content_type, **limits)
    text = answer.get("text") if isinstance(answer, dict) else None
    if not isinstance(text, str):
        who = cloud_providers.provider_name(provider)
        raise CloudError(f"{who} answered without a transcript", REJECTED)
    return _spoken(text)


def _google_transcribe(
    conn: dict, model: str, wav: bytes, language: str, prompt: str, limits: dict
) -> str:
    options: dict = {}
    if language in _GOOGLE_LANGUAGES:
        options["language_codes"] = [_GOOGLE_LANGUAGES[language]]
    vocabulary = terms(prompt)
    if vocabulary:
        options["custom_vocabulary"] = vocabulary
    audio = base64.b64encode(wav).decode("ascii")
    request = {
        "model": model,
        "input": [{"type": "audio", "data": audio, "mime_type": "audio/wav"}],
        "store": False,  # see the module docstring
    }
    if options:
        request["generation_config"] = {"transcription_config": options}
    answer = _request(
        GOOGLE,
        conn,
        "/v1beta/interactions",
        body=json.dumps(request).encode(),
        content_type="application/json",
        **limits,
    )
    steps = answer.get("steps") if isinstance(answer, dict) else None
    if not isinstance(steps, list) or answer.get("status") not in (None, "completed"):
        raise CloudError("Google Gemini answered without a transcript", REJECTED)
    parts = []
    for step in steps:
        if isinstance(step, dict) and step.get("type") == "model_output":
            for item in step.get("content") or ():
                if isinstance(item, dict) and item.get("type") == "text":
                    said = item.get("text", "")  # left out when it is empty
                    if not isinstance(said, str):
                        raise unexpected("Google Gemini")
                    parts.append(said)
    return _spoken("".join(parts))


def _spoken(text: str) -> str:
    """A transcript without the characters nobody can have said."""
    return _UNSPOKEN.sub("", text).strip()

