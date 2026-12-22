"""Optional transcript post-processing through an OpenAI-compatible API.

Works with any endpoint that speaks the /chat/completions protocol —
a local Ollama (http://localhost:11434/v1), LM Studio, llama.cpp server,
OpenWebUI, or a hosted API.
"""

from __future__ import annotations

import base64
import json
import logging
import re
import time
from urllib.parse import unquote

from . import netutil
from .choices import SOURCE_MIC, SOURCE_SYSTEM
from .config import clamp_setting

log = logging.getLogger(__name__)

# The ranges the Settings → Assistant spin boxes offer; hand-edited values
# outside them are clamped at the request (see config.clamp_setting).
_TIMEOUT_RANGE = (5, 600)
_TEMPERATURE_RANGE = (0.0, 2.0)

# How much of a response is ever read, and in which pieces. `requests`' own
# `timeout` bounds a single socket read, not the transfer, and `Response.json()`
# buffers a body of any size — so an endpoint that dribbles one byte every few
# seconds, or answers with a gigabyte, never trips the timeout and parks the
# `process` worker thread for good. `App.state` then stays "processing" until
# the app is restarted, and every hotkey press until then is refused. The
# configured timeout therefore doubles as a wall clock over the whole read.
# 1 MiB is far above a refined dictation (a few KiB) and far below anything
# that could exhaust memory.
_MAX_RESPONSE_BYTES = 1024 * 1024
_READ_CHUNK_BYTES = 8192


class AssistantError(RuntimeError):
    pass


def _read_body(response, deadline: float) -> bytes:
    """The response body, capped at `_MAX_RESPONSE_BYTES` and given up on once
    `deadline` (a `time.monotonic()` value) has passed.

    Both limits raise `AssistantError`, which is what the caller in
    ``app._process`` already turns into "assistant failed" plus the raw
    transcript — the dictation still lands at the cursor.

    Read with ``raw.read1``, not ``iter_content``: that one hands a chunk over
    only once it is *full* (or the stream ended), so a reply that arrives one
    byte per second kept this loop inside a single call for as long as it took
    to finish — the deadline below was never looked at, and a 5 s timeout
    became minutes of "processing" (#489). ``read1`` returns what one socket
    read delivered. A read that delivers nothing is still bounded by the
    socket timeout `requests` was given, so a plain transfer ends after the
    configured timeout plus at most one such read. (`refine` asks for an
    uncompressed body for that reason: while decompressing, urllib3 keeps
    reading inside one ``read1`` call for as long as the decoder yields
    nothing.)

    urllib3 has ``read1`` from 2.2 on, and `requests` still accepts older
    ones: there the body is read the old way — unbounded against a trickle,
    but working — rather than failing every take with an AttributeError.

    Reading ``raw`` directly also means urllib3's own errors arrive here
    unwrapped (``iter_content`` turned them into `requests` exceptions): a
    stalled read is reported as the timeout it is, anything else as a broken
    response, instead of a connection-pool repr in the notification.
    """
    try:
        from urllib3.exceptions import HTTPError as _TransportError
        from urllib3.exceptions import ReadTimeoutError as _ReadTimeout
    except ImportError:  # no urllib3 without requests; nothing to translate
        _TransportError = _ReadTimeout = ()  # type: ignore[assignment]

    read1 = getattr(response.raw, "read1", None)
    if read1 is None:
        pieces = response.iter_content(_READ_CHUNK_BYTES)
    else:
        pieces = iter(lambda: read1(_READ_CHUNK_BYTES, decode_content=True), b"")
    chunks: list[bytes] = []
    size = 0
    try:
        for chunk in pieces:
            if chunk:
                chunks.append(chunk)
                size += len(chunk)
                if size > _MAX_RESPONSE_BYTES:
                    raise AssistantError(
                        f"the assistant response exceeded {_MAX_RESPONSE_BYTES // 1024} KiB"
                    )
            # Checked after every read: a stalled transfer is exactly a
            # stream that keeps arriving without finishing.
            if time.monotonic() > deadline:
                raise AssistantError("the assistant did not finish its response in time")
    except _ReadTimeout as exc:
        raise AssistantError("the assistant did not finish its response in time") from exc
    except _TransportError as exc:
        raise AssistantError("the assistant's response broke off before it was complete") from exc
    return b"".join(chunks)


# The connection is shared by both recording sources (see profile()).
_SHARED_KEYS = ("base_url", "api_key", "temperature", "timeout")


