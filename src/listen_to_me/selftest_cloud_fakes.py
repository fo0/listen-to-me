"""The provider and the app that the checks of the live text (`selftest_cloud_live`)
talk to. The provider is a server on this PC with a WebSocket of its own making,
because Qt's cannot refuse a handshake. The light CI environment has neither numpy
nor `requests`: the recordings are arrays of the standard library, and two small
functions stand in where numpy is missing."""

from __future__ import annotations

import base64
import contextlib
import hashlib
import importlib.util
import json
import math
import socket
import struct
import threading
import time
import types
from array import array

from .audio import SAMPLE_RATE
from .selftest_cloud import cloud_config

SECRET = "sk-secret-value"  # what `cloud_config` enters
_STREAMS = {
    "openai": "gpt-live-transcribe",
    "litellm": "openai/gpt-live-transcribe",
    "google": "gemini-transcribe-live-1",
}


def until(condition, what: str, seconds: float = 20.0) -> None:
    """Wait for `condition`; the time is only for a check that fails."""
    end = time.monotonic() + seconds
    while not condition():
        assert time.monotonic() < end, f"waited in vain: {what}"
        time.sleep(0.005)


def sound(seconds: float) -> array:
    return array("f", [0.5, -0.5]) * int(seconds * SAMPLE_RATE / 2)


def silence(seconds: float) -> array:
    return array("f", [0.0]) * int(seconds * SAMPLE_RATE)


# --------------------------------------------------------------- the provider


def refusal(answer: str) -> bytes:
    return f"HTTP/1.1 {answer}\r\nContent-Length: 0\r\n\r\n".encode()


