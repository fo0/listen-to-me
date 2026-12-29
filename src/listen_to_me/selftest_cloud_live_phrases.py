"""The self-test's checks for the live text of a hosted model without a stream
(ADR-0016): where the recording is cut, and that the phrases are the final text,
each second of it sent and paid for once. Wired up in `selftest.py`."""

from __future__ import annotations

import contextlib
import math
import random
import types
from array import array
from unittest import mock

from .audio import SAMPLE_RATE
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

_BLOCK = SAMPLE_RATE // 10


def _speech(seconds: float, seed: int = 1) -> array:
    """Words with a gap after every few of them, a tenth of a second of five.
    The samples are drawn, so that each stretch can be found again."""
    draw = random.Random(seed)
    some = [draw.choice((-1, 1)) * draw.uniform(0.2, 0.9) for _ in range(5000)]
    spoken = array("f")
    for block in range(round(seconds * 10)):
        spoken += silence(0.1) if block % 5 == 2 else array("f", draw.choices(some, k=_BLOCK))
    return spoken


class _Engine:
    """In place of `cloud_client.transcribe`: notes what it is sent. The next
    of `answers` is the text, an error to raise, or asked with `wanted`; without
    one, the text is the number of the request."""

    def __init__(self, *answers):
        self.answers, self.pieces = list(answers), []

    def __call__(self, _provider, _conn, _model, wav, *, wanted, **_options) -> str:
        self.pieces.append(array("h", wav[44:]))
        answer = self.answers.pop(0) if self.answers else f"{len(self.pieces)}."
        if callable(answer):
            answer = answer(wanted)
        if isinstance(answer, Exception):
            raise answer
        return answer

    def heard(self, *which: int) -> list[int]:
        """The samples that are no silence of all requests, or of `which`."""
        pieces = [self.pieces[at] for at in which] if which else self.pieces
        return [sample for piece in pieces for sample in piece if sample]


def _audible(audio) -> list[int]:
    from .failed_takes_wav import pcm16

    return [sample for sample in array("h", bytes(pcm16(audio))) if sample]


@contextlib.contextmanager
def _take(*answers, **settings):
    """An app that records with a model without a stream, and its engine."""
    from . import transcriber_cloud

    engine = _Engine(*answers)
    with provider(listens) as server, mock.patch.object(transcriber_cloud, "transcribe", engine):
        app = FakeApp("openai", server, "gpt-transcribe")
        app.cfg.update(settings)
        try:
            yield app, engine
        finally:
            app.state = "idle"
        assert not server.calls, "a model without a stream was connected to"


def _cuts(audio) -> list[tuple[float, float]]:
    """Where a recording that grows to `audio` is cut, and when, in seconds."""
    from .speech_pauses import measure, next_cut

    levels, begin, found = measure(audio), 0, []
    for now in range(1, len(levels) + 1):
        cut = next_cut(levels[begin:now])
        if cut is not None:
            begin += cut[0]
            found.append((begin / 10, now / 10))
    return found


def cloud_phrases_end_in_a_pause() -> None:
    """Late rather than early: after five seconds in a clear pause, after
    fifteen in a short one, and at the quietest spot where nobody pauses."""

    def scaled(audio, factor) -> array:
        return array("f", (sample * factor for sample in audio))

    with provider(listens):  # for the stand-ins
        speech = _speech(4.5)
        assert _cuts(speech + silence(0.4)) == [], "a breath is no pause"
        assert _cuts(_speech(2) + silence(2.9)) == [], "too short for a request of its own"
        assert _cuts(speech + silence(0.8)) == [(4.9, 5.3)]
        assert _cuts(_speech(12) + silence(0.7) + _speech(1)) == []
        assert _cuts(_speech(16) + silence(0.6)) == [(16.3, 16.5)]
        # A quiet microphone, and a room as loud as that one's speech.
        quiet, fan = scaled(speech, 0.04), scaled(sound(0.8), 0.04)
        assert _cuts(quiet + silence(0.8)) == [(4.9, 5.3)]
        assert _cuts(fan + speech + fan) == [(5.7, 6.1)]
        # Nobody pauses: in the longest gap, not in the shorter one.
        long = _speech(18) + silence(0.3) + _speech(8)
        assert _cuts(long) == [(18.1, 25.0)], _cuts(long)
        # Nobody speaks: a noise, a key click or a knock is no phrase.
        click = sound(0.1)
        assert _cuts(sound(60)) == _cuts(silence(60)) == []
        assert _cuts((silence(1.95) + click) * 5) == []
        # But no request gets longer than the servers take it.
        assert [now for _cut, now in _cuts(sound(250))] == [240.0]


