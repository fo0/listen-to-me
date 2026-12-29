"""The self-test's checks for the hosted engines (ADR-0015) that need no
window, wired up in `selftest.py`. `requests` is faked: the light CI
environment has none, and no check talks to a provider."""

from __future__ import annotations

import base64
import contextlib
import copy
import json
import sys
import tempfile
import threading
import time
import traceback
import types
from datetime import date
from pathlib import Path


def pick_backend(owner, backend: str) -> None:
    """Choose `backend` in the engine dropdown of `owner`, a page or a card.
    By its id: the rows also hold group headings."""
    from . import choices

    owner.backend_combo.setCurrentText(choices.backend_label(backend))
    shown = owner.backend_combo.currentText()
    assert choices.backend_from_label(shown) == backend, shown


def cloud_config(main: str, /, **fallback) -> dict:
    """The defaults with the engine `main`, a connection to every provider and
    `fallback` in the section of the fallback engine."""
    from .config import DEFAULTS

    cfg = copy.deepcopy(DEFAULTS)
    cfg["backend"] = main
    cfg["cloud"]["openai"]["api_key"] = cfg["cloud"]["google"]["api_key"] = "sk-secret-value"
    cfg["cloud"]["litellm"]["base_url"] = "https://llm.example.com/v1/"
    cfg["vram_fallback"].update(fallback)
    return cfg


# ------------------------------------------------------------------- registry


def cloud_models_are_told_apart() -> None:
    """Which models of a server can transcribe, in which order, and which one
    is recommended — from what the server says, else from the name."""
    from .cloud_providers import OTHER, RATINGS, SPEECH, UNKNOWN, models

    before, after = date(2026, 12, 28), date(2027, 2, 26)
    listed = [
        ("sonnet", "chat", "anthropic/claude-sonnet-5-6"),
        ("dictation", None, "openai/gpt-transcribe"),
        ("house", "audio_transcription", "hosted_vllm/our-own"),
        ("best", "audio_transcription", "mistral/voxtral-mini-transcribe-3.1"),
        ("best", "audio_transcription", "mistral/voxtral-mini-transcribe-3.1"),
        ("mystery", None, ""),
        ("old", "audio_transcription", "openai/whisper-1"),
        ("", None, ""),
    ]
    rows = {row.id: row for row in models("litellm", listed, before)}
    assert list(rows) == ["best", "dictation", "old", "house", "mystery", "sonnet"], list(rows)
    assert [row.id for row in rows.values() if row.recommended] == ["best"]
    assert (rows["best"].stars, rows["dictation"].stars, rows["old"].stars) == (3, 2, 1)
    assert rows["old"].retiring and "26 Feb 2027" in rows["old"].note
    assert (rows["house"].kind, rows["house"].stars) == (SPEECH, 0)
    assert (rows["mystery"].kind, rows["sonnet"].kind) == (UNKNOWN, OTHER)
    # On the day a model is shut down it is no choice any more.
    gone = {row.id: row for row in models("litellm", listed, after)}["old"]
    assert gone.kind == OTHER and "Shut down" in gone.note, gone

    # A provider that only lists names: the ones that cannot take a recording.
    names = ("gpt-5.6", "gpt-transcribe-2027-01-15", "gpt-transcribe-diarize", "tts-1",
             "gpt-realtime-transcribe", "whisper-next", "text-embedding-3-large")
    rows = {row.id: row for row in models("openai", [(n, None, "") for n in names], before)}
    speech = [row.id for row in rows.values() if row.kind == SPEECH]
    assert speech == ["gpt-transcribe-2027-01-15", "whisper-next"], speech
    assert rows["gpt-transcribe-2027-01-15"].stars == RATINGS["gpt-transcribe"].stars
    assert not any(row.recommended for row in models("openai", [("whisper-next", None, "")]))