class Call:
    """One connection, as the server sees it."""

    def __init__(self, sock):
        self._sock, self._file = sock, sock.makefile("rb")
        self.asked = self._file.readline().decode().split()[1]
        self.headers: dict[str, str] = {}
        while (line := self._file.readline().decode().strip()):
            name, _, value = line.partition(": ")
            self.headers[name.lower()] = value
        self.received: list[dict] = []
        self.behind = b""
        self.over = False

    def refuse(self, answer: str) -> None:
        self._sock.sendall(refusal(answer))
        self.listen()

    def listen(self) -> None:
        while (more := self._file.read1()):  # what the app has to say to that
            self.behind += more

    def accept(self) -> None:
        seed = self.headers["sec-websocket-key"] + "258EAFA5-E914-47DA-95CA-C5AB0DC85B11"
        word = base64.b64encode(hashlib.sha1(seed.encode()).digest()).decode()
        self._sock.sendall(
            "HTTP/1.1 101 Switching Protocols\r\nUpgrade: websocket\r\n"
            f"Connection: Upgrade\r\nSec-WebSocket-Accept: {word}\r\n\r\n".encode()
        )

    def receive(self) -> dict | None:
        """The next message, None once the app has hung up."""
        head = self._file.read(2)
        if len(head) < 2 or head[0] & 15 == 8:
            return None
        size = head[1] & 127
        if size > 125:
            size = int.from_bytes(self._file.read(2 if size == 126 else 8), "big")
        mask = self._file.read(4)
        data = self._file.read(size)
        if len(data) < size:
            return None
        whole = (mask * (size // 4 + 1))[:size]
        plain = int.from_bytes(data, "big") ^ int.from_bytes(whole, "big")
        self.received.append(json.loads(plain.to_bytes(size, "big")))
        return self.received[-1]

    def say(self, message: dict, binary: bool = False) -> None:
        self._frame(2 if binary else 1, json.dumps(message).encode())

    def hang_up(self, code: int, reason: str) -> None:
        self._frame(8, struct.pack(">H", code) + reason.encode())

    def _frame(self, kind: int, data: bytes) -> None:
        long = len(data) > 125
        size = struct.pack(">BH", 126, len(data)) if long else bytes([len(data)])
        self._sock.sendall(bytes([128 | kind]) + size + data)

    @property
    def audio(self) -> float:
        """Seconds of audio received. A resampler is a sample late at first."""
        size = 0
        for message in list(self.received):
            block = message.get("audio") or message.get("realtimeInput", {}).get("audio")
            if block:
                size += len(base64.b64decode(block if isinstance(block, str) else block["data"]))
        rate = SAMPLE_RATE if "setup" in self.received[0] else 24000
        return round(size / 2 / rate, 2)


def listens(call: Call) -> None:
    """A provider that works, in both dialects: it understands a word for every
    message with audio, and at the end how many seconds there were."""
    words = 0
    while (message := call.receive()) is not None:
        kind, google = message.get("type"), message.get("realtimeInput", {})
        event = {"type": "conversation.item.input_audio_transcription.delta", "item_id": "i"}
        if kind == "session.update":
            call.say({"type": "session.updated"})
        elif kind == "input_audio_buffer.append":
            words += 1
            call.say({**event, "delta": f"w{words} "})
        elif kind == "input_audio_buffer.commit":
            call.say({"type": "input_audio_buffer.committed", "item_id": "i"})
            event["type"] = "conversation.item.input_audio_transcription.completed"
            call.say({**event, "transcript": f"Heard {call.audio:.1f} s."})
        elif "setup" in message:
            call.say({"setupComplete": {}}, binary=True)
        elif "audio" in google:
            words += 1
            text = " ".join(f"w{n + 1}" for n in range(words))
            call.say({"serverContent": {"interimInputTranscription": {"text": text}}}, binary=True)
        elif "activityEnd" in google:
            text = {"text": f"Heard {call.audio:.1f} s."}
            call.say({"serverContent": {"generationComplete": True}})
            call.say({"serverContent": {"inputTranscription": text}}, binary=True)
            call.say({"serverContent": {"turnComplete": True}})


def breaks(call: Call) -> None:
    """A provider that is gone after half a second of audio."""
    while call.receive() is not None and call.audio < 0.5:
        if len(call.received) == 1:
            call.say({"type": "session.updated"})


@contextlib.contextmanager
def provider(*behaviour, early: bool = False):
    """A server that meets each connection with the next of `behaviour`, the
    last one again and again: the status line of a refusal, a function, or None
    for one that never answers the handshake. `early`: a refusal is sent before
    the request was read."""
    from . import (
        cloud_live,
        cloud_live_take,
        cloud_providers,
        cloud_stream,
        resample,
        speech_pauses,
    )
    from .selftest import _ensure_qapp

    _ensure_qapp()
    listener = socket.create_server(("127.0.0.1", 0))
    server = types.SimpleNamespace(
        url=f"http://127.0.0.1:{listener.getsockname()[1]}", calls=[]
    )
    stop, threads = threading.Event(), []

    def serve(sock, meet) -> None:
        with contextlib.suppress(OSError), sock:
            sock.settimeout(20)
            if early:
                sock.sendall(refusal(meet))
            call = Call(sock)
            server.calls.append(call)
            try:
                if meet is None:
                    call.receive()
                elif early:
                    call.listen()
                elif isinstance(meet, str):
                    call.refuse(meet)
                else:
                    call.accept()
                    meet(call)
            finally:
                call.over = True
                sock.shutdown(socket.SHUT_RDWR)

    def listen() -> None:
        while True:
            sock, _address = listener.accept()
            if stop.is_set():
                sock.close()
                return
            meet = behaviour[min(len(threads), len(behaviour) - 1)]
            threads.append(threading.Thread(target=serve, args=(sock, meet), daemon=True))
            threads[-1].start()

    accepting = threading.Thread(target=listen, daemon=True)
    accepting.start()
    urls = dict(cloud_providers._BASE_URLS)
    saved = (speech_pauses.measure, resample.Resampler)
    tick = cloud_live_take._TICK_S
    cloud_live._TICK_S = cloud_live_take._TICK_S = 0.005  # nobody speaks here
    cloud_providers._BASE_URLS.update(dict.fromkeys(urls, server.url))
    if importlib.util.find_spec("numpy") is None:
        speech_pauses.measure, resample.Resampler = _measure, _Resampler
    cloud_stream._closing.clear()  # a check that quits an app leaves it set
    try:
        yield server
        until(lambda: not cloud_stream._open and not workers(), "the connections to be closed")
    finally:
        cloud_stream.shut_down(20)  # for a check that failed: they must not outlive Qt
        cloud_stream._closing.clear()
        cloud_providers._BASE_URLS.update(urls)
        speech_pauses.measure, resample.Resampler = saved
        cloud_live._TICK_S = cloud_live_take._TICK_S = tick
        stop.set()
        socket.create_connection(listener.getsockname(), 10).close()  # ends the wait for one
        accepting.join(10)
        listener.close()


def workers() -> list:
    return [t for t in threading.enumerate() if t.name in ("live-stream", "live-phrases")]


def _measure(audio, whole: bool = False) -> list[tuple[float, float]]:
    size = SAMPLE_RATE // 10
    begin = len(audio) % size if whole else 0
    blocks = [audio[at : at + size] for at in range(begin, len(audio), size)]
    return [(math.sqrt(sum(x * x for x in block) / size), max(map(abs, block))) for block in blocks]


class _Resampler:
    def __init__(self, *_rates):
        pass

    def process(self, block):
        return [block[at * 2 // 3] for at in range(len(block) * 3 // 2)]


# ------------------------------------------------------------------- the app


class FakeApp:
    """What `cloud_live` sees of the app, with a take being recorded."""

    def __init__(self, backend: str, server, model: str | None = None):
        from .transcriber import create_transcriber

        self.cfg = cloud_config(backend, enabled=True)
        self.cfg["overlay"].update(live_preview=True, live_preview_cloud_told=True)
        self.cfg["cloud"]["litellm"].update(base_url=server.url, api_key=SECRET)
        self.cfg["cloud_model"] = _STREAMS[backend] if model is None else model
        self.transcriber = create_transcriber(self.cfg)
        self.state, self._recording_id, self._quitting = "recording", 1, False
        self.audio, self.shown = array("f"), []
        self.recorder = types.SimpleNamespace(
            snapshot=lambda start_frame=0: self.audio[start_frame:]
        )

    def _take_active(self, take: int) -> bool:
        return self.state == "recording" and take == self._recording_id

    def post(self, event: str, text) -> None:
        assert event in ("preview_text", "preview_stopped"), event
        self.shown.append(text)

    def record(self, *parts: array) -> None:
        from .cloud_live import start

        if not self.audio:
            assert start(self, self._recording_id)
        for part in parts:
            self.audio = self.audio + part

    def end(self) -> str:
        """The end of the take, as `App._process` has it."""
        self.state = "processing"
        try:
            return self.transcriber.transcribe(self.audio)
        finally:
            self.state = "idle"


def failure(call) -> object:
    """The `CloudError` that `call` raises, without anything secret in it."""
    from .cloud_client import CloudError

    try:
        found = call()
    except CloudError as exc:
        assert SECRET not in str(exc) and SECRET not in repr(exc), str(exc)
        return exc
    raise AssertionError(f"nothing was raised: {found!r}")