def cloud_phrases_end_in_a_pause_of_a_loud_room() -> None:
    """A quiet voice in a noise: cut in the pauses as long as they can be told
    from the words, else only where a piece gets too long."""
    draw = random.Random(3)
    sentence, pause = 3.2, 1.0

    def voice(at: int) -> float:
        now = at / SAMPLE_RATE % (sentence + pause)
        if now >= sentence:
            return 0.0
        # Four syllables a second, each a buzz of its own loudness.
        loud = (0.35 + 0.65 * math.sin(math.pi * now * 4) ** 2) * (0.6 + 0.4 * math.cos(now * 5))
        return 0.05 * loud * math.sin(2 * math.pi * 140 * now + math.sin(2 * math.pi * 280 * now))

    clean = [voice(at) for at in range(int(34 * SAMPLE_RATE))]
    spoken = [sample for sample in clean if sample]
    power = sum(sample * sample for sample in spoken) / len(spoken)
    hiss = [draw.gauss(0, 1) for _ in clean]
    with provider(listens):  # for the stand-ins
        for decibels in (15, 9, 6):
            level = math.sqrt(power / 10 ** (decibels / 10))
            cuts = _cuts(array("f", (a + level * b for a, b in zip(clean, hiss))))
            assert 3 <= len(cuts) <= 6, (decibels, cuts)
            for cut, _now in cuts:
                assert cut % (sentence + pause) >= sentence, (decibels, "cut in a word", cut)
        level = math.sqrt(power * 3)
        cuts = _cuts(array("f", (a + level * b for a, b in zip(clean, hiss))))
        assert all(now >= 25 for _cut, now in cuts), cuts


def cloud_phrases_are_the_final_text() -> None:
    """The phrases joined are the text: complete, in order, and nothing that
    can be heard is sent twice. A silence is not sent at all."""
    with _take(initial_prompt="Jira") as (app, engine):
        app.record(_speech(4.5), silence(0.9))
        until(lambda: app.shown == ["1."], "the first phrase")
        app.record(_speech(11, 2), silence(0.6), _speech(4, 3), silence(0.5))
        until(lambda: app.shown[-1] == "1. 2.", "the second phrase")
        app.record(_speech(27, 4))
        until(lambda: app.shown[-1] == "1. 2. 3.", "a phrase without a pause")
        app.record(silence(6))
        until(lambda: len(app.shown) == 4, "a phrase in a long pause")
        app.record(_speech(1, 5))
        assert app.end().split() == [f"{n + 1}." for n in range(len(engine.pieces))]
        assert engine.heard() == _audible(app.audio), "lost, doubled or out of order"
        sent = sum(map(len, engine.pieces)) / SAMPLE_RATE
        assert sent < len(app.audio) / SAMPLE_RATE - 4, "a silence was paid for"
        assert app.transcriber.last_prompt == "Jira"
        assert app.transcriber.used == app.transcriber.settings()

    # Nothing but silence behind the last cut: nothing is left to send.
    with _take() as (app, engine):
        app.record(_speech(4.5), silence(0.9))
        until(lambda: app.shown, "the first phrase")
        app.record(silence(2))
        assert app.end() == "1." and len(engine.pieces) == 1

    # Nor behind a pause is the noise of the room, but a soft word in it is.
    draw = random.Random(5)
    room = array("f", (draw.uniform(-0.01, 0.01) for _ in range(SAMPLE_RATE)))
    hush = array("f", (sample * 0.01 for sample in room))
    soft = array("f", (sample * 0.05 for sample in _speech(0.2, 2)))
    # As quiet as a room elsewhere, but for its peaks.
    faint = array("f", (0.0055 if at % 40 == 0 else 0.0015 for at in range(SAMPLE_RATE)))
    for quiet, behind, text in (
        (room, room + room, "1."),
        (room, room[:4900], "1."),  # over in the middle of a block
        (room, room + soft + room[:3200], "1. 2."),
        (room, room[:4900] + soft[:2400], "1. 2."),  # the hotkey cuts the word off
        (hush, hush + faint + hush, "1. 2."),  # a microphone that hears little
    ):
        with _take() as (app, engine):
            app.record(_speech(4.5), quiet)
            until(lambda app=app: app.shown, "the first phrase")
            app.record(behind)
            assert app.end() == text, (text, len(engine.pieces))

    # Over before the first cut: one request with all of it, as without live text.
    with _take() as (app, engine):
        app.record(_speech(3), silence(1.2))
        assert app.end() == "1." and len(engine.pieces[0]) == len(app.audio) and not app.shown

    # The last phrase is still on its way: it is waited for.
    with _take() as (app, engine):

        def slow(_wanted, app=app) -> str:
            until(lambda: app.state == "processing", "the end of the take")
            return "One."

        engine.answers = [slow, "Two."]
        app.record(_speech(4.5), silence(0.9))
        until(lambda: engine.pieces, "the first phrase")
        app.record(_speech(1, 2))
        assert app.end() == "One. Two." and engine.heard() == _audible(app.audio)


