"""The self-test's checks for the live text of a hosted engine (ADR-0016),
wired up in `selftest.py`. They run against a provider on this PC
(`selftest_cloud_fakes`)."""

from __future__ import annotations

import base64
import importlib.util
import os
import subprocess
import sys
import threading
import time
import types
from array import array
from unittest import mock

from .audio import SAMPLE_RATE
from .selftest_cloud_fakes import (
    SECRET,
    FakeApp,
    breaks,
    failure,
    listens,
    provider,
    silence,
    sound,
    until,
    workers,
)

# ------------------------------------------------------------------ a stream


def cloud_stream_shows_a_running_take() -> None:
    """OpenAI's dialect: the words are there while the take is recorded, the
    final text is the stream's own, and every message is as documented."""
    with provider(listens) as server:
        app = FakeApp("openai", server)
        app.cfg["language"], app.cfg["initial_prompt"] = "de", "Kubernetes, <b>, Jira"
        app.record(sound(0.5))
        until(lambda: "w1 w2 w3 w4 w5" in app.shown, "the first words")
        app.record(sound(0.5))
        until(lambda: app.shown[-1].endswith("w9 w10"), "the next words")
        app.record(sound(0.56))  # not a whole number of messages
        assert app.end() == "Heard 1.6 s."

        (call,) = server.calls
        assert call.audio == 1.56, call.audio
        assert call.asked == "/v1/realtime?intent=transcription", call.asked
        assert call.headers["authorization"] == f"Bearer {SECRET}" and "origin" not in call.headers
        first, last = call.received[0], call.received[-1]
        assert first == {"type": "session.update", "session": {
            "type": "transcription",
            "audio": {"input": {
                "format": {"type": "audio/pcm", "rate": 24000},
                "transcription": {
                    "model": "gpt-live-transcribe", "delay": "medium", "languages": ["de"],
                    "prompt": "Kubernetes, <b>, Jira", "keywords": ["Kubernetes", "Jira"],
                },
                "turn_detection": None,
            }},
        }}, first
        assert last == {"type": "input_audio_buffer.commit"}, last
        assert {m["type"] for m in call.received[1:-1]} == {"input_audio_buffer.append"}
        assert app.transcriber.last_prompt == "Kubernetes, <b>, Jira"
        assert app.transcriber.used == app.transcriber.settings()

        # A take without live text goes the same way, at once.
        app.record()
        assert app.transcriber.transcribe(sound(1)) == "Heard 1.0 s."
        assert len(server.calls) == 2


def cloud_stream_speaks_googles_dialect() -> None:
    """Google: its messages come as binary frames, a guess replaces the one
    before, and no session asks to be resumed, which would keep the audio."""
    with provider(listens) as server:
        app = FakeApp("google", server)
        app.cfg["language"], app.cfg["initial_prompt"] = "de", "Kubernetes"
        app.record(sound(0.5))
        until(lambda: "w1 w2 w3 w4 w5" in app.shown, "the first words")
        app.record(sound(0.5))
        assert app.end() == "Heard 1.0 s."

        (call,) = server.calls
        assert call.asked.endswith(".v1beta.GenerativeService.BidiGenerateContent"), call.asked
        assert call.headers["x-goog-api-key"] == SECRET and "authorization" not in call.headers
        setup, begin, audio, *_more, end = call.received
        assert setup == {"setup": {
            "model": "models/gemini-transcribe-live-1",
            "generationConfig": {"responseModalities": ["TEXT"]},
            "realtimeInputConfig": {"automaticActivityDetection": {"disabled": True}},
            "inputAudioTranscription": {
                "languageCodes": ["de-DE"], "customVocabulary": ["Kubernetes"],
            },
        }}, setup
        assert begin == {"realtimeInput": {"activityStart": {}}}, begin
        assert end == {"realtimeInput": {"activityEnd": {}}}, end
        assert audio["realtimeInput"]["audio"]["mimeType"] == "audio/pcm;rate=16000", audio
        assert len(base64.b64decode(audio["realtimeInput"]["audio"]["data"])) == 3200