def _gate(enabled, system_prompt) -> tuple[bool, str]:
    """One profile's `(enabled, system prompt)`, each as the type it claims.

    `enabled` is read the way ``config._coerce`` reads a bool default — a real
    bool or the unambiguous 0/1 of a hand-edit, never plain truthiness, so a
    stored ``"enabled": "false"`` cannot turn the feature ON (re-checked here
    because a dict built by hand never passed that merge). That is a type
    coercion, not a verdict on the configuration.

    The prompt is only *typed* here, never judged. A non-string becomes the
    empty string: `refine()` puts this value straight into the request body, so
    it has to be a `str` by the time it leaves `profile()` — but it is left
    empty rather than repaired into something plausible, because the one thing
    worse than no prompt is a prompt the user never wrote (the same rule that
    keeps a broken `system_audio` section from borrowing the dictation prompt,
    see `profile`). Whether an empty prompt can produce a request is
    `config_problem`'s answer, and that one reaches the user; switching the
    profile off here instead turned a feature the user had switched ON into a
    no-op whose only trace was one log line per process.
    """
    on = enabled if isinstance(enabled, bool) else (isinstance(enabled, int) and enabled == 1)
    return (on, system_prompt if isinstance(system_prompt, str) else "")


def profile(acfg: dict, source: str = SOURCE_MIC) -> dict:
    """The `assistant` section resolved for one recording source — flat, so it
    goes straight into `config_problem()` and `refine()`.

    The microphone hotkey and the system-audio one (#191) want opposite things
    from the assistant: a dictation wants punctuation and filler removal, a
    recorded meeting minutes or a summary. What they do not want twice is the
    connection — one endpoint, one key, one timeout — so `base_url`, `api_key`,
    `temperature` and `timeout` stay shared, and only the switch, the model and
    the prompt are per source. The top-level `enabled`/`system_prompt`/`model`
    ARE the microphone profile (not renamed, so no existing config.json needs a
    migration); `acfg["system_audio"]` holds the other one, and any `source`
    but `SOURCE_SYSTEM` is the microphone — the constants come from `choices`,
    which imports nothing from this package at module scope, so naming them
    here costs no import cycle. This is the one module whose wrong answer is a
    confidently wrong result rather than a missing one, so the comparison must
    not be a bare string literal: a mistyped constant is an ImportError at
    import time, while a mistyped `"sytem"` was a silent fall-through to the
    dictation prompt.

    An unreadable profile is reported DISABLED, never repaired from the other
    one: post-processing a recorded meeting with the dictation prompt is a
    confidently wrong result, while a feature nobody configured staying off is
    the right one. A profile that IS switched on but carries no prompt stays
    switched on, with an empty one, so `config_problem` can report it — the
    older answer (reporting it disabled) left a feature the user had turned on
    doing nothing at all, with nothing on screen to say why. Nothing here
    raises — a hand-edited config.json may cost the assistant, never the
    transcript already waiting for it.
    """
    # Only the shared keys the caller really stored: a value invented here
    # would shadow refine()'s own fallbacks for temperature and timeout.
    prof = {key: acfg[key] for key in _SHARED_KEYS if key in acfg}
    shared_model = acfg.get("model", "")
    if source == SOURCE_SYSTEM:
        # A missing section (a config hand-written before #191) or a scalar
        # where it belongs reads as switched off with an empty prompt, so not
        # even a caller that ignores `enabled` can send the dictation prompt to
        # a recorded meeting. config._merge already logs that shape and keeps
        # the defaults — this is the last line of defence, not the report.
        stored = acfg.get("system_audio")
        section = stored if isinstance(stored, dict) else {}
        # A blank model means "use the shared one" by design (one endpoint
        # usually serves one), so an unusable value falls back to it as well —
        # unlike the prompt, which has no right value to fall back to.
        model = section.get("model")
        model = (model.strip() if isinstance(model, str) else "") or shared_model
    else:
        section, model = acfg, shared_model
    enabled, prompt = _gate(section.get("enabled"), section.get("system_prompt"))
    return {**prof, "enabled": enabled, "model": model, "system_prompt": prompt}


_CONTROL = re.compile(r"[\x00-\x1f\x7f-\x9f]")
_NOT_LATIN_1 = re.compile(r"[^\x00-\xff]")


def _api_key(acfg: dict) -> str:
    """The key as it is sent: without surrounding whitespace, which the
    Settings field drops as well — a hand-edited config.json does not."""
    return str(acfg.get("api_key") or "").strip()


def _url_credentials(acfg: dict) -> str:
    """The "user:password" of the base URL as it is typed there, or "". Up to
    the last "@", although a URL ends it at the first "/", "?" or "#": a
    password with an unescaped one in it is still a password."""
    _scheme, _, rest = str(acfg.get("base_url") or "").strip().partition("://")
    return rest.rpartition("@")[0]


