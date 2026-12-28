"""The requests to a hosted speech-to-text provider: list its models, and turn
one recording into text (ADR-0015).

One function per question, every failure a `CloudError` whose `kind` says what
it means for the fallback engine. Three dialects: OpenAI's
``/v1/audio/transcriptions`` (LiteLLM and other compatible servers speak it,
too) and Google's ``/v1beta/interactions``.

Three rules hold for every request here:

- The recording goes to the configured server and nowhere else: no redirect is
  followed.
- Google keeps an interaction for 55 days unless told otherwise, so
  ``"store": false`` is part of every request to it.
- No error carries the API key, not even one the server quotes back.

Qt-free; `requests` is imported by the first request, not at startup.
"""

from __future__ import annotations

import base64
import io
import json
import logging
import re
import time
from urllib.parse import urlsplit

from . import cloud_providers, netutil
from .cloud_providers import GOOGLE, LITELLM
from .http_body import read_body

log = logging.getLogger(__name__)

# What a failure means. An outage ends by itself, so the app may ask again; the
# other two need the user, or are about this one recording.
UNREACHABLE = "unreachable"  # no connection, no answer in time, a server error
BUSY = "busy"  # the limit or the budget of the account is used up
KEY = "key"  # the API key is missing, wrong or not allowed to do this
REJECTED = "rejected"  # the server refused this request

# How much of an answer is ever read. A long transcript is a few hundred KiB;
# a LiteLLM proxy with a thousand models describes them in a few MiB.
_MAX_ANSWER_BYTES = 16 * 1024 * 1024
_MIN_CONNECT_S = 3.0
_MAX_PAGES = 10  # of Google's model list, 1000 names each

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


class CloudError(RuntimeError):
    """A request that brought no answer to work with. The message names the
    provider and is worded for the user; it carries no secret."""

    def __init__(self, message: str, kind: str, status: int | None = None):
        super().__init__(message)
        self.kind = kind
        self.status = status

    @property
    def outage(self) -> bool:
        """Whether asking again later can help without the user."""
        return self.kind in (UNREACHABLE, BUSY)


class _Upload(io.BytesIO):
    """A request body that gives up at `deadline`. Handed to `requests` as a
    stream, so that the timeout counts for each block and not for the whole
    recording, which a slow line needs longer for."""

    def __init__(self, body: bytes, deadline: float, who: str):
        super().__init__(body)
        self._deadline, self._who = deadline, who

    def read(self, size: int | None = -1) -> bytes:
        if time.monotonic() > self._deadline:
            raise CloudError(f"{self._who} took the recording too slowly", UNREACHABLE)
        return super().read(size)


# ------------------------------------------------------------------- requests


def _secrets(provider: str, conn: dict) -> tuple[str, ...]:
    url = cloud_providers.base_url(provider, conn)
    return netutil.secret_forms(url, conn.get("api_key") or "", *netutil.url_tokens(url))


def _request(
    provider: str,
    conn: dict,
    path: str,
    *,
    within: float,
    body: bytes | None = None,
    content_type: str = "",
    seconds: float = 0.0,
):
    """The parsed JSON answer to a GET, or to a POST of `body`. `within` is
    how long the server may stay silent, `seconds` the length of the recording
    in `body`: uploading and transcribing it may take longer accordingly."""
    import requests

    who = cloud_providers.provider_name(provider)
    key = conn.get("api_key") or ""
    secrets = _secrets(provider, conn)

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
    uploaded_by = time.monotonic() + within + seconds
    if body is not None:
        headers["Content-Type"] = content_type
        body = _Upload(body, uploaded_by, who)
    try:
        response = requests.request(
            "GET" if body is None else "POST",
            cloud_providers.base_url(provider, conn) + path,
            data=body,
            headers=headers,
            auth=sign if key else None,
            # Half, because a host often has two addresses, tried in turn.
            timeout=(max(_MIN_CONNECT_S, within / 2), answer),
            verify=netutil.verify(),
            stream=True,
            allow_redirects=False,
        )
        try:
            raw = read_body(
                response,
                uploaded_by + answer,
                _MAX_ANSWER_BYTES,
                who,
                lambda text: CloudError(text, UNREACHABLE),
            )
        finally:
            response.close()
    except requests.RequestException as exc:
        # The ones that are a ValueError, too, are about the address.
        kind = REJECTED if isinstance(exc, ValueError) else UNREACHABLE
        reason = netutil.describe_error(exc, secrets)
        raise CloudError(f"{who}: {reason}", kind) from exc
    if response.status_code != 200:
        raise _refusal(who, response, raw, secrets)
    try:
        return json.loads(raw)
    except ValueError as exc:
        raise CloudError(
            f"{who} did not answer in the expected format. Check the server address", REJECTED
        ) from exc