def cloud_stream_goes_through_a_proxy() -> None:
    """LiteLLM: the model is in the address, a login typed into the address is
    not, and a session that is never confirmed is used all the same."""
    from . import cloud_stream

    def silent(call) -> None:
        say, call.say = call.say, lambda message: (
            None if message["type"] == "session.updated" else say(message)
        )
        listens(call)

    patience, cloud_stream._ACCEPT_S = cloud_stream._ACCEPT_S, 0.1
    try:
        with provider(silent) as server:
            app = FakeApp("litellm", server)
            address = server.url.replace("//", "//anna:p%40ss@") + "/v1/"
            app.cfg["cloud"]["litellm"].update(base_url=address, api_key="")
            app.record(sound(0.5))
            assert app.end() == "Heard 0.5 s."
            (call,) = server.calls
            assert call.asked == (
                "/v1/realtime?model=openai%2Fgpt-live-transcribe&intent=transcription"
            ), call.asked
            login = base64.b64encode(b"anna:p@ss").decode()
            assert call.headers["authorization"] == f"Basic {login}", call.headers
            assert "anna" not in call.headers["host"], call.headers
    finally:
        cloud_stream._ACCEPT_S = patience


def cloud_stream_failures_say_what_they_mean() -> None:
    """Every way to say no has the kind and the words of a refused request,
    the key a server quotes is in none of them, and no redirect is followed."""
    from .cloud_client import BUSY, KEY, REJECTED, UNREACHABLE

    def error(code: str, message: str):
        def meet(call) -> None:
            call.receive()
            call.say({"type": "error", "error": {"type": "x", "code": code, "message": message}})
            call.receive()

        return meet

    def closes(code: int, reason: str):
        def meet(call) -> None:
            call.receive()
            call.hang_up(code, reason)
            call.receive()

        return meet

    with provider(listens) as elsewhere:
        cases = [
            ("401 Unauthorized", KEY, "OpenAI did not accept the API key"),
            ("403 Forbidden", KEY, "OpenAI did not accept the API key"),
            ("429 Too Many Requests", BUSY, "OpenAI is at its limit for this key"),
            ("404 Not Found", REJECTED, "OpenAI refused the request (HTTP 404)"),
            ("503 Busy", UNREACHABLE, "OpenAI has a problem (HTTP 503)"),
            (f"302 Found\r\nLocation: {elsewhere.url}/v1/realtime", REJECTED, "OpenAI redirects"),
            (error("invalid_api_key", f"Incorrect API key: {SECRET}"), KEY,
             "OpenAI did not accept the API key"),
            (error("insufficient_quota", "Pay first."), BUSY, "limit for this key: Pay first"),
            (error("invalid_value", f"No such thing as {SECRET}"), REJECTED,
             "OpenAI refused the request: No such thing as ***"),
            (error("server_error", "Oh"), UNREACHABLE, "OpenAI has a problem: Oh"),
            (closes(1008, "API key not valid."), KEY, "OpenAI did not accept the API key"),
            (closes(1007, f"Unknown name {SECRET}"), REJECTED, "refused the request: Unknown name"),
            (closes(1011, "Internal error"), UNREACHABLE, "OpenAI has a problem: Internal error"),
            (closes(3000, "invalid_request_error.invalid_api_key"), KEY, "OpenAI did not accept"),
            (breaks, UNREACHABLE, "OpenAI closed the connection"),
            (lambda call: call.say(["?"]), REJECTED, "did not answer in the expected format"),
        ]
        for meet, kind, words in cases:
            with provider(meet) as server:
                app = FakeApp("openai", server)
                exc = failure(lambda app=app: app.transcriber.transcribe(sound(1)))
                assert exc.kind == kind and words in str(exc), (words, exc.kind, str(exc))
        assert not elsewhere.calls, "a redirect was followed"


def cloud_stream_leaves_refused_hints_out() -> None:
    """A server that takes no prompt and no language is asked once more
    without them, and from then on only so."""

    def picky(call) -> None:
        hints = call.receive()["session"]["audio"]["input"]["transcription"]
        if "languages" in hints:
            call.say({"type": "error", "error": {"code": "unknown_parameter", "message": "?"}})
            call.receive()
        else:
            call.say({"type": "session.updated"})
            listens(call)

    with provider(picky) as server:
        app = FakeApp("openai", server)
        app.cfg["language"], app.cfg["initial_prompt"] = "de", "Kubernetes"
        app.record(sound(0.5))
        assert app.end() == "Heard 0.5 s." and app.transcriber.last_prompt == ""
        assert len(server.calls) == 2
        assert app.transcriber.transcribe(sound(1)) == "Heard 1.0 s."
        assert len(server.calls) == 3, "the hints were tried again"