def cloud_phrase_that_fails_loses_nothing() -> None:
    """No more phrases after a failure, and the end of the take sends what
    follows the last one that was understood. The bubble says so."""
    from .cloud_errors import BUSY, KEY, REJECTED, UNREACHABLE, CloudError, TimedOut

    busy = CloudError("OpenAI is at its limit for this key", BUSY, 429, "Pay 5 dollars")
    with _take("One.", busy, "Rest.") as (app, engine):
        app.record(_speech(4.5), silence(0.9))
        until(lambda: app.shown, "the first phrase")
        app.record(_speech(5, 2), silence(0.9))
        note = "(live text stopped: OpenAI is at its limit for this key — still recording)"
        until(lambda: app.shown[-1] == ("One.", note), "the note")
        app.record(_speech(6, 3), silence(0.9), _speech(1, 4))
        assert app.end() == "One. Rest." and len(engine.pieces) == 3
        assert engine.heard(0, 2) == _audible(app.audio)

    # The rest fails, too: that goes to the retry or the fallback engine, which
    # get the whole recording.
    down = CloudError("OpenAI has a problem", UNREACHABLE)
    with _take("One.", down, down) as (app, engine):
        app.record(_speech(4.5), silence(0.9))
        until(lambda: app.shown, "the first phrase")
        app.record(_speech(5, 2), silence(0.9))
        until(lambda: len(app.shown) == 2, "the note")
        assert failure(app.end) is down and len(engine.pieces) == 3
        assert app.transcriber.transcribe(app.audio) == "4."
        assert len(engine.pieces[3]) == len(app.audio)

    # Refused: what follows is another recording, and may be taken.
    odd = CloudError("OpenAI refused the request", REJECTED, 400)
    with _take("One.", odd, "Rest.") as (app, engine):
        app.cfg["language"] = "auto"
        app.record(_speech(4.5), silence(0.9))
        until(lambda: app.shown, "the first phrase")
        app.record(_speech(5, 2), silence(0.9))
        until(lambda: len(app.shown) == 2, "the note")
        app.record(_speech(1, 3))
        assert app.end() == "One. Rest." and len(engine.pieces) == 3

    # A refused key is not asked about twice, unless it was corrected.
    refused = CloudError("OpenAI did not accept the API key", KEY, 401)
    for corrected in (False, True):
        with _take(refused) as (app, engine):
            app.record(_speech(4.5), silence(0.9))
            until(lambda app=app: app.shown, "the note")
            if corrected:
                app.cfg["cloud"]["openai"]["api_key"] = "sk-another"
                assert app.end() == "2." and len(engine.pieces[1]) == len(app.audio)
            else:
                assert failure(app.end) is refused and len(engine.pieces) == 1

    # A provider that hangs at the end of the take has had its time.
    late = TimedOut("OpenAI did not answer in time")
    with _take() as (app, engine):
        takes: list = []

        def hangs(_wanted):
            until(lambda: takes and takes[0]._claimed.is_set(), "the end of the take")
            return late

        engine.answers = [hangs]
        app.record(_speech(4.5), silence(0.9))
        until(lambda: engine.pieces, "the first phrase")
        app.record(_speech(1, 2))
        takes.append(app.transcriber._live)
        assert failure(app.end) is late and len(engine.pieces) == 1