def secrets(acfg: dict) -> tuple[str, ...]:
    """What of `acfg` must not appear in a log line or a notification, for
    `netutil.redact`: the API key, and the credentials of the base URL — also
    as the Basic authorization header `requests` makes of them."""
    found = [_api_key(acfg)]
    typed = _url_credentials(acfg)
    if re.search("[/?#]", typed):
        # Not usable as credentials, and an error message quotes the pieces
        # such a URL falls into.
        found += [typed, *re.split("[/?#:]", typed)]
    elif typed:
        user, colon, password = typed.partition(":")
        # The user name alone is no secret, unless it is all there is: a token.
        found.append(password or user)
        header = unquote(user) + colon + unquote(password)
        found.append(base64.b64encode(header.encode("latin-1", "replace")).decode())
    # urllib drops these three from a URL, wherever they are.
    found += [re.sub("[\t\r\n]", "", secret) for secret in found]
    return tuple({form for secret in found if secret for form in (secret, unquote(secret))})


def config_problem(acfg: dict) -> tuple[str, str] | None:
    """Why `acfg` cannot produce a request, as `(config key, reason)` — or None.

    The assistant is the one feature whose misconfiguration is invisible until
    it is too late: it runs on the worker thread *after* a dictation, so an
    empty or scheme-less `base_url` surfaces as "Assistant failed (Invalid URL
    '/chat/completions': No scheme supplied)" once the recording is already
    done. Naming the problem up front — at Save, and again before the request
    goes out — turns that into something the user can act on.

    The missing prompt is the third answer, and it used to be a silent no-op
    instead: a profile with `"enabled": true` and a blank `system_prompt` was
    reported *disabled* by `profile()`, so the feature the user had switched on
    never ran, the settings window skipped it (it asks `profile()`, which
    already said disabled) and one log line per process was the only trace.
    Only a hand-edited config.json gets there — the settings window substitutes
    the default prompt for an empty field — but it belongs here for exactly the
    reason the other two do: a request with no system prompt tells the endpoint
    nothing about what to do with the transcript, and this is the one place
    that already reaches the user. A non-string is refused rather than stringified:
    `refine()` puts this value into the request body, and "5" is not a prompt
    anybody wrote.

    Qt-free on purpose: the settings window and the worker thread both ask,
    and the rule belongs to neither of them.
    """
    url = str(acfg.get("base_url") or "").strip()
    if not url:
        return ("base_url", "no API base URL is set")
    if not url.lower().startswith(("http://", "https://")):
        return ("base_url", "the API base URL must start with http:// or https://")
    # Both go into a request header: `requests` answers a line break in a key
    # by quoting the whole header, and a character outside latin-1 in either
    # with an error about a codec. The reasons never show the value.
    key = _api_key(acfg)
    if _CONTROL.search(key) or _NOT_LATIN_1.search(key):
        return (
            "api_key",
            "the API key contains a character that cannot be sent (a line break, for "
            "example) — enter it again",
        )
    if _NOT_LATIN_1.search(unquote(_url_credentials(acfg))):
        return (
            "base_url",
            "the user name or password in the API base URL contains a character that "
            "cannot be sent",
        )
    if not str(acfg.get("model") or "").strip():
        return ("model", "no model name is set")
    prompt = acfg.get("system_prompt")
    if not isinstance(prompt, str) or not prompt.strip():
        return ("system_prompt", "no system prompt is set")
    return None


_plaintext_key_warned = False


def _warn_if_key_travels_in_clear(url: str, api_key: str) -> None:
    """Say so, once, when the API key would leave this machine unencrypted.

    A plain-HTTP `base_url` is allowed on purpose — the documented default is a
    local Ollama, and a loopback endpoint never puts anything on a wire. A
    *remote* http:// endpoint does: the `Authorization: Bearer …` header and
    the whole transcript then travel in the clear, readable by anyone on the
    path. Refusing that would break legitimate internal gateways that are only
    reachable over http, so this only reports it — the user's own network, the
    user's call.

    Once per process: refine() runs after every dictation and this must not
    bury the log. Failing open (a URL urlparse cannot read is simply not
    warned about) — config_problem() has already vetted the scheme, and a
    warning helper must never be what breaks a dictation.
    """
    global _plaintext_key_warned
    if _plaintext_key_warned or not api_key:
        return
    import ipaddress
    from urllib.parse import urlparse

    try:
        parsed = urlparse(url)
        if parsed.scheme.lower() != "http":
            return
        host = (parsed.hostname or "").lower()
        if host == "localhost" or host.endswith(".localhost"):
            return
        try:
            if ipaddress.ip_address(host).is_loopback:
                return
        except ValueError:
            pass  # a hostname, not a literal address — not loopback
    except ValueError:
        return
    _plaintext_key_warned = True
    log.warning(
        "the assistant API key is sent to %s over plain HTTP — the key and every "
        "transcript travel unencrypted; use https:// for a remote endpoint",
        host or "the configured endpoint",
    )