def cloud_live_models_are_priced_and_ranked() -> None:
    """Only live text and the final pass together double what a model without a
    stream costs, and never what one with a stream does; the recommendation
    follows. A stream model counts only where the app can talk to it."""
    from .cloud_providers import OTHER, PAUSES, SPEECH, STREAM, default_model, models, streams

    today = date(2026, 12, 29)

    def table(provider, live_text, final_pass=False, listed=None) -> dict:
        return {row.id: row for row in models(provider, listed, today, live_text, final_pass)}

    def recommended(provider, *state) -> str:
        (name,) = [row.id for row in table(provider, *state).values() if row.recommended]
        return name

    batch, stream = "gpt-transcribe", "gpt-live-transcribe"
    for state, note, cost, google in (
        ((False, False), "About $0.27 / h", 1, "gemini-transcribe-1"),
        ((False, True), "About $0.27 / h", 1, "gemini-transcribe-1"),
        ((True, False), "Partial stream, about $0.27 / h", 1, "gemini-transcribe-1"),
        # The same price and rating with a stream is the better one then.
        ((True, True), "Partial stream, about $0.54 / h", 2, "gemini-transcribe-live-1"),
    ):
        rows = table("openai", *state)
        assert (rows[batch].note, rows[batch].cost) == (note, cost), (state, rows[batch])
        assert rows[stream].note == "Full stream, about $1.02 / h" and rows[stream].cost == 3
        assert (rows[batch].live, rows[stream].live) == (PAUSES, STREAM)
        # Twice the price and more for no better a rating is no recommendation.
        assert recommended("openai", *state) == batch, state
        assert recommended("google", *state) == google, state
    assert default_model("google") == "gemini-transcribe-1"

    assert streams("litellm", "openai/gpt-live-transcribe") and not streams("google", stream)
    rows = table("litellm", True, listed=[
        (stream, "realtime", "openai/gpt-live-transcribe"),
        ("captions", "audio_transcription", "openai/gpt-live-transcribe"),
        ("gemini-transcribe-live-1", "audio_transcription", "gemini/gemini-transcribe-live-1"),
        ("gpt-realtime-whisper", "audio_transcription", "openai/gpt-realtime-whisper"),
    ])
    assert rows[stream].kind == SPEECH and rows[stream].note.endswith("OpenAI"), rows[stream]
    # The engine only has the name, so an alias has to be the model's own.
    assert rows["captions"].kind == OTHER and stream in rows["captions"].note
    assert rows["gemini-transcribe-live-1"].kind == OTHER
    assert rows["gpt-realtime-whisper"].kind == OTHER


def cloud_connections_are_checked() -> None:
    """What is missing before a request can go out, where it would go, and
    that no reason quotes the value it is about."""
    from . import cloud_providers as providers

    assert providers.problem("openai", {"api_key": ""}, "m")[0] == "api_key"
    assert providers.problem("litellm", {"base_url": "https://llm"}, "m") is None
    assert providers.problem("litellm", {"base_url": "https://llm"}, "")[0] == "model"
    for url in ("", "llm.example.com", "https://", "ftp://llm", "http://[::1", "http://a:b:c"):
        field, _reason = providers.problem("litellm", {"base_url": url}, "m")
        assert field == "base_url", url
    # A line break from the clipboard: `urlsplit` drops it and names another host.
    for url in ("http://192.168.1.\n5", "http://127.0.0.\t1", "https://llm .example.com",
                "https://llm\u200b.example.com", "https://llm\x7f.example.com"):
        conn = {"base_url": f" {url}\n"}
        field, reason = providers.problem("litellm", conn, "m")
        assert field == "base_url" and "line break" in reason, (url, reason)
        assert providers.server_name("litellm", conn) == "", url
        assert not providers.on_this_pc("litellm", conn), url
    assert providers.problem("litellm", {"base_url": " https://llm\n"}, "m") is None
    field, reason = providers.problem("openai", {"api_key": "sk-se\ncret"}, "m")
    assert field == "api_key" and "cret" not in reason, reason

    for entered in ("https://llm:4000", "https://llm:4000/", "https://llm:4000/v1/"):
        conn = {"base_url": entered}
        assert providers.base_url("litellm", conn) == "https://llm:4000", entered
        assert providers.server_name("litellm", conn) == "llm:4000", entered
    # OpenAI's address is fixed, whatever a config says.
    assert providers.server_name("openai", {"base_url": "https://llm"}) == "api.openai.com"
    for url, clear in (("http://llm:4000", True), ("https://llm", False),
                       ("http://localhost:4000", False), ("http://127.0.0.1", False),
                       ("http://[::1]:4000", False), ("http://127.example.com", True)):
        assert providers.travels_in_clear("litellm", {"base_url": url}) is clear, url


# ------------------------------------------------------------------- requests