def cloud_phrases_end_with_their_take() -> None:
    """A cancelled take and a quitting app stop the phrase that is on its way,
    and leave nothing to a later take. Live text that is switched off sends no
    more phrases; what was understood is paid for and kept."""

    def given_up(wanted):
        from .cloud_errors import GivenUp

        until(lambda: not wanted(), "the cancel")
        return GivenUp()

    def cancelled(app) -> None:
        app.state = "idle"

    def quits(app) -> None:
        app._quitting = True

    def replaced(app) -> None:
        app.transcriber = types.SimpleNamespace(backend="faster-whisper")

    def entered(app) -> None:
        app.cfg["cloud"]["openai"]["api_key"] = "sk-another"

    for change in (cancelled, quits, replaced, entered):
        with _take(given_up) as (app, engine):
            transcriber = app.transcriber
            app.record(_speech(4.5), silence(0.9))
            until(lambda engine=engine: engine.pieces, "the first phrase")
            change(app)
            until(lambda: not workers(), "the phrase to be given up")
            assert transcriber._live is None and not app.shown, change
            app.state = "idle"
            assert transcriber.transcribe(app.audio) == "2."
            assert len(engine.pieces[1]) == len(app.audio), change

    with _take() as (app, engine):
        app.record(_speech(4.5), silence(0.9))
        until(lambda: app.shown, "the first phrase")
        app.cfg["overlay"]["live_preview"] = False
        until(lambda: app.transcriber._live._done.is_set(), "the phrases to end")
        app.record(_speech(5, 2), silence(0.9), _speech(1, 3))
        assert app.end() == "1. 2." and engine.heard() == _audible(app.audio)
        assert app.shown == ["1."], app.shown


def cloud_final_pass_sends_the_whole_recording() -> None:
    """The option for a better text at twice the price: the phrases are for
    the bubble, and one that is on its way at the end is not waited for."""
    with _take(cloud_final_pass=True) as (app, engine):
        app.record(_speech(4.5), silence(0.9))
        until(lambda: app.shown == ["1."], "the first phrase")
        app.record(_speech(1, 2))
        assert app.end() == "2." and len(engine.pieces[1]) == len(app.audio)

    def late(wanted) -> str:
        until(lambda: not wanted(), "the end of the take")
        return "Late."

    with _take(late, "All.", cloud_final_pass=True) as (app, engine):
        app.record(_speech(4.5), silence(0.9))
        until(lambda: engine.pieces, "the first phrase")
        assert app.end() == "All." and not app.shown


def cloud_phrase_without_speech_adds_no_words() -> None:
    """A model makes up a sentence for a noise. The app finds that only when it
    is the whole text, so it is left out of the phrases; spoken, it stays."""
    draw = random.Random(9)
    noise = array("f", (draw.uniform(-0.02, 0.02) for _ in range(3 * SAMPLE_RATE)))
    for behind, answer, text in (
        (noise, "Vielen Dank.", "One."),
        (noise, "Kubernetes, Jira, Falcon", "One."),
        (noise, "…", "One."),
        (noise, "But this.", "One. But this."),
        (silence(1) + _speech(0.8, 2), "Vielen Dank.", "One. Vielen Dank."),
    ):
        with _take("One.", answer, initial_prompt="Kubernetes, Jira, Falcon") as (app, engine):
            app.record(_speech(4.5), silence(0.9))
            until(lambda app=app: app.shown, "the first phrase")
            app.record(behind)
            assert app.end() == text and len(engine.pieces) == 2, (answer, text)


LIGHT_CHECKS = [
    ("cloud phrases end in a pause", cloud_phrases_end_in_a_pause),
    ("cloud phrases end in a pause of a loud room", cloud_phrases_end_in_a_pause_of_a_loud_room),
    ("cloud phrases are the final text", cloud_phrases_are_the_final_text),
    ("cloud phrase that fails loses nothing", cloud_phrase_that_fails_loses_nothing),
    ("cloud phrases end with their take", cloud_phrases_end_with_their_take),
    ("cloud final pass sends the whole recording", cloud_final_pass_sends_the_whole_recording),
    ("cloud phrase without speech adds no words", cloud_phrase_without_speech_adds_no_words),
]
