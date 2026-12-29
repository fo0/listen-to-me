"""The self-test's checks for how the live text of a take ends (ADR-0016): too
early, too late, and over several parts. Wired up in `selftest.py`; the provider
is a server on this PC (`selftest_cloud_fakes`)."""

from __future__ import annotations

import time
import types
from unittest import mock

from .selftest_cloud_fakes import (
    FakeApp,
    failure,
    listens,
    provider,
    silence,
    sound,
    until,
    workers,
)


def cloud_refusal_in_a_session_is_no_answer() -> None:
    """A session that was accepted and is refused in the middle has not heard
    the whole recording: that is sent again, once."""

    def closes(call) -> None:
        while call.receive() is not None and call.audio < 0.5:
            if len(call.received) == 1:
                call.say({"setupComplete": {}})
        call.hang_up(1008, "Operation is not implemented, or supported, or enabled.")
        call.receive()

    def refuses_the_key(call) -> None:
        while call.receive() is not None and call.audio < 0.5:
            if len(call.received) == 1:
                call.say({"type": "session.updated"})
        call.say({"type": "error", "error": {"code": "invalid_api_key", "message": "Expired"}})
        call.receive()

    for backend, meet in (("google", closes), ("openai", refuses_the_key)):
        with provider(meet, listens) as server:
            app = FakeApp(backend, server)
            app.record(sound(1.0))
            until(lambda server=server: server.calls and server.calls[0].over, "the refusal")
            assert app.end() == "Heard 1.0 s." and len(server.calls) == 2, backend


def cloud_hanging_provider_is_waited_for_once() -> None:
    """A provider that says nothing after the take has had its chance: the
    fallback engine is next, not the same wait again. Before the end of the
    take, nobody has waited yet."""
    from . import cloud_client, transcriber_cloud
    from .cloud_errors import UNREACHABLE, TimedOut
    from .cloud_socket import Line

    def mute(call) -> None:
        while (message := call.receive()) is not None:
            if message.get("type") == "session.update":
                call.say({"type": "session.updated"})

    for meet, connect in ((mute, 3.0), (None, 0.15)):
        takes: list = []

        def within(_cfg, takes=takes) -> float:
            until(lambda: takes and takes[0]._claimed.is_set(), "the end of the take")
            return 0.3

        with (
            provider(meet, listens) as server,
            mock.patch.object(transcriber_cloud, "answer_within", within),
            mock.patch.object(cloud_client, "_MIN_CONNECT_S", connect),
        ):
            app = FakeApp("openai", server)
            app.record(sound(0.5))
            takes.append(app.transcriber._live)
            exc = failure(app.end)
            assert exc.kind == UNREACHABLE and "did not answer in time" in str(exc), str(exc)
            assert len(server.calls) == 1, "the same provider was waited for twice"

    with provider(None, listens) as server:
        app = FakeApp("openai", server)
        with (
            mock.patch.object(transcriber_cloud, "answer_within", lambda _cfg: 0.3),
            mock.patch.object(cloud_client, "_MIN_CONNECT_S", 0.15),
        ):
            app.record(sound(0.5))
            until(app.transcriber._live._done.is_set, "the live text to end")
        assert app.end() == "Heard 0.5 s." and len(server.calls) == 2

        # A dead host the system gave up on is no connection that broke.
        line = Line("openai", {}, "OpenAI", ())
        line._broken = ("Connection timed out", 0, "")
        for waited, late in ((0.0, False), (21.0, True)):
            line._began = time.monotonic() - waited
            exc = line.failure()
            assert exc.kind == UNREACHABLE and isinstance(exc, TimedOut) == late, (waited, exc)


def cloud_save_in_mid_take_ends_its_live_text() -> None:
    """Live text switched off, another engine selected or another key entered
    while a take runs: nothing more of it is sent before its end."""
    from . import transcriber_cloud

    def switched_off(app) -> None:
        app.cfg["overlay"]["live_preview"] = False

    def replaced(app) -> None:
        app.transcriber = types.SimpleNamespace(backend="faster-whisper")

    def entered(app) -> None:
        app.cfg["cloud"]["openai"]["api_key"] = "sk-another"

    for change in (switched_off, replaced, entered):
        with provider(listens) as server:
            app = FakeApp("openai", server)
            engine = app.transcriber
            app.record(sound(0.5))
            until(lambda: app.shown and server.calls[0].audio == 0.5, "the first words")
            change(app)
            until(lambda: server.calls[0].over and not workers(), "the connection to be closed")
            assert engine._live is None and server.calls[0].audio == 0.5
            app.record(sound(1.0))
            if change is not replaced:
                assert app.end() == "Heard 1.5 s." and len(server.calls) == 2
                key = app.cfg["cloud"]["openai"]["api_key"]
                assert server.calls[1].headers["authorization"] == f"Bearer {key}"

        with (
            provider(listens) as server,
            mock.patch.object(transcriber_cloud, "transcribe", lambda *_args, **_kw: "words"),
        ):
            app = FakeApp("openai", server, "gpt-transcribe")
            app.record(sound(1.0), silence(0.6))
            until(lambda: app.shown, "the first phrase")
            change(app)
            until(lambda: not workers(), "the phrases to end")


