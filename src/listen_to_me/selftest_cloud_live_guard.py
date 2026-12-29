"""The self-test's checks for what a server, a pasted address or a cancel must
not bring about on the way to a hosted engine (ADR-0016). Wired up in
`selftest.py`; the provider is a server on this PC (`selftest_cloud_fakes`)."""

from __future__ import annotations

import sys
import threading
import time
from unittest import mock

from .selftest_cloud import _provider as requested
from .selftest_cloud_fakes import (
    SECRET,
    FakeApp,
    failure,
    listens,
    provider,
    sound,
    until,
    workers,
)


def cloud_live_address_is_read_once() -> None:
    """A line break in a pasted address leads to no other host: it is refused
    before anything is sent, and so is every other one nobody can mean."""
    from .cloud_errors import REJECTED
    from .cloud_stream import Stream

    with provider(listens) as server:
        host, _, port = server.url.rpartition(":")
        for address in (
            f"{host[:-1]}\n{host[-1]}:{port}", f"{host}\t:{port}",
            f"{host}:{port[:-1]}\r\n{port[-1]}", f"{server.url}/a b", f"{host}\x00:{port}", "http://", "http://[::1",
        ):  # fmt: skip
            stream = Stream("litellm", {"base_url": address, "api_key": SECRET}, "m", within=3)
            exc = failure(stream.open)
            stream.close()
            assert exc.kind == REJECTED, (address, str(exc))
        assert not server.calls, "an address nobody entered was connected to"


def cloud_live_answers_no_login() -> None:
    """A server that asks for the login of the Windows user, or for any other,
    gets nothing: the one request is all it ever hears. Also when it asks before
    it has read that. Over TLS that only works while Qt is kept from the answer
    before the request goes out."""
    from .cloud_errors import KEY
    from .cloud_socket import Line

    hold, unsent = Line._hold, []

    def held(line) -> None:
        unsent.append(line._tcp.bytesToWrite())
        hold(line)

    asked = ("NTLM", "Negotiate", "Basic realm=x", 'Digest realm="x", nonce="1", qop="auth"')
    for wanted in (*((one,) for one in asked), asked):
        for ending in ("", "\r\nConnection: close"):
            header = "".join(f"\r\nWWW-Authenticate: {one}" for one in wanted)
            for early in (False, True):
                answer = f"401 Unauthorized{header}{ending}"
                watched = mock.patch.object(Line, "_hold", held)
                with watched, provider(answer, listens, early=early) as server:
                    app = FakeApp("openai", server)
                    exc = failure(lambda app=app: app.transcriber.transcribe(sound(0.5)))
                    until(lambda server=server: server.calls[0].over, "the app to hang up")
                    (call,) = server.calls
                    assert not call.behind, (wanted, early, call.behind[:200])
                    assert call.headers["authorization"] == f"Bearer {SECRET}", call.headers
                    assert exc.kind == KEY and "did not accept the API key" in str(exc), str(exc)
    assert unsent and all(unsent), unsent


def cloud_prompt_stays_out_of_errors() -> None:
    """The initial prompt holds names of the user's own: a server that quotes
    it brings them into no message and, with that, into no log."""
    from . import cloud_client
    from .cloud_errors import REJECTED

    prompt = "Falcon merger, Kubernetes, API"
    quote = "No vocabulary: Falcon merger, 'Kubernetes' (API)"

    def quotes(call) -> None:
        call.receive()
        call.say({"type": "error", "error": {"code": "invalid_value", "message": quote}})
        call.receive()

    def closes(call) -> None:
        call.receive()
        call.hang_up(1008, quote)
        call.receive()

    for meet in (quotes, closes):
        with provider(meet) as server:
            app = FakeApp("openai", server)
            app.cfg["initial_prompt"] = prompt
            app.transcriber._with_hints = lambda _conn, _model, send: (send(prompt=prompt), {})
            exc = failure(lambda app=app: app.transcriber.transcribe(sound(0.5)))
            assert exc.kind == REJECTED and "No vocabulary: ***, '***' (API)" in str(exc), str(exc)

    limits = {"within": 5, "seconds": 1, "prompt": prompt}
    for name in ("openai", "google"):
        with requested(lambda *_call: (400, {"error": {"message": quote}})):
            exc = failure(
                lambda name=name: cloud_client.transcribe(name, {}, "m", b"RIFF", **limits)
            )
        assert "Falcon" not in str(exc) and "Kubernetes" not in str(exc), str(exc)