@contextlib.contextmanager
def _provider(answer, location="https://elsewhere.example.com/x"):
    """`requests` faked: `answer(method, url, body, headers)` returns the
    status and the body (bytes, or what becomes JSON), or raises. Yields the
    calls, each with the keyword arguments of the request."""
    calls: list[types.SimpleNamespace] = []
    fake = types.ModuleType("requests")
    fake.RequestException = type("RequestException", (OSError,), {})
    names = ("SSLError", "Timeout", "ConnectionError", "MissingSchema", "InvalidURL")
    fake.exceptions = types.SimpleNamespace(
        **{name: type(name, (fake.RequestException,), {}) for name in names}
    )

    def request(method, url, *, data, headers, auth, **options):
        signed = types.SimpleNamespace(headers=dict(headers))
        if auth is not None:
            auth(signed)
        body = b"" if data is None else data.read()
        calls.append(types.SimpleNamespace(
            method=method, url=url, body=body, headers=signed.headers, options=options
        ))
        status, reply = answer(method, url, body, signed.headers)
        raw = reply if isinstance(reply, bytes) else json.dumps(reply).encode()
        parts = iter((raw, b""))
        return types.SimpleNamespace(
            status_code=status,
            headers={"location": location},
            close=lambda: None,
            raw=types.SimpleNamespace(read1=lambda amt, decode_content=None: next(parts)),
        )

    fake.request = request
    filepost = types.ModuleType("urllib3.filepost")
    filepost.encode_multipart_formdata = lambda fields: (
        json.dumps([(name, "" if name == "file" else value) for name, value in fields]).encode(),
        "multipart/form-data; boundary=x",
    )
    fakes = {"requests": fake, "urllib3.filepost": filepost}
    if "urllib3" not in sys.modules:
        fakes["urllib3"] = types.ModuleType("urllib3")
    saved = {name: sys.modules.get(name) for name in fakes}
    sys.modules.update(fakes)
    try:
        yield calls
    finally:
        for name, module in saved.items():
            if module is None:
                sys.modules.pop(name, None)
            else:
                sys.modules[name] = module


def cloud_requests_keep_their_promises() -> None:
    """What leaves the PC: the recording to the one configured server, with
    the key in the header, and to Google never without `store: false`, which
    is what keeps the recording from being stored there."""
    from . import cloud_client

    limits = {"within": 5, "seconds": 2, "language": "de", "prompt": "Kubernetes, Jira"}

    with _provider(lambda *call: (200, {"text": " Hallo. "})) as calls:
        for provider, model in (("openai", "gpt-transcribe"), ("litellm", "whisper")):
            conn = {"api_key": "sk-secret-value", "base_url": "https://llm.example.com/v1"}
            assert cloud_client.transcribe(provider, conn, model, b"RIFF", **limits) == "Hallo."
    openai, litellm = calls
    assert openai.url == "https://api.openai.com/v1/audio/transcriptions", openai.url
    assert litellm.url == "https://llm.example.com/v1/audio/transcriptions", litellm.url
    assert openai.headers["Authorization"] == "Bearer sk-secret-value"
    assert openai.options["allow_redirects"] is False and openai.options["verify"] is True
    # A server on this PC is no business of the system's proxy.
    with _provider(lambda *call: (200, {"text": "a\ud800\x1bb\n"})) as calls:
        here = {"base_url": "http://localhost:4000"}
        assert cloud_client.transcribe("litellm", here, "m", b"RIFF", **limits) == "ab"
    assert openai.options["proxies"] is None and "Authorization" not in calls[0].headers
    assert calls[0].options["proxies"] == {"http": "", "https": ""}, calls[0].options
    # The newest model takes a list of languages and refuses the old field.
    assert ["languages[]", "de"] in json.loads(openai.body), openai.body
    assert ["language", "de"] in json.loads(litellm.body), litellm.body

    steps = [{"type": "model_output", "content": [{"type": "text", "text": "Hallo."}]}]
    with _provider(lambda *call: (200, {"status": "completed", "steps": steps})) as calls:
        conn = {"api_key": "AIza-secret"}
        text = cloud_client.transcribe("google", conn, "gemini-transcribe-1", b"RIFF", **limits)
    (google,) = calls
    sent = json.loads(google.body)
    assert text == "Hallo." and sent["store"] is False, sent
    assert google.headers["x-goog-api-key"] == "AIza-secret" and "AIza" not in google.url
    assert base64.b64decode(sent["input"][0]["data"]) == b"RIFF"
    options = sent["generation_config"]["transcription_config"]
    assert options == {"language_codes": ["de-DE"], "custom_vocabulary": ["Kubernetes", "Jira"]}