def cloud_stream_survives_a_broken_connection() -> None:
    """A connection that breaks costs the live text; the whole recording is
    sent again, once. A refused key is not asked about twice."""
    from .cloud_client import KEY, UNREACHABLE

    def take(server, backend="openai") -> FakeApp:
        app, before = FakeApp(backend, server), len(server.calls)
        app.record(sound(1.0))
        until(lambda: any(call.over for call in server.calls[before:]), "the connection to break")
        return app

    with provider(breaks, listens) as server:
        app = take(server)
        app.record(sound(1.0))
        assert app.end() == "Heard 2.0 s." and len(server.calls) == 2
    with provider(breaks) as server:
        exc = failure(take(server).end)
        assert exc.kind == UNREACHABLE and len(server.calls) == 2, str(exc)
    with provider("401 Unauthorized") as server:
        exc = failure(take(server).end)
        assert exc.kind == KEY and len(server.calls) == 1, str(exc)
        # The key was corrected while the take ran: worth another request.
        app = take(server)
        app.cfg["cloud"]["openai"]["api_key"] = "sk-another"
        assert failure(app.end).kind == KEY and len(server.calls) == 3


def cloud_stream_ends_with_its_take() -> None:
    """A cancelled take, one that another engine transcribes and a quitting
    app: nothing more is sent, no thread and no connection is left."""
    from . import cloud_stream

    def running(server) -> FakeApp:
        app = FakeApp("openai", server)
        app.record(sound(0.5))
        until(lambda: app.shown and server.calls[-1].audio == 0.5, "the first words")
        return app

    def is_gone(app, call) -> None:
        until(lambda: call.over and not workers(), "the connection to be closed")
        assert app.transcriber._live is None and not cloud_stream._open
        assert call.audio == 0.5 and call.received[-1]["type"].endswith("append"), call.audio

    with provider(listens) as server:
        app = running(server)
        app.state = "idle"
        app.audio = app.audio + sound(1)
        is_gone(app, server.calls[-1])

        app = running(server)
        app._recording_id, app.audio = 2, sound(3)
        is_gone(app, server.calls[-1])

        app = running(server)
        other = types.SimpleNamespace(engine_for_take=lambda _engine: "the other engine")
        app.engine_fallback, app.state = other, "processing"
        is_gone(app, server.calls[-1])
        app.state, app.audio = "recording", array("f")
        app.record(sound(1))
        assert not workers(), "a take the provider will not get was streamed to it"

        app = running(server)
        app._quitting = True
        cloud_stream.shut_down(20)
        assert not cloud_stream._open
        is_gone(app, server.calls[-1])
        exc = failure(app.end)
        assert "the app is closing" in str(exc) and len(server.calls) == 4, str(exc)


def cloud_stream_belongs_to_one_take() -> None:
    """No recording gets the text of another one, however long it is."""
    with provider(listens) as server:
        app = FakeApp("openai", server)
        app.record(sound(0.5))
        until(lambda: app.shown and server.calls[0].audio == 0.5, "the first words")
        kept = silence(0.1) + sound(1.9)
        assert app.transcriber.transcribe(app.audio) == "Heard 0.5 s.", "the take still runs"
        assert len(server.calls) == 2, "a running take was taken for a finished one"
        app.state = "processing"
        assert app.transcriber.transcribe(kept) == "Heard 2.0 s."
        assert app.transcriber.transcribe(sound(0.3)) == "Heard 0.3 s."
        assert len(server.calls) == 4 and server.calls[0].audio == 0.5
        assert app.end() == "Heard 0.5 s." and len(server.calls) == 4