def cloud_cancel_stops_an_upload() -> None:
    """Nobody wants the text any more: the recording stops leaving the PC, and
    it is not sent once more without the hints."""
    from . import cloud_client
    from .cloud_errors import GivenUp

    blocks: list[float] = []
    over, refused = threading.Event(), threading.Event()

    def slow_line(*_args, data, **_options):
        try:
            while data.read(10):
                blocks.append(time.monotonic())
                time.sleep(0.005)
        finally:
            over.set()

    with requested(lambda *_call: (400, {"error": "no prompt"})) as calls:
        sys.modules["requests"].request, answer = slow_line, sys.modules["requests"].request
        limits = {"within": 5, "seconds": 60}
        try:
            cloud_client.transcribe(
                "openai", {}, "m" * 100_000, b"RIFF", wanted=lambda: len(blocks) < 20, **limits
            )
        except GivenUp:
            gone = time.monotonic()
        else:
            raise AssertionError("the take was cancelled")
        assert over.wait(5) and blocks[-1] - blocks[19] < 1 and blocks[-1] < gone + 0.5, blocks

        def refuses(*args, **options):
            refused.set()
            return answer(*args, **options)

        sys.modules["requests"].request = refuses
        with provider(listens) as server:
            app = FakeApp("openai", server, "whisper-1")
            app.cfg["initial_prompt"] = "Kubernetes"
            _backend, conn, model = app.transcriber.settings()
            try:
                app.transcriber.phrase(sound(1), conn, model, lambda: not refused.is_set())
            except GivenUp:
                pass
            else:
                raise AssertionError("the take was cancelled")
        assert len(calls) == 1, "sent again without hints after the cancel"


def cloud_flood_of_messages_ends() -> None:
    """A server that never stops talking: neither its nonsense nor the cancel
    of the take waits for its end."""

    def floods(message: dict):
        def meet(call) -> None:
            call.receive()
            call.say({"type": "session.updated"})
            number = 0
            while True:  # until the app hangs up
                number += 1
                call.say({**message, "item_id": f"i{number}"})

        return meet

    for message in ({"type": "input_audio_buffer.committed"}, {"type": "whatever"}):
        with provider(floods(message)) as server:
            app = FakeApp("openai", server)
            app.record(sound(0.5))
            until(lambda app=app: app.transcriber._live._done.is_set(), "the live text to end")
            app.state = "idle"
        with provider(floods(message)) as server:
            app = FakeApp("openai", server)
            app.record(sound(0.5))
            until(lambda server=server: server.calls, "the connection")
            app.state = "idle"
            until(lambda: not workers(), "the connection to be closed", 2)


def cloud_text_is_text() -> None:
    """Whatever else a server puts where the words belong is not written at
    the cursor: the answer is refused."""
    from . import cloud_client
    from .cloud_dialects import dialect
    from .cloud_errors import REJECTED

    event = "conversation.item.input_audio_transcription"
    long = "i" * 100_000
    with provider(listens):  # for the stand-ins
        for odd in ({"a": 1}, ["x"], True, 7, None):
            cases = [
                ("openai", {"type": f"{event}.completed", "item_id": "i", "transcript": odd}),
                ("openai", {"type": f"{event}.delta", "item_id": "i", "delta": odd}),
                ("openai", {"type": f"{event}.delta", "item_id": odd, "delta": "x"}),
                ("openai", {"type": "input_audio_buffer.committed", "item_id": long}),
                ("google", {"serverContent": {"inputTranscription": {"text": odd}}}),
                ("google", {"serverContent": {"interimInputTranscription": {"text": odd}}}),
            ]
            for name, message in cases:
                turn = dialect(name, "Somebody", (), "model", "", "")
                exc = failure(lambda turn=turn, message=message: turn.take(message))
                assert exc.kind == REJECTED and "expected format" in str(exc), (message, str(exc))
                assert not turn.text, turn.text
            steps = [{"type": "model_output", "content": [{"type": "text", "text": odd}]}]
            with requested(lambda *_call, steps=steps: (200, {"text": odd, "steps": steps})):
                for name in ("openai", "google"):
                    exc = failure(lambda name=name: cloud_client.transcribe(
                        name, {}, "m", b"RIFF", within=5, seconds=1
                    ))  # fmt: skip
                    assert exc.kind == REJECTED, str(exc)
    # Google leaves an empty text out.
    turn = dialect("google", "Google Gemini", (), "model", "", "")
    turn.take({"serverContent": {"inputTranscription": {}, "interimInputTranscription": {}}})
    assert turn.text == ""
    # What only makes a text look like another one goes, what a script needs stays.
    said = "a\u202eb\u2066c\u2069\U000e0041 می\u200cخواهم \u200fא 👩\u200d👧"
    assert cloud_client._spoken(said) == "abc می\u200cخواهم \u200fא 👩\u200d👧"


LIGHT_CHECKS = [
    ("cloud live address is read once", cloud_live_address_is_read_once),
    ("cloud live answers no login", cloud_live_answers_no_login),
    ("cloud prompt stays out of errors", cloud_prompt_stays_out_of_errors),
    ("cloud cancel stops an upload", cloud_cancel_stops_an_upload),
    ("cloud flood of messages ends", cloud_flood_of_messages_ends),
    ("cloud text is text", cloud_text_is_text),
]