def cloud_failures_say_what_they_mean() -> None:
    """The kind of a failure decides whether the fallback engine takes over for
    longer; its message names the provider and never the key."""
    from . import cloud_client
    from .cloud_client import BUSY, KEY, REJECTED, UNREACHABLE

    key = "sk-secret-value"
    google_key = {"error": {"code": 400, "message": "API key not valid.",
                            "details": [{"reason": "API_KEY_INVALID"}]}}
    cases = (
        ("openai", 401, {"error": {"code": "invalid_api_key", "message": f"Bad {key}"}}, KEY),
        ("google", 400, google_key, KEY),
        ("openai", 403, {"error": {"message": f"{key} may not"}}, KEY),
        ("openai", 429, {"error": {"message": f"quota of {key}"}}, BUSY),
        ("openai", 503, b"<html>down</html>", UNREACHABLE),
        ("openai", 413, {"error": "too long"}, REJECTED),
        ("openai", 302, b"", REJECTED),
        ("openai", 200, b"<html>login</html>", REJECTED),
        ("openai", 200, {"unexpected": 1}, REJECTED),
    )
    for provider, status, body, kind in cases:
        with _provider(lambda *call, reply=(status, body): reply):
            try:
                cloud_client.transcribe(
                    provider, {"api_key": key}, "m", b"RIFF", within=5, seconds=1
                )
            except cloud_client.CloudError as exc:
                assert exc.kind == kind, (status, exc.kind, str(exc))
                assert key not in str(exc) and "<html>" not in str(exc), str(exc)
                assert exc.outage == (kind in (UNREACHABLE, BUSY)), kind
            else:
                raise AssertionError(f"HTTP {status} raised nothing")

    def raising(error):
        def answer(*_call):
            raise error

        return answer

    def failure(answer, **provider) -> cloud_client.CloudError:
        with _provider(answer, **provider):
            try:
                cloud_client.transcribe(
                    "google", {"api_key": key}, "m", b"RIFF", within=5, seconds=1
                )
            except cloud_client.CloudError as exc:
                return exc
        raise AssertionError("a failure raised nothing")

    # What is no exception of `requests`, too: a missing certificate bundle, an
    # address with an empty label. A traceback in the log says no more.
    for error, kind in ((OSError(f"no bundle for {key}"), UNREACHABLE),
                        (ValueError(f"Invalid host in /{key}/v1"), REJECTED)):
        exc = failure(raising(error))
        written = "".join(traceback.format_exception(exc))
        assert exc.kind == kind and "Google Gemini" in str(exc), str(exc)
        assert key not in written, written

    # Answers that are broken in themselves.
    assert failure(lambda *call: (302, b""), location="http://[").kind == REJECTED
    for status, kind in ((200, REJECTED), (503, UNREACHABLE)):
        assert failure(lambda *call, status=status: (status, b"[" * 200_000)).kind == kind
    exc = failure(lambda *call: (400, {"error": {"message": "one\x1b[31m\u202etwo\nthree"}}))
    assert str(exc).endswith("one [31m two three"), str(exc)


def cloud_provider_has_a_time_limit() -> None:
    """A provider that never answers, not even with a refused connection: the
    take is given up on after the time set, whatever `requests` waits for."""
    from . import cloud_client

    release, patience = threading.Event(), cloud_client._MIN_CONNECT_S
    cloud_client._MIN_CONNECT_S = 0.05

    def hang(*_call):
        release.wait(20)
        return 200, {"text": "too late"}

    began = time.monotonic()
    try:
        with _provider(hang):
            try:
                cloud_client.transcribe(
                    "openai", {"api_key": "sk-x"}, "m", b"RIFF", within=0.1, seconds=0
                )
            except cloud_client.CloudError as exc:
                assert exc.kind == cloud_client.UNREACHABLE and "in time" in str(exc), str(exc)
            else:
                raise AssertionError("a request without an answer returned")
    finally:
        release.set()
        cloud_client._MIN_CONNECT_S = patience
    assert time.monotonic() - began < 10


def cloud_model_lists_are_read() -> None:
    """LiteLLM says what a model does and what is behind it; a server without
    that question is asked for the plain list, a wrong key is not."""
    from .cloud_client import KEY, CloudError, list_models

    conn = {"base_url": "https://llm.example.com", "api_key": "sk-x"}
    info = {"data": [{
        "model_name": "dictation",
        "litellm_params": {"model": "openai/gpt-transcribe"},
        "model_info": {"mode": "audio_transcription"},
    }, "nonsense", {"model_name": "bare", "model_info": None}, {"model_name": "a\u202eb"}]}
    with _provider(lambda *call: (200, info)):
        assert list_models("litellm", conn, 5) == [
            ("dictation", "audio_transcription", "openai/gpt-transcribe"), ("bare", None, ""),
        ]
    plain = {"data": [{"id": "whisper"}]}
    with _provider(lambda _m, url, *_: (200, plain) if url.endswith("/v1/models") else (404, b"")):
        assert list_models("litellm", conn, 5) == [("whisper", None, "")]
    with _provider(lambda *call: (401, b"")) as calls:
        try:
            list_models("litellm", conn, 5)
        except CloudError as exc:
            assert exc.kind == KEY and len(calls) == 1, calls
        else:
            raise AssertionError("a wrong key raised nothing")

    pages = {"": ("models/a", "t2"), "t2": ("models/b", "")}

    def google(_method, url, *_):
        name, token = pages[url.partition("pageToken=")[2]]
        return 200, {"models": [{"name": name}], "nextPageToken": token}

    with _provider(google):
        assert [row[0] for row in list_models("google", conn, 5)] == ["a", "b"]