def cloud_google_is_given_time_for_the_last_words() -> None:
    """Google may send the last words after it has said that the turn is over:
    they are waited for, a guess longer than nothing, and neither forever."""
    from . import cloud_dialects

    def said(kind: str, text: str) -> dict:
        return {"serverContent": {kind: {"text": text}}}

    now = [0.0]
    last = said("inputTranscription", "And call Anna.")
    guess = said("interimInputTranscription", "and cal")
    cases = [
        # what comes behind the end, whether that is all, and else for how long to wait
        ([last], True, 0.0, "Buy milk. And call Anna."),
        ([], False, 1.0, "Buy milk."),
        ([guess], False, 3.0, "Buy milk. and cal"),
    ]
    clock = types.SimpleNamespace(monotonic=lambda: now[0])
    with mock.patch.object(cloud_dialects, "time", clock):
        for messages, complete, patience, text in cases:
            now[0] = 100.0
            turn = cloud_dialects.dialect("google", "Google Gemini", (), "model", "", "")
            turn.take(said("inputTranscription", "Buy milk."))
            turn.ending()
            for message in messages:
                turn.take(message)
            now[0] += 5.0  # however long the server takes to end the turn
            assert not turn.done, messages
            turn.take({"serverContent": {"generationComplete": True}})
            turn.take({"serverContent": {"turnComplete": True}})
            assert turn.done == complete, messages
            if not complete:
                now[0] += patience - 0.1
                assert not turn.done, f"{messages}: not waited for"
                now[0] += 0.2
                assert turn.done, f"{messages}: waited for too long"
            assert turn.text == text, turn.text
            turn.take(last)
            assert turn.done and turn.text.endswith("And call Anna."), turn.text


def cloud_parts_are_joined_as_they_are_written() -> None:
    """No space between two parts of a text whose script has none, wherever a
    text comes in parts: segments, phrases and pieces of a recording."""
    from . import cloud_live, transcriber_cloud
    from .cloud_dialects import dialect, joined

    for parts, text in (
        (("こんにちは。", "今日は", "天気がいい。"), "こんにちは。今日は天気がいい。"),
        (("สวัสดี", "ครับ"), "สวัสดีครับ"),
        (("ສະບາຍ", "ດີ"), "ສະບາຍດີ"), (("សួស្តី", "បង"), "សួស្តីបង"), (("မင်္ဂလာ", "ပါ"), "မင်္ဂလာပါ"),
        (("안녕하세요.", "반갑습니다"), "안녕하세요. 반갑습니다"),
        (("Hello ", "", " there"), "Hello there"),
        (("今日は", "Python", "です"), "今日は Python です"),
    ):  # fmt: skip
        assert joined(parts) == text, joined(parts)

    with (
        provider(listens) as server,
        mock.patch.object(cloud_live, "_APART_S", 0.0),
        mock.patch.object(transcriber_cloud, "transcribe", lambda *_args, **_kw: "今日は。"),
        mock.patch.multiple(transcriber_cloud, _PIECE_S=2, _CUT_WITHIN_S=1, _LAST_PIECE_S=3),
    ):
        openai = dialect("openai", "OpenAI", (), "model", "", "")
        event = "conversation.item.input_audio_transcription.completed"
        openai.take({"type": event, "item_id": "1", "transcript": "今日は"})
        openai.take({"type": event, "item_id": "2", "transcript": "晴れ"})
        assert openai.text == "今日は晴れ", openai.text

        app = FakeApp("openai", server, "gpt-transcribe")
        app.record(sound(1.5), silence(0.6))
        until(lambda: app.shown, "the first phrase")
        app.record(silence(0.5), sound(1.5), silence(0.6))
        until(lambda: app.shown[-1] == "今日は。今日は。", "the second phrase")
        text = app.end()
        assert len(text) >= 8 and not text.replace("今日は。", ""), text


def cloud_turns_are_long_enough() -> None:
    """No turn is too short for the provider, which would refuse it, and what
    is too short for one of its own is not lost while more can follow."""
    from . import resample, transcriber_cloud
    from .cloud_stream import SHORTEST

    with (
        provider(listens) as server,
        mock.patch.multiple(transcriber_cloud, _PIECE_S=2, _CUT_WITHIN_S=1, _LAST_PIECE_S=3),
    ):
        resampler = resample.Resampler(16000, 24000)
        assert len(resampler.process(sound(SHORTEST / 16000))) >= 2400
        app = FakeApp("openai", server)
        app.record(sound(1.2), silence(0.7))  # a tenth of a second behind the first turn
        until(lambda: "Heard 1.8 s." in app.shown, "the first turn")
        assert app.end() == "Heard 1.8 s." and len(server.calls) == 1, server.calls

    def leaves(call) -> None:
        """Google, about to close every connection it accepts."""
        while (message := call.receive()) is not None:
            if "setup" in message:
                call.say({"setupComplete": {}})
                call.say({"goAway": {"timeLeft": "1s"}})
            elif "activityEnd" in message.get("realtimeInput", {}):
                text = {"text": f"計{call.audio:.1f}秒。"}
                call.say({"serverContent": {"inputTranscription": text}})
                call.say({"serverContent": {"turnComplete": True}})

    with provider(leaves) as server:
        app = FakeApp("google", server)
        app.record(sound(0.1))
        until(lambda: server.calls and server.calls[0].received
              and server.calls[0].audio == 0.1, "the first message")  # fmt: skip
        app.record(sound(0.5))
        until(lambda: "計0.6秒。" in app.shown, "the first turn")
        app.record(sound(0.3))
        assert app.end() == "計0.6秒。計0.3秒。", app.shown


LIGHT_CHECKS = [
    ("cloud refusal in a session is no answer", cloud_refusal_in_a_session_is_no_answer),
    ("cloud hanging provider is waited for once", cloud_hanging_provider_is_waited_for_once),
    ("cloud save in mid-take ends its live text", cloud_save_in_mid_take_ends_its_live_text),
    ("cloud Google is given time for the last words",
     cloud_google_is_given_time_for_the_last_words),
    ("cloud parts are joined as they are written", cloud_parts_are_joined_as_they_are_written),
    ("cloud turns are long enough", cloud_turns_are_long_enough),
]  # fmt: skip