def cloud_stream_changes_over_in_a_pause() -> None:
    """A long take goes over several connections, each ended in a pause, with
    nothing lost and nothing sent twice."""
    from . import transcriber_cloud

    names = ("_PIECE_S", "_CUT_WITHIN_S", "_LAST_PIECE_S")
    saved = [getattr(transcriber_cloud, name) for name in names]
    try:
        for name, seconds in zip(names, (2, 1, 3)):
            setattr(transcriber_cloud, name, seconds)
        with provider(listens) as server:
            app = FakeApp("openai", server)
            app.record(sound(1.2), silence(0.7), sound(1.0))
            until(lambda: "Heard 1.8 s. w1" in " ".join(app.shown), "the second connection")
            # No pause: at the latest where a recording would be cut.
            app.record(sound(3.0))
            until(lambda: len(server.calls) == 3, "the third connection")
            assert app.end() == "Heard 1.8 s. Heard 3.0 s. Heard 1.1 s.", app.shown
        with provider(listens) as server:
            # The end of a long take: what is left goes where it still fits.
            app = FakeApp("openai", server)
            app.record(sound(1.5), silence(0.8), sound(0.5))
            app.state = "processing"
            text = app.end()
            assert text in ("Heard 2.8 s.", "Heard 2.1 s. Heard 0.7 s."), text
            # Without live text, a recording is cut like one that is uploaded.
            text = app.transcriber.transcribe(sound(1.5) + silence(0.2) + sound(2.0))
            assert text == "Heard 1.6 s. Heard 2.2 s." or text.count("Heard") == 2, text
    finally:
        for name, seconds in zip(names, saved):
            setattr(transcriber_cloud, name, seconds)


def cloud_stream_is_ready_for_this_pc() -> None:
    """Qt can encrypt (a missing plugin would only show here), nothing of it is
    loaded before the first connection, and the way out is that of `requests`."""
    from .selftest import _ensure_qapp

    _ensure_qapp()
    from PySide6.QtNetwork import QNetworkProxy, QSslSocket

    from .cloud_socket import _direct, _proxy

    assert QSslSocket.supportsSsl(), "Qt has no TLS here"
    assert _direct().type() == QNetworkProxy.ProxyType.NoProxy
    if not getattr(sys, "frozen", False):  # a frozen build has no Python to run code with
        code = (
            "import sys, listen_to_me.cloud_live, listen_to_me.cloud_stream\n"
            "sys.exit(any(name.startswith('PySide6') for name in sys.modules))"
        )
        path = os.pathsep.join(filter(None, sys.path))
        done = subprocess.run([sys.executable, "-c", code], env={**os.environ, "PYTHONPATH": path})
        assert done.returncode == 0, "importing the module loads Qt"
    if importlib.util.find_spec("requests") is None:
        return
    saved = {name: value for name, value in os.environ.items() if name.lower().endswith("_proxy")}
    try:
        for name in saved:
            del os.environ[name]
        os.environ["HTTPS_PROXY"] = "http://anna:p%40ss@proxy.example.com:3128"
        os.environ["NO_PROXY"] = "llm.example.com"
        found = _proxy("https://api.example.org/v1", "OpenAI")
        assert found.type() == QNetworkProxy.ProxyType.HttpProxy and found.port() == 3128
        assert (found.hostName(), found.user(), found.password()) == (
            "proxy.example.com", "anna", "p@ss"
        ), found
        assert _proxy("https://llm.example.com/v1", "LiteLLM") == _direct()
        os.environ["HTTPS_PROXY"] = "https://proxy.example.com"
        exc = failure(lambda: _proxy("https://api.example.org/v1", "OpenAI"))
        assert "through a proxy with an https:// address" in str(exc), str(exc)
    finally:
        del os.environ["HTTPS_PROXY"], os.environ["NO_PROXY"]
        os.environ.update(saved)


# ------------------------------------------------------------------- phrases