# --------------------------------------------------------------------- engine


def cloud_engine_makes_a_take() -> None:
    """A long recording is cut at a quiet spot and put together again; hints a
    model refuses are left out from then on; an engine without a key, or one a
    save replaced, is not ready."""
    from . import transcriber_cloud
    from .audio import SAMPLE_RATE
    from .cloud_client import KEY, CloudError
    from .transcriber import create_transcriber

    second = [0.5] * SAMPLE_RATE
    audio = second * 290 + [0.0] * SAMPLE_RATE + second * 60
    first, rest = transcriber_cloud.pieces(audio)
    assert 290 * SAMPLE_RATE < len(first) < 291 * SAMPLE_RATE, len(first) / SAMPLE_RATE
    assert first + rest == audio and len(transcriber_cloud.pieces(second)) == 1
    # A recording at the default limit is a bit longer than that: no tail of a
    # few samples, which OpenAI refuses.
    at_limit = second * 299 + [0.0] * (SAMPLE_RATE + 1000)
    assert transcriber_cloud.pieces(at_limit) == [at_limit]

    cfg = cloud_config("openai", enabled=True)
    cfg["language"], cfg["initial_prompt"] = "de", "Kubernetes"
    engine = create_transcriber(cfg)
    sent: list[list[str]] = []

    def answer(_method, _url, body, _headers):
        sent.append([name for name, _value in json.loads(body)])
        return (400, {"error": "no prompt"}) if "prompt" in sent[-1] else (200, {"text": "Hallo."})

    with _provider(answer):
        assert engine.loaded and engine.transcribe(second) == "Hallo."
        assert engine.last_prompt == "" and sent.pop() == ["file", "model"]
        sent.clear()
        assert engine.transcribe(second) == "Hallo." and sent == [["file", "model"]], sent

    cfg["cloud"]["openai"]["api_key"] = ""
    assert not engine.loaded
    try:
        engine.ensure_loaded()
    except CloudError as exc:
        assert exc.kind == KEY and "Settings" in str(exc), str(exc)
    else:
        raise AssertionError("an engine without a key raised nothing")
    cfg["cloud"]["openai"]["api_key"], cfg["backend"] = "sk-x", "google"
    assert not engine.loaded, "the settings name another provider now"

    # Without a fallback engine there is nothing to gain by giving up early.
    assert transcriber_cloud.answer_within(cfg) == 10.0
    cfg["vram_fallback"]["enabled"] = False
    assert transcriber_cloud.answer_within(cfg) == 30.0


def cloud_config_survives_a_restart() -> None:
    """Key, address and model of the hosted engines are stored and read back,
    and a config from before them gets the defaults."""
    from .config import DEFAULTS, Config

    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "config.json"
        path.write_text(json.dumps({"backend": "openvino", "vram_fallback": {"enabled": True}}))
        cfg = Config(path=path)
        assert cfg["cloud"] == DEFAULTS["cloud"] and cfg["cloud_model"] == ""
        assert cfg["vram_fallback"]["cloud_timeout_seconds"] == 10 and cfg["backend"] == "openvino"
        cfg["cloud"]["openai"]["api_key"], cfg["cloud_model"] = "sk-x", "gpt-transcribe"
        cfg["backend"] = "openai"
        cfg.save()
        again = Config(path=path)
        assert again["cloud"]["openai"]["api_key"] == "sk-x" and again["backend"] == "openai"
        assert again["cloud_model"] == "gpt-transcribe", again["cloud_model"]


LIGHT_CHECKS = [
    ("cloud models are told apart", cloud_models_are_told_apart),
    ("cloud live models are priced and ranked", cloud_live_models_are_priced_and_ranked),
    ("cloud connections are checked", cloud_connections_are_checked),
    ("cloud requests keep their promises", cloud_requests_keep_their_promises),
    ("cloud failures say what they mean", cloud_failures_say_what_they_mean),
    ("cloud provider has a time limit", cloud_provider_has_a_time_limit),
    ("cloud model lists are read", cloud_model_lists_are_read),
    ("cloud engine makes a take", cloud_engine_makes_a_take),
    ("cloud config survives a restart", cloud_config_survives_a_restart),
]