def _refusal(who: str, response, raw: bytes, secrets: tuple[str, ...]) -> CloudError:
    """The `CloudError` for an answer with any other status than 200."""
    status = response.status_code
    if 300 <= status < 400:
        other = urlsplit(response.headers.get("location", ""))
        host = other.netloc.rpartition("@")[2] or "another address"
        return CloudError(
            f"{who} redirects to {netutil.redact(f'{other.scheme}://{host}', secrets)}, which "
            "was sent nothing. If that is the right one, enter it as the server address",
            REJECTED,
            status,
        )
    code, detail = _error_text(raw)
    detail = re.sub(r"\s+", " ", netutil.redact(detail, secrets)).strip().rstrip(".")[:160]
    more = f": {detail}" if detail else ""
    # Google answers a wrong key with a plain 400.
    if status in (401, 402, 403) or "API_KEY_INVALID" in code:
        if "API_KEY_INVALID" in code or code == "invalid_api_key":
            more = ""
        return CloudError(f"{who} did not accept the API key{more}", KEY, status)
    if status == 429:
        return CloudError(f"{who} is at its limit for this key{more}", BUSY, status)
    if status == 408 or status >= 500:
        return CloudError(f"{who} has a problem (HTTP {status}){more}", UNREACHABLE, status)
    return CloudError(f"{who} refused the request (HTTP {status}){more}", REJECTED, status)


def _error_text(raw: bytes) -> tuple[str, str]:
    """The error code and the message in an error body, as far as it has them."""
    try:
        data = json.loads(raw)
    except ValueError:
        return "", ""  # a proxy's HTML page says nothing the status does not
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
    return [(str(row.get("id") or ""), _text(row.get("mode")), "") for row in rows]


def _litellm_models(conn: dict, within: float) -> list[tuple[str, str | None, str]]:
    found = []
    for row in _rows(_request(LITELLM, conn, "/model/info", within=within), "data"):
        info, params = row.get("model_info"), row.get("litellm_params")
        mode = info.get("mode") if isinstance(info, dict) else None
        behind = params.get("model") if isinstance(params, dict) else None
        found.append((str(row.get("model_name") or ""), _text(mode), str(behind or "")))
    return found


def _google_models(conn: dict, within: float) -> list[tuple[str, str | None, str]]:
    from urllib.parse import quote

    found, token = [], ""
    for _page in range(_MAX_PAGES):
        path = "/v1beta/models?pageSize=1000" + (f"&pageToken={quote(token)}" if token else "")
        answer = _request(GOOGLE, conn, path, within=within)
        for row in _rows(answer, "models"):
            found.append((str(row.get("name") or "").removeprefix("models/"), None, ""))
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
) -> str:
    """The text of `wav`, a recording of `seconds`. `language` is a code of
    `choices.LANGUAGES`, "" to let the model recognise it."""
    if provider == GOOGLE:
        return _google_transcribe(conn, model, wav, within, seconds, language, prompt)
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
    answer = _request(
        provider, conn, path, within=within, body=body, content_type=content_type, seconds=seconds
    )
    text = answer.get("text") if isinstance(answer, dict) else None
    if not isinstance(text, str):
        who = cloud_providers.provider_name(provider)
        raise CloudError(f"{who} answered without a transcript", REJECTED)
    return text.strip()


def _google_transcribe(
    conn: dict, model: str, wav: bytes, within: float, seconds: float, language: str, prompt: str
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
        within=within,
        body=json.dumps(request).encode(),
        content_type="application/json",
        seconds=seconds,
    )
    steps = answer.get("steps") if isinstance(answer, dict) else None
    if not isinstance(steps, list) or answer.get("status") not in (None, "completed"):
        raise CloudError("Google Gemini answered without a transcript", REJECTED)
    parts = []
    for step in steps:
        if isinstance(step, dict) and step.get("type") == "model_output":
            for item in step.get("content") or ():
                if isinstance(item, dict) and item.get("type") == "text":
                    parts.append(str(item.get("text") or ""))
    return "".join(parts).strip()