_THINK_TAG = re.compile(r"<(/?)think>", re.IGNORECASE)


def _without_reasoning(answer: str) -> str:
    """`answer` without the thinking a reasoning model put in front of it.

    Many servers separate a model's reasoning from its answer, but not all do:
    then `content` starts with a `<think>…</think>` block — or holds only the
    closing tag, where the chat template already swallowed the opening one —
    and the thoughts landed at the cursor. An opened block that is never
    closed is a reply cut off while it was still thinking: no answer at all.

    Only the first tag decides, and only where it can be such a block. A text
    that is about the tag keeps it: an opening one further down, or a closing
    one set into a sentence ("the </think> tag").
    """
    tag = _THINK_TAG.search(answer)
    if tag is None:
        return answer
    if not tag[1]:
        if answer[: tag.start()].strip():
            return answer
        tag = _THINK_TAG.search(answer, tag.end())
        while tag is not None and not tag[1]:
            tag = _THINK_TAG.search(answer, tag.end())
        return "" if tag is None else answer[tag.end() :].strip()
    before, after = answer[: tag.start()], answer[tag.end() :]
    if re.search(r"[ \t\"'`“(]$", before) and re.match(r"[ \t]*\S", after):
        return answer
    return after.strip()


def refine(text: str, acfg: dict) -> str:
    problem = config_problem(acfg)
    if problem is not None:
        # A hand-edited config never passed through the settings window's
        # check — say what is missing instead of letting requests explain it.
        # Before the import, so the reason survives a stripped-down install.
        raise AssistantError(f"{problem[1]} (Settings → Assistant)")

    # Stripped exactly as config_problem() stripped it to accept it: a
    # hand-edited " https://host/v1 " passes that check, and the raw value
    # would then put the whitespace into the request URL.
    base_url = str(acfg["base_url"]).strip()
    api_key = _api_key(acfg)
    _warn_if_key_travels_in_clear(base_url, api_key)

    import requests

    url = base_url.rstrip("/") + "/chat/completions"
    # An uncompressed body, so that every socket read surfaces in _read_body
    # and the deadline is looked at (see there). A refined dictation is a few
    # KiB; compression buys nothing here.
    headers = {"Content-Type": "application/json", "Accept-Encoding": "identity"}
    if api_key:
        headers["Authorization"] = f"Bearer {api_key}"
    # Clamped, not rejected: a `timeout` of 0 raises deep inside urllib3 on
    # every dictation and a temperature of 7 is refused by the server — both
    # after the user already spoke. The clamp names the key once in the log.
    temperature = clamp_setting(
        "assistant.temperature", acfg.get("temperature", 0.2), *_TEMPERATURE_RANGE
    )
    timeout = clamp_setting("assistant.timeout", acfg.get("timeout", 120), *_TIMEOUT_RANGE)
    payload = {
        "model": acfg["model"],
        "temperature": float(temperature),
        "messages": [
            {"role": "system", "content": acfg["system_prompt"]},
            {"role": "user", "content": text},
        ],
    }
    deadline = time.monotonic() + float(timeout)
    response = requests.post(
        url,
        json=payload,
        headers=headers,
        timeout=float(timeout),
        verify=netutil.verify(),
        # Streamed on purpose: it is what makes the body boundable in size and
        # against the deadline (see _read_body). Without it requests buffers
        # the whole response before this line returns.
        stream=True,
    )
    try:
        response.raise_for_status()
        raw = _read_body(response, deadline)
    finally:
        response.close()
    body = raw.decode("utf-8", "replace")
    try:
        data = json.loads(body)
    except ValueError as exc:
        # An HTML error page from a reverse proxy, or a base_url pointing at
        # something that is not an API at all. `requests` raised its own
        # decode error here before; naming it as an assistant problem keeps
        # the notification actionable. Redacted before it is cut: half a key
        # is no longer recognised as one, and a server may well quote it.
        shown = netutil.redact(body, secrets(acfg))[:200]
        raise AssistantError(f"the assistant did not return JSON: {shown!r}") from exc
    try:
        result = data["choices"][0]["message"]["content"].strip()
    except (KeyError, IndexError, TypeError, AttributeError) as exc:
        # TypeError included on purpose: a body that is not an object at all
        # (a bare list or string — an error page that happens to be JSON, a
        # base_url pointing at something else entirely) fails on the very first
        # subscript. Without it the user is shown "list indices must be
        # integers" instead of the response that caused it.
        shown = netutil.redact(repr(data), secrets(acfg))[:200]
        raise AssistantError(f"unexpected API response: {shown}") from exc
    result = _without_reasoning(result)
    if not result:
        raise AssistantError("assistant returned an empty response")
    log.info("assistant refined %d -> %d chars", len(text), len(result))
    return result