def cloud_phrases_end_in_a_pause() -> None:
    """What is sent as a phrase: from just before the first word to just behind
    the last, at a pause, with a quiet microphone and in a noisy room, too."""
    from .cloud_live import next_phrase

    def seconds(*parts) -> tuple | None:
        audio = sum(parts, array("f"))
        found = next_phrase(audio)
        return found and tuple(round(frames / SAMPLE_RATE, 1) for frames in found)

    def scaled(audio, factor) -> array:
        return array("f", (sample * factor for sample in audio))

    with provider(listens):  # for the stand-ins
        speech = sound(1.5)
        assert seconds(silence(1), speech) is None, "somebody is still speaking"
        assert seconds(silence(1), speech, silence(0.4)) is None, "a breath is no pause"
        assert seconds(silence(1), speech, silence(0.6)) == (0.7, 2.8, 2.8)
        # A quiet microphone, and a room as loud as that one's speech.
        quiet = scaled(speech, 0.04)
        assert seconds(silence(1), quiet, silence(0.6)) == (0.7, 2.8, 2.8)
        fan = scaled(sound(1), 0.04)
        assert seconds(fan, speech, fan) == (0.7, 2.8, 2.8)
        # Never without speech, and never too short to be sent.
        assert seconds(silence(2)) is None and seconds(silence(4)) == (0, 0, 3.0)
        assert seconds(scaled(sound(4), 0.04)) == (0, 0, 3.0)
        assert seconds(sound(0.3), silence(0.6)) is None
        assert seconds(sound(0.3), silence(0.7)) == (0, 1.0, 1.0)
        # Nor for a key click or a knock, wherever in a tenth of a second it falls.
        click = sound(0.1)
        assert seconds(silence(0.95), click, silence(1.5)) is None
        assert seconds(silence(0.95), click, silence(0.95), click, silence(1)) == (0, 0, 2.1)
        # Nobody pauses: at the quietest spot of the last seconds.
        begin, end, behind = seconds(sound(12), silence(0.1), sound(2.9))
        assert begin == 0 and end == behind and 12.0 <= end <= 12.1, end


def cloud_phrases_are_only_a_preview() -> None:
    """A model without a stream shows a phrase per pause. A request that fails
    ends that, and the final text always comes from the whole recording. The
    phrases keep a distance, so that this one request is not one too many."""
    from . import cloud_live, transcriber_cloud
    from .cloud_client import BUSY, CloudError

    assert cloud_live._APART_S >= 5, "too many requests for a free account"
    sent: list[float] = []
    begun: list[float] = []
    fails = threading.Event()

    def answer(_provider_name, _conn, _model, wav, **_kw) -> str:
        begun.append(time.monotonic())
        sent.append(round((len(wav) - 44) / 2 / SAMPLE_RATE, 1))
        if fails.is_set():
            raise CloudError("OpenAI is at its limit", BUSY)
        return f"{len(sent)}: {sent[-1]} s"

    with (
        provider(listens) as server,
        mock.patch.object(transcriber_cloud, "transcribe", answer),
        mock.patch.object(cloud_live, "_APART_S", 0.6),
    ):
        app = FakeApp("openai", server, "gpt-transcribe")
        before = app.transcriber.used
        app.record(sound(1.5), silence(0.6))
        until(lambda: app.shown == ["1: 1.8 s"], "the first phrase")
        app.record(silence(1), sound(1), silence(0.6))
        until(lambda: app.shown[-1] == "1: 1.8 s 2: 1.6 s", "the second phrase")
        assert app.transcriber.used is before and app.transcriber.last_prompt == ""
        fails.set()
        app.record(sound(1), silence(0.6))
        until(lambda: not workers(), "the preview to end")
        apart = [later - earlier for earlier, later in zip(begun, begun[1:])]
        assert min(apart) > 0.4, apart
        fails.clear()
        app.record(sound(2), silence(1))
        assert app.end() == "4: 9.3 s", sent
        assert len(app.shown) == 2 and len(sent) == 4, (app.shown, sent)
        assert not server.calls, "a model without a stream was connected to"


LIGHT_CHECKS = [
    ("cloud stream shows a running take", cloud_stream_shows_a_running_take),
    ("cloud stream speaks Google's dialect", cloud_stream_speaks_googles_dialect),
    ("cloud stream goes through a proxy", cloud_stream_goes_through_a_proxy),
    ("cloud stream failures say what they mean", cloud_stream_failures_say_what_they_mean),
    ("cloud stream leaves refused hints out", cloud_stream_leaves_refused_hints_out),
    ("cloud stream survives a broken connection", cloud_stream_survives_a_broken_connection),
    ("cloud stream ends with its take", cloud_stream_ends_with_its_take),
    ("cloud stream belongs to one take", cloud_stream_belongs_to_one_take),
    ("cloud stream changes over in a pause", cloud_stream_changes_over_in_a_pause),
    ("cloud stream is ready for this PC", cloud_stream_is_ready_for_this_pc),
    ("cloud phrases end in a pause", cloud_phrases_end_in_a_pause),
    ("cloud phrases are only a preview", cloud_phrases_are_only_a_preview),
]
