"""Packaging self-test: verifies that all runtime dependencies are bundled and
that the Qt UI constructs without error.

Run with `ListenToMe.exe --selftest` (used by CI after the PyInstaller build).
Writes results to <tempdir>/listen-to-me-selftest.log and exits non-zero on
failure — the executable is windowed, so the log file is the reliable output.

gui_smoke() runs only the light, dependency-free checks (config/icon/keymap/UI
construction) and is what the Linux CI check job calls from source.
"""

from __future__ import annotations

import contextlib
import os
import sys
import tempfile
import traceback
from pathlib import Path


# --------------------------------------------------------------- checks


def _config_roundtrip():
    from listen_to_me.config import Config

    with tempfile.TemporaryDirectory() as tmp:
        cfg = Config(path=Path(tmp) / "config.json")
        assert cfg.first_run is True  # no config file existed → onboarding
        cfg["language"] = "de"
        cfg.save()
        reloaded = Config(path=cfg.path)
        assert reloaded["language"] == "de"
        assert reloaded.first_run is False  # file exists → no onboarding


def _config_defaults():
    from listen_to_me.config import DEFAULT_FILLER_PHRASES, DEFAULTS

    assert DEFAULTS["hotkey_mode"] in ("toggle", "hold")
    assert DEFAULTS["start_in_tray"] is False
    assert DEFAULTS["injection_mode"] in ("paste", "type")
    assert DEFAULTS["live_typing"] is False  # experimental, opt-in
    assert DEFAULTS["clipboard_copy"] in ("off", "on_failure", "always")
    assert DEFAULTS["backend"] in ("faster-whisper", "openvino", "parakeet")
    assert DEFAULTS["openvino_device"] in ("auto", "cpu", "gpu", "npu")
    assert DEFAULTS["openvino_precision"] in ("int8", "fp16", "int4")
    assert DEFAULTS["parakeet_quantization"] in ("int8", "fp32")
    # The model the Parakeet backend ran before there was a choice (#286) —
    # any other default would re-download for every existing installation.
    assert DEFAULTS["parakeet_model"] == "parakeet-tdt-0.6b-v3"
    assert isinstance(DEFAULTS["beam_size"], int) and DEFAULTS["beam_size"] >= 1
    assert DEFAULTS["cpu_threads"] == 0  # automatic
    assert set(DEFAULTS["overlay"]) >= {"enabled", "show_preview", "live_preview", "preview_seconds"}
    # The default anchor is the placement every install already has: shipping
    # "cursor" would move every existing user's preview without asking (#196).
    assert DEFAULTS["overlay"]["preview_anchor"] == "icon"
    # The monitor anchor of the floating icon's position — without these the
    # icon can only be remembered by desktop coordinates, which is what put it
    # back on the main screen after every reboot.
    assert set(DEFAULTS["overlay"]) >= {"x", "y", "screen", "rel_x", "rel_y"}
    for key in ("x", "y", "screen", "rel_x", "rel_y"):
        assert DEFAULTS["overlay"][key] is None
    assert {"update_check_on_start", "include_prereleases"} <= set(DEFAULTS)
    integrations = DEFAULTS["integrations"]
    assert set(integrations) >= {"mute_while_recording", "targets"}
    assert integrations["mute_while_recording"] is False  # opt-in feature
    assert isinstance(integrations["targets"], list)
    for target in integrations["targets"]:
        assert set(target) >= {"name", "enabled", "mode", "hotkey"}
        assert target["mode"] in ("hold", "toggle")
    # The filler filter (#190) ships ON: a take with no speech comes back as a
    # sentence nobody spoke, and inserting that at the cursor is the bug — an
    # opt-in guard would leave every fresh install with it.
    assert DEFAULTS["filler_filter"] is True
    assert DEFAULTS["filler_phrases"] == DEFAULT_FILLER_PHRASES
    assert isinstance(DEFAULTS["filler_phrases"], str) and DEFAULTS["filler_phrases"].strip()
    # The second recording source (#191). An empty hotkey is what switches it
    # off, so that — not a flag — is the default; a null device means "auto-pick
    # the best loopback candidate", never "the system default input", which is
    # a microphone (system_audio.resolve_loopback_device).
    system_audio = DEFAULTS["system_audio"]
    assert set(system_audio) == {
        "hotkey", "hotkey_mode", "device", "max_seconds", "bundled_portaudio",
        "insert_at_cursor",
    }
    assert system_audio["hotkey"] == ""
    # Inserted at the cursor like a dictation unless the user picks the
    # clipboard: the source behaves the way it always did by default.
    assert system_audio["insert_at_cursor"] is True
    assert system_audio["hotkey_mode"] in ("toggle", "hold")
    assert system_audio["device"] is None
    # A recorded meeting is not a dictation, so its cap is the longer one.
    assert system_audio["max_seconds"] == 900
    assert system_audio["max_seconds"] > DEFAULTS["max_seconds"]
    # The second assistant profile: only what differs per source lives in it.
    # A base_url/api_key of its own would be one server to configure twice
    # (assistant.profile keeps the connection shared).
    assistant_system = DEFAULTS["assistant"]["system_audio"]
    assert set(assistant_system) == {"enabled", "model", "system_prompt"}
    assert assistant_system["enabled"] is False  # opt-in, like the microphone's
    assert assistant_system["model"] == ""  # empty = the shared model above
    assert assistant_system["system_prompt"].strip()
    assert assistant_system["system_prompt"] != DEFAULTS["assistant"]["system_prompt"]


def _config_survives_corrupt_sections():
    """A stored value where the defaults have a nested section must not replace
    that section. `"overlay": null` used to survive the merge, and the very
    first access (Tray.start → cfg["overlay"]["enabled"]) then raised before any
    UI existed to report it — the app just didn't start."""
    import json

    from listen_to_me.config import DEFAULTS, Config

    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "config.json"
        path.write_text(
            json.dumps(
                {
                    "overlay": None,  # whole section nulled
                    "assistant": "nonsense",  # wrong type
                    "integrations": [1, 2],  # wrong type
                    "language": "de",  # a valid sibling must still apply
                }
            ),
            encoding="utf-8",
        )
        cfg = Config(path=path)
        assert cfg["language"] == "de"
        for section in ("overlay", "assistant", "integrations"):
            assert isinstance(cfg[section], dict), section
        assert cfg["overlay"]["enabled"] == DEFAULTS["overlay"]["enabled"]
        assert cfg["assistant"]["base_url"] == DEFAULTS["assistant"]["base_url"]
        # A nested dict that IS a dict still merges key by key.
        path.write_text(json.dumps({"overlay": {"preview_seconds": 9}}), encoding="utf-8")
        cfg = Config(path=path)
        assert cfg["overlay"]["preview_seconds"] == 9
        assert cfg["overlay"]["enabled"] == DEFAULTS["overlay"]["enabled"]


def _config_survives_a_scalar_source_section():
    """The section guard one level deeper, for the two sections #190/#191 added.

    `assistant.system_audio` is a section *inside* a section, and both new ones
    are read where nothing can report a type error: `cfg["system_audio"]
    ["hotkey"]` during hotkey registration, before any window exists, and
    `assistant.profile(cfg["assistant"], source)` on the worker thread after a
    recording is already over. A hand-edited scalar in either place must cost
    that section and nothing else — `_config_survives_corrupt_sections` is the
    same rule for the sections that predate them."""
    import json

    from listen_to_me.config import DEFAULTS, Config

    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "config.json"
        path.write_text(
            json.dumps(
                {
                    "system_audio": "off",  # whole section replaced by a scalar
                    # …and the nested profile nulled, next to a sibling key that
                    # has to survive it.
                    "assistant": {"system_audio": None, "model": "mistral"},
                    "filler_filter": "yes",  # unusable scalar → that key's default
                    "filler_phrases": 5,  # a number where the list belongs
                    "max_seconds": 120,  # a valid sibling must still apply
                }
            ),
            encoding="utf-8",
        )
        cfg = Config(path=path)
        assert cfg["max_seconds"] == 120
        assert isinstance(cfg["system_audio"], dict)
        assert cfg["system_audio"] == DEFAULTS["system_audio"]
        assert isinstance(cfg["assistant"]["system_audio"], dict)
        assert cfg["assistant"]["system_audio"] == DEFAULTS["assistant"]["system_audio"]
        assert cfg["assistant"]["model"] == "mistral"
        assert cfg["filler_filter"] == DEFAULTS["filler_filter"]
        assert cfg["filler_phrases"] == DEFAULTS["filler_phrases"]
        # A section that IS a dict still merges key by key: a hotkey set by
        # hand must not cost the cap next to it.
        path.write_text(
            json.dumps(
                {
                    "system_audio": {"hotkey": "<ctrl>+<alt>+s"},
                    "assistant": {"system_audio": {"enabled": True}},
                }
            ),
            encoding="utf-8",
        )
        cfg = Config(path=path)
        assert cfg["system_audio"]["hotkey"] == "<ctrl>+<alt>+s"
        assert cfg["system_audio"]["max_seconds"] == DEFAULTS["system_audio"]["max_seconds"]
        assert isinstance(cfg["system_audio"]["hotkey_mode"], str)  # tray/app read it
        assert cfg["assistant"]["system_audio"]["enabled"] is True
        assert (
            cfg["assistant"]["system_audio"]["system_prompt"]
            == DEFAULTS["assistant"]["system_audio"]["system_prompt"]
        )


def _config_guards_scalar_types():
    """The section guard's little brother: a scalar of the wrong type must not
    reach the code that uses it. `"history_max": "many"` used to raise inside
    App.__init__ — before tray, overlay or any window existed — so the app just
    never appeared. Plausible hand-edits (a quoted number) are repaired, the
    rest falls back to that one option's default."""
    import json

    from listen_to_me.config import DEFAULTS, Config

    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "config.json"
        path.write_text(
            json.dumps(
                {
                    "history_max": "many",  # unusable → default
                    "max_seconds": "120",  # quoted number → repaired
                    "beam_size": 1.0,  # float for an int → repaired
                    "notifications": 0,  # 0/1 for a bool → repaired
                    "beep": "yes",  # unusable → default
                    "hotkey": None,  # null where a value belongs → default
                    "model": 3,  # number for a string → default
                    "hotkey_mode": "hold",  # a valid sibling must still apply
                    "overlay": {"preview_seconds": "9", "enabled": []},
                    "input_device": 2,  # default is null → no type to check
                    "model_dir": "/models",  # default is null → passed through
                },
                ensure_ascii=False,
            ),
            encoding="utf-8",
        )
        cfg = Config(path=path)
        assert cfg["history_max"] == DEFAULTS["history_max"]
        assert cfg["max_seconds"] == 120 and isinstance(cfg["max_seconds"], int)
        assert cfg["beam_size"] == 1 and isinstance(cfg["beam_size"], int)
        assert cfg["notifications"] is False
        assert cfg["beep"] == DEFAULTS["beep"]
        assert cfg["hotkey"] == DEFAULTS["hotkey"]
        assert cfg["model"] == DEFAULTS["model"]
        assert cfg["hotkey_mode"] == "hold"
        assert cfg["overlay"]["preview_seconds"] == 9
        assert cfg["overlay"]["enabled"] == DEFAULTS["overlay"]["enabled"]
        assert cfg["input_device"] == 2
        assert cfg["model_dir"] == "/models"
        # A bool where a number belongs is a mistake, not a 1 (bool subclasses
        # int) — and the repaired config must survive a save/reload cycle.
        path.write_text(json.dumps({"beam_size": True}), encoding="utf-8")
        cfg = Config(path=path)
        assert cfg["beam_size"] == DEFAULTS["beam_size"]
        cfg.save()
        assert Config(path=path)["beam_size"] == DEFAULTS["beam_size"]
        # json.load accepts the NaN/Infinity literals; int() of those raises,
        # which once escaped _coerce and reset the WHOLE config to defaults.
        # Each bad value must cost only its own key — the sibling survives.
        path.write_text(
            '{"max_seconds": NaN, "beam_size": Infinity, '
            '"assistant": {"temperature": "nan"}, "language": "de"}',
            encoding="utf-8",
        )
        cfg = Config(path=path)
        assert cfg["max_seconds"] == DEFAULTS["max_seconds"]
        assert cfg["beam_size"] == DEFAULTS["beam_size"]
        assert cfg["assistant"]["temperature"] == DEFAULTS["assistant"]["temperature"]
        assert cfg["language"] == "de"
        assert cfg.load_failed is False


def _config_beep_cue_is_held_to_known_values():
    """`beep_sound` / `beep_volume` (#469): `_coerce` fixes their types at
    load, `beep_cue` the choice and the range at the point of use — a
    hand-edited or retired style plays the default, the volume stays 0–100."""
    import json

    from listen_to_me import sounds
    from listen_to_me.config import DEFAULTS, Config, beep_cue

    keys = {key for key, _ in sounds.CHOICES}
    assert DEFAULTS["beep_sound"] in keys, DEFAULTS["beep_sound"]
    assert 0 <= DEFAULTS["beep_volume"] <= 100
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "config.json"
        for stored, expected in (
            ({"beep_sound": "nope", "beep_volume": 500}, (DEFAULTS["beep_sound"], 100)),
            ({"beep_sound": sounds.CLASSIC, "beep_volume": -3}, (sounds.CLASSIC, 0)),
            ({"beep_sound": 7, "beep_volume": "70"}, (DEFAULTS["beep_sound"], 70)),
        ):
            path.write_text(json.dumps(stored), encoding="utf-8")
            assert beep_cue(Config(path=path)) == expected, (stored, beep_cue(Config(path=path)))


def _sounds_render_valid_scaled_cached_wavs():
    """Every synthesized cue is a mono 16-bit WAV at `sounds.RATE`, peaks at
    no more than 0.95 of full scale, scales with the volume (0 = silence) and
    is rendered once per (style, cue, volume) — the settings' style list and
    the config default only name styles `sounds` can play."""
    import io
    import struct
    import wave

    from listen_to_me import sounds

    for key, label in sounds.CHOICES:
        assert key == sounds.CLASSIC or key in sounds.STYLES, key
        assert label, key
    assert sounds.CHOICES[-1][0] == sounds.CLASSIC
    assert sounds.DEFAULT_STYLE in sounds.STYLES

    def peak(data: bytes) -> int:
        assert data[:4] == b"RIFF" and data[8:12] == b"WAVE"
        with wave.open(io.BytesIO(data), "rb") as w:
            assert w.getnchannels() == 1 and w.getsampwidth() == 2
            assert w.getframerate() == sounds.RATE
            count = w.getnframes()
            frames = w.readframes(count)
        assert count > 0
        return max(abs(v) for v in struct.unpack(f"<{count}h", frames))

    for style in sounds.STYLES:
        for cue in ("start", "stop"):
            assert peak(sounds.wav(style, cue, 0)) == 0, (style, cue)
            low = peak(sounds.wav(style, cue, 30))
            high = peak(sounds.wav(style, cue, 90))
            loudest = peak(sounds.wav(style, cue, 100))
            assert 0 < low < high <= loudest <= 0.95 * 32767 + 1, (style, cue, low, high)
            assert sounds.wav(style, cue, 30) is sounds.wav(style, cue, 30), "cached"

    # The shipped levels peak at half scale at most, so the bound above never
    # meets the cap. A style loud enough to cross it pins the cap itself: the
    # level still scales below it, and every volume above it lands on 0.95.
    style = sounds.DEFAULT_STYLE
    shipped = sounds.STYLES[style]
    sounds.STYLES[style] = shipped._replace(level=0.9)
    sounds.wav.cache_clear()
    try:
        cap = round(0.95 * 32767)
        assert peak(sounds.wav(style, "start", 50)) < cap - 1000
        for cue, volume in (("start", 60), ("stop", 100)):
            assert abs(peak(sounds.wav(style, cue, volume)) - cap) <= 1, (cue, volume)
    finally:
        sounds.STYLES[style] = shipped
        sounds.wav.cache_clear()


def _config_read_failure_never_costs_the_file():
    """A config that cannot be READ must not be overwritten by the next save:
    the in-memory data is only the defaults then, and the file on disk may be
    intact (a transient AV lock) or recoverable. save() moves it aside once
    (config.json.bad) so the original stays available."""
    import json

    from listen_to_me.config import DEFAULTS, Config

    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "config.json"
        broken = '{"language": "de", THIS IS NOT JSON'
        path.write_text(broken, encoding="utf-8")
        cfg = Config(path=path)
        assert cfg.load_failed is True
        assert cfg["language"] == DEFAULTS["language"]  # defaults, not a crash
        assert path.read_text(encoding="utf-8") == broken  # load alone touches nothing
        assert cfg.save() is True
        bad = path.with_name(path.name + ".bad")
        assert bad.read_text(encoding="utf-8") == broken  # original preserved
        assert json.loads(path.read_text(encoding="utf-8"))  # fresh valid config
        assert cfg.load_failed is False
        assert cfg.save() is True  # later saves stay normal
        assert bad.read_text(encoding="utf-8") == broken  # and never touch the backup


def _config_factory_reset():
    """"Reset to factory settings" puts every value back to DEFAULTS, on disk
    as well as in memory — including nested sections, where a shallow reset
    would leave the old overlay/assistant/integration values behind. A config
    that could not be read is preserved as .bad rather than lost, exactly as a
    normal save does."""
    import json

    from listen_to_me.config import DEFAULTS, Config

    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "config.json"
        cfg = Config(path=path)
        cfg["language"] = "de"
        cfg["backend"] = "openvino"
        cfg["overlay"]["x"] = 1234
        cfg["overlay"]["enabled"] = False
        cfg["assistant"]["enabled"] = True
        assert cfg.save() is True

        assert cfg.reset() is True
        assert cfg.data == DEFAULTS
        assert cfg["overlay"]["x"] is None and cfg["overlay"]["enabled"] is True
        assert cfg["assistant"]["enabled"] is False
        assert json.loads(path.read_text(encoding="utf-8")) == DEFAULTS  # persisted
        assert Config(path=path).data == DEFAULTS  # …and survives a reload
        # DEFAULTS itself must not be aliased by the reset — mutating the live
        # config would otherwise rewrite the defaults for the whole process.
        cfg["overlay"]["x"] = 7
        assert DEFAULTS["overlay"]["x"] is None

    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "config.json"
        broken = '{"language": "de", THIS IS NOT JSON'
        path.write_text(broken, encoding="utf-8")
        cfg = Config(path=path)
        assert cfg.load_failed is True
        assert cfg.reset() is True
        assert path.with_name(path.name + ".bad").read_text(encoding="utf-8") == broken
        assert json.loads(path.read_text(encoding="utf-8")) == DEFAULTS


def _history_normalizes_entries():
    """The history file is untrusted input and its text goes straight into a
    QLabel. Entries whose "text" is not a non-empty string are dropped, so no
    renderer can be handed an int/list/None."""
    import json

    from listen_to_me.history import TranscriptHistory

    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "history.json"
        path.write_text(
            json.dumps(
                [
                    {"time": 1.0, "text": "kept"},
                    {"time": 2.0, "text": 42},  # non-string
                    {"time": 3.0, "text": ["a"]},  # non-string
                    {"time": 4.0, "text": ""},  # empty
                    {"time": 5.0},  # missing
                    "not an entry",
                ]
            ),
            encoding="utf-8",
        )
        store = TranscriptHistory(path)
        entries = store.entries()
        assert [e["text"] for e in entries] == ["kept"]
        # Appending still works on top of a filtered file.
        store.add("second")
        assert [e["text"] for e in store.entries()] == ["second", "kept"]
        store.add("second")  # exact consecutive duplicate → ignored
        assert len(store.entries()) == 2


def _history_latest_transcript():
    """What the tray/overlay "Copy last transcript" hands to the clipboard: the
    newest entry, "" when there is none (or the file is unreadable) — never an
    exception into an event handler and never a stale value after an append."""
    import json

    from listen_to_me.history import TranscriptHistory

    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "history.json"
        store = TranscriptHistory(path)
        assert store.latest() == ""  # nothing recorded yet
        store.add("first")
        store.add("second")
        assert store.latest() == "second"
        assert store.latest() == store.entries()[0]["text"]  # entries() is newest-first
        # Same normalization as entries(): a corrupt tail entry is not "the
        # last transcript", the newest usable one is.
        path.write_text(
            json.dumps([{"time": 1.0, "text": "kept"}, {"time": 2.0, "text": 42}]),
            encoding="utf-8",
        )
        assert store.latest() == "kept"
        path.write_text("{ truncated", encoding="utf-8")
        assert store.latest() == ""


def _copy_last_transcript_says_why_there_is_nothing():
    """The tray/overlay "Copy last transcript" with nothing to copy names which
    of the three empty stores it met: an empty history, one switched off, or a file
    that could not be read. Only the first may promise that a transcript is
    coming ("yet") — the other two used to get the same sentence."""
    import json

    from listen_to_me.app import App, nothing_to_copy_message
    from listen_to_me.history import TranscriptHistory

    class _App:
        # Borrowed unbound, like the clipboard-announcement check: the real App
        # needs a tray, a recorder and a transcriber.
        _copy_last_transcript = App._copy_last_transcript

        def __init__(self, history, enabled):
            self.history = history
            self.cfg = {"history_enabled": enabled}
            self.messages: list[tuple[str, bool]] = []
            self.copied: list[str] = []

        def notify(self, message, force=False):
            self.messages.append((message, force))

        def _copy_transcript(self, text):
            self.copied.append(text)

    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "history.json"
        store = TranscriptHistory(path)
        # Empty and on: the list will fill up, so "yet" is the truth.
        app = _App(store, True)
        app._copy_last_transcript()
        assert app.messages == [("No transcript in the history yet.", True)]
        assert app.copied == []
        # Empty and off: nothing will ever arrive — say so, and where to change it.
        app = _App(store, False)
        app._copy_last_transcript()
        ((message, force),) = app.messages
        assert force and "history is off" in message and "Settings → History" in message
        assert "yet" not in message
        # Unreadable: the transcripts are still in that file, whatever the switch.
        path.write_text("{ truncated", encoding="utf-8")
        for enabled in (True, False):
            app = _App(store, enabled)
            app._copy_last_transcript()
            ((message, force),) = app.messages
            assert force and message.startswith("Could not read the transcript history"), message
            assert "yet" not in message and app.copied == []
        assert path.read_text(encoding="utf-8") == "{ truncated"  # asking wrote nothing
        # "Off" stops new transcripts only: a stored one is still copied.
        path.write_text(json.dumps([{"time": 1.0, "text": "kept"}]), encoding="utf-8")
        app = _App(store, False)
        app._copy_last_transcript()
        assert app.copied == ["kept"] and app.messages == []
        # BR-03 (#489): once a take has produced a transcript the history
        # did not take, "last" is no longer the stored one — copying "kept"
        # with a "Copied to the clipboard" receipt would hand over an older
        # dictation as the one just made. Say why instead, and lead to the page.
        from listen_to_me.app import (
            LAST_TRANSCRIPT_UNSTORED_MESSAGE,
            LAST_TRANSCRIPT_UNWRITTEN_MESSAGE,
            notification_target,
        )

        app = _App(store, False)
        app.last_transcript_unstored = True
        app._copy_last_transcript()
        assert app.copied == [], "an older transcript was copied as the last one"
        assert app.messages == [(LAST_TRANSCRIPT_UNSTORED_MESSAGE, True)]
        assert notification_target(LAST_TRANSCRIPT_UNSTORED_MESSAGE) == ("page", "History")
        # History on, but its write failed: the switch is not the place to
        # send the user — the log file says why.
        app = _App(store, True)
        app.last_transcript_unstored = True
        app._copy_last_transcript()
        assert app.copied == [] and app.messages == [(LAST_TRANSCRIPT_UNWRITTEN_MESSAGE, True)]
        assert notification_target(LAST_TRANSCRIPT_UNWRITTEN_MESSAGE) == ("log", "")
        # The next stored transcript is the last one again.
        app.last_transcript_unstored = False
        app._copy_last_transcript()
        assert app.copied == ["kept"]

    # Any other failure of the second read is still an answer, never a raise
    # into the menu handler.
    class _Broken:
        def entries(self):
            raise OSError("disk gone")

    assert nothing_to_copy_message(_Broken(), True) == "Could not read the transcript history."


def _history_refuses_to_overwrite_an_unreadable_file():
    """A history file that cannot be read is its own answer — and is kept.

    Two failures in one, both silent until now. A file that could not be read
    came back as an empty list, so every surface told the user "no transcripts
    yet" about dictations that are still in the file. And the very next
    dictation appended to that empty list and *saved* it, so a history that
    was still rescuable by hand became a file holding one transcript — a
    transient read failure (a backup or virus scanner holding the file open on
    Windows is enough) was all it took.

    `entries`, `add` and `remove` therefore raise `HistoryUnavailable` and
    write nothing; `clear` keeps writing without reading, because it is the
    way back from exactly this state. `latest()` keeps its own contract — it
    feeds a menu click, not a view — and is asserted here so the two answers
    can never be quietly swapped.

    A readable list holding unusable *entries* must NOT raise: that is the
    normalization the renderers depend on, not an unreadable file.
    """
    import json

    from listen_to_me.history import HistoryUnavailable, TranscriptHistory

    def _raises(call) -> bool:
        try:
            call()
        except HistoryUnavailable:
            return True
        return False

    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "history.json"
        store = TranscriptHistory(path)
        # No file at all is an empty history, not a broken one.
        assert store.entries() == [] and store.latest() == ""
        store.add("first")
        store.add("second")
        assert [e["text"] for e in store.entries()] == ["second", "first"]

        for broken in ("{ truncated", '{"text": "not a list"}', ""):
            path.write_text(broken, encoding="utf-8")
            assert _raises(store.entries), broken
            assert _raises(lambda: store.add("a dictation made while it was broken")), broken
            assert _raises(lambda: store.remove("second")), broken
            # …and every one of those refusals left the file exactly as it was,
            # which is what makes rescuing it by hand still possible.
            assert path.read_text(encoding="utf-8") == broken, broken
            # The menu click keeps answering "" rather than raising into a
            # handler — App already reports an empty answer for it.
            assert store.latest() == "", broken

        # The escape hatch: clearing writes without reading, so it repairs the
        # file instead of being blocked by it.
        store.clear()
        assert store.entries() == []
        store.add("after the repair")
        assert [e["text"] for e in store.entries()] == ["after the repair"]

        # A readable list is readable however odd its entries are.
        path.write_text(
            json.dumps([{"time": 1.0, "text": "kept"}, {"time": 2.0, "text": 42}, "junk"]),
            encoding="utf-8",
        )
        assert [e["text"] for e in store.entries()] == ["kept"]


def _history_export_format():
    """What Settings → History → "Export…" writes: one block per transcript,
    the local timestamp above the text, blocks separated by a blank line. A
    corrupt timestamp costs the stamp of that one line, never the export."""
    from listen_to_me.history import entry_timestamp, format_entries

    stamp = entry_timestamp({"time": 1_000_000_000.0})
    assert len(stamp) == 16 and stamp[4] == "-" and stamp[10] == " "  # YYYY-MM-DD HH:MM
    for broken in ({"time": "not a number"}, {"time": 10**30}, {"time": None}, {}):
        assert entry_timestamp(broken) == ""

    text = format_entries(
        [
            {"time": 1_000_000_000.0, "text": "second entry\nwith a line break"},
            {"time": "broken", "text": "no stamp"},
            {"time": 999_999_000.0, "text": ""},  # nothing to write
            {"time": 999_999_000.0, "text": "first entry"},
        ]
    )
    blocks = text.rstrip("\n").split("\n\n")
    assert len(blocks) == 3  # the empty transcript is not a block
    assert blocks[0] == f"{stamp}\nsecond entry\nwith a line break"  # order preserved
    assert blocks[1] == "no stamp"  # unusable timestamp keeps the text
    assert text.endswith("first entry\n")  # trailing newline, no trailing blank block
    assert format_entries([]) == ""  # nothing listed → empty file, not a stray newline


def _history_export_start_path():
    """Where Settings → History → "Export…" opens its save dialog.

    The dialog used to get a bare file name, which Qt resolves against the
    process's working directory — the Windows system folder for an app the
    autostart entry launched. Now: the previous export's folder, then
    Documents, then home; a candidate that is not a directory any more is
    skipped, and only with nothing usable does the bare name come back."""
    from listen_to_me.history import export_start_path

    name = "listen-to-me-transcripts-2026-10-01.txt"
    with tempfile.TemporaryDirectory() as tmp:
        last, documents = Path(tmp) / "last", Path(tmp) / "Documents"
        last.mkdir()
        documents.mkdir()
        assert export_start_path(name, str(last), str(documents)) == str(last / name)
        assert export_start_path(name, None, str(documents)) == str(documents / name)
        # The previous folder is gone (an unplugged stick): Documents, not a
        # dialog pointed at a path that no longer exists.
        gone = Path(tmp) / "gone"
        assert export_start_path(name, str(gone), str(documents)) == str(documents / name)
        # QStandardPaths answers "" when it knows no Documents folder.
        fallback = Path(export_start_path(name, None, ""))
        assert fallback.name == name and fallback.is_absolute(), fallback
        assert fallback.parent == Path.home(), fallback


def _history_clear_prompt():
    """What Settings → History → "Clear history…" asks before deleting.

    The question used to be the same "Delete the entire transcript history?"
    for three test dictations and for months of notes. It names the number
    now, in the singular for one, and says the search field does not narrow
    the deletion while a term is in it — Export… and Copy all next to it do
    take the narrowed set. An unreadable file has no count to give and keeps
    the old wording rather than a guessed number."""
    from listen_to_me.history import clear_prompt

    many = clear_prompt(37)
    assert many.startswith("Delete all 37 stored transcripts?"), many
    assert "cannot be undone" in many
    assert "search" not in many, "an unfiltered list got the search note"
    one = clear_prompt(1)
    assert one.startswith("Delete the one stored transcript?"), one
    assert "1 stored transcripts" not in one
    unknown = clear_prompt(None)
    assert unknown.startswith("Delete the entire transcript history?"), unknown
    assert "None" not in unknown
    for count in (1, 37):
        filtered = clear_prompt(count, filtered=True)
        assert "not just the ones listed" in filtered, filtered
        assert filtered.startswith(clear_prompt(count))
    # An unreadable file lists no rows, so "the ones listed" would mean nothing.
    assert clear_prompt(None, filtered=True) == unknown
    # Failed recordings kept for a retry (#363) lose their audio too, and that
    # audio has no transcript anywhere — so the prompt names them, and asks
    # about them alone when no transcript is stored.
    for count in (None, 1, 37):
        assert clear_prompt(count, failed=0) == clear_prompt(count)
        with_one = clear_prompt(count, failed=1)
        assert with_one.startswith(clear_prompt(count).split("\n\n")[0]), with_one
        assert "audio of the failed recording kept for a retry is deleted too" in with_one
        assert "2 failed recordings kept" in clear_prompt(count, failed=2)
    only = clear_prompt(0, failed=1)
    assert only.startswith("Delete the failed recording kept for a retry?"), only
    assert "0 stored" not in only and "can no longer be retried" in only
    assert clear_prompt(0, failed=3).startswith("Delete the 3 failed recordings")
    assert "not just the ones listed" in clear_prompt(0, filtered=True, failed=3)
    assert clear_prompt(5, failed="junk") == clear_prompt(5)


def _history_inserts_a_retried_take_where_it_was_recorded():
    """`TranscriptHistory.add` with an older timestamp inserts the entry where
    it belongs in time (#363). A failed take retried from Settings → History
    was recorded days ago; appended, it would top the list — and every
    "recent transcripts" menu — with an old stamp. The cap never trims the
    entry just asked for, the duplicate check still catches the same retry
    delivered twice, a stored time that is no number stops the walk instead
    of being jumped, and the default path (no timestamp) is untouched.

    `strict` re-raises a failed write — the retry path relies on it before it
    deletes a take's audio — while the default stays lenient, because a
    dictation must never die on its history. And a hand-edited time too big
    for a float (a 400-digit integer) neither raises nor redirects a retry."""
    import json

    from listen_to_me import history as history_module
    from listen_to_me.history import TranscriptHistory

    with tempfile.TemporaryDirectory() as tmp:
        store = TranscriptHistory(Path(tmp) / "history.json", max_entries=3)
        store.add("monday", timestamp=100.0)
        store.add("wednesday", timestamp=300.0)
        store.add("tuesday", timestamp=200.0)  # the retried take, recorded in between
        assert [e["text"] for e in store.entries()] == ["wednesday", "tuesday", "monday"]
        assert store.latest() == "wednesday"
        store.add("tuesday", timestamp=200.0)  # the same retry delivered twice
        assert [e["text"] for e in store.entries()] == ["wednesday", "tuesday", "monday"]
        # Full, and older than everything kept: it stays, the oldest other goes.
        store.add("sunday", timestamp=50.0)
        assert [e["text"] for e in store.entries()] == ["wednesday", "tuesday", "sunday"]
        # The default path appends on top and drops the oldest, as it always did.
        store.add("now")
        assert [e["text"] for e in store.entries()] == ["now", "wednesday", "tuesday"]
        store.add("now")
        assert len(store.entries()) == 3
        store.path.write_text(
            json.dumps([{"time": "garbage", "text": "odd"}, {"time": 500.0, "text": "late"}]),
            encoding="utf-8",
        )
        store.add("early", timestamp=10.0)
        assert [e["text"] for e in store.entries()] == ["late", "early", "odd"]

        assert store.add("fresh") is True and store.add("fresh") is False and store.add("") is False

        def _full_disk(path, data):
            raise OSError(28, "No space left on device")

        real_write = history_module.atomic_write_json
        history_module.atomic_write_json = _full_disk
        try:
            store.add("lenient")  # logged, never raised
            try:
                store.add("strict", timestamp=20.0, strict=True)
            except OSError:
                pass
            else:
                raise AssertionError("a strict add swallowed a failed write")
        finally:
            history_module.atomic_write_json = real_write
        texts = [e["text"] for e in store.entries()]
        assert "lenient" not in texts and "strict" not in texts, texts

        store.path.write_text('[{"time": 1' + "0" * 400 + ', "text": "huge"}]', encoding="utf-8")
        assert store.add("after", timestamp=10.0) is True
        assert [e["text"] for e in store.entries()] == ["after", "huge"]
        assert store.remove("huge", 5.0) is False  # compared, not raised over
        assert store.remove("huge", None) is True


def _failed_takes_stay_on_this_machine():
    """`config.failed_takes_dir()`: the audio of failed takes is kept where it
    never roams and backups skip it — not beside the config, which on Windows
    is the roaming ``%APPDATA%`` a corporate roaming profile copies to a file
    server. ``%LOCALAPPDATA%`` on Windows, ``~/Library/Caches`` on macOS,
    ``$XDG_STATE_HOME`` or ``~/.local/state`` elsewhere — with the same rule
    `config_dir` keeps, that a set but empty variable counts as unset. Driven
    through a stand-in `sys` and the environment; nothing is created."""
    import types

    from listen_to_me import config as config_module
    from listen_to_me.config import failed_takes_dir

    keys = ("APPDATA", "LOCALAPPDATA", "XDG_STATE_HOME", "XDG_CONFIG_HOME")
    saved = {key: os.environ.get(key) for key in keys}
    real_sys = config_module.sys
    root = Path(tempfile.gettempdir()) / "listen-to-me-selftest-paths"

    def on(platform: str, **env) -> Path:
        config_module.sys = types.SimpleNamespace(platform=platform)
        for key in keys:
            os.environ.pop(key, None)
        os.environ.update(env)
        return failed_takes_dir()

    try:
        roaming, local = str(root / "Roaming"), str(root / "Local")
        windows = on("win32", APPDATA=roaming, LOCALAPPDATA=local)
        assert windows == root / "Local" / "ListenToMe" / "failed-takes", windows
        assert Path(roaming) not in windows.parents, "kept in the roaming profile"
        assert on("win32", APPDATA=roaming, LOCALAPPDATA="") == (
            root / "Roaming" / "ListenToMe" / "failed-takes"
        ), "an empty LOCALAPPDATA was not treated as unset"
        mac = on("darwin")
        assert mac == Path.home() / "Library" / "Caches" / "ListenToMe" / "failed-takes", mac
        linux = on("linux", XDG_STATE_HOME=str(root / "state"))
        assert linux == root / "state" / "listen-to-me" / "failed-takes", linux
        default_state = Path.home() / ".local" / "state" / "listen-to-me" / "failed-takes"
        assert on("linux", XDG_STATE_HOME="") == default_state
        assert on("freebsd14") == default_state
        assert not root.exists(), "asking for the folder created it"
    finally:
        config_module.sys = real_sys
        for key, value in saved.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value


def _failed_takes_are_kept_for_a_retry():
    """The store behind a failed take's Retry button (#363), and its wording.

    Audio of what the user said, kept on disk — so the bounds are what is under
    test: it round-trips within int16 precision (clipped, never wrapped round)
    and its error can be replaced; it is gone after the retention and beyond
    `max_takes`, the oldest first; the files are the owner's alone. And the
    directory is untrusted input: a traversal id is refused before it becomes a
    path, foreign names are never touched, unreadable metadata and a json
    without its wav are dropped, an old wav without its json is cleaned up, a
    symlinked directory is refused, and every field is normalized before it
    reaches a label.

    Run twice, the second time with numpy blocked: the CI runner installs no
    numpy, so the stdlib fallback is what the light gate exercises there.
    """
    import json
    import time

    from listen_to_me import failed_takes as store_module
    from listen_to_me.app import notification_target
    from listen_to_me.audio import SAMPLE_RATE
    from listen_to_me.choices import SOURCE_MIC, SOURCE_SYSTEM
    from listen_to_me.failed_takes import FailedTakes, valid_id
    from listen_to_me.failed_takes_text import (
        KEPT_NOTE,
        NOT_KEPT_NOTE,
        RETRY_DONE,
        RETRY_NO_SPEECH,
        STAYS_NOTE,
        delete_prompt,
        describe,
        format_length,
        merge_newest_first,
        with_note,
    )

    def exercise() -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            folder = root / "failed-takes"
            store = FailedTakes(folder, max_takes=3)
            assert store.entries() == [] and store.purge_expired() == 0  # no directory yet
            audio = [0.5, -0.25, 1.5, -2.0] * (SAMPLE_RATE // 4)  # one second
            entry = store.keep(audio, SOURCE_SYSTEM, RuntimeError("model could not be loaded"))
            assert entry is not None and valid_id(entry["id"]), entry
            assert entry["source"] == SOURCE_SYSTEM, entry
            assert entry["error"] == "model could not be loaded", entry
            assert abs(entry["seconds"] - 1.0) < 0.01, entry
            assert abs(entry["expires"] - entry["time"] - 7 * 86400) < 1, entry
            assert [e["id"] for e in store.entries()] == [entry["id"]]
            loaded = store.load_audio(entry["id"])
            assert len(loaded) == len(audio), len(loaded)
            for got, want in zip(list(loaded[:4]), (0.5, -0.25, 1.0, -1.0)):
                assert abs(float(got) - want) <= 2 / 32767, (got, want)
            if os.name == "posix":
                assert folder.stat().st_mode & 0o777 == 0o700, oct(folder.stat().st_mode)
                for path in folder.iterdir():
                    assert path.stat().st_mode & 0o777 == 0o600, (path, oct(path.stat().st_mode))
            assert store.update_error(entry["id"], "CUDA failed again") is True
            assert store.entries()[0]["error"] == "CUDA failed again"

            # The cap: room is made for the new take by dropping the oldest.
            now = time.time()
            older = [store.keep(audio, SOURCE_MIC, "x", timestamp=now - 60 * n) for n in (3, 2, 1)]
            assert all(older), older
            assert {e["id"] for e in store.entries()} == {
                entry["id"], older[1]["id"], older[2]["id"]
            }, "the oldest take was not the one dropped"
            assert store.remove(older[1]["id"]) is True
            assert store.remove(older[1]["id"]) is False  # already gone: no silent success
            # A pinned take — one a retry is transcribing — outlives its
            # expiry and the caps until it is unpinned; Delete… still works.
            pinned = store.keep(audio, SOURCE_MIC, "pinned", timestamp=now - 600)
            assert store.pin(pinned["id"])["id"] == pinned["id"]
            assert store.pin("f" * 32) is None and store.pin("../x") is None
            assert store._pinned == pinned["id"], "a failed pin replaced the real one"
            assert pinned["id"] in {e["id"] for e in store.entries()}
            assert store.purge_expired(now=now + 8 * 86400) >= 1  # the others went
            assert store.exists(pinned["id"]), "the purge took the take being retried"
            single = FailedTakes(folder, max_takes=1)
            single._pinned = pinned["id"]
            newest = single.keep(audio, SOURCE_MIC, "newest")
            assert store.exists(pinned["id"]) and single.exists(newest["id"])
            store.unpin()
            assert store.purge_expired(now=now + 8 * 86400) == 2
            assert store.entries() == []
            older = [store.keep(audio, SOURCE_MIC, "x", timestamp=now - 60 * n) for n in (3, 2, 1)]
            assert store.remove(older[1]["id"]) is True
            # The byte cap: one second is 32 kB of audio, so two fit and a third
            # pushes the oldest out.
            capped = FailedTakes(root / "capped", max_bytes=70_000)
            first = capped.keep(audio, SOURCE_MIC, "x", timestamp=now - 120)
            second = capped.keep(audio, SOURCE_MIC, "x", timestamp=now - 60)
            third = capped.keep(audio, SOURCE_MIC, "x")
            assert {e["id"] for e in capped.entries()} == {second["id"], third["id"]}, first
            # Expiry, at a "now" eight days ahead.
            assert store.purge_expired(now=now + 8 * 86400) == 2
            assert store.entries() == []

            # Ids that could reach a path outside the store are refused first.
            outside = root / "outside.wav"
            outside.write_bytes(b"not yours")
            for bad in ("../outside", "../x", "", None, 42, "A" * 32, "a" * 32 + "\n"):
                try:
                    store.load_audio(bad)
                except ValueError:
                    pass
                else:
                    raise AssertionError(f"load_audio accepted the id {bad!r}")
                assert store.remove(bad) is False, bad
                assert store.update_error(bad, "x") is False, bad
            assert outside.read_bytes() == b"not yours"

            # A hand-edited directory.
            good = store.keep(audio, SOURCE_MIC, "kept")
            junk = ["notes.txt", "README", "0123.wav", "f" * 32 + ".WAV", "e" * 32 + ".json.bak"]
            for name in junk:
                (folder / name).write_text("junk", encoding="utf-8")
            (folder / f"{'a' * 32}.json").write_text("{ truncated", encoding="utf-8")
            (folder / f"{'a' * 32}.wav").write_bytes(b"RIFF")
            (folder / f"{'b' * 32}.json").write_text('{"time": 1}', encoding="utf-8")  # no wav
            old_orphan, fresh_orphan = folder / f"{'c' * 32}.wav", folder / f"{'d' * 32}.wav"
            old_orphan.write_bytes(b"RIFF")
            fresh_orphan.write_bytes(b"RIFF")  # may be another instance's write in progress
            os.utime(old_orphan, (now - 7200, now - 7200))
            (folder / f"{good['id']}.json").write_text(
                json.dumps(
                    {
                        "id": "../../evil",
                        "time": now + 365 * 86400,  # would keep the audio for a year
                        "source": "speaker",
                        "seconds": "long",
                        "error": "x" * 5000,
                    }
                ),
                encoding="utf-8",
            )
            listed = store.entries()
            assert [e["id"] for e in listed] == [good["id"]], listed
            assert listed[0]["time"] <= time.time() + 1, "a future time outlived the retention"
            assert listed[0]["source"] == SOURCE_MIC and listed[0]["seconds"] == 0.0
            assert isinstance(listed[0]["error"], str) and len(listed[0]["error"]) <= 501
            left = sorted(path.name for path in folder.iterdir())
            assert left == sorted(junk + [f"{good['id']}.json", f"{good['id']}.wav", fresh_orphan.name]), left
            assert store.exists(good["id"]) and not store.exists("a" * 32)
            assert not store.exists("../x") and not store.exists(None)

            # A file that cannot be opened right now (a virus scanner, an
            # indexer, a backup holding it) is skipped, never deleted — it is
            # the only copy. Corruption is what drops a take.
            def _locked(*_args, **_kwargs):
                raise PermissionError(13, "The process cannot access the file")

            store_module.open = _locked  # shadows the builtin inside the module
            try:
                assert store.entries() == [] and store.purge_expired() == 0
            finally:
                del store_module.open
            assert (folder / f"{good['id']}.wav").exists(), "a locked take was deleted"
            assert [e["id"] for e in store.entries()] == [good["id"]]
            # …but one that can never be opened still ages out, by its files'
            # own time: an ACL that denies it must not keep it past 7 days.
            denied = store.keep(audio, SOURCE_MIC, "denied")
            for half in ("wav", "json"):
                os.utime(folder / f"{denied['id']}.{half}", (now - 8 * 86400,) * 2)
            store_module.open = _locked
            try:
                store.entries()
            finally:
                del store_module.open
            assert not (folder / f"{denied['id']}.wav").exists(), "an unreadable take never expired"
            # A directory under a take's name is no take file: its wav is an
            # orphan, removed once it is old enough, and the directory is left.
            (folder / f"{'9' * 32}.json").mkdir()
            (folder / f"{'9' * 32}.wav").write_bytes(b"RIFF")
            os.utime(folder / f"{'9' * 32}.wav", (now - 7200, now - 7200))
            assert [e["id"] for e in store.entries()] == [good["id"]]
            assert not (folder / f"{'9' * 32}.wav").exists()
            (folder / f"{'9' * 32}.json").rmdir()
            # A "[[[[…" json overflows the decoder's recursion: corrupt, dropped
            # — and the rest of the store keeps working (retention included).
            deep = "c" * 32
            (folder / f"{deep}.json").write_text("[" * 200_000, encoding="utf-8")
            (folder / f"{deep}.wav").write_bytes(b"RIFF")
            assert [e["id"] for e in store.entries()] == [good["id"]]
            assert not (folder / f"{deep}.json").exists() and not (folder / f"{deep}.wav").exists()
            assert store.keep(audio, SOURCE_MIC, "still works") is not None
            # Clear leaves such a directory alone instead of failing on it and
            # reporting audio that is not there.
            (folder / f"{'9' * 32}.json").mkdir()
            assert store.clear() == 5
            (folder / f"{'9' * 32}.json").rmdir()
            assert sorted(path.name for path in folder.iterdir()) == sorted(junk)

            if os.name == "posix":
                elsewhere = root / "elsewhere"
                elsewhere.mkdir()
                (root / "linked").symlink_to(elsewhere, target_is_directory=True)
                linked = FailedTakes(root / "linked")
                assert linked.keep(audio, SOURCE_MIC, "x") is None
                assert list(elsewhere.iterdir()) == []
                try:
                    linked.entries()
                except OSError:
                    pass
                else:
                    raise AssertionError("a symlinked store directory was listed")

    exercise()
    blocked = sys.modules.get("numpy")
    sys.modules["numpy"] = None  # import numpy now raises ImportError
    try:
        exercise()
    finally:
        if blocked is None:
            del sys.modules["numpy"]
        else:
            sys.modules["numpy"] = blocked

    # The wording, and where a click on each notification leads — the
    # retention named from the one constant, in the in-app help as well.
    from listen_to_me.failed_takes_text import RETENTION_DAYS
    from listen_to_me.help_content import HELP_TOPICS

    cuda = next(topic for topic in HELP_TOPICS if topic["id"] == "cuda")
    assert f"kept for {RETENTION_DAYS}&nbsp;days" in cuda["body"]
    assert f"kept for {RETENTION_DAYS} days" in KEPT_NOTE
    when = time.mktime((2026, 10, 27, 14, 3, 0, 0, 0, -1))
    take = {"source": SOURCE_SYSTEM, "seconds": 42.4, "time": when, "expires": when + 7 * 86400}
    assert describe(take) == "System audio · 0:42 · kept until 2026-11-03", describe(take)
    assert describe({"source": SOURCE_MIC, "seconds": 3700, "expires": 1e300}) == "Microphone · 1:01:40"
    prompt = delete_prompt(take)
    assert prompt.startswith("Delete this failed recording?"), prompt
    assert "recorded 2026-10-27 14:03" in prompt and "can no longer be retried" in prompt
    assert format_length(None) == "0:00" and format_length(-5) == "0:00"
    failed = with_note("Transcription failed: boom", KEPT_NOTE)
    assert failed == "Transcription failed: boom. " + KEPT_NOTE, failed
    assert with_note("It broke.", STAYS_NOTE) == "It broke. " + STAYS_NOTE
    assert notification_target(failed) == ("page", "History")
    assert notification_target(with_note("Transcription failed: x", NOT_KEPT_NOTE)) == ("log", "")
    for message in (STAYS_NOTE, RETRY_DONE, with_note(RETRY_NO_SPEECH, STAYS_NOTE)):
        assert notification_target(message) == ("page", "History"), message
    # The transcripts keep their own order — a corrupt time included.
    transcripts = [{"time": 300.0, "text": "c"}, {"time": 1e300, "text": "x"}, {"time": 100.0}]
    takes = [{"time": 250.0}, {"time": 50.0}, {"time": 400.0}]
    merged = merge_newest_first(transcripts, takes)
    assert [e["time"] for e in merged] == [400.0, 300.0, 1e300, 250.0, 100.0, 50.0], merged


def _history_preview_cuts_long_transcripts():
    """The collapsed History row's text rule.

    A recorded meeting (#191) is up to fifteen minutes of speech in one entry,
    so the row that used to render every transcript in full buries the whole
    list under one of them. Two limits, whichever bites first: a wall of text
    with no line breaks is cut by characters, a many-line note by lines.

    The guards are the point. A short transcript must come back untouched and
    flagged as untruncated — a "Show more" button under a complete transcript
    promises text that is not there. Line breaks are kept, because Copy hands
    back the real text and the row must not misrepresent it. And a single
    unbroken token longer than the limit must still leave something visible
    rather than collapse to the ellipsis alone."""
    from listen_to_me.history import PREVIEW_CHARS, PREVIEW_LINES, preview_text

    short = "One dictated sentence."
    assert preview_text(short) == (short, False)
    # Untouched includes the line breaks: this is the History page, not the
    # tray's one-line menu labels.
    lines = "\n".join(f"line {i}" for i in range(PREVIEW_LINES))
    assert preview_text(lines) == (lines, False)

    many = "\n".join(f"line {i}" for i in range(PREVIEW_LINES + 3))
    shown, truncated = preview_text(many)
    assert truncated and shown.endswith("…"), shown
    assert shown.count("\n") == PREVIEW_LINES - 1, shown
    assert "line 0" in shown and f"line {PREVIEW_LINES}" not in shown, shown

    wall = "word " * (PREVIEW_CHARS // 2)  # one long line, no breaks to stop at
    shown, truncated = preview_text(wall)
    assert truncated and len(shown) <= PREVIEW_CHARS + 1, len(shown)
    # Cut on a word boundary, never mid-word — and the ellipsis is spelled the
    # way every other preview in this app spells it, with no leading space.
    assert shown.endswith("word…"), shown[-30:]

    # Trailing blank lines are not content: cutting them away must not hang a
    # "Show more" button on a transcript that has nothing more to show.
    padded = "One dictated sentence.\n\n\n\n\n\n\n\n"
    assert preview_text(padded) == (padded, False)

    token = "x" * (PREVIEW_CHARS * 2)  # one unbreakable token, no spaces at all
    shown, truncated = preview_text(token)
    assert truncated and shown.startswith("x" * 20), shown[:30]

    # Untrusted input: history.json is hand-editable, so a non-string must not
    # raise here — the row would take the whole page with it.
    assert preview_text(None) == ("", False)


def _history_deletes_transcripts_by_age():
    """`history_days` deletes transcripts older than the limit, and only those.

    `prune` drops by the stored time; a time nobody can read is never a reason
    to delete (the file is hand-editable); 0 days keeps everything; `add`
    applies the limit as well but never drops the entry it was handed — a
    retried take is stored at the time it was recorded, which may already be
    past the limit, and the retry deletes its kept audio once it is stored.
    An unreadable file is left untouched, like every other writer leaves it.
    """
    import json

    from listen_to_me.history import TranscriptHistory

    day = 86400.0
    now = 1_000 * day
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "history.json"
        store = TranscriptHistory(path)
        store.add("ancient", timestamp=now - 40 * day)
        store.add("last month", timestamp=now - 20 * day)
        store.add("yesterday", timestamp=now - 1 * day)
        assert store.prune(now) == 0, "no limit set: nothing may go"
        # An entry an older build or a hand-edit left without a usable time.
        data = json.loads(path.read_text(encoding="utf-8"))
        data.insert(0, {"time": "soon", "text": "undated"})
        path.write_text(json.dumps(data), encoding="utf-8")

        store.max_age_days = 30
        assert store.prune(now) == 1
        assert [e["text"] for e in store.entries()] == ["yesterday", "last month", "undated"]
        assert store.prune(now) == 0, "a second clean-up has nothing left to do"

        # add() applies the limit to the others, never to the entry itself.
        store.max_age_days = 7
        store.add("retried", timestamp=now - 10 * day)
        texts = [e["text"] for e in store.entries()]
        assert "retried" in texts, "the retried take must survive its own store"
        assert "undated" in texts

        # An unreadable file is reported by _load and left alone.
        path.write_text("{not json", encoding="utf-8")
        assert store.prune(now) == 0
        assert path.read_text(encoding="utf-8") == "{not json"


def _history_delete_one_entry():
    """Deleting a single transcript removes exactly that one and keeps the
    rest. The row is identified by its own values, never by position: a
    recording appended while the History page sat open must not shift the
    delete onto a neighbouring transcript."""
    from listen_to_me.history import TranscriptHistory

    with tempfile.TemporaryDirectory() as tmp:
        store = TranscriptHistory(Path(tmp) / "history.json")
        store.add("first", timestamp=1.0)
        store.add("secret", timestamp=2.0)
        store.add("third", timestamp=3.0)
        # A newer recording lands between rendering the list and the click.
        store.add("fourth", timestamp=4.0)
        assert store.remove("secret", 2.0) is True
        assert [e["text"] for e in store.entries()] == ["fourth", "third", "first"]
        assert store.latest() == "fourth"  # the newest entry is untouched
        assert store.remove("secret", 2.0) is False  # already gone → no silent success
        # A stored timestamp an older build wrote as a string still matches.
        store.add("stringly", timestamp=5.0)
        assert store.remove("stringly", "5.0") is True
        # BR-09 (#489): a stamp that is no usable number still names its own
        # row. The History page hands back the value it was given, and "never
        # equal" left such a row on screen with a Delete that always answered
        # "no longer in the history". Read back from the file, as the page does.
        kept = store._load()  # in stored order, to write the file back with
        junk = ["yesterday", float("nan"), float("inf"), [1, 2]]
        store._save(kept + [{"time": stamp, "text": f"junk {i}"} for i, stamp in enumerate(junk)])
        for row in [e for e in store.entries() if str(e.get("text")).startswith("junk")]:
            assert store.remove(row["text"], row.get("time")) is True, row
        assert [e["text"] for e in store._load()] == [e["text"] for e in kept]
        # …and it still does not match a different stamp of the same text.
        store._save(kept + [{"time": "yesterday", "text": "junk"}])
        assert store.remove("junk", "today") is False
        assert store.remove("junk", 5.0) is False
        assert store.remove("junk", "yesterday") is True
        # Same text at a different second: only the named entry goes.
        store.add("repeat", timestamp=6.0)
        store.add("between", timestamp=7.0)
        store.add("repeat", timestamp=8.0)
        assert store.remove("repeat", 6.0) is True
        assert [e["text"] for e in store.entries()] == [
            "repeat", "between", "fourth", "third", "first",
        ]
        # Without a timestamp the newest match is the one the user clicked.
        assert store.remove("repeat") is True
        assert [e["text"] for e in store.entries()] == ["between", "fourth", "third", "first"]
        # An entry with no usable timestamp is still deletable by text.
        assert store.remove("between", None) is True
        assert [e["text"] for e in store.entries()] == ["fourth", "third", "first"]


def _clipboard_copy_falls_back_to_qt():
    """pyperclip raises without xclip/xsel on Linux — the Qt clipboard then has
    to take over, or every "Copy" button in the app silently does nothing on a
    bare desktop. Only a failure of both paths may report False."""
    from listen_to_me import qtutil

    _ensure_qapp()
    assert qtutil.copy_to_clipboard("") is False  # nothing to copy
    assert qtutil.copy_to_clipboard("plain text") is True

    class _Broken:
        @staticmethod
        def copy(_text):
            raise RuntimeError("no clipboard mechanism available")

    original = sys.modules.get("pyperclip")
    sys.modules["pyperclip"] = _Broken
    try:
        assert qtutil.copy_to_clipboard("via Qt") is True
        from PySide6.QtWidgets import QApplication

        assert QApplication.clipboard().text() == "via Qt"
    finally:
        if original is None:
            sys.modules.pop("pyperclip", None)
        else:
            sys.modules["pyperclip"] = original


def _history_search_matching():
    """The History page's search rule: every term must appear, in any order and
    any case. An empty query must never hide anything."""
    from listen_to_me.history import filter_entries

    entries = [
        {"time": 1.0, "text": "Meeting notes for the Kubernetes migration"},
        {"time": 2.0, "text": "Grocery list: Äpfel, Milch"},
        {"time": 3.0, "text": "kubernetes cluster upgrade plan"},
    ]

    def texts(query):
        return [e["text"] for e in filter_entries(entries, query)]

    assert len(texts("")) == 3 and len(texts("   ")) == 3  # no query hides nothing
    assert len(texts("KUBERNETES")) == 2  # case-insensitive
    assert texts("kubernetes migration") == [entries[0]["text"]]  # AND over terms
    assert texts("migration kubernetes") == [entries[0]["text"]]  # order-independent
    assert texts("ÄPFEL") == [entries[1]["text"]]  # casefold, not ASCII lower
    assert texts("nothing here") == []
    # A non-string text must not raise: the store normalizes, the file is not.
    assert filter_entries([{"text": None}], "x") == []


def _history_search_matches_the_date():
    """Searching the History page by the date a transcript carries.

    Every row shows a ``YYYY-MM-DD HH:MM`` stamp, so a date-shaped term is
    matched against that stamp as well as against the text. The guards matter
    as much as the feature: an ordinary word must never be matched against the
    stamp, and no query that found an entry before may stop finding it (a term
    with a leading "-" aside, which excludes — see the phrases and exclusions
    check below)."""
    import time as _time

    from listen_to_me.history import _is_stamp_term, entry_timestamp, filter_entries

    # Built from a real local timestamp, because the stamp is rendered in local
    # time — a hard-coded date string would fail in another time zone.
    when = _time.mktime((2026, 9, 5, 14, 30, 0, 0, 0, -1))
    other = _time.mktime((2025, 3, 17, 9, 5, 0, 0, 0, -1))
    entries = [
        {"time": when, "text": "Sprint review notes"},
        {"time": other, "text": "Older dictation about the 2026 budget"},
    ]
    day = entry_timestamp(entries[0])[:10]  # "2026-09-05"
    month = day[:7]  # "2026-09"

    def texts(query):
        return [e["text"] for e in filter_entries(entries, query)]

    assert texts(day) == [entries[0]["text"]]  # the whole day
    assert texts(month) == [entries[0]["text"]]  # a month prefix
    # A date term still matches the text as well — "2026" is written into the
    # second transcript and is the year of the first.
    assert len(texts("2026")) == 2
    # AND over terms holds across the two places: date plus a word.
    assert texts(f"{day} sprint") == [entries[0]["text"]]
    assert texts(f"{day} budget") == []
    # A word is never matched against a stamp, and a single digit is a word.
    assert _is_stamp_term("2026-09") and _is_stamp_term("14:") and _is_stamp_term("09")
    assert not _is_stamp_term("9") and not _is_stamp_term("-") and not _is_stamp_term("--")
    assert not _is_stamp_term("v2026-09") and not _is_stamp_term("")
    # An entry whose timestamp cannot be rendered keeps working: it simply has
    # no stamp to match, and must not raise out of the search.
    assert filter_entries([{"time": "junk", "text": "kept"}], day) == []
    assert filter_entries([{"time": "junk", "text": "kept"}], "kept")[0]["text"] == "kept"


def _history_search_takes_phrases_and_exclusions():
    """The History search's two operators: a "quoted phrase" matches those
    words in that order, and a leading "-" leaves out what contains the term.

    The guards matter as much as the operators: a plain query has to keep
    finding exactly what it found before, a phrase that is still being typed
    (no closing quote yet) must already narrow the list instead of emptying
    it, and a dash that is not followed by a letter or digit is text."""
    import time as _time

    from listen_to_me.history import _query_terms, entry_timestamp, filter_entries

    when = _time.mktime((2026, 9, 5, 14, 30, 0, 0, 0, -1))
    older = _time.mktime((2025, 3, 17, 9, 5, 0, 0, 0, -1))
    entries = [
        {"time": when, "text": "Draft the release notes for Friday"},
        {"time": when, "text": "Meeting: notes on the release\nplan -> next sprint"},
        {"time": older, "text": "Release   notes, second draft"},
    ]

    def texts(query):
        return [e["text"] for e in filter_entries(entries, query)]

    # Plain words: AND in any order, as before — all three mention both.
    assert len(texts("release notes")) == 3 and len(texts("notes release")) == 3
    # A phrase is those words in that order; whitespace inside the text or the
    # quotes does not matter, and neither does case.
    assert texts('"release notes"') == [entries[0]["text"], entries[2]["text"]]
    assert texts('"RELEASE  NOTES"') == texts('"release notes"')
    assert texts('"the release plan"') == [entries[1]["text"]]  # across the line break
    assert texts('"notes release"') == []
    # Still typing the phrase: the unclosed quote runs to the end of the query.
    assert texts('"release notes') == texts('"release notes"')
    # Exclusion, for a word and for a phrase, combined with a positive term.
    assert texts("release -meeting") == [entries[0]["text"], entries[2]["text"]]
    assert texts('notes -"release notes"') == [entries[1]["text"]]
    assert texts("-draft") == [entries[1]["text"]]  # exclusions alone are a query
    # An excluded date-like term is looked for in the stamp too: -2025 drops
    # the dictation from 2025 although its text never names the year.
    assert entry_timestamp(entries[2]).startswith("2025")
    assert texts("release -2025") == [entries[0]["text"], entries[1]["text"]]
    # A dash with no letter or digit after it is text, not an operator.
    assert texts("->") == [entries[1]["text"]]
    assert _query_terms("- -- ->") == [("-", False), ("--", False), ("->", False)]
    # Empty quotes say nothing and are dropped; a lone quote is no query.
    assert _query_terms('"" ""') == [] and len(texts('"')) == 3
    assert _query_terms('-"Two  Words" x') == [("two words", True), ("x", False)]
    # A quoted dash-word is the way to search for the dash itself.
    assert filter_entries([{"text": "It was -5 degrees"}], '"-5"')[0]["text"] == "It was -5 degrees"
    assert filter_entries([{"text": "It was -5 degrees"}], "-5") == []


def _recording_length_warning():
    """The heads-up before the maximum recording length: exactly once, only in
    the closing seconds, never for a cap that is short on purpose, and never an
    exception out of the 100 ms poll for a hand-edited config value."""
    from listen_to_me.app import _LENGTH_WARNING_SECONDS, length_warning_message

    warn = _LENGTH_WARNING_SECONDS
    assert length_warning_message(0.0, 300) is None  # just started
    assert length_warning_message(300 - warn - 1, 300) is None  # still a second early
    message = length_warning_message(300 - warn, 300)  # first tick inside the window
    assert message and str(warn) in message and "300" in message
    assert "seconds left" in message
    message = length_warning_message(295.0, 300)
    assert message and message.startswith("5 seconds left")
    # The cap itself is the auto-stop's business ("Maximum recording length
    # reached"), not a warning about something still to come.
    assert length_warning_message(300.0, 300) is None
    assert length_warning_message(600.0, 300) is None
    # A cap barely longer than the warning window is the user's choice, not a
    # surprise worth interrupting for.
    assert length_warning_message(warn, warn * 2) is None
    assert length_warning_message(warn + 2, warn * 2 + 2) is not None  # cap just past it
    # Untrusted config values must fall through, never raise into the poll.
    for bad in (None, "many", float("nan"), float("inf"), 0, -5):
        assert length_warning_message(10.0, bad) is None
    # A string number is a plausible hand-edit and still works.
    assert length_warning_message(295.0, "300") is not None


def _take_is_warned_about_its_own_cap():
    """The heads-up names the cap the running take really stops at.

    `_check_length_warning` used to read `cfg["max_seconds"]` on every poll
    tick, which was the same number for every take. The two recording sources
    have their own caps (`max_seconds` vs. `system_audio.max_seconds`, 300 vs.
    900 by default), so a system-audio take was warned about a limit that is
    not its own — 30 seconds before nothing happened, and never before the
    limit it actually hits. `_start_recording` stores the cap the recorder was
    opened with, and this reads that.

    Borrowed unbound onto a stub for the reason `_recorder_events_carry_their_
    take` gives: this runs inside the 100 ms poll of a real App."""
    import time

    from listen_to_me.app import STATE_IDLE, STATE_PROCESSING, STATE_RECORDING, App

    class _App:
        _check_length_warning = App._check_length_warning

        def __init__(self, cap, elapsed, state=STATE_RECORDING):
            self.state = state
            self._take_max_seconds = cap
            self._take_extend_step = cap
            self._recording_id = 1
            self._length_offer = None
            self._length_warned = False
            self._recording_started = time.monotonic() - elapsed
            # The microphone's cap, deliberately different from every `cap`
            # below: a re-read of this would name the wrong limit.
            self.cfg = {"max_seconds": 300}
            self.messages: list[str] = []

        def notify(self, message, force=False):
            self.messages.append(message)

    system = _App(900, 880)  # a system-audio take, 20 s before its own cap
    system._check_length_warning()
    assert system.messages, "a system-audio take was not warned about its own cap"
    assert "900" in system.messages[0], system.messages[0]
    assert system.messages[0].startswith("20 seconds left"), system.messages[0]
    assert "300" not in system.messages[0], "warned about the microphone's cap"
    # Once per take, not once per poll tick — and latched before the notify, so
    # a failure downstream cannot turn it into one message every 100 ms.
    system._check_length_warning()
    assert len(system.messages) == 1
    assert system._length_warned is True

    # A microphone take is warned about its own 300 s, unchanged.
    mic = _App(300, 280)
    mic._check_length_warning()
    assert mic.messages and "300" in mic.messages[0]
    assert mic.messages[0].startswith("20 seconds left")

    # Nothing outside a running take, and nothing while the cap is still far
    # away — the same two comparisons this rides the event poll for.
    for state in (STATE_IDLE, STATE_PROCESSING):
        idle = _App(900, 880, state=state)
        idle._check_length_warning()
        assert idle.messages == [], state
        assert idle._length_warned is False
    early = _App(900, 5)
    early._check_length_warning()
    assert early.messages == [] and early._length_warned is False
    # A hand-edited cap must fall through, never raise into the poll.
    for bad in (None, "many", float("nan"), 0):
        broken = _App(bad, 880)
        broken._check_length_warning()
        assert broken.messages == [], repr(bad)


def _recorder_cap_can_be_extended():
    """`Recorder.extend` moves the running take's cap up — never past the
    memory ceiling, never for a take that is not running, and never once the
    cap was reached (the stream has stopped by then and a moved cap would not
    bring it back). No PortAudio needed: the stream is only checked for being
    there, and the frame counters are what the callback compares."""
    from listen_to_me.audio import MAX_RECORDING_SECONDS, SAMPLE_RATE, Recorder

    rec = Recorder()
    assert rec.extend(300) is None  # no take running
    rec._stream = object()
    rec._max_frames = 300 * SAMPLE_RATE
    rec._frames = 280 * SAMPLE_RATE
    assert rec.extend(300) == 600
    assert rec._max_frames == 600 * SAMPLE_RATE
    # Bounded by the ceiling the recorder already enforces at start().
    assert rec.extend(10_000) == MAX_RECORDING_SECONDS
    assert rec.extend(60) is None  # already at the ceiling
    # Garbage and non-positive steps change nothing.
    rec._max_frames = 300 * SAMPLE_RATE
    for bad in (0, -5, None, "x", float("nan")):
        assert rec.extend(bad) is None, repr(bad)
    assert rec._max_frames == 300 * SAMPLE_RATE
    # The cap was hit: the callback raised CallbackStop, too late to extend.
    rec._frames = 300 * SAMPLE_RATE
    assert rec.extend(300) is None
    assert rec._max_frames == 300 * SAMPLE_RATE


def _heads_up_click_keeps_the_take_going():
    """The max-length heads-up offers more time, and a click on it takes it.

    Pinned: the offer is the take's own cap again (five more minutes for a
    dictation, fifteen for a meeting), bounded by the recorder's ceiling and
    absent once the ceiling is reached; the click raises the recorder's cap,
    re-arms the heads-up for the new end and confirms; one click per offer;
    a click that arrives after its take ended — or during the next one —
    extends nothing; every other notification still routes as before.
    Borrowed unbound onto a stub like `_take_is_warned_about_its_own_cap`."""
    import time

    from listen_to_me.app import (
        STATE_IDLE,
        STATE_RECORDING,
        App,
        length_extension,
        length_warning_message,
    )
    from listen_to_me.audio import MAX_RECORDING_SECONDS

    assert length_extension(300, 300) == 300
    assert length_extension(900, 900) == 900
    assert length_extension(3300, 900) == MAX_RECORDING_SECONDS - 3300
    assert length_extension(MAX_RECORDING_SECONDS, 300) == 0
    for bad in (None, "many", float("nan"), float("inf")):
        assert length_extension(bad, 300) == 0, repr(bad)
        assert length_extension(300, bad) == 0, repr(bad)

    plain = length_warning_message(280.0, 300)
    offered = length_warning_message(280.0, 300, extend_by=300)
    assert plain and "Click" not in plain
    assert offered and offered.startswith(plain), offered
    assert "Click this notification" in offered and "5 minutes" in offered, offered
    assert "15 minutes" in length_warning_message(880.0, 900, extend_by=900)
    assert "1 minute longer" in length_warning_message(280.0, 300, extend_by=60)
    assert "90 seconds" in length_warning_message(280.0, 300, extend_by=90)

    class _Recorder:
        def __init__(self, answer=None):
            self.calls: list[int] = []
            self.answer = answer

        def extend(self, seconds):
            self.calls.append(seconds)
            return self.answer

    class _App:
        _check_length_warning = App._check_length_warning
        _extend_take = App._extend_take
        _follow_notification = App._follow_notification

        def __init__(self, cap, elapsed, answer=None):
            self.state = STATE_RECORDING
            self._take_max_seconds = cap
            self._take_extend_step = cap
            self._recording_id = 7
            self._length_offer = None
            self._length_warned = False
            self._recording_started = time.monotonic() - elapsed
            self._settings_window = None
            self.cfg = {"max_seconds": 300}
            self.recorder = _Recorder(answer)
            self.messages: list[str] = []
            self.opened = 0

        def notify(self, message, force=False):
            self.messages.append(message)

        def _open_settings(self):
            self.opened += 1

    app = _App(300, 280, answer=600)
    app._check_length_warning()
    assert len(app.messages) == 1 and "Click this notification" in app.messages[0]
    heads_up = app.messages[0]
    app._follow_notification(heads_up)
    assert app.recorder.calls == [300], app.recorder.calls
    assert app._take_max_seconds == 600
    assert app._length_warned is False, "the new end gets no heads-up"
    assert app.messages[-1] == "Recording extended — it now stops by itself at 10:00."
    assert app.opened == 0, "the click opened a window instead of extending"
    # One click per offer.
    app._follow_notification(heads_up)
    assert app.recorder.calls == [300] and len(app.messages) == 2
    # The new end is warned about again, with the offer again.
    app._recording_started = time.monotonic() - 580
    app._check_length_warning()
    assert len(app.messages) == 3 and "600 s" in app.messages[-1]
    assert "Click this notification" in app.messages[-1]

    # A click after the take ended, or during the next take, extends nothing.
    for change in ("ended", "next take"):
        late = _App(300, 280, answer=600)
        late._check_length_warning()
        if change == "ended":
            late.state = STATE_IDLE
        else:
            late._recording_id = 8
        late._follow_notification(late.messages[0])
        assert late.recorder.calls == [] and len(late.messages) == 1, change
        assert late.opened == 0, change

    # The recorder already hit its cap between the heads-up and the click.
    too_late = _App(300, 280, answer=None)
    too_late._check_length_warning()
    too_late._follow_notification(too_late.messages[0])
    assert too_late.messages[-1].startswith("Too late to keep recording"), too_late.messages
    assert too_late._take_max_seconds == 300

    # At the ceiling there is nothing to offer, so the heads-up offers nothing
    # and a click on it is not taken for an extension.
    ceiling = _App(MAX_RECORDING_SECONDS, MAX_RECORDING_SECONDS - 20, answer=None)
    ceiling._check_length_warning()
    assert ceiling.messages and "Click" not in ceiling.messages[0]
    assert ceiling._length_offer is None
    ceiling._follow_notification(ceiling.messages[0])
    assert ceiling.recorder.calls == []


def _system_audio_transcript_can_go_to_the_clipboard():
    """`system_audio.insert_at_cursor` off: a system-audio transcript lands on
    the clipboard instead of the cursor, and the menus' Stop entry says so.

    A recorded meeting is transcribed minutes after it began, when the cursor
    is in whatever the user moved on to. Pinned through `App._process` on a
    stub (the way `_implausible_take_inserts_nothing` drives it): the
    microphone is never affected; the copy is announced and the history keeps
    the text as always; "Don't insert this transcript" still wins; a copy that
    fails points at the history — or, with the history off, inserts after all
    rather than losing the transcript. The setting's reader treats anything
    but an explicit off as the default, so a broken config cannot make a menu
    promise the clipboard."""
    import threading

    from listen_to_me.app import App
    from listen_to_me.audio import SAMPLE_RATE
    from listen_to_me.choices import SOURCE_MIC, SOURCE_SYSTEM
    from listen_to_me.config import Config, inserts_system_audio
    from listen_to_me.tray import (
        _SYSTEM_STOP_COPY_LABEL,
        _SYSTEM_STOP_LABEL,
        system_stop_label,
    )

    assert inserts_system_audio({"system_audio": {"insert_at_cursor": True}})
    assert not inserts_system_audio({"system_audio": {"insert_at_cursor": False}})
    for broken in ({}, {"system_audio": {}}, None, {"system_audio": None}):
        assert inserts_system_audio(broken), repr(broken)
    assert system_stop_label({"system_audio": {"insert_at_cursor": True}}) == _SYSTEM_STOP_LABEL
    assert system_stop_label({"system_audio": {"insert_at_cursor": False}}) == (
        _SYSTEM_STOP_COPY_LABEL
    )
    assert system_stop_label({}) == _SYSTEM_STOP_LABEL

    class _Transcriber:
        def ensure_loaded(self, notify=None, progress=None):
            pass

        def transcribe(self, audio, notify=None, progress=None):
            return "Minutes of the weekly sync."

    class _Injector:
        def __init__(self, copies):
            self.copies = copies
            self.copied: list[str] = []

        def copy_to_clipboard(self, text):
            self.copied.append(text)
            return self.copies

    class _History:
        def __init__(self):
            self.stored: list[str] = []

        def add(self, text):
            self.stored.append(text)

    class _App:
        _process = App._process
        _copy_system_transcript = App._copy_system_transcript
        _notify_copied = App._notify_copied

        def __init__(self, cfg, copies):
            self.cfg = cfg
            self.transcriber = _Transcriber()
            self.injector = _Injector(copies)
            self.history = _History()
            self.inserted: list[str] = []
            self.posts: list[tuple] = []
            self.messages: list[tuple[str, bool]] = []
            self._withhold = None
            self._withhold_lock = threading.Lock()

        def notify(self, message, force=False):
            self.messages.append((message, force))

        def post(self, kind, payload=None):
            self.posts.append((kind, payload))

        def progress(self, *args, **kwargs):
            pass

        def _insert_transcript(self, text):
            self.inserted.append(text)

    def _take(cfg, source, copies=True, withhold=None):
        app = _App(cfg, copies)
        app._process([0.0] * SAMPLE_RATE, None, source, withhold)
        return app

    text = "Minutes of the weekly sync."
    with tempfile.TemporaryDirectory() as tmp:
        cfg = Config(path=Path(tmp) / "config.json")
        cfg["filler_filter"] = False
        assert cfg["system_audio"]["insert_at_cursor"] is True  # the default
        # Default: both sources go to the cursor, nothing to the clipboard.
        for source in (SOURCE_MIC, SOURCE_SYSTEM):
            app = _take(cfg, source)
            assert app.inserted == [text] and app.injector.copied == [], source

        cfg["system_audio"]["insert_at_cursor"] = False
        system = _take(cfg, SOURCE_SYSTEM)
        assert system.inserted == [], "the transcript still went to the cursor"
        assert system.injector.copied == [text]
        assert system.history.stored == [text], "the history must keep it as always"
        assert ("Copied to the clipboard: " + text, False) in system.messages, system.messages
        assert ("flash_text", text) in system.posts
        assert ("done", None) in system.posts
        # The microphone is not this setting's business.
        mic = _take(cfg, SOURCE_MIC)
        assert mic.inserted == [text] and mic.injector.copied == []
        # "Don't insert this transcript" keeps it off the clipboard as well.
        held = threading.Event()
        held.set()
        withheld = _take(cfg, SOURCE_SYSTEM, withhold=held)
        assert withheld.injector.copied == [] and withheld.inserted == []
        # A copy that fails: the history has it, so it is named.
        failed = _take(cfg, SOURCE_SYSTEM, copies=False)
        assert failed.inserted == []
        assert any(
            force and "Settings → History" in message for message, force in failed.messages
        ), failed.messages
        # …and with the history off, inserted after all rather than lost.
        cfg["history_enabled"] = False
        lost = _take(cfg, SOURCE_SYSTEM, copies=False)
        assert lost.inserted == [text], "a transcript nobody keeps was dropped"
        cfg["history_enabled"] = True

        # Stored and read back: a hand-edited 0 is a valid off, garbage the default.
        assert cfg.save()
        assert Config(path=cfg.path)["system_audio"]["insert_at_cursor"] is False
        cfg.path.write_text(
            '{"system_audio": {"insert_at_cursor": "no"}}', encoding="utf-8"
        )
        assert Config(path=cfg.path)["system_audio"]["insert_at_cursor"] is True
        cfg.path.write_text('{"system_audio": {"insert_at_cursor": 0}}', encoding="utf-8")
        assert Config(path=cfg.path)["system_audio"]["insert_at_cursor"] is False


def _text_replacements():
    """The user's `find => replace` rules: whole-word and case-insensitive so
    one rule catches the word wherever it lands, the replacement verbatim so it
    always produces the spelling that was typed, and never an exception out of
    the worker thread for a hand-edited rule list."""
    from listen_to_me.app import apply_replacements, parse_replacements
    from listen_to_me.config import DEFAULTS

    assert DEFAULTS["replacements"] == ""  # off until the user writes a rule

    # Syntax: one rule per line, comments and blank lines ignored, a line
    # without the separator skipped instead of failing the whole list.
    rules = parse_replacements(
        "# my words\n\ncuber netes => Kubernetes\nposgres=>PostgreSQL\nbroken line\n"
    )
    assert rules == [("cuber netes", "Kubernetes"), ("posgres", "PostgreSQL")]
    assert parse_replacements("") == [] and parse_replacements(None) == []
    assert parse_replacements("=> nothing to find") == []

    # Case-insensitive, and the replacement is inserted exactly as written —
    # so the sentence-initial occurrence is corrected too, not just the inner one.
    out = apply_replacements("Posgres and posgres.", "posgres => PostgreSQL")
    assert out == "PostgreSQL and PostgreSQL."
    # Whole words only: a rule must not eat the inside of a longer word.
    assert apply_replacements("scala scalable", "scala => Scala") == "Scala scalable"
    # Multi-word search terms and an empty replacement (dropping a filler).
    assert apply_replacements("cuber netes rocks", "cuber netes => Kubernetes") == "Kubernetes rocks"
    # BR-05 (#489): deleting a word takes the blank that separated it from
    # its neighbour along — "so  this" with two spaces is what used to reach
    # the cursor and the history. One blank stays between two words, none is
    # left at either end of the text or in front of punctuation, and a line
    # break next to the word is not spacing to tidy away.
    assert apply_replacements("so like this", "like =>") == "so this"
    assert apply_replacements("Like this", "like =>") == "this"
    assert apply_replacements("just this like", "like =>") == "just this"
    assert apply_replacements("just like. Next", "like =>") == "just. Next"
    assert apply_replacements("one\nlike two", "like =>") == "one\ntwo"
    assert apply_replacements("(like)", "like =>") == "()"
    # Rules run in the order they are written.
    assert apply_replacements("a", "a => b\nb => c") == "c"
    # A term that is not a word at either end still matches (no \b guard there).
    assert apply_replacements("z.b. hier", "z.b. => zum Beispiel") == "zum Beispiel hier"
    # A backslash in the replacement is literal text, not a regex group escape.
    assert apply_replacements("path", "path => C:\\tmp") == "C:\\tmp"

    # Nothing configured, empty text, and untrusted junk all leave the
    # transcript exactly as it was rather than raising into _process.
    assert apply_replacements("unchanged", "") == "unchanged"
    assert apply_replacements("", "a => b") == ""
    for junk in (None, "no separator here", "   ", "=>", "\n\n#\n"):
        assert apply_replacements("keep me", junk) == "keep me"


def _replacement_rules_report_what_was_skipped():
    """The line the Settings page shows under the Text replacements field.

    A mistyped rule used to be dropped with a log warning only, so the field
    looked exactly like one whose rules all work. The status names how many
    rules are in force and which lines were thrown away — and collecting them
    must not change what parse_replacements returns."""
    from listen_to_me.app import (
        _MAX_REPLACEMENT_RULES,
        _MAX_REPORTED_ISSUES,
        describe_replacements,
        parse_replacements,
    )

    # An untouched field says nothing — the placeholder explains the syntax.
    for empty in ("", "   ", None, "# only a comment\n\n"):
        assert describe_replacements(empty) == ""

    # All good: the count, and nothing else.
    assert describe_replacements("a => b") == "1 rule active."
    assert describe_replacements("a => b\nc => d") == "2 rules active."

    # The two ways a line is thrown away, each naming its line number.
    one_bad = describe_replacements("a => b\nposgres -> PostgreSQL")
    assert one_bad.startswith("1 rule active · 1 line ignored:")
    assert "line 2 has no “=>”" in one_bad
    two_bad = describe_replacements("broken\n=> nothing to find\na => b")
    assert "2 lines ignored" in two_bad and "line 1" in two_bad and "line 2" in two_bad
    # Blank lines and comments are not "ignored lines" — they are syntax.
    assert describe_replacements("# note\n\na => b") == "1 rule active."

    # A pasted list of junk stays one line: the first few are named, the rest counted.
    many = describe_replacements("\n".join(f"bad line {n}" for n in range(1, 9)))
    assert "8 lines ignored" in many and "and 5 more" in many
    for named in range(1, _MAX_REPORTED_ISSUES + 1):
        assert f"line {named} has" in many
    assert f"line {_MAX_REPORTED_ISSUES + 1} has" not in many  # counted, not named

    # The cap is its own sentence rather than an "ignored line" — the parser
    # stops at it and cannot know how many lines followed.
    capped = describe_replacements("\n".join(f"w{n} => x" for n in range(_MAX_REPLACEMENT_RULES + 5)))
    assert capped == f"{_MAX_REPLACEMENT_RULES} rules active. Only the first {_MAX_REPLACEMENT_RULES} rules are used."

    # The issue list is append-only bookkeeping: the rules are the same with
    # and without it, which is what lets the status share the parser.
    spec = "a => b\nbroken\nc=>d"
    issues: list[str] = []
    assert parse_replacements(spec, issues) == parse_replacements(spec)
    assert len(issues) == 1


def _replacement_rules_can_be_tried():
    """The line under the Text replacements "Try" field: the rules as typed,
    run over a sample sentence through the very function a dictation uses —
    so what it shows is what a transcript would get, including the cases the
    rule syntax makes non-obvious (whole words only, any case)."""
    from listen_to_me.app import apply_replacements, preview_replacements

    rules = "posgres => PostgreSQL\nscala => Scala\num =>"
    # Nothing typed: no verdict, the placeholder speaks.
    for empty in ("", "   ", None):
        assert preview_replacements(empty, rules) == ""
    # The result is apply_replacements' own, word for word.
    sample = "Posgres and scala, not scalable"
    assert apply_replacements(sample, rules) == "PostgreSQL and Scala, not scalable"
    assert preview_replacements(sample, rules) == "Result: PostgreSQL and Scala, not scalable"
    # A rule that finds its word already spelled its way changes nothing, and
    # that is what the line says — not that nothing matched.
    assert preview_replacements("We use PostgreSQL", rules) == (
        "Unchanged — no rule changes this sentence."
    )
    # No rule in force: say so instead of reporting every sentence unchanged.
    for no_rules in ("", "# only a comment", "posgres -> PostgreSQL"):
        assert preview_replacements("posgres", no_rules).startswith("No rule is active yet")
    # A sentence the rules delete entirely is named, not shown as a bare prefix.
    assert preview_replacements("um", rules) == "Result: nothing — the rules delete every word of it."
    # One parse per preview, which re-runs on every keystroke: a malformed
    # line is warned about once, not once for the rule check and again for
    # the application.
    import logging

    records: list[logging.LogRecord] = []

    class _Collect(logging.Handler):
        def emit(self, record):
            records.append(record)

    collector = _Collect(level=logging.WARNING)
    app_log = logging.getLogger("listen_to_me.app")
    app_log.addHandler(collector)
    try:
        preview_replacements("posgres", "posgres => PostgreSQL\nbroken line")
    finally:
        app_log.removeHandler(collector)
    assert len(records) == 1, [record.getMessage() for record in records]


def _filler_filter_drops_a_silent_take():
    """The rule behind #190: a take with no speech comes back as a phrase the
    model invented for silence, and that phrase must not reach the cursor.

    Whisper's training data is subtitle-heavy, so near-silence decodes to a
    closing phrase ("Vielen Dank.", "Thank you.") or a subtitle annotation —
    with high confidence, which is why neither `vad_filter` nor
    `no_speech_threshold` catches it. The filter is deliberately narrow: only a
    match against the WHOLE transcript drops a take, because "vielen Dank" is
    something people really dictate and deleting it out of a sentence would be
    a far worse bug than the one this fixes.

    The bracket rule is the load-bearing half of the comparison and is pinned
    here: brackets survive `normalize`, so the shipped entry `[Musik]` catches
    the annotation while somebody dictating the word `Musik` keeps their word.
    Stripping them makes those two indistinguishable — a wrong answer, not a
    stricter filter."""
    from listen_to_me.config import DEFAULT_FILLER_PHRASES
    from listen_to_me.fillers import EMPTY_TRANSCRIPT, is_filler, normalize

    spec = DEFAULT_FILLER_PHRASES

    # The German and the English phrase, in the punctuation the model writes
    # around them — the returned value is the phrase that matched, so the log
    # can name it.
    assert is_filler("Vielen Dank.", spec) == "vielen dank"
    assert is_filler("  vielen dank!  ", spec) == "vielen dank"
    assert is_filler("„Vielen Dank!“", spec) == "vielen dank"
    assert is_filler("Thank you.", spec) == "thank you"
    assert is_filler("Untertitelung des ZDF, 2020", spec) == "untertitelung des zdf, 2020"
    # A bracketed annotation, which is a non-speech marker and not a word.
    assert is_filler("[Musik]", spec) == "[musik]"
    assert is_filler("(Music)", spec) == "(music)"

    # A real sentence that merely CONTAINS the phrase survives, at either end.
    assert is_filler("Vielen Dank für das Gespräch, ich melde mich morgen.", spec) is None
    assert is_filler("Ich bedanke mich. Vielen Dank.", spec) is None
    assert is_filler("Thank you for the summary of the release notes.", spec) is None
    # …and so does the dictated word whose *annotation* form is on the list.
    # This is the whole reason brackets are kept: without them both normalize
    # to the same string and the spoken word is deleted.
    assert is_filler("Musik", spec) is None
    assert is_filler("Applause", spec) is None
    assert normalize("[Musik]") == "[musik]" and normalize("Musik") == "musik"

    # A transcript with no letter or digit is filler on its own — a silent take
    # decodes to a lone ellipsis or a music glyph just as regularly as to a
    # phrase, and there is nothing to insert either way. Its own marker, so the
    # caller can tell the two cases apart without inventing a list entry.
    for empty in ("...", "♪♪", ".", "—", "[]", "(…)", "", "   ", None):
        assert is_filler(empty, spec) == EMPTY_TRANSCRIPT, repr(empty)
    assert EMPTY_TRANSCRIPT not in spec

    # A broken or non-string list filters nothing rather than raising: this
    # runs on the worker thread between a finished dictation and its
    # insertion, so a hand-edited list may cost the filter, never the text.
    for junk in (None, "", "   ", 12, ["Vielen Dank"], {"a": 1}, object()):
        assert is_filler("Ein ganz normaler diktierter Satz.", junk) is None, repr(junk)
    # A list handed in as a Python list is not a phrase list — str() of it
    # keeps its own brackets and quotes, so it matches nothing.
    assert is_filler("Vielen Dank.", ["Vielen Dank"]) is None


def _filler_phrases_report_what_was_skipped():
    """The line the Settings page shows under the filler phrase field.

    Same contract as `_replacement_rules_report_what_was_skipped` for the field
    next to it, and for the same reason: a line the parser threw away is
    otherwise visible in the log file only, and the field then looks exactly
    like one whose phrases all work. A punctuation-only line is the one worth
    reporting — it could only ever match a transcript that is empty anyway,
    which `is_filler` already covers on its own."""
    from listen_to_me.config import DEFAULT_FILLER_PHRASES
    from listen_to_me.fillers import (
        _MAX_REPORTED_ISSUES,
        describe_filler_phrases,
        parse_filler_phrases,
    )

    # Syntax: one phrase per line, "#" comments and blank lines ignored —
    # the same syntax as the replacements field two cards away.
    assert parse_filler_phrases("# invented phrases\n\nVielen Dank\nThank you!\n") == [
        "vielen dank",
        "thank you",
    ]
    assert parse_filler_phrases("") == [] and parse_filler_phrases(None) == []
    # A line with no letter or digit left in it is skipped and named.
    issues: list[str] = []
    assert parse_filler_phrases("Vielen Dank\n...\n♪♪\n", issues) == ["vielen dank"]
    assert issues == ["line 2 is only punctuation", "line 3 is only punctuation"], issues
    # Phrases that differ only in punctuation are one phrase, not two — a user
    # who wrote both meant one, so the duplicate is dropped without complaint.
    assert parse_filler_phrases("Vielen Dank\nvielen dank!\n„Vielen Dank“") == ["vielen dank"]
    # The issue list is append-only bookkeeping: the phrases are the same with
    # and without it, which is what lets the status share the parser.
    spec = "Vielen Dank\n---\nThank you"
    collected: list[str] = []
    assert parse_filler_phrases(spec, collected) == parse_filler_phrases(spec)
    assert len(collected) == 1

    # An untouched field says nothing — the placeholder explains the syntax.
    for quiet in ("", "   ", None, "# only a comment\n\n"):
        assert describe_filler_phrases(quiet) == "", repr(quiet)
    assert describe_filler_phrases("Vielen Dank") == "1 phrase active."
    assert describe_filler_phrases("Vielen Dank\nThank you") == "2 phrases active."
    # The shipped list has to parse clean: its header is comments and every
    # other line a usable phrase, or a fresh install greets the user with a
    # complaint about a list they never wrote.
    shipped = parse_filler_phrases(DEFAULT_FILLER_PHRASES)
    default_status = describe_filler_phrases(DEFAULT_FILLER_PHRASES)
    assert "ignored" not in default_status, default_status
    assert default_status == f"{len(shipped)} phrases active.", default_status
    assert len(shipped) >= 18, len(shipped)  # 18 today; a deletion is a regression
    assert {"vielen dank", "thank you", "[musik]"} <= set(shipped)

    # The skipped lines, each naming its line number.
    one_bad = describe_filler_phrases("Vielen Dank\n...")
    assert one_bad.startswith("1 phrase active · 1 line ignored:"), one_bad
    assert "line 2 is only punctuation" in one_bad
    # A pasted list of junk stays one line: the first few are named, the rest
    # counted (a list from somewhere else can have dozens of bad lines).
    many = describe_filler_phrases("\n".join("..." for _ in range(8)))
    assert "0 phrases active" in many and "8 lines ignored" in many and "and 5 more" in many
    for named in range(1, _MAX_REPORTED_ISSUES + 1):
        assert f"line {named} is only punctuation" in many
    assert f"line {_MAX_REPORTED_ISSUES + 1} is" not in many  # counted, not named


def _filler_take_inserts_nothing():
    """A hallucinated transcript reaches neither the cursor, the history nor
    the assistant — but only when the take's own audio carried no signal.

    `App._process` is borrowed unbound onto a stub, the way
    `_recorder_events_carry_their_take` borrows `_handle`: a real App needs a
    tray, a recorder and a transcriber. The clip verdict is driven through
    `diagnostics.clip_stats`, which `app._clip_verdict` imports lazily on every
    call — so every case below is exact without numpy and without a real
    recording, and `_clip_verdict`'s own contract (an "unknown" answer instead
    of an exception when it cannot classify at all) is under test with it.

    The case this exists for is the one the phrase list cannot decide alone.
    Two of the shipped phrases ("Vielen Dank", "Thank you") are complete
    sentences people dictate constantly in this project's own default
    language, and dropping one leaves nothing at the cursor, nothing in the
    history and nothing on the clipboard — there is no recovery path from it at
    all. So the clip decides: a phrase on a silent or quiet take is the
    hallucination the filter was written for, the same phrase on a take that
    carried a signal is a dictation and is inserted, and a verdict that could
    not be computed keeps the text as well (fail towards the user's words).

    Three orderings are pinned besides the drop itself. The filter runs before
    `apply_replacements`, or a rule that rewrote the phrase would hide it from
    the filter; it runs before the assistant, because there is nothing to gain
    from paying an LLM to rewrite a sentence nobody spoke; and a take that
    already live-typed text must NOT be filtered — dropping it then leaves the
    typed words on screen while the app reports "no speech" and stores
    nothing, which is worse than the hallucination it was trying to fix."""
    from listen_to_me import assistant as assistant_module
    from listen_to_me import diagnostics as diagnostics_module
    from listen_to_me.app import _NO_SIGNAL_VERDICTS, App, _clip_verdict
    from listen_to_me.audio import SAMPLE_RATE
    from listen_to_me.choices import SOURCE_MIC, SOURCE_SYSTEM
    from listen_to_me.config import Config

    # Membership, not `!= "ok"`: every answer that is not one of these two has
    # to keep the transcript, so growing this tuple is a deliberate decision
    # and not something a new diagnostics verdict can do by accident.
    assert set(_NO_SIGNAL_VERDICTS) == {"silent", "quiet"}, _NO_SIGNAL_VERDICTS

    class _Transcriber:
        def __init__(self, text):
            self.text = text
            self.loads = 0

        def ensure_loaded(self, notify=None, progress=None):
            self.loads += 1

        def transcribe(self, audio, notify=None, progress=None):
            return self.text

    class _Injector:
        def __init__(self):
            self.typed: list[str] = []

        def clipboard_mode(self):
            return "on_failure"

        def trailing_space(self):
            return ""

        def cursor_text(self, text):
            return text

        def type_plain_blocking(self, text):
            self.typed.append(text)
            return ""

    class _History:
        def __init__(self):
            self.stored: list[str] = []

        def add(self, text):
            self.stored.append(text)

    class _Live:
        """The take's LiveTyper, as far as _process reads it."""

        def __init__(self, committed, frames):
            self.committed_text = committed
            self.committed_frames = frames

        def join(self, timeout=None):
            pass

        def is_alive(self):
            return False

        def hand_over(self):
            return ("", bool(self.committed_text))

    class _App:
        _process = App._process

        def __init__(self, cfg, text):
            self.cfg = cfg
            self.transcriber = _Transcriber(text)
            self.injector = _Injector()
            self.history = _History()
            self.inserted: list[str] = []
            # (source, verdict) per report, the arguments the real
            # _notify_no_speech is handed: the verdict is computed once by
            # _process and passed on, and the source decides which device the
            # diagnosis names.
            self.no_speech: list[tuple] = []
            self.posts: list[tuple] = []
            self.messages: list[str] = []

        def notify(self, message, force=False):
            self.messages.append(message)

        def post(self, kind, payload=None):
            self.posts.append((kind, payload))

        def progress(self, *args, **kwargs):
            pass

        def _insert_transcript(self, text):
            self.inserted.append(text)

        def _notify_no_speech(self, audio, source=SOURCE_MIC, verdict=None):
            self.no_speech.append((source, verdict))

    audio = [0.0] * SAMPLE_RATE  # one second: long enough to be transcribed
    refined: list[str] = []

    def _refine(text, acfg):
        refined.append(text)
        return f"refined: {text}"

    # What clip_stats answers for this take. A list, not a real array: the
    # classification is the seam, and building float32 audio for a rule about
    # the *verdict* would tie a headless check to numpy for nothing.
    driven = {"verdict": "silent"}

    def _clip_stats(clip):
        if driven["verdict"] == "unknown":
            # A stripped install without numpy, or an array the classifier
            # chokes on: _clip_verdict answers "unknown" rather than letting
            # it raise through a finished dictation.
            raise RuntimeError("numpy is not installed")
        return {"peak": 0.0, "rms": 0.0, "seconds": 1.0, "verdict": driven["verdict"]}

    real_refine, real_stats = assistant_module.refine, diagnostics_module.clip_stats
    assistant_module.refine = _refine
    diagnostics_module.clip_stats = _clip_stats
    try:
        # The seam itself: whatever the classifier says is this take's verdict,
        # and a classifier that cannot run is "unknown" — never an exception.
        for answer in ("silent", "quiet", "ok", "unknown"):
            driven["verdict"] = answer
            assert _clip_verdict(audio) == answer, answer

        with tempfile.TemporaryDirectory() as tmp:
            cfg = Config(path=Path(tmp) / "config.json")
            # The assistant is ON, so "never reached" is a fact about the
            # filter rather than about a switched-off feature.
            cfg["assistant"]["enabled"] = True
            # …and a rule that would rewrite the phrase: the filter has to run
            # first, or the rewritten text no longer matches the list.
            cfg["replacements"] = "Vielen Dank => Danke für das Gespräch"

            # --- a phrase on a take that carried no signal ------------------
            for no_signal in _NO_SIGNAL_VERDICTS:
                driven["verdict"] = no_signal
                take = _App(cfg, "Vielen Dank.")
                take._process(audio, None, SOURCE_MIC)
                assert take.inserted == [], (no_signal, take.inserted)
                assert take.history.stored == [], take.history.stored
                assert refined == [], refined
                # Reported like the empty take it really was, with the verdict
                # the decision was made on — computed once, handed over.
                assert take.no_speech == [(SOURCE_MIC, no_signal)], take.no_speech
                # The worker still hands the state machine back: a dropped
                # take must not leave the app in PROCESSING.
                assert ("done", None) in take.posts
                assert ("flash_text", "Vielen Dank.") not in take.posts
            # The source travels with the take, because the diagnosis names a
            # device: a system-audio take must not send the user to their
            # microphone settings.
            driven["verdict"] = "silent"
            system = _App(cfg, "Vielen Dank.")
            system._process(audio, None, SOURCE_SYSTEM)
            assert system.no_speech == [(SOURCE_SYSTEM, "silent")], system.no_speech

            # --- the same phrase on a take that DID carry speech ------------
            # The regression this check exists to catch: a dictated "Vielen
            # Dank." was discarded, and it left nothing anywhere — not at the
            # cursor, not in the history, not on the clipboard.
            cfg["replacements"] = ""
            driven["verdict"] = "ok"
            spoken = _App(cfg, "Vielen Dank.")
            spoken._process(audio, None, SOURCE_MIC)
            assert spoken.no_speech == [], "a phrase on a clip with a signal was dropped"
            assert refined == ["Vielen Dank."], refined
            assert spoken.inserted == ["refined: Vielen Dank."], spoken.inserted
            assert spoken.history.stored == spoken.inserted, spoken.history.stored
            assert ("flash_text", "refined: Vielen Dank.") in spoken.posts

            # --- a verdict that could not be computed at all ----------------
            # Keeps the text: the filter costs a hallucination, the other
            # direction costs the user their words.
            refined.clear()
            driven["verdict"] = "unknown"
            unknown = _App(cfg, "Vielen Dank.")
            unknown._process(audio, None, SOURCE_MIC)
            assert unknown.no_speech == [], "an unclassifiable take was dropped"
            assert unknown.inserted == ["refined: Vielen Dank."], unknown.inserted
            assert unknown.history.stored == unknown.inserted

            # --- a transcript with no letter or digit in it -----------------
            # Dropped whatever the audio says: there is nothing in it anybody
            # can have said, and a lone ellipsis or music glyph at the cursor
            # is not a take somebody wants back.
            for whatever in ("ok", "unknown"):
                driven["verdict"] = whatever
                empty = _App(cfg, "...")
                empty._process(audio, None, SOURCE_MIC)
                assert empty.inserted == [], (whatever, empty.inserted)
                assert empty.history.stored == []
                assert empty.no_speech == [(SOURCE_MIC, whatever)], empty.no_speech

            # --- the switch ------------------------------------------------
            # Off, the hallucination is inserted again even on a silent take,
            # which is exactly the bug #190 is about.
            refined.clear()
            driven["verdict"] = "silent"
            cfg["assistant"]["enabled"] = False
            cfg["filler_filter"] = False
            unfiltered = _App(cfg, "Vielen Dank.")
            unfiltered._process(audio, None, SOURCE_MIC)
            assert unfiltered.inserted == ["Vielen Dank."], unfiltered.inserted
            assert unfiltered.no_speech == []

            # --- a take that already live-typed ----------------------------
            # Append-only typing cannot take anything back, so this take is
            # NOT filtered — it is stored and reported like any other, on a
            # silent clip included.
            cfg["filler_filter"] = True
            typed = _App(cfg, "")
            typed._process(audio, _Live("Vielen Dank.", len(audio)), SOURCE_MIC)
            assert typed.no_speech == [], "a live-typed take must not be dropped"
            assert typed.history.stored == ["Vielen Dank."], typed.history.stored
            assert ("flash_text", "Vielen Dank.") in typed.posts
            # An armed but silent live typer (nothing committed, nothing typed)
            # is not that case — the filter applies to it normally.
            armed = _App(cfg, "Vielen Dank.")
            armed._process(audio, _Live("", 0), SOURCE_MIC)
            assert armed.no_speech == [(SOURCE_MIC, "silent")], armed.no_speech
            assert armed.history.stored == []
    finally:
        assistant_module.refine = real_refine
        diagnostics_module.clip_stats = real_stats


def _withheld_transcript_is_not_inserted():
    """"Don't insert this transcript" keeps a running transcription's text
    away from the cursor and puts it in the history instead.

    A long system-audio take can transcribe for minutes, and by the time it is
    done the user is typing somewhere else — that is where its text would be
    pasted. The cancel event therefore means "hold the text back" while the
    state is PROCESSING, and the worker checks the take's own Event right
    before inserting. `App._handle`, `App._withhold_transcript` and
    `App._process` are borrowed onto a stub the way
    `_implausible_take_inserts_nothing` does it, so the wiring is under test:
    nothing inserted, nothing typed, no preview flash, the text in the history,
    one forced message naming where it went — and a take nobody held back still
    reaches the cursor."""
    import threading

    from listen_to_me.app import (
        STATE_IDLE,
        STATE_PROCESSING,
        STATE_RECORDING,
        App,
        withheld_message,
    )
    from listen_to_me.audio import SAMPLE_RATE
    from listen_to_me.choices import SOURCE_MIC, SOURCE_SYSTEM
    from listen_to_me.config import Config

    text = "Please send the minutes of the meeting to the whole team."

    class _Transcriber:
        def ensure_loaded(self, notify=None, progress=None):
            pass

        def transcribe(self, audio, notify=None, progress=None):
            return text

    class _Injector:
        def __init__(self):
            self.typed: list[str] = []
            self.copied: list[str] = []

        def clipboard_mode(self):
            return "always"

        def trailing_space(self):
            return ""

        def cursor_text(self, text):
            return text

        def type_plain_blocking(self, typed):
            self.typed.append(typed)
            return ""

        def copy_to_clipboard(self, copied):
            self.copied.append(copied)
            return True

    class _History:
        def __init__(self):
            self.stored: list[str] = []

        def add(self, entry):
            self.stored.append(entry)

    class _Live:
        """A LiveTyper with words still owed to the cursor."""

        committed_text = "Please send"
        committed_frames = 0

        def join(self, timeout=None):
            pass

        def is_alive(self):
            return False

        def hand_over(self):
            return ("the minutes", True)

    class _App:
        _handle = App._handle
        _process = App._process
        _withhold_transcript = App._withhold_transcript

        def __init__(self, cfg, state=STATE_PROCESSING):
            self.cfg, self.state = cfg, state
            self._withhold = None
            self._withhold_lock = threading.Lock()
            self.transcriber = _Transcriber()
            self.injector = _Injector()
            self.history = _History()
            self.inserted: list[str] = []
            self.posts: list[tuple] = []
            self.messages: list[tuple[str, bool]] = []
            self.cancelled = 0

        def notify(self, message, force=False):
            self.messages.append((message, force))

        def post(self, kind, payload=None):
            self.posts.append((kind, payload))

        def progress(self, *args, **kwargs):
            pass

        def _insert_transcript(self, inserted):
            self.inserted.append(inserted)

        def _notify_no_speech(self, audio, source=SOURCE_MIC, verdict=None):
            raise AssertionError("this take has text")

        def _cancel_recording(self):
            self.cancelled += 1

    audio = [0.0] * int(4 * SAMPLE_RATE)
    with tempfile.TemporaryDirectory() as tmp:
        cfg = Config(path=Path(tmp) / "config.json")
        cfg["history_enabled"] = True

        # Chosen while the take is transcribed: said at once, held back later.
        for source in (SOURCE_MIC, SOURCE_SYSTEM):
            app = _App(cfg)
            withhold = app._withhold = threading.Event()
            app._handle("cancel", None)
            assert withhold.is_set() and app.cancelled == 0
            assert app.messages == [(withheld_message(True, done=False), False)], app.messages
            assert "Settings → History" in app.messages[0][0]
            app._process(audio, None, source, withhold)
            assert app.inserted == [] and app.injector.copied == [], (app.inserted, source)
            assert app.history.stored == [text]
            assert not [p for p in app.posts if p[0] == "flash_text"], app.posts
            assert app.messages[-1] == (withheld_message(True, done=True), True), app.messages
            assert ("done", None) in app.posts  # the state machine is handed back

        # Nobody held it back: the take reaches the cursor as it always did —
        # and a click after the worker chose to insert is told it came too
        # late, never promised a hold-back that cannot happen any more.
        app = _App(cfg)
        withhold = app._withhold = threading.Event()
        app._process(audio, None, SOURCE_MIC, withhold)
        assert app.inserted == [text] and app.history.stored == [text]
        assert ("flash_text", text) in app.posts
        assert app._withhold is None
        app._withhold_transcript()
        assert not withhold.is_set()
        assert app.messages[-1] == ("Too late — the transcript is already being inserted.", False)
        # …and neither does a take started before the flag existed.
        app = _App(cfg)
        app._process(audio, None, SOURCE_MIC)
        assert app.inserted == [text]

        # Live typing: what is still owed is held back too; what was typed
        # during the recording is final and stays where it is.
        app = _App(cfg)
        withhold = threading.Event()
        withhold.set()
        app._process(audio, _Live(), SOURCE_MIC, withhold)
        assert app.injector.typed == [] and app.injector.copied == [], app.injector.typed

        # During a recording "cancel" still cancels the take; when idle, or
        # with no take of its own, it holds nothing back and says nothing.
        app = _App(cfg, state=STATE_RECORDING)
        app._withhold = threading.Event()
        app._handle("cancel", None)
        assert app.cancelled == 1 and not app._withhold.is_set()
        app = _App(cfg, state=STATE_IDLE)
        app._withhold = threading.Event()
        app._withhold_transcript()
        assert not app._withhold.is_set() and app.messages == []

        # With the history off, holding the text back discards it — and the
        # messages say so instead of pointing at a page that will not have it.
        cfg["history_enabled"] = False
        app = _App(cfg)
        withhold = app._withhold = threading.Event()
        app._handle("cancel", None)
        assert "discarded" in app.messages[0][0] and "History" not in app.messages[0][0]
        app._process(audio, None, SOURCE_MIC, withhold)
        assert app.history.stored == [] and app.inserted == []
        assert "discarded" in app.messages[-1][0], app.messages
        # A history that is on but could not be written is a failure, named.
        failed = withheld_message(False, done=True, history_enabled=True)
        assert "could not be saved" in failed and "log file" in failed


def _failed_take_is_kept_and_retried():
    """A take whose transcription raised keeps its audio, and Retry runs that
    audio through the pipeline again (#363).

    `App._process`, `App._handle` and `App._retry_take` are borrowed onto a
    stub the way `_withheld_transcript_is_not_inserted` does it, with a real
    `FailedTakes` and `TranscriptHistory` in a temp dir, so the wiring is under
    test. A failure before the model returned text keeps the take and says
    where to retry it — the CUDA message keeps its fix first; a failure after
    the text exists keeps nothing (the text is in the history); history off
    keeps nothing and words the message as it always was; a store that cannot
    write says so. A retry runs the assistant profile of the take's own source
    and the replacement rules, lands in the history at the take's own time,
    deletes the audio, and reaches neither the cursor, the keyboard, the
    clipboard nor the preview bubble. One that fails, finds no speech or
    cannot read its audio keeps the take with the new error; with the history
    off the text goes to the clipboard instead. And it is refused unless idle.

    The review round's cases: a history write that fails during a retry keeps
    the take (the strict write is what tells); a recognition error found by a
    retry is stored or kept; a take deleted by Delete… or "Clear history…"
    while it is retried — before its audio was read, while it was being
    transcribed, or right after its transcript was written — leaves no
    transcript behind and is never reported as still kept; "Don't insert" and
    a hotkey press during a retry say what is really going on; and `_poll`
    starts the hourly purge when it is due.
    """
    import queue
    import threading
    import time

    from listen_to_me import assistant as assistant_module
    from listen_to_me import failed_takes_flow as flow_module
    from listen_to_me import history as history_module
    from listen_to_me.app import (
        STATE_IDLE,
        STATE_PROCESSING,
        STATE_RECORDING,
        App,
        notification_target,
    )
    from listen_to_me.audio import SAMPLE_RATE
    from listen_to_me.choices import SOURCE_MIC, SOURCE_SYSTEM
    from listen_to_me.config import Config
    from listen_to_me.failed_takes import FailedTakes
    from listen_to_me.failed_takes_text import (
        EXPIRED_NOTE,
        KEPT_NOTE,
        NOT_KEPT_NOTE,
        RETRY_BUSY,
        RETRY_DONE,
        RETRY_DELETED,
        RETRY_GONE,
        RETRY_NO_SPEECH,
        RETRY_NO_SPEECH_ERROR,
        RETRY_WITHHOLD,
        STAYS_NOTE,
        with_note,
    )
    from listen_to_me.history import TranscriptHistory

    class _Transcriber:
        def __init__(self):
            self.answer: object = ""
            self.gate: tuple | None = None  # (entered, release): hold a decode open

        def ensure_loaded(self, notify=None, progress=None):
            pass

        def transcribe(self, audio, notify=None, progress=None):
            if self.gate is not None:
                entered, release = self.gate
                entered.set()
                release.wait(10)
            if isinstance(self.answer, BaseException):
                raise self.answer
            return self.answer

    class _Injector:
        def __init__(self):
            self.copied: list[str] = []
            self.typed: list[str] = []
            self.clipboard_works = True

        def clipboard_mode(self):
            return "always"

        def trailing_space(self):
            return ""

        def cursor_text(self, text):
            return text

        def type_plain_blocking(self, text):
            self.typed.append(text)
            return ""

        def copy_to_clipboard(self, text):
            self.copied.append(text)
            return self.clipboard_works

    class _Window:
        def __init__(self):
            self.changed = 0

        def history_changed(self):
            self.changed += 1

    class _App:
        _handle = App._handle
        _process = App._process
        _retry_take = App._retry_take
        _withhold_transcript = App._withhold_transcript
        _processing_elapsed = App._processing_elapsed

        def __init__(self, tmp, cfg):
            self.cfg, self.state = cfg, STATE_IDLE
            self._processing_started = time.monotonic()
            self._withhold = None
            self._withhold_lock = threading.Lock()
            self.transcriber = _Transcriber()
            self.injector = _Injector()
            self.history = TranscriptHistory(tmp / "history.json")
            self.failed_takes = FailedTakes(tmp / "failed-takes")
            self.retrying_take = None
            self._settings_window = _Window()
            self.inserted: list[str] = []
            self.no_speech: list[str] = []
            self.posts: list[tuple] = []
            self.messages: list[tuple[str, bool]] = []

        def notify(self, message, force=False):
            self.messages.append((message, force))

        def post(self, kind, payload=None):
            self.posts.append((kind, payload))

        def progress(self, *args, **kwargs):
            pass

        def _insert_transcript(self, text):
            self.inserted.append(text)

        def _notify_no_speech(self, audio, source=SOURCE_MIC, verdict=None):
            self.no_speech.append(source)

        def _set_state(self, state):
            self.state = state

    def retry(app, take_id):
        """Click Retry, let the worker finish, hand the "done" back."""
        app._retry_take(take_id)
        assert app.state == STATE_PROCESSING and app.retrying_take == take_id
        finish(app)

    def finish(app):
        for worker in threading.enumerate():
            if worker.name == "retry":
                worker.join(timeout=30)
        assert ("done", None) in app.posts
        app._handle("done", None)
        assert app.state == STATE_IDLE and app.retrying_take is None

    def _full_disk(path, data):
        raise OSError(28, "No space left on device")

    def kept(app):
        return {take["id"]: take for take in app.failed_takes.entries()}

    audio = [0.1] * (2 * SAMPLE_RATE)  # two seconds: no transcript here is too fast to be speech
    with tempfile.TemporaryDirectory() as tmp_name:
        tmp = Path(tmp_name)
        cfg = Config(path=tmp / "config.json")
        cfg["history_enabled"] = True
        app = _App(tmp, cfg)

        # --- a failure before any text: the take is kept -------------------
        app.transcriber.answer = RuntimeError("the model could not be loaded")
        app._process(audio, None, SOURCE_SYSTEM)
        takes = list(kept(app).values())
        assert len(takes) == 1 and takes[0]["source"] == SOURCE_SYSTEM, takes
        assert takes[0]["error"] == "the model could not be loaded"
        message, force = app.messages[-1]
        assert message == "Transcription failed: the model could not be loaded. " + KEPT_NOTE
        assert force and notification_target(message) == ("page", "History"), message
        assert app.inserted == [] and app.history.entries() == []
        assert ("done", None) in app.posts
        app.transcriber.answer = RuntimeError("Unable to load cudnn_ops64_9.dll")
        app._process(audio, None, SOURCE_MIC)
        message = app.messages[-1][0]
        assert message.startswith("GPU transcription needs") and message.endswith(KEPT_NOTE)
        assert notification_target(message) == ("page", "Engine")  # the fix comes first
        assert len(kept(app)) == 2

        # --- a failure after the text exists keeps nothing ------------------
        app.transcriber.answer = "This text made it."

        def _broken_insert(text):
            raise RuntimeError("the window went away")

        app._insert_transcript = _broken_insert
        app._process(audio, None, SOURCE_MIC)
        del app._insert_transcript
        assert len(kept(app)) == 2, "audio kept although its text is in the history"
        assert app.messages[-1] == ("Transcription failed: the window went away", True)
        assert [e["text"] for e in app.history.entries()] == ["This text made it."]

        # --- history off: nothing stored, the message as it always was ------
        cfg["history_enabled"] = False
        app.transcriber.answer = RuntimeError("boom")
        app._process(audio, None, SOURCE_MIC)
        assert app.messages[-1] == ("Transcription failed: boom", True)
        assert len(kept(app)) == 2
        cfg["history_enabled"] = True

        # --- a store that cannot write, and a stub that predates the store --
        (tmp / "a-file").write_text("", encoding="utf-8")
        unkept = _App(tmp, cfg)
        unkept.failed_takes = FailedTakes(tmp / "a-file" / "failed-takes")
        unkept.transcriber.answer = RuntimeError("boom")
        unkept._process(audio, None, SOURCE_MIC)
        assert unkept.messages[-1] == ("Transcription failed: boom. " + NOT_KEPT_NOTE, True)
        assert notification_target(unkept.messages[-1][0]) == ("log", "")
        del unkept.failed_takes
        unkept._process(audio, None, SOURCE_MIC)
        assert unkept.messages[-1] == ("Transcription failed: boom", True)

        # --- a retry that works ---------------------------------------------
        newer = "A dictation made after the failed take."
        app.history.add(newer)
        take = app.failed_takes.keep(audio, SOURCE_SYSTEM, "boom", timestamp=time.time() - 3600)
        # The profile of the take's own source: only the system-audio one is on.
        cfg["assistant"]["enabled"] = False
        cfg["assistant"]["system_audio"]["enabled"] = True
        cfg["replacements"] = "lost => found"
        profiles: list[dict] = []

        def _refine(text, acfg):
            profiles.append(acfg)
            return f"Minutes: {text}"

        real_refine = assistant_module.refine
        assistant_module.refine = _refine
        app.transcriber.answer = "the words that were lost"
        app.posts.clear()
        try:
            retry(app, take["id"])
            expected = assistant_module.profile(cfg["assistant"], SOURCE_SYSTEM)
        finally:
            assistant_module.refine = real_refine
            cfg["assistant"]["system_audio"]["enabled"] = False
        assert profiles == [expected], profiles
        # Below both transcripts made since it was recorded, not on top.
        stored = app.history.entries()
        assert [e["text"] for e in stored] == [
            newer, "This text made it.", "Minutes: the words that were found"
        ], stored
        assert abs(stored[2]["time"] - take["time"]) < 1e-6, "not stored at the take's own time"
        assert take["id"] not in kept(app)
        assert app.inserted == [] and app.injector.copied == [] and app.injector.typed == []
        assert not [p for p in app.posts if p[0] == "flash_text"], app.posts
        assert app.messages[-1] == (RETRY_DONE, True)

        # --- retries that keep the take -------------------------------------
        take = app.failed_takes.keep(audio, SOURCE_MIC, "first error")
        app.transcriber.answer = RuntimeError("second error")
        retry(app, take["id"])
        assert kept(app)[take["id"]]["error"] == "second error"
        assert app.messages[-1] == ("Retry failed: second error. " + STAYS_NOTE, True)
        assert notification_target(app.messages[-1][0]) == ("page", "History")
        app.transcriber.answer = ""
        retry(app, take["id"])
        assert kept(app)[take["id"]]["error"] == RETRY_NO_SPEECH_ERROR
        assert app.messages[-1] == (with_note(RETRY_NO_SPEECH, STAYS_NOTE), True)
        assert app.no_speech == []
        (tmp / "failed-takes" / f"{take['id']}.wav").write_bytes(b"not a wav at all")
        retry(app, take["id"])
        assert "RIFF" in kept(app)[take["id"]]["error"], kept(app)[take["id"]]
        assert app.messages[-1][0].startswith("Retry failed:")
        assert app.messages[-1][0].endswith(STAYS_NOTE)

        # --- history off: the clipboard instead, or the take stays ----------
        cfg["history_enabled"] = False
        before = len(app.history.entries())
        take = app.failed_takes.keep(audio, SOURCE_MIC, "boom")
        app.transcriber.answer = "Words for the clipboard."
        retry(app, take["id"])
        assert app.injector.copied == ["Words for the clipboard."], app.injector.copied
        assert len(app.history.entries()) == before and take["id"] not in kept(app)
        assert "clipboard" in app.messages[-1][0], app.messages[-1]
        take = app.failed_takes.keep(audio, SOURCE_MIC, "boom")
        app.injector.clipboard_works = False
        retry(app, take["id"])
        assert kept(app)[take["id"]]["error"].startswith("Transcribed, but the history is off")
        assert app.messages[-1][0].endswith(STAYS_NOTE)
        cfg["history_enabled"] = True
        app.injector.clipboard_works = True

        # --- a history write that fails during a retry keeps the take --------
        take = app.failed_takes.keep(audio, SOURCE_MIC, "boom")
        words = "Words the history could not take."
        app.transcriber.answer = words
        app.injector.copied.clear()
        real_write = history_module.atomic_write_json
        history_module.atomic_write_json = _full_disk
        try:
            retry(app, take["id"])
        finally:
            history_module.atomic_write_json = real_write
        assert take["id"] in kept(app), "the only copy was deleted after a failed write"
        assert kept(app)[take["id"]]["error"].startswith("Transcribed, but the history could not")
        message = app.messages[-1][0]
        assert "could not be saved to the history" in message and message.endswith(STAYS_NOTE)
        assert app.injector.copied == [words]  # on the clipboard on top, not instead
        assert words not in [e["text"] for e in app.history.entries()]

        # --- a retry whose transcript is a recognition error ----------------
        app.transcriber.answer = "word " * 200  # 1000 characters in two seconds
        retry(app, take["id"])
        assert take["id"] not in kept(app), "a stored recognition error kept its take"
        stored = app.history.entries()
        assert any(e["text"] == ("word " * 200).strip() for e in stored), stored[:1]
        assert app.messages[-1][0].startswith("Retry done, but the transcript looks like")
        take = app.failed_takes.keep(audio, SOURCE_MIC, "boom")
        history_module.atomic_write_json = _full_disk
        try:
            flow_module.implausible_retry(app, take, "a repetition loop", "loop loop loop")
        finally:
            history_module.atomic_write_json = real_write
        note = "The retry produced what looks like a recognition error (a repetition loop)"
        assert kept(app)[take["id"]]["error"] == note + "."
        assert app.messages[-1] == (with_note(note, STAYS_NOTE), True)

        # --- the take is deleted while it is retried -------------------------
        def raced(read_first: bool, how: str, first: bool) -> None:
            take = app.failed_takes.keep(audio, SOURCE_MIC, "boom")
            entered, release = threading.Event(), threading.Event()
            words = f"Words of a recording deleted {how} (read first: {read_first})."
            app.transcriber.answer = words
            if read_first:
                app.transcriber.gate = (entered, release)  # held in the decode
            else:
                real_load = app.failed_takes.load_audio

                def _slow_load(take_id):  # held before the audio is read
                    entered.set()
                    release.wait(10)
                    return real_load(take_id)

                app.failed_takes.load_audio = _slow_load
            app.posts.clear()
            app._retry_take(take["id"])
            try:
                assert entered.wait(10), "the retry never started"
                if first:
                    # While it runs: "Don't insert" holds nothing back, and a
                    # hotkey press names the retry, not "the previous recording".
                    app._handle("cancel", None)
                    assert app.messages[-1] == (RETRY_WITHHOLD, False), app.messages[-1]
                    assert app._withhold is None, "a retry armed a hold-back"
                    app._handle("toggle", SOURCE_MIC)
                    assert app.messages[-1][0].startswith("Still retrying a failed recording")
                if how == "by Delete…":
                    assert app.failed_takes.remove(take["id"]) is True
                else:  # in the order the History page clears
                    app.failed_takes.clear()
                    app.history.clear()
            finally:
                release.set()
                finish(app)
                app.transcriber.gate = None
                app.failed_takes.__dict__.pop("load_audio", None)
            assert words not in [e["text"] for e in app.history.entries()], how
            assert app.messages[-1] == (RETRY_DELETED, True), (how, read_first, app.messages[-1])

        first = True
        for read_first in (True, False):
            for how in ("by Delete…", "by Clear history…"):
                raced(read_first, how, first)
                first = False
        # Deleted right after the write, before the second look: taken back out.
        take = app.failed_takes.keep(audio, SOURCE_MIC, "boom")
        app.transcriber.answer = "Words stored just as their recording was deleted."
        real_add = app.history.add

        def _add_then_delete(*args, **kwargs):
            added = real_add(*args, **kwargs)
            app.failed_takes.remove(take["id"])
            return added

        app.history.add = _add_then_delete
        try:
            retry(app, take["id"])
        finally:
            del app.history.add
        assert app.transcriber.answer not in [e["text"] for e in app.history.entries()]
        assert app.messages[-1] == (RETRY_DELETED, True)

        # --- expired while it is retried: the purge must not take it --------
        # A take at the end of its week, retried as a long transcription,
        # while the History search re-renders (each listing purges) or the
        # hourly purge fires: its finished transcript must still be stored.
        take = app.failed_takes.keep(audio, SOURCE_MIC, "boom")
        entered, release = threading.Event(), threading.Event()
        app.transcriber.gate = (entered, release)
        app.transcriber.answer = "Words retried at the very end of their week."
        app.posts.clear()
        app._retry_take(take["id"])
        try:
            assert entered.wait(10), "the retry never started"
            app.failed_takes.purge_expired(now=time.time() + 8 * 86400)
            assert app.failed_takes.exists(take["id"]), "the purge took the take being retried"
        finally:
            release.set()
            finish(app)
            app.transcriber.gate = None
        assert app.messages[-1] == (RETRY_DONE, True), app.messages[-1]
        assert app.transcriber.answer in [e["text"] for e in app.history.entries()]
        assert app.failed_takes._pinned is None, '"done" left the take pinned'

        # --- expired while it is retried, and the retry fails again ----------
        # The pin held it for this retry only: "it stays" would be undone by
        # the next listing, so the take goes now and the message says so.
        take = app.failed_takes.keep(audio, SOURCE_MIC, "boom")
        app.transcriber.answer = RuntimeError("still broken")
        real_time = flow_module.time

        class _WeekLater:
            @staticmethod
            def time():
                return real_time.time() + 8 * 86400

        flow_module.time = _WeekLater
        try:
            retry(app, take["id"])
        finally:
            flow_module.time = real_time
        assert app.messages[-1] == (
            with_note("Retry failed: still broken", EXPIRED_NOTE), True
        ), app.messages[-1]
        assert not app.failed_takes.exists(take["id"]), "an expired take was kept on"

        # --- refused unless idle, and a take that is gone --------------------
        app.state = STATE_RECORDING
        changed = app._settings_window.changed
        app._retry_take(take["id"])
        assert app.messages[-1] == (RETRY_BUSY, True)
        assert app.state == STATE_RECORDING and app.retrying_take is None
        assert not [t for t in threading.enumerate() if t.name == "retry"]
        assert app._settings_window.changed == changed + 1  # "Retrying…" is relabelled
        app.state = STATE_IDLE
        app._handle("retry_take", "f" * 32)  # as the History page posts it
        assert app.messages[-1] == (RETRY_GONE, True) and app.state == STATE_IDLE

    # --- the hourly purge rides the poll ------------------------------------
    class _Poller:
        _poll = App._poll
        overlay = None

        def __init__(self, store):
            self.events: queue.Queue = queue.Queue()
            self.failed_takes = store
            self._next_purge = time.monotonic() + 100

        def _handle(self, kind, payload):
            pass

        def _check_length_warning(self):
            pass

        def _check_silent_microphone(self):
            pass

        def _check_silence_auto_stop(self):
            pass

        def _tick_recording_clock(self):
            pass

    started: list = []
    real_start = flow_module.start_purge
    flow_module.start_purge = started.append
    try:
        store = object()
        poller = _Poller(store)
        poller._poll()
        assert started == [], "purged before it was due"
        poller._next_purge = 0.0
        poller._poll()
        poller._poll()
        assert started == [store], started
        assert poller._next_purge > time.monotonic() + flow_module.PURGE_INTERVAL_S - 60
        del poller.failed_takes  # a stub that predates the store is left alone
        poller._next_purge = 0.0
        poller._poll()
        assert started == [store]
    finally:
        flow_module.start_purge = real_start


def _notifications_lead_to_the_place_they_name():
    """A click on a notification opens the place it names, and a notification
    naming nowhere stays a no-op.

    Driven with the app's real wording wherever a helper produces it, so a
    reworded message that stops matching shows up here: the no-speech
    diagnosis names Settings → Audio, a held-back transcript Settings →
    History, a failed save "see the log file". The pitfalls are pinned too —
    another program's "Settings → Keyboard Shortcuts" is no page of this app,
    and "No log file at …" must not reopen the file that just failed to open.
    `App._follow_notification` is borrowed onto a stub so the routing is under
    test, not only the matcher. The tray's half (the click posting the
    message on screen) needs Qt and sits in `_tray_notification_click_is_forwarded`."""
    from listen_to_me.app import App, notification_target, withheld_message
    from listen_to_me.choices import SOURCE_MIC, SOURCE_SYSTEM
    from listen_to_me.diagnostics import no_speech_message

    def page(title):
        return ("page", title)

    cases = [
        (no_speech_message("silent", SOURCE_MIC), page("Audio")),
        (no_speech_message("silent", SOURCE_SYSTEM), page("Audio")),
        (withheld_message(True, done=True), page("History")),
        ("Could not save the settings — see the log file.", ("log", "")),
        ("Could not move the floating icon. See the log file.", ("log", "")),
        (
            "GPU transcription needs the NVIDIA CUDA 12 libraries. Set Device = CPU in "
            "Settings → Engine, or see the tray menu → Help / Troubleshooting.",
            page("Engine"),
        ),
        ("Update available: v1. Open the tray menu → Check for updates.", page("Updates")),
        ("Tick Settings → Keyboard Shortcuts → Mute in Zoom.", None),
        ("No log file at /x/listen-to-me.log — this start could not create one.", None),
        ("Could not open the log file — it is /x. Use “Open config folder”.", None),
        ("Recording cancelled.", None),
        ("", None),
        (None, None),
    ]
    for message, expected in cases:
        assert notification_target(message) == expected, (message, notification_target(message))

    class _Window:
        def __init__(self):
            self.pages: list[str] = []

        def show_page(self, title):
            self.pages.append(title)

    class _App:
        _follow_notification = App._follow_notification
        _extend_take = App._extend_take
        _open_history = App._open_history

        def __init__(self):
            self._settings_window = None
            self._length_offer = None
            self.opened = self.logs = 0

        def _open_settings(self):
            self.opened += 1
            self._settings_window = self._settings_window or _Window()

        def _open_log_file(self):
            self.logs += 1

    app = _App()
    app._follow_notification(withheld_message(True, done=True))
    assert app.opened == 1 and app._settings_window.pages == ["History"]
    app._follow_notification("Could not save the settings — see the log file.")
    assert app.logs == 1 and app.opened == 1
    app._follow_notification("Recording cancelled.")
    assert app.opened == 1 and app.logs == 1 and app._settings_window.pages == ["History"]
    # The "Open history…" entry under both "Recent transcripts" submenus
    # lands on the same page through the same window.
    app._open_history()
    assert app.opened == 2 and app._settings_window.pages == ["History", "History"]


def _hiding_the_icon_says_where_it_comes_back():
    """"Hide floating icon" on the icon's own menu hides it and says where it
    comes back from — the surface the click was made on is the one that went
    away, and the way back used to be nowhere in sight.

    `App._handle` and `App._hide_overlay` are borrowed onto a stub, as
    `_notifications_lead_to_the_place_they_name` borrows its routing. Pinned:
    the message leads to Settings → Overlay when clicked; a second hide (a
    menu left open across a tray toggle) does not flip the icon back on the
    way the tray's toggle would; and a failed save says so instead of
    promising a way back that the next start would not keep."""
    from listen_to_me.app import OVERLAY_HIDDEN_MESSAGE, App, notification_target

    assert notification_target(OVERLAY_HIDDEN_MESSAGE) == ("page", "Overlay")
    assert "Show floating icon" in OVERLAY_HIDDEN_MESSAGE

    class _Cfg(dict):
        saves_ok = True

        def save(self):
            return self.saves_ok

    class _Overlay:
        def __init__(self):
            self.visible: list[bool] = []

        def set_visible(self, visible):
            self.visible.append(visible)

    class _Tray:
        def __init__(self):
            self.states: list[str] = []

        def set_state(self, state):
            self.states.append(state)

    class _App:
        _handle, _hide_overlay = App._handle, App._hide_overlay
        # Both switches hand their result to an open settings window (#489);
        # none is open here — that half is `floating icon switch reaches open
        # settings`.
        _sync_overlay_switch = App._sync_overlay_switch
        _settings_window = None

        def __init__(self):
            self.cfg = _Cfg(overlay={"enabled": True})
            self.overlay, self.tray, self.state = _Overlay(), _Tray(), "idle"
            self.messages: list[tuple[str, bool]] = []

        def notify(self, message, force=False):
            self.messages.append((message, force))

    app = _App()
    app._handle("hide_overlay", None)
    assert app.cfg["overlay"]["enabled"] is False
    assert app.overlay.visible == [False]
    assert app.tray.states == ["idle"], "the tray's Show floating icon tick went stale"
    assert app.messages == [(OVERLAY_HIDDEN_MESSAGE, False)], app.messages
    # Already off: nothing flips back on and nothing is said twice — but an
    # icon still on screen is taken down all the same, the click was on it.
    app._handle("hide_overlay", None)
    assert app.cfg["overlay"]["enabled"] is False
    assert app.overlay.visible == [False, False] and len(app.messages) == 1

    app = _App()
    app.cfg.saves_ok = False
    app._handle("hide_overlay", None)
    assert app.overlay.visible == [False]
    assert app.messages == [("Could not save the settings — see the log file.", True)]


def _assistant_rewrite_keeps_the_original():
    """The words as recognized survive an assistant rewrite (tray → "Copy last
    transcript without the assistant").

    The rewrite is what is inserted and stored; the recognized text is kept in
    memory beside it, with the user's replacement rules applied like the
    rewrite, and only while it differs and the rewrite reached the history. A
    newer take without the assistant drops it, and the copy refuses once the
    newest stored transcript is no longer that rewrite — a cleared history
    leaves nothing to hand out. The tray entry shows only while there is one.
    """
    from listen_to_me import assistant as assistant_module
    from listen_to_me import tray as tray_module
    from listen_to_me.app import App
    from listen_to_me.audio import SAMPLE_RATE
    from listen_to_me.choices import SOURCE_MIC, SOURCE_SYSTEM
    from listen_to_me.config import Config

    class _Transcriber:
        text = ""

        def ensure_loaded(self, notify=None, progress=None):
            pass

        def transcribe(self, audio, notify=None, progress=None):
            return self.text

    class _History:
        def __init__(self):
            self.stored: list[str] = []
            self.broken = False

        def add(self, text):
            if self.broken:
                raise OSError("disk full")
            self.stored.append(text)

        def latest(self):
            return self.stored[-1] if self.stored else None

    class _App:
        _process = App._process
        _copy_original_transcript = App._copy_original_transcript

        def __init__(self, cfg):
            self.cfg = cfg
            self.transcriber = _Transcriber()
            self.history = _History()
            self.assistant_original = None
            self.inserted: list[str] = []
            self.copied: list[str] = []
            self.messages: list[str] = []

        def notify(self, message, force=False):
            self.messages.append(str(message))

        def post(self, kind, payload=None):
            pass

        def progress(self, *args, **kwargs):
            pass

        def _insert_transcript(self, text):
            self.inserted.append(text)

        def _copy_transcript(self, text):
            self.copied.append(text)

        def take(self, text, source=SOURCE_MIC):
            self.transcriber.text = text
            self._process([0.0] * (2 * SAMPLE_RATE), None, source)

    real_refine = assistant_module.refine
    assistant_module.refine = lambda text, acfg: f"Dear team, {text.lower()}"
    try:
        with tempfile.TemporaryDirectory() as tmp:
            cfg = Config(path=Path(tmp) / "config.json")
            cfg["assistant"]["enabled"] = True
            cfg["assistant"]["system_audio"]["enabled"] = True
            cfg["replacements"] = "Kubernetes => K8s"
            app = _App(cfg)
            app.take("Deploy Kubernetes today")
            assert app.inserted == ["Dear team, deploy K8s today"], app.inserted
            assert app.assistant_original == (
                "Dear team, deploy K8s today", "Deploy K8s today"
            ), app.assistant_original
            app._copy_original_transcript()
            assert app.copied == ["Deploy K8s today"], app.copied

            # A system-audio take turned into a summary keeps the transcript.
            app.take("We discussed the budget", source=SOURCE_SYSTEM)
            assert app.assistant_original[1] == "We discussed the budget"

            # A rewrite identical to the transcript leaves nothing to offer.
            assistant_module.refine = lambda text, acfg: text
            app.take("Already clean.")
            assert app.assistant_original is None

            # A newer take without the assistant drops the older original.
            assistant_module.refine = lambda text, acfg: f"Dear team, {text.lower()}"
            app.take("First note")
            assert app.assistant_original is not None
            cfg["assistant"]["enabled"] = False
            app.take("Second note")
            assert app.inserted[-1] == "Second note"
            assert app.assistant_original is None
            # …and it reached the history, so it is the "last transcript".
            assert app.last_transcript_unstored is False

            # Not stored (history off or unwritable): not kept either.
            cfg["assistant"]["enabled"] = True
            cfg["history_enabled"] = False
            app.take("Private words")
            assert app.assistant_original is None
            # BR-03 (#489): the worker is what tells "Copy last transcript"
            # that the newest one is not in the history — for both causes.
            assert app.last_transcript_unstored is True
            cfg["history_enabled"] = True
            app.history.broken = True
            app.last_transcript_unstored = False
            app.take("Private words")
            assert app.assistant_original is None
            assert app.last_transcript_unstored is True
            app.history.broken = False

            # The newest stored transcript is no longer the rewrite (cleared,
            # deleted): refused, and the recognized text is dropped.
            app.take("Third note")
            assert app.assistant_original is not None
            app.history.stored.clear()
            app.copied.clear()
            app._copy_original_transcript()
            assert app.copied == [] and app.assistant_original is None
            assert "not an assistant rewrite" in app.messages[-1], app.messages[-1]

            # The tray entry exists only while there is something to copy.
            _ensure_qapp()
            stub = _StubApp(Path(tmp))
            tray = tray_module.Tray(stub)
            tray.start()
            try:
                entry = tray._act_original
                assert entry in tray._menu.actions()
                tray._menu.aboutToShow.emit()
                assert not entry.isVisible()
                stub.assistant_original = ("Dear team, hello", "hello")
                tray._menu.aboutToShow.emit()
                assert entry.isVisible()
                stub.posts.clear()
                entry.trigger()
                assert stub.posts == [("copy_original",)], stub.posts
            finally:
                tray.stop()
    finally:
        assistant_module.refine = real_refine


def _implausible_take_inserts_nothing():
    """A transcript that cannot have come from its take reaches neither the
    cursor nor the assistant, but stays in the history (#293).

    OpenVINO turned four takes of 0.5 to 2.7 s into 1547 characters of
    "contract-manager, " each — its own prompt in a loop — and pasted them all.
    `App._process` is borrowed onto a stub the way
    `_filler_take_inserts_nothing` does it, so the wiring is under test, not
    only `implausible_reason`: one forced notification that names the
    recognition error, the state machine handed back, and the text kept in the
    history, since a false positive must still leave the user their words —
    or, with the history off, a message that says they are gone.

    What must pass is pinned with it: a normal 70-s German dictation; a prompt
    echo on Parakeet, which reads no prompt and so cannot echo one; and a take
    that already live-typed, which cannot be taken back — refusing the rest
    would leave half of it on screen and the app claiming nothing happened.

    Three refinements from the review of #293: the length rule holds for the
    microphone only (a recording played at 2× legitimately runs past 30
    characters a second — loop and echo still apply to it); an OpenVINO take
    decoded without a prompt (under 3 s) is not checked for an echo of one —
    driven through the real OpenVinoTranscriber on a fake pipeline, since that
    decision is the backend's; and a refused transcript is stored the way the
    normal path stores one, with the replacement rules applied."""
    from types import SimpleNamespace

    from listen_to_me import assistant as assistant_module
    from listen_to_me import transcriber_openvino
    from listen_to_me.app import App
    from listen_to_me.audio import SAMPLE_RATE
    from listen_to_me.choices import SOURCE_MIC, SOURCE_SYSTEM
    from listen_to_me.config import Config

    class _Transcriber:
        def __init__(self, text):
            self.text = text

        def ensure_loaded(self, notify=None, progress=None):
            pass

        def transcribe(self, audio, notify=None, progress=None):
            return self.text

    class _Injector:
        def __init__(self):
            self.typed: list[str] = []

        def clipboard_mode(self):
            return "on_failure"

        def trailing_space(self):
            return ""

        def cursor_text(self, text):
            return text

        def type_plain_blocking(self, text):
            self.typed.append(text)
            return ""

    class _History:
        def __init__(self, broken=False):
            self.broken = broken
            self.stored: list[str] = []

        def add(self, text):
            if self.broken:
                raise OSError("disk full")
            self.stored.append(text)

    class _Live:
        """A LiveTyper that already typed `committed`, as _process reads it."""

        def __init__(self, committed, frames):
            self.committed_text = committed
            self.committed_frames = frames

        def join(self, timeout=None):
            pass

        def is_alive(self):
            return False

        def hand_over(self):
            return ("", True)

    class _App:
        _process = App._process

        def __init__(self, cfg, text, broken_history=False, transcriber=None):
            self.cfg = cfg
            self.transcriber = transcriber or _Transcriber(text)
            self.injector = _Injector()
            self.history = _History(broken_history)
            self.inserted: list[str] = []
            self.no_speech: list = []
            self.posts: list[tuple] = []
            self.messages: list[tuple[str, bool]] = []

        def notify(self, message, force=False):
            self.messages.append((message, force))

        def post(self, kind, payload=None):
            self.posts.append((kind, payload))

        def progress(self, *args, **kwargs):
            pass

        def _insert_transcript(self, text):
            self.inserted.append(text)

        def _notify_no_speech(self, audio, source=SOURCE_MIC, verdict=None):
            self.no_speech.append(source)

        def flashed(self):
            return [payload for kind, payload in self.posts if kind == "flash_text"]

    def _take(cfg, text, seconds, live=None, broken_history=False, source=SOURCE_MIC, **kw):
        app = _App(cfg, text, broken_history, **kw)
        app._process([0.0] * int(seconds * SAMPLE_RATE), live, source)
        return app

    class _Samples(list):
        """The Recorder's array as OpenVinoTranscriber._decode uses it."""

        def __getitem__(self, index):
            part = super().__getitem__(index)
            return _Samples(part) if isinstance(index, slice) else part

        def tolist(self):
            return list(self)

    class _Pipe:
        """A loaded WhisperPipeline that says `text` whatever it hears."""

        def __init__(self, text):
            self.text, self.prompts = text, []

        def get_generation_config(self):
            return SimpleNamespace(max_new_tokens=2**64 - 1, max_length=448, initial_prompt=None)

        def get_tokenizer(self):
            raise RuntimeError("no tokenizer")  # the estimate will do here

        def generate(self, audio, config):
            self.prompts.append(config.initial_prompt)
            return SimpleNamespace(texts=[self.text])

    def _openvino_take(cfg, text, seconds):
        transcriber = transcriber_openvino.OpenVinoTranscriber(cfg)
        pipe = _Pipe(text)
        transcriber._pipe, transcriber._key = pipe, transcriber._current_key()
        transcriber._device = "CPU"
        app = _App(cfg, text, transcriber=transcriber)
        app._process(_Samples([0.0] * int(seconds * SAMPLE_RATE)), None, SOURCE_MIC)
        return app, pipe.prompts

    prompt = "mergen, ci-radar, contract-manager,"
    loop = ("contract-manager, " * 90)[:1547]
    refined: list[str] = []

    def _refine(text, acfg):
        refined.append(text)
        return text

    real_refine = assistant_module.refine
    assistant_module.refine = _refine
    try:
        with tempfile.TemporaryDirectory() as tmp:
            cfg = Config(path=Path(tmp) / "config.json")
            cfg["backend"] = "openvino"
            cfg["initial_prompt"] = prompt
            # On, so "never called" is a fact about the guard.
            cfg["assistant"]["enabled"] = True

            # --- the field case: 1547 characters from 0.5 s -----------------
            looped = _take(cfg, loop, 0.5)
            assert looped.inserted == [] and looped.flashed() == [], looped.inserted
            assert refined == [], "an implausible transcript reached the assistant"
            assert looped.history.stored == [loop], looped.history.stored
            assert len(looped.messages) == 1, looped.messages
            message, forced = looped.messages[0]
            assert forced and "recognition error" in message, looped.messages
            assert "Settings → History" in message, message
            assert looped.posts == [("done", None)], looped.posts
            assert looped.no_speech == [] and looped.injector.typed == []

            # --- a normal dictation passes ---------------------------------
            spoken = _take(cfg, _PLAIN_GERMAN_DICTATION, 70.0)
            assert spoken.inserted == [_PLAIN_GERMAN_DICTATION], spoken.inserted
            assert refined == [_PLAIN_GERMAN_DICTATION] and spoken.messages == []
            assert spoken.history.stored == spoken.inserted
            refined.clear()

            # --- a prompt echo: only a backend that reads the prompt --------
            for backend in ("faster-whisper", "openvino"):
                cfg["backend"] = backend
                echoed = _take(cfg, prompt, 1.4)
                assert echoed.inserted == [], (backend, echoed.inserted)
                assert "it repeats the initial prompt" in echoed.messages[0][0], echoed.messages
            cfg["backend"] = "parakeet"
            dictated = _take(cfg, prompt, 1.4)
            assert dictated.inserted == [prompt] and dictated.messages == [], dictated.messages
            refined.clear()
            cfg["backend"] = "openvino"

            # --- no echo of a prompt OpenVINO never gave -------------------
            # Under 3 s of audio the backend decodes without a prompt, so
            # three of its terms said in its order are just those words.
            terms = "Kubernetes, Docker, Helm."
            cfg["initial_prompt"] = terms
            short, prompts = _openvino_take(cfg, terms, 2.0)
            assert prompts == [None] and short.transcriber.last_prompt == "", prompts
            assert short.inserted == [terms] and short.messages == [], short.messages
            longer, prompts = _openvino_take(cfg, terms, 5.0)
            assert prompts == [terms] and longer.transcriber.last_prompt == terms, prompts
            assert longer.inserted == [], longer.inserted
            assert "it repeats the initial prompt" in longer.messages[0][0], longer.messages
            cfg["initial_prompt"] = prompt
            refined.clear()

            # --- the length rule is the microphone's ------------------------
            fast = _PLAIN_GERMAN_DICTATION  # ~1500 characters from 40 s: 38 a second
            played = _take(cfg, fast, 40.0, source=SOURCE_SYSTEM)
            assert played.inserted == [fast] and played.messages == [], played.messages
            spoken_fast = _take(cfg, fast, 40.0)
            assert spoken_fast.inserted == [], spoken_fast.inserted
            assert f"{len(fast)} characters from 40.0 s" in spoken_fast.messages[0][0]
            looped_played = _take(cfg, loop, 0.5, source=SOURCE_SYSTEM)  # a loop still is one
            assert looped_played.inserted == [], looped_played.inserted
            assert "the same words repeat" in looped_played.messages[0][0]
            refined.clear()

            # --- a refused transcript is stored with the user's rules -------
            cfg["replacements"] = "contract-manager => Contract Manager"
            replaced = _take(cfg, loop, 0.5)
            stored = replaced.history.stored
            assert stored and stored[0].startswith("Contract Manager, Contract Manager"), stored
            assert "contract-manager" not in stored[0], stored[0][:60]
            cfg["replacements"] = ""

            # --- a take that already live-typed is not guarded --------------
            typed = _take(cfg, loop, 1.0, live=_Live("Ich fange an", SAMPLE_RATE // 2))
            assert typed.history.stored == [f"Ich fange an {loop}"], typed.history.stored
            assert typed.injector.typed == [f" {loop}"], typed.injector.typed[:1]
            assert typed.messages == [] and typed.flashed() == [f"Ich fange an {loop}"]

            # --- nowhere to keep it: the message must not point at History --
            for history_on, broken in ((False, False), (True, True)):
                cfg["history_enabled"] = history_on
                lost = _take(cfg, loop, 0.5, broken_history=broken)
                assert lost.history.stored == [] and lost.inserted == [], lost.inserted
                assert len(lost.messages) == 1, lost.messages
                assert "discarded" in lost.messages[0][0], lost.messages
                assert "History" not in lost.messages[0][0], lost.messages
                assert lost.posts == [("done", None)], lost.posts
            assert refined == []
    finally:
        assistant_module.refine = real_refine


def _assistant_failure_is_actionable():
    """A failing assistant interrupts a real dictation, so its notification has
    to say what to do — not print the `requests` transport chain. The app's own
    wording and an HTTP status survive untouched, and every message says the
    transcript was still inserted."""
    from listen_to_me.app import assistant_failure_message
    from listen_to_me.assistant import AssistantError

    try:
        import requests
    except ImportError:  # stripped-down install — nothing to translate
        return

    # The common case by far: the endpoint (a local Ollama) is not running.
    exc = requests.exceptions.ConnectionError(
        "HTTPSConnectionPool(host='localhost', port=11434): Max retries exceeded "
        "with url: /v1/chat/completions (Caused by NewConnectionError(...))"
    )
    message = assistant_failure_message(exc)
    assert "HTTPSConnectionPool" not in message and "NewConnectionError" not in message
    assert "could not be reached" in message
    # The transcript is not lost to this — every wording has to say so.
    assert "raw transcript" in message

    message = assistant_failure_message(requests.exceptions.Timeout())
    assert "did not answer in time" in message and "raw transcript" in message

    # The app's own reason is already written for the user: pass it through.
    message = assistant_failure_message(AssistantError("no model name is set (Settings → Assistant)"))
    assert "no model name is set (Settings → Assistant)" in message
    assert "raw transcript" in message

    # An exception with no message at all still produces a usable sentence
    # rather than "Assistant failed:  Inserting…", and a passed-through reason
    # is punctuated so it does not run into the sentence that follows it.
    message = assistant_failure_message(RuntimeError())
    assert message.count("  ") == 0
    assert "RuntimeError. Inserting" in message
    assert assistant_failure_message(AssistantError("no model name is set")).count("..") == 0


def _missing_microphone_falls_back():
    """A configured microphone that is no longer there costs the device, not
    the dictation: PortAudio indices are positional, so the take falls back to
    the system default — and says so, because a silent swap of the recording
    device is exactly what must not happen."""
    from listen_to_me.choices import resolve_input_device

    devices = [(0, "Built-in Microphone"), (3, "USB Headset")]

    # Present, or the system default anyway: record from it, say nothing.
    assert resolve_input_device(3, devices) == (3, None)
    assert resolve_input_device(0, devices) == (0, None)
    assert resolve_input_device(None, devices) == (None, None)

    # Gone: fall back to the system default with an actionable sentence that
    # names where the microphone is picked again.
    device, note = resolve_input_device(7, devices)
    assert device is None
    assert note and "Settings" in note and "Audio" in note
    assert "system default" in note

    # An enumeration that failed or came back empty cannot tell "gone" from
    # "could not ask" — the configured device is passed through untouched
    # rather than moving a recording off a microphone that works.
    assert resolve_input_device(3, []) == (3, None)

    # `input_device` has a null default, so the config merge stores whatever is
    # in the file, and sounddevice also accepts a device *name*. A value that
    # is not an index is left for PortAudio to resolve instead of being
    # overruled against a list it cannot be compared against.
    assert resolve_input_device("USB Headset", devices) == ("USB Headset", None)
    assert resolve_input_device(True, devices) == (True, None)  # bool is an int subclass

    # The live-enumeration path: a raising list_input_devices is caught and
    # logged, never raised into _start_recording.
    import listen_to_me.audio as audio_mod

    original = audio_mod.list_input_devices
    try:
        audio_mod.list_input_devices = lambda: (_ for _ in ()).throw(RuntimeError("no PortAudio"))
        assert resolve_input_device(3) == (3, None)
    finally:
        audio_mod.list_input_devices = original


def _loopback_device_is_ranked_and_resolved():
    """Which device a system-audio take records from — and the refusal that
    keeps it from recording the room (#191).

    Nothing can ask WASAPI for a loopback stream here (sounddevice 0.5.6
    exposes no loopback option), so the second source records from an ordinary
    PortAudio *input* device that happens to carry the output: "Monitor of …"
    on PipeWire/PulseAudio, "Stereo Mix" or a virtual cable on Windows,
    BlackHole on macOS. Identifying it is name matching, and the ranking is
    data (`LOOPBACK_HINTS`) so an unseen device name is one line instead of a
    branch.

    The contract this pins hardest: **a returned index of None means refuse
    the take**, and it always carries a note. It does NOT mean "the system
    default" the way `choices.resolve_input_device` does — the default input
    *is* a microphone, so falling back to it would record the room while the
    user asked for what the computer plays. That is a wrong result, not a
    degraded one, and nothing about the transcript would give it away. The
    answer is a `LoopbackChoice` for exactly that reason: two of its three
    fields have the shape of `resolve_input_device`'s answer with the opposite
    meaning, so a `device, note = …` unpack has to fail loudly instead of
    silently recording a microphone."""
    from listen_to_me.system_audio import (
        LoopbackChoice,
        loopback_candidates,
        resolve_loopback_device,
        system_audio_help,
    )

    def _profile(index, name):
        # The shape audio.input_device_profiles() returns.
        return {
            "index": index,
            "name": name,
            "hostapi": "ALSA",
            "channels": 2,
            "samplerate": 48000.0,
        }

    mic = _profile(0, "Built-in Microphone")
    stereo_mix = _profile(2, "Stereo Mix (Realtek(R) Audio)")
    monitor = _profile(4, "Monitor of Built-in Audio Analog Stereo")
    hdmi_monitor = _profile(5, "Monitor of HDMI / DisplayPort")
    loopback = _profile(7, "Speakers (Realtek(R) Audio) [Loopback]")

    # A plain microphone scores nothing at all — offering it would be the one
    # device that must never be offered here.
    assert loopback_candidates([mic]) == []
    ranked = loopback_candidates([mic, stereo_mix, monitor])
    assert [c["index"] for c in ranked] == [4, 2], ranked
    assert ranked[0]["hint"] == "monitor of" and ranked[0]["score"] == 90
    assert ranked[1]["hint"] == "stereo mix"
    # "<name> [Loopback]" is the strongest hint there is (a newer PortAudio
    # enumerates every output device again as one) and it trips "loopback" as
    # well, so the weights add up — it outranks Stereo Mix even when it is
    # enumerated after it.
    ranked = loopback_candidates([stereo_mix, loopback])
    assert [c["index"] for c in ranked] == [7, 2], ranked
    assert ranked[0]["score"] == 140 and ranked[0]["hint"] == "[loopback]"
    # The candidate carries its whole profile, which is what the dropdown and
    # the recorder read off it.
    assert ranked[0]["name"] == loopback["name"] and ranked[0]["channels"] == 2
    # Equal scores keep PortAudio's enumeration order, so the auto-pick does
    # not shuffle from call to call.
    assert [c["index"] for c in loopback_candidates([monitor, hdmi_monitor])] == [4, 5]
    assert [c["index"] for c in loopback_candidates([hdmi_monitor, monitor])] == [5, 4]

    profiles = [mic, stereo_mix, monitor]
    answers = []

    def _resolved(configured, devices=profiles):
        choice = resolve_loopback_device(configured, devices)
        assert isinstance(choice, LoopbackChoice), choice
        answers.append(choice)
        return choice

    # A configured index whose device still looks like a loopback capture:
    # that one, and nothing to report.
    kept = _resolved(2)
    assert (kept.index, kept.note, kept.refuse) == (2, None, False), kept
    # Three fields, not two — and that is the whole point of the type. The
    # (index, note) shape belongs to `choices.resolve_input_device`, where a
    # None index means "record from the system default"; here it means
    # "refuse". Copying the wrong sibling has to raise on the first take
    # instead of quietly recording a microphone.
    try:
        device, note = resolve_loopback_device(2, profiles)
    except ValueError:
        pass
    else:
        raise AssertionError("a two-value unpack of LoopbackChoice must not work")

    # Nothing configured: the best candidate, silently — auto-pick is the
    # documented default, not a fallback worth interrupting a take for.
    auto = _resolved(None)
    assert (auto.index, auto.note, auto.refuse) == (4, None, False), auto

    # A configured index that is gone (PortAudio indices are positional, so
    # unplugging one interface re-indexes the rest): the best candidate plus a
    # note naming both and where to pick it again.
    moved = _resolved(9)
    assert (moved.index, moved.refuse) == (4, False), moved
    assert moved.note and "9" in moved.note and "Monitor of" in moved.note
    assert "no longer available" in moved.note and "Settings" in moved.note

    # An index that still EXISTS but no longer scores as a loopback device —
    # the worst outcome this feature has. Accepting it on existence alone
    # recorded the room with nothing reported (ADR-0009 rejects exactly that),
    # so the device found at the index is scored and a name with no hint in it
    # is treated like a missing one.
    reindexed = [_profile(2, "Built-in Microphone"), monitor]
    stale = _resolved(2, reindexed)
    assert (stale.index, stale.refuse) == (4, False), stale
    assert stale.note and "Built-in Microphone" in stale.note, stale.note
    assert "does not look like a loopback device" in stale.note, stale.note
    # …and the note names the device recorded from instead, which is what
    # makes "why is my microphone in this transcript?" answerable.
    assert "Monitor of Built-in Audio" in stale.note, stale.note

    # No candidate at all — the refusal. Never a None index without a note,
    # because the note is the only thing the caller can show instead of
    # recording.
    for configured in (None, 9):
        refused = _resolved(configured, [mic])
        assert refused.index is None, configured
        assert refused.note is not None, "a refused take must carry the reason"
        assert "nothing was recorded" in refused.note, refused.note
        assert system_audio_help() in refused.note  # the part the user has to act on

    # An enumeration that failed or came back empty cannot tell "the device is
    # gone" from "PortAudio could not be asked": the configured index is
    # passed through untouched rather than moved off a device that works.
    blind = _resolved(2, [])
    assert (blind.index, blind.note, blind.refuse) == (2, None, False), blind
    # …while the auto case can only report that nothing was found.
    nothing = _resolved(None, [])
    assert nothing.index is None and nothing.note is not None

    # config.json is untrusted and `device` has a null default, so it carries
    # no type — and a value that is not an index is REFUSED rather than handed
    # to sounddevice. A device *name* buys nothing here (the dropdown only
    # ever writes an index or null, so a non-int is a broken hand-edit), and
    # passing one on has a specific cost: sounddevice validates nothing and
    # `bool` is an int subclass, so `True` resolves to input device 1 — a
    # nonsense config value recording the default microphone.
    for junk in ("Stereo Mix", "Monitor of Built-in Audio", True, 1.5, [4]):
        for devices in (profiles, []):
            junked = _resolved(junk, devices)
            assert junked.index is None, repr(junk)
            assert junked.note and "not a device index" in junked.note, junked.note
            assert repr(junk) in junked.note, junked.note  # so the log names it
            assert "nothing was recorded" in junked.note

    # The flag and the index can never disagree, whichever branch answered:
    # `refuse` is the half a reader cannot misread, the None is what the
    # recorder would act on.
    for answer in answers:
        assert answer.refuse is (answer.index is None), answer
        if answer.refuse:
            assert answer.note is not None, answer


# The four host APIs Windows PortAudio enumerates every endpoint through, in
# its own order, plus the two entries that are not hardware at all. Fixture
# data for the shape the other device fixtures in this file deliberately do not
# have: ONE soundcard, seen four times.
_WINDOWS_HOSTAPIS = [
    {"name": "MME"},
    {"name": "Windows DirectSound"},
    {"name": "Windows WASAPI"},
    {"name": "Windows WDM-KS"},
]

# What one output has to look like after the filter, whichever fixture built it.
_ONE_SPEAKER = "Speakers (Realtek(R) Audio)"

# The names that may never reach the user: MME's and DirectSound's
# pseudo-devices (no hardware behind either) and the same speaker under a
# second host API.
_WINDOWS_PHANTOMS = (
    "Microsoft Sound Mapper",
    "Primary Sound Driver",
    "Realtek HD Audio output",
)


def _windows_devices(twin: bool = True) -> list[dict]:
    """One Realtek soundcard as Windows PortAudio really enumerates it: every
    endpoint once per host API (MME, DirectSound, WASAPI, WDM-KS) plus
    "Microsoft Sound Mapper - Output" and "Primary Sound Driver", which are
    pseudo-devices.

    `twin` adds the "<name> [Loopback]" input WASAPI emits for every render
    endpoint with the PortAudio the release build ships (#194) — i.e. the
    machine on which system audio works perfectly. Without it, the machine of
    the #195 report: outputs, and nothing that can record them.
    """
    def device(name, hostapi, inputs, outputs):
        return {
            "name": name,
            "hostapi": hostapi,
            "max_input_channels": inputs,
            "max_output_channels": outputs,
            "default_samplerate": 48000.0,
        }

    devices = [
        device("Microsoft Sound Mapper - Input", 0, 2, 0),
        device("Microphone (Realtek(R) Audio)", 0, 2, 0),
        device("Microsoft Sound Mapper - Output", 0, 0, 2),
        device(_ONE_SPEAKER, 0, 0, 2),
        device("Primary Sound Capture Driver", 1, 2, 0),
        device("Microphone (Realtek(R) Audio)", 1, 2, 0),
        device("Primary Sound Driver", 1, 0, 2),
        device(_ONE_SPEAKER, 1, 0, 2),
        device(_ONE_SPEAKER, 2, 0, 2),
        device("Microphone (Realtek(R) Audio)", 2, 2, 0),
    ]
    if twin:
        devices.append(device(f"{_ONE_SPEAKER} [Loopback]", 2, 2, 0))
    devices += [
        device("Speakers (Realtek HD Audio output)", 3, 0, 2),
        device("Microphone (Realtek HD Audio Mic input)", 3, 2, 0),
    ]
    return devices


def _fake_sounddevice(devices, hostapis, default_hostapi=0, exports_loopback=True):
    """A stand-in `sounddevice` module answering the three questions the device
    code asks — `query_devices()`, `query_hostapis()`, `default.hostapi` — and
    counting the calls, because "did this enumerate?" is itself a contract here
    (`_recording_path_asks_portaudio_nothing`).

    `_libname` / `_lib` stand in for the loaded binary: `describe()` reads
    `PaWasapi_IsLoopback` off it, and its absence is exactly what separates the
    wheel's PortAudio from ours.
    """
    import types

    fake = types.ModuleType("sounddevice")
    fake.calls = {"query_devices": 0, "query_hostapis": 0}

    def query_devices(device=None, kind=None):
        fake.calls["query_devices"] += 1
        return devices if device is None else devices[device]

    def query_hostapis(index=None):
        fake.calls["query_hostapis"] += 1
        return hostapis if index is None else hostapis[index]

    fake.query_devices = query_devices
    fake.query_hostapis = query_hostapis
    fake.default = types.SimpleNamespace(hostapi=default_hostapi)
    fake.get_portaudio_version = lambda: (190700, "PortAudio V19.7.0-devel, revision unknown")
    fake._libname = "C:\\bundle\\portaudio.dll"
    fake._lib = (
        types.SimpleNamespace(PaWasapi_IsLoopback=object())
        if exports_loopback
        else types.SimpleNamespace()
    )
    return fake


@contextlib.contextmanager
def _as_sounddevice(fake, platform="win32"):
    """Install `fake` as the process's `sounddevice` and pretend to be
    `platform`, restoring both.

    A context manager because every user of it has a finally-block to get
    wrong otherwise, and a leaked fake module would make every later check in
    the run enumerate this fixture. `sys.platform` travels with it: the host
    API pick branches on it (WASAPI only exists on Windows), so a Windows
    machine's device list cannot be checked on the CI runner without it — the
    same reason `_load_faked_system_devices` patches it.
    """
    previous = sys.modules.get("sounddevice")
    saved_platform = sys.platform
    sys.modules["sounddevice"] = fake
    sys.platform = platform
    try:
        yield fake
    finally:
        sys.platform = saved_platform
        if previous is None:
            del sys.modules["sounddevice"]
        else:
            sys.modules["sounddevice"] = previous


def _portaudio_counts_one_entry_per_output():
    """Outputs are counted and named ONCE PER PHYSICAL DEVICE, not once per
    host API that lists them — the filter, and the three consumers that were
    wrong without it.

    PortAudio enumerates every endpoint through every host API, so a
    single-soundcard Windows box reports the same speaker four times (MME,
    DirectSound, WASAPI, WDM-KS) plus two pseudo-devices that are not hardware
    at all. Three things read that list, and each produced a false statement
    from it:

    * the System audio hint put the names into prose — a machine where #194
      works perfectly still read “No loopback device was found for “Microsoft
      Sound Mapper - Output”, “Primary Sound Driver” and “Speakers (Realtek HD
      Audio output)”” (the hint half of this is asserted in
      `_system_audio_hint_names_the_outputs_it_cannot_record`, shape 4);
    * `portaudio.describe()`'s ratio read "1 loopback of 6 outputs" for one
      speaker and its twin;
    * the release gate below fails a build that reports outputs but no
      loopback twin — so a runner whose MME phantom output exists while WASAPI
      enumerates no render endpoint would have failed a *correct* build. That
      is the case nobody can reproduce on this runner, which is why it is
      asserted here against a fixture instead.

    WASAPI is picked on Windows rather than PortAudio's own default host API
    (MME here, as on a real machine): only WASAPI emits the "[Loopback]" twins,
    and counting the twins on one host API and the outputs on another is
    exactly how a ratio lies.
    """
    from listen_to_me import audio, portaudio

    for twin in (True, False):
        devices = _windows_devices(twin)
        fake = _fake_sounddevice(devices, _WINDOWS_HOSTAPIS, default_hostapi=0)
        # What the raw enumeration offers, i.e. what a "simplification" back to
        # every device would name: six outputs for one speaker.
        raw = [d["name"] for d in devices if d["max_output_channels"] > 0]
        assert len(raw) == 6, raw
        with _as_sounddevice(fake, "win32"):
            assert portaudio.preferred_hostapi(fake) == (2, "Windows WASAPI")
            outputs = audio.list_output_devices()
            # One entry, the one the user has, at its WASAPI index.
            assert outputs == [(8, _ONE_SPEAKER)], outputs
            for phantom in _WINDOWS_PHANTOMS:
                assert all(phantom not in name for _idx, name in outputs), (phantom, outputs)
            info = portaudio.describe()
            assert info["hostapi"] == "Windows WASAPI", info
            assert info["output_devices"] == 1, info
            assert info["loopback_devices"] == (1 if twin else 0), info
            assert info["loopback_supported"] is True, info
            # The input list is deliberately NOT filtered: it is what devices
            # are picked from, by stored index, so every host API's copy stays.
            names = [p["name"] for p in audio.input_device_profiles()]
            assert len(names) == (7 if twin else 6), names
            assert names.count("Microphone (Realtek(R) Audio)") == 3, names
            assert [p["hostapi"] for p in audio.input_device_profiles()][:2] == [
                "MME", "MME",
            ]

            # The release gate, counted the same way. With the twin it passes
            # and reports the ratio; without it the machine really has an
            # output and no loopback device, which is what the gate is for.
            if twin:
                note = _portaudio_supports_wasapi_loopback()
                assert "1 loopback input(s) for 1 output(s) on Windows WASAPI" in note, note
            else:
                try:
                    _portaudio_supports_wasapi_loopback()
                except AssertionError as exc:
                    assert "1 output device(s) on Windows WASAPI" in str(exc), exc
                else:
                    raise AssertionError("the gate must fail on outputs without a twin")

    # A runner whose only output is an MME/DirectSound phantom while WASAPI
    # enumerates no render endpoint: nothing to count, so the gate SKIPS its
    # device half instead of failing a correct build. This is the one the
    # reviewer could not run on Windows — it is the whole reason the gate and
    # the hint count on the same host API.
    phantom_only = [
        d
        for d in _windows_devices(twin=False)
        if d["hostapi"] != 2 or d["max_output_channels"] == 0
    ]
    assert any(d["max_output_channels"] > 0 for d in phantom_only)
    fake = _fake_sounddevice(phantom_only, _WINDOWS_HOSTAPIS)
    with _as_sounddevice(fake, "win32"):
        assert audio.list_output_devices() == []
        info = portaudio.describe()
        assert info["output_devices"] == 0 and info["loopback_devices"] == 0, info
        note = _portaudio_supports_wasapi_loopback()
        assert "no output device" in note and "Windows WASAPI" in note, note

    # The wheel's own binary, which exports no `PaWasapi_IsLoopback`: the gate
    # fails on its FIRST half, with the reason a release log can act on. Worth
    # asserting here because that half never runs for real on this runner — off
    # Windows the gate skips itself entirely.
    old_binary = _fake_sounddevice(
        _windows_devices(twin=False), _WINDOWS_HOSTAPIS, exports_loopback=False
    )
    with _as_sounddevice(old_binary, "win32"):
        assert portaudio.describe()["loopback_supported"] is False
        try:
            _portaudio_supports_wasapi_loopback()
        except AssertionError as exc:
            assert "PaWasapi_IsLoopback is not reachable" in str(exc), exc
        else:
            raise AssertionError("the gate must fail when the symbol is missing")

    # Off Windows the default host API is the pick — WASAPI does not exist
    # there, and PortAudio's default is what the platform itself considers the
    # one list of devices.
    linux_hostapis = [{"name": "ALSA"}, {"name": "PulseAudio"}]
    linux_devices = [
        {"name": "HDA Intel PCH", "hostapi": 0, "max_input_channels": 2,
         "max_output_channels": 2, "default_samplerate": 48000.0},
        {"name": "pulse", "hostapi": 1, "max_input_channels": 2,
         "max_output_channels": 2, "default_samplerate": 44100.0},
        {"name": "Monitor of Built-in Audio", "hostapi": 1, "max_input_channels": 2,
         "max_output_channels": 0, "default_samplerate": 44100.0},
    ]
    fake = _fake_sounddevice(linux_devices, linux_hostapis, default_hostapi=1)
    with _as_sounddevice(fake, "linux"):
        assert portaudio.preferred_hostapi(fake) == (1, "PulseAudio")
        assert audio.list_output_devices() == [(1, "pulse")]
        assert portaudio.describe()["hostapi"] == "PulseAudio"

    # And a PortAudio that cannot say: "unknown", never "this machine has no
    # outputs". The hint then names nothing (an omitted sentence beats a false
    # one) and the gate skips its device half.
    blind = _fake_sounddevice(_windows_devices(), _WINDOWS_HOSTAPIS)

    def _raise(*args, **kwargs):
        raise RuntimeError("PortAudio cannot be asked")

    blind.query_hostapis = _raise
    blind.default = None  # `sd.default.hostapi` raises AttributeError
    with _as_sounddevice(blind, "win32"):
        assert portaudio.preferred_hostapi(blind) == (None, "")
        assert audio.list_output_devices() == []
        info = portaudio.describe()
        assert info["hostapi"] is None, info
        assert info["output_devices"] == 0 and info["loopback_devices"] == 0, info
        assert any("host API" in reason for reason in info["errors"]), info
        note = _portaudio_supports_wasapi_loopback()
        assert "no host API" in note, note


def _recording_path_asks_portaudio_nothing():
    """`Recorder.start()` must not enumerate devices — the one-per-process
    PortAudio log line lives on the settings path instead.

    start() runs on the Qt main thread (App._start_recording ← _handle ← the
    100 ms drain timer) at the moment the user has pressed the hotkey and is
    about to speak, and with the default `input_device: null` nothing else on
    that path asks PortAudio anything. `portaudio.log_once()` sat here and cost
    the first take of every session a full `sd.query_devices()` — the very
    stall `settings_ui` defers its own enumeration for.

    Two tripwires, because one is not enough. The fixture's `query_devices`
    raises when called at all, which catches any *unguarded* enumeration put
    back on this path — but a diagnostic swallows its own exceptions by
    contract (`describe()` never raises), so the second one is what catches
    that: nothing may have been logged and `_logged` must still be False, i.e.
    `log_once()` did not run here.

    `input_device_profiles()` is where the line moved, and it hands over the
    lists it already holds — asserted by the call count, because a second
    enumeration inside `describe()` would be exactly the stall this is about,
    one page later.
    """
    import logging
    import types

    from listen_to_me import audio, portaudio

    class _Stream:
        def start(self):
            pass

    tripwire = types.ModuleType("sounddevice")
    tripwire.InputStream = lambda **kwargs: _Stream()
    tripwire.CallbackStop = RuntimeError

    def _never(*args, **kwargs):
        raise AssertionError("the recording path must not enumerate devices")

    tripwire.query_devices = _never
    tripwire.query_hostapis = _never

    records: list[logging.LogRecord] = []

    class _Capture(logging.Handler):
        def emit(self, record):
            records.append(record)

    saved_state = {
        name: getattr(portaudio, name)
        for name in ("_prepared", "_prepare_note", "_prepare_done", "_logged")
    }
    handler = _Capture()
    saved_level = portaudio.log.level
    portaudio.log.addHandler(handler)
    # The line is INFO and the root logger defaults to WARNING, so without this
    # the capture below would be empty whether or not anything was logged.
    portaudio.log.setLevel(logging.INFO)
    try:
        with _as_sounddevice(tripwire, "win32"):
            portaudio._reset_state()
            recorder = audio.Recorder()
            recorder.start(max_seconds=30)
            recorder._stream = None  # the fake stream holds nothing; skip stop()
            recorder._chunks = []
            assert portaudio._logged is False, "start() logged, so it enumerated"
            assert records == [], [r.getMessage() for r in records]

        fake = _fake_sounddevice(_windows_devices(), _WINDOWS_HOSTAPIS)
        with _as_sounddevice(fake, "win32"):
            portaudio._reset_state()
            assert audio.input_device_profiles()
            # Exactly one enumeration for the page AND the log line: the lists
            # are handed to describe() instead of asked for twice.
            assert fake.calls["query_devices"] == 1, fake.calls
            assert portaudio._logged is True
            lines = [r.getMessage() for r in records if r.levelno == logging.INFO]
            assert len(lines) == 1, lines
            # The host API is named, because "1 of 1" and "1 of 6" are the same
            # machine and a release log cannot tell them apart otherwise.
            assert "1 loopback input device(s) of 1 output(s) on Windows WASAPI" in lines[0]
            assert "portaudio.dll" in lines[0], lines[0]
            # One line per process, however often the page is opened.
            assert audio.input_device_profiles()
            assert fake.calls["query_devices"] == 2, fake.calls  # the page, not the log
            assert len([r for r in records if r.levelno == logging.INFO]) == 1
    finally:
        portaudio.log.removeHandler(handler)
        portaudio.log.setLevel(saved_level)
        for name, value in saved_state.items():
            setattr(portaudio, name, value)


def _bundled_portaudio_can_be_switched_off():
    """`system_audio.bundled_portaudio` — the escape hatch for a bundled
    PortAudio that turns out worse than the one in the `sounddevice` wheel.

    Once our DLL is loaded nothing reverts, so a binary that loads but fails
    `Pa_Initialize` breaks ALL audio in the frozen build — microphone dictation
    included — with no recovery until a new release is dispatched, and nothing
    in CI captures audio with it (the release runner has no audio hardware).
    False therefore has to reach `prepare_library_path()` before it touches
    `PATH`, and everything else has to mean "on":

    * no config file (first run), broken JSON, a config path that cannot be
      opened at all, a missing section, a missing key, a value of the wrong
      type — all keep the shipped default, because an unreadable config must
      never cost the app its start (nor a feature the hand-edit was not about);
    * `0` / `1` are honoured, matching `_coerce`, so the answer here is the one
      a normal `Config` load would give.

    The read happens before `_setup_logging()`, before Qt and before
    `--version` answers, so "never raises" is the hard part and the last case
    is `config.json` replaced by a *directory* — the shape of every "someone
    else holds the file" failure. That the flag paths stay import-light is
    `_cli_flags`' job, not this one's.
    """
    import json

    from listen_to_me import portaudio
    from listen_to_me.config import DEFAULTS, bundled_portaudio_enabled, config_dir
    from listen_to_me.settings_ui import SettingsWindow

    # One default, in DEFAULTS — the fallback literal inside the reader is the
    # last resort if the section is ever renamed, not a second opinion.
    assert DEFAULTS["system_audio"]["bundled_portaudio"] is True

    # A Save must not silently revert the hatch. The Settings window offers no
    # control for it on purpose, so the key survives only because the section
    # is MERGED rather than replaced — `_collect()` does not know it exists,
    # and a `target.update(values)` there would delete a user's recovery lever
    # the first time they pressed Save.
    section = {"hotkey": "", "device": None, "bundled_portaudio": False}
    SettingsWindow._merge_section(section, {"hotkey": "<f9>", "device": 3})
    assert section["bundled_portaudio"] is False, section

    saved_env = {name: os.environ.get(name) for name in ("XDG_CONFIG_HOME", "APPDATA")}
    saved_path = os.environ.get("PATH")
    saved_frozen = getattr(sys, "frozen", None)
    saved_meipass = getattr(sys, "_MEIPASS", None)
    saved_state = {
        name: getattr(portaudio, name)
        for name in ("_prepared", "_prepare_note", "_prepare_done", "_logged")
    }
    sentinel = os.path.join(os.sep, "listen-to-me-no-such-dir")
    with tempfile.TemporaryDirectory() as home, tempfile.TemporaryDirectory() as bundle:
        try:
            # Both, so the real config_dir() lands in the temp dir on Windows
            # (APPDATA) as well as on Linux (XDG_CONFIG_HOME) — this check runs
            # in the packaged exe too.
            os.environ["XDG_CONFIG_HOME"] = home
            os.environ["APPDATA"] = home
            path = config_dir() / "config.json"
            path.parent.mkdir(parents=True, exist_ok=True)
            # A bundle that carries the DLL: without the opt-out, PATH changes.
            Path(bundle, portaudio.DLL_NAME).write_bytes(b"")
            sys.frozen = True
            sys._MEIPASS = bundle

            def attempt():
                """What prepare_library_path() does with the config.json that is
                on disk right now."""
                os.environ["PATH"] = sentinel
                portaudio._reset_state()
                return (
                    portaudio.prepare_library_path(),
                    os.environ["PATH"],
                    portaudio._prepare_note,
                    bundled_portaudio_enabled(),
                )

            def prepared(stored):
                """The same, with `stored` written to config.json first — a dict
                as JSON, a string verbatim (a truncated write), None for no
                file at all."""
                if stored is None:
                    if path.exists():
                        path.unlink()
                elif isinstance(stored, str):
                    path.write_text(stored, encoding="utf-8")
                else:
                    path.write_text(json.dumps(stored), encoding="utf-8")
                return attempt()

            # 1 — on: the shipped default, explicit. PATH gets the bundle.
            answer, env, note, flag = prepared({"system_audio": {"bundled_portaudio": True}})
            assert (answer, flag) == (bundle, True), (answer, flag)
            assert env == bundle + os.pathsep + sentinel, env
            assert portaudio.DLL_NAME in note, note

            # 2 — off: PATH untouched, and the note says which key did it, so
            # the one line log_once() prints can be read as an answer.
            answer, env, note, flag = prepared({"system_audio": {"bundled_portaudio": False}})
            assert (answer, env, flag) == (None, sentinel, False), (answer, env, flag)
            assert "bundled_portaudio" in note and "keeps its own PortAudio" in note, note
            # 0/1 mean the same as false/true (the `_coerce` rule), so a
            # hand-edit following a support instruction is not silently ignored.
            assert prepared({"system_audio": {"bundled_portaudio": 0}})[0] is None
            assert prepared({"system_audio": {"bundled_portaudio": 1}})[0] == bundle

            # 3 — everything unreadable is ON: no file, no section, no key,
            # broken JSON, a wrong type.
            for stored in (
                None,
                {},
                {"system_audio": {}},
                {"system_audio": {"hotkey": "<f9>"}},
                {"system_audio": "off"},
                {"system_audio": {"bundled_portaudio": "false"}},
                {"system_audio": {"bundled_portaudio": None}},
                {"system_audio": {"bundled_portaudio": 2}},
                "{ not json at all",
                "",
            ):
                answer, env, note, flag = prepared(stored)
                assert (answer, flag) == (bundle, True), (stored, answer, flag)
                assert env == bundle + os.pathsep + sentinel, (stored, env)

            # 4 — a config path that cannot be read at all must not cost the
            # app its start: the file is a directory here, which is the shape
            # of every "someone else holds it" failure (an AV scanner, an
            # indexer, a half-restored profile).
            path.unlink(missing_ok=True)
            path.mkdir()
            answer, env, note, flag = attempt()
            assert (answer, flag) == (bundle, True), (answer, flag)
            assert env == bundle + os.pathsep + sentinel, env
            path.rmdir()
        finally:
            for name, value in saved_env.items():
                if value is None:
                    os.environ.pop(name, None)
                else:
                    os.environ[name] = value
            for name, value in (("frozen", saved_frozen), ("_MEIPASS", saved_meipass)):
                if value is None:
                    if hasattr(sys, name):
                        delattr(sys, name)
                else:
                    setattr(sys, name, value)
            if saved_path is None:
                os.environ.pop("PATH", None)
            else:
                os.environ["PATH"] = saved_path
            for name, value in saved_state.items():
                setattr(portaudio, name, value)

    assert os.environ.get("PATH") == saved_path, "the check leaked its fake PATH"


def _portaudio_path_prepend():
    """The PATH prepend that decides WHICH PortAudio `sounddevice` loads
    (#194) — the pure half of it, the half no Windows exe is needed for.

    Four cases, because each is a separate promise. A source install must be
    left completely alone. A frozen build that ships no DLL must be left alone
    too — `sounddevice` then loads its own bundled copy and the app behaves
    exactly as it did before the feature existed. A bundle that does carry the
    DLL gets its directory in *front* of PATH, because a stray portaudio.dll
    earlier on the user's PATH would otherwise be the one that answers. And a
    second call must not grow PATH: `app.main()` calls this, and nothing stops
    a future entry point from calling it as well.

    `sys.frozen` / `sys._MEIPASS` and the module's own state are saved and put
    back, not cleared — inside the packaged exe they carry real values that the
    rest of the self-test run reports on (same reason the updater check
    restores PyInstaller's bootloader variables instead of deleting them).
    """
    from listen_to_me import portaudio

    sentinel = os.path.join(os.sep, "listen-to-me-no-such-dir")
    saved_path = os.environ.get("PATH")
    saved_frozen = getattr(sys, "frozen", None)
    saved_meipass = getattr(sys, "_MEIPASS", None)
    saved_state = {
        name: getattr(portaudio, name)
        for name in ("_prepared", "_prepare_note", "_prepare_done", "_logged")
    }

    def restore():
        for name, value in (("frozen", saved_frozen), ("_MEIPASS", saved_meipass)):
            if value is None:
                if hasattr(sys, name):
                    delattr(sys, name)
            else:
                setattr(sys, name, value)
        if saved_path is None:
            os.environ.pop("PATH", None)
        else:
            os.environ["PATH"] = saved_path
        for name, value in saved_state.items():
            setattr(portaudio, name, value)

    # NOTHING in the faked window may import sounddevice — `describe()`
    # especially. sounddevice resolves its DLL once, at import time, from the
    # PATH in force then: importing it while PATH is this fake would pin the
    # wheel's old PortAudio for the whole process and fail the loopback check
    # below on a perfectly good build. So the outcome is read from the module's
    # own note here, and describe() is called only after the restore.
    try:
        # Not frozen: a `pip install -e .` keeps its PATH untouched.
        if hasattr(sys, "frozen"):
            del sys.frozen
        os.environ["PATH"] = sentinel
        portaudio._reset_state()
        assert portaudio.prepare_library_path() is None
        assert os.environ["PATH"] == sentinel
        assert "not a frozen build" in portaudio._prepare_note

        with tempfile.TemporaryDirectory() as tmp:
            # Frozen, but this build shipped no DLL — same promise: nothing
            # changed, and the note says which of the two reasons it was.
            sys.frozen = True
            sys._MEIPASS = tmp
            portaudio._reset_state()
            assert portaudio.prepare_library_path() is None
            assert os.environ["PATH"] == sentinel
            assert portaudio.DLL_NAME in portaudio._prepare_note

            # The DLL is there: its directory goes to the FRONT of PATH. The
            # file stays empty on purpose — it is never loaded, only found by
            # os.path.isfile, and a real DLL in a temp dir would be a loaded
            # binary nobody checked.
            Path(tmp, portaudio.DLL_NAME).write_bytes(b"")
            portaudio._reset_state()
            assert portaudio.prepare_library_path() == tmp
            prepended = os.environ["PATH"]
            assert prepended == tmp + os.pathsep + sentinel, prepended
            assert portaudio._prepared == tmp

            # ...exactly once, however often it is called.
            assert portaudio.prepare_library_path() == tmp
            assert os.environ["PATH"] == prepended, "a second call grew PATH"
    finally:
        restore()

    assert os.environ.get("PATH") == saved_path, "the check leaked its fake PATH"

    # The probe answers with a shape, never an exception: it runs from the
    # recording path and from the settings page, and a diagnostic that throws
    # is worse than none. Without sounddevice every field degrades and the
    # reason is recorded — that is the case the Linux CI job exercises.
    info = portaudio.describe()
    assert {
        "version", "version_number", "library", "loopback_supported",
        "loopback_devices", "output_devices", "bundle_path", "path_note", "errors",
    } <= set(info), info
    assert isinstance(info["loopback_supported"], bool)
    assert isinstance(info["loopback_devices"], int) and isinstance(info["output_devices"], int)
    assert isinstance(info["errors"], list)
    try:
        import sounddevice  # noqa: F401
    except ImportError:
        assert info["version"] is None and info["loopback_supported"] is False, info
        assert info["loopback_devices"] == 0 and info["output_devices"] == 0, info
        assert info["errors"] and "sounddevice" in info["errors"][0], info


def _empty_transcript_names_the_microphone():
    """A take that produced no text says *why*: a microphone that delivered no
    signal (or an unusably quiet one) is a device problem the user can fix,
    and it must not read like a recognition failure. A verdict the classifier
    could not produce falls back to the generic sentence instead of inventing
    a diagnosis."""
    from listen_to_me.diagnostics import _QUIET_PEAK, _SILENT_PEAK, no_speech_message

    generic = no_speech_message("ok")
    assert generic == "No speech detected."
    silent = no_speech_message("silent")
    assert "Settings → Audio" in silent and "muted" in silent
    quiet = no_speech_message("quiet")
    assert "quiet" in quiet.lower() and "Settings → Audio" in quiet
    assert silent != quiet
    for unknown in ("", "unknown", "OK", "Silent"):
        assert no_speech_message(unknown) == generic
    # The thresholds the verdicts rest on: ordered, and both inside full scale.
    assert 0.0 < _SILENT_PEAK < _QUIET_PEAK < 1.0


def _microphone_silence_is_reported_while_recording():
    """A microphone that delivers nothing but digital silence is reported while
    the take is still running, not only once it is over — exactly once per
    take, never for a system-audio take (silent until something plays), never
    for a merely quiet signal (a working microphone before the user speaks),
    and never from too little audio to judge. Borrowed unbound onto a stub
    like `_take_is_warned_about_its_own_cap`; the verdict is stubbed so this
    runs without numpy, which the CI smoke job does not install."""
    import time

    from listen_to_me import app as app_module
    from listen_to_me.app import (
        _SILENT_MIC_CHECK_SECONDS,
        SAMPLE_RATE,
        STATE_PROCESSING,
        STATE_RECORDING,
        App,
        notification_target,
        silent_microphone_message,
    )
    from listen_to_me.choices import SOURCE_MIC, SOURCE_SYSTEM

    message = silent_microphone_message("silent")
    assert message and "still running" in message and "muted" in message, message
    assert str(int(_SILENT_MIC_CHECK_SECONDS)) in message, message
    assert notification_target(message) == ("page", "Audio"), notification_target(message)
    for verdict in ("quiet", "ok", "unknown", "", "Silent"):
        assert silent_microphone_message(verdict) is None, verdict
    assert silent_microphone_message("silent", SOURCE_SYSTEM) is None

    class _Recorder:
        def __init__(self, frames, fail=False):
            self.frames, self.fail, self.reads = frames, fail, 0

        def snapshot(self, max_frames=None, start_frame=None):
            self.reads += 1
            if self.fail:
                raise RuntimeError("stream gone")
            return [0.0] * self.frames

    class _App:
        _check_silent_microphone = App._check_silent_microphone

        def __init__(self, elapsed, *, source=SOURCE_MIC, frames=None, fail=False,
                     state=STATE_RECORDING):
            self.state = state
            self._source = source
            self._silence_checked = False
            self._recording_started = time.monotonic() - elapsed
            if frames is None:
                frames = int(SAMPLE_RATE * elapsed)
            self.recorder = _Recorder(frames, fail)
            self.messages: list[tuple[str, bool]] = []

        def notify(self, message, force=False):
            self.messages.append((message, force))

    due = _SILENT_MIC_CHECK_SECONDS + 0.1
    verdict = ["silent"]
    real_verdict = app_module._clip_verdict
    app_module._clip_verdict = lambda audio: verdict[0]
    try:
        early = _App(_SILENT_MIC_CHECK_SECONDS - 1)
        early._check_silent_microphone()
        assert not early.messages and not early._silence_checked and early.recorder.reads == 0

        dead = _App(due)
        dead._check_silent_microphone()
        assert dead.messages == [(silent_microphone_message("silent"), True)], dead.messages
        # Once per take: latched, and the capture is read exactly once.
        dead._check_silent_microphone()
        assert len(dead.messages) == 1 and dead.recorder.reads == 1

        system = _App(due, source=SOURCE_SYSTEM)
        system._check_silent_microphone()
        assert not system.messages and system._silence_checked and system.recorder.reads == 0

        late_stream = _App(due, frames=SAMPLE_RATE // 2)  # the device was slow to start
        late_stream._check_silent_microphone()
        assert not late_stream.messages and late_stream._silence_checked

        broken = _App(due, fail=True)
        broken._check_silent_microphone()  # must not raise into the poll
        assert not broken.messages and broken._silence_checked

        busy = _App(due, state=STATE_PROCESSING)
        busy._check_silent_microphone()
        assert not busy.messages and busy.recorder.reads == 0

        verdict[0] = "quiet"  # a working microphone before the user speaks
        quiet = _App(due)
        quiet._check_silent_microphone()
        assert not quiet.messages and quiet._silence_checked
    finally:
        app_module._clip_verdict = real_verdict


def _quit_asks_while_a_take_would_be_lost():
    """Quit from the tray or the floating icon asks first while a take is
    recording or transcribing, quits straight away when idle, re-reads the
    state after the question, ignores a second Quit while the question is
    open, and both menus post the asking event — never the bare "quit" the
    updater's restart uses. The box itself is stubbed (`_confirm_quit`): a
    modal question would hang this run."""
    from listen_to_me import tray as tray_module
    from listen_to_me.app import (
        STATE_IDLE,
        STATE_PROCESSING,
        STATE_RECORDING,
        App,
        quit_question,
    )
    from listen_to_me.overlay import Overlay

    assert quit_question(STATE_IDLE) is None
    assert "recording is still running" in (quit_question(STATE_RECORDING) or "")
    processing = quit_question(STATE_PROCESSING) or ""
    assert "being transcribed" in processing and "history" in processing, processing
    # A retry reads a recording kept on disk, which survives the quit.
    assert quit_question(STATE_PROCESSING, retrying=True) is None
    assert quit_question(STATE_RECORDING, retrying=True) is not None

    class _App:
        _request_quit = App._request_quit

        def __init__(self, state, answer=True, finish_while_asking=False,
                     quit_while_asking=False):
            self.state, self.answer = state, answer
            self.finish_while_asking = finish_while_asking
            self.quit_while_asking = quit_while_asking
            self._quitting = self._quit_asking = False
            self.asked: list[str] = []
            self.quits = 0

        def _confirm_quit(self, question):
            self.asked.append(question)
            assert self._quit_asking, "a second Quit must be dropped while asking"
            self._request_quit()  # a second click drained by the nested loop
            if self.finish_while_asking:
                self.state = STATE_IDLE
            if self.quit_while_asking:
                self._quit()  # the updater's restart, drained by the nested loop
            return self.answer

        def _quit(self):
            self.quits += 1
            self._quitting = True

    idle = _App(STATE_IDLE)
    idle._request_quit()
    assert idle.quits == 1 and not idle.asked

    for state in (STATE_RECORDING, STATE_PROCESSING):
        kept = _App(state, answer=False)
        kept._request_quit()
        assert kept.asked == [quit_question(state)] and kept.quits == 0, kept.asked
        assert not kept._quit_asking
        confirmed = _App(state, answer=True)
        confirmed._request_quit()
        assert len(confirmed.asked) == 1 and confirmed.quits == 1

    finished = _App(STATE_RECORDING, answer=True, finish_while_asking=True)
    finished._request_quit()
    assert finished.quits == 1

    updater = _App(STATE_RECORDING, answer=True, quit_while_asking=True)
    updater._request_quit()
    assert updater.quits == 1, "a shutdown that began meanwhile is not run twice"

    retry = _App(STATE_PROCESSING)
    retry.retrying_take = "0123abcd"
    retry._request_quit()
    assert retry.quits == 1 and not retry.asked

    shutting_down = _App(STATE_RECORDING)
    shutting_down._quitting = True
    shutting_down._request_quit()
    assert not shutting_down.asked and shutting_down.quits == 0

    _ensure_qapp()
    with tempfile.TemporaryDirectory() as tmp:
        stub = _StubApp(Path(tmp))
        tray = tray_module.Tray(stub)
        tray.start()
        try:
            quit_action = [a for a in tray._menu.actions() if a.text() == "Quit"]
            assert len(quit_action) == 1, [a.text() for a in tray._menu.actions()]
            stub.posts.clear()
            quit_action[0].trigger()
            assert stub.posts == [("quit_request",)], stub.posts
        finally:
            tray.stop()
        overlay = Overlay(stub)
        try:
            quit_action = [a for a in overlay._menu.actions() if a.text() == "Quit"]
            assert len(quit_action) == 1, [a.text() for a in overlay._menu.actions()]
            stub.posts.clear()
            quit_action[0].trigger()
            assert stub.posts == [("quit_request",)], stub.posts
        finally:
            overlay.destroy()


def _silence_stops_a_toggle_take():
    """Settings → Audio → "Stop after silence": a toggle-mode microphone take
    ends by itself once it has been quiet for the configured seconds after
    speech — never before the first speech, never in hold mode or for system
    audio, counted in real seconds whatever the poll collected, and stopped
    through `_finish_recording` exactly once. `_block_peaks` is stubbed with a
    pure-Python twin so this runs without numpy, which the CI smoke job does
    not install; the numpy half is compared against it where numpy exists."""
    from listen_to_me import app as app_module
    from listen_to_me.app import (
        SAMPLE_RATE,
        STATE_PROCESSING,
        STATE_RECORDING,
        App,
        auto_stop_seconds,
    )
    from listen_to_me.choices import SOURCE_MIC, SOURCE_SYSTEM
    from listen_to_me.config import DEFAULTS
    from listen_to_me.diagnostics import SilenceWatch

    assert DEFAULTS["auto_stop_silence"] == 0  # off unless the user opts in

    def cfg(seconds, mode="toggle"):
        return {"auto_stop_silence": seconds, "hotkey_mode": mode,
                "system_audio": {"hotkey_mode": "toggle"}}

    assert auto_stop_seconds(cfg(0), SOURCE_MIC) == 0
    assert auto_stop_seconds(cfg(3), SOURCE_MIC) == 3
    assert auto_stop_seconds(cfg(3, "hold"), SOURCE_MIC) == 0
    assert auto_stop_seconds(cfg(3), SOURCE_SYSTEM) == 0
    assert auto_stop_seconds(cfg(99), SOURCE_MIC) == 30  # held to the Settings range
    assert auto_stop_seconds(cfg(-5), SOURCE_MIC) == 0
    assert auto_stop_seconds(cfg("soon"), SOURCE_MIC) == 0
    assert app_module._silence_watch(cfg(0), SOURCE_MIC) is None
    assert app_module._silence_watch(cfg(2), SOURCE_MIC).seconds == 2

    loud, quiet = 0.4, 0.01
    watch = SilenceWatch(3)
    assert not watch.feed([(quiet, 0.1)] * 100)  # nothing said yet: never stops
    assert not watch.feed([(loud, 0.1)] + [(quiet, 0.1)] * 29)
    assert watch.feed([(quiet, 0.1)])  # thirty quiet tenths = 3 s
    watch = SilenceWatch(3)
    assert not watch.feed([(loud, 0.1)] + [(quiet, 0.1)] * 20 + [(loud, 0.1)]
                          + [(quiet, 0.1)] * 20)  # speech restarts the count
    watch = SilenceWatch(1)
    # Remainder blocks count for their real length, not as whole blocks.
    assert not watch.feed([(loud, 0.1)] + [(quiet, 0.1), (quiet, 0.006)] * 9)
    assert watch.feed([(quiet, 0.1)])

    block = SAMPLE_RATE // 10

    def pure_peaks(audio):
        return [(max(abs(x) for x in audio[i:i + block]), len(audio[i:i + block]) / SAMPLE_RATE)
                for i in range(0, len(audio), block)]

    try:
        import numpy  # noqa: F401
    except ImportError:
        pass
    else:
        from listen_to_me.diagnostics import block_peaks

        sample = [0.0] * (block + 100)
        sample[5], sample[block + 3] = -0.5, 0.25
        got = block_peaks(sample)
        want = pure_peaks(sample)
        assert len(got) == 2 and all(abs(a - b) < 1e-6 and abs(c - d) < 1e-9
                                     for (a, c), (b, d) in zip(got, want)), got

    class _Recorder:
        def __init__(self, audio, fail=False):
            self.audio, self.fail, self.starts = audio, fail, []

        def snapshot(self, max_frames=None, start_frame=None):
            self.starts.append(start_frame)
            if self.fail:
                raise RuntimeError("stream gone")
            return self.audio[start_frame:]

    class _App:
        _check_silence_auto_stop = App._check_silence_auto_stop

        def __init__(self, audio, seconds=1, state=STATE_RECORDING, fail=False):
            self.state = state
            self.recorder = _Recorder(audio, fail)
            self._silence_watch = SilenceWatch(seconds) if seconds else None
            self._silence_frame = 0
            self.finished = 0

        def _finish_recording(self):
            self.finished += 1
            self.state = STATE_PROCESSING

    speech = [0.3] * block * 5
    silence = [0.002] * block
    real_peaks = app_module._block_peaks
    app_module._block_peaks = pure_peaks
    try:
        take = _App(speech + silence * 5)
        take._check_silence_auto_stop()
        assert take.finished == 0 and take._silence_frame == len(take.recorder.audio)
        take.recorder.audio = take.recorder.audio + silence * 5
        take._check_silence_auto_stop()  # reads only what arrived since
        assert take.recorder.starts == [0, len(speech) + len(silence) * 5], take.recorder.starts
        assert take.finished == 1 and take._silence_watch is None
        take.state = STATE_RECORDING
        take._check_silence_auto_stop()  # once per take
        assert take.finished == 1

        unspoken = _App(silence * 50)
        unspoken._check_silence_auto_stop()
        assert unspoken.finished == 0

        off = _App(speech + silence * 50, seconds=0)
        off._check_silence_auto_stop()
        assert off.finished == 0 and not off.recorder.starts

        busy = _App(speech + silence * 50, state=STATE_PROCESSING)
        busy._check_silence_auto_stop()
        assert busy.finished == 0 and not busy.recorder.starts

        broken = _App([], fail=True)
        broken._check_silence_auto_stop()  # must not raise into the poll
        assert broken.finished == 0

        short_pause = _App(speech + silence * 9)
        short_pause._check_silence_auto_stop()
        assert short_pause.finished == 0, "0.9 s of quiet is not 1 s"
    finally:
        app_module._block_peaks = real_peaks


def _recorder_events_carry_their_take():
    """`auto_stop` / `stream_died` may only stop the take they were posted for:
    both come from PortAudio's callback thread and can wait up to 100 ms in the
    event queue, so one from take A drained after a stop-A/start-B pair inside a
    single poll tick used to stop take B with A's message."""
    from listen_to_me.app import STATE_IDLE, STATE_RECORDING, App

    class _App:
        # Borrowed unbound: a real App needs a tray, a recorder, a transcriber.
        _handle, _owns_take = App._handle, App._owns_take

        def __init__(self, state=STATE_RECORDING):
            self.state, self._recording_id = state, 2
            self.messages: list[str] = []
            self.finished = 0

        def notify(self, message, force=False):
            self.messages.append(message)

        def _finish_recording(self):
            self.finished += 1

    for kind in ("auto_stop", "stream_died"):
        running, stale, idle = _App(), _App(), _App(state=STATE_IDLE)
        running._handle(kind, 2)  # the take that is running
        assert running.finished == 1 and len(running.messages) == 1
        stale._handle(kind, 1)  # a take that already ended
        assert stale.finished == 0 and stale.messages == [], f"{kind} stopped the wrong take"
        idle._handle(kind, 2)
        assert idle.finished == 0, f"{kind} outside a recording must stop nothing"


def _hotkeys_route_to_their_own_source():
    """Two hotkeys, one state machine: a press for one recording source may
    neither stop nor cancel the other one's take (#191).

    The alternative is the worst outcome the two sources have between them. A
    system-audio hotkey pressed during a dictation would end that dictation and
    insert it into whatever window happens to be focused; the microphone hotkey
    would end a recorded meeting the same way. So the press does nothing but say
    why — out loud, because a hotkey that silently does nothing is the one thing
    it must not be.

    `App._handle` is borrowed unbound onto a stub, as
    `_recorder_events_carry_their_take` does it: a real App needs a tray, a
    recorder and a transcriber, while the routing is decided from four
    attributes."""
    import time

    from listen_to_me.app import (
        STATE_IDLE,
        STATE_PROCESSING,
        STATE_RECORDING,
        App,
        event_source,
        hotkey_mode,
        source_label,
    )
    from listen_to_me.choices import SOURCE_MIC, SOURCE_SYSTEM

    # The three module functions the routing rests on. Only the system-audio
    # listener names itself; every other surface posts a payload-free toggle,
    # so a payload that is not a source can never route a take to the wrong
    # device.
    assert event_source(SOURCE_SYSTEM) == SOURCE_SYSTEM
    for payload in (None, SOURCE_MIC, "toggle", 7, True, ""):
        assert event_source(payload) == SOURCE_MIC, repr(payload)
    # …and the wording every message about a take is built from: a system-audio
    # take reporting "the microphone stream ended" sends the user to a device
    # that is working fine.
    assert source_label(SOURCE_MIC) == "microphone"
    assert source_label(SOURCE_SYSTEM) == "system audio"
    for unknown in (None, "", "loopback", 3):
        assert source_label(unknown) == "microphone", repr(unknown)
    modes = {"hotkey_mode": "toggle", "system_audio": {"hotkey_mode": "hold"}}
    assert hotkey_mode(modes, SOURCE_MIC) == "toggle"
    assert hotkey_mode(modes, SOURCE_SYSTEM) == "hold"

    class _App:
        # Borrowed unbound: a real App needs a tray, a recorder, a transcriber.
        _handle, _owns_take = App._handle, App._owns_take
        _processing_elapsed = App._processing_elapsed

        def __init__(self, state=STATE_IDLE, source=SOURCE_MIC):
            self.state, self._recording_id, self._source = state, 2, source
            self._processing_started = time.monotonic()
            self.cfg = {
                "hotkey_mode": "toggle",
                "system_audio": {"hotkey_mode": "toggle"},
            }
            self.started: list[str] = []
            self.finished = self.cancelled = 0
            self.messages: list[str] = []

        def notify(self, message, force=False):
            self.messages.append(message)

        def _start_recording(self, source=SOURCE_MIC):
            self.started.append(source)

        def _finish_recording(self):
            self.finished += 1

        def _cancel_recording(self):
            self.cancelled += 1

    # Idle: every toggle starts its own source, and a payload-free one is the
    # microphone — the event the tray, the floating icon and the Home button
    # have always posted.
    for payload, expected in ((None, SOURCE_MIC), (SOURCE_MIC, SOURCE_MIC),
                              (SOURCE_SYSTEM, SOURCE_SYSTEM)):
        app = _App()
        app._handle("toggle", payload)
        assert app.started == [expected], (payload, app.started)

    for running, pressed in ((SOURCE_MIC, SOURCE_SYSTEM), (SOURCE_SYSTEM, SOURCE_MIC)):
        # The toggle both hotkeys and every menu entry post.
        app = _App(state=STATE_RECORDING, source=running)
        app._handle("toggle", pressed)
        assert app.finished == 0, f"a {pressed} toggle stopped the {running} take"
        assert app.started == [] and app.cancelled == 0
        assert app.messages and source_label(running) in app.messages[0], app.messages
        assert "already running" in app.messages[0]
        # The take's own toggle still ends it.
        app._handle("toggle", running)
        assert app.finished == 1

        # …and the hold-mode press/release pair, which is routed by the mode of
        # the hotkey that fired.
        app = _App(state=STATE_RECORDING, source=running)
        app.cfg["hotkey_mode"] = app.cfg["system_audio"]["hotkey_mode"] = "hold"
        app._handle("hotkey_press", pressed)
        assert app.finished == 0 and app.started == []
        assert app.messages and source_label(running) in app.messages[0]
        app._handle("hotkey_release", pressed)
        assert app.finished == 0, f"the {pressed} release ended the {running} take"
        app._handle("hotkey_release", running)
        assert app.finished == 1, "the take's own release must end it"

    # Each source is routed by ITS OWN mode: reading the microphone's "hold"
    # for a system-audio press would start a take whose release never comes,
    # and it would sit there until the length cap cut it off.
    app = _App()
    app.cfg["hotkey_mode"], app.cfg["system_audio"]["hotkey_mode"] = "hold", "toggle"
    app._handle("hotkey_press", SOURCE_SYSTEM)
    assert app.started == [SOURCE_SYSTEM]
    app.state, app._source = STATE_RECORDING, SOURCE_SYSTEM
    app._handle("hotkey_release", SOURCE_SYSTEM)
    assert app.finished == 0, "a toggle-mode release must not end the take"
    app._handle("hotkey_press", SOURCE_SYSTEM)  # …the next press does
    assert app.finished == 1
    # The other way round in the same config: the microphone is push-to-talk.
    app = _App()
    app.cfg["hotkey_mode"], app.cfg["system_audio"]["hotkey_mode"] = "hold", "toggle"
    app._handle("hotkey_press", None)
    assert app.started == [SOURCE_MIC]
    app.state = STATE_RECORDING
    app._handle("hotkey_release", None)
    assert app.finished == 1

    # A press for either source while the previous take is still being
    # transcribed gets the same feedback: the user is speaking into a dead mic,
    # and silence here loses dictation.
    for payload in (None, SOURCE_SYSTEM):
        app = _App(state=STATE_PROCESSING)
        app._handle("toggle", payload)
        assert app.started == [] and app.finished == 0
        assert app.messages and "transcribing" in app.messages[0], app.messages
        # A long transcription names how long it has taken so far — the press
        # is asking whether the app is still working at all.
        app._processing_started = time.monotonic() - 72
        app._handle("toggle", payload)
        assert "(1:12 so far)" in app.messages[-1], app.messages
    # Cancel is not routed by source: it belongs to whatever is running, and
    # both menus offer exactly one "Cancel recording" entry for both sources.
    app = _App(state=STATE_RECORDING, source=SOURCE_SYSTEM)
    app._handle("cancel", None)
    assert app.cancelled == 1


def _cli_flags():
    """`--help` documents the flags the app really has, and an unrecognized
    argument is answered instead of ignored.

    main() strips its own flags before Qt sees sys.argv, so an unknown one used
    to be swallowed on the way and the tray app came up as if nothing had been
    asked of it — a typo in `--selftest` looked like a hung self-test. Never
    calls main() without arguments: that would start the app."""
    import contextlib
    import io

    from listen_to_me import APP_NAME, __version__
    from listen_to_me.app import main

    def run(args):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = main(args)
        return code, out.getvalue(), err.getvalue()

    from listen_to_me.config import config_dir

    for flag in ("--help", "-h"):
        code, out, _err = run([flag])
        assert code == 0, f"{flag} exited {code}"
        # Every flag the app accepts has to appear, or the help lies by omission.
        for documented in ("--version", "--selftest", "--help"):
            assert documented in out, f"{flag} does not mention {documented}"
        # The resolved config directory, not just the phrase for it: --help is
        # what someone runs when the GUI will not start, i.e. exactly when the
        # tray menu's "Open config folder" is out of reach.
        assert str(config_dir()) in out, f"{flag} does not name the config dir"

    code, out, _err = run(["--version"])
    assert code == 0 and __version__ in out and APP_NAME in out

    for bad in (["--verison"], ["-x"], ["--selftest-", "--version"]):
        code, _out, err = run(bad)
        assert code == 2, f"{bad} exited {code} instead of refusing"
        assert bad[0] in err and "--help" in err

    # The refusal names the flag that was most likely meant, so a typo needs
    # retyping rather than a hunt through --help — and stays quiet when
    # nothing is close, because a wrong guess is worse than none.
    for typo, meant in (
        ("--verison", "--version"),
        ("--selftest-", "--selftest"),
        ("--HELP", "--help"),
        ("--hlep", "--help"),
        ("-V", "--version"),
        ("/?", "--help"),
    ):
        code, _out, err = run([typo])
        assert code == 2, f"{typo} exited {code} instead of refusing"
        assert f"Did you mean {meant}?" in err, f"{typo}: {err!r}"
    for unrelated in ("-x", "C:\\Users\\me\\notes.wav", ""):
        code, _out, err = run([unrelated])
        assert code == 2, f"{unrelated!r} exited {code} instead of refusing"
        assert "Did you mean" not in err, f"{unrelated!r}: {err!r}"


def _copy_button_reports_failure():
    """An in-window "Copy" that could not reach the clipboard says so.

    Success and failure used to be indistinguishable: only the success path
    changed the label, so a failed copy looked exactly like a button that was
    never clicked — for the one action whose entire purpose is that the text
    is now somewhere else. The failure state also has to stay up longer than
    the confirmation, because it has to be read rather than just noticed.

    Real Qt is stubbed out: the point is the decision, and the check has to
    hold on a headless runner without an event loop."""
    from listen_to_me import qtutil

    class _Size:
        def __init__(self, width):
            self._width = width

        def width(self):
            return self._width

    class _Button:
        def __init__(self, description=""):
            self._text = "Copy"
            # Every per-transcript Copy button has an accessible description,
            # and that is where copy_with_feedback reports the outcome to
            # assistive tech — so the double carries one too. Without these
            # two methods the helper raises AttributeError before it decides
            # anything, and the check tests the double instead of the app.
            self._description = description
            self._props: dict = {}
            self.min_width = 0

        def text(self):
            return self._text

        def setText(self, text):
            self._text = text

        def accessibleDescription(self):
            return self._description

        def setAccessibleDescription(self, description):
            self._description = description

        def property(self, name):
            return self._props.get(name)

        def setProperty(self, name, value):
            self._props[name] = value

        def sizeHint(self):
            return _Size(len(self._text))

        def setMinimumWidth(self, width):
            self.min_width = width

    class _Timer:
        def __init__(self):
            self.scheduled: list[tuple[int, object]] = []

        def singleShot(self, msec, callback):
            self.scheduled.append((msec, callback))

    original_copy, original_timer = qtutil.copy_to_clipboard, qtutil.QTimer
    try:
        for succeeded in (True, False):
            timer = _Timer()
            qtutil.QTimer = timer
            qtutil.copy_to_clipboard = lambda _text, ok=succeeded: ok
            base = "Copy the transcript from 14:03"
            button = _Button(base)
            assert qtutil.copy_with_feedback("some transcript", button) is succeeded
            assert button.text() == ("Copied ✓" if succeeded else "Copy failed")
            # An accessible name is read *instead of* the swapped label, so the
            # outcome has to reach the description too — that is the channel
            # assistive tech still hears it on.
            assert button.accessibleDescription() == button.text()
            # Wide enough for the longest label, so the row doesn't reflow.
            assert button.min_width >= len("Copy failed")
            (delay, restore), = timer.scheduled
            restore()
            assert button.text() == "Copy"  # back to the original label
            assert button.accessibleDescription() == base  # and its own description
            if succeeded:
                confirmation_ms = delay
            else:
                assert delay > confirmation_ms, "a failure must stay up longer"
        # Nothing to copy stays a no-op — no label flash promising anything.
        timer = _Timer()
        qtutil.QTimer = timer
        qtutil.copy_to_clipboard = lambda _text: True
        button = _Button()
        assert qtutil.copy_with_feedback("", button) is False
        assert button.text() == "Copy" and not timer.scheduled
    finally:
        qtutil.copy_to_clipboard, qtutil.QTimer = original_copy, original_timer


def _assistant_config_is_checked():
    """An enabled assistant that cannot produce a request is refused before one
    goes out — the settings window asks the same question at Save.

    Without this the misconfiguration only surfaces on the worker thread after
    a dictation, as requests' own "Invalid URL '/chat/completions': No scheme
    supplied" attached to a transcript the user already spoke.

    Three things can be missing, and the third one used to be reported nowhere
    at all: a profile with `"enabled": true` and a blank `system_prompt` was
    reported *disabled* by `profile()`, so the feature the user had switched on
    never ran, the settings window skipped it (it asks `profile()`, which had
    already said disabled) and one log line per process was the only trace."""
    from listen_to_me.assistant import AssistantError, config_problem, refine

    good = {
        "base_url": "http://localhost:11434/v1",
        "model": "llama3.2",
        "system_prompt": "punctuate the dictation",
    }
    assert config_problem(good) is None
    assert config_problem({**good, "base_url": ""})[0] == "base_url"
    assert config_problem({**good, "base_url": "   "})[0] == "base_url"
    assert config_problem({})[0] == "base_url"  # a truncated config section
    # The scheme is what requests trips over — "localhost:11434" is not a URL.
    assert config_problem({**good, "base_url": "localhost:11434/v1"})[0] == "base_url"
    assert config_problem({**good, "base_url": "HTTPS://host/v1"}) is None  # case
    assert config_problem({**good, "model": " "})[0] == "model"

    # The third answer: no prompt at all. A request without one tells the
    # endpoint nothing about what to do with the transcript, and a non-string
    # is refused rather than stringified — refine() puts this value straight
    # into the request body, and "5" is not a prompt anybody wrote.
    for missing in ("", "   ", "\n\t", None, 5, ["a prompt"]):
        assert config_problem({**good, "system_prompt": missing}) == (
            "system_prompt",
            "no system prompt is set",
        ), repr(missing)
    truncated = dict(good)
    truncated.pop("system_prompt")
    assert config_problem(truncated)[0] == "system_prompt"

    # The order the three are checked in, which is the order the user has to
    # fill them in: the shared connection first, then the model, then this
    # profile's prompt. A message naming the last empty field instead of the
    # first would send them to a page that is not the problem yet.
    assert config_problem({"base_url": "", "model": "", "system_prompt": ""})[0] == "base_url"
    assert config_problem({**good, "base_url": "host/v1", "system_prompt": ""})[0] == "base_url"
    assert config_problem({**good, "model": "", "system_prompt": ""})[0] == "model"

    # Every reason is a sentence fragment the UI/notification can embed.
    for broken in (
        {**good, "base_url": ""},
        {**good, "model": ""},
        {**good, "system_prompt": ""},
    ):
        reason = config_problem(broken)[1]
        assert reason and reason[0].islower() and not reason.endswith(".")

    # refine() must not reach requests with a broken config — for any of the
    # three, because each one of them fails after the user already spoke.
    for broken, named in (
        ({**good, "base_url": ""}, "base URL"),
        ({**good, "model": ""}, "model name"),
        ({**good, "system_prompt": ""}, "system prompt"),
    ):
        try:
            refine("hello", broken)
        except AssistantError as exc:
            assert named in str(exc), (named, str(exc))
        else:
            raise AssertionError(f"refine accepted an assistant config with no {named}")


def _assistant_profiles_follow_the_source():
    """One connection, two profiles: the microphone's and the second recording
    source's (#191).

    A dictation wants punctuation, a recorded meeting wants minutes — but both
    talk to the same endpoint with the same key, so `base_url`, `api_key`,
    `temperature` and `timeout` stay shared and only the switch, the model and
    the prompt are per source. The top-level `enabled`/`system_prompt`/`model`
    ARE the microphone profile, deliberately not renamed, so no existing
    config.json needs a migration.

    The load-bearing case is a system_audio section that is missing or is not a
    dict (a config written before #191, or a hand-edit): it must report the
    profile DISABLED with an empty prompt, never borrow the microphone's —
    post-processing a recorded meeting with the dictation prompt ("remove
    filler words, do not summarize") is a confidently wrong result, while a
    feature nobody configured staying off is the right one.

    What an *enabled* profile with a blank prompt does is the opposite rule,
    and it lives in `config_problem` now: `profile()` only types the prompt, it
    does not judge it, so the profile stays ON with an empty prompt and the
    problem reaches the user. Answering "disabled" here left a feature the
    user had switched on doing nothing at all, with one log line per process as
    the only trace — and it silenced the settings window too, which asks
    `profile()` before it asks `config_problem`."""
    from listen_to_me.assistant import config_problem, profile
    from listen_to_me.choices import SOURCE_MIC, SOURCE_SYSTEM

    acfg = {
        "enabled": True,
        "base_url": "http://localhost:11434/v1",
        "api_key": "secret",
        "model": "llama3.2",
        "system_prompt": "punctuate the dictation",
        "temperature": 0.2,
        "timeout": 90,
        "system_audio": {
            "enabled": True,
            "model": "qwen2.5:14b",
            "system_prompt": "write the minutes",
        },
    }
    mic, system = profile(acfg, SOURCE_MIC), profile(acfg, SOURCE_SYSTEM)
    assert mic["system_prompt"] == "punctuate the dictation" and mic["model"] == "llama3.2"
    assert system["system_prompt"] == "write the minutes" and system["model"] == "qwen2.5:14b"
    # Flat, so each profile goes straight into config_problem()/refine() — and
    # the connection is the same one for both.
    for resolved in (mic, system):
        assert resolved["base_url"] == acfg["base_url"] and resolved["api_key"] == "secret"
        assert resolved["temperature"] == 0.2 and resolved["timeout"] == 90
        assert resolved["enabled"] is True
        assert config_problem(resolved) is None
    # An empty (or unusable) per-profile model means "the shared one": one
    # endpoint usually serves one model, so this is the documented default.
    for blank in ("", "   ", None, 7):
        borrowed = profile({**acfg, "system_audio": {**acfg["system_audio"], "model": blank}},
                           SOURCE_SYSTEM)
        assert borrowed["model"] == "llama3.2", repr(blank)
    # Each switch is its own — turning the dictation profile off must not take
    # the meeting profile with it, and vice versa.
    assert profile({**acfg, "enabled": False}, SOURCE_SYSTEM)["enabled"] is True
    assert profile({**acfg, "enabled": False}, SOURCE_MIC)["enabled"] is False
    off = {**acfg["system_audio"], "enabled": False}
    assert profile({**acfg, "system_audio": off}, SOURCE_MIC)["enabled"] is True
    assert profile({**acfg, "system_audio": off}, SOURCE_SYSTEM)["enabled"] is False
    # A missing or scalar section: disabled, with no prompt to send. This rule
    # did NOT move — it is what keeps a recorded meeting from being
    # post-processed with the dictation prompt.
    for broken in (None, "nonsense", [1], 0, {}):
        stored = dict(acfg)
        if broken is None:
            stored.pop("system_audio")
        else:
            stored["system_audio"] = broken
        resolved = profile(stored, SOURCE_SYSTEM)
        assert resolved["enabled"] is False, repr(broken)
        assert resolved["system_prompt"] == "", (broken, resolved["system_prompt"])
        assert resolved["system_prompt"] != acfg["system_prompt"]
        # The shared connection still resolves — only the profile is off.
        assert resolved["base_url"] == acfg["base_url"]
    # An enabled profile with no prompt text stays ENABLED — the prompt is
    # only TYPED here, never judged, and config_problem is what reports it in
    # the one place that reaches the user.
    for empty_prompt in ("", "   ", None, 5):
        section = {**acfg["system_audio"], "system_prompt": empty_prompt}
        resolved = profile({**acfg, "system_audio": section}, SOURCE_SYSTEM)
        assert resolved["enabled"] is True, repr(empty_prompt)
        # A str by the time it leaves profile(), because refine() puts this
        # value straight into the request body — and a non-string is emptied
        # rather than stringified ("5" is not a prompt anybody wrote), while a
        # string is passed through untouched instead of being repaired.
        assert isinstance(resolved["system_prompt"], str), repr(empty_prompt)
        assert not resolved["system_prompt"].strip(), repr(empty_prompt)
        if not isinstance(empty_prompt, str):
            assert resolved["system_prompt"] == "", repr(empty_prompt)
        assert config_problem(resolved) == ("system_prompt", "no system prompt is set")
        # Still never the other source's prompt: an unusable value is emptied,
        # not borrowed.
        assert resolved["system_prompt"] != acfg["system_prompt"]
    # The same for the microphone profile, whose keys are the top level.
    for empty_prompt in ("", "  ", None, 5):
        resolved = profile({**acfg, "system_prompt": empty_prompt}, SOURCE_MIC)
        assert resolved["enabled"] is True, repr(empty_prompt)
        assert isinstance(resolved["system_prompt"], str), repr(empty_prompt)
        assert not resolved["system_prompt"].strip(), repr(empty_prompt)
        assert config_problem(resolved)[0] == "system_prompt"
    # "enabled" is read like a bool default in config._coerce, not by
    # truthiness: a stored "false" must not be able to switch it ON.
    for truthy in ("false", "yes", 2, [1]):
        section = {**acfg["system_audio"], "enabled": truthy}
        assert profile({**acfg, "system_audio": section}, SOURCE_SYSTEM)["enabled"] is False
    # The source travels through the event queue as a payload, so anything
    # unrecognized has to read as the microphone rather than as no profile.
    for unknown in ("nonsense", None, ""):
        assert profile(acfg, unknown)["system_prompt"] == "punctuate the dictation"
    # A truncated section only costs what it does not carry.
    assert profile({"system_prompt": "x", "enabled": True}, SOURCE_MIC)["model"] == ""


def _recorder_start_failure_resets():
    """A stream that opens but fails to start must leave the recorder idle.
    self._stream used to be assigned before start(), so `active` stayed True
    forever and every later recording raised "recording already active" — the
    hotkey was dead until the app restarted."""
    import sys as _sys
    import types

    from listen_to_me.audio import Recorder

    class _Stream:
        def __init__(self, **_kwargs):
            self.closed = False

        def start(self):
            raise OSError("device disappeared")

        def close(self):
            self.closed = True

    opened: list = []

    def _input_stream(**kwargs):
        stream = _Stream(**kwargs)
        opened.append(stream)
        return stream

    fake = types.ModuleType("sounddevice")
    fake.InputStream = _input_stream
    fake.CallbackStop = RuntimeError
    previous = _sys.modules.get("sounddevice")
    _sys.modules["sounddevice"] = fake
    try:
        recorder = Recorder()
        for _ in range(2):
            try:
                recorder.start()
            except OSError:
                pass
            else:
                raise AssertionError("expected the failing start() to raise")
            assert not recorder.active, "a failed start must not leave the recorder active"
        assert len(opened) == 2 and all(s.closed for s in opened)
    finally:
        if previous is None:
            del _sys.modules["sounddevice"]
        else:
            _sys.modules["sounddevice"] = previous


def _recorder_falls_back_to_the_native_format():
    """A device that refuses 16 kHz mono is reopened in its own format and
    converted in the callback — needs numpy, so the full run only.

    A loopback input is usually locked to the output's format (48 kHz stereo)
    and PortAudio does not resample, so an invalid sample rate is not a broken
    device here. What must land in the buffer is 16 kHz mono whatever the
    device did, because everything downstream counts in those frames.

    `sounddevice` is stood in for, exactly as in
    `_recorder_start_failure_resets`: the stand-in refuses 16 kHz mono for the
    loopback device, reports 48 kHz / 2 channels as its native format and
    hands the callback back, so the check can feed it a stereo block. The
    WASAPI hint is stood in for too — `_wasapi_auto_convert` returns None off
    Windows, so on this runner it could not tell the `os_convert` paths apart
    otherwise, and the microphone's unchanged `extra_settings=None` is exactly
    what has to be pinned."""
    import sys as _sys
    import types

    import numpy as np

    from listen_to_me import audio as audio_mod
    from listen_to_me.audio import SAMPLE_RATE, Recorder

    attempts: list[dict] = []
    closed: list[bool] = []

    class _PortAudioError(Exception):
        pass

    class _Stream:
        def __init__(self, kwargs):
            self.kwargs = kwargs
            self.running = False

        def start(self):
            self.running = True

        def stop(self):
            self.running = False

        def close(self):
            closed.append(True)

    def _input_stream(**kwargs):
        attempts.append(kwargs)
        # Device 4 is the loopback input: locked to its own format.
        if kwargs.get("device") == 4 and kwargs.get("samplerate") == SAMPLE_RATE:
            raise _PortAudioError("Invalid sample rate")
        return _Stream(kwargs)

    fake = types.ModuleType("sounddevice")
    fake.InputStream = _input_stream
    fake.CallbackStop = RuntimeError
    fake.PortAudioError = _PortAudioError
    fake.query_devices = lambda device=None, kind=None: {
        "name": "Monitor of Built-in Audio",
        "default_samplerate": 48000.0,
        "max_input_channels": 2,
    }
    sentinel = object()
    previous = _sys.modules.get("sounddevice")
    real_wasapi = audio_mod._wasapi_auto_convert
    _sys.modules["sounddevice"] = fake
    audio_mod._wasapi_auto_convert = lambda sd, device: sentinel
    try:
        recorder = Recorder()
        recorder.start(device=4, max_seconds=60, os_convert=True)
        assert len(attempts) == 2, attempts
        # 16 kHz mono first — what Whisper wants and what the OS converter
        # often delivers outright, so the plain attempt is never skipped.
        assert attempts[0]["samplerate"] == SAMPLE_RATE and attempts[0]["channels"] == 1
        assert attempts[0]["extra_settings"] is sentinel  # the os_convert hint rides along
        # …then the device's own format, at most two channels (they are
        # averaged into mono immediately, so more would only cost bandwidth).
        assert attempts[1]["samplerate"] == 48000 and attempts[1]["channels"] == 2
        assert "extra_settings" not in attempts[1]
        assert recorder.stream_format == (48000, 2)
        assert recorder.resampling is True
        assert recorder.active is True

        # What the callback stores: 16 kHz mono, converted from a stereo block.
        callback = attempts[1]["callback"]
        frames = 4800  # 100 ms at 48 kHz
        t = np.arange(frames, dtype="float64") / 48000.0
        channel = (0.3 * np.sin(2 * np.pi * 440.0 * t)).astype("float32")
        callback(np.stack([channel, channel], axis=1), frames, None, 0)
        audio = recorder.stop()
        assert audio.ndim == 1 and audio.dtype == np.dtype("float32")
        assert abs(len(audio) - frames // 3) <= 32, len(audio)  # + the flushed filter tail
        assert 0.2 < float(np.sqrt(np.mean(np.square(audio)))) < 0.3
        assert recorder.active is False and closed

        # The microphone path is what it always was: one attempt, 16 kHz mono,
        # `extra_settings=None` (what sounddevice fills in itself) and no
        # resampler in the callback.
        attempts.clear()
        recorder = Recorder()
        recorder.start(device=None, max_seconds=60)
        assert len(attempts) == 1, attempts
        assert attempts[0]["samplerate"] == SAMPLE_RATE and attempts[0]["channels"] == 1
        assert attempts[0]["extra_settings"] is None
        assert recorder.stream_format == (SAMPLE_RATE, 1)
        assert recorder.resampling is False
        block = np.zeros((1600, 1), dtype="float32")
        attempts[0]["callback"](block, len(block), None, 0)
        audio = recorder.stop()
        assert len(audio) == 1600 and audio.ndim == 1
    finally:
        audio_mod._wasapi_auto_convert = real_wasapi
        if previous is None:
            del _sys.modules["sounddevice"]
        else:
            _sys.modules["sounddevice"] = previous


def _injector_paste_falls_back_to_typing():
    """A clipboard failure must not lose an already-transcribed text: paste mode
    falls back to simulated typing instead of propagating (which surfaced as a
    misleading "Transcription failed" notification)."""
    from listen_to_me.injector import Injector

    typed: list[str] = []

    class _Injector(Injector):
        def _paste(self, text, keep=False):
            raise RuntimeError("clipboard is unavailable")

        def _type(self, text, suffix=""):
            typed.append(text)

    injector = _Injector(
        {
            "injection_mode": "paste",
            "restore_clipboard": True,
            "clipboard_copy": "off",
            "append_space": False,
            "drop_final_period": False,
        }
    )
    injector.insert("recovered text")
    assert typed == ["recovered text"]
    injector.insert("")  # empty stays a no-op
    assert typed == ["recovered text"]


def _injector_clipboard_policy():
    """The clipboard option holds for every insertion path — and never fights
    the "restore previous clipboard" setting.

    "always" is what a user picks to be safe, so it must also work in typing
    mode (which never touches the clipboard on its own) and must suppress the
    restore in paste mode — putting the old content back would wipe the very
    transcript that mode promises to keep. "off" must stay off: an unwanted
    copy leaks dictated text into the clipboard of a shared machine. An
    unknown value from a hand-edited config falls back to the default safety
    net, not to "off".
    """
    from listen_to_me.injector import Injector

    copied: list[str] = []
    pastes: list[bool] = []

    class _Injector(Injector):
        def _type(self, text, suffix=""):
            pass

        def _paste(self, text, keep=False):
            pastes.append(keep)
            return keep  # a kept paste leaves the transcript on the clipboard

        def copy_to_clipboard(self, text):
            copied.append(text)
            return True

    def _cfg(clipboard_copy, injection_mode="type"):
        return {
            "injection_mode": injection_mode,
            "restore_clipboard": True,
            "clipboard_copy": clipboard_copy,
            "append_space": False,
            "drop_final_period": False,
        }

    assert _Injector(_cfg("always")).insert("hello") is True
    assert copied == ["hello"], "typing mode must still put the transcript on the clipboard"
    copied.clear()
    for mode in ("on_failure", "off", "hand-edited nonsense"):
        assert _Injector(_cfg(mode)).insert("hello") is False
        assert copied == [], f"{mode} must not copy after a successful insertion"

    # Paste mode: only "always" suppresses the restore, and it does not copy a
    # second time on top of the paste that already left the text there.
    assert _Injector(_cfg("always", "paste")).insert("hello") is True
    assert pastes == [True] and copied == []
    pastes.clear()
    assert _Injector(_cfg("on_failure", "paste")).insert("hello") is False
    assert pastes == [False] and copied == []

    assert _Injector(_cfg("hand-edited nonsense")).clipboard_mode() == "on_failure"
    assert _Injector(_cfg("off")).clipboard_mode() == "off"

    # The write is read back, because "could not insert it — press Ctrl+V" must
    # not point at a clipboard that took nothing: the user would paste whatever
    # was there before and never notice the transcript is gone. Windows hands
    # the text back with \r\n line endings, which is the same text.
    class _FakeClipboard:
        def __init__(self):
            self.stored = "something else"
            self.accepts = True

        def copy(self, text):
            if self.accepts:
                self.stored = text.replace("\n", "\r\n")

        def paste(self):
            return self.stored

    fake = _FakeClipboard()
    injector = Injector(_cfg("always"))
    previous = sys.modules.get("pyperclip")
    sys.modules["pyperclip"] = fake
    try:
        assert injector.copy_to_clipboard("line one\nline two") is True
        fake.accepts = False  # the write silently did nothing
        assert injector.copy_to_clipboard("lost text") is False
        assert injector.copy_to_clipboard("") is False
    finally:
        if previous is None:
            del sys.modules["pyperclip"]
        else:
            sys.modules["pyperclip"] = previous


def _append_space_spaces_consecutive_takes():
    """`append_space` puts one space after what reaches the cursor — and only
    there.

    Dictating sentence by sentence into one field glued every take to the end
    of the one before ("…the report.Next sentence"). With the option on, the
    paste carries the space, simulated typing keeps it although sanitizing
    strips trailing whitespace, and live typing ends with it even when the
    whole text already went out during the take. The clipboard copy and the
    history keep the transcript exactly as it was recognised, and anything but
    a real True — the default is off — adds nothing.
    """
    import types

    from listen_to_me.app import App
    from listen_to_me.audio import SAMPLE_RATE
    from listen_to_me.choices import SOURCE_MIC
    from listen_to_me.config import DEFAULTS, Config
    from listen_to_me.injector import Injector

    assert DEFAULTS["append_space"] is False, "a space nobody asked for is the worse default"

    pasted: list[str] = []
    typed: list[tuple[str, str]] = []
    copied: list[str] = []

    class _Injector(Injector):
        def _paste(self, text, keep=False):
            pasted.append(text)
            return keep

        def _type(self, text, suffix=""):
            typed.append((text, suffix))

        def copy_to_clipboard(self, text):
            copied.append(text)
            return True

    def _cfg(append_space, injection_mode="paste", clipboard_copy="on_failure"):
        return {
            "injection_mode": injection_mode,
            "restore_clipboard": True,
            "clipboard_copy": clipboard_copy,
            "append_space": append_space,
            "drop_final_period": False,
        }

    _Injector(_cfg(True)).insert("First take.")
    assert pasted == ["First take. "], pasted
    _Injector(_cfg(True, "type", "always")).insert("First take.")
    assert typed == [("First take.", " ")], typed
    assert copied == ["First take."], "the clipboard copy must stay the plain transcript"
    pasted.clear()
    typed.clear()
    for value in (False, "yes", 1, None):
        _Injector(_cfg(value)).insert("First take.")
        _Injector(_cfg(value, "type")).insert("First take.")
    assert pasted == ["First take."] * 4, pasted
    assert typed == [("First take.", "")] * 4, typed

    # The real typing path: the space survives sanitizing, newlines do not.
    keys: list[str] = []

    class _Controller:
        def type(self, text):
            keys.append(text)

    keyboard = types.ModuleType("pynput.keyboard")
    keyboard.Controller = _Controller
    pynput = types.ModuleType("pynput")
    pynput.keyboard = keyboard
    saved = {name: sys.modules.get(name) for name in ("pynput", "pynput.keyboard")}
    sys.modules.update({"pynput": pynput, "pynput.keyboard": keyboard})
    try:
        Injector(_cfg(True, "type"))._type("two\nlines  ", " ")
        assert keys == ["two lines "], keys
        keys.clear()
        # type_plain (live typing) splits on spaces and must not drop the last.
        assert Injector(_cfg(True)).type_plain(" rest ") == ""
        assert "".join(keys) == " rest ", keys
    finally:
        for name, module in saved.items():
            if module is None:
                sys.modules.pop(name, None)
            else:
                sys.modules[name] = module

    # Live typing: the final flush ends with the space, and a take whose words
    # all went out while recording still gets it.
    class _LiveInjector:
        def __init__(self, space):
            self.space = space
            self.typed: list[str] = []

        def clipboard_mode(self):
            return "on_failure"

        def trailing_space(self):
            return self.space

        def cursor_text(self, text):
            return text

        def type_plain_blocking(self, text):
            self.typed.append(text)
            return ""

    class _Transcriber:
        def __init__(self, text):
            self.text = text

        def ensure_loaded(self, notify=None, progress=None):
            pass

        def transcribe(self, audio, notify=None, progress=None):
            return self.text

    class _History:
        def __init__(self):
            self.stored: list[str] = []

        def add(self, text):
            self.stored.append(text)

    class _Live:
        committed_text = "Already typed"
        committed_frames = 0

        def join(self, timeout=None):
            pass

        def is_alive(self):
            return False

        def hand_over(self):
            return ("", True)

    class _App:
        _process = App._process

        def __init__(self, cfg, text, space):
            self.cfg = cfg
            self.transcriber = _Transcriber(text)
            self.injector = _LiveInjector(space)
            self.history = _History()
            self.messages: list[str] = []

        def notify(self, message, force=False):
            self.messages.append(message)

        def post(self, kind, payload=None):
            pass

        def progress(self, *args, **kwargs):
            pass

    audio = [0.0] * SAMPLE_RATE
    with tempfile.TemporaryDirectory() as tmp:
        cfg = Config(path=Path(tmp) / "config.json")
        cfg["assistant"]["enabled"] = False
        take = _App(cfg, "and the rest.", " ")
        take._process(audio, _Live(), SOURCE_MIC)
        assert take.injector.typed == [" and the rest. "], take.injector.typed
        assert take.history.stored == ["Already typed and the rest."], take.history.stored
        done = _App(cfg, "", " ")
        done._process(audio, _Live(), SOURCE_MIC)
        assert done.injector.typed == [" "], done.injector.typed
        assert done.messages == [], done.messages
        off = _App(cfg, "", "")
        off._process(audio, _Live(), SOURCE_MIC)
        assert off.injector.typed == [], off.injector.typed


def _drop_final_period_reaches_only_the_cursor():
    """`drop_final_period` takes the one period a transcript ends with off
    what reaches the cursor — and nothing else.

    Whisper closes every transcript as a sentence; typed into a chat box or a
    search field that period is one more key to delete. With the option on,
    paste and simulated typing both lose it, an ellipsis / "?" / "!" stay, a
    text that would be left empty is kept, and live typing's final flush
    drops it from the remainder it types. The history and the clipboard copy
    keep the transcript exactly as recognised, and anything but a real True —
    the default is off — changes nothing.
    """
    from listen_to_me.app import App
    from listen_to_me.audio import SAMPLE_RATE
    from listen_to_me.choices import SOURCE_MIC
    from listen_to_me.config import DEFAULTS, Config
    from listen_to_me.injector import Injector, drop_final_period

    assert DEFAULTS["drop_final_period"] is False, "a changed transcript is the worse default"
    cases = {
        "See you at noon.": "See you at noon",
        "Two sentences. Like this.": "Two sentences. Like this",
        "Wait...": "Wait...",
        "Wait…": "Wait…",
        "Really?": "Really?",
        "Stop!": "Stop!",
        "No period": "No period",
        ".": ".",
        " . ": " . ",
        "Trailing.  ": "Trailing  ",
        "": "",
    }
    for text, expected in cases.items():
        assert drop_final_period(text) == expected, (text, drop_final_period(text))

    pasted: list[str] = []
    typed: list[tuple[str, str]] = []
    copied: list[str] = []

    class _Injector(Injector):
        def _paste(self, text, keep=False):
            pasted.append(text)
            return keep

        def _type(self, text, suffix=""):
            typed.append((text, suffix))

        def copy_to_clipboard(self, text):
            copied.append(text)
            return True

    def _cfg(drop, injection_mode="paste", clipboard_copy="on_failure", space=False):
        return {
            "injection_mode": injection_mode,
            "restore_clipboard": True,
            "clipboard_copy": clipboard_copy,
            "append_space": space,
            "drop_final_period": drop,
        }

    _Injector(_cfg(True)).insert("See you at noon.")
    _Injector(_cfg(True, space=True)).insert("See you at noon.")
    assert pasted == ["See you at noon", "See you at noon "], pasted
    _Injector(_cfg(True, "type", "always")).insert("See you at noon.")
    assert typed == [("See you at noon", "")], typed
    assert copied == ["See you at noon."], "the clipboard copy must keep the period"
    pasted.clear()
    typed.clear()
    for value in (False, "yes", 1, None):
        _Injector(_cfg(value)).insert("See you at noon.")
        _Injector(_cfg(value, "type")).insert("See you at noon.")
    assert pasted == ["See you at noon."] * 4, pasted
    assert typed == [("See you at noon.", "")] * 4, typed

    # Live typing: the final flush is where the transcript's end goes out.
    class _LiveInjector:
        def __init__(self, cfg):
            self.cfg = cfg
            self.typed: list[str] = []

        cursor_text = Injector.cursor_text

        def clipboard_mode(self):
            return "on_failure"

        def trailing_space(self):
            return ""

        def type_plain_blocking(self, text):
            self.typed.append(text)
            return ""

    class _Transcriber:
        def ensure_loaded(self, notify=None, progress=None):
            pass

        def transcribe(self, audio, notify=None, progress=None):
            return "and the rest."

    class _History:
        def __init__(self):
            self.stored: list[str] = []

        def add(self, text):
            self.stored.append(text)

    class _Live:
        committed_text = "Already typed"
        committed_frames = 0

        def join(self, timeout=None):
            pass

        def is_alive(self):
            return False

        def hand_over(self):
            return ("", True)

    class _App:
        _process = App._process

        def __init__(self, cfg):
            self.cfg = cfg
            self.transcriber = _Transcriber()
            self.injector = _LiveInjector(cfg)
            self.history = _History()
            self.messages: list[str] = []

        def notify(self, message, force=False):
            self.messages.append(message)

        def post(self, kind, payload=None):
            pass

        def progress(self, *args, **kwargs):
            pass

    audio = [0.0] * SAMPLE_RATE
    with tempfile.TemporaryDirectory() as tmp:
        cfg = Config(path=Path(tmp) / "config.json")
        cfg["assistant"]["enabled"] = False
        cfg["drop_final_period"] = True
        take = _App(cfg)
        take._process(audio, _Live(), SOURCE_MIC)
        assert take.injector.typed == [" and the rest"], take.injector.typed
        assert take.history.stored == ["Already typed and the rest."], take.history.stored
        assert take.messages == [], take.messages


def _history_word_becomes_replacement_rule():
    """A word selected in a History transcript turns into a text replacement
    rule from the row's right-click menu.

    Whisper mis-hears the same word the same way every time, and the History
    page is where that is seen. The menu keeps Copy and Select all, offers
    "Add a text replacement for “…”" only for a selection that can be the
    search side of a rule (punctuation around it trimmed, one line, no "=>"),
    and the entry opens the Engine page with `word => word` appended and the
    right-hand side selected — a no-op until the correct spelling is typed, so
    an early Save cannot delete the word from every transcript. Nothing is
    saved by the menu itself.
    """
    from PySide6.QtCore import Qt
    from PySide6.QtGui import QKeySequence
    from PySide6.QtWidgets import QLabel

    from listen_to_me.app import replacement_rule_for
    from listen_to_me.settings_ui import SettingsWindow
    from listen_to_me.theme import apply_theme

    cases = {
        "cuber netes,": "cuber netes",
        "  “posgres”. ": "posgres",
        "#tag": "tag",
        "two\nlines": None,
        "a\u2029paragraph": None,
        "x => y": None,
        "...": None,
        "": None,
        "w" * 81: None,
        "w" * 80: "w" * 80,
    }
    for selected, expected in cases.items():
        assert replacement_rule_for(selected) == expected, (selected, replacement_rule_for(selected))

    app = _ensure_qapp()
    apply_theme(app)
    with tempfile.TemporaryDirectory() as tmp:
        stub = _StubApp(Path(tmp))
        stub.history.add("We deploy it with cuber netes, every day.\nAnd posgres too.")
        window = SettingsWindow(stub)
        try:
            window._refresh_history()
            bodies = [
                label
                for label in window._history_inner.findChildren(QLabel)
                if label.text().startswith("We deploy")
            ]
            assert len(bodies) == 1, [label.text() for label in bodies]
            body = bodies[0]
            assert body.contextMenuPolicy() == Qt.ContextMenuPolicy.CustomContextMenu
            # The menu acts on the selection, so the keyboard has to be able to
            # reach the label (Tab) and select in it — Qt's own default for a
            # keyboard-selectable label is ClickFocus, which Tab skips.
            assert body.textInteractionFlags() & Qt.TextInteractionFlag.TextSelectableByKeyboard
            assert body.focusPolicy() == Qt.FocusPolicy.StrongFocus, body.focusPolicy()

            body.setSelection(body.text().index("cuber"), len("cuber netes,"))
            menu = window._history_text_menu(body)
            actions = [action for action in menu.actions() if not action.isSeparator()]
            assert actions[0].shortcut().matches(QKeySequence(QKeySequence.StandardKey.Copy))
            assert actions[1].shortcut().matches(QKeySequence(QKeySequence.StandardKey.SelectAll))
            assert [action.text() for action in actions] == [
                "Copy",
                "Select all",
                "Add a text replacement for “cuber netes”…",
            ], [action.text() for action in actions]
            assert all(action.isEnabled() for action in actions)
            snapshot = dict(window._saved_snapshot)

            window.replacements_edit.setPlainText("posgres => PostgreSQL")
            actions[2].trigger()
            assert window.stack.currentIndex() == window._engine_index
            assert (
                window.replacements_edit.toPlainText()
                == "posgres => PostgreSQL\ncuber netes => cuber netes"
            ), window.replacements_edit.toPlainText()
            assert window.replacements_edit.textCursor().selectedText() == "cuber netes"
            assert window.replacements_try_edit.text() == "cuber netes"
            assert window.replacements_try_result.text().startswith("Unchanged"), (
                window.replacements_try_result.text()
            )
            # Typing replaces the selected right-hand side, and the Try line follows.
            window.replacements_edit.insertPlainText("Kubernetes")
            assert window.replacements_edit.toPlainText().endswith("cuber netes => Kubernetes")
            assert window.replacements_try_result.text() == "Result: Kubernetes"
            # An unsaved change like any other edit — the menu wrote no config.
            assert stub.cfg["replacements"] == "", stub.cfg["replacements"]
            assert window._collect()["replacements"] != snapshot["replacements"]

            # An empty field gets the rule as its first line, no blank line above.
            window.replacements_edit.setPlainText("")
            window._add_replacement_rule("posgres")
            assert window.replacements_edit.toPlainText() == "posgres => posgres"

            # A selection that cannot be a rule (here: across the line
            # break) leaves the entry disabled.
            body.setSelection(0, len(body.text()))
            menu = window._history_text_menu(body)
            entries = [action for action in menu.actions() if not action.isSeparator()]
            assert entries[0].isEnabled()
            assert entries[2].text() == "Add a text replacement…"
            assert not entries[2].isEnabled()
            # Select all selects the whole transcript.
            body.setSelection(0, 0)
            entries[1].trigger()
            assert body.selectedText().replace("\u2029", "\n") == body.text()
        finally:
            window.deleteLater()
            app.processEvents()


def _clipboard_copy_is_announced():
    """A transcript that ends up on the clipboard says so — and a recording
    never produces two notifications about it.

    The app cannot see whether the focused window took the paste: with no text
    field under the cursor the insertion "succeeds" into nothing, so without
    this message the clipboard option looks like it did nothing at all. The
    failure path must keep replacing that message instead of adding to it, and
    must still never promise a clipboard that took nothing.
    """
    from listen_to_me.app import App

    class _Injector:
        def __init__(self, on_clipboard, mode="always", exc=None):
            self._on_clipboard = on_clipboard
            self._mode = mode
            self._exc = exc
            self.recovered: list[str] = []

        def clipboard_mode(self):
            return self._mode

        def insert(self, text):
            if self._exc is not None:
                raise self._exc
            return self._on_clipboard

        def copy_to_clipboard(self, text):
            self.recovered.append(text)
            return self._on_clipboard

    class _App:
        # Borrowed unbound: the notification wording is App's, but building a
        # real App would need the tray, the recorder and a transcriber.
        _insert_transcript = App._insert_transcript
        _notify_copied = App._notify_copied
        _copy_for_recovery = App._copy_for_recovery

        def __init__(self, injector):
            self.injector = injector
            self.messages: list[tuple[str, bool]] = []

        def notify(self, message, force=False):
            self.messages.append((message, force))

    app = _App(_Injector(True))
    app._insert_transcript("kept text")
    assert app.messages == [("Copied to the clipboard: kept text", False)]

    app = _App(_Injector(False))
    app._insert_transcript("inserted at the cursor")
    assert app.messages == [], "an insertion that kept nothing stays silent"

    # A notification is a one-line toast: long transcripts are previewed.
    app = _App(_Injector(True))
    app._insert_transcript("word " * 40)
    assert app.messages[0][0].endswith("…") and len(app.messages[0][0]) < 100

    # A failed insertion reports the failure — that message replaces the copy
    # confirmation rather than arriving next to it.
    injector = _Injector(True, exc=RuntimeError("blocked"))
    app = _App(injector)
    app._insert_transcript("recovered")
    assert len(app.messages) == 1 and app.messages[0][1] is True
    assert "press Ctrl+V" in app.messages[0][0] and injector.recovered == ["recovered"]

    injector = _Injector(False, exc=RuntimeError("blocked"))
    app = _App(injector)
    app._insert_transcript("lost")
    assert len(app.messages) == 1 and "Settings → History" in app.messages[0][0]

    # "off" still means off: the recovery copy is skipped and the message says
    # where the text really is.
    injector = _Injector(True, mode="off", exc=RuntimeError("blocked"))
    app = _App(injector)
    app._insert_transcript("private")
    assert injector.recovered == [] and "Settings → History" in app.messages[0][0]


def _contrast(a: str, b: str) -> float:
    """WCAG contrast ratio between two "#rrggbb" palette tokens."""

    def _relative_luminance(hex_color: str) -> float:
        raw = hex_color.lstrip("#")
        channels = [int(raw[i : i + 2], 16) / 255.0 for i in (0, 2, 4)]
        linear = [c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4 for c in channels]
        return 0.2126 * linear[0] + 0.7152 * linear[1] + 0.0722 * linear[2]

    la, lb = _relative_luminance(a), _relative_luminance(b)
    return (max(la, lb) + 0.05) / (min(la, lb) + 0.05)


def _theme_scrollbar_contrast():
    """The scroll-bar handle must be visible against the page it sits on.

    Several settings pages scroll and the horizontal bar is switched off, so the
    vertical handle is the *only* hint that a page continues below the fold — at
    the border colour it used to have (~1.3:1) it was effectively invisible.
    Pure arithmetic on the palette tokens, no rendering: 3:1 is the WCAG minimum
    for non-text UI components.
    """
    from listen_to_me.theme import _DARK, _LIGHT

    for name, palette in (("light", _LIGHT), ("dark", _DARK)):
        for surface in ("window", "base"):
            ratio = _contrast(palette["scroll"], palette[surface])
            assert ratio >= 3.0, f"{name} scroll handle on {surface}: {ratio:.2f}:1"
        # The hover state must be a visible change, not a same-tone swap.
        assert _contrast(palette["scroll"], palette["muted"]) >= 1.3, name


def _theme_accent_text_contrast():
    """A label on the accent fill must be readable — 4.5:1, not 4.28:1.

    The accent buttons carry the primary action of every page (Save, Apply,
    "Download & install", the key picker's OK) and their label is white at the
    app's normal 10 pt, so the WCAG minimum for *normal text* applies: on the
    brand accent that pairing measured 4.28:1 and its hover shade 3.35:1, which
    is why the fill has a token of its own while ``ACCENT`` keeps the borders,
    focus rings and gradients. Pure arithmetic over both schemes, like the
    scroll-bar check above — a render only exercises the host's own scheme.
    """
    from listen_to_me.theme import (
        ACCENT,
        ACCENT_DEEP,
        ACCENT_DOWN,
        ACCENT_FILL,
        ACCENT_HOVER,
        _DARK,
        _LIGHT,
    )

    for name, palette in (("light", _LIGHT), ("dark", _DARK)):
        white = palette["on_accent"]
        for state, fill in (
            ("rest", ACCENT_FILL),
            ("hover", ACCENT_HOVER),
            ("pressed", ACCENT_DOWN),
        ):
            ratio = _contrast(white, fill)
            assert ratio >= 4.5, f"{name} accent label ({state}): {ratio:.2f}:1"
        # ACCENT stays a shape, never a label: fill and outline both have to
        # stay visible against the page — the 3:1 non-text threshold. Headroom
        # is thin there by construction (white on indigo at 4.5:1 forces a fill
        # dark enough to sit close to a dark card: 3.03:1 today), so darkening
        # the fill further needs a lighter outline to carry the boundary.
        for surface in ("window", "base"):
            ratio = _contrast(ACCENT_FILL, palette[surface])
            assert ratio >= 3.0, f"{name} accent fill on {surface}: {ratio:.2f}:1"
            ratio = _contrast(ACCENT, palette[surface])
            assert ratio >= 3.0, f"{name} accent outline on {surface}: {ratio:.2f}:1"
        # The accent as a label: the selected sidebar entry, the footer link on
        # hover, the Help page's links. Each of those surfaces, not just the
        # page background — the sidebar selection is a tinted one.
        for surface in ("accent_soft", "hover", "window", "base"):
            ratio = _contrast(palette["accent_text"], palette[surface])
            assert ratio >= 4.5, f"{name} accent text on {surface}: {ratio:.2f}:1"
    # The hero's record button is white in both schemes (it sits on the accent
    # gradient), so its label needs the light shade whatever the OS says.
    for surface in ("#ffffff", "#eef1ff", "#dbe2fe"):  # rest, hover, pressed
        ratio = _contrast(ACCENT_DEEP, surface)
        assert ratio >= 4.5, f"hero record button on {surface}: {ratio:.2f}:1"


def _theme_assets_stay_out_of_shared_temp():
    """The generated chevron SVGs are loaded back through a QSS ``url()``, so
    the directory holding them must belong to this user.

    It used to fall back to ``<system temp>/listen-to-me`` — the same path for
    every account on the box, which anyone can create first and then own. This
    pins that the directory is never under the shared temp root, is ours, and
    (on POSIX) is not group- or world-accessible.
    """
    from listen_to_me.theme import _asset_dir

    d = _asset_dir()
    shared = Path(tempfile.gettempdir()).resolve()
    # Skipped in the odd setup where the home directory itself lives under the
    # temp root — there the two are indistinguishable and the ownership and
    # mode assertions below are the ones that carry the property anyway.
    if shared not in Path.home().resolve().parents:
        assert shared not in d.resolve().parents, f"{d} sits under the shared temp dir"
    if os.name == "posix":
        assert not d.is_symlink(), f"{d} is a symlink"
        st = os.stat(d)
        assert st.st_uid == os.getuid(), f"{d} is owned by uid {st.st_uid}"
        assert st.st_mode & 0o077 == 0, f"{d} is reachable by others: {st.st_mode & 0o777:o}"


def _integrations_noop():
    """With no enabled mute target (the default), the recording hooks must be a
    complete no-op and must not import pynput — so they stay safe on the
    headless CI runner that has no X display for pynput to attach to."""
    from listen_to_me.config import Config
    from listen_to_me.integrations import MuteIntegrations

    with tempfile.TemporaryDirectory() as tmp:
        cfg = Config(path=Path(tmp) / "config.json")
        mute = MuteIntegrations(cfg)
        assert mute._active_targets() == []  # default Discord preset is disabled
        mute.on_recording_start()
        mute.on_recording_stop()
        mute.reset()


def _mute_keybind_uses_virtual_keys():
    """A synthesized mute keybind must go out as real key events, never as a
    character — otherwise the target's global keybind hook doesn't see it.

    pynput parses the character part of a combination to a char-only KeyCode,
    and a Controller that already holds Shift (Discord's default mute keybind
    is Ctrl+Shift+M) uppercases it — which the Windows backend can only deliver
    as a Unicode packet: invisible to the target's hook, and typed as literal
    text into the focused field. `_synth_keys` substitutes the virtual-key code
    so neither can happen; this pins the substitution. Stubs stand in for
    pynput, which the headless CI runner has no X display to import.
    """
    from listen_to_me import integrations

    class _KeyCode:
        def __init__(self, vk=None, char=None):
            self.vk, self.char = vk, char

        @classmethod
        def from_vk(cls, vk):
            return cls(vk=vk)

    ctrl, shift = object(), object()  # Key members carry no .char
    m = _KeyCode(char="m")  # what HotKey.parse yields for "m"
    f9 = _KeyCode(vk=120)  # ...and for "<f9>", already a virtual key

    original = integrations._char_vk
    try:
        integrations._char_vk = lambda char: {"m": 0x4D}.get(char)
        keys = integrations._synth_keys([ctrl, shift, m, f9], _KeyCode)
        assert keys[0] is ctrl and keys[1] is shift, "modifiers must pass through"
        assert keys[2].vk == 0x4D, "'m' must be pressed as VK_M"
        assert keys[2].char is None, "a char would let pynput uppercase it again"
        assert keys[3] is f9, "a key that already has a vk must be left alone"

        # No layout mapping (not Windows, or an unmappable character): the
        # parsed key survives unchanged — never dropped from the combination,
        # which would silently send an incomplete chord.
        integrations._char_vk = lambda char: None
        assert integrations._synth_keys([ctrl, m], _KeyCode) == [ctrl, m]
    finally:
        integrations._char_vk = original


def _mute_keybind_waits_for_the_hotkey():
    """A mute keybind must not go out while the recording hotkey is still held.

    The target application reads one shared keyboard state, so the hotkey that
    just started the recording lands in the combination it sees: Ctrl+Alt+Space
    turns a Ctrl+Shift+M keybind into Ctrl+Alt+Shift+M, and letting go of the
    shared Ctrl a moment later releases it back out of a held keybind. Both
    halves are why the keys wait for the keyboard to go quiet first.
    """
    import threading
    import time

    from listen_to_me import injector, integrations

    original, held = injector.modifiers_down, [True]
    try:
        # Still held: give up at the timeout and report it, rather than block
        # a recording that is already running for a hotkey held all take long.
        injector.modifiers_down = lambda: True
        started = time.monotonic()
        assert integrations._wait_for_quiet_modifiers(timeout=0.05) is False
        assert time.monotonic() - started >= 0.05, "must not return before the timeout"

        # Released while waiting: proceed as soon as the keyboard is quiet.
        injector.modifiers_down = lambda: held[0]
        threading.Timer(0.02, lambda: held.__setitem__(0, False)).start()
        assert integrations._wait_for_quiet_modifiers(timeout=2.0) is True

        # Nothing held (and every non-Windows run, where the physical state
        # can't be polled): no wait at all, so behaviour is unchanged there.
        injector.modifiers_down = lambda: False
        started = time.monotonic()
        assert integrations._wait_for_quiet_modifiers(timeout=5.0) is True
        assert time.monotonic() - started < 0.05, "a quiet keyboard must not wait"
    finally:
        injector.modifiers_down = original


def _mute_keybind_survives_a_superseded_stop():
    """A stop overtaken by the next recording must not strand held keys.

    The keys go out on a worker now, so a stop's worker can still be waiting
    when the next recording starts and invalidates it. The activation that
    overtook it has to undo the previous one instead of clearing the
    bookkeeping — the alternative leaves the target muted with keys held down
    that nothing will ever release.
    """
    import threading

    from listen_to_me import integrations

    events = []

    class _Controller:
        def press(self, key):
            events.append(("press", key))

        def release(self, key):
            events.append(("release", key))

    mute = integrations.MuteIntegrations.__new__(integrations.MuteIntegrations)
    mute._controller = _Controller()
    mute._held = ["ctrl", "m"]  # left over from the stop that never ran
    mute._toggles = [["shift", "x"]]
    mute._lock = threading.Lock()
    mute._generation = 7

    with mute._lock:
        mute._undo()

    assert events[:2] == [("release", "m"), ("release", "ctrl")], events
    assert ("press", "shift") in events, "a toggle target must be re-tapped"
    assert mute._held == [] and mute._toggles == []

    # A worker whose generation was bumped must not touch a key at all.
    events.clear()
    mute._held = ["ctrl"]
    mute._deactivate(generation=6)  # stale — the current generation is 7
    assert events == [], "a superseded worker must not send keys"
    assert mute._held == ["ctrl"], "...and must leave the bookkeeping alone"
    assert not mute._lock.locked(), "the lock must be released either way"


def _mute_keybind_worker_failure_is_logged():
    """A keybind worker that dies must leave a log line behind.

    The keys go out on a worker, which took them out of the try/except in
    `App._set_state`. An unhandled exception in a thread only reaches
    `threading.excepthook` — it writes to stderr, and a --windowed build has
    none (see app._ensure_std_streams), so the failure would be invisible:
    no log line, no notification, a target simply never muted.
    """
    import logging
    import threading

    from listen_to_me import integrations

    records, done = [], threading.Event()

    class _Capture(logging.Handler):
        def emit(self, record):
            records.append(record)
            done.set()

    mute = integrations.MuteIntegrations.__new__(integrations.MuteIntegrations)
    handler = _Capture()
    integrations.log.addHandler(handler)
    try:
        def boom():
            raise RuntimeError("worker blew up")

        mute._spawn(boom)
        assert done.wait(5), "the worker produced no log record at all"
    finally:
        integrations.log.removeHandler(handler)

    assert any(
        r.levelno >= logging.ERROR and r.exc_info for r in records
    ), [r.getMessage() for r in records]


def _mute_presets_are_usable():
    """The shipped mute presets must be sound without pynput on hand.

    They are the whole point of the feature being usable without looking a
    keybind up, so a typo (`<ctlr>`) or a preset that quietly enables itself
    would be worse than shipping none. The real parser check lives in the full
    run (`_hotkey_default_valid`); this pins shape, defaults and the notes.
    """
    from listen_to_me.choices import MUTE_PRESETS, default_mute_targets, mute_preset_note
    from listen_to_me.config import DEFAULTS

    known_names = {
        "ctrl", "alt", "alt_gr", "shift", "cmd", "space", "enter", "tab", "esc",
        "backspace", "delete", "insert", "home", "end", "page_up", "page_down",
        "up", "down", "left", "right", "pause", "print_screen", "scroll_lock",
        "num_lock", "caps_lock", "menu",
    } | {f"f{n}" for n in range(1, 21)}

    seen = set()
    for preset in MUTE_PRESETS:
        assert set(preset) >= {"name", "hotkey", "mode", "note"}, preset
        assert preset["mode"] in ("hold", "toggle"), preset["name"]
        assert preset["name"] not in seen, f"duplicate preset {preset['name']}"
        seen.add(preset["name"])
        # A key combination alone can't say "this app ignores it unless it has
        # focus" — every preset owes the user that sentence.
        assert preset["note"].strip(), preset["name"]
        for token in filter(None, preset["hotkey"].split("+")):
            if token.startswith("<") and token.endswith(">"):
                assert token[1:-1] in known_names, f"{preset['name']}: {token}"
            else:
                assert len(token) == 1, f"{preset['name']}: {token}"

    # Discord is the one preset that needs no setup in the target app, so it
    # leads the list — and its keybind is Discord's Toggle Mute default, which
    # only a toggle-mode target matches.
    assert MUTE_PRESETS[0]["name"] == "Discord"
    assert MUTE_PRESETS[0]["hotkey"] == "<ctrl>+<shift>+m"
    assert MUTE_PRESETS[0]["mode"] == "toggle"

    targets = default_mute_targets()
    assert [t["name"] for t in targets] == [p["name"] for p in MUTE_PRESETS]
    assert all(t["enabled"] is False for t in targets), "presets must ship disabled"
    assert all(set(t) == {"name", "enabled", "mode", "hotkey"} for t in targets), (
        "the note is display-only and must not leak into config.json"
    )
    assert DEFAULTS["integrations"]["targets"] == targets
    # Fresh lists per call, or one Config would mutate the next one's defaults.
    assert default_mute_targets()[0] is not targets[0]

    assert mute_preset_note("discord"), "lookup must ignore case"
    assert mute_preset_note("My Own App") == ""  # a custom row simply shows none


def _single_instance_guard():
    """The OS-level guard (mutex on Windows, flock elsewhere) admits exactly
    one holder; a refused second acquire pings the winner's activation
    callback, while foreign garbage on the activation port never does. Lock
    dir, mutex name and port are scoped to this test so a really-running app
    is never disturbed (port=0 → OS-assigned)."""
    import socket
    import threading

    from listen_to_me import singleinstance

    with tempfile.TemporaryDirectory() as tmp:
        name = f"ListenToMe.SelfTest.{os.getpid()}"
        first = singleinstance.acquire(port=0, lock_dir=Path(tmp), mutex_name=name)
        assert first is not None
        try:
            hits: list = []
            fired = threading.Event()

            def on_activate():
                hits.append(1)
                fired.set()

            port = first.start_server(on_activate)
            assert port, "activation server must bind an OS-assigned port"

            # Garbage first: the server handles connections sequentially, so
            # this is fully processed before the real ping below is accepted.
            with socket.create_connection(("127.0.0.1", port), timeout=2) as conn:
                conn.sendall(b"GET / HTTP/1.0\r\n\r\n")

            second = singleinstance.acquire(port=port, lock_dir=Path(tmp), mutex_name=name)
            assert second is None  # guard held → refused
            assert fired.wait(5.0), "activation ping never reached the holder"
            assert hits == [1]  # the garbage connection must not have fired it
        finally:
            first.release()  # unlock so the temp dir can be removed on Windows


def _activation_port_is_exclusive():
    """A live activation listener owns its port alone — nobody can bind it a
    second time and start answering the "show yourself" pings in our place.

    The option that buys this differs per platform (SO_REUSEADDR on POSIX
    relaxes only TIME_WAIT; on Windows it would be the permissive one, so
    SO_EXCLUSIVEADDRUSE goes there instead). This asserts the outcome rather
    than the option, so it holds on both.
    """
    import socket

    from listen_to_me import singleinstance

    holder = singleinstance.SingleInstance(0)
    try:
        port = holder.start_server(lambda: None)
        assert port, "activation server must bind an OS-assigned port"
        rival = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        singleinstance._set_address_reuse(rival)  # a second launch of *this* app
        try:
            rival.bind(("127.0.0.1", port))
            raise AssertionError(f"a second socket bound the live activation port {port}")
        except OSError:
            pass  # refused, as it must be
        finally:
            rival.close()
    finally:
        holder.release()


def _activation_socket_failure_degrades():
    """A socket that cannot even be created degrades the "show yourself" ping
    like a taken port does — start_server answers None instead of raising out
    of App startup, which calls it unguarded."""
    import socket
    import types

    from listen_to_me import singleinstance

    def no_socket(*_args, **_kwargs):
        raise OSError(24, "Too many open files")

    # Swapped on the module's own reference only — the real socket module
    # stays untouched for every other thread of this process.
    fake = types.SimpleNamespace(
        AF_INET=socket.AF_INET, SOCK_STREAM=socket.SOCK_STREAM, socket=no_socket
    )
    holder = singleinstance.SingleInstance(0)
    singleinstance.socket = fake
    try:
        assert holder.start_server(lambda: None) is None
        assert holder._server is None
    finally:
        singleinstance.socket = socket
        holder.release()


def _activation_handshake_has_a_deadline():
    """A peer that dribbles bytes cannot hold the activation channel open.

    The read timeout applies per recv(), so one byte sent just under it renews
    the clock forever; the accept loop is serial, so that one connection would
    starve every real "show yourself" ping. The whole handshake therefore runs
    under one absolute deadline. Asserted through a real socket, and against
    the outcome (the dribbler is dropped, the next honest ping is served)
    rather than against how the deadline is implemented.
    """
    import select
    import socket
    import threading
    import time

    from listen_to_me import singleinstance

    holder = singleinstance.SingleInstance(0)
    try:
        fired = threading.Event()
        port = holder.start_server(fired.set)
        assert port, "activation server must bind an OS-assigned port"

        token = singleinstance._ACTIVATE_TOKEN
        timeout = singleinstance._PING_TIMEOUT
        dribble = 16  # fewer bytes than the token, sent over ~4s
        slow = socket.create_connection(("127.0.0.1", port), timeout=timeout)
        try:
            # Dribble a byte at a time, faster than the per-recv timeout and
            # never completing the token. That the peer is dropped *eventually*
            # proves nothing — a per-recv timeout drops it too, just one
            # timeout after its last byte, which the peer itself decides when
            # to send. What matters is how long it held the channel, measured
            # from connect: the deadline caps that, renewing a per-recv
            # timeout does not.
            started = time.monotonic()
            held = None
            for i in range(dribble):
                if select.select([slow], [], [], 0)[0]:
                    held = time.monotonic() - started  # server hung up on us
                    break
                try:
                    slow.sendall(token[i : i + 1])
                except OSError:
                    held = time.monotonic() - started
                    break
                time.sleep(timeout / 8)
            if held is None:
                slow.settimeout(timeout * 4)
                try:
                    slow.recv(16)
                except OSError:
                    pass  # reset or timed out — either way the wait is over
                held = time.monotonic() - started
            # Halfway between the two outcomes, ~2s of slack either way: with
            # the deadline the drop lands near `timeout`, without it near
            # `dribble * timeout / 8 + timeout` — about 6s for these numbers.
            assert held < timeout * 2, (
                f"the dribbling peer held the activation channel for {held:.1f}s; "
                f"the whole handshake must end within {timeout:.1f}s"
            )
        finally:
            slow.close()

        assert not fired.is_set(), "a partial token must never count as a ping"
        assert singleinstance.notify_running_instance(port), "the honest ping was not served"
        assert fired.wait(5.0), "the activation callback never ran"
    finally:
        holder.release()


def _icon_render():
    from listen_to_me.icons import mic_image

    assert mic_image("recording", 64).size == (64, 64)
    assert mic_image("app", 256).size == (256, 256)


def _band_levels():
    """Needs numpy, so this runs only in the full (packaged) self-test."""
    import numpy as np

    from listen_to_me.audio import SAMPLE_RATE, band_levels

    t = np.arange(SAMPLE_RATE // 10, dtype="float32") / SAMPLE_RATE
    low, mid, high = band_levels(0.2 * np.sin(2 * np.pi * 220.0 * t))
    assert low > 0.5 and low > mid and low > high  # 220 Hz lands in the low band
    assert band_levels(np.zeros(SAMPLE_RATE // 10, dtype="float32")) == (0.0, 0.0, 0.0)


def _resampler_converts_without_aliasing():
    """Needs numpy, so this runs only in the full (packaged) self-test.

    A loopback device runs at the output's rate (48 kHz stereo as a rule) and
    PortAudio does not resample, so `audio.py` converts inside its capture
    callback — everything downstream (the frame counter, the length cap, the
    live preview, livetype.py) counts in 16 kHz mono frames. This pins the
    accuracy contract `Resampler` documents, in the same order:

    * the output length, ±1 sample per block and not accumulating over a run
      of unequal blocks (which is what PortAudio really delivers);
    * a flat passband — a 440 Hz sine keeps its level;
    * the anti-alias filter, the reason this is a filter and not a `[::3]`:
      without it a 12 kHz tone folds down to 4 kHz and becomes words nobody
      said. Measured against the naive decimation of the same signal, because
      the absolute number is not the point: the filtered residual is ~38000x
      down while the decimation passes the tone at full level. The tone is
      faded and its ends trimmed — an abruptly starting one carries its own
      broadband click, which dominates the residual (~490x here) and would
      measure the test signal instead of the filter;
    * one conversion per stream, not per block: restarting the interpolator at
      every boundary is a step in the waveform, i.e. a click ~47 times a
      second, which Whisper hears as well as the user does;
    * equal (or unusable) rates are a pass-through, so the microphone path
      pays nothing at all.
    """
    import numpy as np

    from listen_to_me.audio import SAMPLE_RATE
    from listen_to_me.resample import Resampler, downmix_to_mono

    def rms(samples):
        return float(np.sqrt(np.mean(np.square(samples)))) if samples.size else 0.0

    # The mean across channels, not the sum: both channels of a loopback input
    # carry the same programme, and summing them would clip a centred signal.
    stereo = np.array([[0.5, 0.1], [-0.2, 0.4]], dtype="float32")
    mono = downmix_to_mono(stereo)
    assert mono.shape == (2,) and mono.dtype == np.dtype("float32")
    assert abs(float(mono[0]) - 0.3) < 1e-6 and abs(float(mono[1]) - 0.1) < 1e-6
    already_mono = np.array([0.25, -0.5], dtype="float32")
    assert downmix_to_mono(already_mono).tolist() == already_mono.tolist()
    # Eight channels average just as well as two (the recorder opens at most
    # two, but nothing here depends on that).
    assert downmix_to_mono(np.ones((4, 8), dtype="float32")).tolist() == [1.0] * 4

    # Length, block by block and in total.
    res = Resampler(48000, SAMPLE_RATE)
    assert res.passthrough is False
    rng = np.random.default_rng(7)
    total_in = total_out = 0
    for size in (1024, 512, 1024, 333, 2048, 1, 4096):
        out = res.process((rng.standard_normal(size) * 0.1).astype("float32"))
        assert out.dtype == np.dtype("float32") and out.ndim == 1
        assert abs(out.size - size / 3.0) <= 1.0, (size, out.size)
        total_in += size
        total_out += out.size
    assert abs(total_out - total_in / 3.0) <= 1.0, (total_out, total_in / 3.0)
    # The filter's ring-out, which is otherwise cut off the end of every take.
    tail = res.flush()
    assert 0 < tail.size <= 32, tail.size
    assert res.flush().size == 0, "flush must be idempotent (a double stop())"

    # Passband: the level a 440 Hz sine comes out at.
    t = np.arange(48000, dtype="float64") / 48000.0
    sine = (0.3 * np.sin(2 * np.pi * 440.0 * t)).astype("float32")

    def convert(signal, sizes=(1024,)):
        resampler = Resampler(48000, SAMPLE_RATE)
        blocks, offset, step = [], 0, 0
        while offset < signal.size:
            size = sizes[step % len(sizes)]
            blocks.append(resampler.process(signal[offset : offset + size]))
            offset += size
            step += 1
        return np.concatenate(blocks)

    ratio = rms(convert(sine)) / rms(sine)
    assert 0.9 < ratio < 1.1, ratio

    # Anti-aliasing: 12 kHz is above the 16 kHz destination's Nyquist and must
    # be attenuated, not folded into the band Whisper reads.
    ramp = np.minimum(np.arange(sine.size), sine.size - 1 - np.arange(sine.size)) / 4800.0
    faded = np.minimum(1.0, ramp)
    tone = (0.3 * np.sin(2 * np.pi * 12000.0 * t) * faded).astype("float32")
    filtered = convert(tone)[1600:-1600]  # drop the fades, measure the steady state
    aliased = tone[::3][1600:-1600]  # what a decimation without the filter gives
    assert rms(aliased) > 0.05, rms(aliased)  # the tone is there at full level …
    assert rms(filtered) * 1000 < rms(aliased), (rms(filtered), rms(aliased))

    # Block by block is one conversion: the FIR tail, the last filtered sample
    # and the fractional read position survive the boundary.
    one_shot = Resampler(48000, SAMPLE_RATE).process(sine)
    chunked = convert(sine, sizes=(700, 1024, 333, 2048, 61))
    assert chunked.size == one_shot.size, (chunked.size, one_shot.size)
    assert float(np.max(np.abs(chunked - one_shot))) < 1e-6

    # Equal rates: no filter, no interpolation, no group delay.
    same = Resampler(SAMPLE_RATE, SAMPLE_RATE)
    assert same.passthrough is True
    block = (rng.standard_normal(777) * 0.1).astype("float32")
    assert same.process(block).tolist() == block.tolist()
    assert same.flush().size == 0
    # Nonsense rates (a device that reported none) degrade to that instead of
    # dividing by zero inside a callback.
    for bad in ((0, SAMPLE_RATE), (SAMPLE_RATE, 0), (-1, SAMPLE_RATE)):
        assert Resampler(*bad).passthrough is True, bad
    # Upsampling needs no pre-filter — one would only add its group delay.
    up = Resampler(8000, SAMPLE_RATE)
    assert up.passthrough is False
    assert abs(up.process(np.zeros(1000, dtype="float32")).size - 2000) <= 2
    assert up.flush().size == 0


def _hotkey_default_valid():
    from listen_to_me.config import DEFAULTS
    from listen_to_me.hotkeys import Hotkeys

    assert Hotkeys.validate(DEFAULTS["hotkey"])
    # combo_flags drives the live-typing hold-mode gate: the default chord has
    # modifiers AND a typable key (Space), a bare F-key has neither.
    assert Hotkeys.combo_flags(DEFAULTS["hotkey"]) == (True, True)
    assert Hotkeys.combo_flags("<f9>") == (False, False)
    assert Hotkeys.combo_flags("<ctrl>+<f9>") == (True, False)
    assert Hotkeys.combo_flags("<ctrl>+m") == (True, True)
    # Every shipped mute preset must be a combination pynput can actually
    # synthesize — a typo in one of these would ship a target that silently
    # never fires. Checked against the real parser, so it runs in the exe's
    # self-test; the light run only checks their shape.
    from listen_to_me.choices import MUTE_PRESETS

    for preset in MUTE_PRESETS:
        if preset["hotkey"]:
            assert Hotkeys.validate(preset["hotkey"]), preset["name"]
    assert Hotkeys.combo_flags("not a combo") == (True, True)  # unparseable → unsafe


def _hotkey_modifier_only_toggle():
    """A modifier-only toggle combo (Ctrl+Alt) fires on its release, and only
    when no other key went down meanwhile — else every Ctrl+Alt+X shortcut
    starts or stops a take. Driven through the handlers with stand-in keys:
    no pynput, which needs a display (canonical() falls back to the key)."""
    from listen_to_me.hotkeys import Hotkeys

    fired = []
    hk = Hotkeys(lambda: fired.append(1))
    hk._combo = {"ctrl", "alt"}

    def keys(*events):
        for event in events:
            (hk._tap_press if event[0] == "+" else hk._tap_release)(event[1:])
        return len(fired)

    assert keys("+ctrl", "+alt", "+alt", "-alt") == 1  # a repeat press is still one
    assert keys("-ctrl") == 1, "the second release must not fire again"
    assert keys("+ctrl", "+alt", "+x", "-x", "-alt", "-ctrl") == 1  # Ctrl+Alt+X
    assert keys("+ctrl", "+x", "-x", "+alt", "-alt", "-ctrl") == 1  # Ctrl+X first
    assert keys("+x", "+ctrl", "+alt", "-ctrl", "-alt", "-x") == 2  # X held before
    assert keys("+ctrl", "+alt", "-alt", "+alt", "-alt", "-ctrl") == 4  # Ctrl held, Alt twice


def _live_typing_logic():
    """The live-typing agreement policy commits only segments that two
    consecutive passes agree on (and that end before the tail guard), text is
    sanitized so no control character can ever reach the keyboard, and the
    pending/typed bookkeeping survives a modifier-deferred flush — all without
    pynput (the keyboard is stubbed)."""
    from listen_to_me.injector import sanitize_typed_text
    from listen_to_me.livetype import LiveTyper, stable_prefix

    # Sanitize: whitespace runs (incl. Enter/Tab) collapse to single spaces,
    # control characters vanish — only printable text can be typed.
    assert sanitize_typed_text("hello\nworld\tfoo") == "hello world foo"
    assert sanitize_typed_text("  a \r\n b \x07 c ") == "a b c"
    assert sanitize_typed_text("\n\t\x00") == ""

    prev = [(2.0, "Hello world."), (4.0, "How are")]
    cur = [(2.1, "Hello world."), (4.5, "How are you")]
    assert stable_prefix(prev, cur, max_end=10.0) == (["Hello world."], 2.1)
    # Tail guard: a segment ending too close to the snapshot end never commits.
    assert stable_prefix(prev, cur, max_end=1.0) == ([], 0.0)
    # Flicker between passes commits nothing.
    assert stable_prefix([(2.0, "Hallo")], [(2.0, "Hello")], max_end=10.0) == ([], 0.0)
    assert stable_prefix([], cur, max_end=10.0) == ([], 0.0)

    class _StubInjector:
        def __init__(self):
            self.typed: list = []
            self.defer = False

        def type_plain(self, text):
            if self.defer:
                return text
            self.typed.append(text)
            return ""

    class _StubTypeApp:
        def __init__(self):
            self.injector = _StubInjector()

        def _take_active(self, recording_id):
            return False

    lt = LiveTyper(_StubTypeApp(), 1, post_preview=False)
    lt.pending = "hello"
    lt.app.injector.defer = True  # modifier held: nothing may go out
    lt._flush_pending()
    assert lt.pending == "hello" and lt.typed_any is False
    lt.app.injector.defer = False
    lt._flush_pending()
    assert lt.app.injector.typed == ["hello"] and lt.typed_any and lt.pending == ""
    lt.pending = "world"
    lt._flush_pending()  # later chunks get a separating space
    assert lt.app.injector.typed == ["hello", " world"] and lt.pending == ""

    # Hand-over: app._process takes the untyped remainder and its typed_any
    # bookkeeping; a worker resuming after the join timeout must not type that
    # text a second time (duplicate words).
    lt.pending = "again"
    assert lt.hand_over() == ("again", True)
    lt._flush_pending()
    assert lt.app.injector.typed == ["hello", " world"] and lt.pending == "again"


def _key_mapping():
    from PySide6.QtCore import Qt

    from listen_to_me.keymap import allowed_standalone, key_token

    assert key_token(Qt.Key.Key_Space) == "<space>"
    assert key_token(Qt.Key.Key_F9) == "<f9>"
    assert key_token(Qt.Key.Key_F21) is None  # pynput only defines f1..f20
    assert key_token(Qt.Key.Key_A) == "a"
    assert key_token(Qt.Key.Key_5) == "5"
    assert key_token(Qt.Key.Key_Comma) == ","
    assert allowed_standalone("<f9>") and not allowed_standalone("a")


def _autostart_refresh():
    """An autostart entry that outlived a program-file move is detected (and
    rewritten by sync()), while a still-valid one — including the in-app
    updater's same-path swap and a source checkout next to an installed build —
    is left alone."""
    from listen_to_me import autostart

    original = autostart._launch_args
    with tempfile.TemporaryDirectory() as tmp:
        old = Path(tmp) / "ListenToMe old.exe"  # the space exercises the quoting
        new = Path(tmp) / "ListenToMe-2026-07-27-1200-win64.exe"
        old.write_bytes(b"x")
        new.write_bytes(b"x")
        try:
            autostart._launch_args = lambda: [str(new)]
            # Same path as the running build: the self-update case, nothing to do.
            assert autostart._refresh_reason(autostart._launch_command()) is None
            # A manually downloaded build placed next to the old one.
            assert autostart._refresh_reason(f'"{old}"') is not None
            # ... and the old exe renamed/moved away entirely.
            old.unlink()
            assert autostart._refresh_reason(f'"{old}"') is not None
            assert autostart._refresh_reason("") is not None
            # Running from source must not hijack an installed build's entry.
            autostart._launch_args = lambda: [sys.executable, "-m", "listen_to_me"]
            assert autostart._refresh_reason(f'"{new}"') is None
            assert autostart._refresh_reason(autostart._launch_command()) is None
        finally:
            autostart._launch_args = original


def _autostart_reporting():
    """A registration that doesn't take must be reported, not assumed: the
    Windows startup block is decoded, enable() reads its own write back, and
    sync()/describe() turn all of that into something the user can act on."""
    from listen_to_me import autostart

    # Windows StartupApproved record: even first byte = enabled, odd = disabled.
    assert autostart._is_blocked(None) is False
    assert autostart._is_blocked(b"") is False
    assert autostart._is_blocked(bytes([0x02]) + bytes(11)) is False
    assert autostart._is_blocked(bytes([0x06]) + bytes(11)) is False
    assert autostart._is_blocked(bytes([0x03]) + bytes(11)) is True
    assert autostart._is_blocked(bytes([0x09]) + bytes(11)) is True
    # The import probe answers with a reason or with nothing at all — never an
    # exception, and never a second subprocess (it caches its verdict).
    verdict = autostart.launch_problem()
    assert verdict is None or (isinstance(verdict, str) and verdict)
    assert autostart.launch_problem() is verdict
    # A status line must never carry a raw program path: a Windows path has no
    # space to wrap at, so the label would set a minimum width that widens the
    # whole settings page and clips its cards (agent_docs/memory_archive/2026-07.md).
    # Native separators: _split_command only keeps backslashes on Windows, so a
    # hard-coded Windows path would test nothing on the CI runner.
    deep = os.path.join(os.sep + "programs", "listen to me", "ListenToMe.exe")
    assert autostart.short_command(f'"{deep}"') == "ListenToMe.exe"  # quoted, with spaces
    assert autostart.short_command(
        os.path.join(os.sep + "usr", "bin", "python3") + " -m listen_to_me"
    ) == "python3 -m listen_to_me"
    assert autostart.short_command("") == ""

    if sys.platform in ("win32", "darwin"):
        return  # the entry lives in the registry / the real home — don't touch it
    original = os.environ.get("XDG_CONFIG_HOME")
    probe = autostart.launch_problem
    with tempfile.TemporaryDirectory() as tmp:
        os.environ["XDG_CONFIG_HOME"] = tmp
        # The real probe would flag this very checkout when it runs from
        # PYTHONPATH (as CI does) — pin it so both outcomes are exercised.
        autostart.launch_problem = lambda: None
        try:
            assert autostart.stored_command() is None
            assert autostart.describe(False) == (True, "")  # nothing to say
            assert autostart.sync(True) is None
            stored = autostart.stored_command()
            assert stored and autostart._launch_command() in stored
            healthy, text = autostart.describe(True)
            # The file name identifies the build; the full path stays out of
            # the label (it lands in its tooltip instead).
            assert healthy and autostart.short_command(stored) in text
            assert stored not in text and len(text) < 80
            # Unticked but still registered: say that saving removes it.
            healthy, text = autostart.describe(False)
            assert healthy and "remove" in text
            # A launch that would start nothing is reported, never green.
            autostart.launch_problem = lambda: "the command would start nothing"
            healthy, text = autostart.describe(True)
            assert not healthy and "⚠" in text
            assert autostart.sync(True) == "the command would start nothing"
            autostart.launch_problem = lambda: None
            assert autostart.sync(False) is None
            assert autostart.stored_command() is None
            # A write that silently produced nothing must raise, not pass.
            readable = autostart.stored_command
            autostart.stored_command = lambda: None
            try:
                enable_failed = False
                try:
                    autostart.enable()
                except autostart.AutostartError:
                    enable_failed = True
                assert enable_failed
                # ... and sync() turns that into a message instead of silence.
                assert autostart.sync(True)
            finally:
                autostart.stored_command = readable
        finally:
            autostart.launch_problem = probe
            if original is None:
                os.environ.pop("XDG_CONFIG_HOME", None)
            else:
                os.environ["XDG_CONFIG_HOME"] = original


def _updater_logic():
    from listen_to_me import RELEASES_URL, updater

    assert updater.parse_version("v2026.07.19.11") == (2026, 7, 19, 11)
    assert updater.parse_version("0.0.0.dev0") == (0, 0, 0, 0)
    assert updater.parse_version("v2026.07.19.11") > updater.parse_version("v2026.07.19.5")

    # Asset sizes shown in the release list, the confirmation and the download
    # progress line. An unknown size must format to "" so callers can skip it.
    assert updater.format_size(None) == "" and updater.format_size(0) == ""
    assert updater.format_size(-1) == ""
    assert updater.format_size(512) == "512 bytes"
    assert updater.format_size(2048) == "2 KB"
    assert updater.format_size(198 * 1024 * 1024) == "198.0 MB"
    assert updater.format_size(3 * 1024**3) == "3.0 GB"

    def mk(tag):
        return updater.Release(
            tag=tag, name=tag, body="", published_at="2026-01-02T00:00:00Z",
            html_url="", prerelease=False, asset_url="x", asset_name="a.exe",
        )

    rels = [mk("v2026.07.19.11"), mk("v2026.07.19.7"), mk("v2026.07.19.3")]
    newer = updater.newer_releases(rels, current=(2026, 7, 19, 5))
    assert [r.tag for r in newer] == ["v2026.07.19.11", "v2026.07.19.7"]

    # "Open release page" hands its result to webbrowser.open, so a page URL
    # the API response invented must never reach the OS URL handler. The
    # fallback is the releases list — whoever clicked wants a download, not a
    # repository root to navigate out of.
    trusted = "https://github.com/fo0/listen-to-me/releases/tag/v1"
    good, bad = mk("v1"), mk("v1")
    good.html_url = trusted
    assert updater.release_page_url(good) == trusted
    for hostile in ("file:///etc/passwd", "http://evil.example/x", "", "javascript:alert(1)"):
        bad.html_url = hostile
        assert updater.release_page_url(bad) == RELEASES_URL, hostile
    assert updater.download_path_for(Path("/x/ListenToMe.exe")).name == "ListenToMe.update.exe"

    # The relaunch chain must not inherit PyInstaller's bootloader variables,
    # or the updated exe reuses (and misses) the dying process's unpack dir.
    # Restore (not delete) afterwards: inside the packaged exe these variables
    # carry real bootloader values that must survive the check.
    saved = {key: os.environ.get(key) for key in ("_PYI_ARCHIVE_FILE", "_MEIPASS2")}
    os.environ["_PYI_ARCHIVE_FILE"] = "x"
    os.environ["_MEIPASS2"] = "y"
    try:
        env = updater._swap_env()
        assert "_PYI_ARCHIVE_FILE" not in env and "_MEIPASS2" not in env
        assert env["PYINSTALLER_RESET_ENVIRONMENT"] == "1"
    finally:
        for key, value in saved.items():
            if value is None:
                del os.environ[key]
            else:
                os.environ[key] = value

    # Startup cleanup: stale downloads and old swap scripts go, fresh ones stay.
    with tempfile.TemporaryDirectory() as tmp:
        target = Path(tmp) / "ListenToMe.exe"
        stale_exe = updater.download_path_for(target)
        stale_exe.write_bytes(b"x")
        old_bat = Path(tmp) / "listen-to-me-update-11111.bat"
        old_bat.write_bytes(b"@echo off")
        os.utime(old_bat, times=(0, 0))
        fresh_bat = Path(tmp) / "listen-to-me-update-22222.bat"
        fresh_bat.write_bytes(b"@echo off")
        updater.cleanup_stale_update(target, temp_dir=Path(tmp))
        assert not stale_exe.exists() and not old_bat.exists()
        assert fresh_bat.exists()
        updater.cleanup_stale_update(target, temp_dir=Path(tmp))  # idempotent, no error

    # A truncated or corrupted download must be rejected before the swap.
    import hashlib

    with tempfile.TemporaryDirectory() as tmp:
        blob = Path(tmp) / "asset.bin"
        blob.write_bytes(b"listen-to-me")
        good = "sha256:" + hashlib.sha256(b"listen-to-me").hexdigest()
        updater.verify_download(blob, expected_size=len(b"listen-to-me"), expected_digest=good)
        updater.verify_download(blob)  # metadata absent -> best effort, no error
        for bad in ({"expected_size": 11}, {"expected_digest": "sha256:" + "0" * 64}):
            try:
                updater.verify_download(blob, **bad)
                raise AssertionError(f"verify_download accepted {bad}")
            except ValueError:
                pass


def _updater_release_history_window():
    """The window the Updates page's release history shows (#314), Qt-free.

    Every newer release is listed, then the installed one, then older ones —
    at least one step of rows, and never an update hidden behind "Show more".
    "Show more" grows by one step and stops at what was fetched. The installed
    row is found by version, and a dev build or a version the list does not
    carry has none — that build simply gets no marked row.
    """
    from listen_to_me import updater

    step = updater.RELEASE_HISTORY_STEP
    rows = updater.release_history_rows
    assert step == 10

    # Nothing newer, or a few: one step — newer, installed, older.
    assert rows(57, 0) == step
    assert rows(57, 3) == step
    # More newer than a step: all of them plus the installed one.
    assert rows(57, 14) == 15
    assert rows(57, step) == step + 1
    # Fewer releases than a step: all of them, whatever is newer.
    assert rows(4, 0) == 4 and rows(4, 2) == 4 and rows(4, 4) == 4
    assert rows(0, 0) == 0

    # "Show more" asks for the rows listed so far plus one step: it grows by
    # exactly one step, and the last one only by what is left.
    listed, seen = rows(57, 0), []
    while True:
        grown = rows(57, 0, listed + step)
        if grown == listed:
            break
        seen.append(grown)
        listed = grown
    assert seen == [20, 30, 40, 50, 57], seen
    assert rows(57, 14, rows(57, 14) + step) == 25
    assert rows(5, 0, rows(5, 0) + step) == 5

    def mk(tag):
        return updater.Release(
            tag=tag, name=tag, body="", published_at="2026-01-02T00:00:00Z",
            html_url="", prerelease=False, asset_url="x", asset_name="a.exe",
        )

    rels = [mk("v2026.07.19.11"), mk("2026.07.19.7"), mk("v2026.07.19.3")]
    index = updater.installed_release_index
    assert index(rels, current=(2026, 7, 19, 11)) == 0
    # The tag's "v" is not part of the version.
    assert index(rels, current=updater.parse_version("v2026.07.19.7")) == 1
    assert index(rels, current=(2026, 7, 19, 3)) == 2
    # Between two releases, past the newest, a dev build, an empty list: none.
    assert index(rels, current=(2026, 7, 19, 5)) is None
    assert index(rels, current=(2026, 8, 1, 1)) is None
    assert index(rels, current=updater.parse_version("0.0.0.dev0")) is None
    assert index([], current=(2026, 7, 19, 11)) is None
    # The installed row is the one right after the newer ones — the row the
    # window always keeps on screen.
    current = (2026, 7, 19, 7)
    assert index(rels, current=current) == len(updater.newer_releases(rels, current=current))

    # One request reads one page: a full page means older releases exist, and
    # the history must not claim to be complete. Counted before pre-releases
    # are filtered out — a shorter list is not a more complete one.
    class _Page:
        def __init__(self, items):
            self.items = items

        def raise_for_status(self):
            pass

        def json(self):
            return self.items

    per_page = updater.RELEASES_PER_PAGE
    asked: list = []
    real_get = updater._get
    try:
        for count, complete in ((3, True), (per_page - 1, True), (per_page, False)):
            items = [
                {"tag_name": f"v1.{n}", "prerelease": n % 2 == 1} for n in range(count)
            ]
            updater._get = lambda url, _items=items, **kw: asked.append(kw) or _Page(_items)
            fetched, whole = updater.fetch_release_history()
            assert whole is complete, (count, whole)
            assert len(fetched) == (count + 1) // 2, (count, len(fetched))
            assert asked[-1]["params"]["per_page"] == per_page
            assert updater.fetch_releases() == fetched
    finally:
        updater._get = real_get


def _updater_follows_insecure_ssl_switch():
    """The update path honours the insecure-SSL switch like every other
    connection (ADR-0006, superseding ADR-0002): the releases API call and the
    asset download verify by default and stop verifying while the switch is on
    — a hardcoded verify= on either side is the regression this guards against.
    Independent of the switch: the HTTPS/GitHub check on the URL the transfer
    really came from (the only structural guard left once verification is off),
    and a certificate failure surfacing as an explaining UpdateTrustError
    instead of a bare SSLError. requests is faked at the module boundary — it is
    absent in the light CI env."""
    import types

    from listen_to_me import netutil, updater

    asset_url = "https://github.com/fo0/listen-to-me/releases/download/v1/ListenToMe.exe"
    calls: list[dict] = []
    failing: list[bool] = []
    redirect_to: list[str] = []

    class _SSLError(Exception):
        pass

    class _Response:
        headers: dict = {}
        url = ""  # requests: the FINAL URL after redirects

        def __enter__(self):
            return self

        def __exit__(self, *exc_info):
            return False

        def raise_for_status(self):
            pass

        def json(self):
            return []

        def iter_content(self, chunk_size=0):
            return iter((b"payload",))

    def _get(url, **kwargs):
        calls.append(dict(kwargs, url=url))
        if failing:
            raise _SSLError("certificate verify failed")
        resp = _Response()
        resp.url = redirect_to[0] if redirect_to else url
        return resp

    fake = types.ModuleType("requests")
    fake.get = _get
    fake.exceptions = types.SimpleNamespace(SSLError=_SSLError)
    saved = sys.modules.get("requests")
    sys.modules["requests"] = fake
    try:
        with tempfile.TemporaryDirectory() as tmp:
            for insecure in (False, True):
                netutil.apply_insecure_ssl(insecure)
                assert netutil.verify() is not insecure
                calls.clear()
                updater.fetch_releases()
                updater.download_asset(asset_url, Path(tmp) / "asset.exe")
                assert len(calls) == 2
                # Both requests take the switch's value — neither pins its own.
                assert all(call["verify"] is not insecure for call in calls)

                # requests follows redirects cross-host and cross-scheme; the
                # transfer's final URL must pass the same trust check as the
                # starting one, or a redirect would sidestep the host allowlist.
                redirect_to.append("http://evil.example/ListenToMe.exe")
                try:
                    updater.download_asset(asset_url, Path(tmp) / "asset2.exe")
                    raise AssertionError("a cross-host redirect was followed")
                except ValueError:
                    pass
                redirect_to.clear()

                failing.append(True)
                for attempt in (
                    lambda: updater.fetch_releases(),
                    lambda: updater.download_asset(asset_url, Path(tmp) / "asset.exe"),
                ):
                    try:
                        attempt()
                        raise AssertionError("a certificate failure was not surfaced")
                    except updater.UpdateTrustError as exc:
                        # Explains itself instead of failing silently, and names
                        # the switch only while it is off. With it on there is
                        # no certificate check left to fail, so the message must
                        # not claim one did — that would read as "the option I
                        # enabled did not apply".
                        assert "release page" in str(exc)
                        assert ("Ignore SSL certificate" in str(exc)) is not insecure
                        assert ("could not verify" in str(exc)) is not insecure
                failing.clear()
    finally:
        netutil.apply_insecure_ssl(False)
        if saved is None:
            sys.modules.pop("requests", None)
        else:
            sys.modules["requests"] = saved


def _insecure_ssl_switch():
    """The insecure-SSL switch flips the requests verify flag both ways and
    never raises — even when urllib3/huggingface_hub are unavailable (their
    reconfiguration is best-effort at this layer)."""
    from listen_to_me import netutil

    assert netutil.verify() is True
    netutil.apply_insecure_ssl(True)
    try:
        assert netutil.verify() is False
    finally:
        netutil.apply_insecure_ssl(False)
    assert netutil.verify() is True


def _insecure_ssl_hub_httpx():
    """netutil drives huggingface_hub >= 1.0 (httpx-based) through
    set_client_factory: enabling installs the insecure client factory,
    disabling restores the hub's own default factory. The hub is faked at the
    module boundary — the real package is absent in the light CI env, and the
    v0.x code path silently doing nothing on v1.x is exactly the bug this
    guards against. The client package is whichever one the hub's own module
    binds — httpx on 1.x, httpx2 on 2.x, httpx2 first should both be bound —
    and enabling builds one client up front, with verification off (#312)."""
    import types

    from listen_to_me import netutil

    built: list = []

    def fake_http_package(name):
        module = types.ModuleType(name)

        class Client:
            def __init__(self, **kwargs):
                built.append((name, kwargs["verify"]))

            def close(self):
                pass

        module.Client = Client
        return module

    def default_client_factory():
        raise AssertionError("factory is only installed, never called here")

    names = ("huggingface_hub", "huggingface_hub.utils", "huggingface_hub.utils._http")
    saved = {name: sys.modules.get(name) for name in names}
    try:
        for bound, expected in ((("httpx",), "httpx"), (("httpx2",), "httpx2"),
                                (("httpx", "httpx2"), "httpx2")):
            calls: list = []
            built.clear()
            hub = types.ModuleType("huggingface_hub")
            hub.set_client_factory = calls.append
            hub_utils = types.ModuleType("huggingface_hub.utils")
            hub_http = types.ModuleType("huggingface_hub.utils._http")
            hub_http.default_client_factory = default_client_factory
            for name in bound:
                setattr(hub_http, name, fake_http_package(name))
            hub.utils = hub_utils
            hub_utils._http = hub_http
            sys.modules.update({names[0]: hub, names[1]: hub_utils, names[2]: hub_http})
            assert netutil._hub_http_module() is getattr(hub_http, expected), bound
            netutil.apply_insecure_ssl(True)
            netutil.apply_insecure_ssl(False)
            assert calls == [netutil._insecure_hub_client, default_client_factory], bound
            assert built == [(expected, False)], (bound, built)
    finally:
        netutil.apply_insecure_ssl(False)
        for name, module in saved.items():
            if module is None:
                sys.modules.pop(name, None)
            else:
                sys.modules[name] = module


def _std_stream_stub():
    """A --windowed PyInstaller build has sys.stdout/sys.stderr = None; the
    stub replaces them with devnull streams so library writes (e.g.
    huggingface_hub's tqdm progress bar during a model download) are no-ops
    instead of crashing the transcription."""
    from listen_to_me.app import _ensure_std_streams

    saved_out, saved_err = sys.stdout, sys.stderr
    try:
        sys.stdout = None
        sys.stderr = None
        _ensure_std_streams()
        assert sys.stdout is not None and sys.stderr is not None
        sys.stdout.write("must not raise\n")
        sys.stderr.write("must not raise\n")
    finally:
        for stream in (sys.stdout, sys.stderr):
            if stream is not None and stream is not saved_out and stream is not saved_err:
                try:
                    stream.close()
                except Exception:
                    pass
        sys.stdout, sys.stderr = saved_out, saved_err


def _transcriber_cache_probe():
    """`_model_is_cached` recognises a local model directory as ready and treats
    an unknown model id as "needs download", so ensure_loaded's notification says
    "Loading…" vs "Downloading…" correctly. Runs without faster-whisper: the
    id-branch import failure is swallowed and reported as not-cached, and the
    offline probe never touches the network."""
    from listen_to_me.transcriber import _model_is_cached

    with tempfile.TemporaryDirectory() as tmp:
        assert _model_is_cached(tmp, None) is True  # a real directory is a model
        assert _model_is_cached("no-such-whisper-model-xyz", tmp) is False


def _cuda_error_detection():
    """The GPU-unavailable errors are recognised (so they trigger the CPU
    fallback / actionable message); unrelated errors and transient GPU
    out-of-memory are not."""
    from listen_to_me.transcriber import is_cuda_library_error

    assert is_cuda_library_error(
        RuntimeError("Library cublas64_12.dll is not found or cannot be loaded")
    )
    assert is_cuda_library_error(Exception("Unable to load cudnn_ops64_9.dll"))
    assert is_cuda_library_error("CUDA driver version is insufficient for CUDA runtime")
    assert not is_cuda_library_error(RuntimeError("No speech detected"))
    assert not is_cuda_library_error(ValueError("some unrelated failure"))
    # Transient OOM must NOT be treated as "GPU unavailable" — it would wrongly
    # force the CPU for the whole session with a "libraries missing" message.
    assert not is_cuda_library_error(RuntimeError("CUDA failed with error out of memory"))


def _transcriber_cpu_fallback():
    """A CUDA library failure forces the transcriber onto the CPU for the
    session (relaxing a GPU-only compute type); changing the configured device
    auto-expires the fallback; a non-CUDA error never triggers it — all without
    importing faster-whisper."""
    from listen_to_me.config import Config
    from listen_to_me.transcriber import Transcriber

    with tempfile.TemporaryDirectory() as tmp:
        cfg = Config(path=Path(tmp) / "config.json")
        cfg["device"] = "auto"
        cfg["compute_type"] = "float16"  # GPU-only
        t = Transcriber(cfg)
        assert t._current_key()[1] == "auto"

        forced = t._maybe_force_cpu("auto", RuntimeError("cublas64_12.dll cannot be loaded"), None)
        assert forced is True
        assert t._current_key()[1] == "cpu"
        assert t._current_key()[2] == "auto"  # GPU-only precision relaxed

        # Changing the configured device auto-expires the fallback (no explicit
        # reset needed); the same key is always internally consistent.
        cfg["device"] = "cuda"
        assert t._current_key()[1] == "cuda"
        assert t._current_key()[2] == "float16"
        cfg["device"] = "auto"  # re-selecting the failed config re-applies it
        assert t._current_key()[1] == "cpu"

        # A non-CUDA error must not force a CPU fallback, and a load already on
        # the CPU is never "recovered" onto the CPU again.
        t2 = Transcriber(cfg)
        assert t2._maybe_force_cpu("auto", RuntimeError("disk full"), None) is False
        assert t2._maybe_force_cpu("cpu", RuntimeError("cublas missing"), None) is False


def _model_unload() -> None:
    """unload() drops the model on every backend, never waits on a busy one,
    and leaves the transcriber reporting itself as not loaded."""
    from .config import DEFAULTS
    from .transcriber import Transcriber
    from .transcriber_openvino import OpenVinoTranscriber
    from .transcriber_parakeet import ParakeetTranscriber

    for cls, attr in (
        (Transcriber, "_model"),
        (OpenVinoTranscriber, "_pipe"),
        (ParakeetTranscriber, "_model"),
    ):
        t = cls(dict(DEFAULTS))
        assert t.unload() == "not_loaded", cls
        setattr(t, attr, object())
        t._key = t._current_key()
        # A transcription in flight holds _use_lock, a load holds _lock:
        # neither may be waited for, and neither may lose its model.
        for lock in (t._use_lock, t._lock):
            with lock:
                assert t.unload() == "busy", cls
            assert getattr(t, attr) is not None, cls
        assert t.unload() == "unloaded", cls
        assert getattr(t, attr) is None and not t.loaded, cls
        assert t.runtime is None, cls
        assert not t._lock.locked() and not t._use_lock.locked(), cls


def _model_unload_covers_settings_diagnostics() -> None:
    """"Unload model" frees the Settings diagnostics' model too (#477): a
    running model check or transcription test is busy and left alone, the
    outcomes combine into one notification, and the Engine page's "Running
    on" line is refreshed once something was unloaded."""
    from types import SimpleNamespace

    from listen_to_me.app import STATE_IDLE, STATE_RECORDING, App
    from listen_to_me.diagnostics import DiagnosticsEngine
    from listen_to_me.settings_ui import SettingsWindow

    class _Model:
        def __init__(self, result):
            self.result = result
            self.calls = 0

        def unload(self):
            self.calls += 1
            if isinstance(self.result, Exception):
                raise self.result
            return self.result

    engine = DiagnosticsEngine()
    assert engine.unload() == "not_loaded"
    engine._transcriber = _Model("unloaded")
    assert engine.unload() == "unloaded" and engine._transcriber.calls == 1

    # The window's half, through the unbound methods: a running model check
    # or transcription test is busy without reaching its transcriber; the
    # microphone test uses none, so it does not block the unload.
    refreshed: list[int] = []
    window = SimpleNamespace(
        _diag_busy=True,
        _diag_kind="tx",
        _diag=SimpleNamespace(unload=lambda: "unloaded"),
        _refresh_runtime_status=lambda: refreshed.append(1),
    )
    for kind, expected in (("tx", "busy"), ("model", "busy"), ("mic", "unloaded")):
        window._diag_kind = kind
        assert SettingsWindow.unload_diagnostics_model(window) == expected, kind
    window._diag_busy, window._diag_kind = False, None
    assert SettingsWindow.unload_diagnostics_model(window) == "unloaded"
    SettingsWindow.model_unloaded(window)
    assert refreshed == [1]

    class _Window:
        def __init__(self, result):
            self.result = result
            self.refreshed = 0
            self.deleted = False

        def unload_diagnostics_model(self):
            if isinstance(self.result, Exception):
                raise self.result
            return self.result

        def model_unloaded(self):
            if self.deleted:
                raise RuntimeError("Internal C++ object already deleted.")
            self.refreshed += 1

    def run(app_result, window_result, state=STATE_IDLE, deleted=False):
        fake = SimpleNamespace(
            state=state,
            transcriber=_Model(app_result),
            _settings_window=None if window_result is None else _Window(window_result),
            notes=[],
        )
        if fake._settings_window is not None:
            fake._settings_window.deleted = deleted
        fake.notify = lambda message, force=False: fake.notes.append((str(message), force))
        App._unload_model(fake)
        assert len(fake.notes) == 1 and fake.notes[0][1] is True, fake.notes
        return fake, fake.notes[0][0]

    # Either copy unloaded is "unloaded", and the open window is refreshed.
    for app_result, window_result in (
        ("unloaded", "not_loaded"),
        ("not_loaded", "unloaded"),
        ("unloaded", "unloaded"),
        ("unloaded", None),
    ):
        fake, note = run(app_result, window_result)
        assert note.startswith("Model unloaded"), (app_result, window_result, note)
        assert "try again" not in note, note
        if fake._settings_window is not None:
            assert fake._settings_window.refreshed == 1
    # One freed, one busy: both are said.
    for app_result, window_result in (("unloaded", "busy"), ("busy", "unloaded")):
        _fake, note = run(app_result, window_result)
        assert note.startswith("Model unloaded") and "try again" in note, note
    # Busy with nothing freed is busy, and nothing is refreshed.
    for app_result, window_result in (("busy", "not_loaded"), ("not_loaded", "busy")):
        fake, note = run(app_result, window_result)
        assert note.startswith("The model is loading or in use"), note
        assert fake._settings_window.refreshed == 0
    # "Nothing loaded" only when nothing was loaded anywhere.
    for window_result in ("not_loaded", None):
        _fake, note = run("not_loaded", window_result)
        assert note.startswith("No model is loaded"), note
    # A window deleted by _open_settings is dropped, not an error.
    fake, note = run("unloaded", "not_loaded", deleted=True)
    assert note.startswith("Model unloaded") and fake._settings_window is None, note
    # A RuntimeError from the diagnostics unload is the backend's: logged and
    # named, and the window — still open — is kept.
    fake, note = run("unloaded", RuntimeError("native"))
    assert "log file" in note and fake._settings_window is not None, note
    # A failing unload is named, unless the other copy was freed.
    _fake, note = run(RuntimeError("boom"), "not_loaded")
    assert note.startswith("Could not unload"), note
    _fake, note = run(RuntimeError("boom"), "unloaded")
    assert note.startswith("Model unloaded") and "log file" in note, note
    # The state guard comes first: nothing is touched mid-take.
    fake, note = run("unloaded", "unloaded", state=STATE_RECORDING)
    assert note.startswith("The model is in use"), note
    assert fake.transcriber.calls == 0


def _compute_type_resolution():
    """"auto" for device/compute type resolves against what CTranslate2
    reports — int8 on the CPU (never the float32 that "default" widened the
    float16 presets to), float16 on a GPU that supports it — and every probe
    failure falls back to CTranslate2's own resolution instead of raising.
    Uses a fake ctranslate2 module so the check needs no GPU and no real
    install."""
    import sys
    import types

    from listen_to_me.transcriber import resolve_runtime

    def fake(gpus: int, **supported):
        mod = types.ModuleType("ctranslate2")
        mod.get_cuda_device_count = lambda: gpus
        mod.get_supported_compute_types = lambda device, index=0: supported[device]
        return mod

    previous = sys.modules.get("ctranslate2")
    try:
        cpu_only = {"cpu": ["float32", "int16", "int8", "int8_float32"]}
        sys.modules["ctranslate2"] = fake(0, **cpu_only)
        assert resolve_runtime("auto", "auto") == ("cpu", "int8")
        assert resolve_runtime("cpu", "auto") == ("cpu", "int8")
        assert resolve_runtime("cpu", "float32") == ("cpu", "float32")  # explicit wins
        assert resolve_runtime("cuda", "float16") == ("cuda", "float16")  # not probed
        # A CPU without int8 support gets float32, never a type it lacks.
        sys.modules["ctranslate2"] = fake(0, cpu=["float32", "int16"])
        assert resolve_runtime("auto", "auto") == ("cpu", "float32")

        # A GPU takes float16 when supported (accuracy), int8 on an old card.
        sys.modules["ctranslate2"] = fake(
            1, cuda=["float32", "float16", "int8_float16", "int8"], **cpu_only
        )
        assert resolve_runtime("auto", "auto") == ("cuda", "float16")
        assert resolve_runtime("cpu", "auto") == ("cpu", "int8")  # forced CPU keeps int8
        sys.modules["ctranslate2"] = fake(1, cuda=["float32", "int8"], **cpu_only)
        assert resolve_runtime("auto", "auto") == ("cuda", "int8")

        # Probe failures hand the decision back to CTranslate2 — the previous
        # behaviour — instead of failing a load that would have worked.
        def broken(*_a, **_k):
            raise RuntimeError("CUDA driver version is insufficient")

        mod = fake(0, **cpu_only)
        mod.get_cuda_device_count = broken
        sys.modules["ctranslate2"] = mod
        assert resolve_runtime("auto", "auto") == ("auto", "default")
        assert resolve_runtime("auto", "int8") == ("auto", "int8")
        mod = fake(0, **cpu_only)
        mod.get_supported_compute_types = broken
        sys.modules["ctranslate2"] = mod
        assert resolve_runtime("cpu", "auto") == ("cpu", "default")
        sys.modules["ctranslate2"] = None  # import fails → nothing resolved
        assert resolve_runtime("auto", "auto") == ("auto", "default")
    finally:
        if previous is None:
            sys.modules.pop("ctranslate2", None)
        else:
            sys.modules["ctranslate2"] = previous


def _hallucination_script_filter():
    """Foreign-script garbage inside a Latin-script dictation is removed and
    the dictation kept (#293): faster-whisper's high-temperature fallback ended
    a German take in `結, hof, 那个, Share, 这 果, …, �`, and all of it was
    pasted. The run goes together with the separators around it — the full
    stop in front included — so no `, ,` is left behind.

    The other half pins what must never be touched: German with umlauts, ß,
    €, typographic quotes and a dash comes back as the very same object, and
    so does a text in a non-Latin language, or a mostly non-Latin one under
    "auto" — that is the speaker's own language, not a hallucination."""
    import unicodedata

    from listen_to_me.hallucination import foreign_share, script_language, strip_foreign_runs

    assert script_language("de") is True and script_language("EN") is True
    assert script_language("zh") is False and script_language("ru") is False
    assert script_language("auto") is None and script_language("") is None
    assert script_language(None) is None

    german = "Ich habe den Pull Request gemergt und das Deployment läuft."
    garbage = "結, hof, 那个, Share, 这 果, 这 ,, 压 ,, 这 ,, ,, " + chr(0xFFFD)
    garbage += " , 这 , ,, ที่นี่ 한국어"  # Thai with its combining vowel signs
    cleaned = strip_foreign_runs(f"{german} {garbage}", "de")
    for ch in cleaned:
        assert not unicodedata.name(ch, "").startswith(("CJK", "THAI", "HANGUL")), cleaned
    assert chr(0xFFFD) not in cleaned and foreign_share(cleaned) == 0.0, cleaned
    assert cleaned == german[:-1] + " hof Share", cleaned  # Latin words are not judged
    assert strip_foreign_runs("Das ist 好 gut.", "de") == "Das ist gut."

    clean = "Die Prüfung läuft, Maß 5 €, „Zitat“ und ‚noch eins‘ – Pull Request deployen."
    assert strip_foreign_runs(clean, "de") is clean
    assert foreign_share(clean) == 0.0
    # Letters Latin text uses although Unicode does not name them LATIN.
    assert foreign_share("5 µm, 1ª, 2º, Oʻzbekiston") == 0.0
    # A Greek letter standing alone is the symbol and a letterlike one a unit
    # sign: stripping either would turn "5 μm" into "5 m". A Greek word is not.
    technical = "Die Schicht ist 5 μm dick, 10 kΩ, 10 k\u2126, 2π r, ΔT = 3 \u212a, x ∈ ℝ."
    assert strip_foreign_runs(technical, "de") is technical
    assert foreign_share(technical) == 0.0
    greek = "Das heißt Ελλάδα auf Griechisch."
    assert strip_foreign_runs(greek, "de") == "Das heißt auf Griechisch."

    chinese = "这是一个测试，好的 ok"
    assert strip_foreign_runs(chinese, "zh") is chinese
    assert strip_foreign_runs(chinese, "auto") is chinese
    assert strip_foreign_runs(chinese, None) is chinese
    assert strip_foreign_runs("Das ist gut 这 果", "auto") == "Das ist gut"  # mostly Latin

    assert foreign_share("") == 0.0 and foreign_share("123 !? €") == 0.0
    assert foreign_share("这这") == 1.0 and foreign_share("ab这这") == 0.5
    assert foreign_share(chr(0xFFFD) + " , ,") == 1.0  # a broken token is no letter of ours
    assert 0.2 < foreign_share(garbage) < 1.0


def _hallucination_segment_drop_reason():
    """Which decoded segments are dropped whole (#293): one largely in a script
    the configured Latin-script language never uses, and one from a window
    sampled at a raised temperature that still compresses beyond
    faster-whisper's own threshold of 2.4 — a repetition loop that survived
    every rung of the fallback ladder — when the segment's own text
    compresses beyond it too. Temperature and ratio are the whole 30-s
    window's, shared by every segment in it, so 239 characters of normal
    German decoded beside 30× "und dann" (a window of 2.61) must survive the
    loop next to them.

    A low avg_logprob is deliberately no reason, at any temperature: for a
    window that failed every rung faster-whisper reports the last rung's
    temperature whatever attempt it kept, so the earlier "sampled and below
    -1.0" rule dropped real, hard-to-hear speech without a trace. Kept as well:
    every segment of a non-Latin or unknown language, and a real sentence with
    one stray ideograph, which is stripped later rather than costing the
    sentence."""
    from listen_to_me.hallucination import _compression_ratio, segment_drop_reason

    garbage = "这 果, 这 ,, 压 ,, hof"
    assert segment_drop_reason(garbage, language="de") == "foreign script"
    assert segment_drop_reason(garbage, language="zh") is None
    assert segment_drop_reason(garbage, language=None) is None
    sentence = "Das Deployment läuft seit heute Morgen."
    assert segment_drop_reason(sentence, language="de") is None
    assert segment_drop_reason("Das Deployment läuft 好 seit heute.", language="de") is None
    loop = " ".join(["und dann"] * 30)
    assert (
        segment_drop_reason(loop, language="de", temperature=0.4, compression_ratio=3.1)
        == "repetition loop after the fallback"
    )
    # One window, two segments: its figures are the loop's doing, and only
    # the loop goes. The ratio is faster-whisper's get_compression_ratio.
    german = (
        "Wir haben heute kurz über den Release-Plan gesprochen, weil der Build am "
        "Montag zweimal fehlgeschlagen ist. Jemand meint, die Pipeline braucht zu "
        "lange und wir sollten die Tests parallel laufen lassen. Danach ging es um "
        "das neue Dashboard."
    )
    assert len(german) == 239
    assert _compression_ratio(german) < 2.4 < _compression_ratio(f"{german} {loop}")
    window = {"language": "de", "temperature": 0.4, "compression_ratio": 2.61}
    assert segment_drop_reason(german, **window) is None
    assert segment_drop_reason(loop, **window) == "repetition loop after the fallback"
    # At temperature 0 the first rung was accepted: nothing was given up on.
    assert segment_drop_reason(loop, language="de", temperature=0.0, compression_ratio=3.1) is None
    assert segment_drop_reason(loop, language="de", temperature=0.4, compression_ratio=2.4) is None
    # Hard-to-hear speech is kept: what the 0.4 rung decoded with avg_logprob
    # -1.4 has an ordinary ratio, and the score is no longer an argument at
    # all, so no caller can drop a segment by it.
    assert (
        segment_drop_reason(sentence, language="de", temperature=0.4, compression_ratio=1.5)
        is None
    )
    try:
        segment_drop_reason(sentence, language="de", temperature=0.4, avg_logprob=-1.4)
        raise AssertionError("avg_logprob must not be a drop criterion any more")
    except TypeError:
        pass
    # faster-whisper's Segment.temperature is Optional: None must not raise,
    # and neither must a malformed field.
    for temperature, ratio in ((None, None), ("x", 9.0), (0.4, "x")):
        assert segment_drop_reason(
            sentence, language="de", temperature=temperature, compression_ratio=ratio
        ) is None
    assert segment_drop_reason("", language="de") is None
    assert segment_drop_reason("  ", language="de", temperature=1.0, compression_ratio=9.0) is None


def _whisper_decode_guards():
    """The faster-whisper decode carries the #293 guards. Every decode passes a
    temperature ladder capped at 0.4 (the default runs to 1.0, where Whisper
    samples random multilingual tokens) and never conditions a window on the
    one before; only the final transcription asks for word timestamps and the
    silence-hallucination threshold, so previews and live typing stay cheap.
    A foreign-script segment never reaches the returned text, nor does a loop
    that survived the whole fallback ladder (a sampled window above the
    compression ratio of 2.4, and the segment's own text above it too) — while
    the normal speech decoded in that same window is kept, and so is a sampled
    low-confidence segment of real speech: the compression ratio decides, not
    the avg_logprob. A stray run inside a kept segment is stripped, and under
    "auto" the language Whisper detected decides the script check — a take
    detected as Chinese keeps its Chinese.

    Runs on a stub model set straight into `_model`: no faster_whisper import,
    no download, and the check asserts it did not import faster_whisper."""
    from types import SimpleNamespace

    from listen_to_me.config import Config
    from listen_to_me.transcriber import (
        _HALLUCINATION_SILENCE_S,
        _TEMPERATURE_FALLBACK,
        Transcriber,
    )

    def segment(end, text, temperature=0.0, avg_logprob=-0.2, compression_ratio=1.4):
        return SimpleNamespace(
            end=end,
            text=text,
            temperature=temperature,
            avg_logprob=avg_logprob,
            compression_ratio=compression_ratio,
        )

    class StubModel:
        def __init__(self, segments, language):
            self.segments, self.language, self.calls = segments, language, []

        def transcribe(self, audio, **kwargs):
            self.calls.append(kwargs)
            return iter(list(self.segments)), SimpleNamespace(language=self.language)

    sentence = " Ich habe den Pull Request gemergt."
    garbage = " 結, hof, 那个, Share, 这 果, 这 ,, 压 ,, " + chr(0xFFFD) + " ,,"
    looped = {"temperature": 0.4, "compression_ratio": 2.61}
    model = StubModel(
        [
            segment(2.0, sentence),
            segment(4.0, garbage, temperature=1.0, avg_logprob=-0.8),
            segment(5.0, " Und dann noch etwas.", temperature=0.4, avg_logprob=-1.4),
            # One window, its figures shared: the loop made them, only it goes.
            segment(5.2, " Jemand meint, die Pipeline braucht zu lange.", **looped),
            segment(5.5, " und dann" * 30, **looped),
            segment(6.5, " Das läuft 这 gut."),
        ],
        "de",
    )
    kept = (
        "Ich habe den Pull Request gemergt. Und dann noch etwas. "
        "Jemand meint, die Pipeline braucht zu lange. Das läuft gut."
    )
    imported_before = "faster_whisper" in sys.modules
    with tempfile.TemporaryDirectory() as tmp:
        cfg = Config(path=Path(tmp) / "config.json")
        cfg["language"] = "de"
        t = Transcriber(cfg)
        t._model, t._key = model, t._current_key()  # "loaded" without a load
        audio = [0.0] * 16000

        assert t.transcribe(audio) == kept
        final = model.calls[-1]
        assert final["temperature"] == _TEMPERATURE_FALLBACK == (0.0, 0.2, 0.4)
        assert final["condition_on_previous_text"] is False
        assert final["word_timestamps"] is True
        assert final["hallucination_silence_threshold"] == _HALLUCINATION_SILENCE_S == 2.0
        assert final["language"] == "de"

        assert t.preview(audio) == kept
        assert t.preview_segments(audio) == [
            (2.0, "Ich habe den Pull Request gemergt."),
            (5.0, "Und dann noch etwas."),
            (5.2, "Jemand meint, die Pipeline braucht zu lange."),
            (6.5, "Das läuft gut."),
        ]
        assert len(model.calls) == 3
        for preview in model.calls[1:]:
            assert preview["temperature"] == _TEMPERATURE_FALLBACK
            assert preview["condition_on_previous_text"] is False
            assert "word_timestamps" not in preview, preview
            assert "hallucination_silence_threshold" not in preview, preview

        # Under "auto" the detected language decides: German drops the Chinese
        # segment, Chinese keeps it — the speaker's language is never garbage.
        cfg["language"] = "auto"
        model.segments = [segment(2.0, sentence), segment(3.0, " 这是一个测试")]
        assert t.transcribe(audio) == "Ich habe den Pull Request gemergt."
        assert model.calls[-1]["language"] is None
        model.language = "zh"
        assert t.transcribe(audio) == "Ich habe den Pull Request gemergt. 这是一个测试"
    assert ("faster_whisper" in sys.modules) == imported_before


def _whisper_prompt_window():
    """faster-whisper is handed only the prompt tail it reads (#293). It keeps
    the last 223 prompt tokens and cuts wherever that falls, so a long term
    list reached the decoder starting on half a term. The decode now passes
    that tail itself, starting on a whole term and counted with the model's
    own tokenizer the way faster-whisper encodes the prompt (" " + prompt) —
    once per prompt and model, never once per take, with the cut logged once.
    A short prompt goes through whole, an empty one as None, and a model
    without a tokenizer, or one whose tokenizer fails, gets the character
    estimate instead of a failed take.

    Runs on a stub model with a fake BPE-like tokenizer set straight into
    `_model`: no faster_whisper import, no download."""
    import logging
    import re
    from types import SimpleNamespace

    from listen_to_me import transcriber as fw
    from listen_to_me.config import Config
    from listen_to_me.prompt_window import prompt_tail

    class FakeTokenizer:
        """The `tokenizers.Tokenizer` surface faster-whisper's model carries:
        every "termNNN," becomes two tokens, " term" and "NNN,", so a cut can
        fall through the middle of a term exactly as BPE's can."""

        def __init__(self):
            self.vocab, self.encoded = [], []

        def encode(self, text, add_special_tokens=True):
            assert add_special_tokens is False
            self.encoded.append(text)
            ids = []
            for piece in re.findall(r"\s*\S{1,4}", text):
                self.vocab.append(piece)
                ids.append(len(self.vocab) - 1)
            return SimpleNamespace(ids=ids)

        def decode(self, ids):
            return "".join(self.vocab[i] for i in ids)

    class BrokenTokenizer(FakeTokenizer):
        def encode(self, text, add_special_tokens=True):
            raise RuntimeError("tokenizer exploded")

    class StubModel:
        def __init__(self):
            self.hf_tokenizer, self.calls = FakeTokenizer(), []

        def transcribe(self, audio, **kwargs):
            self.calls.append(kwargs)
            segment = SimpleNamespace(end=1.0, text=" Hallo.", temperature=0.0)
            return iter([segment]), SimpleNamespace(language="de")

    def term_list(word):
        return ", ".join(f"{word}{i:03d}" for i in range(400)) + ","

    records: list[logging.LogRecord] = []

    class _Capture(logging.Handler):
        def emit(self, record):
            records.append(record)

    handler, saved_level = _Capture(), fw.log.level
    imported_before = "faster_whisper" in sys.modules
    fw.log.addHandler(handler)
    fw.log.setLevel(logging.INFO)
    try:
        with tempfile.TemporaryDirectory() as tmp:
            cfg = Config(path=Path(tmp) / "config.json")
            cfg["language"] = "de"
            prompt = term_list("term")
            cfg["initial_prompt"] = prompt
            t = fw.Transcriber(cfg)
            model = StubModel()
            tokenizer = model.hf_tokenizer
            t._model, t._key = model, t._current_key()  # "loaded" without a load
            audio = [0.0] * 16000

            # 800 tokens; the last 223 start on "288," — the cut term goes.
            expected = ", ".join(f"term{i:03d}" for i in range(289, 400)) + ","
            assert t.transcribe(audio) == "Hallo."
            sent = model.calls[-1]["initial_prompt"]
            assert sent == expected, sent[:40]
            assert expected != prompt_tail(prompt), "the tokenizer, not the estimate, must cut"
            assert tokenizer.encoded == [" " + prompt], tokenizer.encoded[:1]
            # Memoised: the next take and a preview tokenise nothing again.
            t.transcribe(audio)
            assert t.preview(audio) == "Hallo."
            assert [call["initial_prompt"] for call in model.calls[1:]] == [expected, expected]
            assert len(tokenizer.encoded) == 1, len(tokenizer.encoded)
            cuts = [r for r in records if "initial prompt is" in r.getMessage()]
            assert len(cuts) == 1 and cuts[0].levelno == logging.INFO, cuts
            assert "800 tokens" in cuts[0].getMessage(), cuts[0].getMessage()

            # A prompt that fits goes through whole; an empty one as None.
            cfg["initial_prompt"] = "  mergen, ci-radar, contract-manager, "
            t.transcribe(audio)
            assert model.calls[-1]["initial_prompt"] == "mergen, ci-radar, contract-manager,"
            cfg["initial_prompt"] = ""
            t.transcribe(audio)
            assert model.calls[-1]["initial_prompt"] is None
            assert len([r for r in records if "initial prompt is" in r.getMessage()]) == 1

            # No tokenizer, or a failing one: the character estimate.
            model.hf_tokenizer = None
            cfg["initial_prompt"] = other = term_list("word")
            assert t.transcribe(audio) == "Hallo."
            assert model.calls[-1]["initial_prompt"] == prompt_tail(other)
            model.hf_tokenizer = BrokenTokenizer()
            cfg["initial_prompt"] = third = term_list("item")
            assert t.transcribe(audio) == "Hallo."
            assert model.calls[-1]["initial_prompt"] == prompt_tail(third)
    finally:
        fw.log.removeHandler(handler)
        fw.log.setLevel(saved_level)
    assert ("faster_whisper" in sys.modules) == imported_before


# A ~70-s German dictation of ~1500 characters (about 21 a second) with a few
# hesitations in it: what the plausibility check must always let through.
_PLAIN_GERMAN_DICTATION = (
    "Also, ich fasse kurz zusammen, was heute im Team besprochen wurde. Äh, äh, äh, äh, wir "
    "haben zuerst über den Release-Plan für die nächste Woche geredet, weil der Build am Montag "
    "zweimal fehlgeschlagen ist. Jemand meint, dass die Pipeline zu lange braucht und wir die "
    "Tests parallel laufen lassen sollten. Danach ging es um den Pull Request für das neue "
    "Dashboard: Die Kollegen aus dem Vertrieb wünschen sich eine Übersicht über alle offenen "
    "Verträge, sortiert nach Laufzeit und Kunde. Ich habe vorgeschlagen, dass wir zuerst einen "
    "einfachen Prototyp bauen und ihn am Donnerstag zeigen. Außerdem müssen wir noch klären, wer "
    "die Dokumentation übernimmt, denn bisher fühlt sich niemand richtig zuständig. Der Server im "
    "Rechenzentrum hatte letzte Nacht wieder einen Ausfall von etwa zwanzig Minuten, die Ursache "
    "ist noch unklar. Bitte schaut euch die Logs an, falls ihr Zeit habt, und schreibt mir eine "
    "kurze Nachricht. Zum Schluss noch etwas Organisatorisches: Das Sommerfest findet am dritten "
    "Juli statt, die Anmeldung läuft bis Ende des Monats über das Formular im Intranet. Wer ein "
    "Gericht mitbringen möchte, trägt sich bitte in die Liste ein, damit wir nicht fünf "
    "Nudelsalate haben. Ach ja, und die neue Kaffeemaschine in der zweiten Etage funktioniert "
    "endlich wieder, nachdem der Techniker da war. Ich bin ab morgen für zwei Tage auf einer "
    "Schulung in München und nur eingeschränkt erreichbar, dringende Fragen bitte an Sabine. Das "
    "war es von meiner Seite, vielen Dank fürs Zuhören und bis nächste Woche."
)


def _hallucination_implausible_reason():
    """The transcript-level plausibility check (#293): OpenVINO turned 0.5 s
    of audio into 1547 characters of "contract-manager, " — its own prompt in
    a loop — and pasted it. A loop, a verbatim echo of the prompt and more
    characters than anyone speaks in the audio are each named, loop first so
    the echo that is also too long is named for its cause.

    Just as pinned is what passes: a normal 70-s German dictation of ~1500
    characters with "äh, äh, äh, äh" in it, a short real sentence from a
    one-second take, and a few prompt terms dictated in the prompt's order —
    an echo has to be most of the prompt or a long run of it, since a term
    list exists to be dictated. Every false positive here throws a real
    dictation away."""
    from listen_to_me.hallucination import implausible_reason

    prompt = "mergen, ci-radar, contract-manager,"
    loop = ("contract-manager, " * 90)[:1547]
    assert len(loop) == 1547
    for words in (prompt, ""):
        reason = implausible_reason(loop, 0.5, words)
        assert reason == "the same words repeat 86 times", reason
    assert implausible_reason("x y z " * 40, 10.0) == "the same words repeat 40 times"

    assert implausible_reason(prompt, 1.4, prompt) == "it repeats the initial prompt"
    assert implausible_reason("Mergen. CI-Radar, Contract-Manager", 1.4, prompt) == (
        "it repeats the initial prompt"
    )
    # An echo is most of the prompt (4 of 5 words is) or a long run of it.
    longer = "mergen, ci-radar, contract-manager, Kubernetes, Helm"
    assert implausible_reason("ci-radar, contract-manager, Kubernetes, Helm", 1.4, longer) == (
        "it repeats the initial prompt"
    )
    assert implausible_reason("ci-radar, mergen", 1.4, longer) is None  # too few words to tell
    # A few of its terms in its order are what a term list exists for: 3 of 4
    # words, or 3 of 600, is a dictation and must pass.
    said = "Kubernetes, Docker, Helm."
    assert implausible_reason(said, 1.4, "Kubernetes, Docker, Helm, ArgoCD") is None
    catalogue = ", ".join(["Kubernetes", "Docker", "Helm"] + [f"term{i:03d}" for i in range(597)])
    assert implausible_reason(said, 1.4, catalogue) is None
    run = [f"term{i:03d}" for i in range(100, 108)]
    assert implausible_reason(", ".join(run), 3.0, catalogue) == "it repeats the initial prompt"
    assert implausible_reason(", ".join(run[:7]), 3.0, catalogue) is None

    dictation = _PLAIN_GERMAN_DICTATION
    assert 1400 <= len(dictation) <= 1600, len(dictation)
    assert implausible_reason(dictation, 70.0, prompt) is None
    assert implausible_reason("Ja, mach ruhig.", 1.0, prompt) is None
    assert implausible_reason(dictation[:60], 0.5) is None  # the floor for short takes
    hurried = dictation[:400]
    assert implausible_reason(hurried, 2.0) == f"{len(hurried)} characters from 2.0 s of audio"
    assert implausible_reason(hurried, None) is None  # no usable length: not measured
    assert implausible_reason(hurried, float("nan")) is None
    assert implausible_reason("", 0.5, prompt) is None


def _hallucination_prompt_tail():
    """The initial prompt is cut to what Whisper actually reads (#293): only
    its last 223 tokens ever reach the model, so a long term list is handed
    over as its tail — starting on a whole term, never on the half of one the
    cut went through. With the model's tokenizer the cut is exact; without it,
    or when the tokenizer fails, a character estimate stands in, and nothing
    here may raise: a prompt problem must never cost a transcription.

    The estimate is 2.5 characters a token — a de/en technical term list
    measured 2.6 with the real Whisper tokenizer (578 characters = 223
    tokens) — and 2 tokens for every CJK, Kana or Hangul character, which at
    3 characters a token came out at 1334 tokens for a "223-token" Chinese
    list."""
    import re

    from listen_to_me.prompt_window import (
        PROMPT_TOKEN_BUDGET,
        estimate_prompt_tokens,
        prompt_exceeds_window,
        prompt_tail,
    )

    assert prompt_tail("  mergen, ci-radar \n") == "mergen, ci-radar"
    assert prompt_tail("") == "" and prompt_tail(None) == ""
    terms = [f"term{i:03d}" for i in range(400)]
    prompt = ", ".join(terms) + ","
    assert prompt_exceeds_window(prompt) and not prompt_exceeds_window("mergen, ci-radar")
    assert estimate_prompt_tokens("") == 0 and estimate_prompt_tokens(" abcd ") == 2
    assert estimate_prompt_tokens("a" * 578) == 232  # the measured 223 errs high
    assert not prompt_exceeds_window("a" * 557) and prompt_exceeds_window("a" * 558)
    assert estimate_prompt_tokens("这是一个测试") == 12
    assert estimate_prompt_tokens("한국어") == 6 and estimate_prompt_tokens("カタカナ") == 8
    assert estimate_prompt_tokens("Kubernetes 集群") == 9  # 11 / 2.5 + 2 × 2
    assert estimate_prompt_tokens("Größe, Zürich, café") == 8  # Latin letters are not dense

    tail = prompt_tail(prompt)  # the character estimate
    assert prompt.endswith(tail) and tail.endswith("term399,"), tail
    assert tail.split(", ")[0] in terms, tail[:20]
    assert estimate_prompt_tokens(tail) <= PROMPT_TOKEN_BUDGET, len(tail)
    # A cut right on a boundary keeps that first term; one a character later
    # drops the fragment it leaves (budget 3: 7 characters fit).
    assert prompt_tail("x" * 20 + ", ab, efg", budget=3) == "ab, efg"
    assert prompt_tail("x" * 20 + ", zab, efg", budget=3) == "efg"
    # A dense list is cut by the same estimate, so its tail is about 150
    # characters, not the 557 a Latin list gets.
    cjk_terms = [chr(0x4E00 + 2 * k) + chr(0x4E01 + 2 * k) for k in range(300)]
    cjk = "，".join(cjk_terms)
    cjk_tail = prompt_tail(cjk)
    assert cjk.endswith(cjk_tail) and cjk_tail.split("，")[0] in cjk_terms, cjk_tail[:10]
    assert estimate_prompt_tokens(cjk_tail) <= PROMPT_TOKEN_BUDGET and len(cjk_tail) < 160

    # A fake whitespace tokenizer that splits every term in two, the way BPE
    # splits a word: the last 9 tokens start on the second half of term395.
    vocab = []

    def encode(text):
        ids = []
        for piece in re.findall(r"\s*\S{1,4}", text):
            vocab.append(piece)
            ids.append(len(vocab) - 1)
        return ids

    def decode(ids):
        return "".join(vocab[i] for i in ids)

    assert decode(encode(prompt)) == prompt
    assert prompt_tail(prompt, budget=9, encode=encode, decode=decode) == (
        "term396, term397, term398, term399,"
    )
    assert prompt_tail("mergen, ci-radar", budget=9, encode=encode, decode=decode) == (
        "mergen, ci-radar"  # fits by the tokenizer's own count
    )

    def broken(_text):
        raise RuntimeError("tokenizer exploded")

    assert prompt_tail(prompt, encode=broken, decode=decode) == tail
    assert prompt_tail(prompt, encode=encode, decode=lambda ids: None) == tail


def _hallucination_speech_bounds():
    """Where speech starts and ends in a take, from per-frame levels — what
    trimming the silence Whisper fills with invented text rests on (#293).
    Plain lists, so the light run covers it: a level counts from 5 % of the
    take's 90th-percentile frame but never below the floor, so room noise
    alone has no speech at all — and one key click far louder than quiet
    speech no longer sets a bar the whole dictation stays under. trim_silence
    hands back the very same audio whenever it has nothing to trim or cannot
    run (no numpy on the CI runner)."""
    from listen_to_me.silence_trim import speech_bounds, trim_silence

    assert speech_bounds([]) is None
    assert speech_bounds([0.0, 0.001, 0.002]) is None  # below the floor: no speech
    assert speech_bounds([0.0, 0.001, 0.2, 0.5, 0.1, 0.0, 0.001]) == (2, 4)
    assert speech_bounds([0.0005, 0.004, 0.01, 0.0005]) == (1, 2)  # a quiet speaker
    assert speech_bounds([0.1, 0.5, 0.2], relative=0.5) == (1, 1)
    assert speech_bounds([0.5]) == (0, 0)
    assert speech_bounds([0.0, float("nan"), 0.3]) == (2, 2)
    # A 30-ms hotkey click at 0.6, then 3 s of quiet speech at 0.02: judged by
    # the loudest frame the bar was 0.03 and only the click counted.
    clicked = [0.001] * 6 + [0.6] + [0.001] * 10 + [0.02] * 100 + [0.001] * 17
    assert speech_bounds(clicked) == (6, 116)
    silent = [0.0] * 1600
    assert trim_silence(silent, 16000) is silent


def _hallucination_trim_silence():
    """trim_silence cuts the silence around a take down to its pad and no
    further (#293): Whisper invents text in silence, while a cut into the
    speech itself would lose a soft onset or a trailing consonant. The light
    run cannot see the cut (no numpy there), so this pins the slicing itself
    in the full self-test: one second of speech in five comes back as that
    second plus 0.3 s on each side, rounded out to whole 30-ms frames."""
    import numpy as np

    from listen_to_me.audio import SAMPLE_RATE
    from listen_to_me.silence_trim import trim_silence

    audio = np.zeros(5 * SAMPLE_RATE, dtype="float32")
    audio[2 * SAMPLE_RATE : 3 * SAMPLE_RATE] = 0.3
    trimmed = trim_silence(audio, SAMPLE_RATE)
    frame, pad = int(SAMPLE_RATE * 0.03), int(SAMPLE_RATE * 0.3)
    start = 2 * SAMPLE_RATE // frame * frame - pad
    assert np.array_equal(trimmed, audio[start : start + len(trimmed)]), start
    lead = int(np.flatnonzero(trimmed)[0])
    tail = len(trimmed) - 1 - int(np.flatnonzero(trimmed)[-1])
    assert pad <= lead < pad + frame and pad <= tail < pad + frame, (lead, tail)
    loud = np.full(SAMPLE_RATE, 0.3, dtype="float32")
    assert trim_silence(loud, SAMPLE_RATE) is loud  # nothing to trim
    assert trim_silence(np.zeros((4, 2), dtype="float32"), SAMPLE_RATE).shape == (4, 2)


def _openvino_pipeline_properties():
    """The OpenVINO compile cache is requested for the GPU/NPU only, lives
    under the custom model folder when one is set (the config dir otherwise),
    and an uncreatable cache dir degrades to no properties instead of raising.
    Pure path logic — openvino stays unimported."""
    from listen_to_me.openvino_models import _pipeline_properties

    assert _pipeline_properties("CPU", None) == {}
    with tempfile.TemporaryDirectory() as tmp:
        props = _pipeline_properties("GPU", tmp)
        cache = Path(props["CACHE_DIR"])
        assert cache.is_dir() and cache.parent == Path(tmp) and cache.name == "openvino-cache"
        assert _pipeline_properties("NPU", tmp)["CACHE_DIR"] == str(cache)
        # A file where the cache dir should go → mkdir fails → no properties.
        blocker = Path(tmp) / "blocked"
        blocker.write_text("not a directory")
        assert _pipeline_properties("GPU", blocker) == {}


def _config_redacts_secrets_in_warnings():
    """An unusable value under a credential key is reported by type and length
    only. `_coerce` logs the stored value verbatim so a hand-edit can be found
    in the log — under `assistant.api_key` that verbatim value IS the secret
    (or a mangled attempt at one), copied into a world-readable log file."""
    import json
    import logging

    from listen_to_me import config
    from listen_to_me.config import DEFAULTS, Config

    records: list[str] = []

    class _Capture(logging.Handler):
        def emit(self, record):
            records.append(record.getMessage())

    handler = _Capture()
    config.log.addHandler(handler)
    try:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "config.json"
            path.write_text(
                json.dumps({"assistant": {"api_key": ["sk-live-SECRET-VALUE"], "timeout": "abc"}}),
                encoding="utf-8",
            )
            cfg = Config(path=path)
    finally:
        config.log.removeHandler(handler)
    assert cfg["assistant"]["api_key"] == DEFAULTS["assistant"]["api_key"]
    assert "SECRET-VALUE" not in "\n".join(records), records
    assert any("api_key" in m and "list" in m for m in records), records
    # Not a blanket rule: a harmless key still names its value, which is what
    # makes the warning actionable for every other hand-edit.
    assert any("timeout" in m and "'abc'" in m for m in records), records
    for key in ("api_key", "auth_token", "client_secret", "Password", "hf_token"):
        assert config._is_sensitive_key(key), key
    assert not config._is_sensitive_key("max_seconds")


def _config_clamps_out_of_range_values():
    """A stored number outside the range the Settings page offers is clamped
    where it is consumed — once per key in the log — instead of failing later:
    `"max_seconds": 1e9` grew the recorder's chunk list without bound,
    `"timeout": 0` raised inside urllib3 on every dictation. The assistant is
    exercised through a faked `requests` (absent in the light CI env) — the same
    fake also covers the bounds around its response body, since the clamped
    timeout is what they are measured against."""
    import logging
    import time
    import types

    from listen_to_me import assistant, config
    from listen_to_me.config import clamp_setting

    records: list[str] = []

    class _Capture(logging.Handler):
        def emit(self, record):
            records.append(record.getMessage())

    handler = _Capture()
    config.log.addHandler(handler)
    for key in ("selftest.max", "selftest.temp", "assistant.timeout", "assistant.temperature"):
        config._clamp_warned.discard(key)
    try:
        assert clamp_setting("selftest.max", 1e9, 10, 3600) == 3600
        assert clamp_setting("selftest.max", 3, 10, 3600) == 10
        assert clamp_setting("selftest.max", 300, 10, 3600) == 300
        assert clamp_setting("selftest.temp", 7, 0.0, 2.0) == 2.0
        assert clamp_setting("selftest.temp", -1, 0.0, 2.0) == 0.0
        # Not comparable: untouched and unreported — the consumer's own
        # conversion is what says so.
        assert clamp_setting("selftest.text", "abc", 5, 600) == "abc"
        assert [m for m in records if "selftest.max" in m and "3600" in m], records
        assert len([m for m in records if "selftest.max" in m]) == 1, "once per key"
        assert not [m for m in records if "selftest.text" in m]

        sent: list[dict] = []
        reads: list[int] = []  # socket reads per response, newest last
        trickle = [0]  # bytes per read; 0 = the default 10
        body = b'{"choices": [{"message": {"content": "refined"}}]}'

        class _Response:
            def raise_for_status(self):
                pass

            def __init__(self):
                # The reader takes the body from `raw.read1` — what one socket
                # read delivered — not from `iter_content`, which only hands a
                # chunk over once it is full (#489). At most 10 bytes a read,
                # so the size cap and the deadline are both checked more than
                # once per response.
                left = [body]
                reads.append(0)

                def read1(amt, decode_content=None):
                    reads[-1] += 1
                    piece = left[0][: min(amt, trickle[0] or 10)]
                    left[0] = left[0][len(piece) :]
                    return piece

                self.raw = types.SimpleNamespace(read1=read1)

            def close(self):
                pass

        def _post(url, json=None, headers=None, timeout=None, verify=None, stream=None):
            sent.append(
                {"url": url, "payload": json, "timeout": timeout, "stream": stream,
                 "headers": headers}
            )
            return _Response()

        fake = types.ModuleType("requests")
        fake.post = _post
        saved = sys.modules.get("requests")
        sys.modules["requests"] = fake
        try:
            acfg = {
                "base_url": "http://localhost:11434/v1",
                "model": "llama3.2",
                "system_prompt": "fix it",
                "temperature": 9,
                "timeout": 0,
            }
            assert assistant.refine("hello", acfg) == "refined"
            assert sent[0]["timeout"] == 5.0, sent
            assert sent[0]["payload"]["temperature"] == 2.0, sent
            assert isinstance(sent[0]["timeout"], float)
            # Streamed, or neither the size cap nor the wall clock below can
            # apply — requests would have buffered the whole body already.
            assert sent[0]["stream"] is True, sent
            # The URL is built from the value config_problem() accepted, i.e.
            # stripped: surrounding whitespace in a hand-edited config must not
            # end up inside the request URL.
            assert sent[0]["url"] == "http://localhost:11434/v1/chat/completions", sent
            assistant.refine("hello", {**acfg, "base_url": "  http://localhost:11434/v1/ \n"})
            assert sent[-1]["url"] == "http://localhost:11434/v1/chat/completions", sent
            # A body that never stops is refused instead of parking the
            # `process` worker (and with it App.state) forever.
            body = b"x" * (assistant._MAX_RESPONSE_BYTES + 1)
            try:
                assistant.refine("hello", acfg)
            except assistant.AssistantError as exc:
                assert "exceeded" in str(exc), exc
            else:
                raise AssertionError("refine accepted an unbounded response body")
            # BR-01 (#489): a reply that arrives one byte per read is given
            # up on at the deadline. Read through `iter_content` it never was:
            # that call returns only once its chunk is full, so the whole
            # trickle sat inside one call and a 5 s timeout took minutes. The
            # clock is faked — one second per look at it — so the check needs
            # no real waiting: the 5 s the clamp allows are over after a
            # handful of one-byte reads, long before the body is.
            body = b'{"choices": [{"message": {"content": "' + b"x" * 400 + b'"}}]}'
            trickle[0] = 1
            ticks = iter(range(10_000))
            real_time = assistant.time
            assistant.time = types.SimpleNamespace(monotonic=lambda: float(next(ticks)))
            try:
                assistant.refine("hello", acfg)
            except assistant.AssistantError as exc:
                assert "in time" in str(exc), exc
            else:
                raise AssertionError("a trickling response outlived the timeout")
            finally:
                assistant.time = real_time
                trickle[0] = 0
            assert reads[-1] < 20, f"the deadline was only noticed after {reads[-1]} reads"
            # Asked for uncompressed: while decompressing, urllib3 loops inside
            # one read and the deadline above is not looked at.
            assert sent[-1]["headers"]["Accept-Encoding"] == "identity", sent[-1]
            # urllib3 older than 2.2 has no `read1`, and requests still
            # accepts it: the body is then read the old way, not refused with
            # an AttributeError on every take.
            body = b'{"choices": [{"message": {"content": "refined"}}]}'

            real_response = _Response
            _Response = type(  # noqa: F811 — the stand-in _post hands out
                "_Response",
                (),
                {
                    "raw": object(),
                    "raise_for_status": lambda self: None,
                    "iter_content": lambda self, size: iter((body,)),
                    "close": lambda self: None,
                },
            )
            try:
                assert assistant.refine("hello", acfg) == "refined"
            finally:
                _Response = real_response
            # A read urllib3 itself gives up on is the timeout it is, and a
            # body that breaks off is named as that — not a connection-pool
            # repr in the notification. Only where urllib3 is installed (the
            # light CI run has no requests, hence none of its transport).
            try:
                from urllib3.exceptions import ProtocolError, ReadTimeoutError
            except ImportError:
                ProtocolError = ReadTimeoutError = None
            if ReadTimeoutError is not None:
                for error, wording in (
                    (ReadTimeoutError(None, "http://x", "Read timed out."), "in time"),
                    (ProtocolError("Connection broken"), "broke off"),
                ):

                    def _failing(amt, decode_content=None, error=error):
                        raise error

                    try:
                        assistant._read_body(
                            types.SimpleNamespace(raw=types.SimpleNamespace(read1=_failing)),
                            time.monotonic() + 60,
                        )
                    except assistant.AssistantError as exc:
                        assert wording in str(exc), exc
                    else:
                        raise AssertionError("a transport error was swallowed")
            # A body that is not JSON at all names the assistant, not urllib3.
            body = b"<html>502 Bad Gateway</html>"
            try:
                assistant.refine("hello", acfg)
            except assistant.AssistantError as exc:
                assert "did not return JSON" in str(exc), exc
            else:
                raise AssertionError("refine accepted a non-JSON response")
        finally:
            if saved is None:
                sys.modules.pop("requests", None)
            else:
                sys.modules["requests"] = saved
        assert [m for m in records if "assistant.timeout" in m], records
        assert [m for m in records if "assistant.temperature" in m], records
    finally:
        config.log.removeHandler(handler)


def _mute_targets_are_validated():
    """A malformed mute target costs itself, not the feature. The targets list
    is stored wholesale (no `_coerce` inside it), and `"hotkey": 120` in ONE
    target used to raise on `.strip()` for every state change — so no target
    muted at all, with nothing but a stack trace in the log. Each broken entry
    is skipped with one warning, and the user hears about it once."""
    import logging

    from listen_to_me import integrations
    from listen_to_me.config import Config
    from listen_to_me.integrations import MuteIntegrations, target_problem

    good = {"name": "Discord", "enabled": True, "mode": "toggle", "hotkey": "<ctrl>+<shift>+m"}
    assert target_problem(good) is None
    assert target_problem({**good, "mode": "hold"}) is None
    for broken in (
        {**good, "hotkey": 120},
        {**good, "mode": "sometimes"},
        {**good, "mode": None},
        {**good, "enabled": "yes"},
        {**good, "enabled": 1},
        {**good, "name": 7},
        "Discord",
        None,
    ):
        assert target_problem(broken), f"accepted {broken!r}"

    records: list[str] = []

    class _Capture(logging.Handler):
        def emit(self, record):
            records.append(record.getMessage())

    notices: list[str] = []
    handler = _Capture()
    integrations.log.addHandler(handler)
    try:
        with tempfile.TemporaryDirectory() as tmp:
            cfg = Config(path=Path(tmp) / "config.json")
            cfg["integrations"]["mute_while_recording"] = True
            cfg["integrations"]["targets"] = [
                {**good, "hotkey": 120},  # the AttributeError case
                good,
                {**good, "name": "Zoom", "enabled": "yes"},
                {**good, "name": "Slack", "enabled": False, "hotkey": None},  # off: nobody's business
                "OBS",
                {**good, "name": "Teams", "hotkey": "   "},  # no keybind: nothing to send, no complaint
            ]
            mute = MuteIntegrations(cfg, notify=notices.append)
            assert mute._active_targets() == [good]
            assert mute._active_targets() == [good]  # a second read: same answer, no second report
            cfg["integrations"]["targets"] = "Discord"  # not even a list
            assert mute._active_targets() == []
    finally:
        integrations.log.removeHandler(handler)
    warnings = [m for m in records if "malformed" in m]
    assert len(warnings) == 3, warnings
    assert any("#1 (Discord)" in m and '"hotkey"' in m for m in warnings), warnings
    assert len(notices) == 1 and "Settings → Integrations" in notices[0], notices


def _mute_keybind_hold_mode_guard():
    """A toggle-mode mute keybind is not tapped while a hold-mode recording
    hotkey with modifiers is held — it would end the recording or reach the
    target widened. A tap presses AND releases its whole chord while the hotkey
    is still down: the shipped defaults (Ctrl+Alt+Space, Discord's
    Ctrl+Shift+M) share Ctrl, so the tap's Ctrl release hits the app's own hold
    listener and the take ends a second after it started; a chord sharing no
    key is delivered as Ctrl+Alt+<chord>. Hold-mode targets only press at start
    and release after the take, so they keep working. The decision is a pure
    function; the worker body runs against a faked pynput."""
    import enum
    import types

    from listen_to_me.config import Config
    from listen_to_me.integrations import MuteIntegrations, _hold_mode_skip_reason as reason

    ctrl, alt, shift, space, m, f9 = "ctrl", "alt", "shift", "space", "m", "f9"
    default = {ctrl, alt, space}
    assert reason(default, True, [ctrl, shift, m], "toggle"), "shared Ctrl: the release ends the take"
    assert reason(default, True, [shift, m], "toggle"), "no shared key, but tapped under Ctrl+Alt"
    assert reason({f9}, False, [ctrl, shift, m], "toggle") is None, "the recommended setup"
    assert reason({f9}, False, [ctrl, f9], "toggle"), "shares F9 with a modifier-free hotkey"
    assert reason(default, True, [ctrl, shift, m], "hold") is None, "hold targets keep working"
    assert reason(default, True, [shift, m], "hold") is None

    class _KeyCode:
        def __init__(self, vk=None, char=None):
            self.vk, self.char = vk, char

        @classmethod
        def from_vk(cls, vk):
            return cls(vk=vk)

        def __eq__(self, other):
            return isinstance(other, _KeyCode) and (self.vk, self.char) == (other.vk, other.char)

        def __hash__(self):
            return hash((self.vk, self.char))

        def __repr__(self):
            return f"KeyCode(vk={self.vk}, char={self.char!r})"

    class _Key(enum.Enum):
        ctrl = _KeyCode(vk=0xA2)
        alt = _KeyCode(vk=0xA4)
        shift = _KeyCode(vk=0xA0)
        space = _KeyCode(vk=0x20)
        f9 = _KeyCode(vk=0x78)

    class _HotKey:
        @staticmethod
        def parse(combo):
            keys = []
            for token in combo.split("+"):
                token = token.strip()
                if token.startswith("<") and token.endswith(">"):
                    if not hasattr(_Key, token[1:-1]):
                        raise ValueError(token)
                    keys.append(getattr(_Key, token[1:-1]))
                elif len(token) == 1:
                    keys.append(_KeyCode(char=token))
                else:
                    raise ValueError(token)
            return keys

    events: list = []

    class _Controller:
        def press(self, key):
            events.append(("press", key))

        def release(self, key):
            events.append(("release", key))

    keyboard = types.ModuleType("pynput.keyboard")
    keyboard.Controller, keyboard.HotKey, keyboard.Key, keyboard.KeyCode = (
        _Controller, _HotKey, _Key, _KeyCode,
    )
    pynput = types.ModuleType("pynput")
    pynput.keyboard = keyboard
    saved = {name: sys.modules.get(name) for name in ("pynput", "pynput.keyboard")}
    sys.modules["pynput"], sys.modules["pynput.keyboard"] = pynput, keyboard

    def pressed():
        return [key for kind, key in events if kind == "press"]

    def activate(mute, targets):
        events.clear()
        mute.reset()  # synchronous: releases a previous run's keys
        with mute._lock:
            generation = mute._bump()
        events.clear()
        mute._activate(generation, targets)

    notices: list[str] = []
    try:
        with tempfile.TemporaryDirectory() as tmp:
            cfg = Config(path=Path(tmp) / "config.json")
            cfg["hotkey_mode"] = "hold"  # with the default <ctrl>+<alt>+<space>
            cfg["integrations"]["mute_while_recording"] = True
            cfg["integrations"]["targets"] = [
                {"name": "Discord", "enabled": True, "mode": "toggle", "hotkey": "<ctrl>+<shift>+m"},
                {"name": "Zoom", "enabled": True, "mode": "toggle", "hotkey": "<shift>+a"},
                {"name": "OBS", "enabled": True, "mode": "hold", "hotkey": "<shift>+<f9>"},
            ]
            mute = MuteIntegrations(cfg, notify=notices.append)
            targets = mute._active_targets()
            assert len(targets) == 3

            activate(mute, targets)
            assert pressed() == [_Key.shift, _Key.f9], events  # the hold target, nothing else
            assert not [e for e in events if e[0] == "release"], "nothing may be tapped"
            assert mute._toggles == [] and len(mute._held) == 2
            assert len(notices) == 2, notices
            for notice, name in zip(notices, ("Discord", "Zoom")):
                assert notice.startswith(f"Mute for {name} is skipped in hold mode"), notice
                assert "<f9>" in notice and "toggle mode" in notice, notice
            assert "shares keys" in notices[0] and "modifier keys are held" in notices[1], notices

            activate(mute, targets)  # the next take: skipped again, said once
            assert pressed() == [_Key.shift, _Key.f9]
            assert len(notices) == 2, "the notification must not repeat per take"

            # Toggle mode releases the hotkey before the keybind goes out — no guard.
            cfg["hotkey_mode"] = "toggle"
            activate(mute, targets)
            assert len(mute._toggles) == 2 and ("release", _Key.ctrl) in events, events

            # Hold mode with a modifier-free hotkey: the chords go out as configured.
            cfg["hotkey_mode"], cfg["hotkey"] = "hold", "<f9>"
            activate(mute, targets)
            assert len(mute._toggles) == 2 and len(mute._held) == 2, events
            assert len(notices) == 2
            mute.reset()
    finally:
        for name, module in saved.items():
            if module is None:
                sys.modules.pop(name, None)
            else:
                sys.modules[name] = module


def _injector_waits_for_quiet_modifiers():
    """Ctrl+V and simulated typing wait for the stop-hotkey chord to be let go,
    like every other injection path already did — and refuse rather than send
    a chord the held keys would corrupt (Ctrl+Alt+V pastes nothing, typed text
    under Ctrl is shortcuts). The transcript stays on the clipboard for the
    caller's "press Ctrl+V" message, unless `clipboard_copy = "off"` promised
    it would not. pynput and pyperclip are faked (no X display on CI)."""
    import contextlib
    import threading
    import time
    import types

    from listen_to_me import injector
    from listen_to_me.injector import Injector, ModifierHeldError, wait_for_quiet_modifiers

    events: list = []

    class _Controller:
        def press(self, key):
            events.append(("press", key))

        def release(self, key):
            events.append(("release", key))

        def type(self, text):
            events.append(("type", text))

        @contextlib.contextmanager
        def pressed(self, *keys):
            for key in keys:
                self.press(key)
            try:
                yield
            finally:
                for key in reversed(keys):
                    self.release(key)

    class _Clipboard:
        stored = "before"

        def copy(self, text):
            self.stored = text

        def paste(self):
            return self.stored

    keyboard = types.ModuleType("pynput.keyboard")
    keyboard.Controller = _Controller
    keyboard.Key = types.SimpleNamespace(ctrl="ctrl", cmd="cmd")
    pynput = types.ModuleType("pynput")
    pynput.keyboard = keyboard
    clip = _Clipboard()
    saved = {name: sys.modules.get(name) for name in ("pynput", "pynput.keyboard", "pyperclip")}
    sys.modules.update({"pynput": pynput, "pynput.keyboard": keyboard, "pyperclip": clip})
    original_down = injector.modifiers_down
    original_timeout = injector._INSERT_SETTLE_TIMEOUT_S
    cfg = {
        "injection_mode": "paste",
        "restore_clipboard": True,
        "clipboard_copy": "on_failure",
        "append_space": False,
        "drop_final_period": False,
    }

    def refused(config, text="hello"):
        try:
            Injector(config).insert(text)
        except ModifierHeldError:
            return True
        return False

    try:
        injector._INSERT_SETTLE_TIMEOUT_S = 0.05
        injector.modifiers_down = lambda: True
        # Held past the timeout: no chord, no typing fallback (it would run into
        # the same key), and the transcript is left for the recovery message.
        assert refused(cfg), "a chord was sent under a held modifier"
        assert events == [], events
        assert clip.stored == "hello", "the transcript must stay on the clipboard"
        clip.stored = "before"
        assert refused({**cfg, "clipboard_copy": "off"})
        assert clip.stored == "before", '"off" promises dictated text never lingers'
        assert refused({**cfg, "injection_mode": "type"})
        assert events == [], "typing under a held modifier is shortcuts, not text"

        # Let go in time: the chord goes out and the old content is put back.
        injector._INSERT_SETTLE_TIMEOUT_S = 2.0
        held = [True]
        injector.modifiers_down = lambda: held[0]
        threading.Timer(0.02, lambda: held.__setitem__(0, False)).start()
        clip.stored = "before"
        assert Injector(cfg).insert("hello") is False  # restored → not on the clipboard
        modifier = "cmd" if sys.platform == "darwin" else "ctrl"
        assert events[:2] == [("press", modifier), ("press", "v")], events
        assert clip.stored == "before"

        # A quiet keyboard (and every non-Windows run) waits not at all.
        injector.modifiers_down = lambda: False
        started = time.monotonic()
        assert wait_for_quiet_modifiers(5.0) is True
        assert time.monotonic() - started < 0.05
    finally:
        injector.modifiers_down = original_down
        injector._INSERT_SETTLE_TIMEOUT_S = original_timeout
        for name, module in saved.items():
            if module is None:
                sys.modules.pop(name, None)
            else:
                sys.modules[name] = module


def _updater_caps_the_download_size():
    """A release download is bounded by the size the API reported (plus slack)
    or by a hard ceiling: a body that announces more is refused before the
    first byte, one that keeps streaming past the cap is cut off — and the
    partial file is gone either way, so a misbehaving server or proxy cannot
    fill the disk next to the running exe. requests is faked (light CI env)."""
    import types

    from listen_to_me import updater

    asset_url = "https://github.com/fo0/listen-to-me/releases/download/v1/ListenToMe.exe"
    responses: list = []

    class _Response:
        def __init__(self, headers, chunks):
            self.headers, self.chunks, self.url = headers, chunks, asset_url

        def __enter__(self):
            return self

        def __exit__(self, *exc_info):
            return False

        def raise_for_status(self):
            pass

        def iter_content(self, chunk_size=0):
            return iter(self.chunks)

    fake = types.ModuleType("requests")
    fake.get = lambda url, **kwargs: responses.pop(0)
    fake.exceptions = types.SimpleNamespace(SSLError=type("SSLError", (Exception,), {}))
    saved = sys.modules.get("requests")
    sys.modules["requests"] = fake
    try:
        with tempfile.TemporaryDirectory() as tmp:
            dest = Path(tmp) / "asset.exe"
            responses.append(_Response({"Content-Length": "2000"}, [b"x" * 2000]))
            try:
                updater.download_asset(asset_url, dest, max_bytes=1000)
                raise AssertionError("an oversized Content-Length was accepted")
            except ValueError as exc:
                assert "2000" in str(exc) and "1000" in str(exc), exc
            assert not dest.exists(), "nothing may be written for a refused download"

            responses.append(_Response({}, [b"x" * 600, b"x" * 600]))  # no Content-Length
            try:
                updater.download_asset(asset_url, dest, max_bytes=1000)
                raise AssertionError("a body streaming past the cap was accepted")
            except ValueError:
                pass
            assert not dest.exists(), "the partial file must be removed"

            responses.append(_Response({"Content-Length": "12"}, [b"listen-to-me"]))
            cap = updater.download_cap(12)
            assert updater.download_asset(asset_url, dest, max_bytes=cap) == dest
            assert dest.read_bytes() == b"listen-to-me"
    finally:
        if saved is None:
            sys.modules.pop("requests", None)
        else:
            sys.modules["requests"] = saved
    assert updater.download_cap(1000) == 1050
    for unusable in (None, 0, -5, "x"):
        assert updater.download_cap(unusable) == updater._MAX_DOWNLOAD_BYTES, unusable
    assert issubclass(updater.DownloadTooLarge, ValueError)  # existing callers catch that


def _recorder_counts_dropped_buffers():
    """PortAudio's input-overflow status means frames the device produced were
    lost — words missing from the transcript with no trace but a DEBUG line.
    One WARNING per take, a count the caller can name next to an empty
    transcript, and a fresh count for the next take. sounddevice is faked and
    the buffers are stand-ins, so this runs without numpy or a microphone."""
    import logging
    import sys as _sys
    import types

    from listen_to_me import audio
    from listen_to_me.audio import Recorder

    class _Stream:
        def __init__(self, callback=None, **_kwargs):
            self.callback = callback

        def start(self):
            pass

        def stop(self):
            pass

        def close(self):
            pass

    class _Buffer:  # what the callback keeps: anything with .copy()
        def copy(self):
            return self

    class _Status:
        def __bool__(self):
            return True

        def __str__(self):
            return "input overflow"

    records: list[logging.LogRecord] = []

    class _Capture(logging.Handler):
        def emit(self, record):
            records.append(record)

    opened: list[_Stream] = []

    def _input_stream(**kwargs):
        stream = _Stream(**kwargs)
        opened.append(stream)
        return stream

    fake = types.ModuleType("sounddevice")
    fake.InputStream = _input_stream
    fake.CallbackStop = RuntimeError
    previous = _sys.modules.get("sounddevice")
    _sys.modules["sounddevice"] = fake
    handler = _Capture()
    audio.log.addHandler(handler)
    try:
        recorder = Recorder()
        assert recorder.dropped_buffers == 0
        recorder.start(max_seconds=30)
        callback = opened[-1].callback
        callback(_Buffer(), 160, None, None)  # a clean buffer counts nothing
        for _ in range(3):
            callback(_Buffer(), 160, None, _Status())
        assert recorder.dropped_buffers == 3
        warnings = [r for r in records if r.levelno == logging.WARNING and "dropped" in r.getMessage()]
        assert len(warnings) == 1, [r.getMessage() for r in records]
        assert "input overflow" in warnings[0].getMessage()
        recorder._stream = None  # the fake stream holds nothing; skip stop()'s numpy path
        recorder._chunks = []
        assert recorder.dropped_buffers == 3, "the count must survive until the next take"
        recorder.start(max_seconds=30)
        assert recorder.dropped_buffers == 0, "start() must reset the count"
        callback = opened[-1].callback
        callback(_Buffer(), 160, None, _Status())
        assert len([r for r in records if r.levelno == logging.WARNING]) == 2, "one per take"
        recorder._stream = None
        recorder._chunks = []
        # The memory backstop: a cap above the Settings maximum is held there.
        recorder.start(max_seconds=10**9)
        assert recorder._max_frames == audio.MAX_RECORDING_SECONDS * audio.SAMPLE_RATE
        recorder._stream = None
        recorder._chunks = []
    finally:
        audio.log.removeHandler(handler)
        if previous is None:
            del _sys.modules["sounddevice"]
        else:
            _sys.modules["sounddevice"] = previous


def _openvino_backend_logic():
    """The OpenVINO backend maps model presets to the pre-converted Hugging
    Face repos, refuses the presets that have no OpenVINO conversion, is picked
    by the backend factory, and mirrors the session CPU fallback — all without
    importing openvino/openvino_genai (they stay lazy)."""
    from listen_to_me.config import Config
    from listen_to_me.transcriber import Transcriber, create_transcriber
    from listen_to_me.openvino_models import openvino_model_repo
    from listen_to_me.transcriber_openvino import OpenVinoTranscriber

    assert openvino_model_repo("small", "int8") == "OpenVINO/whisper-small-int8-ov"
    assert (
        openvino_model_repo("large-v3-turbo", "fp16") == "OpenVINO/whisper-large-v3-turbo-fp16-ov"
    )
    assert openvino_model_repo("distil-large-v3", "int8") == "OpenVINO/distil-whisper-large-v3-int8-ov"
    assert openvino_model_repo("base.en", "int4") == "OpenVINO/whisper-base.en-int4-ov"
    assert openvino_model_repo("Someone/custom-ov", "int8") == "Someone/custom-ov"  # verbatim
    from listen_to_me.choices import (
        GERMAN_TURBO_CT2,
        MODEL_CHOICES,
        models_for_backend,
        openvino_alternative,
        openvino_supports_model,
    )

    # Every preset the backend refuses names the model that replaces it, and
    # the replacement itself is one the backend accepts — the message used to
    # send the user to faster-whisper instead, which on an Intel machine with
    # no NVIDIA GPU is the wrong half of the pair to change (#112).
    for preset in ("distil-small.en", "distil-medium.en", "distil-large-v3.5", GERMAN_TURBO_CT2):
        assert not openvino_supports_model(preset)
        alternative = openvino_alternative(preset)
        assert openvino_supports_model(alternative)
        assert openvino_model_repo(alternative, "int8").startswith("OpenVINO/")
        try:
            # The German CT2 preset must not fall into the verbatim repo-id branch.
            openvino_model_repo(preset, "int8")
            raise AssertionError(f"expected ValueError for {preset!r} — no OpenVINO conversion")
        except ValueError as exc:
            assert alternative in str(exc), str(exc)

    # What the dropdowns offer per backend: everything for the CT2 backends,
    # only the convertible presets for OpenVINO.
    assert models_for_backend("faster-whisper") == list(MODEL_CHOICES)
    assert all(openvino_supports_model(m) for m, _ in models_for_backend("openvino"))
    assert len(models_for_backend("openvino")) == len(MODEL_CHOICES) - 4
    # A custom id stays allowed: it may well be an OpenVINO IR repo, and the
    # format pre-check below is what decides that.
    assert openvino_supports_model("Someone/custom-ov")

    # Format pre-check for custom ids: an OpenVINO IR directory passes, a
    # CTranslate2 one is recognized as the wrong format, and anything that
    # can't be listed (no network, private repo) stays permissive (None).
    from listen_to_me.openvino_models import _looks_like_openvino_model

    with tempfile.TemporaryDirectory() as tmp:
        ir_dir = Path(tmp) / "ir-model"
        ir_dir.mkdir()
        (ir_dir / "openvino_encoder_model.xml").write_text("<net/>", encoding="utf-8")
        assert _looks_like_openvino_model(str(ir_dir)) is True
        ct2_dir = Path(tmp) / "ct2-model"
        ct2_dir.mkdir()
        (ct2_dir / "model.bin").write_bytes(b"")
        assert _looks_like_openvino_model(str(ct2_dir)) is False

    with tempfile.TemporaryDirectory() as tmp:
        cfg = Config(path=Path(tmp) / "config.json")
        assert isinstance(create_transcriber(cfg), Transcriber)  # default backend
        cfg["backend"] = "openvino"
        t = create_transcriber(cfg)
        assert isinstance(t, OpenVinoTranscriber) and t.backend == "openvino"

        # A GPU/NPU failure forces the CPU for the session; changing the
        # configured device OR precision auto-expires the fallback (mirrors
        # the CUDA path, where compute_type is part of the fallback key).
        assert t._current_key()[2] == "auto"
        assert t._maybe_force_cpu("GPU", RuntimeError("compile failed"), None) is True
        assert t._current_key()[2] == "cpu"
        cfg["openvino_device"] = "npu"
        assert t._current_key()[2] == "npu"
        cfg["openvino_device"] = "auto"  # re-selecting the failed config re-applies it
        assert t._current_key()[2] == "cpu"
        cfg["openvino_precision"] = "fp16"  # a different precision may work on the device
        assert t._current_key()[2] == "auto"
        cfg["openvino_precision"] = "int8"
        assert t._current_key()[2] == "cpu"

        # Already on the CPU there is nothing to fall back to.
        t2 = create_transcriber(cfg)
        assert t2._maybe_force_cpu("CPU", RuntimeError("anything"), None) is False


def _openvino_decode_guards():
    """The OpenVINO decode carries the #293 guards. GenAI echoed the prompt
    "mergen, ci-radar, contract-manager," into exactly 1547 characters on four
    takes of 0.5–2.7 s, all pasted. So the output budget scales with the audio
    (16 tokens a second, at least 32, set only below GenAI's own per-window
    bound: max_length minus what goes in front of the output), a take under
    3 s gets no initial prompt, and foreign-script runs are cut from the text.
    The rate is far above any real speech on purpose: a cap below it cuts the
    transcript short without a word, and the 30 characters a second the app
    guard accepts from a microphone are ~10 tokens a second in technical
    German, while system audio played at 2× has no such limit at all.
    No repetition guard is set: GenAI's no_repeat_ngram_size only acts in beam
    search (this pipeline is greedy) and repetition_penalty reweights normal
    speech — both stay at GenAI's defaults.

    The budget and the prompt rule are judged on the audio actually decoded —
    after the final transcription trims its silence — and previews skip the
    trim (they run every tick) but keep every other guard. A prompt longer
    than the 223 tokens Whisper reads goes over as its tail, cut with the
    pipeline's own tokenizer: GenAI never truncates a prompt, and a character
    estimate sent a Chinese list of 1334 tokens (refused by generate()) and a
    ticket-ID list of 417 (26 tokens left for the first window). The cut is
    tokenised and logged once per prompt; only a pipeline whose tokenizer is
    missing or fails gets the estimate. Runs on a fake pipeline and tokenizer
    and a list stand-in for the audio, with trim_silence swapped for a spy:
    no openvino, no numpy."""
    import logging
    import re
    from types import SimpleNamespace

    from listen_to_me import transcriber_openvino as ov
    from listen_to_me.audio import SAMPLE_RATE
    from listen_to_me.config import Config
    from listen_to_me.prompt_window import prompt_tail

    class Samples(list):
        """The Recorder's numpy array, as far as _decode uses it: slices stay
        Samples and tolist() hands the pipeline a plain list."""

        def __getitem__(self, index):
            part = super().__getitem__(index)
            return Samples(part) if isinstance(index, slice) else part

        def tolist(self):
            return list(self)

    def take(seconds):
        return Samples([0.0] * int(seconds * SAMPLE_RATE))

    unset = 2**64 - 1  # what GenAI reports for a max_new_tokens nobody set
    ideograph = f"[{chr(0x4E00)}-{chr(0x9FFF)}]"
    pieces = re.compile(rf"\s*{ideograph}|\s*[A-Za-z]{{1,3}}|\s*\S")

    class FakeTokenizer:
        """Dense where the real one is: two tokens per ideograph, one per
        digit or mark, one per up to three letters (leading whitespace rides
        along) — with GenAI's encode(...).input_ids and decode(ids) -> str."""

        def __init__(self):
            self.vocab, self.encodes = [], 0

        def encode(self, text, add_special_tokens=True):
            assert add_special_tokens is False  # GenAI adds none to a prompt
            self.encodes += 1
            ids = []
            for piece in pieces.findall(text):
                for part in [piece, ""] if re.search(ideograph, piece) else [piece]:
                    self.vocab.append(part)
                    ids.append(len(self.vocab) - 1)
            return SimpleNamespace(input_ids=SimpleNamespace(data=[ids], get_size=lambda: len(ids)))

        def decode(self, ids):
            return "".join(self.vocab[i] for i in ids)

        def count(self, text):
            return len(self.encode(" " + text, add_special_tokens=False).input_ids.data[0])

    class BrokenTokenizer:
        def encode(self, *_args, **_kwargs):
            raise RuntimeError("tokenizer exploded")

    class FakePipe:
        """GenAI's own defaults: max_new_tokens unset (SIZE_MAX), max_length
        448 from the model's generation_config.json, no repetition guard."""

        def __init__(self, tokenizer):
            self.text, self.default_max, self.calls = "Hallo Welt.", unset, []
            self.tokenizer = tokenizer  # None: get_tokenizer() fails

        def get_generation_config(self):
            return SimpleNamespace(
                max_new_tokens=self.default_max,
                max_length=448,
                initial_prompt=None,
                language=None,
                task=None,
                no_repeat_ngram_size=0,
                repetition_penalty=1.0,
            )

        def get_tokenizer(self):
            if self.tokenizer is None:
                raise RuntimeError("no tokenizer")
            return self.tokenizer

        def generate(self, audio, config):
            assert type(audio) is list, type(audio)
            self.calls.append((len(audio), config))
            return SimpleNamespace(texts=[self.text])

    trims = []

    def spy_trim(audio, sample_rate):
        trims.append(len(audio) / sample_rate)
        return audio

    records: list[logging.LogRecord] = []

    class _Capture(logging.Handler):
        def emit(self, record):
            records.append(record)

    handler, saved_level = _Capture(), ov.log.level
    saved_trim = ov.trim_silence
    imported_before = "openvino_genai" in sys.modules
    ov.log.addHandler(handler)
    ov.log.setLevel(logging.DEBUG)  # the once-per-prompt line is INFO
    ov.trim_silence = spy_trim
    try:
        with tempfile.TemporaryDirectory() as tmp:
            cfg = Config(path=Path(tmp) / "config.json")
            cfg["language"] = "de"
            prompt = "mergen, ci-radar, contract-manager,"
            cfg["initial_prompt"] = prompt

            def loaded(tokenizer):
                t = ov.OpenVinoTranscriber(cfg)
                pipe = FakePipe(tokenizer)
                t._pipe, t._key, t._device = pipe, t._current_key(), "CPU"  # "loaded"
                return t, pipe

            tok = FakeTokenizer()
            t, pipe = loaded(tok)
            # GenAI's own per-window bound (max_length minus <|startoftranscript|>,
            # language, task, <|notimestamps|>, <|startofprev|> and the prompt
            # tokens) is never raised: set, a cap replaces it, and a looping
            # window then decodes past the decoder's 448 positions.
            room = 448 - 4 - 1 - tok.count(prompt)
            for seconds, budget, prompted in (
                (0.5, 32, None),
                (10, 160, prompt),
                # 20 s at the app guard's 30 characters a second in technical
                # German (0.32 tokens each) is ~190 tokens, a video at 2× ~210.
                (20, 320, prompt),
                ((room - 1) / 16, room - 1, prompt),
                (room / 16, unset, prompt),  # a cap of `room` would replace the bound
            ):
                assert t.transcribe(take(seconds)) == "Hallo Welt."
                config = pipe.calls[-1][1]
                assert config.max_new_tokens == budget, (seconds, config.max_new_tokens)
                assert config.initial_prompt == prompted, (seconds, config.initial_prompt)
                # Untouched on purpose — see the comment in _decode.
                assert config.no_repeat_ngram_size == 0 and config.repetition_penalty == 1.0
                assert config.language == "<|de|>"
            assert trims == [0.5, 10.0, 20.0, (room - 1) / 16, room / 16], trims
            cfg["initial_prompt"] = ""  # nothing in front: room 444
            t.transcribe(take(27.5))
            assert pipe.calls[-1][1].max_new_tokens == 440
            t.transcribe(take(27.75))
            assert pipe.calls[-1][1].max_new_tokens == unset
            cfg["initial_prompt"] = prompt
            pipe.default_max = 120  # a model that sets its own, lower default
            t.transcribe(take(5))
            assert pipe.calls[-1][1].max_new_tokens == 80
            t.transcribe(take(20))
            assert pipe.calls[-1][1].max_new_tokens == 120
            pipe.default_max = unset

            # Judged after the trim: 10 s of which 0.5 s is speech is a 0.5-s take.
            ov.trim_silence = lambda audio, rate: audio[: rate // 2]
            t.transcribe(take(10))
            samples, config = pipe.calls[-1]
            assert samples == SAMPLE_RATE // 2
            assert config.max_new_tokens == 32 and config.initial_prompt is None
            ov.trim_silence = spy_trim

            trims.clear()
            assert t.preview(take(10)) == "Hallo Welt."
            config = pipe.calls[-1][1]
            assert trims == [], "a preview must not trim"
            assert config.max_new_tokens == 160 and config.initial_prompt == prompt

            pipe.text = "Ich habe den Pull Request gemergt. 結, 那个, 这 果 ,, " + chr(0xFFFD)
            assert t.transcribe(take(10)) == "Ich habe den Pull Request gemergt"
            cfg["language"] = "zh"
            pipe.text = "这是一个测试"
            assert t.transcribe(take(10)) == "这是一个测试"  # the speaker's language
            cfg["language"] = "de"
            pipe.text = "Hallo Welt."

            # Long prompts are cut with the pipeline's tokenizer: what goes in
            # front is at most 223 tokens, even where the estimate is far off.
            cjk_terms = [chr(0x4E00 + 2 * k) + chr(0x4E01 + 2 * k) for k in range(300)]
            tickets = [f"JIRA-{4000 + k}" for k in range(300)]
            for terms, sep in ((cjk_terms, "，"), (tickets, ", ")):
                long_prompt = sep.join(terms)
                cfg["initial_prompt"] = long_prompt
                records.clear()
                t.transcribe(take(10))
                encodes = tok.encodes
                t.transcribe(take(10))
                t.preview(take(10))
                assert tok.encodes == encodes, "the prompt is tokenised once, not per take"
                sent = pipe.calls[-1][1].initial_prompt
                assert long_prompt.endswith(sent) and sent.split(sep)[0] in terms, sent[:20]
                assert tok.count(sent) <= 223, tok.count(sent)
                assert tok.count(prompt_tail(long_prompt)) > 223  # the estimate overshoots
                cuts = [r.getMessage() for r in records if "initial prompt is" in r.getMessage()]
                assert len(cuts) == 1 and "about" not in cuts[0], cuts  # an exact count
                # The room follows the tail actually sent.
                room = 448 - 4 - 1 - tok.count(sent)
                t.transcribe(take((room - 1) / 16))
                assert pipe.calls[-1][1].max_new_tokens == room - 1
                t.transcribe(take(room / 16))
                assert pipe.calls[-1][1].max_new_tokens == unset

            # No tokenizer, or one that fails: the estimate, never an error.
            # The room then charges the tail its UTF-8 bytes, which byte-level
            # BPE never exceeds: the 36-byte prompt leaves 407 tokens.
            cfg["initial_prompt"] = prompt
            for tokenizer in (None, BrokenTokenizer()):
                fallback, fake = loaded(tokenizer)
                fallback.transcribe(take(25))
                assert fake.calls[-1][1].max_new_tokens == 400
                fallback.transcribe(take(25.5))
                assert fake.calls[-1][1].max_new_tokens == unset
                cfg["initial_prompt"] = long_prompt
                records.clear()
                fallback.transcribe(take(10))
                config = fake.calls[-1][1]
                assert config.initial_prompt == prompt_tail(long_prompt)
                assert config.max_new_tokens == unset  # ~560 bytes in front: no room
                cuts = [r.getMessage() for r in records if "initial prompt is" in r.getMessage()]
                assert len(cuts) == 1 and "about" in cuts[0], cuts
                cfg["initial_prompt"] = prompt
    finally:
        ov.trim_silence = saved_trim
        ov.log.removeHandler(handler)
        ov.log.setLevel(saved_level)
    assert ("openvino_genai" in sys.modules) == imported_before


def _parakeet_backend_logic():
    """The Parakeet backend is picked by the factory, resolves ONNX Runtime
    execution providers with a guaranteed CPU fallback, maps the quantization
    config value and re-keys on quantization/device/model_dir changes — all
    without importing onnx_asr (it stays lazy)."""
    from listen_to_me.config import Config
    from listen_to_me.transcriber import create_transcriber
    from listen_to_me.transcriber_parakeet import (
        ParakeetTranscriber,
        _quantization,
        _resolve_providers,
    )

    assert _quantization("int8") == "int8"
    assert _quantization("fp32") is None  # onnx-asr spelling for "unquantized"
    assert _quantization("") == "int8"

    assert _resolve_providers("cpu") == ["CPUExecutionProvider"]
    for device in ("auto", "cuda", "cpu"):
        # Whatever the device and installed onnxruntime build, the CPU provider
        # is always the last resort — a missing GPU degrades, never errors.
        assert _resolve_providers(device)[-1] == "CPUExecutionProvider"

    with tempfile.TemporaryDirectory() as tmp:
        cfg = Config(path=Path(tmp) / "config.json")
        cfg["backend"] = "parakeet"
        t = create_transcriber(cfg)
        assert isinstance(t, ParakeetTranscriber) and t.backend == "parakeet"
        assert t.loaded is False
        # No segment previews → live typing stays gated off for this backend.
        assert not hasattr(t, "preview_segments")
        key = t._current_key()
        cfg["parakeet_quantization"] = "fp32"
        assert t._current_key() != key  # quantization change → reload


def _parakeet_model_registry():
    """`parakeet_model` picks which Parakeet export the backend runs (#286).

    The default must be exactly the model the backend always ran — the same
    onnx-asr preset, repo and model-folder name — or every existing
    installation downloads it again. The German fine-tune comes from a third
    party's repo, so it is pinned to one commit and fetched by name: an int8
    choice must never count, let alone download, the 2.4 GB fp32 weights.
    Fluid Speech Pro is pinned the same way, but its export keeps every
    graph's weights in a ``.data`` file — at int8 too — so its file list is
    its own, while the other two keep exactly theirs. An unknown config value runs the default and says so in the log, and the
    status card, the cache probe and the reload key all follow the selection.
    Offline: nothing here touches the network (the file list below is the
    pinned commit's, copied from the Hub)."""
    import logging

    from listen_to_me import parakeet_models as pk_module
    from listen_to_me.choices import PARAKEET_MODELS
    from listen_to_me.config import Config
    from listen_to_me.diagnostics import model_cache_status
    from listen_to_me.parakeet_models import (
        DEFAULT_MODEL,
        MODELS,
        download_filter,
        missing_files,
        model_files,
        parakeet_model,
    )
    from listen_to_me.transcriber_parakeet import ParakeetTranscriber, _model_is_cached

    # One registry: the dropdown offers exactly the models the backend knows.
    assert [value for value, _note in PARAKEET_MODELS] == list(MODELS)
    assert DEFAULT_MODEL in MODELS
    default = parakeet_model(DEFAULT_MODEL)
    assert default.onnx_asr_model == "nemo-parakeet-tdt-0.6b-v3"
    assert default.repo == "istupakov/parakeet-tdt-0.6b-v3-onnx"
    assert default.dirname == "parakeet-tdt-0.6b-v3-onnx"
    assert default.revision is None  # onnx-asr's own preset download, as before
    assert default.language is None  # multilingual, detected
    german = parakeet_model("parakeet-primeline-de")
    assert german.repo == "OpenVoiceOS/primeline-parakeet-onnx"
    assert german.revision == "411093fba73540a11c451841a8e7922c13b0fb00"
    assert german.onnx_asr_model == "nemo-conformer-tdt"  # a model type, not a preset
    assert german.language == "de"
    # Its own folder: two models in one directory would read each other's files.
    assert german.dirname != default.dirname
    fluid = parakeet_model("fluid-speech-pro")
    assert fluid.repo == "FluidVoice-Labs/fluid-speech-pro-onnx"
    assert fluid.revision == "fa588e9f87f1b9ad0ca2e2d8f7eaf84dc3803581"
    assert fluid.onnx_asr_model == "nemo-conformer-tdt"
    assert fluid.language is None  # the same 25 languages as v3, detected
    assert len({default.dirname, german.dirname, fluid.dirname}) == 3
    # Only Fluid's export keeps every graph's weights beside it; the other two
    # must keep exactly the files (and folders) they always had.
    assert fluid.split_weights and not default.split_weights and not german.split_weights

    # The pinned commit's files: each quantization keeps its own variant plus
    # the shared config and vocabulary, and the fp32 encoder its external data.
    repo_files = [
        ".gitattributes",
        "README.md",
        "config.json",
        "decoder_joint-model.int8.onnx",
        "decoder_joint-model.onnx",
        "encoder-model.int8.onnx",
        "encoder-model.onnx",
        "encoder-model.onnx.data",
        "vocab.txt",
    ]
    int8 = sorted(name for name in repo_files if download_filter(german, "int8")(name))
    fp32 = sorted(name for name in repo_files if download_filter(german, None)(name))
    assert int8 == [
        "config.json",
        "decoder_joint-model.int8.onnx",
        "encoder-model.int8.onnx",
        "vocab.txt",
    ], int8
    assert fp32 == [
        "config.json",
        "decoder_joint-model.onnx",
        "encoder-model.onnx",
        "encoder-model.onnx.data",
        "vocab.txt",
    ], fp32
    # What is counted is what is fetched: the pinned download asks for these.
    assert sorted(model_files(german, "int8")) == int8
    assert sorted(model_files(german, None)) == fp32
    assert model_files(default, "int8") == model_files(german, "int8")
    assert model_files(default, None) == model_files(german, None)

    # Fluid's pinned commit (copied from the Hub): onnx-asr graphs with their
    # weights split out at both precisions, plus sherpa-onnx graphs and the
    # "clean mode" graphs, none of which a download may fetch.
    fluid_files = [".gitattributes", "LICENSE", "NOTICE", "README.md", "config.json", "vocab.txt"]
    for graph in ("encoder-model", "decoder_joint-model", "decoder", "joiner"):
        for variant in ("", ".int8"):
            fluid_files += [f"{graph}{variant}.onnx", f"{graph}{variant}.onnx.data"]
            fluid_files.append(f"{graph}.clean{variant}.onnx")
    fluid_int8 = sorted(name for name in fluid_files if download_filter(fluid, "int8")(name))
    fluid_fp32 = sorted(name for name in fluid_files if download_filter(fluid, None)(name))
    assert fluid_int8 == [
        "config.json",
        "decoder_joint-model.int8.onnx",
        "decoder_joint-model.int8.onnx.data",
        "encoder-model.int8.onnx",
        "encoder-model.int8.onnx.data",
        "vocab.txt",
    ], fluid_int8
    assert fluid_fp32 == [
        "config.json",
        "decoder_joint-model.onnx",
        "decoder_joint-model.onnx.data",
        "encoder-model.onnx",
        "encoder-model.onnx.data",
        "vocab.txt",
    ], fluid_fp32
    assert sorted(model_files(fluid, "int8")) == fluid_int8
    assert sorted(model_files(fluid, None)) == fluid_fp32

    # An unknown value runs the default — logged once per value, because
    # `loaded` asks on every live-preview tick. A missing one is silent.
    records: list[str] = []

    class _Capture(logging.Handler):
        def emit(self, record):
            records.append(record.getMessage())

    handler = _Capture()
    pk_module.log.addHandler(handler)
    already_logged = pk_module._UNKNOWN_MODELS_LOGGED
    pk_module._UNKNOWN_MODELS_LOGGED = set()
    try:
        assert parakeet_model(None) is default and records == [], records
        for _ in range(3):
            assert parakeet_model("parakeet-from-the-future") is default
        assert len(records) == 1 and "parakeet-from-the-future" in records[0], records
        assert parakeet_model(42) is default and len(records) == 2, records
    finally:
        pk_module.log.removeHandler(handler)
        pk_module._UNKNOWN_MODELS_LOGGED = already_logged

    with tempfile.TemporaryDirectory() as tmp:
        # A pinned model in a custom folder counts as downloaded only with
        # every file of the selected quantization in place — an interrupted
        # download, or the other quantization, is not "cached".
        folder = Path(tmp) / german.dirname
        assert not _model_is_cached(german, "int8", tmp)
        folder.mkdir()
        files = model_files(german, "int8")
        for name in files[:-1]:
            (folder / name).write_bytes(b"x")
        assert not _model_is_cached(german, "int8", tmp)
        assert missing_files(german, folder, "int8") == [files[-1]]
        (folder / files[-1]).write_bytes(b"x")
        assert _model_is_cached(german, "int8", tmp)
        assert not _model_is_cached(german, None, tmp)
        assert "encoder-model.onnx.data" in missing_files(german, folder, None)
        # The default model's folder is a different one, still absent.
        assert not _model_is_cached(default, "int8", tmp)
        # Fluid's int8 graphs without their weight files are stubs, not a
        # downloaded model.
        fluid_folder = Path(tmp) / fluid.dirname
        fluid_folder.mkdir()
        for name in model_files(german, "int8"):
            (fluid_folder / name).write_bytes(b"x")
        assert not _model_is_cached(fluid, "int8", tmp)
        assert missing_files(fluid, fluid_folder, "int8") == [
            "encoder-model.int8.onnx.data",
            "decoder_joint-model.int8.onnx.data",
        ]
        for name in model_files(fluid, "int8"):
            (fluid_folder / name).write_bytes(b"x")
        assert _model_is_cached(fluid, "int8", tmp)
        assert not _model_is_cached(fluid, None, tmp)

        # The status card names the selected model's repo as what would be
        # downloaded, and an unknown value the default's.
        snap = {
            "backend": "parakeet",
            "model": "small",
            "model_dir": tmp,
            "parakeet_quantization": "int8",
        }
        status = model_cache_status(dict(snap, parakeet_model=german.id))
        assert status == {"target": german.repo, "cached": True, "error": None}, status
        status = model_cache_status(dict(snap, parakeet_model=DEFAULT_MODEL))
        assert status == {"target": default.repo, "cached": False, "error": None}, status
        assert model_cache_status(snap)["target"] == default.repo  # key missing

        # Switching the model reloads; an unknown value is the default's key,
        # so a hand-edit that falls back reloads nothing.
        cfg = Config(path=Path(tmp) / "config.json")
        cfg["backend"] = "parakeet"
        t = ParakeetTranscriber(cfg)
        key = t._current_key()
        assert key[:2] == (cfg["device"], cfg["parakeet_quantization"])  # `runtime` reads [1]
        cfg["parakeet_model"] = german.id
        assert t._current_key() != key
        pk_module._UNKNOWN_MODELS_LOGGED.add(repr("no-such-parakeet-model"))  # keep the log quiet
        cfg["parakeet_model"] = "no-such-parakeet-model"
        assert t._current_key() == key


def _cpu_threads_resolution():
    """`cpu_threads` (#286): 0 means the performance cores, held to 1–8, an
    explicit count is used as given (within the CPUs there are), and anything
    unusable is automatic rather than an error at model load. The topology
    probes answer on this machine, never below one core, and the Windows
    record parser — the one probe CI cannot run natively — reads a synthetic
    hybrid buffer right. A changed value re-keys the faster-whisper model,
    because CTranslate2 fixes its thread count when the model is built."""
    import struct

    from listen_to_me import cpuinfo
    from listen_to_me.config import Config
    from listen_to_me.cpuinfo import (
        logical_cpus,
        performance_cores,
        physical_cores,
        resolve_cpu_threads,
    )
    from listen_to_me.transcriber import Transcriber

    physical, performance = physical_cores(), performance_cores()
    assert isinstance(physical, int) and physical >= 1, physical
    assert isinstance(performance, int) and 1 <= performance <= physical, (performance, physical)

    auto = resolve_cpu_threads(0)
    assert 1 <= auto <= 8 and auto <= logical_cpus(), auto
    # Never below CTranslate2's old default of 4 (or the physical cores).
    assert auto == min(max(performance, min(4, physical)), 8, logical_cpus())
    assert resolve_cpu_threads(3) == min(3, logical_cpus())
    assert resolve_cpu_threads("2") == min(2, logical_cpus())  # a quoted hand-edit
    assert resolve_cpu_threads(10**9) == min(logical_cpus(), cpuinfo.MAX_CPU_THREADS)
    for unusable in (-1, -100, "many", "", None, True, float("nan"), float("inf"), [4]):
        assert resolve_cpu_threads(unusable) == auto, repr(unusable)

    # GetLogicalProcessorInformationEx(RelationProcessorCore): two cores of
    # efficiency class 1 (P-cores) and four of class 0 (E-cores), with a
    # record of another relationship mixed in that must not count.
    def record(relationship, efficiency, size=48):
        return struct.pack("<IIBB", relationship, size, 0, efficiency) + bytes(size - 10)

    hybrid = (
        record(0, 1) + record(0, 1) + record(2, 0, 32) + b"".join(record(0, 0) for _ in range(4))
    )
    assert cpuinfo._parse_windows_cores(hybrid) == (6, 2)
    uniform = b"".join(record(0, 0) for _ in range(8))
    assert cpuinfo._parse_windows_cores(uniform) == (8, 8)  # not hybrid: all count
    assert cpuinfo._parse_windows_cores(b"") is None
    assert cpuinfo._parse_windows_cores(struct.pack("<IIBB", 0, 0, 0, 0)) is None  # no endless loop
    assert cpuinfo._parse_cpulist("0-3,8,10-11") == {0, 1, 2, 3, 8, 10, 11}

    with tempfile.TemporaryDirectory() as tmp:
        cfg = Config(path=Path(tmp) / "config.json")
        t = Transcriber(cfg)
        key = t._current_key()
        assert key[1:3] == (cfg["device"], cfg["compute_type"])  # indices kept
        cfg["cpu_threads"] = 2
        assert t._current_key() != key


def _diagnostics_engine():
    """The Settings diagnostics engine builds a transcriber from a plain
    UI-snapshot dict, caches it while the snapshot is unchanged and rebuilds
    it when a value (or the backend) changes — without importing any heavy
    runtime dependency (faster-whisper/openvino stay lazy)."""
    from listen_to_me.diagnostics import DiagnosticsEngine
    from listen_to_me.transcriber import Transcriber
    from listen_to_me.transcriber_openvino import OpenVinoTranscriber

    snapshot = {
        "backend": "faster-whisper",
        "model": "small",
        "device": "cpu",
        "compute_type": "auto",
        "model_dir": None,
        "language": "auto",
        "initial_prompt": "",
        "vad_filter": True,
        "openvino_device": "auto",
        "openvino_precision": "int8",
    }
    engine = DiagnosticsEngine()
    first = engine._transcriber_for(snapshot)
    assert isinstance(first, Transcriber)
    assert engine._transcriber_for(dict(snapshot)) is first  # unchanged → cached
    second = engine._transcriber_for(dict(snapshot, model="base"))
    assert second is not first
    ov = engine._transcriber_for(dict(snapshot, backend="openvino"))
    assert isinstance(ov, OpenVinoTranscriber)


def _hardware_probes():
    """The status-card probes never raise and degrade to honest "not found"
    answers on a machine without ctranslate2/openvino/onnx-asr (like the light
    CI runner); the CPU probe answers with real core counts or 0 (unknown),
    never the hyper-thread count in their place; the model cache probe
    recognises a local directory as downloaded and reports the presets
    without an OpenVINO conversion as an error. The whole status dict reads
    into the recommender's Hardware on this machine."""
    from listen_to_me import cpuinfo
    from listen_to_me.autoconfig import recommend
    from listen_to_me.autoconfig_hardware import Hardware, hardware_from_status
    from listen_to_me.diagnostics import (
        hardware_status,
        model_cache_status,
        probe_cpu,
        probe_cuda,
        probe_openvino,
        probe_parakeet,
    )

    cuda = probe_cuda()
    assert set(cuda) == {"available", "count", "error"}
    assert isinstance(cuda["available"], bool) and cuda["count"] >= 0

    ov = probe_openvino()
    assert set(ov) == {"installed", "devices", "error"}
    assert isinstance(ov["installed"], bool) and isinstance(ov["devices"], list)

    pk = probe_parakeet()
    assert set(pk) == {"installed", "error"} and isinstance(pk["installed"], bool), pk

    cpu = probe_cpu()
    assert set(cpu) == {
        "physical_cores", "performance_cores", "logical", "avx2", "x86", "name", "error"
    }, cpu
    assert isinstance(cpu["logical"], int) and cpu["logical"] >= 1, cpu
    # The core counts are the platform's answer or 0 ("unknown") — never the
    # logical-count fallback, which counts hyper-threads as cores.
    for key in ("physical_cores", "performance_cores"):
        assert isinstance(cpu[key], int) and cpu[key] >= 0, (key, cpu)
    assert (cpu["physical_cores"] > 0) is cpuinfo.topology_known(), cpu
    assert (cpu["performance_cores"] > 0) is (cpu["physical_cores"] > 0), cpu
    assert cpu["performance_cores"] <= cpu["physical_cores"] <= cpu["logical"], cpu
    assert cpu["avx2"] in (True, False, None) and cpu["x86"] in (True, False, None), cpu
    assert cpu["name"] is None or (isinstance(cpu["name"], str) and cpu["name"]), cpu
    real_known = cpuinfo.topology_known
    cpuinfo.topology_known = lambda: False
    try:
        unknown = probe_cpu()
    finally:
        cpuinfo.topology_known = real_known
    assert unknown["physical_cores"] == unknown["performance_cores"] == 0, unknown
    assert unknown["logical"] == cpuinfo.logical_cpus(), unknown
    assert recommend(hardware_from_status({"cpu": unknown}), "ja").values["model"] == "small"

    with tempfile.TemporaryDirectory() as tmp:
        snap = {
            "backend": "faster-whisper",
            "model": tmp,  # a local directory counts as a downloaded model
            "model_dir": None,
            "openvino_precision": "int8",
        }
        assert model_cache_status(snap) == {"target": tmp, "cached": True, "error": None}
        missing = model_cache_status(
            dict(snap, model="no-such-whisper-model-xyz", model_dir=tmp)
        )
        assert missing["cached"] is False and missing["error"] is None
        ov_local = model_cache_status(dict(snap, backend="openvino"))
        assert ov_local == {"target": tmp, "cached": True, "error": None}
        no_conversion = model_cache_status(
            dict(snap, backend="openvino", model="distil-small.en")
        )
        assert no_conversion["cached"] is False and no_conversion["error"]
        from listen_to_me.parakeet_models import DEFAULT_MODEL, MODELS

        # A custom model dir without the Parakeet subfolder is decisively
        # "not downloaded" (the HF-cache probe depends on the machine).
        pk = model_cache_status(
            dict(snap, backend="parakeet", parakeet_quantization="int8", model_dir=tmp)
        )
        assert pk == {"target": MODELS[DEFAULT_MODEL].repo, "cached": False, "error": None}

        status = hardware_status(snap)
        assert set(status) == {"cuda", "openvino", "parakeet", "cpu", "model"}, set(status)
        hardware = hardware_from_status(status)
        assert isinstance(hardware, Hardware)
        assert hardware.physical_cores == status["cpu"]["physical_cores"]
        assert hardware.parakeet is status["parakeet"]["installed"]
        assert "language" not in recommend(hardware, "de").values


def _engine_recommendation_matrix():
    """The engine recommendation (#286), branch by branch: NVIDIA → the
    (German) turbo on CUDA; otherwise Parakeet for its 25 languages and
    auto-detection (the German fine-tune for German); otherwise an Intel Arc
    GPU through OpenVINO; otherwise the turbo on a CPU with 8+ cores and AVX2
    not known to be missing, small below. Every recommended value must be a
    member of the dropdown it would land in — a renamed preset breaks this
    check, not the user's engine — the keys are exactly the ones the backend
    reads, `language` is never among them, and the text a user reads is
    there, with the download size read out of the choice notes."""
    from listen_to_me import choices
    from listen_to_me.autoconfig import changes, recommend
    from listen_to_me.autoconfig_hardware import Hardware
    from listen_to_me.config import DEFAULTS, Config
    from listen_to_me.parakeet_models import MODELS, V3_LANGUAGES

    german_turbo = choices.GERMAN_TURBO_CT2
    fw_cuda = {"backend": "faster-whisper", "device": "cuda", "compute_type": "auto"}
    fw_cpu = {"backend": "faster-whisper", "device": "cpu", "compute_type": "auto"}
    ov_arc = {
        "backend": "openvino",
        "model": "large-v3-turbo",
        "openvino_device": "gpu",
        "openvino_precision": "int8",
    }
    pk = {"backend": "parakeet", "parakeet_quantization": "int8", "device": "cpu"}
    pk_de = dict(pk, parakeet_model="parakeet-primeline-de")
    pk_v3 = dict(pk, parakeet_model="parakeet-tdt-0.6b-v3")
    arc = {"openvino": True, "arc_gpu": True, "gpu_name": "Intel Arc A770 Graphics"}
    strong = {"physical_cores": 8, "performance_cores": 8, "avx2": True, "x86": True}
    weak = {"physical_cores": 4, "performance_cores": 4, "avx2": True, "x86": True}
    cpu_turbo = dict(fw_cpu, model="large-v3-turbo")
    cpu_small = dict(fw_cpu, model="small")
    intel_npu = {
        "openvino": True,
        "intel_gpu": True,
        "gpu_name": "Intel UHD Graphics 770",
        "npu": True,
        "npu_name": "Intel AI Boost",
    }

    # (hardware, language, expected values)
    matrix = [
        (Hardware(cuda=True, parakeet=True, **arc), "de", dict(fw_cuda, model=german_turbo)),
        (Hardware(cuda=True, parakeet=True), "en", dict(fw_cuda, model="large-v3-turbo")),
        (Hardware(cuda=True), "ja", dict(fw_cuda, model="large-v3-turbo")),
        (Hardware(cuda=True), "auto", dict(fw_cuda, model="large-v3-turbo")),
        (Hardware(parakeet=True, **arc, **strong), "de", pk_de),
        (Hardware(parakeet=True), "DE ", pk_de),  # hand-edited spelling
        (Hardware(parakeet=True), "en", pk_v3),
        (Hardware(parakeet=True, **arc), "auto", pk_v3),
        (Hardware(parakeet=True), "", pk_v3),
        (Hardware(parakeet=True), None, pk_v3),
        (Hardware(parakeet=True), "fr", pk_v3),
        (Hardware(parakeet=True), "mt", pk_v3),  # on the model card, not in LANGUAGES
        (Hardware(parakeet=True, **arc, **weak), "ja", ov_arc),
        (Hardware(parakeet=True, **weak), "ja", cpu_small),
        (Hardware(parakeet=True, **strong), "ja", cpu_turbo),
        (Hardware(**weak), "de", cpu_small),
        (Hardware(**strong), "de", dict(fw_cpu, model=german_turbo)),
        (Hardware(**arc, **strong), "de", ov_arc),  # no OpenVINO German turbo
        (Hardware(**strong), "en", cpu_turbo),
        # An Arc GPU without the OpenVINO backend installed is no option.
        (Hardware(openvino=False, arc_gpu=True, **strong), "ja", cpu_turbo),
        # OpenVINO installed, but no Arc GPU among its devices.
        (Hardware(openvino=True, **weak), "ja", cpu_small),
        # AVX2 missing on x86 holds a strong CPU to small; on ARM it is not
        # missing, it is not a thing — and unknown is not missing either.
        (Hardware(physical_cores=16, avx2=False, x86=True), "ja", cpu_small),
        (Hardware(physical_cores=16, avx2=False, x86=None), "ja", cpu_small),
        (Hardware(physical_cores=10, avx2=False, x86=False), "ja", cpu_turbo),
        (Hardware(physical_cores=8), "ja", cpu_turbo),
        (Hardware(physical_cores=7, avx2=True, x86=True), "ja", cpu_small),
        # An Intel GPU without Arc and an NPU are no Auto rule: the same
        # answer as without them.
        (Hardware(**intel_npu, **weak), "ja", cpu_small),
        (Hardware(**intel_npu, **strong), "de", dict(fw_cpu, model=german_turbo)),
        (Hardware(parakeet=True, **intel_npu, **strong), "de", pk_de),
        # Nothing known at all: the setup that runs everywhere.
        (Hardware(), "de", cpu_small),
        (Hardware(), "auto", cpu_small),
    ]
    for hardware, language, expected in matrix:
        case = (hardware, language)
        rec = recommend(hardware, language)
        _check_recommendation(rec, case)
        assert rec.values == expected, (case, rec.values)
        # "Optimize for: Auto" is this very rule table — and so is a target
        # a hand-edited config spells oddly or does not know.
        for target in ("auto", " AUTO ", None, "", "tpu", 3):
            assert recommend(hardware, language, target) == rec, (case, target)
    assert MODELS["parakeet-primeline-de"].language == "de"
    assert len(V3_LANGUAGES) == 25 and "de" in V3_LANGUAGES and "ja" not in V3_LANGUAGES

    # The text names what was found and why.
    german = recommend(Hardware(parakeet=True), "de")
    assert "German" in german.reason and "German" in german.summary, german
    assert recommend(Hardware(**arc), "ja").reason.startswith("Your Intel Arc A770 Graphics")
    assert "Japanese" in recommend(Hardware(parakeet=True, **arc), "ja").reason
    assert "AVX2" in recommend(Hardware(physical_cores=16, avx2=False, x86=True), "ja").reason
    named = recommend(Hardware(cpu_name="AMD Ryzen 7 5800X", **strong), "en")
    assert "AMD Ryzen 7 5800X, 8 cores" in named.reason, named.reason
    assert "With 1 core," in recommend(Hardware(physical_cores=1), "en").reason
    assert recommend(Hardware(cuda=True), "de").download == "~1.6 GB"
    assert recommend(Hardware(), "de").download == "~490 MB"
    assert recommend(Hardware(parakeet=True), "de").download == "~0.7 GB"
    assert recommend(Hardware(**arc), "de").download == "~0.8 GB"  # int8: half of fp16

    # "Already set up like this" against a plain snapshot and a Config.
    rec = recommend(Hardware(parakeet=True), "de")
    snapshot = dict(DEFAULTS, **rec.values)
    assert changes(rec, snapshot) == {}, changes(rec, snapshot)
    moved = changes(rec, DEFAULTS)
    assert moved["backend"] == ("faster-whisper", "parakeet"), moved
    assert moved["device"] == ("auto", "cpu"), moved
    assert "parakeet_quantization" not in moved, moved  # the default is int8 already
    assert changes(rec, {}) == {key: (None, value) for key, value in rec.values.items()}
    with tempfile.TemporaryDirectory() as tmp:
        cfg = Config(path=Path(tmp) / "config.json")
        assert changes(rec, cfg)
        for key, value in rec.values.items():
            cfg[key] = value
        assert not changes(rec, cfg), changes(rec, cfg)
        assert cfg["language"] == DEFAULTS["language"]


def _engine_recommendation_targets():
    """"Optimize for:" (#336): an explicit CPU, GPU or NPU target gets the
    best setup on exactly that device class and never one on another — the
    CPU target even with a graphics card there (without claiming there is
    none), the GPU target even where the auto rules prefer Parakeet on the
    CPU (NVIDIA first, else the Intel GPU OpenVINO runs as "gpu", an Arc
    with the turbo, any other with small), the NPU target even with a GPU
    there (OpenVINO, "npu", int8, small). Only a model the backend runs — no
    German turbo on OpenVINO — and never the language. A target without a
    device, from a missing or a broken probe alike, raises
    TargetUnavailable with the reason the dropdown shows, and recommends
    nothing. Old configs read "auto"."""
    from listen_to_me import choices
    from listen_to_me.autoconfig import (
        TARGETS,
        TargetUnavailable,
        normalize_target,
        recommend,
        unavailable_reason,
    )
    from listen_to_me.autoconfig_hardware import Hardware, hardware_from_status
    from listen_to_me.autoconfig_text import unavailable_text
    from listen_to_me.config import DEFAULTS, Config

    assert TARGETS == ("auto", "cpu", "gpu", "npu")
    assert [label for _value, label in choices.AUTOCONFIG_TARGETS] == [
        "Auto (recommended)",
        "CPU",
        "GPU",
        "NPU",
    ]
    assert DEFAULTS["autoconfig_target"] == "auto"
    for raw, expected in (
        ("GPU ", "gpu"),
        ("npu", "npu"),
        (None, "auto"),
        ("tpu", "auto"),
        (3, "auto"),
    ):
        assert normalize_target(raw) == expected, (raw, normalize_target(raw))

    def device_class(values: dict) -> str:
        if values["backend"] == "openvino":
            return values["openvino_device"]
        return "gpu" if values["device"] == "cuda" else values["device"]

    strong = {"physical_cores": 8, "performance_cores": 8, "avx2": True, "x86": True}
    weak = {"physical_cores": 4, "performance_cores": 4, "avx2": True, "x86": True}
    # OpenVINO's devices; a Hardware with any of them has openvino=True.
    npu = {"npu": True, "npu_name": "Intel AI Boost"}
    arc = {"intel_gpu": True, "arc_gpu": True, "gpu_name": "Intel Arc A770 Graphics"}
    uhd = {"intel_gpu": True, "gpu_name": "Intel UHD Graphics 770"}
    # The acceptance machine: a CPU, an NVIDIA GPU and an Intel NPU.
    full = Hardware(openvino=True, cuda=True, parakeet=True, **npu, **strong)
    fw = {"backend": "faster-whisper", "compute_type": "auto"}
    ov_small = {"backend": "openvino", "model": "small", "openvino_precision": "int8"}
    pk = {"backend": "parakeet", "parakeet_quantization": "int8", "device": "cpu"}
    cases = [
        # (hardware, language, target, expected values)
        (full, "de", "cpu", dict(pk, parakeet_model="parakeet-primeline-de")),
        (full, "en", "cpu", dict(pk, parakeet_model="parakeet-tdt-0.6b-v3")),
        (full, "ja", "cpu", dict(fw, model="large-v3-turbo", device="cpu")),
        (Hardware(openvino=True, cuda=True, **npu, **strong), "de", "cpu",
         dict(fw, model=choices.GERMAN_TURBO_CT2, device="cpu")),
        (Hardware(openvino=True, cuda=True, **arc, **weak), "en", "cpu",
         dict(fw, model="small", device="cpu")),
        (full, "de", "gpu", dict(fw, model=choices.GERMAN_TURBO_CT2, device="cuda")),
        (full, "auto", "gpu", dict(fw, model="large-v3-turbo", device="cuda")),
        (full, "de", "npu", dict(ov_small, openvino_device="npu")),
        (full, "auto", "npu", dict(ov_small, openvino_device="npu")),
        # Auto prefers Parakeet on the CPU here; GPU still means the GPU.
        (Hardware(openvino=True, parakeet=True, **arc, **strong), "de", "gpu",
         dict(ov_small, model="large-v3-turbo", openvino_device="gpu")),
        (Hardware(openvino=True, parakeet=True, **uhd, **strong), "de", "gpu",
         dict(ov_small, openvino_device="gpu")),
        (Hardware(openvino=True, **uhd), "en", "gpu", dict(ov_small, openvino_device="gpu")),
        # The NPU with an Arc GPU beside it, and with NVIDIA too.
        (Hardware(openvino=True, parakeet=True, **arc, **npu, **strong), "en", "npu",
         dict(ov_small, openvino_device="npu")),
        (Hardware(openvino=True, cuda=True, **arc, **npu), "ja", "npu",
         dict(ov_small, openvino_device="npu")),
        # The CPU target needs nothing at all.
        (Hardware(), "de", "cpu", dict(fw, model="small", device="cpu")),
    ]
    for hardware, language, target, expected in cases:
        case = (hardware, language, target)
        assert unavailable_reason(hardware, target) == "", case
        rec = recommend(hardware, language, target)
        _check_recommendation(rec, case)
        assert rec.values == expected, (case, rec.values)
        assert device_class(rec.values) == target, (case, rec.values)
        assert recommend(hardware, language, target.upper()) == rec, case

    # The acceptance machine: Auto as before, each target its own class.
    assert recommend(full, "de") == recommend(Hardware(cuda=True), "de")
    assert {device_class(recommend(full, "de", t).values) for t in ("cpu", "gpu", "npu")} == {
        "cpu", "gpu", "npu"
    }

    # The reasons say what was chosen, and nothing that is not so.
    for language in ("de", "ja", "auto"):
        reason = recommend(full, language, "cpu").reason
        assert reason.startswith("You chose the CPU"), reason
        assert "NVIDIA" not in reason, reason
    assert recommend(full, "ja", "cpu").reason.startswith(
        "You chose the CPU, and Parakeet does not understand Japanese."
    )
    assert recommend(Hardware(), "en", "cpu").reason.startswith("You chose the CPU. "), "lead"
    npu_rec = recommend(full, "de", "npu")
    assert npu_rec.reason.startswith("You chose the NPU, so your Intel AI Boost"), npu_rec.reason
    assert "German fine-tune has no OpenVINO version" in npu_rec.reason, npu_rec.reason
    assert npu_rec.summary == "OpenVINO · small · Intel NPU", npu_rec.summary
    assert npu_rec.download == "~245 MB", npu_rec.download  # int8: half of fp16
    assert "Intel NPU" in recommend(Hardware(openvino=True, npu=True), "en", "npu").reason
    uhd_rec = recommend(Hardware(openvino=True, **uhd), "de", "gpu")
    assert "your Intel UHD Graphics 770 runs Whisper's small model" in uhd_rec.reason, uhd_rec
    assert uhd_rec.summary == "OpenVINO · small · Intel GPU", uhd_rec.summary
    arc_rec = recommend(Hardware(openvino=True, parakeet=True, **arc), "de", "gpu")
    assert arc_rec.reason.startswith(
        "No usable NVIDIA graphics card found, so your Intel Arc A770 Graphics"
    ), arc_rec.reason
    assert "Parakeet" not in arc_rec.reason, arc_rec.reason
    assert recommend(full, "de", "gpu").reason == recommend(Hardware(cuda=True), "de").reason

    # Missing devices: the reason, never a setup on another class.
    missing = [
        (Hardware(), "gpu", "OpenVINO, the engine for Intel graphics, is not installed"),
        (Hardware(), "npu", "An NPU can only be used through OpenVINO, which is not installed."),
        (Hardware(openvino=True), "gpu", "OpenVINO reports no GPU"),
        (Hardware(openvino=True), "npu", "OpenVINO reports no NPU"),
        (Hardware(openvino=True, cuda=True, parakeet=True, **arc, **strong), "npu",
         "OpenVINO reports no NPU"),
        (Hardware(openvino=True, parakeet=True, **npu, **strong), "gpu", "OpenVINO reports no GPU"),
        # A GPU or NPU only counts through an installed backend.
        (Hardware(intel_gpu=True, gpu_name="Intel UHD Graphics"), "gpu", "is not installed"),
        (Hardware(npu=True), "npu", "which is not installed"),
    ]
    for hardware, target, words in missing:
        reason = unavailable_reason(hardware, target)
        assert words in reason and reason.endswith("."), (hardware, target, reason)
        try:
            rec = recommend(hardware, "de", target)
        except TargetUnavailable as exc:
            assert str(exc) == reason, (str(exc), reason)
        else:
            raise AssertionError(f"recommended {rec.values} for a missing {target}")
        for always in ("auto", "cpu"):
            assert unavailable_reason(hardware, always) == "", (hardware, always)
    assert unavailable_text("npu", "OpenVINO reports no NPU.") == (
        "Cannot optimize for the NPU: OpenVINO reports no NPU. "
        "Choose another option under “Optimize for”."
    )

    # A broken probe reads as no GPU and no NPU — never as one.
    for broken in (
        None,
        {},
        {"cuda": "yes", "openvino": [True]},
        {
            "cuda": {"available": "true"},
            "openvino": {"installed": "yes", "devices": [{"device": "NPU"}]},
        },
        {"openvino": {"installed": True, "devices": "GPU NPU", "error": "boom"}},
        {"openvino": {"installed": True, "devices": [None, 3, {"device": 7}], "error": None}},
    ):
        hardware = hardware_from_status(broken)
        assert unavailable_reason(hardware, "gpu") and unavailable_reason(hardware, "npu"), broken
        assert device_class(recommend(hardware, "de", "cpu").values) == "cpu", broken

    # An old config without the key reads "auto"; a stored target survives.
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "config.json"
        path.write_text('{"backend": "openvino", "openvino_device": "npu"}', encoding="utf-8")
        assert Config(path=path)["autoconfig_target"] == "auto"
        path.write_text('{"autoconfig_target": "npu"}', encoding="utf-8")
        assert Config(path=path)["autoconfig_target"] == "npu"


def _engine_recommendation_focus_and_live_typing():
    """"Focus:" and live typing. Balanced is the auto rule table unchanged.
    Quality: Whisper's large-v3 on an NVIDIA GPU and Fluid Speech Pro on
    Parakeet for every language but German (whose fine-tunes stay), the turbo
    on the CPU from 6 full cores. Speed: the CPU's Whisper model one size
    down — small, base below 4 full cores, small when the cores are unknown.
    An efficiency core counts half, so a 2P+8E laptop chip is no turbo CPU at
    Balanced. Live typing keeps the auto and CPU rules on faster-whisper —
    never Parakeet or OpenVINO, which cannot type while the user speaks — and
    an explicit GPU/NPU target keeps its engine but says live typing pauses.
    Old and hand-edited configs read "balanced"."""
    from listen_to_me import choices
    from listen_to_me.autoconfig import FOCUSES, normalize_focus, recommend
    from listen_to_me.autoconfig_hardware import Hardware, effective_cores
    from listen_to_me.config import DEFAULTS

    assert FOCUSES == ("quality", "balanced", "speed")
    assert [label for _value, label in choices.AUTOCONFIG_FOCUSES] == [
        "Quality",
        "Balanced (recommended)",
        "Speed",
    ]
    assert DEFAULTS["autoconfig_focus"] == "balanced"
    for odd in (None, "", "fast", 3, " Balanced "):
        assert normalize_focus(odd) == "balanced", odd
    assert normalize_focus(" QUALITY ") == "quality"

    fw_cuda = {"backend": "faster-whisper", "device": "cuda", "compute_type": "auto"}
    fw_cpu = {"backend": "faster-whisper", "device": "cpu", "compute_type": "auto"}
    pk = {"backend": "parakeet", "parakeet_quantization": "int8", "device": "cpu"}
    german_turbo = choices.GERMAN_TURBO_CT2
    arc = {"openvino": True, "arc_gpu": True, "gpu_name": "Intel Arc A770 Graphics"}
    strong = {"physical_cores": 8, "performance_cores": 8, "avx2": True, "x86": True}
    six = {"physical_cores": 6, "performance_cores": 6, "avx2": True, "x86": True}
    two = {"physical_cores": 2, "performance_cores": 2, "avx2": True, "x86": True}
    hybrid = {"physical_cores": 10, "performance_cores": 2, "avx2": True, "x86": True}

    assert effective_cores(Hardware(**hybrid)) == 6
    assert effective_cores(Hardware(physical_cores=10)) == 10  # P-cores unknown
    assert effective_cores(Hardware()) == 0

    # (hardware, language, focus, live typing, expected values)
    matrix = [
        # NVIDIA: Quality takes large-v3 except for German.
        (Hardware(cuda=True), "en", "quality", False, dict(fw_cuda, model="large-v3")),
        (Hardware(cuda=True), "auto", "quality", False, dict(fw_cuda, model="large-v3")),
        (Hardware(cuda=True), "de", "quality", False, dict(fw_cuda, model=german_turbo)),
        (Hardware(cuda=True), "en", "speed", False, dict(fw_cuda, model="large-v3-turbo")),
        (Hardware(cuda=True, parakeet=True), "de", "balanced", True,
         dict(fw_cuda, model=german_turbo)),
        # Parakeet: Quality takes Fluid Speech Pro except for German.
        (Hardware(parakeet=True), "en", "quality", False,
         dict(pk, parakeet_model="fluid-speech-pro")),
        (Hardware(parakeet=True, **arc), "auto", "quality", False,
         dict(pk, parakeet_model="fluid-speech-pro")),
        (Hardware(parakeet=True), "de", "quality", False,
         dict(pk, parakeet_model="parakeet-primeline-de")),
        (Hardware(parakeet=True), "en", "speed", False,
         dict(pk, parakeet_model="parakeet-tdt-0.6b-v3")),
        # The CPU's Whisper model per focus.
        (Hardware(**six), "ja", "balanced", False, dict(fw_cpu, model="small")),
        (Hardware(**six), "ja", "quality", False, dict(fw_cpu, model="large-v3-turbo")),
        (Hardware(**six), "de", "quality", False, dict(fw_cpu, model=german_turbo)),
        (Hardware(**strong), "ja", "speed", False, dict(fw_cpu, model="small")),
        (Hardware(**two), "ja", "speed", False, dict(fw_cpu, model="base")),
        (Hardware(**two), "ja", "balanced", False, dict(fw_cpu, model="small")),
        (Hardware(), "ja", "speed", False, dict(fw_cpu, model="small")),  # unknown
        (Hardware(physical_cores=16, avx2=False, x86=True), "ja", "quality", False,
         dict(fw_cpu, model="small")),
        # A hybrid laptop chip: 10 cores, but 6 full ones.
        (Hardware(**hybrid), "ja", "balanced", False, dict(fw_cpu, model="small")),
        (Hardware(**hybrid), "ja", "quality", False, dict(fw_cpu, model="large-v3-turbo")),
        # Live typing: faster-whisper, never Parakeet or OpenVINO on auto.
        (Hardware(parakeet=True, **strong), "de", "balanced", True,
         dict(fw_cpu, model=german_turbo)),
        (Hardware(parakeet=True, **arc, **strong), "en", "balanced", True,
         dict(fw_cpu, model="large-v3-turbo")),
        (Hardware(parakeet=True, **two), "de", "balanced", True, dict(fw_cpu, model="small")),
        (Hardware(parakeet=True, **two), "de", "speed", True, dict(fw_cpu, model="base")),
    ]
    for hardware, language, focus, live, expected in matrix:
        case = (hardware, language, focus, live)
        rec = recommend(hardware, language, "auto", focus, live)
        _check_recommendation(rec, case)
        assert rec.values == expected, (case, rec.values)
        assert recommend(hardware, language, "auto", focus.upper(), live) == rec, case

    # Balanced is the default, and the auto rule table without live typing.
    for hardware, language in (
        (Hardware(parakeet=True), "de"),
        (Hardware(cuda=True), "en"),
        (Hardware(**strong), "ja"),
        (Hardware(parakeet=True, **arc), "auto"),
    ):
        rec = recommend(hardware, language)
        assert recommend(hardware, language, "auto", "balanced", False) == rec
        assert recommend(hardware, language, "auto", "nonsense", None) == rec

    # The reasons say why.
    fluid = recommend(Hardware(parakeet=True), "en", "auto", "quality")
    assert "Fluid Speech Pro" in fluid.reason and fluid.download == "~0.8 GB", fluid
    large = recommend(Hardware(cuda=True), "en", "auto", "quality")
    assert "large-v3" in large.reason and large.download == "~3.0 GB", large
    live = recommend(Hardware(parakeet=True, **strong), "de", "auto", "balanced", True)
    assert "live typing" in live.reason, live.reason
    on_cpu = recommend(Hardware(parakeet=True, **two), "de", "cpu", "balanced", True)
    assert on_cpu.values["backend"] == "faster-whisper", on_cpu
    assert on_cpu.reason.startswith("You chose the CPU, and live typing"), on_cpu.reason
    speed = recommend(Hardware(**strong), "ja", "auto", "speed")
    assert "speed" in speed.reason, speed.reason
    named = recommend(Hardware(**hybrid), "ja").reason
    assert "10 cores, 2 of them performance cores" in named, named
    # An explicit GPU/NPU target keeps its engine and says live typing pauses.
    on_gpu = recommend(Hardware(parakeet=True, **arc), "en", "gpu", "balanced", True)
    assert on_gpu.values["backend"] == "openvino", on_gpu
    assert on_gpu.reason.endswith("pauses with this engine."), on_gpu.reason
    npu = {"openvino": True, "npu": True}
    assert "Live typing" in recommend(Hardware(**npu), "en", "npu", "balanced", True).reason
    assert "Live typing" not in recommend(Hardware(**npu), "en", "npu").reason
    return f"{len(matrix)} cases"


def _check_recommendation(rec, case) -> None:
    """What every recommendation must be, whatever it picked: exactly the
    keys its backend reads, each value a member of the dropdown it lands in —
    a renamed preset breaks this check, not the user's engine — never the
    language, only a model the backend can run, and the text a user reads."""
    from listen_to_me import choices
    from listen_to_me.autoconfig import Recommendation
    from listen_to_me.config import DEFAULTS
    from listen_to_me.parakeet_models import MODELS

    def values_of(pairs):
        return {value for value, _note in pairs}

    backend_keys = {
        "faster-whisper": {"backend", "model", "device", "compute_type"},
        "openvino": {"backend", "model", "openvino_device", "openvino_precision"},
        "parakeet": {"backend", "parakeet_model", "parakeet_quantization", "device"},
    }
    members = {
        "backend": values_of(choices.BACKENDS),
        "model": values_of(choices.MODEL_CHOICES),
        "device": set(choices.DEVICES),
        "compute_type": set(choices.COMPUTE_TYPES),
        "openvino_device": set(choices.OPENVINO_DEVICES),
        "openvino_precision": values_of(choices.OPENVINO_PRECISIONS),
        "parakeet_model": values_of(choices.PARAKEET_MODELS) & set(MODELS),
        "parakeet_quantization": values_of(choices.PARAKEET_QUANTIZATIONS),
    }
    assert isinstance(rec, Recommendation), case
    assert "language" not in rec.values, case
    assert set(rec.values) == backend_keys[rec.values["backend"]], (case, rec.values)
    for key, value in rec.values.items():
        assert key in DEFAULTS, (case, key)  # a renamed config key
        assert value in members[key], (case, key, value)
    if rec.values["backend"] == "openvino":
        assert choices.openvino_supports_model(rec.values["model"]), case
    assert rec.reason.strip() and rec.summary.strip(), case
    assert rec.reason.endswith("."), (case, rec.reason)
    assert rec.download.startswith("~") and rec.download.endswith("B"), (case, rec.download)


def _engine_recommendation_reads_the_probe():
    """`hardware_from_status` turns a `hardware_status()` dict into the
    recommender's Hardware: CUDA, OpenVINO and an Arc GPU only where
    openvino_device "gpu" reaches it — OpenVINO's "GPU" / "GPU.0", never an
    Arc card behind a UHD iGPU, an NPU, an Iris Xe, or without OpenVINO —
    Parakeet, the cores, AVX2 and the shortened names. A missing, malformed
    or failed probe falls back to the conservative answer — never raises,
    never invents hardware — and the CPU probes themselves answer with a
    bool or None. The /proc/cpuinfo parser reads only the first processor."""
    from listen_to_me import cpuinfo
    from listen_to_me.autoconfig import recommend
    from listen_to_me.autoconfig_hardware import Hardware, hardware_from_status, short_name

    status = {
        "cuda": {"available": False, "count": 0, "error": "no ctranslate2"},
        "openvino": {
            "installed": True,
            "devices": [
                {"device": "CPU", "name": "Intel(R) Core(TM) Ultra 7 155H"},
                {"device": "NPU", "name": "Intel(R) AI Boost"},
                {"device": "GPU.0", "name": "Intel(R) Arc(TM) Graphics (iGPU)"},
                {"device": "GPU.1", "name": "Intel(R) Arc(TM) A770 Graphics (dGPU)"},
            ],
            "error": None,
        },
        "parakeet": {"installed": True, "error": None},
        "cpu": {
            "physical_cores": 16,
            "performance_cores": 6,
            "logical": 22,
            "avx2": True,
            "x86": True,
            "name": "Intel(R) Core(TM) Ultra 7 155H",
            "error": None,
        },
        "model": {"target": "small", "cached": False, "error": None},
    }
    assert hardware_from_status(status) == Hardware(
        cuda=False,
        openvino=True,
        intel_gpu=True,
        arc_gpu=True,
        gpu_name="Intel Arc Graphics",  # GPU.0, what "gpu" runs on
        npu=True,
        npu_name="Intel AI Boost",
        parakeet=True,
        physical_cores=16,
        performance_cores=6,
        avx2=True,
        x86=True,
        cpu_name="Intel Core Ultra 7 155H",
    )
    with_cuda = dict(status, cuda={"available": True, "count": 1, "error": None})
    assert hardware_from_status(with_cuda).cuda is True

    def gpus(*devices):
        return dict(status, openvino=dict(status["openvino"], devices=list(devices)))

    cpu_npu = status["openvino"]["devices"][:2]
    # "gpu" is OpenVINO's alias for GPU.0, the iGPU when there is one: an Arc
    # card enumerated behind a UHD iGPU is out of reach, not recommended.
    behind_igpu = gpus(
        *cpu_npu,
        {"device": "GPU.0", "name": "Intel(R) UHD Graphics 770 (iGPU)"},
        {"device": "GPU.1", "name": "Intel(R) Arc(TM) A770 Graphics (dGPU)"},
    )
    # The GPU "gpu" does reach is still a GPU — the iGPU, by its own name.
    igpu = hardware_from_status(behind_igpu)
    assert (igpu.intel_gpu, igpu.arc_gpu, igpu.gpu_name) == (
        True,
        False,
        "Intel UHD Graphics 770",
    ), igpu
    for name, shown, arc in (
        ("Intel(R) Arc(TM) A770 Graphics (dGPU)", "Intel Arc A770 Graphics", True),
        ("Intel(R) Arc(TM) 140V GPU (16GB) (iGPU)", "Intel Arc 140V GPU (16GB)", True),
        ("Intel(R) Arc(TM) Graphics (iGPU)", "Intel Arc Graphics", True),
        ("Intel(R) Iris(R) Xe Graphics (iGPU)", "Intel Iris Xe Graphics", False),
        ("Intel(R) UHD Graphics", "Intel UHD Graphics", False),
        ("", "Intel graphics", False),  # a driver that reports no name
    ):
        only = hardware_from_status(gpus(*cpu_npu, {"device": "GPU", "name": name}))
        assert (only.intel_gpu, only.arc_gpu, only.gpu_name) == (True, arc, shown), (name, only)
    no_gpu = hardware_from_status(gpus(*cpu_npu))
    assert (no_gpu.intel_gpu, no_gpu.arc_gpu, no_gpu.gpu_name) == (False, False, ""), no_gpu
    assert (no_gpu.npu, no_gpu.npu_name) == (True, "Intel AI Boost"), no_gpu
    # The NPU: OpenVINO's "NPU" (or "NPU.<n>"), by name or as "Intel NPU".
    for device, name in (("NPU", ""), ("NPU.0", None), ("npu", "Intel(R) AI Boost")):
        only_npu = hardware_from_status(gpus({"device": device, "name": name}))
        assert only_npu.npu and not only_npu.intel_gpu, (device, only_npu)
        assert only_npu.npu_name == ("Intel AI Boost" if name else "Intel NPU"), only_npu
    no_npu = hardware_from_status(gpus(status["openvino"]["devices"][0]))
    assert (no_npu.npu, no_npu.npu_name, no_npu.intel_gpu) == (False, "", False), no_npu
    arc_named_cpu = dict(
        status,
        openvino={"installed": True, "devices": [{"device": "CPU", "name": "Intel Arc"}]},
    )
    assert hardware_from_status(arc_named_cpu).arc_gpu is False
    assert hardware_from_status(arc_named_cpu).intel_gpu is False
    # Listed devices without OpenVINO installed drive nothing.
    not_installed = dict(status, openvino=dict(status["openvino"], installed=False))
    assert hardware_from_status(not_installed) == Hardware(
        parakeet=True,
        physical_cores=16,
        performance_cores=6,
        avx2=True,
        x86=True,
        cpu_name="Intel Core Ultra 7 155H",
    ), hardware_from_status(not_installed)

    # Missing, malformed, failed: the conservative defaults, never an error.
    conservative = Hardware()
    for broken in (None, "status", [], {}, {"cpu": None}, {"cuda": "yes", "parakeet": [True]}):
        assert hardware_from_status(broken) == conservative, broken
    mangled = {
        "cuda": {"available": "true", "count": "1"},
        "openvino": {"installed": True, "devices": "GPU NPU"},
        "parakeet": {"installed": 1},
        "cpu": {
            "physical_cores": "8",
            "performance_cores": True,
            "avx2": "yes",
            "x86": 1,
            "name": 42,
        },
    }
    assert hardware_from_status(mangled) == Hardware(openvino=True), hardware_from_status(mangled)
    lopsided = {"cpu": {"physical_cores": 4, "performance_cores": 12}}
    assert hardware_from_status(lopsided).performance_cores == 4
    failed = {  # probe_cpu's answer when a probe raised
        "cpu": {
            "physical_cores": 0,
            "performance_cores": 0,
            "logical": 1,
            "avx2": None,
            "x86": None,
            "name": None,
            "error": "boom",
        }
    }
    assert recommend(hardware_from_status(failed), "de").values["model"] == "small"
    assert recommend(hardware_from_status(None), "ja").values == {
        "backend": "faster-whisper",
        "model": "small",
        "device": "cpu",
        "compute_type": "auto",
    }

    assert short_name("Intel(R) Core(TM) i7-8650U CPU @ 1.90GHz") == "Intel Core i7-8650U"
    assert short_name("12th Gen Intel(R) Core(TM) i7-1265U") == "12th Gen Intel Core i7-1265U"
    assert short_name("Intel(R) Arc(TM) A770 Graphics (dGPU)") == "Intel Arc A770 Graphics"
    assert short_name("AMD Ryzen 7 5800X 8-Core Processor") == "AMD Ryzen 7 5800X 8-Core Processor"
    assert short_name("Apple M2 Pro") == "Apple M2 Pro"
    assert short_name(None) == "" and short_name("x" * 500) == "x" * 64

    assert cpuinfo.has_avx2() in (True, False, None)
    assert cpuinfo.is_x86() in (True, False, None)
    name = cpuinfo.cpu_name()
    assert name is None or (isinstance(name, str) and name == " ".join(name.split()) and name)
    text = (
        "processor\t: 0\nvendor_id\t: GenuineIntel\nmodel name\t: Intel(R)  Core(TM) i5\n"
        "flags\t\t: fpu sse2 avx avx2 fma\n\nprocessor\t: 1\nflags\t\t: fpu\n"
    )
    fields = cpuinfo._parse_proc_cpuinfo(text)
    assert fields["model name"] == "Intel(R)  Core(TM) i5", fields
    assert "avx2" in fields["flags"].split() and fields["processor"] == "0", fields
    assert cpuinfo._parse_proc_cpuinfo("") == {}
    # aarch64 lists "Features", not "flags" — there is no AVX2 line to read.
    assert "flags" not in cpuinfo._parse_proc_cpuinfo("processor\t: 0\nFeatures\t: fp asimd\n")


def _clip_stats_verdicts():
    """clip_stats classifies a recorded clip: silence, a too-quiet signal and
    normal speech levels get distinct verdicts (drives the microphone test's
    result message). Needs numpy, so this runs only in the full self-test."""
    import numpy as np

    from listen_to_me.audio import SAMPLE_RATE
    from listen_to_me.diagnostics import clip_stats

    silent = clip_stats(np.zeros(SAMPLE_RATE, dtype="float32"))
    assert silent["verdict"] == "silent" and silent["peak"] == 0.0
    t = np.arange(SAMPLE_RATE, dtype="float32") / SAMPLE_RATE
    quiet = clip_stats((0.02 * np.sin(2 * np.pi * 220.0 * t)).astype("float32"))
    assert quiet["verdict"] == "quiet"
    ok = clip_stats((0.3 * np.sin(2 * np.pi * 220.0 * t)).astype("float32"))
    assert ok["verdict"] == "ok" and 0.0 < ok["rms"] < ok["peak"] <= 1.0
    assert clip_stats(np.zeros(0, dtype="float32"))["verdict"] == "silent"


def _help_content_renders():
    """The Help page renders to HTML with the CUDA content, working download
    links, and a table-of-contents entry plus anchor for every topic."""
    from listen_to_me import help_content

    html = help_content.help_html()
    assert "cublas" in html.lower()
    assert "developer.nvidia.com/cuda-downloads" in html
    assert help_content.HELP_TOPICS, "expected at least one help topic"
    for topic in help_content.HELP_TOPICS:
        assert topic["id"] and topic["title"] and topic["body"].strip()
        assert f'href="#{topic["id"]}"' in html  # table-of-contents link
        assert f'name="{topic["id"]}"' in html  # scroll target


def _ensure_qapp():
    """A QApplication must exist before any QPixmap/QWidget is created. Create
    one on a display-less platform (offscreen off Windows; Windows works headless
    with its native plugin) and reuse it for the rest of the process."""
    if sys.platform != "win32":
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtWidgets import QApplication

    return QApplication.instance() or QApplication([])


def _qt_icons():
    _ensure_qapp()  # QPixmap requires a QGuiApplication to exist first
    from listen_to_me.qtutil import tray_icon

    for state in ("idle", "recording", "processing"):
        assert not tray_icon(state).isNull()


def _glyph_icons():
    """Every painted sidebar/Home glyph renders to a non-empty pixmap."""
    _ensure_qapp()
    from listen_to_me.glyphs import GLYPH_NAMES, glyph_icon, glyph_pixmap

    for name in GLYPH_NAMES:
        assert not glyph_pixmap(name, "#888888").isNull(), name
    assert not glyph_icon("home", "#888888", "#4f6ef7").isNull()


def _styled_button(text: str, prop: str | None = None, name: str | None = None):
    """A QPushButton in one of the stylesheet's variants (theme.py) — the
    property/object name is what selects the variant rule."""
    from PySide6.QtWidgets import QPushButton

    button = QPushButton(text)
    if prop:
        button.setProperty(prop, True)
    if name:
        button.setObjectName(name)
    return button


def _theme_focus_visible():
    """Keyboard focus must be visible on every control the user can tab to.

    The stylesheet gives buttons a custom border, which switches Qt to
    stylesheet rendering and drops the native focus rect — before the :focus
    rules in theme.py, tabbing through the window changed not a single pixel.
    Rendered, not read off the style sheet, because only the render proves the
    rule actually applies. The size hint must stay put as well: a ring that
    widens the border would make the layout jump as focus moves.
    """
    from PySide6.QtCore import Qt
    from PySide6.QtWidgets import (
        QCheckBox,
        QLineEdit,
        QListWidget,
        QRadioButton,
        QVBoxLayout,
        QWidget,
    )

    app = _ensure_qapp()
    from listen_to_me.theme import apply_theme

    apply_theme(app)

    def _focus_changes(widget, name: str) -> None:
        host = QWidget()
        # Set as real Tab navigation does — some styles only paint the focus
        # ring after a keyboard-driven focus change.
        host.setAttribute(Qt.WidgetAttribute.WA_KeyboardFocusChange, True)
        layout = QVBoxLayout(host)
        elsewhere = QLineEdit()
        layout.addWidget(widget)
        layout.addWidget(elsewhere)
        host.show()
        elsewhere.setFocus(Qt.FocusReason.TabFocusReason)
        app.processEvents()
        hint, before = widget.sizeHint(), widget.grab().toImage()
        widget.setFocus(Qt.FocusReason.TabFocusReason)
        app.processEvents()
        after = widget.grab().toImage()
        assert before != after, f"{name} looks identical focused and unfocused"
        assert widget.sizeHint() == hint, f"{name} changes size when focused"
        host.deleteLater()

    _focus_changes(_styled_button("Apply"), "QPushButton")
    _focus_changes(_styled_button("Save", prop="accent"), "accent QPushButton")
    _focus_changes(
        _styled_button("Clear history", prop="destructive"), "destructive QPushButton"
    )
    _focus_changes(_styled_button("  Change hotkey", prop="quick"), "quick QPushButton")
    _focus_changes(_styled_button("Start recording", name="recordBtn"), "hero record button")
    _focus_changes(_styled_button("Cancel", name="heroCancel"), "hero cancel button")
    _focus_changes(QCheckBox("Beep on start/stop"), "QCheckBox")
    _focus_changes(QRadioButton("Toggle"), "QRadioButton")
    _focus_changes(QLineEdit("text"), "QLineEdit")
    # The settings sidebar sets `outline: 0`, which drops the native focus
    # rect, and styles its selected row the same with or without focus — so
    # Tab into it changed not a pixel until the focused row got a ring.
    nav = QListWidget()
    nav.setObjectName("nav")
    nav.addItems(["Home", "General"])
    nav.setCurrentRow(0)
    _focus_changes(nav, "settings sidebar (QListWidget#nav)")


def _theme_disabled_visible():
    """A disabled button must LOOK disabled — in every stylesheet variant.

    `QPushButton:disabled` and `QPushButton[accent="true"]` carry the same CSS
    specificity, so while the plain `:disabled` rule sat above the variant
    rules, the variant simply won: an accent or destructive button rendered
    pixel-identically enabled and disabled. Settings → Updates disables
    "Download & install" for the length of a GitHub round trip (and the hotkey
    picker's OK, and Clear history on an empty list, start out disabled too), so
    users clicked a button that still looked live, got nothing, and reported
    having to press it twice. Rendered, not read off the style sheet — only the
    render proves the rule applies. The size hint has to stay put as well, or
    every enable/disable would nudge the layout.
    """
    from PySide6.QtCore import Qt
    from PySide6.QtWidgets import QLineEdit, QVBoxLayout, QWidget

    app = _ensure_qapp()
    from listen_to_me.theme import apply_theme

    apply_theme(app)

    def _surface(image):
        """The button's fill, sampled above the label and inside the border —
        the part the variant rules paint."""
        return image.pixelColor(image.width() // 2, 4)

    def _disabled_changes(widget, name: str, *, surface: bool = True) -> None:
        host = QWidget()
        layout = QVBoxLayout(host)
        layout.addWidget(widget)
        # Park the focus somewhere else first. A focus ring appearing or
        # vanishing between the two renders differs all by itself and would
        # pass this check for a disabled state that changes nothing else.
        elsewhere = QLineEdit()
        layout.addWidget(elsewhere)
        host.show()
        elsewhere.setFocus(Qt.FocusReason.TabFocusReason)
        app.processEvents()
        hint, enabled = widget.sizeHint(), widget.grab().toImage()
        widget.setEnabled(False)
        app.processEvents()
        disabled = widget.grab().toImage()
        assert enabled != disabled, f"{name} looks identical enabled and disabled"
        # Dimming only the label is what let the accent button read as live:
        # the surface has to drop its colour cue too. Widgets that paint no
        # surface of their own (check boxes) pass surface=False.
        if surface:
            assert _surface(enabled) != _surface(disabled), (
                f"{name} keeps its surface colour when disabled"
            )
        assert widget.sizeHint() == hint, f"{name} changes size when disabled"
        host.deleteLater()

    _disabled_changes(_styled_button("Check now"), "QPushButton")
    _disabled_changes(
        _styled_button("Download && install", prop="accent"), "accent QPushButton"
    )
    _disabled_changes(
        _styled_button("Clear history", prop="destructive"), "destructive QPushButton"
    )
    _disabled_changes(_styled_button("  Change hotkey", prop="quick"), "quick QPushButton")
    _disabled_changes(_styled_button("Start recording", name="recordBtn"), "hero record button")
    # Check boxes fall into the same trap: the QSS rule that reserves their
    # focus ring switches them to stylesheet rendering, where the palette's
    # Disabled group stops applying. General greys out "restore the previous
    # clipboard" while clipboard_copy = "always" overrules it — an option that
    # no longer applies has to look that way. Only the label can dim (a check
    # box paints no surface), so this one checks the render alone.
    from PySide6.QtWidgets import QCheckBox

    _disabled_changes(QCheckBox("Restore previous clipboard content"), "QCheckBox", surface=False)

    # The renders above only exercise whatever scheme the test host runs in (CI
    # is light), so a dark-palette edit could bring the bug back for half the
    # users unseen. Check the tokens themselves for both, like the scroll-bar
    # contrast check does: a disabled button must shed the accent fill and the
    # danger red, and dim its label.
    from listen_to_me.theme import ACCENT_FILL, _DARK, _LIGHT

    for name, palette in (("light", _LIGHT), ("dark", _DARK)):
        ratio = _contrast(palette["disabled_bg"], ACCENT_FILL)
        assert ratio >= 2.0, f"{name} disabled surface vs the accent fill: {ratio:.2f}:1"
        for live in ("text", "danger"):
            ratio = _contrast(palette["disabled"], palette[live])
            assert ratio >= 1.5, f"{name} disabled label vs {live}: {ratio:.2f}:1"


def _voice_mic_widget():
    """Render the animated overlay icon through a few ticks in every state."""
    _ensure_qapp()
    from listen_to_me.voice_mic_widget import VoiceMicWidget

    widget = VoiceMicWidget()
    widget.setFixedSize(64, 64)
    widget.set_recording(True)
    widget.set_levels(0.8, 0.5, 0.2)
    for _ in range(5):
        widget._on_tick()
    assert not widget.grab().isNull()
    widget.set_recording(False)
    widget.set_processing(True)
    widget._on_tick()
    assert not widget.grab().isNull()

    # Download state (#110): a determinate percentage, an indeterminate sweep
    # and the way back. Every one of them has to paint — this replaces the mic
    # glyph with text and an arc, the one path the state animation never takes.
    widget.set_processing(False)
    for fraction in (0.0, 0.07, 0.42, 1.0, None):
        widget.set_progress(fraction)
        assert widget._progress_active is True
        widget._on_tick()
        assert not widget.grab().isNull()
    # Out-of-range input is clamped, never drawn as "-40%" or "250%".
    widget.set_progress(-2.0)
    assert widget._progress == 0.0
    widget.set_progress(9.0)
    assert widget._progress == 1.0
    widget.set_progress(None, active=False)
    assert widget._progress_active is False
    widget._on_tick()
    assert not widget.grab().isNull()
    widget.deleteLater()


def _download_progress_logic():
    """The download progress plumbing (#110): the watcher measures growth from
    a baseline, clamps an overshoot, reports an unknown total as "no
    percentage" rather than inventing one, and always ends with the "download
    over" call. Qt-free and offline — the hub helpers are only checked for not
    raising, since huggingface_hub may or may not be installed here."""
    import time

    from listen_to_me.progress import (
        DownloadWatcher,
        directory_size,
        hub_cache_dir,
        progress_text,
    )

    with tempfile.TemporaryDirectory() as tmp:
        folder = Path(tmp)
        assert directory_size(folder) == 0
        assert directory_size(folder / "does-not-exist") == 0
        (folder / "already-there.bin").write_bytes(b"x" * 400)
        # Partial blobs count: that is what a running download is writing.
        (folder / "model.bin.incomplete").write_bytes(b"y" * 600)
        assert directory_size(folder) == 1000

    # Baseline: what is already on disk when the watch starts is not progress.
    with tempfile.TemporaryDirectory() as tmp:
        folder = Path(tmp)
        (folder / "old.bin").write_bytes(b"x" * (4 * 1024 * 1024))
        reports: list = []
        watcher = DownloadWatcher(
            folder,
            (4 + 8) * 1024 * 1024,  # 4 MB already there, 8 MB still to come
            lambda label, fraction, done, total: reports.append((label, fraction, done, total)),
            label="Downloading test-model",
            poll_seconds=0.1,
        )
        with watcher:
            (folder / "new.bin").write_bytes(b"y" * (2 * 1024 * 1024))
            deadline = time.monotonic() + 5.0
            while not reports and time.monotonic() < deadline:
                time.sleep(0.05)
        assert reports, "the watcher reported nothing"
        label, fraction, done, total = reports[0]
        assert label == "Downloading test-model"
        assert done == 2 * 1024 * 1024  # the pre-existing 4 MB are not progress
        assert total == 8 * 1024 * 1024  # …and neither are they part of the total
        assert 0.24 < fraction < 0.26
        # Leaving the context always reports the end, so no display can stay
        # frozen at some percentage.
        assert reports[-1] == (None, None, 0, 0)

    # An unknown total means no percentage, and an overshoot is clamped.
    with tempfile.TemporaryDirectory() as tmp:
        folder = Path(tmp)
        watcher = DownloadWatcher(folder, None, lambda *args: None)
        assert watcher._total is None
        (folder / "big.bin").write_bytes(b"z" * 1024)
        reported: list = []
        watcher = DownloadWatcher(
            folder, 2 * 1024 * 1024, lambda *args: reported.append(args), poll_seconds=0.1
        )
        (folder / "huge.bin").write_bytes(b"z" * (4 * 1024 * 1024))
        watcher._report()
        assert reported and reported[0][1] == 1.0  # clamped, not 2.0

    # A total too small to be a real model is treated as unknown.
    with tempfile.TemporaryDirectory() as tmp:
        assert DownloadWatcher(Path(tmp), 4096, lambda *args: None)._total is None

    assert progress_text("Downloading small", 0.5) == "Downloading small 50%"
    assert "50%" in progress_text("Downloading small", 0.5, 1_000_000, 2_000_000)
    assert "%" not in progress_text("Downloading small", None)
    assert progress_text("", None) == ""

    # Local-only and non-raising whether or not huggingface_hub is installed
    # here. hub_repo_size never reaches the network in this check: a fake
    # huggingface_hub stands in for it and records the request.
    hub_cache_dir("OpenVINO/whisper-small-int8-ov")

    # The size lookup runs before the download starts, and model_info has no
    # timeout of its own: an unbounded request would hold the model load on a
    # stalled connection. A failing lookup costs the percentage only.
    import types

    from listen_to_me.progress import hub_repo_size

    calls: list = []

    class _FakeApi:
        def model_info(self, repo, **kwargs):
            calls.append(kwargs)
            if repo == "fails/lookup":
                raise TimeoutError("read timed out")
            big = types.SimpleNamespace(rfilename="model.bin", size=2 * 1024 * 1024)
            return types.SimpleNamespace(siblings=[big])

    saved_hub = sys.modules.get("huggingface_hub")
    fake_hub = types.ModuleType("huggingface_hub")
    fake_hub.HfApi = _FakeApi
    sys.modules["huggingface_hub"] = fake_hub
    try:
        assert hub_repo_size("some/repo", revision="abc") == 2 * 1024 * 1024
        assert hub_repo_size("fails/lookup") is None
    finally:
        if saved_hub is None:
            sys.modules.pop("huggingface_hub", None)
        else:
            sys.modules["huggingface_hub"] = saved_hub
    assert len(calls) == 2, calls
    for kwargs in calls:
        timeout = kwargs.get("timeout")
        assert timeout is not None and 0 < timeout <= 60, kwargs
    assert calls[0]["revision"] == "abc", calls

    # The repo a preset downloads from — an explicit id passes through, and
    # anything unresolvable costs the download its progress display, nothing else.
    from listen_to_me.transcriber import hub_repo_id

    assert hub_repo_id("Someone/faster-whisper-thing") == "Someone/faster-whisper-thing"
    assert hub_repo_id("") is None
    with tempfile.TemporaryDirectory() as tmp:
        assert hub_repo_id(tmp) is None  # a local model directory downloads nothing

    # Parakeet ships both quantizations in one repo, so the size of a download
    # is only the variant it actually fetches.
    from listen_to_me.parakeet_models import MODELS, download_filter

    v3 = MODELS["parakeet-tdt-0.6b-v3"]
    int8, fp32 = download_filter(v3, "int8"), download_filter(v3, None)
    assert int8("encoder-model.int8.onnx") and not int8("encoder-model.onnx")
    assert fp32("encoder-model.onnx") and fp32("encoder-model.onnx.data")
    assert not fp32("decoder_joint-model.int8.onnx")


class _StubApp:
    """Minimal stand-in for App, exposing just what the widgets read on
    construction. Backed by a real Config/TranscriptHistory in a temp dir."""

    def __init__(self, tmp: Path):
        from listen_to_me.config import Config
        from listen_to_me.history import TranscriptHistory

        self.cfg = Config(path=tmp / "config.json")
        self.history = TranscriptHistory(tmp / "history.json")
        self.history.add("A stored transcript for the self-test.")
        # Out-of-range timestamp (OverflowError in time.localtime): rendering
        # it must lose only the stamp — the Home page builds the recent list
        # during SettingsWindow construction, so a corrupt history.json must
        # never make the main window unconstructable.
        self.history.add("An entry with a corrupt timestamp.", timestamp=1e300)
        self.hotkeys = _StubHotkeys()
        self.transcriber = _StubTranscriber()
        self.posts: list = []  # events the UI posted (asserted by the tests)
        self.progress_reports: list = []  # App.progress() calls (download display)
        self.state = "idle"
        # Stands in for an event still sitting in App's queue: _poll() applies
        # it, exactly like the real 100 ms poll timer does.
        self.queued_state: str | None = None

    def post(self, *args, **kwargs):
        self.posts.append(args)

    def progress(self, label, fraction, done=0, total=0):
        self.progress_reports.append((label, fraction, done, total))

    def _poll(self):
        if self.queued_state is not None:
            self.state, self.queued_state = self.queued_state, None

    def _register_hotkey(self):
        self.hotkeys.running = True

    def apply_settings(self):
        pass


class _StubTranscriber:
    """What the Settings window reads off App.transcriber: the backend and the
    (device, precision) pair of the loaded model — None while nothing is."""

    def __init__(self):
        self.backend = "faster-whisper"
        self.runtime: tuple | None = None


class _StubHotkeys:
    def __init__(self):
        self.running = True
        self.combo: str | None = None

    def register(self, combo, mode="toggle"):
        self.combo, self.mode = combo, mode
        self.running = True

    def stop(self):
        self.running = False


def _overlay_position_is_anchored_to_its_monitor():
    """The floating icon comes back to the monitor it was dragged onto.

    Desktop coordinates alone cannot express that. They move whenever the
    arrangement, a resolution or the primary screen changes, and at logon the
    app is up before Windows has finished bringing up the secondary displays —
    the saved spot then lands on no screen and the icon falls back to the
    primary. That fallback used to be permanent (nothing ever looked again),
    which is exactly why the icon was back on the main screen after every
    reboot. So: the position is anchored to a monitor identity, and a saved
    position that cannot be honoured yet is retried, not given up on.

    The offscreen platform has a single screen that reports no identity at all,
    so `_screen_key` is stubbed to give it one; the multi-monitor situations are
    then reproduced through the config — a saved identity that matches no
    connected screen is exactly what a monitor that is not up yet looks like.
    """
    _ensure_qapp()
    from PySide6.QtCore import QPoint
    from PySide6.QtGui import QGuiApplication

    from listen_to_me import overlay as overlay_module
    from listen_to_me.overlay import Overlay

    # The identity itself: EDID fields when the driver reports them, the device
    # name as a fallback, and nothing at all when neither exists — an empty key
    # must stay empty, because a key that every screen shares would "match" the
    # wrong monitor instead of falling back to the coordinates.
    class _FakeScreen:
        def __init__(self, maker="", model="", serial="", name=""):
            self._v = (maker, model, serial, name)

        def manufacturer(self):
            return self._v[0]

        def model(self):
            return self._v[1]

        def serialNumber(self):
            return self._v[2]

        def name(self):
            return self._v[3]

    key = overlay_module._screen_key
    assert key(_FakeScreen("DEL", "U2723QE", "ABC123", r"\\.\DISPLAY2")) == "DEL|U2723QE|ABC123"
    assert key(_FakeScreen(name=r"\\.\DISPLAY2")) == r"\\.\DISPLAY2"
    assert key(_FakeScreen()) == ""

    screen = QGuiApplication.primaryScreen()
    geo = screen.geometry()
    home = (geo.left() + 40, geo.top() + 60)
    overlay_module._screen_key = lambda _s: "TEST-MONITOR"
    try:
        with tempfile.TemporaryDirectory() as tmp:
            stub = _StubApp(Path(tmp))
            overlay = Overlay(stub)
            ocfg = stub.cfg["overlay"]
            try:
                # A drag records the monitor and the offset inside it, not just
                # the desktop coordinates.
                overlay.win.move(*home)
                overlay.save_position()
                assert ocfg["screen"] == "TEST-MONITOR"
                assert (ocfg["rel_x"], ocfg["rel_y"]) == (40, 60)
                assert (ocfg["x"], ocfg["y"]) == home

                # Restart: the icon is where it was left.
                restarted = Overlay(stub)
                assert (restarted.win.x(), restarted.win.y()) == home
                restarted.destroy()

                # That monitor now sits at different desktop coordinates
                # (rearranged / new primary / resolution change): the stale
                # absolute position is off every screen, the anchor still finds
                # the monitor and the icon lands where the user put it.
                ocfg["x"], ocfg["y"] = -4000, -4000
                assert overlay._apply_saved_position()
                assert (overlay.win.x(), overlay.win.y()) == home

                # The monitor is not there (yet) — the logon race. The icon is
                # parked where it can be seen, but the saved position is NOT
                # given up on: the retry picks it up as soon as that monitor
                # answers.
                ocfg["screen"] = "not-connected"
                assert not overlay._apply_saved_position()
                overlay._restore_position()
                assert overlay._on_any_screen(), "the icon was parked off screen"
                assert overlay._place_timer.isActive(), "the saved position was given up on"
                ocfg["screen"] = "TEST-MONITOR"  # …the monitor comes up
                overlay._retry_place()
                assert (overlay.win.x(), overlay.win.y()) == home
                assert not overlay._place_timer.isActive()

                # A monitor that never returns must not leave a timer running:
                # the retry is bounded, and later hot-plug arrives as a screen
                # signal instead.
                ocfg["screen"] = "not-connected"
                overlay._restore_position()
                for _ in range(overlay_module._PLACE_RETRY_LIMIT):
                    overlay._retry_place()
                assert not overlay._place_timer.isActive()

                # Dragging settles it: what the user just chose must not be
                # overwritten by a pending restore of the older position.
                overlay._restore_position()
                assert overlay._place_timer.isActive()
                overlay.win.move(geo.left() + 10, geo.top() + 10)
                overlay.save_position()
                assert not overlay._place_timer.isActive()
                assert ocfg["screen"] == "TEST-MONITOR"

                # A position saved before the anchor existed (upgrade): it is
                # honoured as before AND anchored once, so the very next
                # monitor rearrangement does not misplace the icon again.
                ocfg["screen"] = ocfg["rel_x"] = ocfg["rel_y"] = None
                ocfg["x"], ocfg["y"] = geo.left() + 24, geo.top() + 32
                Overlay(stub).destroy()
                assert ocfg["screen"] == "TEST-MONITOR", "an old position was not anchored"
                assert (ocfg["rel_x"], ocfg["rel_y"]) == (24, 32)
                assert (ocfg["x"], ocfg["y"]) == (geo.left() + 24, geo.top() + 32)

                # Nothing saved at all stays unsaved: the first-run corner is
                # not a position anyone chose, so it must not be recorded as one.
                for k in ("x", "y", "screen", "rel_x", "rel_y"):
                    ocfg[k] = None
                Overlay(stub).destroy()
                assert ocfg["x"] is None and ocfg["screen"] is None

                # A restore must never fight a drag in progress — the drop
                # decides where the icon goes, and saves it.
                ocfg["x"], ocfg["y"] = -4000, -4000
                ocfg["screen"] = "not-connected"
                overlay.win.move(*home)
                overlay.win._drag_start = (QPoint(0, 0), QPoint(*home))
                overlay._restore_position()
                overlay._retry_place()
                assert (overlay.win.x(), overlay.win.y()) == home, "the drag was overruled"
                overlay.win._drag_start = None

                # Hand-edited junk costs the saved position, never the icon
                # (config.json is untrusted input; these keys default to null,
                # so nothing type-checks them on load).
                ocfg["x"], ocfg["y"] = "left", None
                ocfg["screen"], ocfg["rel_x"], ocfg["rel_y"] = 17, float("inf"), 2**40
                overlay._restore_position()
                assert overlay._on_any_screen()

                # A running download takes over the icon and the tooltip, and
                # keeps them across a state change — the model is fetched
                # *during* "processing", so a state update must not wipe it
                # (#110). Reporting the end puts the state wording back.
                overlay.set_state("processing")
                overlay.set_progress(0.35, "Downloading small 35%")
                assert overlay.win.mic._progress_active is True
                assert "35%" in overlay.win.toolTip()
                overlay.set_state("processing")
                assert "35%" in overlay.win.toolTip()
                overlay.set_progress(None, None)
                assert overlay.win.mic._progress_active is False
                assert "Transcribing" in overlay.win.toolTip()
                overlay.set_state("idle")
                assert "35%" not in overlay.win.toolTip()
            finally:
                overlay.destroy()
    finally:
        overlay_module._screen_key = key


def _overlay_icon_size_follows_the_setting():
    """`overlay.size` resizes the floating icon around the spot it was parked.

    Three halves: the hand-edited value degrades to the normal size instead of
    leaving the icon undrawable (`overlay.icon_size`); a size change applied
    from Settings keeps the icon's centre and persists the moved corner, so a
    restart does not shift it; and the Settings dropdown round-trips the value
    through `_collect`, the only path to disk, showing a hand-edited value as
    the size it is really drawn at.
    """
    from listen_to_me.overlay import ICON_SIZES, Overlay, icon_size
    from listen_to_me.settings_ui import SettingsWindow
    from listen_to_me.theme import apply_theme

    app = _ensure_qapp()
    apply_theme(app)
    assert [value for value, _label in ICON_SIZES] == ["small", "normal", "large"]
    assert icon_size("normal") == 64, "the default must stay the size every install had"
    assert icon_size("small") < 64 < icon_size("large")
    for junk in ("Large", "huge", "", None, 96, ["large"]):
        assert icon_size(junk) == 64, repr(junk)

    with tempfile.TemporaryDirectory() as tmp:
        stub = _StubApp(Path(tmp))
        ocfg = stub.cfg["overlay"]
        assert ocfg["size"] == "normal"
        overlay = Overlay(stub)
        try:
            assert overlay.win.width() == overlay.win.height() == 64
            assert overlay.win.mic.width() == 64
            overlay.win.move(300, 300)
            overlay.save_position()
            center = overlay.win.geometry().center()

            ocfg["size"] = "large"
            overlay.apply_size()
            assert overlay.win.width() == overlay.win.height() == icon_size("large")
            assert overlay.win.mic.width() == icon_size("large"), "the animation must fill the icon"
            assert abs(overlay.win.geometry().center().x() - center.x()) <= 1
            assert abs(overlay.win.geometry().center().y() - center.y()) <= 1
            assert (ocfg["x"], ocfg["y"]) == (overlay.win.x(), overlay.win.y()), (
                "the corner moved with the resize and must be saved"
            )
            overlay.apply_size()  # unchanged setting: nothing moves
            assert (ocfg["x"], ocfg["y"]) == (overlay.win.x(), overlay.win.y())

            # A restart draws it at the saved size, where it was left.
            restarted = Overlay(stub)
            try:
                assert restarted.win.width() == icon_size("large")
                assert (restarted.win.x(), restarted.win.y()) == (ocfg["x"], ocfg["y"])
            finally:
                restarted.destroy()

            # Never moved: the first-run corner is recomputed for the new size
            # and stays unsaved, like a first launch leaves it.
            ocfg["x"] = ocfg["y"] = ocfg["screen"] = ocfg["rel_x"] = ocfg["rel_y"] = None
            ocfg["size"] = "small"
            overlay.apply_size()
            assert overlay.win.width() == icon_size("small")
            from PySide6.QtGui import QGuiApplication

            geo = QGuiApplication.primaryScreen().availableGeometry()
            assert (overlay.win.x(), overlay.win.y()) == overlay._default_corner(geo)
            assert ocfg["x"] is None and ocfg["y"] is None
        finally:
            overlay.destroy()

        window = SettingsWindow(stub)
        try:
            combo = window.icon_size_combo
            assert [combo.itemData(i) for i in range(combo.count())] == ["small", "normal", "large"]
            assert combo.currentData() == "small"
            combo.setCurrentIndex(combo.findData("large"))
            assert window._collect()["overlay"]["size"] == "large"
        finally:
            window.deleteLater()
            app.processEvents()
        stub.cfg["overlay"]["size"] = "gigantic"
        hand_edited = SettingsWindow(stub)
        try:
            assert hand_edited.icon_size_combo.currentData() == "normal"
            assert hand_edited._collect()["overlay"]["size"] == "normal"
        finally:
            hand_edited.deleteLater()
            app.processEvents()


def _overlay_preview_anchor_places_the_bubble():
    """Where the transcript bubble is drawn — the pure half of #196.

    `reposition_bubble` used to compute the position inline from the icon, so
    nothing could assert it without a window on a screen. It now goes through
    two pure functions of (anchor point, bubble size, screen rectangle), and
    that is what makes both of these assertable headlessly at every edge and
    corner:

    - the icon anchor has to produce *exactly* what it produced before this
      setting existed. The expected table below was generated by running
      `git show main:src/listen_to_me/overlay.py`'s own expression over these
      inputs — not re-derived from the new code, which would agree with a
      rewrite that quietly moved every existing install's bubble.
    - the cursor anchor has to keep the bubble inside the screen and off the
      pointer. Off the pointer because a bubble there hides what is about to
      be clicked (and eats the click on any platform that ignores
      WindowTransparentForInput); inside the screen because half a preview is
      not a preview.
    - and it has to do that for a pointer **outside** `geo` as well. The
      first version of this check ran the pointer from `geo.left()`/`top()`
      to `geo.right()`/`bottom()` only, which is precisely why a missing
      lower bound in `_clear_of` shipped: every violating case has the
      pointer outside the rectangle, none inside it. `geo` is
      `availableGeometry()`, so "outside" is the ordinary desktop — a
      top-docked taskbar, a GNOME top bar, the macOS menu bar, a left-docked
      Windows taskbar — plus the pointer-on-no-screen case, where
      `_screen_geometry` pairs a point from nowhere with the icon's screen.

    And the degradation, because `preview_anchor` is untrusted, hand-editable
    input whose default is a string: `config._coerce` lets every string
    through unchanged, so this function is the only thing between an unknown
    value and an unplaced bubble.
    """
    from PySide6.QtCore import QRect

    from listen_to_me.overlay import (
        ANCHOR_CURSOR,
        ANCHOR_ICON,
        cursor_bubble_position,
        icon_bubble_position,
        preview_anchor,
    )

    # --- the anchor value itself ---------------------------------------
    assert preview_anchor("icon") == ANCHOR_ICON
    assert preview_anchor("cursor") == ANCHOR_CURSOR
    # Nothing else, and near-misses least of all: a "Cursor" that silently
    # became the cursor would make the value list meaningless, and a value
    # this code cannot place must land on the placement every install has.
    for junk in ("mouse", "Cursor", "ICON", "", " cursor", "pointer", None, 3, True, [], {"a": 1}):
        assert preview_anchor(junk) == ANCHOR_ICON, repr(junk)

    # Explicit rectangles, not the platform's own screen: the expected
    # geometry below has to be the same on every machine that runs this.
    _GEO = QRect(0, 0, 1000, 800)
    _GEO_OFFSET = QRect(-1280, -200, 1280, 1024)  # a monitor left of / above the primary

    # --- the icon anchor: character-identical to before #196 -----------
    for geo, icon_x, icon_y, width, height, expected in (
        (_GEO, 0, 0, 320, 60, (4, 72)),
        (_GEO, 0, 0, 120, 400, (4, 72)),
        (_GEO, 0, 0, 320, 780, (4, 4)),
        (_GEO, 935, 0, 320, 60, (676, 72)),
        (_GEO, 935, 0, 120, 400, (876, 72)),
        (_GEO, 935, 0, 320, 780, (676, 4)),
        (_GEO, 0, 735, 320, 60, (4, 667)),
        (_GEO, 0, 735, 120, 400, (4, 327)),
        (_GEO, 0, 735, 320, 780, (4, 4)),
        (_GEO, 935, 735, 320, 60, (676, 667)),
        (_GEO, 935, 735, 120, 400, (876, 327)),
        (_GEO, 935, 735, 320, 780, (676, 4)),
        (_GEO, 500, 400, 320, 60, (372, 472)),
        (_GEO, 500, 400, 120, 400, (472, 4)),
        (_GEO, 500, 400, 320, 780, (372, 4)),
        (_GEO, -40, -30, 320, 60, (4, 42)),
        (_GEO, -40, -30, 120, 400, (4, 42)),
        (_GEO, -40, -30, 320, 780, (4, 4)),
        (_GEO_OFFSET, -1280, -200, 320, 60, (-1276, -128)),
        (_GEO_OFFSET, -1280, -200, 320, 780, (-1276, -128)),
        (_GEO_OFFSET, -65, -200, 320, 60, (-324, -128)),
        (_GEO_OFFSET, -65, -200, 320, 780, (-324, -128)),
        (_GEO_OFFSET, -1280, 759, 320, 60, (-1276, 691)),
        (_GEO_OFFSET, -1280, 759, 320, 780, (-1276, -29)),
        (_GEO_OFFSET, -65, 759, 320, 60, (-324, 691)),
        (_GEO_OFFSET, -65, 759, 320, 780, (-324, -29)),
        (_GEO_OFFSET, -640, 312, 320, 60, (-768, 384)),
        (_GEO_OFFSET, -640, 312, 320, 780, (-768, -196)),
        (_GEO_OFFSET, -1320, -230, 320, 60, (-1276, -158)),
        (_GEO_OFFSET, -1320, -230, 320, 780, (-1276, -158)),
    ):
        got = icon_bubble_position(icon_x, icon_y, width, height, geo)
        assert got == expected, (geo, icon_x, icon_y, width, height, got, expected)

    # --- the cursor anchor: inside the screen, off the pointer ---------
    def _placed(px, py, width, height, geo, *, clears=True):
        x, y = cursor_bubble_position(px, py, width, height, geo)
        rect = QRect(x, y, width, height)
        assert geo.contains(rect), ("off screen", px, py, width, height, geo, rect)
        if clears:
            assert not rect.contains(px, py), ("over the pointer", px, py, geo, rect)
        return rect

    for geo in (_GEO, _GEO_OFFSET):
        # Every edge and every corner, plus the middle and — load-bearing —
        # the band inside the far edges where the bubble no longer fits on the
        # preferred side but the clamp alone would still slide it back over
        # the pointer. A pointer on the very last pixel is not a synthetic
        # case either: that is where the taskbar and every maximized window's
        # close button live.
        for px in (
            geo.left(),
            geo.left() + 1,
            geo.center().x(),
            geo.right() - 200,
            geo.right() - 20,
            geo.right() - 1,
            geo.right(),
        ):
            for py in (
                geo.top(),
                geo.top() + 1,
                geo.center().y(),
                geo.bottom() - 200,
                geo.bottom() - 20,
                geo.bottom() - 1,
                geo.bottom(),
            ):
                for width, height in ((320, 60), (320, 300), (120, 24)):
                    _placed(px, py, width, height, geo)
        # Below-right of the pointer where there is room for it…
        near = cursor_bubble_position(geo.left() + 100, geo.top() + 100, 320, 60, geo)
        assert near == (geo.left() + 116, geo.top() + 122), near
        # …and flipped to the other side of it at the far corner, per axis.
        far = cursor_bubble_position(geo.right() - 10, geo.bottom() - 10, 320, 60, geo)
        assert far[0] < geo.right() - 10 and far[1] < geo.bottom() - 10, far
        # A bubble larger than half the screen in ONE dimension still clears
        # the pointer: the other axis has the room to move it out of the way.
        for px, py in ((geo.center().x(), geo.center().y()), (geo.left(), geo.bottom())):
            _placed(px, py, geo.width() * 3 // 4, 200, geo)
            _placed(px, py, 320, geo.height() * 3 // 4, geo)
        # Larger than half in BOTH dimensions with the pointer in the middle
        # is the one case the two invariants cannot both hold in — no such
        # position exists — so staying on screen wins. Pinned, because
        # letting the bubble hang off the screen instead would be a change of
        # mind rather than a fix.
        stuck = _placed(
            geo.center().x(),
            geo.center().y(),
            geo.width() * 3 // 4,
            geo.height() * 3 // 4,
            geo,
            clears=False,
        )
        assert stuck.contains(geo.center()), stuck
        # And larger than the whole screen starts at the readable end (the
        # top-left margin) rather than at whatever a clamp happens to yield.
        assert cursor_bubble_position(
            geo.center().x(), geo.center().y(), geo.width() + 200, geo.height() + 200, geo
        ) == (geo.left() + 4, geo.top() + 4)

    # --- the cursor anchor with the pointer OUTSIDE geo ----------------
    # A 40 px panel docked at the top and a 62 px Windows taskbar on the left:
    # `geo` is availableGeometry, so the panel is a strip the pointer visits
    # and the rectangle does not contain. Measured values, because the failure
    # was quantitative — before the lower bound in `_clear_of`, the pointer at
    # y=0 put the bubble's top edge at y=22, i.e. 22 px inside the panel, and
    # the pointer at x=0 put its left edge at x=16 instead of 66.
    _TOP_PANEL = QRect(0, 40, 1920, 1040)
    _LEFT_PANEL = QRect(62, 0, 1858, 1040)
    assert cursor_bubble_position(500, 0, 320, 60, _TOP_PANEL) == (516, 44)
    assert cursor_bubble_position(0, 500, 320, 60, _LEFT_PANEL) == (66, 522)
    # A pointer from nowhere. `_screen_geometry` answers with the *icon's*
    # rectangle for a point on no screen at all (the gap between two monitors
    # of unequal height, a position left over from a monitor that went away),
    # so the point and the rectangle really can be this far apart — and a
    # bubble placed relative to the point alone lands off every screen: a
    # preview the app believes is up and the user never sees.
    assert cursor_bubble_position(-3000, -3000, 320, 60, _GEO) == (4, 4)
    assert cursor_bubble_position(9000, 9000, 320, 60, _GEO) == (676, 736)
    # A ring of pointers around and across each rectangle, negative origins
    # included. Every one of these must land inside `geo` *and* clear the
    # pointer: a rectangle wholly inside `geo` cannot contain a point outside
    # it, so for the pointer this block adds there is no trade-off between
    # the two invariants at all — which is what makes them both assertable
    # here without exception.
    for geo in (_GEO, _GEO_OFFSET, _TOP_PANEL, _LEFT_PANEL):
        for px in (
            geo.left() - 3000,
            geo.left() - 200,
            geo.left() - 40,
            geo.left() - 1,
            geo.center().x(),
            geo.right() + 1,
            geo.right() + 40,
            geo.right() + 200,
            geo.right() + 3000,
        ):
            for py in (
                geo.top() - 3000,
                geo.top() - 200,
                geo.top() - 40,
                geo.top() - 1,
                geo.center().y(),
                geo.bottom() + 1,
                geo.bottom() + 40,
                geo.bottom() + 200,
                geo.bottom() + 3000,
            ):
                for width, height in ((320, 60), (320, 300), (120, 24)):
                    _placed(px, py, width, height, geo)


def _overlay_preview_follows_the_pointer():
    """The live half of #196: one bubble, both anchors, and a tick that costs
    nothing while the pointer is still.

    Five ways this breaks with nothing looking wrong. `show_live` and `flash`
    are the same window, so an anchor honoured by only one of them reads as a
    bug rather than as a setting. The cursor anchor has to clamp against the
    screen the *pointer* is on, not the icon's — that is the whole point of
    it, and the icon's is a different rectangle on a mixed-scaling setup. It
    has to work with the floating icon switched off, which is the combination
    it is best at and which `_show_bubble`'s old "not while the icon is
    hidden" guard swallowed. The tracking rides App's 100 ms poll, so a still
    pointer must not reach the window at all — a reposition per tick is a
    bubble that flickers for the whole take. And the bubble must never take
    the click: at the pointer it is under the cursor by definition, so a
    preview that ate a click would eat it into the very field being dictated
    into.

    The pointer is stubbed rather than moved: the offscreen platform has one
    fake cursor and a check that drove the real one would be asserting about
    the platform plugin instead of about the placement.
    """
    _ensure_qapp()
    from PySide6.QtCore import QPoint, Qt

    from listen_to_me.overlay import (
        ANCHOR_CURSOR,
        ANCHOR_ICON,
        Overlay,
        cursor_bubble_position,
        icon_bubble_position,
    )

    with tempfile.TemporaryDirectory() as tmp:
        stub = _StubApp(Path(tmp))
        overlay = Overlay(stub)
        ocfg = stub.cfg["overlay"]
        try:
            overlay.set_visible(True)
            geo = overlay._screen_geometry()

            def _bubble_at():
                return (overlay.bubble.x(), overlay.bubble.y())

            def _bubble_size():
                return (overlay.bubble.width(), overlay.bubble.height())

            # --- the default is still placed from the icon ----------------
            assert ocfg["preview_anchor"] == ANCHOR_ICON
            overlay.flash("a finished transcript")
            assert overlay.bubble.isVisible()
            assert _bubble_at() == icon_bubble_position(
                overlay.win.x(), overlay.win.y(), *_bubble_size(), geo
            )

            # --- the cursor anchor, on both previews ----------------------
            pointer = QPoint(geo.left() + 120, geo.top() + 90)
            overlay._cursor_pos = lambda: pointer  # noqa: E731 — see the docstring
            ocfg["preview_anchor"] = ANCHOR_CURSOR
            for show in (overlay.flash, overlay.show_live):
                show("the same bubble, wherever it is drawn")
                assert overlay.bubble.isVisible(), show.__name__
                width, height = _bubble_size()
                expected = cursor_bubble_position(
                    pointer.x(), pointer.y(), width, height, overlay._screen_geometry(pointer)
                )
                assert _bubble_at() == expected, (show.__name__, _bubble_at(), expected)
                # Not where the icon anchor would have put it — otherwise the
                # setting would satisfy every assertion above and do nothing.
                assert _bubble_at() != icon_bubble_position(
                    overlay.win.x(), overlay.win.y(), width, height, geo
                ), show.__name__

            # --- the tick moves only what moved ---------------------------
            placements = []
            real_reposition = overlay.reposition_bubble

            def _counting_reposition():
                placements.append(_bubble_at())
                real_reposition()

            overlay.reposition_bubble = _counting_reposition
            overlay.tick_cursor_preview()
            assert not placements, "a still pointer re-placed the bubble"
            was = _bubble_at()
            pointer = QPoint(geo.right() - 30, geo.bottom() - 20)
            overlay.tick_cursor_preview()
            assert len(placements) == 1, placements
            assert _bubble_at() != was, "the bubble did not follow the pointer"
            overlay.tick_cursor_preview()
            assert len(placements) == 1, "the same pointer position was placed twice"
            # The other anchor does not follow the pointer at all…
            ocfg["preview_anchor"] = ANCHOR_ICON
            pointer = QPoint(geo.left() + 1, geo.top() + 1)
            overlay.tick_cursor_preview()
            assert len(placements) == 1, "the icon anchor followed the pointer"
            # …and neither does a bubble that is down: moving a bubble window
            # that was never shown segfaults Qt outright (offscreen platform).
            ocfg["preview_anchor"] = ANCHOR_CURSOR
            overlay._hide_bubble()
            pointer = QPoint(geo.left() + 400, geo.top() + 400)
            overlay.tick_cursor_preview()
            assert len(placements) == 1, "a hidden bubble was re-placed"
            overlay.reposition_bubble = real_reposition

            # --- with the floating icon switched off entirely -------------
            ocfg["enabled"] = False
            overlay.set_visible(False)
            assert not overlay.win.isVisible()
            pointer = QPoint(geo.left() + 300, geo.top() + 250)
            overlay.flash("no icon anywhere, and still a preview")
            assert overlay.bubble.isVisible(), "the cursor anchor still needs the icon"
            width, height = _bubble_size()
            assert _bubble_at() == cursor_bubble_position(
                pointer.x(), pointer.y(), width, height, overlay._screen_geometry(pointer)
            )
            # Hiding the icon does not take a cursor-anchored bubble with it —
            # it is not attached to the icon.
            overlay.set_visible(False)
            assert overlay.bubble.isVisible()
            # The icon anchor is the opposite on both counts: a bubble beside
            # an icon that is gone is a caption for nothing.
            ocfg["preview_anchor"] = ANCHOR_ICON
            overlay.set_visible(False)
            assert not overlay.bubble.isVisible(), "a bubble was left beside a hidden icon"
            overlay.flash("nothing to caption")
            assert not overlay.bubble.isVisible()

            # --- never takes focus, never takes the click -----------------
            flags = overlay.bubble.windowFlags()
            assert flags & Qt.WindowType.WindowTransparentForInput, "the bubble eats clicks"
            assert flags & Qt.WindowType.WindowDoesNotAcceptFocus
            assert overlay.bubble.testAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
            assert overlay.bubble.testAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
            # The icon must NOT be click-through — it is the start/stop button.
            assert not overlay.win.windowFlags() & Qt.WindowType.WindowTransparentForInput
            # always_on_top governs the bubble in both anchors, which is the
            # answer the Overlay page's hint gives — and toggling it must not
            # cost the click-through flag (Qt rebuilds the native window).
            for anchor in (ANCHOR_ICON, ANCHOR_CURSOR):
                ocfg["preview_anchor"] = anchor
                for wanted in (False, True):
                    ocfg["always_on_top"] = wanted
                    overlay.apply_always_on_top()
                    flags = overlay.bubble.windowFlags()
                    on_top = bool(flags & Qt.WindowType.WindowStaysOnTopHint)
                    assert on_top is wanted, (anchor, wanted)
                    assert flags & Qt.WindowType.WindowTransparentForInput, (anchor, wanted)

            # …and the flag alone is not the whole of staying on top (BACKLOG #59).
            # WS_EX_TOPMOST gets stripped behind Qt's back, raise_() only
            # orders the window against its Qt siblings, and the bubble has no
            # watchdog ladder of its own — so it re-asserts natively once, at
            # show time, on *itself* and not on the icon. The call is all an
            # offscreen run can see: SetWindowPos is Windows-only and the real
            # method returns early everywhere else, so it is recorded here
            # rather than executed.
            reasserted: list[object] = []
            real_reassert_topmost = overlay._reassert_topmost
            # Takes the same optional argument the real method does, and is
            # put back straight after: `apply_always_on_top` and the watchdog
            # ladder both call `_reassert_topmost()` with no argument at all,
            # so a recorder that only accepts one would turn any later call
            # into a TypeError instead of into a finding.
            overlay._reassert_topmost = lambda window=None: reasserted.append(window)
            try:
                ocfg["enabled"] = True
                ocfg["always_on_top"] = True
                for anchor in (ANCHOR_ICON, ANCHOR_CURSOR):
                    ocfg["preview_anchor"] = anchor
                    overlay.set_visible(True)
                    reasserted.clear()
                    overlay.flash("a bubble that has to stay on top")
                    assert overlay.bubble.isVisible(), anchor
                    assert reasserted == [overlay.bubble], (anchor, reasserted)
            finally:
                overlay._reassert_topmost = real_reassert_topmost
        finally:
            overlay.destroy()


def _overlay_bubble_caps_a_long_transcript():
    """The finished-transcript bubble is bounded, like the live one.

    The bubble is frameless, has no scrollbar and no maximum height, so the
    text it is handed decides its size. `show_live` has always kept only the
    last `_LIVE_TAIL_CHARS`; `flash` kept nothing back, so a recorded
    fifteen-minute meeting (system_audio.max_seconds) put a column of text
    taller than the screen over every window for the whole preview time.

    What is asserted here is the *shape* of the fix, not a character count:
    the label is shorter than the transcript, it is the transcript's opening
    (never its tail, which is the live preview's job), it ends on the "…" that
    says so, and the bubble is no taller than the screen it is drawn on —
    which is the failure anybody actually saw. A transcript that already fits
    has to come through untouched, or every normal dictation would grow an
    ellipsis it did not earn.
    """
    _ensure_qapp()
    from listen_to_me.overlay import Overlay

    with tempfile.TemporaryDirectory() as tmp:
        stub = _StubApp(Path(tmp))
        overlay = Overlay(stub)
        try:
            overlay.set_visible(True)
            geo = overlay._screen_geometry()

            short = "A dictated sentence that fits in the bubble."
            overlay.flash(short)
            assert overlay.bubble._label.text() == short, overlay.bubble._label.text()

            # A recorded meeting: one long paragraph, no line breaks to stop at.
            long_paragraph = "spoken words that nobody will read in a bubble " * 400
            overlay.flash(long_paragraph)
            shown = overlay.bubble._label.text()
            assert len(shown) < len(long_paragraph), len(shown)
            assert shown.endswith("…"), shown[-40:]
            assert long_paragraph.startswith(shown[:40]), shown[:40]
            assert overlay.bubble.height() <= geo.height(), (
                overlay.bubble.height(), geo.height()
            )

            # …and a dictated note: many short lines, few characters, a lot of
            # height. The line limit is what bites here, so a character-only
            # cut would leave this case exactly as tall as it was.
            many_lines = "\n".join(f"line {i}" for i in range(400))
            overlay.flash(many_lines)
            shown = overlay.bubble._label.text()
            assert shown.count("\n") < many_lines.count("\n"), shown.count("\n")
            assert shown.startswith("line 0\nline 1\n"), shown[:20]
            assert overlay.bubble.height() <= geo.height(), (
                overlay.bubble.height(), geo.height()
            )

            # The live preview keeps its own rule: the *end* of what was said
            # so far, which is the opposite cut and must not have moved.
            overlay.show_live(long_paragraph)
            live = overlay.bubble._label.text()
            assert live.startswith("…") and long_paragraph.endswith(live[1:]), live[:40]
        finally:
            overlay.destroy()


def _the_poll_ticks_the_cursor_preview():
    """`App._poll` is what drives #196's cursor tracking — the one line no
    overlay check can see.

    The overlay side of the anchor is complete and covered (placement, both
    previews, the still-pointer no-op), and all of it is dead code until
    something calls `tick_cursor_preview`. The tracking deliberately owns no
    timer — a second QTimer would have to be started and stopped with every
    take — so the only thing that can drive it is the 100 ms poll that already
    drains the event queue. That call sits in another module, out of reach of
    every overlay check, and a finished feature nobody calls looks exactly
    like one that works.

    `App._poll` is borrowed unbound onto a stub, the way
    `_recorder_events_carry_their_take` and
    `_hotkeys_route_to_their_own_source` borrow `_handle`: a real App needs a
    tray, a recorder and a transcriber, while the drain reads a queue and
    three attributes.

    Pinned on the stub: the tick happens; on every drain, not only the first
    (the pointer keeps moving while the user speaks); *after* the event
    handling, so a bubble a drained event has just put up is followed in the
    same tick instead of one tick late; added to the drain rather than put in
    place of the handling or the two riders that were there before; and
    skipped when the overlay is `None` — an Overlay that could not be
    constructed stays `None` for the whole run, and without the guard every
    poll tick would raise AttributeError out of a Qt slot.

    Then the same borrowed poll drives a real Overlay with a stubbed pointer,
    the only thing that shows both halves working as one: the bubble follows a
    pointer that moved, stays put for one that did not, and survives a
    placement that raises. The poll calls the tick bare — no `try` at the call
    site, like the two riders above it — so `tick_cursor_preview`'s own
    wrapper is what has to hold that last one; a raising tick would be a
    traceback out of a Qt slot every 100 ms for the rest of the session.
    """
    import queue

    from listen_to_me.app import App

    class _Overlay:
        """Records what the poll does to it, on the trace the stub App shares
        with it so the *order* of the two is visible."""

        def __init__(self, trace):
            self.trace = trace
            self.ticks = 0

        def tick_cursor_preview(self):
            self.ticks += 1
            self.trace.append("tick")

    class _App:
        # Borrowed unbound: a real App needs a tray, a recorder, a transcriber.
        _poll = App._poll

        def __init__(self, with_overlay=True):
            self.trace: list[str] = []
            self.overlay = _Overlay(self.trace) if with_overlay else None
            self.events: queue.Queue = queue.Queue()
            self.warned = self.clocked = 0

        def _handle(self, kind, payload):
            self.trace.append("handle")

        def _check_length_warning(self):
            self.warned += 1

        def _check_silent_microphone(self):
            pass

        def _check_silence_auto_stop(self):
            pass

        def _tick_recording_clock(self):
            self.clocked += 1

    app = _App()
    app._poll()
    assert app.overlay.ticks == 1, "the poll does not tick the cursor preview at all"
    app._poll()
    assert app.overlay.ticks == 2, app.overlay.ticks
    app.events.put(("live_text", "half a sentence"))
    app.events.put(("transcript", "the whole sentence"))
    app._poll()
    assert app.overlay.ticks == 3, app.overlay.ticks
    # The queue is still drained, the riders still run: the tick was added to
    # the poll, not put in place of what it already did.
    assert app.trace[-3:] == ["handle", "handle", "tick"], app.trace
    assert app.warned == 3 and app.clocked == 3, (app.warned, app.clocked)

    blind = _App(with_overlay=False)
    blind.events.put(("toggle", None))
    blind._poll()  # must not raise: there is nothing to tick
    assert blind.trace == ["handle"], blind.trace
    assert blind.warned == 1 and blind.clocked == 1

    # --- the same poll, a real bubble, a pointer that moves ---------------
    _ensure_qapp()
    from PySide6.QtCore import QPoint

    from listen_to_me.overlay import ANCHOR_CURSOR, Overlay, cursor_bubble_position

    class _PollApp(_StubApp):
        """A _StubApp a real Overlay attaches to, drained by the real poll.
        `_handle` stands in for the live-preview event that puts the bubble up
        (App._handle would need a tray and a recorder to get there)."""

        _poll = App._poll

        def __init__(self, tmp):
            super().__init__(tmp)
            self.overlay = None
            self.events: queue.Queue = queue.Queue()
            self.clocked = 0

        def _handle(self, kind, payload):
            self.overlay.show_live(str(payload))

        def _check_length_warning(self):
            pass

        def _check_silent_microphone(self):
            pass

        def _check_silence_auto_stop(self):
            pass

        def _tick_recording_clock(self):
            self.clocked += 1

    with tempfile.TemporaryDirectory() as tmp:
        app = _PollApp(Path(tmp))
        app.cfg["overlay"]["preview_anchor"] = ANCHOR_CURSOR
        app.overlay = Overlay(app)
        try:
            app.overlay.set_visible(True)
            geo = app.overlay._screen_geometry()
            # Stubbed, not moved: the offscreen platform has one fake cursor,
            # and driving it would assert about the platform plugin.
            pointer = QPoint(geo.left() + 140, geo.top() + 110)
            app.overlay._cursor_pos = lambda: pointer  # noqa: E731 — see above

            def _bubble_at():
                return (app.overlay.bubble.x(), app.overlay.bubble.y())

            def _at_pointer():
                return cursor_bubble_position(
                    pointer.x(),
                    pointer.y(),
                    app.overlay.bubble.width(),
                    app.overlay.bubble.height(),
                    app.overlay._screen_geometry(pointer),
                )

            # One drain: the event puts the bubble up, and the tick that
            # follows it in the same poll finds the pointer it was placed at.
            app.events.put(("live_text", "speaking while the pointer sits still"))
            app._poll()
            assert app.overlay.bubble.isVisible()
            placed = _bubble_at()
            assert placed == _at_pointer(), (placed, _at_pointer())

            # The pointer moves mid-take. Nothing posts an event for that —
            # the next poll tick is the only thing that can notice.
            pointer = QPoint(geo.right() - 60, geo.bottom() - 40)
            app._poll()
            moved = _bubble_at()
            assert moved != placed, "the bubble did not follow the pointer through the poll"
            assert moved == _at_pointer(), (moved, _at_pointer())

            # A pointer that has not moved costs the window nothing.
            app._poll()
            assert _bubble_at() == moved, "a still pointer moved the bubble"

            def _boom():
                raise RuntimeError("placement failed")

            app.overlay.reposition_bubble = _boom
            pointer = QPoint(geo.left() + 5, geo.top() + 5)
            app._poll()  # must not raise — the tick swallows its own failure
            assert _bubble_at() == moved, "a failed placement moved the bubble"
            assert app.clocked == 4, app.clocked
        finally:
            app.overlay.destroy()


def _the_take_starts_the_preview_its_anchor_needs():
    """Something has to *fill* the live-preview bubble — and which anchor is
    set decides whether anything does.

    Two conditions, one feature, and they drifted apart (#196):
    `Overlay.set_state("recording")` puts the bubble up on `live_preview`
    alone, while the producer of the text in it — `_live_preview_loop`, or a
    `post_preview=True` LiveTyper — was gated on `overlay.enabled` as well.
    With the cursor anchor and the floating icon switched off (the combination
    the anchor exists for, and the one the Settings hint, both READMEs and the
    changelog promise) the bubble came up at the pointer reading
    "● Listening…", followed the pointer for the whole take, and nothing ever
    replaced that string. No exception, no log line: a frozen placeholder is
    what "it works" looks like from the outside.

    The other direction matters just as much and is why this is not simply
    `live_preview` on its own: with the icon anchor and no icon on screen,
    `_show_bubble` refuses to draw at all, so a preview loop there would spend
    the model on partials that are thrown away — a decode loop nobody sees, on
    the machine of someone who turned the icon off.

    Asserted through `App._start_recording` borrowed unbound onto a stub — the
    way `_the_poll_ticks_the_cursor_preview` borrows `_poll` — and not by
    re-computing the gate here: a check that restates the expression agrees
    with any wrong expression it is copied from, and this bug *is* the
    expression. What the stub has to supply beyond it is small (a recorder, a
    state setter, a beep, the two producers) because the default
    `input_device` is `None`, which `resolve_input_device` passes straight
    through without enumerating any hardware.

    The producers are distinguished by which one runs, not by timing: the gate
    sits in an if/else whose other arm is `_warm_up_model`, so "warm-up ran"
    proves the preview thread was never created, and the preview arm signals
    an Event the thread sets from inside `_live_preview_loop`.
    """
    import threading

    from listen_to_me import app as app_module
    from listen_to_me.app import App
    from listen_to_me.choices import SOURCE_MIC
    from listen_to_me.config import Config
    from listen_to_me.overlay import ANCHOR_CURSOR, ANCHOR_ICON

    class _Recorder:
        def __init__(self):
            self.starts = 0

        def start(self, **kwargs):
            self.starts += 1

    class _LiveTyper:
        """Stands in for the real worker: it would load the model and type into
        the focused window. Only the flag it is handed is under test."""

        made: list[bool] = []

        def __init__(self, app, recording_id, post_preview):
            _LiveTyper.made.append(bool(post_preview))

        def start(self):
            pass

    class _App:
        # Borrowed unbound: a real App needs a tray, a transcriber, an injector.
        _start_recording = App._start_recording

        def __init__(self, tmp, *, live_typing=False):
            self.cfg = Config(path=tmp / "config.json")
            self.cfg["live_typing"] = live_typing
            self.recorder = _Recorder()
            self.state = "idle"
            self._recording_id = 0
            self._live_typer = None
            self._device_fallback_notified: dict = {}
            self.ran: list[str] = []
            self.previewing = threading.Event()

        def notify(self, *args, **kwargs):
            self.ran.append("notify")

        def post(self, *args, **kwargs):
            pass

        def _set_state(self, state):
            self.state = state

        def _beep(self, cue):
            pass

        def _live_typing_gate(self):
            return None  # only reached when cfg["live_typing"] is on

        def _live_preview_loop(self, recording_id):
            self.ran.append("preview")
            self.previewing.set()

        def _warm_up_model(self):
            self.ran.append("warm-up")

    def _producer(tmp, *, enabled, live_preview, anchor, live_typing=False):
        """Which of the two arms this configuration takes for one take."""
        app = _App(tmp, live_typing=live_typing)
        ocfg = app.cfg["overlay"]
        ocfg["enabled"] = enabled
        ocfg["live_preview"] = live_preview
        ocfg["preview_anchor"] = anchor
        _LiveTyper.made = []
        app._start_recording(SOURCE_MIC)
        # The take really started — otherwise every "no producer ran" below
        # would pass for the wrong reason.
        assert app.recorder.starts == 1, app.recorder.starts
        assert app.state == "recording", app.state
        if live_typing:
            assert app.ran == [], app.ran
            assert len(_LiveTyper.made) == 1, _LiveTyper.made
            return "live-typer-preview" if _LiveTyper.made[0] else "live-typer-only"
        assert not _LiveTyper.made, _LiveTyper.made
        if app.ran == ["warm-up"]:
            # The if/else is exclusive: the warm-up arm proves no thread was
            # started, with nothing to wait for.
            return "warm-up"
        assert app.previewing.wait(10), app.ran
        assert app.ran == ["preview"], app.ran
        return "preview"

    real_typer = app_module.LiveTyper
    app_module.LiveTyper = _LiveTyper
    try:
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            # THE FIX: the anchor the icon is not needed for gets its producer.
            assert (
                _producer(tmp, enabled=False, live_preview=True, anchor=ANCHOR_CURSOR) == "preview"
            ), "a cursor-anchored live preview would stay frozen at '● Listening…'"
            # …and the anchor that does need the icon still does not, because
            # _show_bubble would throw every partial away.
            assert (
                _producer(tmp, enabled=False, live_preview=True, anchor=ANCHOR_ICON) == "warm-up"
            ), "a decode loop ran for a bubble _show_bubble refuses to draw"
            # An unplaceable hand-edited value gates like the icon it degrades
            # to. `preview_anchor` is what the gate narrows through, so the
            # producer can never disagree with the placement about which
            # anchor is in force — today a bare `== "cursor"` would answer
            # these identically, and that is exactly the equivalence that
            # stops holding the moment PREVIEW_ANCHORS grows a third value or
            # the narrowing starts normalizing anything.
            for junk in ("mouse-pointer", "Cursor", "", None, 7):
                assert (
                    _producer(tmp, enabled=False, live_preview=True, anchor=junk) == "warm-up"
                ), repr(junk)
            # With the icon on, both anchors produce — unchanged behaviour.
            for anchor in (ANCHOR_ICON, ANCHOR_CURSOR):
                assert (
                    _producer(tmp, enabled=True, live_preview=True, anchor=anchor) == "preview"
                ), anchor
                # And the setting that switches the preview off outranks the
                # anchor: nothing shows the text, so nothing decodes it.
                assert (
                    _producer(tmp, enabled=True, live_preview=False, anchor=anchor) == "warm-up"
                ), anchor
                assert (
                    _producer(tmp, enabled=False, live_preview=False, anchor=anchor) == "warm-up"
                ), anchor
            # The live typer is the *other* consumer of the same gate: when it
            # runs it owns the decode loop and feeds the preview itself, so the
            # flag it is handed has to answer the anchor question too.
            assert (
                _producer(
                    tmp,
                    enabled=False,
                    live_preview=True,
                    anchor=ANCHOR_CURSOR,
                    live_typing=True,
                )
                == "live-typer-preview"
            ), "the live typer would not feed a cursor-anchored bubble"
            assert (
                _producer(
                    tmp, enabled=False, live_preview=True, anchor=ANCHOR_ICON, live_typing=True
                )
                == "live-typer-only"
            )
    finally:
        app_module.LiveTyper = real_typer


# Placement claims that were true while the bubble only ever sat beside the
# floating icon, and are wrong for anything anchored to the pointer (#196).
# One tuple, read by every half of the guard below — two copies of a phrase
# list drift exactly the way the wording it guards did.
_STALE_PLACEMENT_PHRASES = ("next to the icon", "beside the icon")


def _config_source_block(key: str) -> str | None:
    """The source text of one top-level `config.DEFAULTS` block, comments and all.

    `DEFAULTS` is a plain dict literal, so its comments are gone by the time
    the module is imported: a check that wants to assert about them cannot go
    through an attribute and has to read the file. Scoped to a single block
    rather than to the whole file on purpose — a phrase test spread over all
    of `config.py` would answer for keys the caller never meant to guard.

    Raises `AssertionError` when the block cannot be located, which is the
    reason this is a helper and not two inline `find()` calls: a renamed,
    moved or re-indented block has to fail loudly here, never quietly match
    nothing and hand the caller an empty string that passes every phrase test
    it is put to.

    Returns `None` when there is no `config.py` on disk to read. The one-file
    build ships compiled bytecode and no sources, so `--selftest` on the
    frozen exe — the release job's gate — has nothing to open. That is a
    missing *input*, deliberately kept apart from the loud failure above: a
    guard that cannot run says so and the caller reports the skip, while a
    block that moved still has to fail. Conflating the two would let a
    renamed block pass as "not checkable here".
    """
    from listen_to_me import config

    path = Path(getattr(config, "__file__", "") or "")
    if not path.is_file():
        return None

    source = path.read_text(encoding="utf-8")
    opening = f'\n    "{key}": {{\n'
    start = source.find(opening)
    assert start >= 0, f"no top-level {key!r} block in config.py — renamed or re-indented?"
    end = source.find("\n    },\n", start + len(opening))
    assert end > start, f"the {key!r} block in config.py is not closed at its own indent"
    block = source[start + len(opening) : end]
    assert block.strip(), f"the {key!r} block in config.py came back empty"
    return block


def _overlay_preview_anchor_round_trips():
    """The #196 setting survives the Settings window.

    `_collect()` is the only path to disk, so a key missing from it is a
    setting that cannot be saved at all — and this one is the shape that
    loses a value silently: the dropdown offers labels while the config holds
    values. The store is exercised through `_collect` + `_merge_section`, the
    two halves `_apply_values` uses for a nested section, rather than through
    `_apply_values` itself — that one re-registers the global hotkey and
    rewrites the autostart entry, neither of which a self-test should do to
    the machine it runs on.

    The stored value is normalized on the way in as well: a hand-edited
    anchor has to show the place the bubble will actually appear, not reset
    the dropdown to its first row while the config still says something else.
    """
    from listen_to_me.overlay import ANCHOR_CURSOR, ANCHOR_ICON
    from listen_to_me.settings_ui import SettingsWindow
    from listen_to_me.theme import apply_theme

    app = _ensure_qapp()
    apply_theme(app)

    source_note = ""
    with tempfile.TemporaryDirectory() as tmp:
        stub = _StubApp(Path(tmp))
        window = SettingsWindow(stub)
        try:
            combo = window.preview_anchor_combo
            # Every offered row is a value the placement knows about — the
            # list comes from overlay.py so it cannot drift from it.
            assert [combo.itemData(i) for i in range(combo.count())] == [
                ANCHOR_ICON,
                ANCHOR_CURSOR,
            ]
            # The label talks about where the text appears, not about anchors.
            assert combo.currentData() == ANCHOR_ICON
            assert combo.currentText() == "The floating icon"
            assert combo.itemText(1) == "The mouse pointer"
            assert window._collect()["overlay"]["preview_anchor"] == ANCHOR_ICON

            # The two checkboxes this dropdown governs must not name a place
            # themselves. Both said "next to the icon" — the wrong place with
            # the anchor on the pointer, and contradicted by the row sitting
            # directly beneath them. Wording, so nothing but a check like this
            # notices it going stale again.
            for box in (window.chk_o_preview, window.chk_o_live):
                for wording in (box.text(), box.toolTip()):
                    for phrase in _STALE_PLACEMENT_PHRASES:
                        assert phrase not in wording, (phrase, wording)

            # The same claim lives a third time, in `config.py`'s comments —
            # and that copy is the one that went stale while this very check
            # stayed green: `show_preview`'s comment still said the transcript
            # appears next to the icon long after both labels had stopped
            # saying it, and a reader caught it a pass later, which is exactly
            # the round a wording guard exists to save (BACKLOG #61). Read out of the
            # source rather than off an attribute, because the comments are
            # stripped at import and unreachable at runtime; `_config_source_block`
            # is what makes a renamed or moved block fail loudly instead of
            # matching nothing. Scoped to the `overlay` block and stopped
            # there on purpose — the claim is also prose in both README
            # settings tables and in the Settings hint, and a guard that grows
            # until it greps the repo is a different, worse check.
            overlay_block = _config_source_block("overlay")
            if overlay_block is None:
                # The frozen exe carries bytecode, not sources, so this half
                # has nothing to read — and the release job runs exactly that
                # exe. Reported as a note rather than failed: the comments it
                # guards cannot drift between the checkout that CI reads and
                # the build made from it, so the guard is covered where it can
                # actually run, and a release must not be held by a check whose
                # input the build format removed.
                source_note = "config.py comments unchecked — a frozen build ships no sources"
            else:
                for phrase in _STALE_PLACEMENT_PHRASES:
                    assert phrase not in overlay_block, (phrase, overlay_block)

            combo.setCurrentIndex(combo.findData(ANCHOR_CURSOR))
            values = window._collect()
            assert values["overlay"]["preview_anchor"] == ANCHOR_CURSOR
            # Part of the unsaved-changes snapshot too, or Save would not know
            # the page changed at all.
            assert values != window._saved_snapshot
            SettingsWindow._merge_section(stub.cfg["overlay"], values["overlay"])
            assert stub.cfg["overlay"]["preview_anchor"] == ANCHOR_CURSOR
            # …and it comes back out of the config onto the page.
            reopened = SettingsWindow(stub)
            try:
                assert reopened.preview_anchor_combo.currentData() == ANCHOR_CURSOR
                assert reopened.preview_anchor_combo.currentText() == "The mouse pointer"
            finally:
                reopened.deleteLater()
                app.processEvents()

            # A hand-edited value shows what will actually happen instead of
            # row 0 over a config that says something else.
            stub.cfg["overlay"]["preview_anchor"] = "mouse-pointer"
            hand_edited = SettingsWindow(stub)
            try:
                assert hand_edited.preview_anchor_combo.currentData() == ANCHOR_ICON
                assert hand_edited._collect()["overlay"]["preview_anchor"] == ANCHOR_ICON
            finally:
                hand_edited.deleteLater()
                app.processEvents()
        finally:
            window.deleteLater()
            app.processEvents()

    # Empty from a source checkout, so the report reads as a plain OK there
    # and names the skipped half only where it was actually skipped.
    return source_note


def _overlay_counts_the_recording_time():
    """The floating icon counts the running take up, like the tray does.

    The clock rides App's 100 ms poll, so it must only ever apply to a take
    that is actually running: a tick draining just after the recording ended
    would otherwise freeze a counter onto an idle icon. A running download
    still owns the icon, and the tooltip and the accessible description stay
    the same sentence (an icon-only control is unreadable through the tooltip
    alone)."""
    _ensure_qapp()
    from listen_to_me.overlay import Overlay

    with tempfile.TemporaryDirectory() as tmp:
        stub = _StubApp(Path(tmp))
        overlay = Overlay(stub)
        try:
            # Entering the state starts from the clock-free wording; the first
            # tick puts the counter in, sharing the tray's formatting.
            overlay.set_state("recording")
            assert "Recording…" in overlay.win.toolTip(), overlay.win.toolTip()
            overlay.set_elapsed(72)
            assert "Recording 1:12…" in overlay.win.toolTip(), overlay.win.toolTip()
            # Tooltip and accessible description are one string, always.
            assert overlay.win.toolTip() == overlay.win.accessibleDescription()

            # A download owns the icon while it runs — a clock tick must not
            # take it away (the model is fetched during a take's processing,
            # and the same rule applies to every progress display).
            overlay.set_progress(0.4, "Downloading small 40%")
            overlay.set_elapsed(73)
            assert "40%" in overlay.win.toolTip(), overlay.win.toolTip()
            overlay.set_progress(None, None)
            assert "Recording 1:13…" in overlay.win.toolTip(), overlay.win.toolTip()

            # Leaving the state clears the counter, and a late tick from the
            # finished take is ignored rather than re-labelling an idle icon.
            overlay.set_state("idle")
            overlay.set_elapsed(74)
            tip = overlay.win.toolTip()
            assert "Recording" not in tip and "Idle" in tip, tip

            # Whatever the clock hands over, the label renders — this runs
            # inside the poll timer and must never raise there.
            overlay.set_state("recording")
            for value in (None, -5, float("nan"), "nonsense"):
                overlay.set_elapsed(value)
                assert "Recording" in overlay.win.toolTip(), value
        finally:
            overlay.destroy()


def _too_short_take_explains_hold_mode():
    """A take under the 0.3 s floor says why in hold mode.

    There it is almost always a tap — the hotkey pressed and let go the way
    toggle mode is used — so the message names the combination and says it has
    to stay down. Each source reads its own mode and its own hotkey; toggle
    mode, an empty combination (no hotkey started that take) and a config that
    cannot be read keep the plain sentence."""
    from listen_to_me.app import too_short_message
    from listen_to_me.choices import SOURCE_MIC, SOURCE_SYSTEM

    plain = "Recording too short — nothing inserted."
    cfg = {
        "hotkey": "<ctrl>+<alt>+<space>",
        "hotkey_mode": "toggle",
        "system_audio": {"hotkey": "<ctrl>+<alt>+m", "hotkey_mode": "hold"},
    }
    assert too_short_message(cfg, SOURCE_MIC) == plain
    assert too_short_message(cfg, SOURCE_SYSTEM) == (
        f"{plain} In hold mode, keep “Ctrl+Alt+M” held down while you speak."
    ), too_short_message(cfg, SOURCE_SYSTEM)
    cfg["hotkey_mode"] = "hold"
    assert too_short_message(cfg, SOURCE_MIC) == (
        f"{plain} In hold mode, keep “Ctrl+Alt+Space” held down while you speak."
    ), too_short_message(cfg, SOURCE_MIC)
    # Never the raw pynput token in the sentence.
    assert "<ctrl>" not in too_short_message(cfg, SOURCE_MIC)
    cfg["system_audio"]["hotkey"] = ""  # the second source is off
    assert too_short_message(cfg, SOURCE_SYSTEM) == plain
    # A config that cannot be read costs the hint, never the message.
    assert too_short_message({}, SOURCE_MIC) == plain
    assert too_short_message({"hotkey_mode": "hold"}, SOURCE_MIC) == plain
    assert too_short_message(None, SOURCE_MIC) == plain


def _transcription_is_counted():
    """A long transcription is counted on every surface, a short one is not.

    A fifteen-minute system-audio take can transcribe for minutes on the CPU,
    and a "Transcribing…" that does not move for that long cannot be told from
    a hung app. App feeds the clock only after `_PROCESSING_CLOCK_AFTER_S`, so a
    dictation keeps the plain word; the tray, the floating icon (tooltip and a
    bubble that is up) and the hotkey's "still transcribing" answer all name
    the same second. A transcript already flashing in the bubble is never
    replaced by the clock: `flash_text` is drained before the "done" that ends
    the state, and a tick may land in between.

    `_tick_recording_clock` is borrowed unbound onto a stub for the reason
    `_take_is_warned_about_its_own_cap` gives: it runs inside the 100 ms
    poll of a real App."""
    import time

    from listen_to_me.app import (
        _PROCESSING_CLOCK_AFTER_S,
        STATE_IDLE,
        STATE_PROCESSING,
        STATE_RECORDING,
        App,
        still_transcribing_message,
    )
    from listen_to_me.tray import transcribing_label

    assert transcribing_label() == "Transcribing…"
    assert transcribing_label(72) == "Transcribing for 1:12…"
    # Rendered inside the poll timer: garbage reads 0:00, never raises.
    assert transcribing_label(float("nan")) == "Transcribing for 0:00…"

    plain = "Still transcribing the previous recording…"
    assert still_transcribing_message(0) == plain
    assert still_transcribing_message(_PROCESSING_CLOCK_AFTER_S - 0.5) == plain
    assert still_transcribing_message(72) == (
        "Still transcribing the previous recording (1:12 so far)…"
    )
    for bad in (None, "nonsense", float("nan"), float("inf")):
        assert still_transcribing_message(bad) == plain, repr(bad)

    class _Surface:
        def __init__(self):
            self.ticks: list = []

        def set_elapsed(self, seconds):
            self.ticks.append(seconds)

    class _App:
        _tick_recording_clock = App._tick_recording_clock
        _processing_elapsed = App._processing_elapsed

        def __init__(self, state, started_ago):
            self.state = state
            now = time.monotonic()
            self._recording_started = now - 30
            self._processing_started = now - started_ago
            self._clock_seconds = -1
            self.tray = _Surface()
            self.overlay = _Surface()
            self._settings_window = None

    short = _App(STATE_PROCESSING, 2)
    short._tick_recording_clock()
    assert short.tray.ticks == [] and short.overlay.ticks == [], "a dictation was counted"
    assert short._processing_elapsed() >= 2

    long_take = _App(STATE_PROCESSING, 72)
    long_take._tick_recording_clock()
    # The transcription's own clock, never the 30 s the take recorded for.
    assert long_take.tray.ticks == [72], long_take.tray.ticks
    assert long_take.overlay.ticks == [72], long_take.overlay.ticks
    long_take._tick_recording_clock()  # the same whole second: nothing re-rendered
    assert long_take.tray.ticks == [72]

    recording = _App(STATE_RECORDING, 72)
    recording._tick_recording_clock()
    assert recording.tray.ticks == [30], recording.tray.ticks
    idle = _App(STATE_IDLE, 72)
    idle._tick_recording_clock()
    assert idle.tray.ticks == [] and idle._processing_elapsed() == 0.0

    # The floating icon: tooltip, accessible description and a bubble that is up.
    _ensure_qapp()
    from listen_to_me.overlay import Overlay

    with tempfile.TemporaryDirectory() as tmp:
        stub = _StubApp(Path(tmp))
        overlay = Overlay(stub)
        try:
            overlay.set_state("recording")
            overlay.set_elapsed(30)
            overlay.set_state("processing")
            # The take's clock does not carry over into the transcription.
            assert "Transcribing…" in overlay.win.toolTip(), overlay.win.toolTip()
            overlay.set_elapsed(72)
            assert "Transcribing for 1:12…" in overlay.win.toolTip(), overlay.win.toolTip()
            assert overlay.win.toolTip() == overlay.win.accessibleDescription()

            shown: list[str] = []
            overlay.show_live = shown.append
            overlay._bubble_visible = lambda: True
            overlay.set_elapsed(73)
            assert shown == ["Transcribing for 1:13…"], shown
            # The finished transcript is flashing: the clock leaves it alone.
            shown.clear()
            overlay._flash_timer.start(60_000)
            overlay.set_elapsed(74)
            assert shown == [], shown
            overlay._flash_timer.stop()
            # No bubble up: only the tooltip counts.
            overlay._bubble_visible = lambda: False
            overlay.set_elapsed(75)
            assert shown == [] and "1:15" in overlay.win.toolTip()

            overlay.set_state("idle")
            overlay.set_elapsed(76)
            assert "Transcribing" not in overlay.win.toolTip(), overlay.win.toolTip()
        finally:
            overlay.destroy()


def _overlay_lists_recent_transcripts():
    """The floating icon's menu offers the last few transcripts, like the tray.

    Same store, same bound, same copy path — someone working from the floating
    icon may have the tray switched off entirely, so the shortcut past
    "Settings → History" has to exist on this menu too. An unreadable or empty
    history is named rather than shown as an empty list."""
    _ensure_qapp()
    from listen_to_me import tray as tray_module
    from listen_to_me.overlay import Overlay

    with tempfile.TemporaryDirectory() as tmp:
        stub = _StubApp(Path(tmp))
        overlay = Overlay(stub)
        try:
            overlay._fill_recent_menu()
            labels = [action.text() for action in overlay._recent_menu.actions()]
            # _StubApp seeds two transcripts; newest first, as the store hands
            # them over — the same order the tray renders — then a separator
            # and the way to the archive, as on the tray.
            # Each numbered as its access key, so the keyboard reaches the
            # one before last with a single digit.
            assert labels == [
                "&1 An entry with a corrupt timestamp.",
                "&2 A stored transcript for the self-test.",
                "",
                tray_module._HISTORY_LINK_LABEL,
            ], labels
            assert overlay._recent_menu.actions()[2].isSeparator()
            stub.posts.clear()
            overlay._recent_menu.actions()[-1].trigger()
            assert stub.posts == [("history",)], stub.posts

            # One menu line whatever the dictation did: no line breaks, elided,
            # and its "&" doubled so Qt renders it instead of eating it as the
            # mnemonic marker.
            stub.history.add("Fish & chips\nsecond line " + "long " * 30)
            overlay._fill_recent_menu()
            label = overlay._recent_menu.actions()[0].text()
            assert label.startswith("&1 Fish && chips second line long"), label
            assert "\n" not in label and label.endswith("…"), label

            # Clicking one copies that transcript verbatim — line breaks and a
            # single "&", exactly as it was stored.
            stub.posts.clear()
            overlay._recent_menu.actions()[0].trigger()
            assert len(stub.posts) == 1 and stub.posts[0][0] == "copy_text", stub.posts
            assert stub.posts[0][1].startswith("Fish & chips\nsecond line"), stub.posts

            # Bounded, and by the *same* number as the tray: the menu is a
            # shortcut, the History page is the archive.
            for i in range(10):
                stub.history.add(f"Transcript number {i}")
            overlay._fill_recent_menu()
            # The bound plus the separator and the History link under it.
            assert len(overlay._recent_menu.actions()) == tray_module._RECENT_LIMIT + 2
            assert overlay._recent_menu.actions()[0].text() == "&1 Transcript number 9"
            assert overlay._recent_menu.actions()[tray_module._RECENT_LIMIT - 1].text() == (
                f"&{tray_module._RECENT_LIMIT} Transcript number {10 - tray_module._RECENT_LIMIT}"
            )

            stub.history.clear()
            overlay._fill_recent_menu()
            actions = overlay._recent_menu.actions()
            assert [a.text() for a in actions] == [
                "No transcripts yet", "", tray_module._HISTORY_LINK_LABEL,
            ], [a.text() for a in actions]
            assert not actions[0].isEnabled()
            assert actions[-1].isEnabled(), "the way to History must stay clickable"
        finally:
            overlay.destroy()


def _overlay_menu_follows_the_state():
    """The floating icon's menu says what a click on it will do.

    The toggle entry is labelled after the state — the tray's wording, so the
    two menus can never describe the same app differently — and the cancel
    entry is only offered while there is something to cancel ("Cancel
    recording" during a take, "Don't insert this transcript" while it is
    transcribed), because App drops a cancel when idle and a menu entry that
    does nothing reads as a broken one. The state is re-read when the menu opens, so an entry can
    never advertise a state the app has already left."""
    _ensure_qapp()
    from PySide6.QtCore import QPoint

    from listen_to_me.overlay import Overlay

    with tempfile.TemporaryDirectory() as tmp:
        stub = _StubApp(Path(tmp))
        overlay = Overlay(stub)
        try:
            assert overlay._act_toggle.text() == "Start recording"
            assert not overlay._act_cancel.isVisible()

            # App sets its own state before it feeds the overlay — the stub
            # follows the same order.
            stub.state = "recording"
            overlay.set_state("recording")
            assert overlay._act_toggle.text() == "Stop recording (insert text)"
            assert overlay._act_cancel.isVisible()

            assert overlay._act_cancel.text() == "Cancel recording"

            # While the take is transcribed the same entry holds its text back
            # from the cursor instead — the decode cannot be cancelled, the
            # insertion can (App._withhold_transcript).
            stub.state = "processing"
            overlay.set_state("processing")
            assert overlay._act_toggle.text() == "Start recording"
            assert overlay._act_cancel.isVisible()
            assert overlay._act_cancel.text() == "Don't insert this transcript"
            assert "History" in overlay._act_cancel.toolTip()

            stub.state = "idle"
            overlay.set_state("idle")
            assert not overlay._act_cancel.isVisible()

            # A state change the overlay never saw (its set_state is fed by
            # App, the menu is opened by the user) still reaches the entries:
            # show_menu re-reads the app right before the popup.
            stub.state = "recording"
            overlay.show_menu(QPoint(0, 0))
            overlay._menu.hide()
            assert overlay._act_toggle.text() == "Stop recording (insert text)"
            assert overlay._act_cancel.isVisible()

            # Both entries still post the events they always did.
            stub.posts.clear()
            overlay._act_toggle.trigger()
            overlay._act_cancel.trigger()
            assert stub.posts == [("toggle",), ("cancel",)], stub.posts

            # "Pause hotkey" carries the app's pause state, re-read when the
            # menu opens like everything else on it — the tick is the only
            # thing telling a paused app apart from a broken one, and an App
            # that refuses the pause (mid-recording) has to be able to put it
            # back. getattr's default keeps a stub without the flag unticked.
            stub.state = "idle"
            overlay.show_menu(QPoint(0, 0))
            overlay._menu.hide()
            assert not overlay._act_pause.isChecked()
            stub.hotkey_paused = True
            overlay.show_menu(QPoint(0, 0))
            overlay._menu.hide()
            assert overlay._act_pause.isChecked()
            stub.posts.clear()
            overlay._act_pause.trigger()
            assert stub.posts == [("toggle_hotkey_pause",)], stub.posts

            # "Hide floating icon" posts its own event — App hides the icon
            # and says where it comes back from — and its tooltip names that
            # way back before the click, too.
            stub.posts.clear()
            overlay._act_hide.trigger()
            assert stub.posts == [("hide_overlay",)], stub.posts
            assert "Settings → Overlay" in overlay._act_hide.toolTip()
            # The two entries beside it say what they do before the click, as
            # their tray twins do — and still post what they always posted.
            assert "clipboard" in overlay._act_copy.toolTip()
            assert "bottom right" in overlay._act_reset.toolTip()
            stub.posts.clear()
            overlay._act_copy.trigger()
            overlay._act_reset.trigger()
            assert stub.posts == [("copy_last",), ("reset_overlay_position",)], stub.posts
            # "Unload model" posts its own event and says the model comes back.
            assert "next recording" in overlay._act_unload.toolTip()
            stub.posts.clear()
            overlay._act_unload.trigger()
            assert stub.posts == [("unload_model",)], stub.posts

            # The icon's own tooltip says so too, re-rendered by the
            # refresh_status App calls after the toggle — a pause is no state
            # transition, and "press Ctrl+Alt+Space" named a key that does
            # nothing for as long as it lasted. The accessible description is
            # the same string, so a screen reader hears it as well.
            from listen_to_me.overlay import _PAUSED_LABEL

            stub.hotkey_paused = False
            overlay.set_state("idle")
            assert overlay.win.toolTip().startswith("Idle — click or press"), (
                overlay.win.toolTip()
            )
            stub.hotkey_paused = True
            overlay.refresh_status()
            assert overlay.win.toolTip().startswith(_PAUSED_LABEL), overlay.win.toolTip()
            assert overlay.win.accessibleDescription() == overlay.win.toolTip()
            assert overlay._act_pause.isChecked()
            # A running download keeps the tooltip it owns, pause or not, and
            # hands it back to the paused wording when it ends.
            overlay.set_progress(0.5, "Downloading small 50%")
            overlay.refresh_status()
            assert overlay.win.toolTip().startswith("Downloading small"), overlay.win.toolTip()
            overlay.set_progress(None, None)
            assert overlay.win.toolTip().startswith(_PAUSED_LABEL), overlay.win.toolTip()
            # Recording while paused (the click still posts the toggle) names
            # the take, not the pause — only the idle wording is replaced.
            stub.state = "recording"
            overlay.set_state("recording")
            assert overlay.win.toolTip().startswith("Recording"), overlay.win.toolTip()
            stub.state = "idle"
            overlay.set_state("idle")
            stub.hotkey_paused = False
            overlay.refresh_status()
            assert overlay.win.toolTip().startswith("Idle — click or press"), (
                overlay.win.toolTip()
            )
            assert not overlay._act_pause.isChecked()
        finally:
            overlay.destroy()


def _tray_counts_the_recording_time():
    """A running take is counted up in the tray status, and the clock survives
    whatever the caller hands it.

    The elapsed time is opt-in per call, so every caller that only knows the
    state — and every state that is not a running recording — must keep the
    exact wording it always had."""
    from listen_to_me.tray import _STATE_LABELS, format_duration, state_label

    assert format_duration(0) == "0:00"
    assert format_duration(9.9) == "0:09"  # truncated, never rounded up
    assert format_duration(75) == "1:15"
    assert format_duration(600) == "10:00"
    assert format_duration(3661) == "1:01:01"
    # A clock read before the take was stamped, and hand-edited/garbage input:
    # this renders inside the 100 ms poll and must never raise there.
    assert format_duration(-5) == "0:00"
    assert format_duration(float("nan")) == "0:00"
    assert format_duration(float("inf")) == "0:00"
    assert format_duration(None) == "0:00"
    assert format_duration("nonsense") == "0:00"

    with tempfile.TemporaryDirectory() as tmp:
        stub = _StubApp(Path(tmp))
        assert (
            state_label("recording", stub.cfg, elapsed=72)
            == "Recording 1:12… press Ctrl+Alt+Space to stop"
        )
        stub.cfg["hotkey_mode"] = "hold"
        assert (
            state_label("recording", stub.cfg, elapsed=0)
            == "Recording 0:00… release Ctrl+Alt+Space to stop"
        )
        stub.cfg["hotkey"] = ""  # no combo to name: generic wording, still counting
        assert state_label("recording", stub.cfg, elapsed=72) == "Recording 1:12…"
        # Only a running take — and its transcription — has a clock, and no
        # clock means the old wording.
        assert state_label("recording", stub.cfg) == _STATE_LABELS["recording"]
        assert state_label("processing", stub.cfg) == _STATE_LABELS["processing"]
        assert state_label("processing", stub.cfg, elapsed=72) == "Transcribing for 1:12…"
        assert state_label("idle", stub.cfg, elapsed=72) == _STATE_LABELS["idle"]


def _tray_names_the_hotkey():
    """The tray status spells the configured combination out instead of saying
    "the hotkey" — including after it was changed in the settings, and with the
    right verb for hold mode. An unusable combo falls back to the generic
    wording, never to a raw pynput token in a sentence."""
    from listen_to_me.tray import _STATE_LABELS, state_label

    with tempfile.TemporaryDirectory() as tmp:
        stub = _StubApp(Path(tmp))
        assert state_label("idle", stub.cfg) == "Idle — press Ctrl+Alt+Space to record"
        assert state_label("recording", stub.cfg) == "Recording… press Ctrl+Alt+Space to stop"
        assert state_label("processing", stub.cfg) == _STATE_LABELS["processing"]

        stub.cfg["hotkey"] = "<f9>"
        stub.cfg["hotkey_mode"] = "hold"
        # Hold mode stops on release — "press it again" would be wrong.
        assert state_label("recording", stub.cfg) == "Recording… release F9 to stop"
        assert state_label("idle", stub.cfg) == "Idle — press F9 to record"

        stub.cfg["hotkey"] = ""  # nothing to name → generic wording
        assert state_label("idle", stub.cfg) == _STATE_LABELS["idle"]
        assert state_label("recording", stub.cfg) == _STATE_LABELS["recording"]
        assert state_label("nonsense", stub.cfg) == "nonsense"


def _tray_click_opens_the_window():
    """Clicking the tray icon opens the main window — it must never start a
    recording again. Single click and double click both count (Windows sends a
    double click as Trigger + DoubleClick), while the right-click that only
    opens the context menu must post nothing at all: a menu that also opened a
    window behind itself would be its own bug."""
    from listen_to_me import tray as tray_module

    reasons = tray_module.QSystemTrayIcon.ActivationReason
    with tempfile.TemporaryDirectory() as tmp:
        stub = _StubApp(Path(tmp))
        tray = tray_module.Tray(stub)
        for reason in (reasons.Trigger, reasons.DoubleClick):
            stub.posts.clear()
            tray._on_activated(reason)
            assert stub.posts == [("settings",)], f"{reason} posted {stub.posts}"
        for reason in (reasons.Context, reasons.MiddleClick, reasons.Unknown):
            stub.posts.clear()
            tray._on_activated(reason)
            assert not stub.posts, f"{reason} posted {stub.posts}"


def _tray_notification_click_is_forwarded():
    """Clicking the notification on screen posts its text to App, which opens
    the place it names (see `_notifications_lead_to_the_place_they_name`).
    Qt's messageClicked carries no text, so the tray keeps the message it last
    showed; a notification the user switched off was never shown and must not
    become the one a click refers to. Every page a notification may name is a
    real page of the main window — the list in app.py cannot drift from it."""
    from listen_to_me import tray as tray_module
    from listen_to_me.app import NOTIFICATION_PAGES
    from listen_to_me.settings_ui import SettingsWindow
    from listen_to_me.theme import apply_theme

    apply_theme(_ensure_qapp())
    with tempfile.TemporaryDirectory() as tmp:
        stub = _StubApp(Path(tmp))
        tray = tray_module.Tray(stub)
        tray.start()
        try:
            tray._on_message_clicked()  # nothing shown yet
            assert not stub.posts, stub.posts
            tray.notify("No sound reached the microphone — Settings → Audio.", force=True)
            tray._on_message_clicked()
            assert stub.posts == [
                ("notification_clicked", "No sound reached the microphone — Settings → Audio.")
            ], stub.posts
            stub.cfg["notifications"] = False
            stub.posts.clear()
            tray.notify("Recording cancelled.")  # switched off: not shown
            tray._on_message_clicked()
            assert stub.posts == [
                ("notification_clicked", "No sound reached the microphone — Settings → Audio.")
            ], stub.posts
        finally:
            tray.stop()

        window = SettingsWindow(stub)
        try:
            missing = set(NOTIFICATION_PAGES) - set(window._nav_row)
            assert not missing, f"no such page in the main window: {sorted(missing)}"
            window.show_page("History")
            assert window.stack.currentIndex() == window._history_index
        finally:
            window.deleteLater()


def _settings_window_reopens_as_it_was_left():
    """Closing the settings window remembers its geometry on the App, and the
    next window opens with it instead of the 980×720 default — every close
    destroys the window, so without this each open snapped back. Session only:
    nothing reaches config.json. A window with nothing remembered keeps the
    default and the first-show clamp; a remembered one skips the clamp, since
    its size is the user's own choice.

    The offscreen screen is 800×800, so only the height is compared: Qt fits a
    restored width to the screen (and the 840 minimum then wins), while a
    height that fits comes back exactly."""
    from listen_to_me.settings_ui import SettingsWindow
    from listen_to_me.theme import apply_theme

    app = _ensure_qapp()
    apply_theme(app)
    with tempfile.TemporaryDirectory() as tmp:
        stub = _StubApp(Path(tmp))
        assert getattr(stub, "settings_geometry", None) is None
        window = SettingsWindow(stub)
        try:
            assert not window._screen_clamped and window.height() == 720
            window.resize(window.width(), 640)
            window.done(0)  # what Save, Cancel, Esc and the close button end in
            assert stub.settings_geometry is not None and not stub.settings_geometry.isEmpty()
        finally:
            window.deleteLater()
        reopened = SettingsWindow(stub)
        try:
            assert reopened._screen_clamped, "a restored size was clamped like the default"
            assert reopened.height() == 640, reopened.height()
        finally:
            reopened.deleteLater()
        assert "settings_geometry" not in stub.cfg.data


def _settings_can_be_found_by_name():
    """"Find a setting" lists the options shown on the pages by name and page,
    matches every typed word anywhere in the row, never offers a row hidden on
    its page, and Enter opens the first match instead of reaching Save."""
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QCheckBox, QLabel, QLineEdit, QPushButton

    from listen_to_me.settings_search import SEPARATOR, match_entries, setting_label
    from listen_to_me.settings_ui import SettingsWindow
    from listen_to_me.theme import apply_theme

    keys = ["Global hotkey — General", "Beep on start/stop — General", "Model — Engine"]
    assert match_entries("  ", keys) == [] and match_entries("HOTKEY", keys) == keys[:1]
    assert match_entries("general beep", keys) == keys[1:2]

    app = _ensure_qapp()
    apply_theme(app)
    field, label = QLineEdit(), QLabel("&Global hotkey:")
    label.setBuddy(field)
    assert setting_label(label) == ("Global hotkey", field)
    assert setting_label(QLabel("A hint without a field.")) is None
    assert setting_label(QPushButton("Save")) is None
    assert setting_label(QCheckBox("Save && close"))[0] == "Save & close"
    with tempfile.TemporaryDirectory() as tmp:
        window = SettingsWindow(_StubApp(Path(tmp)))
        try:
            search = window.settings_search
            search.refresh()
            entries = list(search._index)
            assert f"Global hotkey{SEPARATOR}General" in entries, entries[:20]
            pages = {key.rsplit(SEPARATOR, 1)[1] for key in entries}
            assert {"General", "Engine", "Audio", "Overlay", "Assistant"} <= pages, pages
            assert "Home" not in pages
            engine = window.stack.widget(window._page_index["Engine"])
            if not window.ov_device_combo.isVisibleTo(engine):  # another backend
                assert window.ov_device_combo not in [w for _t, w in search._index.values()]
            edit = window.settings_search_edit
            # The outcome is voiced on the field: a miss only keeps the popup shut.
            edit.setText("zzqx-no-such-option")
            assert edit.accessibleDescription() == "No setting matches “zzqx-no-such-option”"
            # …and Enter on it says so on screen instead of doing nothing.
            shown: list[str] = []
            search.show_feedback = shown.append
            QTest.keyClick(edit, Qt.Key.Key_Return)
            assert shown == ["No setting matches “zzqx-no-such-option”"], shown
            assert edit.text() == "zzqx-no-such-option" and window.result() == 0
            edit.setText("global hotkey")
            voiced = edit.accessibleDescription()
            assert voiced.endswith(("setting matches", "settings match")), voiced
            QTest.keyClick(edit, Qt.Key.Key_Return)
            app.processEvents()  # the page opens on the next event-loop turn
            assert window.stack.currentIndex() == window._page_index["General"]
            assert edit.text() == "" and window.result() == 0, "Enter reached Save"
            assert edit.accessibleDescription() == "", "a stale outcome is voiced"
            assert not search.open("Nothing like this — Nowhere")
        finally:
            window.deleteLater()


def _settings_search_takes_ctrl_f():
    """Ctrl+F puts the caret in "Find a setting" from any page but History and
    Help, which keep the key for their own find fields — two live shortcuts on
    one key would fire neither. The key is named in the field's tooltip, and a
    repeat selects the old term so typing replaces it. Asserted through
    `activated`, like Ctrl+S: the offscreen platform delivers no window-wide
    shortcut to a hidden window."""
    from PySide6.QtGui import QKeySequence

    from listen_to_me.settings_ui import SettingsWindow

    _ensure_qapp()
    with tempfile.TemporaryDirectory() as tmp:
        window = SettingsWindow(_StubApp(Path(tmp)))
        try:
            shortcut, edit = window.find_setting_shortcut, window.settings_search_edit
            assert shortcut.key() == QKeySequence(QKeySequence.StandardKey.Find)
            named = shortcut.key().toString(QKeySequence.SequenceFormat.NativeText)
            assert named and f"Shortcut: {named}" in edit.toolTip(), edit.toolTip()
            # Pages whose visit probes nothing (Engine probes the hardware,
            # Audio enumerates PortAudio, Updates goes online).
            for title in ("Home", "General", "Overlay"):
                window._show_page(title)
                assert shortcut.isEnabled(), f"Ctrl+F does nothing on {title}"
            for title in ("History", "Help"):
                window._show_page(title)
                assert not shortcut.isEnabled(), f"Ctrl+F is ambiguous on {title}"
            window._show_page("General")
            assert shortcut.isEnabled(), "leaving Help left Ctrl+F switched off"
            edit.setText("hotkey")
            edit.deselect()
            shortcut.activated.emit()
            assert window.focusWidget() is edit, window.focusWidget()
            assert edit.selectedText() == "hotkey", "a repeat Ctrl+F appends to the term"
        finally:
            window.deleteLater()


def _settings_pages_step_with_ctrl_tab():
    """Ctrl+Tab / Ctrl+PgDown and back step through the sidebar's pages like a
    tabbed dialog's tabs: section headers are skipped and both ends wrap.
    Asserted through `activated`, like Ctrl+S —
    the offscreen platform delivers no window-wide shortcut to a hidden window."""
    from PySide6.QtGui import QKeySequence

    from listen_to_me.settings_ui import SettingsWindow

    _ensure_qapp()
    with tempfile.TemporaryDirectory() as tmp:
        window = SettingsWindow(_StubApp(Path(tmp)))
        try:
            keys = [shortcut.key() for shortcut in window.page_shortcuts]
            assert QKeySequence(QKeySequence.StandardKey.NextChild) in keys, keys
            assert QKeySequence("Ctrl+PgUp") in keys, keys
            nxt, prev = window.page_shortcuts[0], window.page_shortcuts[1]
            # Named where the pages are, for the mouse and the screen reader.
            named = nxt.key().toString(QKeySequence.SequenceFormat.NativeText)
            assert named and named in window.nav.accessibleDescription(), named
            assert window.nav.toolTip() == window.nav.accessibleDescription()

            def page() -> str:
                return window.nav.currentItem().text()

            assert page() == "Home"
            nxt.activated.emit()
            assert page() == "General", "the SETTINGS header was not skipped"
            prev.activated.emit()
            prev.activated.emit()
            assert page() == "Help", "the first page does not wrap to the last"
            nxt.activated.emit()
            assert page() == "Home", "the last page does not wrap to the first"
            assert window.stack.currentIndex() == window._page_index["Home"]
        finally:
            window.deleteLater()


def _hotkey_pause_is_visible_and_temporary():
    """Pausing the global hotkey stops the listener, says so in the tray status,
    and survives every path that hands the listener back (a saved setting, a
    finished hotkey test). It is refused while a take is running — a hold-mode
    release would never arrive — and it is never written to the config."""
    from listen_to_me.app import STATE_IDLE, STATE_RECORDING, App
    from listen_to_me.tray import _PAUSED_LABEL, _STATE_LABELS, state_label

    with tempfile.TemporaryDirectory() as tmp:
        stub = _StubApp(Path(tmp))
        # Only the idle status changes: "press Ctrl+Alt+Space to record" would
        # be a lie, while a running take is still a running take.
        assert state_label("idle", stub.cfg, paused=True) == _PAUSED_LABEL
        assert state_label("idle", stub.cfg, paused=False) != _PAUSED_LABEL
        assert state_label("recording", stub.cfg, paused=True) == (
            "Recording… press Ctrl+Alt+Space to stop"
        )
        assert state_label("processing", stub.cfg, paused=True) == _STATE_LABELS["processing"]

        class _Surface:
            """Records the re-renders a pause toggle hands the floating icon
            (`refresh_status`) and the Home hero (`home.set_state`)."""

            def __init__(self):
                self.calls: list = []
                self.home = self

            def refresh_status(self):
                self.calls.append("refresh_status")

            def set_state(self, state):
                self.calls.append(("home", state))

        class _PauseApp:
            """Just the parts App._toggle_hotkey_pause touches."""

            def __init__(self, cfg):
                self.cfg = cfg
                self.state = STATE_IDLE
                self.hotkey_paused = False
                self.hotkeys = _StubHotkeys()
                self.messages: list = []
                self.tray = self
                self.overlay = _Surface()
                self._settings_window = _Surface()

            def notify(self, message, force=False):
                self.messages.append(message)

            def set_state(self, state):  # the tray's half of the interface
                pass

            _register_hotkey = App._register_hotkey
            _toggle_hotkey_pause = App._toggle_hotkey_pause

        app = _PauseApp(stub.cfg)
        app._toggle_hotkey_pause()
        assert app.hotkey_paused and not app.hotkeys.running
        assert app.messages and "paused" in app.messages[-1].lower()
        # The tray is not the only surface naming the hotkey: the floating
        # icon's tooltip and the Home hero are re-rendered too, or both went on
        # promising a key that does nothing for as long as the pause lasted.
        assert app.overlay.calls == ["refresh_status"], app.overlay.calls
        assert app._settings_window.calls == [("home", STATE_IDLE)], app._settings_window.calls
        # A window Qt has already deleted raises RuntimeError on attribute
        # access — that drops the reference and never fails the pause.

        class _DeletedWindow:
            @property
            def home(self):
                raise RuntimeError("Internal C++ object already deleted.")

        app._settings_window = _DeletedWindow()
        app._toggle_hotkey_pause()
        assert not app.hotkey_paused and app._settings_window is None
        app._toggle_hotkey_pause()
        assert app.hotkey_paused
        app.overlay = None  # the floating icon switched off entirely
        app._settings_window = _Surface()
        # Saving a setting, finishing the hotkey test or closing the key picker
        # all re-register — none of them may quietly undo the pause.
        app.hotkeys.running = True
        app._register_hotkey()
        assert not app.hotkeys.running

        app._toggle_hotkey_pause()
        assert not app.hotkey_paused and app.hotkeys.running

        # A running take owns the listener: pausing it would strand a hold-mode
        # recording until the maximum length cut it off.
        app.state = STATE_RECORDING
        app.messages.clear()
        app._toggle_hotkey_pause()
        assert not app.hotkey_paused and app.hotkeys.running
        assert app.messages and "recording" in app.messages[-1].lower()

        # Session-only: nothing about the pause reaches config.json.
        assert "hotkey_paused" not in stub.cfg.data


def _tray_lists_recent_transcripts():
    """The tray's "Recent transcripts" submenu is built from the history file
    every time it opens — newest first, bounded, one elided line each — and an
    entry copies exactly the transcript it shows. An empty history says so
    instead of offering an empty menu."""
    from listen_to_me import tray as tray_module

    _ensure_qapp()
    with tempfile.TemporaryDirectory() as tmp:
        stub = _StubApp(Path(tmp))
        tray = tray_module.Tray(stub)
        tray.start()
        try:
            tray._fill_recent_menu()
            labels = [action.text() for action in tray._recent_menu.actions()]
            # _StubApp seeds two transcripts; newest first, as the store hands
            # them over — then a separator and the way to the archive.
            # Each numbered as its access key, so the keyboard reaches the
            # one before last with a single digit.
            assert labels == [
                "&1 An entry with a corrupt timestamp.",
                "&2 A stored transcript for the self-test.",
                "",
                tray_module._HISTORY_LINK_LABEL,
            ], labels
            assert tray._recent_menu.actions()[2].isSeparator()
            # The way to the archive has its own access key, beside the digits.
            assert tray._recent_menu.actions()[-1].text() == "Open &history…"
            stub.posts.clear()
            tray._recent_menu.actions()[-1].trigger()
            assert stub.posts == [("history",)], stub.posts

            # A dictated paragraph is one menu line: no line breaks, elided,
            # and its "&" doubled so Qt renders it instead of eating it as the
            # mnemonic marker.
            stub.history.add("Fish & chips\nsecond line " + "long " * 30)
            tray._fill_recent_menu()
            label = tray._recent_menu.actions()[0].text()
            assert label.startswith("&1 Fish && chips second line long"), label
            assert "\n" not in label and label.endswith("…"), label
            # Only 1–9 make an access key; anything else stays unnumbered
            # rather than handing Qt a key it would cut to its first digit.
            entry = {"text": "Plain"}
            assert tray_module.recent_entry_label(entry) == "Plain"
            assert tray_module.recent_entry_label(entry, number=9) == "&9 Plain"
            assert tray_module.recent_entry_label(entry, number=10) == "Plain"
            assert tray_module.recent_entry_label(entry, number=0) == "Plain"

            # A running download owns the tooltip and the status line until it
            # reports itself done — the floating icon can be switched off, and
            # the tray is then the only place a model download shows at all
            # (#110). A state change or a clock tick must not wipe it.
            tray.set_progress("Downloading small 40% (200 MB / 500 MB)")
            assert "40%" in tray._icon.toolTip()
            assert "40%" in tray._act_state.text()
            tray.set_state("processing")
            assert "40%" in tray._icon.toolTip()
            stub.state = "recording"
            tray.set_elapsed(12)
            assert "40%" in tray._icon.toolTip()
            stub.state = "idle"
            tray.set_progress(None)
            assert "40%" not in tray._icon.toolTip()
            assert "Idle" in tray._icon.toolTip()

            # Clicking one copies that transcript — with its line breaks and a
            # single "&", exactly as it was stored.
            stub.posts.clear()
            tray._recent_menu.actions()[0].trigger()
            assert len(stub.posts) == 1 and stub.posts[0][0] == "copy_text", stub.posts
            assert stub.posts[0][1].startswith("Fish & chips\nsecond line"), stub.posts

            # Bounded: the menu is a shortcut, the History page is the archive.
            for i in range(10):
                stub.history.add(f"Transcript number {i}")
            tray._fill_recent_menu()
            # The bound plus the separator and the History link under it.
            assert len(tray._recent_menu.actions()) == tray_module._RECENT_LIMIT + 2
            assert tray._recent_menu.actions()[0].text() == "&1 Transcript number 9"
            assert tray._recent_menu.actions()[tray_module._RECENT_LIMIT - 1].text() == (
                f"&{tray_module._RECENT_LIMIT} Transcript number {10 - tray_module._RECENT_LIMIT}"
            )

            stub.history.clear()
            tray._fill_recent_menu()
            actions = tray._recent_menu.actions()
            assert [a.text() for a in actions] == [
                "No transcripts yet", "", tray_module._HISTORY_LINK_LABEL,
            ], [a.text() for a in actions]
            assert not actions[0].isEnabled()
            assert actions[-1].isEnabled(), "the way to History must stay clickable"
        finally:
            tray.stop()


def _the_log_file_can_be_reached():
    """The app can now show the file it keeps telling users to read.

    A dozen notifications end in "See the log file.", and the file they mean
    had no path, no menu entry and one line in the README pointing at "Open
    config folder". Three things have to hold for the entry to be worth it: the
    path the tray opens must be the one the logging handler writes (two
    spellings is how a menu entry ends up opening a file nothing writes to),
    the entry must post rather than open the file from the Qt thread, and both
    failure modes must be reported to the user instead of logged into the very
    file they cannot reach.
    """
    import types

    from listen_to_me import app as app_module
    from listen_to_me import tray as tray_module
    from listen_to_me.config import LOG_FILE_NAME, config_dir, log_path

    _ensure_qapp()
    assert log_path() == config_dir() / LOG_FILE_NAME, log_path()
    # The writer and the menu entry must resolve the *same* helper, not two
    # spellings of the same name: _setup_logging points its RotatingFileHandler
    # at log_path(), and this is what stops a later edit from hardcoding the
    # file name back into app.py while the tray keeps opening the other one.
    assert app_module.log_path is log_path, "app.py no longer shares config.log_path"

    with tempfile.TemporaryDirectory() as tmp:
        stub = _StubApp(Path(tmp))
        tray = tray_module.Tray(stub)
        tray.start()
        try:
            entries = [
                action for action in tray._menu.actions() if action.text() == "Open log file"
            ]
            assert len(entries) == 1, [action.text() for action in tray._menu.actions()]
            stub.posts.clear()
            entries[0].trigger()
            assert stub.posts == [("open_log",)], stub.posts
        finally:
            tray.stop()

        # App's half, through the unbound method: a missing file and a platform
        # with no handler for .log both have to say so, and both have to name
        # the path — the whole point is that the user can find the file.
        missing = Path(tmp) / "not-written-yet.log"
        opened: list[Path] = []

        class _LogApp:
            def __init__(self):
                self.notes: list[str] = []

            def notify(self, message, force=False):
                self.notes.append(str(message))

        fake = _LogApp()
        # _open_log_file imports both names at call time, so patching the
        # module reaches it — no seam had to be added to production code.
        from listen_to_me import config as config_module

        real_path, real_open = config_module.log_path, config_module.open_path
        try:
            config_module.log_path = lambda: missing
            config_module.open_path = lambda path: opened.append(Path(path)) or True
            app_module.App._open_log_file(fake)
            assert not opened, opened
            assert any(str(missing) in note for note in fake.notes), fake.notes

            missing.write_text("a line", encoding="utf-8")
            fake.notes.clear()
            app_module.App._open_log_file(fake)
            assert opened == [missing], opened
            assert not fake.notes, fake.notes  # a successful open says nothing

            config_module.open_path = lambda _path: False
            fake.notes.clear()
            app_module.App._open_log_file(fake)
            # Named path plus the fallback that always works.
            assert any(str(missing) in note for note in fake.notes), fake.notes
            assert any("Open config folder" in note for note in fake.notes), fake.notes

            # That fallback fails the same way on a platform without a file
            # manager, and used to only log it: the menu entry read as dead.
            fake.cfg = types.SimpleNamespace(path=Path(tmp) / "config.json")
            fake.notes.clear()
            app_module.App._open_config_folder(fake)
            assert any(tmp in note for note in fake.notes), fake.notes
            config_module.open_path = lambda _path: True
            fake.notes.clear()
            app_module.App._open_config_folder(fake)
            assert not fake.notes, fake.notes  # a successful open says nothing
        finally:
            config_module.log_path, config_module.open_path = real_path, real_open


def _tray_switches_the_dictation_language():
    """The tray's "Dictation language" submenu.

    Three things make it more than a list. It is rebuilt every time it opens,
    so the tick follows a language chosen on the Engine page instead of
    freezing at whatever was configured when the app started. It posts the
    change rather than writing the config itself, like every other entry in
    this menu. And it refuses to pretend for the Parakeet backend, which
    detects the language itself and ignores the setting entirely — thirty-five
    entries that change nothing would be exactly the silent no-op the tray's
    greyed-out entries exist to avoid.
    """
    from listen_to_me import tray as tray_module
    from listen_to_me.choices import LANGUAGES, language_label

    _ensure_qapp()
    with tempfile.TemporaryDirectory() as tmp:
        stub = _StubApp(Path(tmp))
        tray = tray_module.Tray(stub)
        tray.start()
        try:
            tray._fill_language_menu()
            actions = tray._language_menu.actions()
            assert len(actions) == len(LANGUAGES), len(actions)
            checked = [action.text() for action in actions if action.isChecked()]
            # "auto" is the default config — exactly one entry may carry the
            # tick, or the menu shows two current languages at once.
            assert checked == [language_label("auto")], checked

            # Choosing one posts it; App validates and saves. The tray writing
            # the config here would give the setting two owners.
            german = [a for a in actions if a.text() == language_label("de")][0]
            stub.posts.clear()
            german.trigger()
            assert stub.posts == [("set_language", "de")], stub.posts

            # Re-read on open: the Engine page writes the same key, and a tick
            # rendered once at startup would point at the wrong language.
            stub.cfg["language"] = "de"
            tray._fill_language_menu()
            checked = [
                action.text() for action in tray._language_menu.actions() if action.isChecked()
            ]
            assert checked == [language_label("de")], checked

            # Parakeet ignores the language setting (see the Home page and the
            # Engine page, which grey the combo out for it).
            stub.cfg["backend"] = "parakeet"
            tray._fill_language_menu()
            actions = tray._language_menu.actions()
            assert len(actions) == 1, [a.text() for a in actions]
            assert actions[0].text() == tray_module._LANGUAGE_PARAKEET_NOTE
            assert not actions[0].isEnabled()
            # A single-language Parakeet model (the German fine-tune, #286)
            # names its language instead of claiming to detect one.
            stub.cfg["parakeet_model"] = "parakeet-primeline-de"
            tray._fill_language_menu()
            actions = tray._language_menu.actions()
            assert len(actions) == 1 and not actions[0].isEnabled()
            assert language_label("de") in actions[0].text(), actions[0].text()
            stub.cfg["parakeet_model"] = "parakeet-tdt-0.6b-v3"

            # The entry names the language in use on its own line, re-read
            # every time the tray menu opens — checking it before a dictation
            # used to mean opening the submenu and finding the tick among
            # thirty-five entries. Same spelling as the entries and as App's
            # "Dictation language: …" notification.
            def _title_after_opening() -> str:
                tray._menu.aboutToShow.emit()
                title = tray._language_menu.title()
                assert tray._language_menu.menuAction().text() == title
                return title

            stub.cfg["backend"] = "faster-whisper"
            stub.cfg["language"] = "de"
            assert _title_after_opening() == f"Dictation language: {language_label('de')}"
            stub.cfg["language"] = "auto"
            assert _title_after_opening() == "Dictation language: Auto-detect"
            # Parakeet ignores the setting: "Auto-detect", like the Home card,
            # never a configured language that does not apply.
            stub.cfg["backend"] = "parakeet"
            stub.cfg["language"] = "de"
            assert _title_after_opening() == "Dictation language: Auto-detect"
            # …except for a model that knows one language: that one, whatever
            # the Whisper setting says.
            stub.cfg["language"] = "fr"
            stub.cfg["parakeet_model"] = "parakeet-primeline-de"
            assert _title_after_opening() == f"Dictation language: {language_label('de')}"
            stub.cfg["parakeet_model"] = "parakeet-tdt-0.6b-v3"
            # A hand-edited, unlisted value is shown as it is, its "&" doubled
            # so Qt does not swallow it as a mnemonic marker.
            stub.cfg["backend"] = "faster-whisper"
            stub.cfg["language"] = "x&y"
            assert _title_after_opening() == "Dictation language: x&&y"
            # A config that cannot be read names no language at all.
            real_cfg = stub.cfg
            stub.cfg = {}
            try:
                assert _title_after_opening() == "Dictation language"
            finally:
                stub.cfg = real_cfg
        finally:
            tray.stop()

        # The App half of the same feature, through the unbound method: an
        # unknown code must never reach the config, an unchanged one must not
        # rewrite it, and an open settings window has to be corrected — its
        # Language combo still holds the old value and Save would put that
        # back over the choice just made.
        from listen_to_me.app import App

        class _OpenSettingsWindow:
            def __init__(self):
                self.synced = 0

            def sync_language(self):
                self.synced += 1

        class _LanguageApp:
            def __init__(self, cfg):
                self.cfg = cfg
                self.notes: list[str] = []
                self._settings_window = _OpenSettingsWindow()

            def notify(self, message, force=False):
                self.notes.append(str(message))

        fake = _LanguageApp(stub.cfg)
        fake.cfg["language"] = "auto"
        App._set_language(fake, "klingon")
        assert fake.cfg["language"] == "auto", "an unknown language reached the config"
        assert fake._settings_window.synced == 0
        App._set_language(fake, "de")
        assert fake.cfg["language"] == "de"
        assert fake._settings_window.synced == 1
        assert any("German" in note for note in fake.notes), fake.notes
        App._set_language(fake, "de")  # already live — nothing to save, nothing to sync
        assert fake._settings_window.synced == 1


def _tray_switches_the_assistant():
    """The tray's "Assistant post-processing" switch and App's half of it.

    The tick follows the microphone profile on every opening (the Assistant
    page writes the same key), the entry only posts, and App flips the
    microphone profile alone — never the system-audio one, whose switch stays
    next to the line naming where recorded meetings go. A profile that could
    not produce a request is not switched on; the refusal points at the page
    that fixes it. The receipt names the endpoint's host, never a credential
    in its URL, and an open settings window is corrected.
    """
    import json

    from listen_to_me import tray as tray_module
    from listen_to_me.app import App, notification_target

    _ensure_qapp()
    with tempfile.TemporaryDirectory() as tmp:
        stub = _StubApp(Path(tmp))
        tray = tray_module.Tray(stub)
        tray.start()
        try:
            action = tray._act_assistant
            assert action is not None and action.isCheckable()
            assert action in tray._menu.actions()
            tray._menu.aboutToShow.emit()
            assert not action.isChecked(), "the assistant ships off"
            stub.cfg["assistant"]["enabled"] = True
            tray._menu.aboutToShow.emit()
            assert action.isChecked(), "the tick must follow the config"
            # Read like the worker reads it: a hand-edited "false" is off.
            stub.cfg["assistant"]["enabled"] = "false"
            tray._menu.aboutToShow.emit()
            assert not action.isChecked()
            stub.posts.clear()
            action.trigger()
            assert stub.posts == [("toggle_assistant",)], stub.posts
            assert stub.cfg["assistant"]["enabled"] == "false", "the tray must not write"
        finally:
            tray.stop()

        class _Window:
            def __init__(self):
                self.synced = 0

            def sync_assistant(self):
                self.synced += 1

        class _AssistantApp:
            def __init__(self, cfg):
                self.cfg = cfg
                self.state = "idle"
                self.notes: list[str] = []
                self._settings_window = _Window()

            def notify(self, message, force=False):
                self.notes.append(str(message))

        fake = _AssistantApp(stub.cfg)
        acfg = fake.cfg["assistant"]
        acfg["enabled"] = False
        acfg["system_audio"]["enabled"] = False
        acfg["base_url"] = "https://user:secret@llm.example.com:8443/v1"
        App._toggle_assistant(fake)
        assert acfg["enabled"] is True
        assert acfg["system_audio"]["enabled"] is False, "only the microphone profile"
        assert fake._settings_window.synced == 1
        note = fake.notes[-1]
        assert "llm.example.com:8443" in note and acfg["model"] in note, note
        assert "secret" not in note and "user" not in note, note
        assert json.loads(Path(tmp, "config.json").read_text())["assistant"]["enabled"] is True
        App._toggle_assistant(fake)
        assert acfg["enabled"] is False and fake._settings_window.synced == 2
        assert "off" in fake.notes[-1], fake.notes[-1]

        # Nothing to send to: stays off, and the click leads to the page.
        acfg["base_url"] = ""
        App._toggle_assistant(fake)
        assert acfg["enabled"] is False, "switched on without an endpoint"
        assert fake._settings_window.synced == 2
        assert "no API base URL" in fake.notes[-1], fake.notes[-1]
        assert notification_target(fake.notes[-1]) == ("page", "Assistant")
        # Switching OFF is never refused, however broken the profile is.
        acfg["enabled"] = True
        App._toggle_assistant(fake)
        assert acfg["enabled"] is False

        # The real window: the switch follows, and nothing is left "unsaved".
        from listen_to_me.settings_ui import SettingsWindow

        acfg["base_url"] = "http://localhost:11434/v1"
        window = SettingsWindow(stub)
        try:
            acfg["enabled"] = True
            window.sync_assistant()
            assert window.chk_a_enabled.isChecked()
            assert window._collect() == window._saved_snapshot, "a tray switch left it unsaved"
            acfg["enabled"] = False
            window.sync_assistant()
            assert not window.chk_a_enabled.isChecked()
            assert window._collect() == window._saved_snapshot
        finally:
            window.deleteLater()
            _ensure_qapp().processEvents()


def _icon_switch_reaches_open_settings():
    """BR-02 (#489): hiding the floating icon from the tray or from its own
    menu survives the Save of a settings window that was already open.

    The window's Save writes the Overlay page's checkbox as it stands, so a
    window opened before the switch put `overlay.enabled` back to true and the
    icon came back. Both ways of switching now correct the open window — and
    leave it with nothing "unsaved", like the tray's other switches do.
    """
    import types

    from listen_to_me.app import App
    from listen_to_me.settings_ui import SettingsWindow

    _ensure_qapp()
    with tempfile.TemporaryDirectory() as tmp:
        stub = _StubApp(Path(tmp))

        class _Window:
            synced = 0

            def sync_overlay(self):
                self.synced += 1

        class _OverlayApp:
            _sync_overlay_switch = App._sync_overlay_switch

            def __init__(self, cfg):
                self.cfg = cfg
                self.state = "idle"
                self.overlay = None
                self.tray = types.SimpleNamespace(set_state=lambda state: None)
                self.notes: list[str] = []
                self._settings_window = _Window()

            def notify(self, message, force=False):
                self.notes.append(str(message))

        fake = _OverlayApp(stub.cfg)
        ocfg = fake.cfg["overlay"]
        assert ocfg["enabled"] is True, "the icon ships switched on"
        App._handle(fake, "toggle_overlay", None)  # the tray's "Show floating icon"
        assert ocfg["enabled"] is False and fake._settings_window.synced == 1
        App._handle(fake, "toggle_overlay", None)
        assert ocfg["enabled"] is True and fake._settings_window.synced == 2
        App._hide_overlay(fake)  # the icon's own "Hide floating icon"
        assert ocfg["enabled"] is False and fake._settings_window.synced == 3
        # A window Qt has already destroyed is forgotten, not a crash.
        fake._settings_window.sync_overlay = lambda: (_ for _ in ()).throw(RuntimeError())
        App._handle(fake, "toggle_overlay", None)
        assert fake._settings_window is None

        # The real window: what its Save would write follows the switch.
        ocfg["enabled"] = True
        window = SettingsWindow(stub)
        try:
            assert window.chk_o_enabled.isChecked()
            ocfg["enabled"] = False
            window.sync_overlay()
            assert not window.chk_o_enabled.isChecked()
            assert window._collect()["overlay"]["enabled"] is False, "Save would undo the hide"
            assert window._collect() == window._saved_snapshot, "a tray switch left it unsaved"
            # "Reset position" has no icon to move any more — and gets it back.
            assert not window.overlay_reset_button.isEnabled()
            ocfg["enabled"] = True
            window.sync_overlay()
            assert window.chk_o_enabled.isChecked()
            assert window.overlay_reset_button.isEnabled()
            assert window._collect() == window._saved_snapshot
        finally:
            window.deleteLater()
            _ensure_qapp().processEvents()


def _tray_switches_the_microphone():
    """The tray's "Microphone" submenu, App's half of it and the open
    settings window it has to keep in step.

    The list is the Audio page's (index prefix included — PortAudio names one
    microphone once per host API on Windows), rebuilt on every opening and
    ticked after the config, never after the value it was built with. A choice is
    posted, never written by the tray. App saves it, says which device the next
    take uses, and corrects an open settings window whose Save would otherwise
    put the old device back — without leaving it "unsaved".
    """
    import json

    from listen_to_me import app as app_module
    from listen_to_me import audio as audio_module
    from listen_to_me import choices as choices_module
    from listen_to_me import settings_ui as settings_module
    from listen_to_me import tray as tray_module
    from listen_to_me.choices import SYSTEM_DEFAULT_DEVICE
    from listen_to_me.settings_ui import SettingsWindow
    from listen_to_me.theme import apply_theme

    from PySide6.QtCore import Qt
    from PySide6.QtWidgets import QApplication

    devices = [SYSTEM_DEFAULT_DEVICE, "1: Laptop Microphone", "4: USB Headset"]
    cursors: list = []  # the override cursor each enumeration ran under

    def _choices(current=None):
        cursor = QApplication.overrideCursor()
        cursors.append(None if cursor is None else cursor.shape())
        selected = SYSTEM_DEFAULT_DEVICE
        for label in devices[1:]:
            if label.startswith(f"{current}: "):
                selected = label
        return list(devices), selected

    qt_app = _ensure_qapp()
    apply_theme(qt_app)
    real = (tray_module.input_device_choices, app_module.input_device_choices,
            settings_module.input_device_choices)
    tray_module.input_device_choices = _choices
    app_module.input_device_choices = _choices
    settings_module.input_device_choices = _choices
    try:
        with tempfile.TemporaryDirectory() as tmp:
            stub = _StubApp(Path(tmp))
            tray = tray_module.Tray(stub)
            tray.start()
            try:
                cursors.clear()
                tray._fill_mic_menu()
                # PortAudio can stall on the Qt main thread: the wait cursor
                # shows for the enumeration and is gone again afterwards.
                assert cursors == [Qt.CursorShape.WaitCursor], cursors
                assert QApplication.overrideCursor() is None
                actions = tray._mic_menu.actions()
                assert [a.text() for a in actions] == devices, [a.text() for a in actions]
                assert [a.text() for a in actions if a.isChecked()] == [SYSTEM_DEFAULT_DEVICE]
                stub.posts.clear()
                actions[2].trigger()
                assert stub.posts == [("set_input_device", 4)], stub.posts
                assert stub.cfg["input_device"] is None, "the tray must not write the config"
                stub.posts.clear()
                tray._mic_menu.actions()[0].trigger()
                assert stub.posts == [("set_input_device", None)], stub.posts

                # Re-read on open: a device chosen elsewhere carries the tick,
                # and the entries are whatever the device list says now.
                stub.cfg["input_device"] = 4
                devices.append("7: Docking Station Mic")
                tray._fill_mic_menu()
                actions = tray._mic_menu.actions()
                assert len(actions) == 4
                assert [a.text() for a in actions if a.isChecked()] == ["4: USB Headset"]

                # A "&" in a device name is shown, not eaten as a mnemonic.
                devices.append("2: Line In & Mic")
                tray._fill_mic_menu()
                amp = tray._mic_menu.actions()[-1]
                assert amp.text() == "2: Line In && Mic", amp.text()
                stub.posts.clear()
                amp.trigger()
                assert stub.posts == [("set_input_device", 2)], stub.posts
                devices.pop()

                # The inline "could not read the list" entry is not a choice.
                devices[1:] = ["(could not read the microphone list — see the log file)"]
                tray._fill_mic_menu()
                actions = tray._mic_menu.actions()
                assert actions[0].isEnabled() and not actions[1].isEnabled()
                devices[1:] = ["1: Laptop Microphone", "4: USB Headset", "7: Docking Station Mic"]

                # The entry names the device in use on its own line, re-read
                # every time the tray menu opens — and never by asking
                # PortAudio, which can hang the menu on the Qt main thread:
                # only the config and the names the last enumeration left.
                saved_known = choices_module._known_input_devices
                real_list = audio_module.list_input_devices
                enumerations: list = []

                def _counted_list():
                    enumerations.append(1)
                    return [(1, "Laptop Microphone"), (4, "USB Headset")]

                def _mic_title_after_opening() -> str:
                    tray._menu.aboutToShow.emit()
                    title = tray._mic_menu.title()
                    assert tray._mic_menu.menuAction().text() == title
                    return title

                audio_module.list_input_devices = _counted_list
                try:
                    choices_module._known_input_devices = {}
                    cursors.clear()
                    stub.cfg["input_device"] = None
                    assert _mic_title_after_opening() == "Microphone: System default"
                    # A stored index nothing has enumerated yet: the bare
                    # title, not a guess and not a query.
                    stub.cfg["input_device"] = 4
                    assert _mic_title_after_opening() == "Microphone"
                    assert not enumerations and not cursors, (enumerations, cursors)
                    # Any live enumeration (Audio page, Home page, a take's
                    # device check) leaves the names behind for the next opening.
                    choices_module.input_device_choices(None)
                    assert enumerations == [1]
                    assert _mic_title_after_opening() == "Microphone: USB Headset"
                    choices_module.resolve_input_device(1)
                    assert enumerations == [1, 1]
                    stub.cfg["input_device"] = 1
                    assert _mic_title_after_opening() == "Microphone: Laptop Microphone"
                    assert enumerations == [1, 1] and not cursors, (enumerations, cursors)
                    # A device that has left the list is no longer named.
                    stub.cfg["input_device"] = 7
                    assert _mic_title_after_opening() == "Microphone"
                    # A hand-edited name is shown as it is, its "&" doubled; a
                    # hand-edited `true` (== 1 in Python) is not device 1.
                    stub.cfg["input_device"] = "Line In & Mic"
                    assert _mic_title_after_opening() == "Microphone: Line In && Mic"
                    stub.cfg["input_device"] = True
                    assert _mic_title_after_opening() == "Microphone"
                    # A config that cannot be read names no device at all.
                    real_cfg = stub.cfg
                    stub.cfg = {}
                    try:
                        assert _mic_title_after_opening() == "Microphone"
                    finally:
                        stub.cfg = real_cfg
                    assert enumerations == [1, 1], enumerations
                finally:
                    audio_module.list_input_devices = real_list
                    choices_module._known_input_devices = saved_known
                stub.cfg["input_device"] = None
            finally:
                tray.stop()

            # App: validates, saves, names the device, syncs the open window.
            class _Window:
                def __init__(self):
                    self.synced = 0

                def sync_input_device(self):
                    self.synced += 1

            class _MicApp:
                def __init__(self, cfg):
                    self.cfg = cfg
                    self.state = app_module.STATE_IDLE
                    self.notes: list[str] = []
                    self._settings_window = _Window()

                def notify(self, message, force=False):
                    self.notes.append(str(message))

            fake = _MicApp(stub.cfg)
            fake.cfg["input_device"] = None
            for bad in ("4", True, 2.5):
                app_module.App._set_input_device(fake, bad)
            assert fake.cfg["input_device"] is None and not fake.notes, fake.notes
            fake.cfg["input_device"] = True  # hand-edited; equals 1 in Python
            app_module.App._set_input_device(fake, 1)
            assert fake.cfg["input_device"] == 1 and fake._settings_window.synced == 1
            fake._settings_window.synced = 0
            fake.notes.clear()
            fake.cfg["input_device"] = None
            app_module.App._set_input_device(fake, 4)
            assert fake.cfg["input_device"] == 4
            assert fake.notes == ["Microphone: USB Headset"], fake.notes
            assert fake._settings_window.synced == 1
            app_module.App._set_input_device(fake, 4)  # unchanged: no save, no sync
            assert fake._settings_window.synced == 1 and len(fake.notes) == 1
            fake.state = app_module.STATE_RECORDING
            app_module.App._set_input_device(fake, None)
            assert fake.cfg["input_device"] is None
            assert fake.notes[-1] == "Microphone: System default — from the next recording"
            stored = json.loads((Path(tmp) / "config.json").read_text(encoding="utf-8"))
            assert stored["input_device"] is None, stored["input_device"]

            # The real window: before and after the Audio page loaded its list.
            stub.cfg["input_device"] = None
            window = SettingsWindow(stub)
            try:
                stub.cfg["input_device"] = 4
                window.sync_input_device()
                assert window._selected_input_device() == 4
                assert window._collect() == window._saved_snapshot, "a tray switch left it unsaved"
                window._show_page("Audio")
                qt_app.processEvents()
                assert window.input_combo.currentText() == "4: USB Headset"
                stub.cfg["input_device"] = 1
                window.sync_input_device()
                assert window.input_combo.currentText() == "1: Laptop Microphone"
                stub.cfg["input_device"] = None
                window.sync_input_device()
                assert window.input_combo.currentText() == SYSTEM_DEFAULT_DEVICE
                devices.append("9: Plugged In Later")
                stub.cfg["input_device"] = 9
                window.sync_input_device()
                assert window.input_combo.currentText() == "9: Plugged In Later"
                assert window._collect() == window._saved_snapshot
            finally:
                window.deleteLater()
                qt_app.processEvents()
    finally:
        (tray_module.input_device_choices, app_module.input_device_choices,
         settings_module.input_device_choices) = real


def _tray_survives_a_missing_notification_area():
    """Started by the OS autostart, the app can be up before the shell is: the
    tray icon is dropped and Qt still reports it visible. Tray.start() must keep
    re-adding it and, when there is no floating icon either, fall back to a
    window instead of leaving the app running with nothing to see.

    The offscreen platform reproduces the situation exactly (no tray available,
    isVisible() == True anyway); on a machine with a real notification area
    there is no retry to exercise, so the check passes trivially."""
    from listen_to_me import tray as tray_module

    _ensure_qapp()
    if tray_module.QSystemTrayIcon.isSystemTrayAvailable():
        return
    with tempfile.TemporaryDirectory() as tmp:
        stub = _StubApp(Path(tmp))
        stub.cfg["overlay"]["enabled"] = False
        tray = tray_module.Tray(stub)
        tray.start()
        assert tray._retry_timer is not None and tray._retry_timer.isActive()
        for _ in range(tray_module._RETRY_LIMIT - 1):
            tray._retry_show()  # keep trying, quietly
        assert tray._retry_timer is not None and not stub.posts
        tray._retry_show()  # ... and give up on the last attempt
        assert tray._retry_timer is None
        assert ("settings",) in stub.posts
        tray.stop()

        # With the floating icon on there is something to see, so no window is
        # forced on the user.
        stub.posts.clear()
        stub.cfg["overlay"]["enabled"] = True
        tray = tray_module.Tray(stub)
        tray.start()
        for _ in range(tray_module._RETRY_LIMIT):
            tray._retry_show()
        assert tray._retry_timer is None and not stub.posts
        tray.stop()  # a stopped tray must not leave a timer running
        assert tray._retry_timer is None


def _source_aware_controls_stop_their_take():
    """Every control that can end a take names the take that is running and
    posts the toggle for *that* source (#191).

    The bug this exists for is a control labelled "Stop recording" that posts
    the other source's toggle: App refuses a toggle for one source while the
    other records (it must — the alternative inserts a recorded meeting into
    the window a dictation was meant for), so such a control does nothing but
    produce "A system audio recording is already running". Three surfaces can
    end a take — the tray menu, the floating icon and the Home hero — and each
    one is asserted against both sources, plus the tray status line, which used
    to name the microphone combination while system audio was recording: the
    one key that does not stop what is running.

    The App stub carries `recording_source` as a plain attribute; the real App
    exposes it as a property, and every surface reads it through `getattr` with
    the microphone as the default (`Tray._source`)."""
    from listen_to_me import tray as tray_module
    from listen_to_me.choices import SOURCE_MIC, SOURCE_SYSTEM
    from listen_to_me.overlay import Overlay
    from listen_to_me.settings_ui import SettingsWindow
    from listen_to_me.theme import apply_theme
    from listen_to_me.tray import (
        _SYSTEM_START_LABEL,
        _SYSTEM_STOP_COPY_LABEL,
        _SYSTEM_STOP_LABEL,
    )

    qapp = _ensure_qapp()
    apply_theme(qapp)
    with tempfile.TemporaryDirectory() as tmp:
        stub = _StubApp(Path(tmp))
        stub.cfg["system_audio"]["hotkey"] = "<ctrl>+<alt>+<shift>+<space>"

        # --- the tray menu -------------------------------------------------
        tray = tray_module.Tray(stub)
        tray.start()
        try:
            assert tray._act_toggle.text() == "Start recording"
            assert tray._act_system.text() == _SYSTEM_START_LABEL

            # A microphone take turns the first entry into a "Stop" …
            stub.state = "recording"
            stub.recording_source = SOURCE_MIC
            tray.set_state("recording")
            assert tray._act_toggle.text() == "Stop recording (insert text)"
            assert tray._act_system.text() == _SYSTEM_START_LABEL
            # … a system-audio take the other one, and both name the source:
            # with two start entries in one menu a bare "Stop recording" would
            # not say which of the two takes it ends.
            stub.recording_source = SOURCE_SYSTEM
            tray.set_state("recording")
            assert tray._act_toggle.text() == "Start recording"
            assert tray._act_system.text() == _SYSTEM_STOP_LABEL
            # A transcript bound for the clipboard is not promised to the cursor.
            stub.cfg["system_audio"]["insert_at_cursor"] = False
            tray.set_state("recording")
            assert tray._act_system.text() == _SYSTEM_STOP_COPY_LABEL
            stub.cfg["system_audio"]["insert_at_cursor"] = True
            tray.set_state("recording")
            # The entry that says "Stop" is the one whose click App accepts.
            stub.posts.clear()
            tray._act_system.trigger()
            assert stub.posts == [("toggle", SOURCE_SYSTEM)], stub.posts
            stub.posts.clear()
            tray._act_toggle.trigger()
            assert stub.posts == [("toggle",)], stub.posts

            # The status line, and with it the tooltip: the running source's
            # own combination, from system_audio.hotkey.
            label = tray_module.state_label(
                "recording", stub.cfg, elapsed=72, source=SOURCE_SYSTEM
            )
            assert label == (
                "Recording system audio 1:12… press Ctrl+Alt+Shift+Space to stop"
            ), label
            assert tray_module.state_label("recording", stub.cfg, source=SOURCE_SYSTEM) == (
                "Recording system audio… press Ctrl+Alt+Shift+Space to stop"
            )
            assert "Ctrl+Alt+Space to stop" not in label, "named the dictation hotkey"
            # …and the tray really goes through it, on both paths that render it.
            tray.set_state("recording")
            assert "system audio" in tray._act_state.text()
            assert "Ctrl+Alt+Shift+Space" in tray._act_state.text(), tray._act_state.text()
            tray.set_elapsed(72)
            assert tray._act_state.text() == label, tray._act_state.text()
            # Hold mode stops on release — per source, because the two modes
            # are configured separately.
            stub.cfg["system_audio"]["hotkey_mode"] = "hold"
            assert "release Ctrl+Alt+Shift+Space to stop" in tray_module.state_label(
                "recording", stub.cfg, source=SOURCE_SYSTEM
            )
            # An empty combination is how the second source is switched off, so
            # such a take was started from a menu entry: say what is recording
            # and invent no key.
            stub.cfg["system_audio"]["hotkey"] = ""
            for elapsed, expected in ((None, "Recording system audio…"),
                                      (72, "Recording system audio 1:12…")):
                assert tray_module.state_label(
                    "recording", stub.cfg, elapsed=elapsed, source=SOURCE_SYSTEM
                ) == expected
            # The microphone wording is untouched by all of it, and the source
            # changes the *recording* status only — idle is about starting a
            # dictation, whose hotkey is the microphone's.
            assert tray_module.state_label("recording", stub.cfg) == (
                "Recording… press Ctrl+Alt+Space to stop"
            )
            assert tray_module.state_label("idle", stub.cfg, source=SOURCE_SYSTEM) == (
                "Idle — press Ctrl+Alt+Space to record"
            )
            assert tray_module.state_label("processing", stub.cfg, source=SOURCE_SYSTEM) == (
                tray_module._STATE_LABELS["processing"]
            )
            stub.cfg["system_audio"]["hotkey"] = "<ctrl>+<alt>+<shift>+<space>"
        finally:
            tray.stop()

        # --- the floating icon ---------------------------------------------
        overlay = Overlay(stub)
        try:
            stub.state = "recording"
            stub.recording_source = SOURCE_SYSTEM
            overlay.set_state("recording")
            assert overlay._act_toggle.text() == _SYSTEM_STOP_LABEL
            stub.cfg["system_audio"]["insert_at_cursor"] = False
            overlay.set_state("recording")
            assert overlay._act_toggle.text() == _SYSTEM_STOP_COPY_LABEL
            stub.cfg["system_audio"]["insert_at_cursor"] = True
            overlay.set_state("recording")
            # The start entry steps aside while a take runs: the entry above is
            # already the stop entry, and a second one would only earn App's
            # refusal — on a context menu hanging off a 64 px icon.
            assert not overlay._act_system.isVisible()
            assert overlay.toggle_source() == SOURCE_SYSTEM
            stub.posts.clear()
            overlay.post_toggle()  # what a click on the icon itself does
            assert stub.posts == [("toggle", SOURCE_SYSTEM)], stub.posts
            # The one control that never leaves the screen says which source.
            assert "system audio" in overlay.win.toolTip()
            assert "system audio" in overlay.win.accessibleDescription()

            # A microphone take keeps every wording it ever had, and its click
            # stays the payload-free toggle every other surface posts.
            stub.recording_source = SOURCE_MIC
            overlay.set_state("recording")
            assert overlay._act_toggle.text() == "Stop recording (insert text)"
            assert overlay.toggle_source() == SOURCE_MIC
            stub.posts.clear()
            overlay.post_toggle()
            assert stub.posts == [("toggle",)], stub.posts
            assert "system audio" not in overlay.win.toolTip()

            # Idle: the icon's click is the dictation control (the second
            # source has its own entry to start from), and that entry posts
            # its own toggle — this menu is the only way to start such a take
            # with no hotkey configured for it.
            stub.state = "idle"
            overlay.set_state("idle")
            assert overlay.toggle_source() == SOURCE_MIC
            assert overlay._act_system.isVisible()
            assert overlay._act_system.text() == _SYSTEM_START_LABEL
            stub.posts.clear()
            overlay._act_system.trigger()
            assert stub.posts == [("toggle", SOURCE_SYSTEM)], stub.posts
        finally:
            overlay.destroy()

        # --- the Home hero -------------------------------------------------
        window = SettingsWindow(stub)
        try:
            stub.state = "recording"
            stub.recording_source = SOURCE_SYSTEM
            window.set_app_state("recording")
            assert window.home.record_button.text() == "Stop && insert (system audio)"
            assert "system audio" in window.home.record_button.toolTip()
            # "speak now" drops with the source: this take records what the
            # computer plays, so asking for speech would ask for the one thing
            # that is not being recorded.
            assert window.home.state_label.text() == "Recording system audio"
            window.set_app_elapsed(72)
            assert window.home.state_label.text() == "Recording system audio 1:12"
            stub.posts.clear()
            window.home._last_toggle = 0.0  # the hero's 400 ms click debounce
            window.home.record_button.click()
            assert stub.posts == [("toggle", SOURCE_SYSTEM)], stub.posts

            stub.recording_source = SOURCE_MIC
            window.set_app_state("recording")
            assert window.home.record_button.text() == "Stop && insert"
            assert window.home.state_label.text() == "Recording — speak now"
            stub.posts.clear()
            window.home._last_toggle = 0.0
            window.home.record_button.click()
            assert stub.posts == [("toggle",)], stub.posts
        finally:
            window.deleteLater()
        stub.state = "idle"
        qapp.processEvents()


def _press_escape(widget) -> bool:
    """Deliver one Escape key press to `widget` through `sendEvent` — so it
    passes the widget's event filters the way a real keystroke does — and
    return whether something accepted it. An ignored key would travel on to
    the parent, which in the settings window is the dialog's reject()."""
    from PySide6.QtCore import QEvent, Qt
    from PySide6.QtGui import QKeyEvent
    from PySide6.QtWidgets import QApplication

    event = QKeyEvent(QEvent.Type.KeyPress, Qt.Key.Key_Escape, Qt.KeyboardModifier.NoModifier)
    QApplication.sendEvent(widget, event)
    return event.isAccepted()


def _escape_clears_a_search_field():
    """`qtutil.clear_on_escape`: the first Escape in a search field clears the
    term and stops there; on an empty field the key is left alone, so it still
    reaches the dialog and closes the window exactly as it always did. The
    clear goes through the undo stack, so Ctrl+Z brings a term back."""
    _ensure_qapp()
    from PySide6.QtWidgets import QLineEdit

    from listen_to_me.qtutil import clear_on_escape

    field = QLineEdit()
    try:
        clear_on_escape(field)
        field.setText("meeting notes")
        assert _press_escape(field), "a term was there to clear — the key must stop here"
        assert field.text() == "", field.text()
        field.undo()
        assert field.text() == "meeting notes", field.text()
        field.clear()
        assert not _press_escape(field), "an empty field must leave Escape to the dialog"
        assert field.text() == ""
    finally:
        field.deleteLater()


def _help_find_found(status: str) -> bool:
    """Whether a Help find status reports a hit ("Match 2 of 5", possibly
    after "Wrapped around — ") rather than "Not found" or nothing at all."""
    return status.startswith(("Match ", "Wrapped around — match "))


def _help_page_find():
    """The Help page can be searched, and the search wraps around.

    Every topic sits in one long document whose only navigation is the "Jump
    to" list at the top, so the reader holding an actual error string needs to
    look for it by name. Wrapping is the part that has to hold: a reader who
    started in the middle of the page must not be told "not found" about a word
    that is plainly there — only a term missing from the whole document says
    so."""
    from listen_to_me.settings_ui import SettingsWindow
    from listen_to_me.theme import apply_theme

    app = _ensure_qapp()
    apply_theme(app)

    with tempfile.TemporaryDirectory() as tmp:
        stub = _StubApp(Path(tmp))
        window = SettingsWindow(stub)
        try:
            # Nothing to look for yet: the step buttons must not offer an
            # action they cannot perform.
            assert not window.help_find_next.isEnabled()
            assert not window.help_find_prev.isEnabled()

            # Typing searches from the top, so the term resolves to the first
            # match however far the reader had already scrolled.
            window.help_find_edit.setText("proxy")
            assert window.help_find_next.isEnabled()
            # …and says where that hit sits among all of them, so a term that
            # occurs once reads differently from one that occurs forty times
            # without stepping through to "Wrapped around" to find out.
            status = window.help_find_status.text()
            assert status.startswith("Match 1 of "), status
            total = int(status.rsplit(" ", 1)[1])
            assert total > 1, status  # "proxy" is in more than one topic
            # Counted with the find Next uses, so the total is exactly the
            # number of steps before the search comes round again.
            plain = window._help_browser.toPlainText().casefold()
            assert total == plain.count("proxy"), (total, plain.count("proxy"))
            assert window.help_find_edit.accessibleDescription() == status
            selected = window._help_browser.textCursor().selectedText()
            assert selected.casefold() == "proxy", selected
            window._find_in_help()
            assert window.help_find_status.text() == f"Match 2 of {total}"
            window._find_in_help(backwards=True)
            assert window.help_find_status.text() == f"Match 1 of {total}"
            window._find_in_help(backwards=True)
            assert window.help_find_status.text() == (
                f"Wrapped around — match {total} of {total}"
            ), window.help_find_status.text()
            window._move_help_cursor(to_end=False)

            # Stepping on eventually runs out of matches and starts over —
            # never "Not found" for a term the document contains.
            seen = set()
            for _ in range(20):
                window._find_in_help()
                seen.add(window.help_find_status.text())
            assert any(text.startswith("Wrapped around — match 1 of ") for text in seen), seen
            assert "Not found" not in seen, seen

            # Backwards steps too, and wraps the same way.
            window._find_in_help(backwards=True)
            assert _help_find_found(window.help_find_status.text())
            selected = window._help_browser.textCursor().selectedText()
            assert selected.casefold() == "proxy", selected

            # A term that is genuinely absent is the one case that says so.
            window.help_find_edit.setText("Zzzz-nope")
            assert window.help_find_status.text() == "Not found"
            # Voiced where focus is, not only shown on a label nobody reads out.
            assert window.help_find_edit.accessibleDescription() == "Not found"

            # Clearing the field drops the stale verdict and the highlight.
            window.help_find_edit.setText("")
            assert window.help_find_status.text() == ""
            assert window.help_find_edit.accessibleDescription() == ""
            assert not window._help_browser.textCursor().hasSelection()
            assert not window.help_find_next.isEnabled()

            # Ctrl+F's handler selects what is already there, so pressing it
            # twice replaces the old term instead of appending to it.
            window.help_find_edit.setText("OpenVINO")
            window._focus_help_find()
            assert window.help_find_edit.selectedText() == "OpenVINO"

            # A theme switch re-renders the document; the verdict beside an
            # empty selection must not survive it.
            window.help_find_edit.setText("Zzzz-nope")
            assert window.help_find_status.text() == "Not found"
            window._render_help()
            assert window.help_find_status.text() == ""
            assert window.help_find_edit.accessibleDescription() == ""

            # F3 / Shift+F3 step through the matches from anywhere on the page.
            # Enter does it too, but only while the caret is still in the find
            # field — and reading a hit means clicking into the document.
            from PySide6.QtCore import Qt as _QtStep
            from PySide6.QtGui import QKeySequence, QShortcut

            help_page = window.stack.widget(window._help_index)
            bound = [
                shortcut.key()
                for shortcut in help_page.findChildren(QShortcut)
                if shortcut.context() == _QtStep.ShortcutContext.WidgetWithChildrenShortcut
            ]
            for standard in (
                QKeySequence.StandardKey.Find,
                QKeySequence.StandardKey.FindNext,
                QKeySequence.StandardKey.FindPrevious,
            ):
                assert QKeySequence(standard) in bound, standard
            # …and the field's tooltip names them, and the buttons as they are labelled.
            find_tip = window.help_find_edit.toolTip()
            assert "Previous and Next (F3 / Shift+F3)" in find_tip, find_tip

            # Stepping actually moves, and wrapping keeps it honest — a term
            # that is in the document never reports a failure, whichever
            # direction it is stepped in.
            window.help_find_edit.setText("OpenVINO")
            window._step_help_find(backwards=False)
            assert _help_find_found(window.help_find_status.text())
            window._step_help_find(backwards=True)
            assert _help_find_found(window.help_find_status.text())

            # With nothing to look for, the key lands the caret in the find
            # field rather than doing nothing at all — a keystroke that is
            # silently ignored cannot be told from one that never arrived.
            # Asserted through the handler, not through hasFocus(): the
            # offscreen platform has no active window to grant focus to.
            focused: list[bool] = []
            real_focus = window._focus_help_find
            window._focus_help_find = lambda: focused.append(True)
            try:
                window.help_find_edit.setText("")
                window._step_help_find(backwards=False)
                assert focused == [True]
                assert window.help_find_status.text() == ""
                # …and a term that is there is stepped, never re-focused.
                window.help_find_edit.setText("OpenVINO")
                window._step_help_find(backwards=False)
                assert focused == [True]
            finally:
                window._focus_help_find = real_focus

            # Esc clears the term — and with it the highlight and the step
            # buttons — instead of reaching reject() and closing the window.
            # _force_close: a missing guard must fail this check through the
            # rejected signal, never hang it in the unsaved-changes prompt.
            rejected: list[bool] = []
            window.rejected.connect(lambda: rejected.append(True))
            window._force_close = True
            try:
                window.help_find_edit.setText("proxy")
                assert window._help_browser.textCursor().hasSelection()
                assert _press_escape(window.help_find_edit)
                assert window.help_find_edit.text() == ""
                assert not window._help_browser.textCursor().hasSelection()
                assert not window.help_find_next.isEnabled()
                assert not rejected, "Esc with a term in the find field closed the window"
            finally:
                window._force_close = False
        finally:
            window.force_close()
            window.deleteLater()


def _surfaces_name_an_unreadable_history():
    """Every surface that lists transcripts says "could not be read" for a
    history file that could not be read — including the History page, which
    was the one that did not.

    Three of the four already had the wording and could never reach it: the
    store answered an unreadable file with an empty list, so the tray menu,
    the floating icon's menu and the Home page's recent panel all fell into
    their "nothing stored yet" branch instead. Asserted here together rather
    than one check per surface, because the bug was never in any of them — it
    was the one answer they all share, and a fix that only reached the page
    the user opens last would leave three menus still saying the dictations
    are gone.

    The History page additionally has to keep "Clear history…" usable: it is
    the only way back to a working history, and the rule it breaks to do so
    (a destructive button is offered only when there is something to destroy)
    is worth breaking exactly here. Export and "Copy all" stay off — an
    export of a history that could not be read would be an empty file
    presented as its contents.
    """
    from listen_to_me import tray as tray_module
    from listen_to_me.overlay import Overlay
    from listen_to_me.settings_ui import SettingsWindow
    from listen_to_me.theme import apply_theme

    app = _ensure_qapp()
    apply_theme(app)

    from PySide6.QtWidgets import QLabel

    with tempfile.TemporaryDirectory() as tmp:
        stub = _StubApp(Path(tmp))
        window = SettingsWindow(stub)
        try:
            window._show_page("History")
            window._refresh_history()

            def _page_text() -> str:
                return " ".join(
                    label.text() for label in window._history_inner.findChildren(QLabel)
                )

            assert "A stored transcript" in _page_text()  # the readable baseline

            # Whatever made it unreadable, the page has to stop claiming the
            # history is empty — and has to name the file, which is where the
            # transcripts still are. (The path survives `elastic_label`: that
            # helper only changes how wide the label asks to be.)
            stub.history.path.write_text("{ truncated", encoding="utf-8")
            window._refresh_history()
            shown = _page_text()
            assert "could not be read" in shown, shown
            assert "No transcripts yet" not in shown, shown
            assert str(stub.history.path) in shown, shown
            assert window.history_count_label.text() == ""
            assert window.history_filter_edit.accessibleDescription() == "", "stale count voiced"
            assert window.history_clear_button.isEnabled(), "no way back from a broken file"
            assert "new, empty history" in window.history_clear_button.toolTip()
            assert not window.history_export_button.isEnabled()
            assert not window.history_copy_all_button.isEnabled()
            assert window._history_export_entries == []

            # The Home page's recent panel, one page over — its wording existed
            # all along and was unreachable.
            window.home._refresh_recent()
            home_text = " ".join(
                label.text() for label in window.home._recent_frame.findChildren(QLabel)
            )
            assert "Could not read the transcript history." in home_text, home_text

            # Both menus, which are what someone with the settings window
            # closed actually looks at.
            tray = tray_module.Tray(stub)
            tray.start()
            try:
                tray._fill_recent_menu()
                labels = [action.text() for action in tray._recent_menu.actions()]
                # The History page names the unreadable file and can clear it,
                # so the link stays under the refusal.
                assert labels == [
                    "Could not read the history", "", tray_module._HISTORY_LINK_LABEL,
                ], labels
                assert not tray._recent_menu.actions()[0].isEnabled()
            finally:
                tray.stop()

            overlay = Overlay(stub)
            try:
                overlay._fill_recent_menu()
                labels = [action.text() for action in overlay._recent_menu.actions()]
                assert labels == [
                    "Could not read the history", "", tray_module._HISTORY_LINK_LABEL,
                ], labels
                assert not overlay._recent_menu.actions()[0].isEnabled()
            finally:
                overlay.destroy()

            # Clearing repairs the file, and the page goes back to its ordinary
            # empty state — the one that does promise the list will fill up.
            stub.history.clear()
            window._refresh_history()
            shown = _page_text()
            assert "could not be read" not in shown, shown
            assert "No transcripts yet" in shown, shown
            assert not window.history_clear_button.isEnabled()
        finally:
            window.force_close()
            window.deleteLater()


def _history_page_lists_a_failed_take():
    """Settings → History lists a failed take kept for a retry among the
    transcripts (#363), and every control on the page treats it as what it is.

    Its row says "Transcription failed" in the error role, shows the error and
    what was recorded until when, and offers Retry — enabled from idle,
    disabled with a reason while anything records or transcribes, "Retrying…"
    on the take being retried (Delete… off there), and a click posts the event
    and relabels at once. The count names it; Export and Copy all leave it out
    (it has no text); a word search hides it and a date search finds it.
    Delete… asks and removes the audio; "Clear history…" counts it, and with
    only failed takes left the page neither claims an empty history nor
    disables Clear. A store that cannot be listed costs the failed rows, never
    the transcripts.
    """
    import time

    from listen_to_me import settings_ui as _settings_module
    from listen_to_me.choices import SOURCE_SYSTEM
    from listen_to_me.failed_takes import FailedTakes
    from listen_to_me.settings_ui import _RETRY_LABEL, _RETRYING_LABEL, SettingsWindow
    from listen_to_me.theme import apply_theme

    app = _ensure_qapp()
    apply_theme(app)

    from PySide6.QtWidgets import QLabel, QMessageBox, QPushButton

    class _FakeBox:
        StandardButton = QMessageBox.StandardButton
        answer = QMessageBox.StandardButton.No
        asked: list[str] = []
        warned: list[str] = []

        @classmethod
        def question(cls, _parent, _title, text, *_args, **_kwargs):
            cls.asked.append(text)
            return cls.answer

        @classmethod
        def warning(cls, _parent, _title, text, *_args, **_kwargs):
            cls.warned.append(text)

    with tempfile.TemporaryDirectory() as tmp:
        stub = _StubApp(Path(tmp))
        stub.failed_takes = FailedTakes(Path(tmp) / "failed-takes")
        stub.retrying_take = None
        take = stub.failed_takes.keep([0.1] * 16000 * 3, SOURCE_SYSTEM, "the model could not load")
        window = SettingsWindow(stub)
        real_box = _settings_module.QMessageBox
        try:
            assert "7 days" in window.chk_history_enabled.toolTip()
            window._show_page("History")
            window._refresh_history()

            def page_text() -> str:
                return " ".join(
                    label.text() for label in window._history_inner.findChildren(QLabel)
                )

            def buttons(text: str) -> list:
                return [
                    b for b in window._history_inner.findChildren(QPushButton) if b.text() == text
                ]

            shown = page_text()
            assert "the model could not load" in shown, shown
            assert "System audio · 0:03 · kept until" in shown, shown
            # The error is the row's only text: a Tab stop the keyboard can
            # select from, like a transcript row's body.
            from PySide6.QtCore import Qt as _Qt

            [error] = [
                label for label in window._history_inner.findChildren(QLabel)
                if label.text() == "the model could not load"
            ]
            assert error.focusPolicy() == _Qt.FocusPolicy.StrongFocus, error.focusPolicy()
            assert error.textInteractionFlags() & _Qt.TextInteractionFlag.TextSelectableByKeyboard
            status = [
                label for label in window._history_inner.findChildren(QLabel)
                if label.text() == "Transcription failed"
            ]
            assert len(status) == 1 and status[0].property("role") == "error", status
            [retry] = buttons(_RETRY_LABEL)
            assert retry.isEnabled() and retry.accessibleName().startswith("Retry the failed")
            assert window.history_count_label.text() == "2 transcripts · 1 failed recording"
            exported = window._history_export_entries
            assert len(exported) == 2 and not any(e.get("failed") for e in exported), exported
            assert window.history_copy_all_button.isEnabled()
            assert "failed recording" in window.history_clear_button.toolTip()

            # The app's state drives the button without a re-render.
            assert [b for b, _d, tid, _w in window._retry_buttons if tid == take["id"]] == [retry]
            stub.state = "recording"
            window.set_app_state("recording")
            assert not retry.isEnabled() and "finished" in retry.toolTip(), retry.toolTip()
            stub.state, stub.retrying_take = "processing", take["id"]
            window.set_app_state("processing")
            assert retry.text() == _RETRYING_LABEL and not retry.isEnabled()
            assert not window._retry_buttons[0][1].isEnabled(), "Delete… on the take being retried"
            stub.state, stub.retrying_take = "idle", None
            window.set_app_state("idle")
            assert retry.text() == _RETRY_LABEL and retry.isEnabled()
            assert window._retry_buttons[0][1].isEnabled()
            retry.click()
            assert stub.posts[-1] == ("retry_take", take["id"]), stub.posts[-1:]
            assert retry.text() == _RETRYING_LABEL and not retry.isEnabled()

            # Search: a failed take has no text, only its date.
            window.history_filter_edit.setText("stored")
            window._refresh_history()
            assert "Transcription failed" not in page_text()
            window.history_filter_edit.setText(
                time.strftime("%Y-%m-%d", time.localtime(take["time"]))
            )
            window._refresh_history()
            assert "Transcription failed" in page_text()
            assert window.history_count_label.text() == "2 of 3 match", (
                window.history_count_label.text()
            )
            assert [e["text"] for e in window._history_export_entries] == [
                "A stored transcript for the self-test."
            ]
            window.history_filter_edit.setText("")
            window._refresh_history()

            _settings_module.QMessageBox = _FakeBox
            window._clear_history()  # declined
            assert "failed recording kept for a retry is deleted too" in _FakeBox.asked[-1]
            assert stub.failed_takes.count() == 1
            _FakeBox.answer = QMessageBox.StandardButton.Yes
            window._delete_failed_take(dict(take, failed=True))
            assert _FakeBox.asked[-1].startswith("Delete this failed recording?")
            assert stub.failed_takes.count() == 0 and "Transcription failed" not in page_text()
            window._delete_failed_take(dict(take, failed=True))
            assert "no longer kept" in _FakeBox.warned[-1], _FakeBox.warned

            # Only failed takes left.
            stub.history.clear()
            stub.failed_takes.keep([0.1] * 16000, SOURCE_SYSTEM, "boom")
            window._refresh_history()
            assert "No transcripts yet" not in page_text() and "Transcription failed" in page_text()
            assert window.history_count_label.text() == "1 failed recording"
            assert window.history_clear_button.isEnabled()
            assert not window.history_export_button.isEnabled()
            window._clear_history()
            assert _FakeBox.asked[-1].startswith("Delete the failed recording kept for a retry?")
            assert stub.failed_takes.count() == 0
            assert "No transcripts yet" in page_text()
            _settings_module.QMessageBox = real_box

            # A failed take is always rendered, the render cap counts only the
            # transcripts: one older than the newest 300 would be unreachable
            # while a notification sends the user there.
            stub.history.add("First transcript.", timestamp=time.time() - 30)
            stub.history.add("Second transcript.", timestamp=time.time() - 20)
            stub.failed_takes.keep(
                [0.1] * 16000, SOURCE_SYSTEM, "too old to render", time.time() - 3600
            )
            real_limit = _settings_module._HISTORY_RENDER_LIMIT
            _settings_module._HISTORY_RENDER_LIMIT = 1
            try:
                window._refresh_history()
            finally:
                _settings_module._HISTORY_RENDER_LIMIT = real_limit
            shown = page_text()
            assert "too old to render" in shown, shown
            assert "Showing the 1 most recent of 2 transcripts." in shown, shown
            assert "First transcript." not in shown
            # An unreadable history.json still lists the failed rows below its
            # note, and the note no longer says nothing is listed.
            stub.history.path.write_text("{ truncated", encoding="utf-8")
            window._refresh_history()
            shown = page_text()
            assert "could not be read" in shown and "too old to render" in shown, shown
            assert "Nothing is listed" not in shown and "kept separately" in shown, shown
            stub.history.clear()

            class _Unlistable:
                cleared = 0

                def entries(self):
                    raise OSError("refused")

                def clear(self):
                    _Unlistable.cleared += 1
                    return 0

            stub.failed_takes = _Unlistable()
            stub.history.add("Still listed.")
            window._refresh_history()
            assert "Still listed." in page_text()
            # Clear removes the store's audio even when it could not be listed.
            _settings_module.QMessageBox = _FakeBox
            window._clear_history()
            assert _Unlistable.cleared == 1, "Clear skipped a store it could not list"
        finally:
            _settings_module.QMessageBox = real_box
            window.force_close()
            window.deleteLater()


def _settings_engine_offers_the_parakeet_model_and_cpu_threads():
    """The two Engine controls of #286. The Parakeet model combo is shown
    exactly where the Parakeet precision is — with the Parakeet backend only —
    and the CPU-threads box with faster-whisper's other decode options. Both
    reach `_collect()` (the only path to disk) and `_diag_snapshot()` (what
    "Download / load model" and the status card use), both count as unsaved
    changes, and both come back from the stored config. Switching the model is
    a download, so it triggers the same "download it now?" offer as a
    precision change, naming the new model's repo."""
    from listen_to_me import settings_ui as _settings_module
    from listen_to_me.choices import BACKENDS, PARAKEET_MODELS, choice_label, choice_labels
    from listen_to_me.cpuinfo import resolve_cpu_threads
    from listen_to_me.settings_ui import SettingsWindow
    from listen_to_me.theme import apply_theme
    from listen_to_me.parakeet_models import MODELS

    app = _ensure_qapp()
    apply_theme(app)
    german = "parakeet-primeline-de"

    with tempfile.TemporaryDirectory() as tmp:
        stub = _StubApp(Path(tmp))
        window = SettingsWindow(stub)
        combo, spin = window.pk_model_combo, window.cpu_threads_spin
        assert [combo.itemText(i) for i in range(combo.count())] == choice_labels(PARAKEET_MODELS)
        assert window._collect()["parakeet_model"] == "parakeet-tdt-0.6b-v3"
        assert window._collect()["cpu_threads"] == 0
        assert spin.minimum() == 0 and spin.maximum() == 64
        # 0 says what it does instead of reading as "no threads".
        assert spin.specialValueText() == f"Automatic ({resolve_cpu_threads(0)})"
        clean = window._collect() == window._saved_snapshot
        assert clean, "a freshly opened window reported unsaved changes"

        form = window._engine_form
        for index, (backend, _label) in enumerate(BACKENDS):
            window.backend_combo.setCurrentIndex(index)
            parakeet, fw = backend == "parakeet", backend == "faster-whisper"
            assert form.isRowVisible(combo) is parakeet, backend
            assert form.isRowVisible(window.pk_quant_combo) is parakeet, backend
            assert form.isRowVisible(spin) is fw, backend
            assert form.isRowVisible(window.beam_spin) is fw, backend
        window.backend_combo.setCurrentIndex(0)  # the saved backend again

        # Edited values are collected, for Save and for the diagnostics alike,
        # and read as unsaved.
        combo.setCurrentText(choice_label(PARAKEET_MODELS, german))
        spin.setValue(3)
        values, snapshot = window._collect(), window._diag_snapshot()
        assert values["parakeet_model"] == snapshot["parakeet_model"] == german, values
        assert values["cpu_threads"] == snapshot["cpu_threads"] == 3, values
        assert window._collect() != window._saved_snapshot

        # A changed model offers its download like a changed precision does —
        # about the repo of the model now selected (an empty model folder, so
        # the answer cannot depend on this machine's Hugging Face cache).
        class _FakeQuestionBox:
            StandardButton = _settings_module.QMessageBox.StandardButton
            asked: list = []

            @classmethod
            def question(cls, _parent, _title, text, *_args):
                cls.asked.append(text)
                return cls.StandardButton.No

        window.model_dir_edit.setText(tmp)
        window.backend_combo.setCurrentIndex([b for b, _ in BACKENDS].index("parakeet"))
        real_box = _settings_module.QMessageBox
        _settings_module.QMessageBox = _FakeQuestionBox
        saved = window._saved_snapshot
        try:
            window._saved_snapshot = window._collect()
            previous = dict(window._saved_snapshot, parakeet_model="parakeet-tdt-0.6b-v3")
            assert window._offer_model_download(previous) is False  # declined
            assert len(_FakeQuestionBox.asked) == 1, _FakeQuestionBox.asked
            assert MODELS[german].repo in _FakeQuestionBox.asked[0], _FakeQuestionBox.asked
            # Nothing changed: no question.
            assert window._offer_model_download(dict(window._saved_snapshot)) is False
            assert len(_FakeQuestionBox.asked) == 1
        finally:
            _settings_module.QMessageBox = real_box
            window._saved_snapshot = saved
        window.force_close()

        # Both come back from the stored config; a hand-edited thread count
        # outside the box's range is held to it rather than refusing to open.
        stub.cfg["parakeet_model"] = german
        stub.cfg["cpu_threads"] = 5
        reopened = SettingsWindow(stub)
        assert reopened.pk_model_combo.currentText() == choice_label(PARAKEET_MODELS, german)
        assert reopened._collect()["parakeet_model"] == german
        assert reopened._collect()["cpu_threads"] == 5
        reopened.force_close()
        stub.cfg["cpu_threads"] = -7
        clamped = SettingsWindow(stub)
        assert clamped.cpu_threads_spin.value() == 0
        clamped.force_close()


def _settings_prompt_window_hint():
    """Settings → Engine says when the initial prompt is longer than Whisper
    reads (#293). Only its last ~223 tokens reach the model, and the ~4500-
    character term list in the issue lost its first nine tenths without a
    word anywhere. The line under the field appears while such a prompt is
    typed — and when a stored one opens the window —, names its estimated
    size, and is announced with the field; a short prompt hides it rather
    than leaving a blank line; and it greys out with the field for Parakeet,
    which takes no prompt."""
    from listen_to_me.choices import BACKENDS
    from listen_to_me.prompt_window import estimate_prompt_tokens
    from listen_to_me.settings_ui import SettingsWindow
    from listen_to_me.theme import apply_theme

    app = _ensure_qapp()
    apply_theme(app)
    long_prompt = ", ".join(f"term{i:04d}" for i in range(450))  # 4498 characters

    with tempfile.TemporaryDirectory() as tmp:
        stub = _StubApp(Path(tmp))
        window = SettingsWindow(stub)
        edit, hint = window.initial_prompt_edit, window.initial_prompt_window_hint
        assert hint.isHidden() and not hint.text(), hint.text()  # DEFAULTS: no prompt

        edit.setPlainText(long_prompt)
        text = hint.text()
        assert not hint.isHidden(), "a prompt beyond the window must be named"
        assert "223 tokens" in text, text
        assert f"about {estimate_prompt_tokens(long_prompt)} tokens" in text, text
        assert "about 560 characters" in text, text  # 223 tokens × 2.5, rounded
        assert edit.accessibleDescription() == text

        edit.setPlainText("Kubernetes, PostgreSQL, Jira")
        assert hint.isHidden() and not edit.accessibleDescription()

        edit.setPlainText(long_prompt)
        window.backend_combo.setCurrentIndex([b for b, _ in BACKENDS].index("parakeet"))
        assert not edit.isEnabled() and not hint.isEnabled()
        window.backend_combo.setCurrentIndex(0)
        assert edit.isEnabled() and hint.isEnabled()
        window.force_close()

        stub.cfg["initial_prompt"] = long_prompt
        reopened = SettingsWindow(stub)
        assert not reopened.initial_prompt_window_hint.isHidden()
        reopened.force_close()


def _settings_engine_auto_configures_for_this_pc():
    """Settings → Engine → "Auto-configure for this PC" (#286 step 3). The
    button sits in the status card and says in its tooltip that it saves
    nothing. It recommends for the language selected in the window, not the
    saved one, and compares with the values entered there; the question lists
    every changed field by its dropdown wording, and a yes fills the fields
    in as a pick by hand would — the backend first, so the Parakeet rows show
    and the model list is re-listed — while `cfg` stays untouched and the
    language stays as it was. A setup that already matches asks nothing and
    says so; a value no dropdown lists is reported, never added. Pressed
    without a probe result, the probe runs on its worker thread (never here)
    and the flow continues when it lands; pressed again, that result is
    reused instead of probing twice.

    "Optimize for:" (#336) sits beside the button, Auto by default: the
    probe greys out a GPU or NPU it found no device for and says why; a
    target alone changes no field; a target without a device recommends
    nothing and says so; CPU, GPU and NPU each fill in a setup on exactly
    that device, the language untouched. The target is saved by Apply like
    any other field, discarded by closing without it, and read back — a
    hand-edited spelling normalized — when the window opens again."""
    import json
    import threading
    import time

    from PySide6.QtCore import Qt

    from listen_to_me import diagnostics
    from listen_to_me.autoconfig import Recommendation, changes, recommend, unavailable_reason
    from listen_to_me.autoconfig_hardware import hardware_from_status
    from listen_to_me.autoconfig_text import describe_changes, model_downloaded, unavailable_text
    from listen_to_me.choices import (
        GERMAN_TURBO_CT2,
        PARAKEET_MODELS,
        PARAKEET_QUANTIZATIONS,
        backend_label,
        choice_label,
        language_label,
        model_label,
    )
    from listen_to_me.settings_ui import SettingsWindow
    from listen_to_me.theme import apply_theme

    app = _ensure_qapp()
    apply_theme(app)

    def status(*, cuda: bool) -> dict:
        # A fresh dict per call: the probe worker adds "backend"/"snapshot".
        return {
            "cuda": {"available": cuda, "count": int(cuda), "error": None},
            "openvino": {"installed": False, "devices": [], "error": None},
            "parakeet": {"installed": True, "error": None},
            "cpu": {
                "physical_cores": 8,
                "performance_cores": 8,
                "logical": 16,
                "avx2": True,
                "x86": True,
                "name": "Test CPU",
                "error": None,
            },
            "model": {"target": "small", "cached": False, "error": None},
        }

    with tempfile.TemporaryDirectory() as tmp:
        stub = _StubApp(Path(tmp))
        window = SettingsWindow(stub)
        try:
            button = window.autoconfig_button
            assert window.stack.widget(window._engine_index).isAncestorOf(button)
            assert button.text() == "Auto-configure for this PC"
            tip = button.toolTip()
            assert "most accurate engine setup" in tip, tip
            assert "nothing is saved until you press Apply or Save" in tip, tip

            asked: list = []
            answer = [False]

            def confirm(text, details):
                asked.append((text, details))
                return answer[0]

            window._confirm_autoconfig = confirm
            # Unsaved edits are what it weighs and compares with: German
            # picked on the page while the saved language is "auto", and fp32
            # entered for the Parakeet precision the saved config has at int8.
            window.language_combo.setCurrentText(language_label("de"))
            window.pk_quant_combo.setCurrentText(choice_label(PARAKEET_QUANTIZATIONS, "fp32"))
            keys = ("backend", "device", "model", "parakeet_model", "parakeet_quantization")
            saved = {key: stub.cfg[key] for key in keys + ("language",)}

            # Declined: the question names all four changes, nothing moves.
            rec = window._offer_recommendation(status(cuda=False))
            assert rec.values["backend"] == "parakeet", rec
            assert len(asked) == 1, asked
            headline, details = asked[0]
            for line in (
                "Backend: faster-whisper → Parakeet",
                "Parakeet model: parakeet-tdt-0.6b-v3 → parakeet-primeline-de",
                "Precision: fp32 → int8",
                "Device: auto → cpu",
            ):
                assert f"• {line}" in details, (line, details)
            assert rec.summary in headline and rec.reason in details, (headline, details)
            assert "The model (about 0.7 GB) is downloaded once, on first use." in details, details
            assert window._selected_backend() == "faster-whisper"
            assert window.autoconfig_status.text() == ""

            # Accepted: filled in like a pick by hand, saved nowhere.
            answer[0] = True
            window._offer_recommendation(status(cuda=False))
            german = choice_label(PARAKEET_MODELS, "parakeet-primeline-de")
            assert window._selected_backend() == "parakeet"
            assert window.pk_model_combo.currentText() == german
            int8 = choice_label(PARAKEET_QUANTIZATIONS, "int8")
            assert window.pk_quant_combo.currentText() == int8
            assert window.device_combo.currentText() == "cpu"
            assert window._engine_form.isRowVisible(window.pk_model_combo)
            assert window._selected_language() == "de"
            assert "press Apply or Save" in window.autoconfig_status.text()
            assert button.accessibleDescription() == window.autoconfig_status.text()
            assert {key: stub.cfg[key] for key in saved} == saved, "auto-configure saved"
            values = window._collect()
            assert values["backend"] == "parakeet", values
            assert values["parakeet_model"] == "parakeet-primeline-de", values
            assert (values["parakeet_quantization"], values["device"]) == ("int8", "cpu")
            assert values["language"] == "de" and values != window._saved_snapshot

            # NVIDIA + English: back to faster-whisper, its model re-listed.
            asked.clear()
            window.language_combo.setCurrentText(language_label("en"))
            window._offer_recommendation(status(cuda=True))
            assert asked and "• Backend: Parakeet → faster-whisper" in asked[0][1], asked
            assert window._selected_backend() == "faster-whisper"
            assert window.device_combo.currentText() == "cuda"
            assert window.compute_combo.currentText() == "auto"
            assert window.model_combo.currentText() == model_label("large-v3-turbo")
            assert window._collect()["model"] == "large-v3-turbo"
            assert window.model_combo.isEnabled()
            assert window._selected_language() == "en"

            # Already set up: no question, no change lines, the info line.
            asked.clear()
            rec = window._offer_recommendation(status(cuda=True))
            assert not asked, asked
            assert describe_changes(changes(rec, window._collect())) == []
            assert window.autoconfig_status.text() == (
                f"This PC is already set up for the recommended engine: {rec.summary}."
            )
            # An edit by hand retires that line: it no longer describes the page.
            window.device_combo.setCurrentText("cpu")
            assert window.autoconfig_status.text() == ""
            assert button.accessibleDescription() == "", "a stale outcome is still voiced"
            assert not window._hw_form.isRowVisible(window.autoconfig_status)

            # OpenVINO on an Arc, German with its fine-tune entered: the
            # recommended model overrides the filter's swap, so the hint under
            # the model no longer promises the fine-tune back, and leaving the
            # backend keeps what the question said.
            window.language_combo.setCurrentText(language_label("de"))
            window.model_combo.setCurrentText(model_label(GERMAN_TURBO_CT2))
            arc = dict(
                status(cuda=False),
                parakeet={"installed": False, "error": None},
                openvino={
                    "installed": True,
                    "devices": [{"device": "GPU", "name": "Intel(R) Arc(TM) A770 Graphics"}],
                    "error": None,
                },
            )
            asked.clear()
            window._offer_recommendation(arc)
            assert asked and "• Backend: faster-whisper → OpenVINO" in asked[0][1], asked
            assert window._selected_backend() == "openvino"
            assert window._collect()["model"] == "large-v3-turbo"
            assert window.ov_device_combo.currentText() == "gpu"
            assert "comes back" not in window._speech_hint.text(), window._speech_hint.text()
            window.backend_combo.setCurrentText(backend_label("faster-whisper"))
            assert window._collect()["model"] == "large-v3-turbo"

            # A value its dropdown does not list is reported, never added.
            bogus = Recommendation(
                values={"backend": "faster-whisper", "device": "tpu"},
                reason="",
                summary="",
                download="",
            )
            assert window._apply_recommendation(bogus) == ["Device “tpu”"]
            assert window.device_combo.findText("tpu") < 0
            assert "Could not set Device “tpu”" in window.autoconfig_status.text()

            # "Already downloaded" only for the very setup the probe checked.
            pk = recommend(hardware_from_status(status(cuda=False)), "de")
            probed = dict(
                status(cuda=False),
                model={"target": "x", "cached": True, "error": None},
                snapshot={
                    "backend": "parakeet",
                    "parakeet_model": "parakeet-primeline-de",
                    "parakeet_quantization": "int8",
                    "model_dir": None,
                },
            )
            assert model_downloaded(pk, probed) is True
            assert model_downloaded(pk, probed, "/elsewhere") is False
            other = dict(probed, snapshot=dict(probed["snapshot"], parakeet_quantization="fp32"))
            assert model_downloaded(pk, other) is False
            assert model_downloaded(pk, status(cuda=False)) is False  # no snapshot

            # "Optimize for:" beside the button, Auto until chosen otherwise.
            target = window.autoconfig_target_combo
            assert target.parentWidget() is button.parentWidget()
            label = window._hw_form.labelForField(button.parentWidget())
            assert label.text() == "Optimize for:" and label.buddy() is target
            # The buddy sits outside the combo's parent row, so Qt cannot name
            # the combo from it — the name has to be set on the combo itself.
            assert target.accessibleName() == "Optimize for", target.accessibleName()
            items = [target.itemText(row) for row in range(target.count())]
            assert items == ["Auto (recommended)", "CPU", "GPU", "NPU"], items
            assert target.currentData() == "auto" and stub.cfg["autoconfig_target"] == "auto"
            assert "changes no engine setting" in target.toolTip(), target.toolTip()

            def pick(value: str) -> None:
                target.setCurrentIndex(target.findData(value))

            def enabled(value: str) -> bool:
                return target.model().item(target.findData(value)).isEnabled()

            def engine_fields() -> dict:
                values = window._collect()
                del values["autoconfig_target"]
                return values

            # The probe greys out what it did not find and says why.
            window.language_combo.setCurrentText(language_label("de"))
            bare = status(cuda=False)  # no NVIDIA GPU, no OpenVINO
            window._on_hw_done(window._hw_gen, bare)
            assert [enabled(v) for v in ("auto", "cpu", "gpu", "npu")] == [True, True, False, False]
            reasons = {v: unavailable_reason(hardware_from_status(bare), v) for v in ("gpu", "npu")}
            for value, reason in reasons.items():
                row = target.findData(value)
                assert reason and target.itemData(row, Qt.ItemDataRole.ToolTipRole) == reason
            hint = window.autoconfig_target_hint.text()
            assert window._hw_form.isRowVisible(window.autoconfig_target_hint), hint
            assert hint == (
                f"GPU is not available: {reasons['gpu']}\nNPU is not available: {reasons['npu']}"
            ), hint
            assert target.accessibleDescription() == hint

            # A target alone changes nothing; one without a device asks
            # nothing, says why and fills in nothing.
            before = engine_fields()
            window._set_autoconfig_status("stale")
            pick("npu")
            assert engine_fields() == before, "choosing a target changed an engine field"
            assert window.autoconfig_status.text() == "", "the stale line survived"
            asked.clear()
            assert window._offer_recommendation(bare) is None
            assert not asked and engine_fields() == before, asked
            assert window.autoconfig_status.text() == unavailable_text("npu", reasons["npu"])

            # CPU, NVIDIA GPU and Intel NPU: each target its own device.
            full = dict(
                status(cuda=True),
                openvino={
                    "installed": True,
                    "devices": [{"device": "NPU", "name": "Intel(R) AI Boost"}],
                    "error": None,
                },
            )
            window._on_hw_done(window._hw_gen, full)
            assert all(enabled(v) for v in ("auto", "cpu", "gpu", "npu"))
            assert not window._hw_form.isRowVisible(window.autoconfig_target_hint)
            assert target.itemData(target.findData("npu"), Qt.ItemDataRole.ToolTipRole) is None
            answer[0] = True
            for value, expected in (
                ("cpu", {"backend": "parakeet", "device": "cpu",
                         "parakeet_model": "parakeet-primeline-de"}),
                ("gpu", {"backend": "faster-whisper", "device": "cuda",
                         "model": GERMAN_TURBO_CT2}),
                ("npu", {"backend": "openvino", "openvino_device": "npu", "model": "small",
                         "openvino_precision": "int8"}),
            ):
                pick(value)
                asked.clear()
                rec = window._offer_recommendation(full)
                assert rec == recommend(hardware_from_status(full), "de", value), value
                assert asked, value
                if value == "cpu":
                    assert "NVIDIA" not in asked[0][1], asked[0][1]
                collected = window._collect()
                assert {k: collected[k] for k in expected} == expected, (value, collected)
                assert collected["language"] == "de" and collected["autoconfig_target"] == value
            assert window.ov_device_combo.currentText() == "npu"
            # Auto on the same PC: what it always recommended.
            pick("auto")
            assert window._offer_recommendation(full) == recommend(hardware_from_status(full), "de")
            assert window._selected_backend() == "faster-whisper"
            assert window.device_combo.currentText() == "cuda"
            # Declined: nothing moves.
            pick("npu")
            answer[0] = False
            before = engine_fields()
            window._offer_recommendation(full)
            assert engine_fields() == before
            assert stub.cfg["autoconfig_target"] == "auto", "a target was saved before Apply"

            # The button: no result yet → the probe runs on its worker
            # thread, the button waits disabled, the question follows.
            pick("auto")
            on_worker: list = []
            real_probe = diagnostics.hardware_status

            def probe(_snapshot):
                on_worker.append(threading.current_thread() is not threading.main_thread())
                return status(cuda=False)

            diagnostics.hardware_status = probe
            try:
                window._hw_last = None
                asked.clear()
                answer[0] = False
                button.click()
                assert not button.isEnabled()
                assert window.autoconfig_status.text() == "Checking this PC…"
                deadline = time.monotonic() + 10
                while window._hw_busy and time.monotonic() < deadline:
                    app.processEvents()
                    time.sleep(0.01)
                assert on_worker == [True], on_worker
                assert len(asked) == 1 and button.isEnabled(), asked
                assert window._hw_last is not None and "snapshot" in window._hw_last
                # Pressed again: that result is reused, nothing probes.
                button.click()
                assert on_worker == [True] and len(asked) == 2, (on_worker, asked)
            finally:
                diagnostics.hardware_status = real_probe
        finally:
            window.force_close()

        # Saved with Apply like any field (validation needs pynput, which
        # the light run lacks — the target is not what it checks) …
        window = SettingsWindow(stub)
        try:
            window._validate = lambda values: True
            window.autoconfig_target_combo.setCurrentIndex(
                window.autoconfig_target_combo.findData("cpu")
            )
            assert window._collect() != window._saved_snapshot, "a new target is no edit"
            assert window._apply_values() and stub.cfg["autoconfig_target"] == "cpu"
            stored = json.loads(stub.cfg.path.read_text(encoding="utf-8"))
            assert stored["autoconfig_target"] == "cpu", stored
        finally:
            window.force_close()
        # … read back on the next open, discarded by closing without Apply …
        window = SettingsWindow(stub)
        try:
            assert window.autoconfig_target_combo.currentData() == "cpu"
            window.autoconfig_target_combo.setCurrentIndex(
                window.autoconfig_target_combo.findData("gpu")
            )
        finally:
            window.force_close()
        assert stub.cfg["autoconfig_target"] == "cpu"
        # … and a hand-edited spelling shows the target it acts as.
        for stored, shown in ((" GPU", "gpu"), ("tpu", "auto")):
            stub.cfg["autoconfig_target"] = stored
            window = SettingsWindow(stub)
            try:
                assert window.autoconfig_target_combo.currentData() == shown, stored
                assert window._collect()["autoconfig_target"] == shown, stored
            finally:
                window.force_close()
        # "Focus:" is saved, read back and normalized the same way.
        window = SettingsWindow(stub)
        try:
            window._validate = lambda values: True
            assert window.autoconfig_focus_combo.currentData() == "balanced"
            window.autoconfig_focus_combo.setCurrentIndex(
                window.autoconfig_focus_combo.findData("quality")
            )
            assert window._apply_values() and stub.cfg["autoconfig_focus"] == "quality"
        finally:
            window.force_close()
        for stored, shown in ((" Speed", "speed"), ("fast", "balanced")):
            stub.cfg["autoconfig_focus"] = stored
            window = SettingsWindow(stub)
            try:
                assert window.autoconfig_focus_combo.currentData() == shown, stored
                assert window._collect()["autoconfig_focus"] == shown, stored
            finally:
                window.force_close()


def _process_events_until(app, condition, seconds: float = 5.0) -> bool:
    """Process Qt events until `condition()` holds or `seconds` pass —
    results from a worker thread arrive as queued signals, delivered only
    while the main thread processes events. Returns the final `condition()`."""
    import time

    deadline = time.monotonic() + seconds
    while not condition() and time.monotonic() < deadline:
        app.processEvents()
        time.sleep(0.005)
    return bool(condition())


def _delete_now(app, *widgets) -> None:
    """Destroy `widgets` before the check returns, not "later".

    deleteLater() hands a PySide object over to Qt, and with no event loop
    running here its deferred delete never comes: the widget stays alive for
    the rest of the run. A QWizard left alive that way made a later check's
    apply_theme() segfault inside setStyleSheet (reproduced with the wizard
    before #286 too — `_gui_construction` only escaped it by running last).
    The trigger is Qt's, and self-test only: replacing the *application
    style* (apply_theme's setStyle) while a style-sheet-polished QWizard with
    a page exists, then setting a style sheet again — even a bare QWizard
    does it. The app calls apply_theme once, before any wizard; a live OS
    light/dark switch re-applies only the palette and the style sheet, which
    a living wizard survives. Sending the deferred deletes explicitly
    destroys them right here."""
    from PySide6.QtCore import QCoreApplication, QEvent

    for widget in widgets:
        widget.deleteLater()
    QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
    app.processEvents()


def _microphone_test_widget():
    """The three-second level test Settings → Audio and the setup wizard share
    (mic_test_widget). The recording runs on the widget's worker thread and
    everything it reports reaches the main thread through the widget's signal
    bridge: the level moves the bar, each verdict reads exactly as the
    Settings page always worded it, a failure names its reason. Cancel makes
    whatever the detached worker still sends stale and holds the button back
    for the cool-down; a refusal from can_start is shown and starts nothing."""
    import threading

    from listen_to_me import mic_test_widget as mtw
    from listen_to_me.mic_test_widget import MicTestWidget

    app = _ensure_qapp()
    calls: list = []
    events: list = []
    gate = threading.Event()
    answer: dict = {}

    def run(device, on_level, is_cancelled):
        calls.append((device, threading.current_thread() is not threading.main_thread()))
        on_level(0.42)
        gate.wait(5)
        if answer.get("raise"):
            raise RuntimeError(answer["raise"])
        return dict(answer)

    widget = MicTestWidget(lambda: 7, run=run)
    widget.started.connect(lambda: events.append("started"))
    widget.finished.connect(events.append)
    try:
        assert widget.button.text() == "Test microphone (3 s)"
        assert "the level bar should move" in widget.button.toolTip()
        assert not widget.cancel_button.isEnabled() and widget.level_bar.value() == 0

        for verdict, peak, text in (
            ("ok", 0.5, "Microphone works ✓ — peak level 50 %."),
            (
                "quiet",
                0.03,
                "Signal is very quiet (peak 3 %) — move closer to the microphone or "
                "raise its input volume.",
            ),
            (
                "silent",
                0.001,
                "No signal — check that the right device is selected and the OS "
                "allows microphone access.",
            ),
        ):
            gate.clear()
            answer.clear()
            answer.update(peak=peak, rms=peak / 4, seconds=3.0, verdict=verdict)
            events.clear()
            assert widget.start()
            assert widget.is_running() and events == ["started"], events
            assert widget.status.text() == mtw.RECORDING_TEXT
            assert not widget.button.isEnabled() and widget.cancel_button.isEnabled()
            assert not widget.start(), "a second start while one records"
            assert _process_events_until(app, lambda: widget.level_bar.value() == 42), (
                widget.level_bar.value()
            )
            gate.set()
            assert _process_events_until(app, lambda: not widget.is_running())
            assert widget.status.text() == text, (verdict, widget.status.text())
            # Voiced where focus is, not only shown on a label nobody reads out.
            assert widget.button.accessibleDescription() == text, verdict
            assert events == ["started", mtw.DONE], events
            assert widget.button.isEnabled() and not widget.cancel_button.isEnabled()
            widget._worker.join(5)
        # The device is read when the test starts, the recording runs off the
        # main thread.
        assert calls and all(call == (7, True) for call in calls), calls

        # Keyboard focus follows the run: Test hands it to Cancel while the
        # clip records and gets it back when the test ends — Qt alone would
        # move it on past whichever of the two is disabled.
        gate.clear()
        answer.clear()
        answer.update(peak=0.5, rms=0.1, seconds=3.0, verdict="ok")
        widget.button.setFocus()
        assert widget.start()
        assert widget.focusWidget() is widget.cancel_button, widget.focusWidget()
        assert widget.cancel_button.accessibleDescription() == mtw.RECORDING_TEXT
        gate.set()
        assert _process_events_until(app, lambda: not widget.is_running())
        assert widget.focusWidget() is widget.button, widget.focusWidget()
        assert widget.cancel_button.accessibleDescription() == "", "speak now, after the test"
        widget._worker.join(5)

        # A failing recording names its reason.
        gate.set()
        answer.clear()
        answer["raise"] = "device unplugged"
        events.clear()
        assert widget.start()
        assert _process_events_until(app, lambda: not widget.is_running())
        assert widget.status.text() == "Microphone test failed: device unplugged"
        assert widget.button.accessibleDescription() == widget.status.text()
        assert events == ["started", mtw.FAILED], events
        widget._worker.join(5)

        # Cancel: stopped at once, the worker's late result is stale, and the
        # button waits for the cool-down before the next start.
        gate.clear()
        answer.clear()
        answer.update(peak=0.5, rms=0.1, seconds=3.0, verdict="ok")
        events.clear()
        assert widget.start()
        cancel = widget._cancel_event
        widget.cancel_button.click()
        assert cancel.is_set() and not widget.is_running()
        assert widget.status.text() == mtw.CANCELLED_TEXT and widget.level_bar.value() == 0
        assert events == ["started", mtw.CANCELLED], events
        assert not widget.button.isEnabled() and widget._cooldown.isActive()
        gate.set()
        widget._worker.join(5)
        app.processEvents()  # the late level and result arrive now
        assert widget.status.text() == mtw.CANCELLED_TEXT, widget.status.text()
        assert widget.level_bar.value() == 0
        assert not widget.cancel(), "cancelling an idle test"
        assert _process_events_until(app, widget.button.isEnabled, seconds=2.0)

        # can_start: a reason is shown and nothing starts; "" refuses quietly.
        refusal = [mtw.APP_BUSY_TEXT]
        refusing = MicTestWidget(lambda: None, run=run, can_start=lambda: refusal[0])
        refusing.started.connect(lambda: events.append("refused widget started"))
        before = len(calls)
        assert not refusing.start()
        assert refusing.status.text() == mtw.APP_BUSY_TEXT
        assert refusing.button.accessibleDescription() == mtw.APP_BUSY_TEXT
        refusal[0] = ""
        refusing.status.setText("kept")
        assert not refusing.start() and refusing.status.text() == "kept"
        assert len(calls) == before and "refused widget started" not in events
        _delete_now(app, refusing)

        # The guard both hosts refuse with: App's queue is drained first.
        class _App:
            state, queued = "idle", "recording"

            def _poll(self):
                self.state = self.queued

        assert mtw.app_busy(None) is False
        assert mtw.app_busy(_App()) is True
    finally:
        gate.set()
        _delete_now(app, widget)


def _settings_audio_tests_the_microphone_through_the_widget():
    """Settings → Audio runs its microphone test through the shared widget
    and keeps every rule it had: one diagnostic at a time (the model download
    and the transcription test wait while it records, their page says why,
    and the microphone test waits for them), the global hotkey paused while
    it records, the recording refused while the app itself records, and both
    its own Cancel button and the dialog-close path stopping it."""
    import threading

    from listen_to_me import settings_ui as settings_module
    from listen_to_me.mic_test_widget import APP_BUSY_TEXT, CANCELLED_TEXT, MicTestWidget
    from listen_to_me.settings_ui import SettingsWindow
    from listen_to_me.theme import apply_theme

    app = _ensure_qapp()
    apply_theme(app)
    gate = threading.Event()
    entered = threading.Event()
    calls: list = []

    class _Engine:
        """Stands in for DiagnosticsEngine: one level, then the verdict once
        the gate opens — or whenever the test is cancelled.

        A Cancel replaces the window's engine with a real one, and the
        worker reads the engine when it runs: every run below therefore sets
        this stand-in again and waits until its worker is inside it before
        cancelling, or the worker could reach for the real microphone."""

        @staticmethod
        def mic_test(device, seconds=3.0, on_level=None, is_cancelled=None):
            calls.append((device, seconds))
            entered.set()
            on_level(0.4)
            for _ in range(500):
                if gate.is_set() or is_cancelled():
                    break
                gate.wait(0.01)
            return {"peak": 0.4, "rms": 0.1, "seconds": seconds, "verdict": "ok"}

    with tempfile.TemporaryDirectory() as tmp:
        stub = _StubApp(Path(tmp))
        window = SettingsWindow(stub)
        try:
            audio_page = window.stack.widget(window._audio_index)
            assert isinstance(window.mic_test, MicTestWidget)
            assert audio_page.isAncestorOf(window.mic_test)
            assert window.mic_test_button is window.mic_test.button
            assert window.mic_status is window.mic_test.status
            others = (window.model_download_button, window.tx_test_button)

            # A run to its verdict, with the other diagnostics held back.
            # The engine page shows a failure, styled as one (role="error"):
            # the wait note is no failure, and the failure comes back with it.
            window._set_diag_status("Transcription test failed: stub", error=True)
            window._diag = _Engine()
            window.mic_test_button.click()
            assert window._diag_busy and window._diag_kind == "mic"
            assert not any(button.isEnabled() for button in others)
            assert window.diag_status.text() == settings_module._DIAG_BUSY_NOTE
            assert window.diag_status.property("role") == "hint"
            assert not stub.hotkeys.running
            assert window.mic_status.text() == "Recording 3 s — speak now…"
            assert _process_events_until(app, lambda: window.mic_level_bar.value() == 40)
            gate.set()
            assert _process_events_until(app, lambda: not window._diag_busy)
            assert window.mic_status.text() == "Microphone works ✓ — peak level 40 %."
            assert all(button.isEnabled() for button in others + (window.mic_test_button,))
            assert window.diag_status.text() == "Transcription test failed: stub"
            assert window.diag_status.property("role") == "error"
            assert stub.hotkeys.running
            assert calls == [(window._selected_input_device(), 3.0)], calls
            window.mic_test._worker.join(5)

            # …and the other way round: another diagnostic running holds the
            # microphone test back, says so, and gives its result back after.
            window._begin_diag("model")
            assert not window.mic_test_button.isEnabled()
            assert window.mic_status.text() == settings_module._DIAG_BUSY_NOTE
            assert not window.mic_test.start() and not window.mic_test.is_running()
            window._set_diag_busy(False)
            assert window.mic_status.text() == "Microphone works ✓ — peak level 40 %."

            # Keyboard focus follows the transcription test the way it follows
            # the microphone test: its start button hands it to Cancel and gets
            # it back when the test ends — Qt alone would move it on past
            # whichever of the two is disabled.
            window._status_probed = True  # no hardware probe on opening Engine
            window.show()
            window._show_page("Engine")
            window.tx_test_button.setFocus()
            window._begin_diag("tx")
            assert window.focusWidget() is window.diag_cancel_button, window.focusWidget()
            window._set_diag_busy(False)
            assert window.focusWidget() is window.tx_test_button, window.focusWidget()
            # A Cancel hands it back too, and the cool-down that then disables
            # the start button returns it once the button is enabled again.
            engine = window._diag
            window._begin_diag("tx")
            window._set_diag_status("Recording 5 s — speak now")
            assert window.diag_cancel_button.accessibleDescription() == "Recording 5 s — speak now"
            window._cancel_diagnostic()
            # The outcome is voiced on the start buttons, and Cancel is idle.
            assert window.tx_test_button.accessibleDescription() == "Transcription test cancelled."
            assert not window.diag_cancel_button.accessibleDescription()
            assert not window.tx_test_button.isEnabled()
            assert window.focusWidget() is not window.tx_test_button
            window._diag_cooldown_timer.stop()
            window._end_diag_cooldown()
            assert window.focusWidget() is window.tx_test_button, window.focusWidget()
            window._diag = engine
            window._show_page("Audio")
            window.hide()

            # Not while the app records — a press still queued counts.
            stub.queued_state = "recording"
            window.mic_test_button.click()
            assert window.mic_status.text() == APP_BUSY_TEXT
            assert not window._diag_busy and not window.mic_test.is_running()
            stub.state = "idle"

            # Its own Cancel button: the window's half of a cancel follows.
            gate.clear()
            entered.clear()
            window._diag = _Engine()
            window.mic_test_button.click()
            assert window._diag_busy and not stub.hotkeys.running
            assert entered.wait(5)
            window.mic_cancel_button.click()
            assert not window._diag_busy and stub.hotkeys.running
            assert window.mic_status.text() == CANCELLED_TEXT
            assert window._diag_cooldown_timer.isActive()
            assert not window.mic_test_button.isEnabled()
            window.mic_test._worker.join(5)
            window._end_diag_cooldown()

            # The dialog-close path stops a running test the same way.
            entered.clear()
            window._diag = _Engine()
            window.mic_test_button.click()
            cancel = window.mic_test._cancel_event
            assert entered.wait(5)
            window._cancel_diagnostics()
            assert cancel.is_set() and not window.mic_test.is_running()
            assert not window._diag_busy and stub.hotkeys.running
            assert window.mic_status.text() == CANCELLED_TEXT
            window.mic_test._worker.join(5)
            app.processEvents()
            assert window.mic_status.text() == CANCELLED_TEXT  # stale result ignored
        finally:
            gate.set()
            window.force_close()
            app.processEvents()


def _setup_wizard_recommends_the_engine_for_this_pc():
    """The first-run wizard's engine step and microphone page (#286).

    The speech page asks for the language only; the Whisper model moved to the
    engine page's manual fields, next to the Parakeet model. "Recommended for
    this PC" is preselected: the hardware probe runs on a worker thread from
    the moment the wizard is built (a stand-in here, joined), and entering the
    page recomputes the recommendation for the language chosen before it —
    without probing again. Finish writes the recommendation's values, or the
    manual fields when "Choose manually" is picked, and the language always
    from the speech page. A probe that failed, or one still running when Next
    is pressed, falls back to the manual fields with a note and never blocks.
    The Microphone page carries the shared level test, which pauses the live
    hotkey while it records and stops when the page is left or the wizard
    closes."""
    import threading
    import time

    from PySide6.QtWidgets import QComboBox, QLabel

    from listen_to_me import onboarding_engine
    from listen_to_me.choices import (
        PARAKEET_MODELS,
        backend_label,
        choice_label,
        language_label,
        model_from_label,
        model_label,
    )
    from listen_to_me.mic_test_widget import APP_BUSY_TEXT, CANCELLED_TEXT, MicTestWidget
    from listen_to_me.onboarding import OnboardingWizard
    from listen_to_me.theme import apply_theme

    app = _ensure_qapp()
    apply_theme(app)

    def status() -> dict:
        # No NVIDIA GPU, Parakeet installed, a strong CPU.
        return {
            "cuda": {"available": False, "count": 0, "error": None},
            "openvino": {"installed": False, "devices": [], "error": None},
            "parakeet": {"installed": True, "error": None},
            "cpu": {
                "physical_cores": 8,
                "performance_cores": 8,
                "logical": 16,
                "avx2": True,
                "x86": True,
                "name": "Test CPU",
                "error": None,
            },
            "model": {"target": "small", "cached": False, "error": None},
        }

    engine_keys = ("backend", "model", "device", "openvino_device", "parakeet_model")
    wizards: list = []
    gate = threading.Event()
    with tempfile.TemporaryDirectory() as tmp:
        stub = _StubApp(Path(tmp))
        cfg = stub.cfg
        try:
            probed: list = []

            def probe(snapshot):
                probed.append((threading.current_thread() is not threading.main_thread(), snapshot))
                return status()

            # Settings' "Optimize for:" is not the wizard's: it always runs
            # the auto rules (an NPU target would raise here — no NPU).
            cfg["autoconfig_target"] = "npu"
            wizard = OnboardingWizard(cfg, app=stub, probe=probe)
            wizards.append(wizard)
            engine = wizard.engine_page

            # The speech page asks for the language alone.
            speech = wizard.page(wizard.pageIds()[1])
            assert speech.findChildren(QComboBox) == [wizard.language_combo]
            assert not hasattr(wizard, "model_combo")
            for combo in (engine.model_combo, engine.pk_model_combo, engine.backend_combo):
                assert engine.isAncestorOf(combo)

            # Recommended is the default; until the probe lands it says so.
            assert engine.is_recommended() and engine._manual_box.isHidden()
            assert engine.rec_summary.text() == onboarding_engine.CHECKING_TEXT
            engine._probe_thread.join(5)
            assert _process_events_until(app, lambda: engine.recommendation() is not None)
            assert [on_worker for on_worker, _ in probed] == [True], probed
            assert probed[0][1]["backend"] == cfg["backend"]

            # German on the speech page; entering the engine page recomputes.
            wizard.language_combo.setCurrentText(language_label("de"))
            engine.initializePage()
            assert engine.rec_summary.text() == "Parakeet · German model · CPU"
            detail = engine.rec_detail.text()
            assert "fine-tuned for German" in detail and "about 0.7 GB" in detail, detail
            assert len(probed) == 1, "entering the page probed again"
            wizard._apply()
            assert (cfg["backend"], cfg["parakeet_model"]) == ("parakeet", "parakeet-primeline-de")
            assert (cfg["parakeet_quantization"], cfg["device"]) == ("int8", "cpu")
            assert cfg["language"] == "de"
            assert cfg["autoconfig_target"] == "npu", "the wizard rewrote the target"
            # The manual fields, untouched, follow the recommendation.
            assert engine.backend_combo.currentText() == backend_label("parakeet")
            german = choice_label(PARAKEET_MODELS, "parakeet-primeline-de")
            assert engine.pk_model_combo.currentText() == german

            # A language Parakeet does not know: faster-whisper, and the
            # language is still the speech page's alone.
            wizard.language_combo.setCurrentText(language_label("ja"))
            engine.initializePage()
            assert "language" not in engine.values()
            wizard._apply()
            assert (cfg["backend"], cfg["model"], cfg["device"]) == (
                "faster-whisper",
                "large-v3-turbo",
                "cpu",
            )
            assert cfg["language"] == "ja"

            # Choose manually: the fields show up and are what Finish writes;
            # a pick by hand is not overwritten when the page is entered again.
            engine.manual_radio.setChecked(True)
            assert not engine._manual_box.isHidden()
            engine.backend_combo.setCurrentText(backend_label("faster-whisper"))
            engine.model_combo.setCurrentText(model_label("medium"))
            engine.model_combo.activated.emit(engine.model_combo.currentIndex())  # by hand
            engine.device_combo.setCurrentText("cuda")
            engine.initializePage()
            assert model_from_label(engine.model_combo.currentText()) == "medium"
            wizard._apply()
            assert (cfg["backend"], cfg["model"], cfg["device"]) == ("faster-whisper", "medium", "cuda")
            assert cfg["openvino_device"] == engine.ov_device_combo.currentText()
            assert cfg["parakeet_model"] == "parakeet-primeline-de"  # still written in manual mode
            assert cfg["language"] == "ja"

            # The Microphone page: the shared test on the wizard's device, the
            # short instruction instead of the pointer to Settings.
            audio = wizard._audio_page
            assert isinstance(wizard.mic_test, MicTestWidget) and audio.isAncestorOf(wizard.mic_test)
            texts = " ".join(label.text() for label in audio.findChildren(QLabel))
            assert "Speak for three seconds — the bar should move." in texts, texts
            assert "Settings → Audio" not in texts, texts

            def held(device, on_level, is_cancelled):
                # Records until cancelled (bounded, so the thread always ends).
                for _ in range(500):
                    if is_cancelled() or gate.is_set():
                        break
                    time.sleep(0.01)
                return {"peak": 0.5, "rms": 0.1, "seconds": 3.0, "verdict": "ok"}

            wizard.mic_test._run = held
            assert stub.hotkeys.running
            assert wizard.mic_test.start()
            assert not stub.hotkeys.running, "the hotkey stays live while the test records"
            wizard.restart()  # a page change — the wizard leaves the Microphone page
            assert not wizard.mic_test.is_running() and stub.hotkeys.running
            assert wizard.mic_test.status.text() == CANCELLED_TEXT
            wizard.mic_test._worker.join(5)
            wizard.mic_test._end_cooldown()

            stub.queued_state = "recording"
            assert not wizard.mic_test.start()
            assert wizard.mic_test.status.text() == APP_BUSY_TEXT
            stub.state = "idle"

            assert wizard.mic_test.start() and not stub.hotkeys.running
            wizard.done(0)  # Cancel / Esc / the close button
            assert not wizard.mic_test.is_running() and stub.hotkeys.running
            wizard.mic_test._worker.join(5)

            # A probe that fails: the manual fields with a note, Next goes on,
            # Finish writes the saved values back.
            saved = {key: cfg[key] for key in engine_keys}

            def broken(_snapshot):
                raise RuntimeError("probe exploded")

            failed = OnboardingWizard(cfg, probe=broken)
            wizards.append(failed)
            page = failed.engine_page
            page._probe_thread.join(5)
            assert _process_events_until(app, lambda: page._probe_error is not None)
            assert not page.is_recommended() and not page.recommended_radio.isEnabled()
            assert not page._manual_box.isHidden() and not page.note.isHidden()
            assert page.note.text() == onboarding_engine.FAILED_NOTE
            assert page.manual_radio.accessibleDescription() == onboarding_engine.FAILED_NOTE
            assert page.rec_summary.text() == onboarding_engine.FAILED_TEXT
            assert "probe exploded" in page.rec_detail.text()
            assert page.validatePage()
            failed._apply()
            assert {key: cfg[key] for key in engine_keys} == saved

            # No page may push the wizard past its 620 px: the manual fields
            # shown, a probe error and a microphone error that each carry an
            # unbreakable path (a wrapping label demands its longest word).
            long_path = (
                r"C:\Users\a.verylongusername\AppData\Local\Programs\ListenToMe"
                r"\models\huggingface\hub\models--openai--whisper-large-v3"
            )
            page.rec_detail.setText(f"failed: {long_path}")
            failed.mic_test.status.setText(f"Microphone test failed: {long_path}")
            room = failed.width() - 60  # less the wizard's own frame and margins
            for page_id in failed.pageIds():
                shown = failed.page(page_id)
                demanded = shown.minimumSizeHint().width()
                assert 0 < demanded <= room, (shown.title(), demanded, room)

            # A probe still running at Next: never waited on — the first Next
            # switches to the manual fields and says why, the second goes on;
            # Finish meanwhile writes the manual (saved) values.
            gate.clear()

            def slow(_snapshot):
                gate.wait(5)
                return status()

            pending = OnboardingWizard(cfg, probe=slow)
            wizards.append(pending)
            page = pending.engine_page
            assert page.is_recommended() and page.recommendation() is None
            pending._apply()
            assert {key: cfg[key] for key in engine_keys} == saved
            assert not page.validatePage()
            assert not page.is_recommended() and not page._manual_box.isHidden()
            assert page.note.text() == onboarding_engine.PENDING_NOTE
            # The refusal is voiced where focus goes, not left on Next.
            assert page.manual_radio.accessibleDescription() == onboarding_engine.PENDING_NOTE
            assert pending.focusWidget() is page.manual_radio, pending.focusWidget()
            assert page.validatePage()
            gate.set()
            page._probe_thread.join(5)
            assert _process_events_until(app, lambda: page.recommendation() is not None)
            assert page.note.text() == onboarding_engine.READY_NOTE
            assert page.rec_summary.text() != onboarding_engine.CHECKING_TEXT
            assert not page.is_recommended(), "the mode flipped under the user"
            # …and neither did the fields: the note promised that Next keeps
            # what they showed, so Finish still writes the saved values.
            pending._apply()
            assert {key: cfg[key] for key in engine_keys} == saved, "refilled behind the note"
        finally:
            gate.set()
            for item in wizards:
                item.mic_test.cancel()
            _delete_now(app, *wizards)


def _wizard_hotkey_error_follows_the_field():
    """The setup wizard's hotkey refusal follows the field once Next showed it.

    It used to go on naming the refused value after a working one had been
    typed, until Next was pressed again. Before the first refusal the field
    stays quiet, so typing a combination by hand is not interrupted; once one
    is shown, a fix clears it (label and the field's accessible description)
    and a still-broken value is named as it now reads. The real parser imports
    pynput, which the light run has not got, so it is stood in for."""
    from listen_to_me import onboarding

    app = _ensure_qapp()

    class _FakeHotkeys:
        @staticmethod
        def validate(combo):
            return combo == "<ctrl>+<alt>+<space>"

    real = onboarding.Hotkeys
    onboarding.Hotkeys = _FakeHotkeys
    with tempfile.TemporaryDirectory() as tmp:
        stub = _StubApp(Path(tmp))
        wizard = onboarding.OnboardingWizard(stub.cfg, probe=lambda _snapshot: {})
        try:
            wizard.engine_page._probe_thread.join(5)
            edit, error = wizard.hotkey_edit, wizard._hotkey_error
            edit.setText("nonsense")
            assert not error.text(), "an error before Next was pressed"
            assert not wizard._validate_hotkey()
            assert "“nonsense”" in error.text(), error.text()
            # Still broken: named as it reads now, not as it was refused.
            edit.setText("still wrong")
            assert "“still wrong”" in error.text() and "nonsense" not in error.text()
            assert "still wrong" in edit.accessibleDescription()
            # Fixed: gone at once, from the label and from the field.
            edit.setText("<ctrl>+<alt>+<space>")
            assert not error.text(), error.text()
            assert not edit.accessibleDescription()
            # …and quiet again until the next refusal.
            edit.setText("again wrong")
            assert not error.text()
        finally:
            onboarding.Hotkeys = real
            wizard.mic_test.cancel()
            _delete_now(app, wizard)


def _wizard_asks_before_dropping_choices():
    """Cancel / Esc in the setup wizard asks first once something would be
    lost — past the first page, or with the hotkey changed on it — and
    "Keep setting up" keeps the wizard open. Untouched, it closes at once.
    The question itself is stood in for (a modal box would block the run),
    and so is the hotkey parser that Next runs (pynput is not installed on
    the light run)."""
    from listen_to_me import onboarding

    app = _ensure_qapp()

    class _FakeHotkeys:
        @staticmethod
        def validate(_combo):
            return True

    real = onboarding.Hotkeys
    onboarding.Hotkeys = _FakeHotkeys
    with tempfile.TemporaryDirectory() as tmp:
        stub = _StubApp(Path(tmp))
        wizard = onboarding.OnboardingWizard(stub.cfg, probe=lambda _snapshot: {})
        asked: list[bool] = []
        closed: list[bool] = []
        answer = [False]

        def confirm() -> bool:
            asked.append(True)
            return answer[0]

        wizard._confirm_leave = confirm
        wizard.rejected.connect(lambda: closed.append(True))
        try:
            wizard.engine_page._probe_thread.join(5)
            wizard.restart()
            wizard.reject()
            assert not asked and closed == [True], "an untouched wizard asked first"
            closed.clear()
            wizard.restart()
            wizard.next()
            assert wizard.currentId() != wizard.startId()
            wizard.reject()
            assert asked == [True] and not closed, "Keep setting up closed the wizard"
            # Back on the first page, the choices made further on still count.
            wizard.back()
            assert wizard.currentId() == wizard.startId()
            wizard.reject()
            assert len(asked) == 2 and not closed, "going back forgot the progress"
            answer[0] = True
            wizard.reject()
            assert len(asked) == 3 and closed == [True], "Leave setup kept it open"

            fresh = onboarding.OnboardingWizard(stub.cfg, probe=lambda _snapshot: {})
            fresh_asked: list[bool] = []
            fresh._confirm_leave = lambda: fresh_asked.append(True) or False
            try:
                fresh.engine_page._probe_thread.join(5)
                fresh.restart()
                fresh.hotkey_edit.setText("<ctrl>+<shift>+<f9>")
                fresh.reject()
                assert fresh_asked == [True], "a changed hotkey was dropped silently"
            finally:
                fresh.mic_test.cancel()
                _delete_now(app, fresh)
        finally:
            onboarding.Hotkeys = real
            wizard.mic_test.cancel()
            _delete_now(app, wizard)


def _app_disposes_the_setup_wizard():
    """App._run_onboarding hands the wizard to Qt for deletion on the GUI
    thread however it ends — Finish, Cancel, or exec() raising. Left to
    Python's cycle collector (its pages hold bound methods of it), it would be
    destroyed on whichever thread the collection runs — its own hardware probe
    or the model warm-up, both busy importing — and a QWidget destroyed off
    the GUI thread crashes the app."""
    import logging

    from listen_to_me import onboarding
    from listen_to_me.app import App

    class _Wizard:
        made: list = []
        result: int | None = 1  # None: exec() raises

        def __init__(self, cfg, app=None):
            self.deleted = False
            _Wizard.made.append(self)

        def exec(self):
            if _Wizard.result is None:
                raise RuntimeError("exec failed")
            return _Wizard.result

        def deleteLater(self):  # noqa: N802 (Qt naming)
            self.deleted = True

    class _Cfg:
        @staticmethod
        def save():
            return True

    class _App:
        def __init__(self):
            self.cfg, self._quitting, self.calls = _Cfg(), False, []

        def apply_settings(self):
            self.calls.append("apply")

        def _open_settings(self):
            self.calls.append("settings")

        def notify(self, *_args, **_kwargs):
            self.calls.append("notify")

    real, onboarding.OnboardingWizard = onboarding.OnboardingWizard, _Wizard
    app_log = logging.getLogger("listen_to_me.app")
    level = app_log.level
    app_log.setLevel(logging.CRITICAL)  # the raising exec() logs a traceback
    try:
        for result, expected in ((1, ["apply"]), (0, ["settings"]), (None, ["settings"])):
            _Wizard.result = result
            fake = _App()
            App._run_onboarding(fake)
            assert _Wizard.made[-1].deleted, f"exec() → {result}: wizard left to the GC"
            assert fake.calls == expected, (result, fake.calls)
    finally:
        onboarding.OnboardingWizard = real
        app_log.setLevel(level)


def _settings_window_edits_the_new_options():
    """The Settings surfaces of #190/#191: the filler phrase list on the Engine
    page, the "System audio" card on the Audio page, and the second assistant
    profile.

    Four ways this can be broken without anything looking wrong. An editable
    phrase list whose filter is off has to read as inactive, or it looks
    exactly like one in force. `_collect()` is the only path to disk, so a key
    missing from it is a setting that cannot be saved at all — and the second
    assistant profile must not collect a connection of its own, which would be
    one server to configure twice. `_validate` refuses two listeners on one
    chord (pynput delivers the press to both and app.py then registers
    neither), while an empty combination is the documented "off" and must never
    be reported. And the loopback device has to survive a Save from a window
    whose Audio page was never opened: the dropdown holds a placeholder until
    then, and answering from it would drop the device the user picked.

    `Hotkeys` is stood in for exactly as in `_gui_construction`: the real
    parser imports pynput, which needs an X display the CI runner has not
    got."""
    from listen_to_me import settings_ui as _settings_module
    from listen_to_me.settings_ui import SettingsWindow
    from listen_to_me.theme import apply_theme

    app = _ensure_qapp()
    apply_theme(app)

    with tempfile.TemporaryDirectory() as tmp:
        stub = _StubApp(Path(tmp))
        window = SettingsWindow(stub)

        # --- the filler phrase list ----------------------------------------
        assert window.chk_filler.isChecked() is True  # DEFAULTS: the filter is on
        window.chk_filler.setChecked(False)
        assert not window.filler_edit.isEnabled()
        assert not window.filler_reset_button.isEnabled()
        assert not window.filler_status.isEnabled()
        window.chk_filler.setChecked(True)
        assert window.filler_edit.isEnabled() and window.filler_reset_button.isEnabled()
        # The status under the field is live while the list is typed, and
        # announced with the field rather than only as a label beside it (the
        # replacements field two cards away has the same contract).
        window.filler_edit.setPlainText("Vielen Dank\n...")
        status = window.filler_status.text()
        assert "1 phrase active" in status and "line 2 is only punctuation" in status, status
        assert window.filler_edit.accessibleDescription() == status
        window.filler_edit.setPlainText("")
        assert window.filler_status.isHidden()

        # --- where a recorded playback would be sent ------------------------
        # The disclosure belongs to the tick, so it follows the field it is
        # about with no Save in between: the endpoint is configured two cards
        # above, and whoever switches this on has to be able to read where the
        # recording goes while they are doing it. (The wording itself is
        # `assistant destination names where a recording goes`.)
        window.chk_a_sys_enabled.setChecked(False)
        window.a_url_edit.setText("http://localhost:11434/v1")
        hint = window._a_destination_hint
        assert "stays on it" in hint.text(), hint.text()
        window.a_url_edit.setText("https://api.example.com/v1")
        assert "leaves this machine" in hint.text(), hint.text()
        assert "api.example.com" in hint.text()
        # Nothing was saved in between: the sentence is resolved from the
        # field on screen, not from the stored config.
        assert window._collect()["assistant"]["base_url"] == "https://api.example.com/v1"
        assert window.cfg["assistant"]["base_url"] != "https://api.example.com/v1"
        # Never hidden and never greyed out while the profile is off — off is
        # exactly the state the decision gets made in, and a disclosure that
        # only appears after the tick is one the tick could not use. The tense
        # carries the state instead.
        assert not hint.isHidden() and hint.isEnabled()
        assert hint.text().startswith("Switched on,"), hint.text()
        # The sentence is also the switch's accessible description: a sibling
        # label is not announced with the widget it belongs to, and this one
        # belongs to that checkbox.
        assert window.chk_a_sys_enabled.accessibleDescription() == hint.text()
        window.chk_a_sys_enabled.setChecked(True)
        assert not hint.isHidden()
        assert hint.text().startswith("The transcript of every recorded playback"), hint.text()
        assert window.chk_a_sys_enabled.accessibleDescription() == hint.text()
        # Plain text, never Qt's AutoText guess: the host comes out of a text
        # field, so a value with a "<" in it would otherwise be rendered as
        # markup (the History page's transcript rows have the same rule).
        assert hint.textFormat() == _settings_module.Qt.TextFormat.PlainText
        window.a_url_edit.setText("<b>ollama</b>.example.com")
        assert "<b>" not in hint.text(), hint.text()  # no host to quote at all
        window.chk_a_sys_enabled.setChecked(False)
        window.a_url_edit.setText(window.cfg["assistant"]["base_url"])

        # --- the off state says so, and can be reached ----------------------
        # Empty is this source's off switch AND its shipped default, so the
        # field a first-time reader meets is blank under a label that promises
        # a hotkey. The placeholder is the only thing on screen naming that
        # state (the tooltip has to be hovered to be found), and the inline
        # clear button is the only affordance for getting back to it — the way
        # off used to be "select the combination and delete it".
        placeholder = window.sys_hotkey_edit.placeholderText()
        assert "off" in placeholder, placeholder
        assert window.sys_hotkey_edit.isClearButtonEnabled()

        # --- _collect(): every new key round-trips --------------------------
        window.chk_filler.setChecked(False)
        window.filler_edit.setPlainText("Vielen Dank\nThank you")
        window.sys_hotkey_edit.setText("<ctrl>+<alt>+<shift>+<space>")
        window.rb_sys_hold.setChecked(True)
        window.sys_max_seconds_spin.setValue(1200)
        assert window.chk_sys_insert.isChecked(), "the cursor is the default destination"
        window.chk_sys_insert.setChecked(False)
        window.chk_a_sys_enabled.setChecked(True)
        window.a_sys_model_edit.setText("qwen2.5:14b")
        window.a_sys_prompt_edit.setPlainText("write the minutes")
        values = window._collect()
        assert values["filler_filter"] is False
        # No fallback to the shipped list: an emptied field is a legitimate
        # "filter nothing", and the checkbox is the off switch.
        assert values["filler_phrases"] == "Vielen Dank\nThank you"
        assert values["system_audio"] == {
            "hotkey": "<ctrl>+<alt>+<shift>+<space>",
            "hotkey_mode": "hold",
            "device": None,
            "max_seconds": 1200,
            "insert_at_cursor": False,
        }, values["system_audio"]
        assert values["assistant"]["system_audio"] == {
            "enabled": True,
            "model": "qwen2.5:14b",
            "system_prompt": "write the minutes",
        }, values["assistant"]["system_audio"]
        # The connection stays shared — a base_url/api_key of its own here
        # would be a second endpoint to configure for one server.
        assert set(values["assistant"]["system_audio"]) == {"enabled", "model", "system_prompt"}
        # An empty model override is stored verbatim ("use the shared one"),
        # unlike the prompt, which falls back to its default.
        window.a_sys_model_edit.setText("")
        window.a_sys_prompt_edit.setPlainText("")
        collected = window._collect()["assistant"]["system_audio"]
        assert collected["model"] == ""
        assert collected["system_prompt"] == _settings_module.DEFAULT_SYSTEM_AUDIO_PROMPT
        # Every new key is part of the unsaved-changes snapshot too, or Save
        # would not know it changed.
        assert window._collect() != window._saved_snapshot
        window.chk_filler.setChecked(True)
        window.filler_edit.setPlainText(window.cfg["filler_phrases"])
        window.sys_hotkey_edit.setText(window.cfg["system_audio"]["hotkey"])
        window.rb_sys_toggle.setChecked(True)
        window.sys_max_seconds_spin.setValue(window.cfg["system_audio"]["max_seconds"])
        window.chk_sys_insert.setChecked(True)
        window.chk_a_sys_enabled.setChecked(False)
        # Stop after silence: "Off" at 0, collected as an int, part of the
        # unsaved-changes snapshot, and greyed out under a hold hotkey.
        assert window.auto_stop_spin.value() == 0
        assert window.auto_stop_spin.text() == "Off", window.auto_stop_spin.text()
        window.auto_stop_spin.setValue(4)
        assert window._collect()["auto_stop_silence"] == 4
        assert window._collect() != window._saved_snapshot
        window.auto_stop_spin.setValue(0)
        hold_before = window.rb_hold.isChecked()
        window.rb_hold.setChecked(True)
        assert not window.auto_stop_spin.isEnabled()
        window.rb_toggle.setChecked(True)
        assert window.auto_stop_spin.isEnabled()
        (window.rb_hold if hold_before else window.rb_toggle).setChecked(True)
        window.a_sys_prompt_edit.setPlainText(
            window.cfg["assistant"]["system_audio"]["system_prompt"]
        )
        assert window._collect() == window._saved_snapshot

        # --- the loopback device survives a Save ----------------------------
        # Not enumerated at construction (PortAudio can stall for hundreds of
        # ms before anything is on screen), so until the Audio page is first
        # opened the *config* has to answer for the dropdown.
        assert window._sys_devices_loaded is False
        window.cfg["system_audio"]["device"] = 7
        assert window._selected_system_device() == 7
        assert window._collect()["system_audio"]["device"] == 7
        # A stored value that is not an index reads as "Automatic": the null
        # default carries no type, so config.py hands a hand-edit back
        # untouched (bool is an int subclass and is not a device).
        for junk in ("Stereo Mix", True, None, 1.5):
            window.cfg["system_audio"]["device"] = junk
            assert window._selected_system_device() is None, repr(junk)
        # …and it survives the visit that fills the dropdown, even when the
        # device is not there right now: PortAudio indices are positional, so
        # falling back to "Automatic" would drop the choice on the next Save.
        window.cfg["system_audio"]["device"] = 7
        window._show_page("Audio")
        app.processEvents()
        assert window._sys_devices_loaded is True
        assert window._selected_system_device() == 7
        assert window._collect()["system_audio"]["device"] == 7
        # With no loopback device found the card says so — every take would be
        # refused with nothing captured, and nothing else on the page would
        # explain it (there is no PortAudio in the light run, so this is the
        # zero-candidate case).
        if window._sys_candidates == 0:
            from listen_to_me.system_audio import system_audio_help

            hint = window._sys_audio_hint.text()
            assert "No loopback device" in hint, hint
            assert system_audio_help() in hint

        # --- _validate(): one chord cannot drive two listeners --------------
        class _FakeHotkeys:
            valid = ("<ctrl>+<alt>+<space>", "<ctrl>+<alt>+<shift>+<space>")

            @classmethod
            def validate(cls, combo):
                return combo in cls.valid

            @classmethod
            def combo_flags(cls, combo):
                return (True, True)

            @staticmethod
            def equal(combo_a, combo_b):
                return combo_a == combo_b

        class _FakeCriticalBox:
            StandardButton = _settings_module.QMessageBox.StandardButton
            shown: list = []

            @classmethod
            def critical(cls, *args, **_kwargs):
                cls.shown.append(args[-1])

        real_hotkeys, real_box = _settings_module.Hotkeys, _settings_module.QMessageBox
        _settings_module.Hotkeys = _FakeHotkeys
        _settings_module.QMessageBox = _FakeCriticalBox
        try:
            window.hotkey_edit.setText("<ctrl>+<alt>+<space>")
            # Empty: the second source is off, and Save must not report it.
            window.sys_hotkey_edit.setText("")
            assert window._validate(window._collect()) is True
            assert not _FakeCriticalBox.shown, _FakeCriticalBox.shown
            assert not window._sys_hotkey_error.text()
            # Its own combination: accepted.
            window.sys_hotkey_edit.setText("<ctrl>+<alt>+<shift>+<space>")
            assert window._validate(window._collect()) is True
            assert not window._sys_hotkey_error.text()
            # The microphone's: refused, naming both — the inline reason under
            # the field says the same thing while it is being typed, because a
            # label is not announced to a screen reader whose focus is on the
            # Save button that refused.
            window.sys_hotkey_edit.setText("<ctrl>+<alt>+<space>")
            assert window._validate(window._collect()) is False
            assert _FakeCriticalBox.shown and "same combination" in _FakeCriticalBox.shown[-1]
            assert "Same combination" in window._sys_hotkey_error.text()
            # A combination that does not parse is refused like the
            # microphone's, and never silently kept.
            _FakeCriticalBox.shown.clear()
            window.sys_hotkey_edit.setText("nonsense")
            assert window._validate(window._collect()) is False
            assert "Invalid system audio hotkey" in _FakeCriticalBox.shown[-1]
            assert "not a valid combination" in window._sys_hotkey_error.text()
        finally:
            _settings_module.Hotkeys, _settings_module.QMessageBox = real_hotkeys, real_box
            window.sys_hotkey_edit.setText(window.cfg["system_audio"]["hotkey"])

        window.deleteLater()
        app.processEvents()


def _system_audio_profiles(names):
    """The shape `audio.input_device_profiles()` returns, for a list of device
    names. The index is the enumeration order, exactly as PortAudio hands it
    out — which is what makes a stored index positional in the first place."""
    return [
        {
            "index": index,
            "name": name,
            "hostapi": "WASAPI",
            "channels": 2,
            "samplerate": 48000.0,
        }
        for index, name in enumerate(names)
    ]


def _load_faked_system_devices(window, inputs, outputs, platform):
    """Fill `window`'s system-audio dropdown from injected device lists, as if
    PortAudio and the platform said so. Returns
    `system_audio.system_audio_help()` for that platform — the sentence the
    card's hint has to carry verbatim.

    Both enumerations are patched on `listen_to_me.audio`, because
    `_load_system_devices` imports them inside its own body — the same lazy
    import that keeps PortAudio off the constructor path. `sys.platform` is
    patched around the call and put straight back: the hint's actionable half
    is `system_audio_help()`, which branches on the platform, so a Windows
    machine's card cannot be checked on the Linux CI runner without saying so.
    (`_portaudio_path_prepend` does the same with `sys.frozen`, for the same
    reason.)
    """
    from listen_to_me import audio
    from listen_to_me.system_audio import system_audio_help

    saved = (audio.input_device_profiles, audio.list_output_devices, sys.platform)
    audio.input_device_profiles = lambda: _system_audio_profiles(inputs)
    audio.list_output_devices = lambda: list(enumerate(outputs))
    sys.platform = platform
    try:
        window._load_system_devices()
        return system_audio_help()
    finally:
        audio.input_device_profiles, audio.list_output_devices, sys.platform = saved


def _load_real_system_devices(window, devices, hostapis, platform="win32"):
    """Fill `window`'s system-audio dropdown through the REAL enumeration —
    `audio.list_output_devices()` and `audio.input_device_profiles()` against a
    stand-in `sounddevice` — instead of patching those two out the way
    `_load_faked_system_devices` does.

    Both helpers are needed. Injecting profiles is how the *wording* is checked
    against a machine shape (three of them, above); this one is the only way to
    check the *enumeration* the wording is built from, and the enumeration is
    what named PortAudio's host-API duplicates as "your outputs".
    """
    from listen_to_me.system_audio import system_audio_help

    with _as_sounddevice(_fake_sounddevice(devices, hostapis), platform):
        window._load_system_devices()
        return system_audio_help()


def _system_audio_rows(window):
    """Every row of the system-audio dropdown as a dict: `text`, `selectable`,
    `enabled` and `announce` (what a screen reader reads instead of the text).

    Read off the combo's own model, because those flags are what Qt itself
    consults: its arrow-key walk skips a row without `ItemIsSelectable`, and
    its popup refuses a click on one that is not enabled. Asserting the flags
    is therefore asserting the behaviour, without a pixel in it.
    """
    from PySide6.QtCore import Qt

    combo = window.sys_device_combo
    model = combo.model()
    rows = []
    for row in range(combo.count()):
        index = model.index(row, 0)
        flags = model.flags(index)
        rows.append(
            {
                "text": combo.itemText(row),
                "selectable": bool(flags & Qt.ItemFlag.ItemIsSelectable),
                "enabled": bool(flags & Qt.ItemFlag.ItemIsEnabled),
                "announce": model.data(index, Qt.ItemDataRole.AccessibleTextRole),
            }
        )
    return rows


def _system_audio_picker_reads_as_an_output_picker():
    """What the "System audio" dropdown offers, on the three machine shapes
    that matter (#195).

    The complaint: the card is headed "System audio", and on a Windows machine
    without "Stereo Mix" the list under it was a flat row of microphones —
    "vor allen Dingen fehlen mir da meine Audio-Ausgabegeräte". PortAudio
    records from inputs only, so an output device can never *be* in this list;
    what was fixable is that the list now says which half of it records the
    computer and which half does not, and says so out loud when the first half
    is empty instead of leaving the microphones to read as the answer.

    Two groups, each introduced by a row that nothing can choose. That is the
    load-bearing part: a pickable heading parses to no index, so choosing it
    would silently switch the device back to "Automatic" on the next Save —
    which is why every non-selectable row is put through
    `input_device_from_label` here as well.

    Every rule #191 established is re-asserted, because each is a way to write
    the wrong device without anything looking wrong: the matched *fragment* is
    shown and the score never is, an unsaved on-screen pick survives a
    Refresh, a configured device that is currently absent keeps a parseable row
    of its own, and a window whose Audio page was never opened still saves the
    stored index.
    """
    from listen_to_me.choices import input_device_from_label
    from listen_to_me.settings_ui import (
        _SYS_GROUP_ABSENT,
        _SYS_GROUP_LOOPBACK,
        _SYS_GROUP_OTHER,
        _SYS_NO_LOOPBACK_ROW,
        _SYSTEM_AUDIO_AUTO,
        SettingsWindow,
    )
    from listen_to_me.system_audio import device_label, loopback_output_name
    from listen_to_me.theme import apply_theme

    # No heading may ever parse to a device index — nor may "Automatic", which
    # is the same promise the list has kept since #191.
    for label in (
        _SYSTEM_AUDIO_AUTO,
        _SYS_GROUP_LOOPBACK,
        _SYS_GROUP_OTHER,
        _SYS_GROUP_ABSENT,
        _SYS_NO_LOOPBACK_ROW,
    ):
        assert ":" not in label, label
        assert input_device_from_label(label) is None, label

    # The output a loopback device belongs to, read out of its own name — the
    # user thinks in outputs, and the mechanism marker is noise in front of
    # the only words they recognize. Where the name carries no mapping, none
    # is invented: a made-up one promises a take comes from an output that
    # nothing in the system connects it to.
    assert loopback_output_name(
        {"name": "Monitor of Built-in Audio Analog Stereo", "hint": "monitor of"}
    ) == "Built-in Audio Analog Stereo"
    assert loopback_output_name(
        {"name": "Monitor von Lautsprecher (Realtek)", "hint": "monitor von"}
    ) == "Lautsprecher (Realtek)"
    assert loopback_output_name(
        {"name": "Speakers (Realtek(R) Audio) [Loopback]", "hint": "[loopback]"}
    ) == "Speakers (Realtek(R) Audio)"
    for nothing in (
        {"name": "Stereo Mix (Realtek(R) Audio)", "hint": "stereo mix"},
        {"name": "CABLE Output (VB-Audio Virtual Cable)", "hint": "cable output"},
        {"name": "BlackHole 2ch", "hint": "blackhole"},
        {"name": "[Loopback]", "hint": "[loopback]"},  # nothing left of the name
        {"name": "Built-in Microphone"},  # not a candidate at all: no hint key
    ):
        assert loopback_output_name(nothing) is None, nothing
    # A row never carries the score. It is a sum of LOOPBACK_HINTS weights, not
    # a percentage: "140" beside a device name reads as a confidence and is
    # not one.
    scored = {"index": 7, "name": "Speakers [Loopback]", "hint": "[loopback]", "score": 140}
    assert "140" not in device_label(scored), device_label(scored)
    assert "score" not in device_label(scored).casefold()

    app = _ensure_qapp()
    apply_theme(app)

    def rows_after(window, inputs, outputs, platform):
        _load_faked_system_devices(window, inputs, outputs, platform)
        rows = _system_audio_rows(window)
        # Whatever the shape: nothing unpickable may parse to an index, the
        # first row is always "Automatic", and the current row is a real
        # answer rather than a heading Qt happened to land on.
        assert rows[0]["text"] == _SYSTEM_AUDIO_AUTO and rows[0]["selectable"]
        for row in rows:
            if not row["selectable"]:
                assert input_device_from_label(row["text"]) is None, row
                assert not row["enabled"], row  # greyed out, and announced as such
        assert window.sys_device_combo.currentIndex() >= 0
        assert rows[window.sys_device_combo.currentIndex()]["selectable"]
        return rows

    def texts(rows):
        return [row["text"] for row in rows]

    def group_at(rows, heading):
        """The selectable rows between `heading` and the next heading."""
        labels = texts(rows)
        # A heading that is missing entirely is the `_sys_add_unselectable`
        # read-back having dropped it: it stayed pickable, so no heading was
        # left rather than a pickable one. Named, because a bare ValueError
        # from the lookup below would not say that.
        assert heading in labels, (heading, labels)
        start = labels.index(heading) + 1
        group = []
        for row in rows[start:]:
            if not row["selectable"] and row["text"]:
                break  # the next heading
            if row["text"]:
                group.append(row["text"])
        return group

    with tempfile.TemporaryDirectory() as tmp:
        window = SettingsWindow(_StubApp(Path(tmp)))
        try:
            # --- shape 1: Windows, no Stereo Mix, no cable — the report -----
            rows = rows_after(
                window,
                ["Microphone (Realtek(R) Audio)", "Microphone Array (Intel Smart Sound)"],
                ["Speakers (Realtek(R) Audio)", "Jabra SPEAK 410 USB"],
                "win32",
            )
            headings = [row for row in rows if row["text"] == _SYS_GROUP_LOOPBACK]
            assert len(headings) == 1, texts(rows)
            heading = headings[0]
            assert not heading["selectable"] and not heading["enabled"], heading
            # A screen reader must not read a heading as one of the choices:
            # disabled already says "unavailable", and this says what it is.
            assert heading["announce"] == f"Group heading. {_SYS_GROUP_LOOPBACK}", heading
            # The empty group keeps its heading and says so, rather than
            # letting the microphones below read as the answer.
            assert group_at(rows, _SYS_GROUP_LOOPBACK) == [], rows
            assert _SYS_NO_LOOPBACK_ROW in texts(rows), texts(rows)
            assert texts(rows).index(_SYS_NO_LOOPBACK_ROW) < texts(rows).index(_SYS_GROUP_OTHER)
            # The microphones are offered, under a heading that says they are
            # microphones — and nothing above that heading pretends otherwise.
            assert group_at(rows, _SYS_GROUP_OTHER) == [
                "0: Microphone (Realtek(R) Audio)",
                "1: Microphone Array (Intel Smart Sound)",
            ], rows
            other = texts(rows).index(_SYS_GROUP_OTHER)
            assert all(
                input_device_from_label(row["text"]) is None
                for row in rows[:other]
            ), texts(rows[:other])
            # A separator introduces each group: Qt draws the line, the row
            # above carries the words.
            assert any(not row["text"] and not row["selectable"] for row in rows)

            # --- shape 2: Windows with the newer PortAudio's twins (#194) ---
            rows = rows_after(
                window,
                [
                    "Microphone (Realtek(R) Audio)",
                    "Speakers (Realtek(R) Audio) [Loopback]",
                    "Jabra SPEAK 410 USB [Loopback]",
                    "Stereo Mix (Realtek(R) Audio)",
                ],
                ["Speakers (Realtek(R) Audio)", "Jabra SPEAK 410 USB"],
                "win32",
            )
            loopbacks = group_at(rows, _SYS_GROUP_LOOPBACK)
            # The list now reads as the output picker the user expected: the
            # twins first (the strongest hint there is, and it trips "loopback"
            # as well, so the weights add up past Stereo Mix), each labelled
            # with the OUTPUT it records and not with the marker.
            assert loopbacks == [
                "1: Speakers (Realtek(R) Audio)  — records this output, matched “[loopback]”",
                "2: Jabra SPEAK 410 USB  — records this output, matched “[loopback]”",
                "3: Stereo Mix (Realtek(R) Audio)  — loopback input, matched “stereo mix”",
            ], loopbacks
            assert _SYS_NO_LOOPBACK_ROW not in texts(rows)
            # Every candidate row is still parseable, which is what Save reads.
            assert [input_device_from_label(text) for text in loopbacks] == [1, 2, 3]
            assert group_at(rows, _SYS_GROUP_OTHER) == ["0: Microphone (Realtek(R) Audio)"]

            # An unsaved pick survives a Refresh — repopulating from the saved
            # config would silently revert the device just chosen. Stereo Mix,
            # deliberately: it is the row the Linux shape below has no index
            # for, which is what the absent-device rule is about.
            window.sys_device_combo.setCurrentText(loopbacks[2])
            assert window._selected_system_device() == 3
            rows = rows_after(
                window,
                [
                    "Microphone (Realtek(R) Audio)",
                    "Speakers (Realtek(R) Audio) [Loopback]",
                    "Jabra SPEAK 410 USB [Loopback]",
                    "Stereo Mix (Realtek(R) Audio)",
                ],
                ["Speakers (Realtek(R) Audio)", "Jabra SPEAK 410 USB"],
                "win32",
            )
            assert window._selected_system_device() == 3
            assert window._collect()["system_audio"]["device"] == 3

            # --- shape 3: Linux, PulseAudio/PipeWire monitor sources --------
            rows = rows_after(
                window,
                [
                    "Built-in Microphone",
                    "Monitor of Built-in Audio Analog Stereo",
                    "Monitor of HDMI / DisplayPort",
                ],
                ["Built-in Audio Analog Stereo", "HDMI / DisplayPort", "USB Speaker"],
                "linux",
            )
            assert group_at(rows, _SYS_GROUP_LOOPBACK) == [
                "1: Built-in Audio Analog Stereo  — records this output, matched “monitor of”",
                "2: HDMI / DisplayPort  — records this output, matched “monitor of”",
            ], rows
            assert group_at(rows, _SYS_GROUP_OTHER) == ["0: Built-in Microphone"]
            # "Monitor of ..." is a source name, not what the user calls the
            # device — the primary label is the output, the mechanism is the
            # secondary half of the row.
            assert not any(
                text.split(":", 1)[1].strip().startswith("Monitor of")
                for text in group_at(rows, _SYS_GROUP_LOOPBACK)
            ), rows
            # The pick from shape 2 is gone from this machine: it stays as a
            # parseable row of its own under its own heading, because PortAudio
            # indices are positional and falling back to "Automatic" would drop
            # the choice on the next Save.
            assert window._selected_system_device() == 3, texts(rows)
            assert "3: (not available right now)" in texts(rows), texts(rows)
            absent = texts(rows).index(_SYS_GROUP_ABSENT)
            assert texts(rows)[absent + 1] == "3: (not available right now)"
        finally:
            window.deleteLater()
            app.processEvents()

    # A Save from a window whose Audio page was never opened writes back the
    # stored index: until the first visit the dropdown holds only the
    # placeholder, and answering from it would drop the user's device.
    with tempfile.TemporaryDirectory() as tmp:
        stub = _StubApp(Path(tmp))
        stub.cfg["system_audio"]["device"] = 7
        window = SettingsWindow(stub)
        try:
            assert window._sys_devices_loaded is False
            assert window._collect()["system_audio"]["device"] == 7
            # …and it is still 7 after the visit that fills the dropdown from a
            # machine where index 7 does not exist.
            rows = _system_audio_rows(window)
            _load_faked_system_devices(window, ["Built-in Microphone"], ["Speakers"], "win32")
            assert window._collect()["system_audio"]["device"] == 7
            assert "7: (not available right now)" == window.sys_device_combo.currentText()
        finally:
            window.deleteLater()
            app.processEvents()


def _system_audio_hint_names_the_outputs_it_cannot_record():
    """The sentence the report was actually missing (#195): the card names the
    outputs this machine has, says that none of them can be recorded directly,
    and gives the platform's fix — in the order the user acts in.

    A dropdown that can only ever offer input devices is not wrong, but on its
    own it is unusable: someone looking for "Speakers (Realtek)" has to read
    that their outputs exist, that this build cannot record them, what to do
    about it, and that pressing Refresh afterwards is the last step. The fix
    itself comes from `system_audio.system_audio_help()` and is asserted to be
    embedded verbatim — one wording in one place, because the notification
    that refuses a take carries the same one and two drifting copies are how a
    user follows the one that no longer matches their system.

    Bounded, too: a machine with fifteen outputs must grow the hint by a count,
    not by twelve device names.
    """
    from listen_to_me.settings_ui import SettingsWindow
    from listen_to_me.system_audio import (
        OUTPUTS_NAMED,
        output_list_phrase,
        outputs_without_loopback,
    )
    from listen_to_me.theme import apply_theme

    # Which outputs are named: the ones no candidate resolves to. A candidate
    # that maps to no output at all ("Stereo Mix") covers nothing — it may
    # carry the output the user wants, but nothing in its name says which.
    monitor = {"name": "Monitor of Built-in Audio Analog Stereo", "hint": "monitor of"}
    stereo_mix = {"name": "Stereo Mix (Realtek(R) Audio)", "hint": "stereo mix"}
    outputs = ["Built-in Audio Analog Stereo", "HDMI / DisplayPort"]
    assert outputs_without_loopback(outputs, [monitor]) == ["HDMI / DisplayPort"]
    assert outputs_without_loopback(outputs, [stereo_mix]) == outputs
    assert outputs_without_loopback(outputs, []) == outputs
    assert outputs_without_loopback([], [monitor]) == []
    # Windows' MME host API truncates device names to 31 characters, so the
    # output entry and its loopback twin agree only on a prefix.
    truncated = {"name": "Speakers (High Definition Audi [Loopback]", "hint": "[loopback]"}
    assert outputs_without_loopback(["Speakers (High Definition Audio Device)"], [truncated]) == []
    # …but a prefix of three characters is not a pairing, it is a collision.
    assert outputs_without_loopback(["USB"], [{"name": "USB Speaker [Loopback]",
                                               "hint": "[loopback]"}]) == ["USB"]

    # An empty list is a landmine, not an impossibility: `quoted[-1]` raised
    # IndexError. Its only caller is guarded by `if missing:` today, which is
    # exactly why the guard belongs in the function — the next caller reads the
    # signature, and nothing in it says the list may not be empty.
    assert output_list_phrase([]) == ""
    assert output_list_phrase([], limit=0) == ""
    assert output_list_phrase(["A"]) == "“A”"
    assert output_list_phrase(["A", "B"]) == "“A” and “B”"
    assert output_list_phrase(["A", "B", "C"]) == "“A”, “B” and “C”"
    assert OUTPUTS_NAMED == 3  # the wording above is bounded by this
    assert output_list_phrase(["A", "B", "C", "D", "E"]) == "“A”, “B”, “C” and 2 more"

    app = _ensure_qapp()
    apply_theme(app)
    many = [f"Output {n}" for n in range(1, 16)]

    with tempfile.TemporaryDirectory() as tmp:
        window = SettingsWindow(_StubApp(Path(tmp)))
        try:
            # --- shape 1: Windows, no candidate — the reported case ---------
            help_text = _load_faked_system_devices(
                window,
                ["Microphone (Realtek(R) Audio)"],
                ["Speakers (Realtek(R) Audio)", "Jabra SPEAK 410 USB"],
                "win32",
            )
            assert "Stereo Mix" in help_text, help_text  # the platform took effect
            hint = window._sys_audio_hint.text()
            assert window._sys_candidates == 0
            assert "⚠ No loopback device was found" in hint, hint
            assert (
                "Your outputs are “Speakers (Realtek(R) Audio)” and “Jabra SPEAK 410 USB” "
                "— none of them can be recorded directly on this build." in hint
            ), hint
            assert help_text in hint, hint
            # The order the user acts in: what is missing, then how to get it,
            # then the Refresh that picks it up without a restart.
            assert hint.index("Your outputs are") < hint.index(help_text) < hint.index(
                "Then press “Refresh”"
            ), hint
            assert "no restart needed" in hint, hint

            # --- shape 2: every output twinned (#194) — nothing to complain --
            help_text = _load_faked_system_devices(
                window,
                [
                    "Microphone (Realtek(R) Audio)",
                    "Speakers (Realtek(R) Audio) [Loopback]",
                    "Jabra SPEAK 410 USB [Loopback]",
                ],
                ["Speakers (Realtek(R) Audio)", "Jabra SPEAK 410 USB"],
                "win32",
            )
            hint = window._sys_audio_hint.text()
            assert window._sys_candidates == 2
            assert "⚠" not in hint, hint
            assert "Your outputs are" not in hint and "cannot be recorded" not in hint, hint
            assert "Then press “Refresh”" not in hint, hint
            # The platform's fix stays on screen even so: picking the monitor
            # that belongs to the output actually in use is the part users get
            # wrong.
            assert help_text in hint, hint

            # --- shape 3: Linux monitors, one output without one ------------
            help_text = _load_faked_system_devices(
                window,
                ["Built-in Microphone", "Monitor of Built-in Audio Analog Stereo"],
                ["Built-in Audio Analog Stereo", "USB Speaker"],
                "linux",
            )
            hint = window._sys_audio_hint.text()
            assert "Monitor of" in help_text and "PipeWire" in help_text, help_text
            assert window._sys_candidates == 1
            assert "⚠" not in hint, hint
            # Named, and in the singular: there is a loopback device, just not
            # for this output.
            assert (
                "No loopback device was found for “USB Speaker” — that output cannot "
                "be recorded directly on this build." in hint
            ), hint
            assert help_text in hint, hint

            # --- shape 4: one soundcard, four host APIs (the filter) --------
            # PortAudio lists every endpoint once per host API, plus two
            # pseudo-devices. Unfiltered, this machine's hint read “No loopback
            # device was found for “Microsoft Sound Mapper - Output”, “Primary
            # Sound Driver” and “Speakers (Realtek HD Audio output)”” — while
            # #194 was working perfectly. Two of those the user does not have;
            # the third is the same speaker under WDM-KS.
            help_text = _load_real_system_devices(
                window, _windows_devices(twin=True), _WINDOWS_HOSTAPIS
            )
            hint = window._sys_audio_hint.text()
            assert window._sys_candidates == 1, window._sys_candidates
            assert window._sys_missing_outputs == [], window._sys_missing_outputs
            assert "cannot be recorded" not in hint and "Your outputs are" not in hint, hint
            for phantom in _WINDOWS_PHANTOMS:
                assert phantom not in hint, (phantom, hint)
            assert help_text in hint, hint

            # …and with no twin, the reported machine: ONE output named, the
            # one that exists, not six entries for one speaker.
            help_text = _load_real_system_devices(
                window, _windows_devices(twin=False), _WINDOWS_HOSTAPIS
            )
            hint = window._sys_audio_hint.text()
            assert window._sys_candidates == 0
            assert window._sys_missing_outputs == [_ONE_SPEAKER], window._sys_missing_outputs
            assert (
                f"Your outputs are “{_ONE_SPEAKER}” — none of them can be recorded "
                "directly on this build." in hint
            ), hint
            for phantom in _WINDOWS_PHANTOMS:
                assert phantom not in hint, (phantom, hint)
            assert "and 3 more" not in hint, hint  # the bound spent on duplicates

            # --- bounded: three outputs vs fifteen of the same names --------
            _load_faked_system_devices(window, ["Microphone"], many[:3], "win32")
            few_hint = window._sys_audio_hint.text()
            _load_faked_system_devices(window, ["Microphone"], many, "win32")
            many_hint = window._sys_audio_hint.text()
            assert "“Output 1”, “Output 2”, “Output 3” and 12 more" in many_hint, many_hint
            assert "Output 15" not in many_hint, many_hint
            # Twelve more devices, at most a handful of characters more text.
            assert len(many_hint) - len(few_hint) <= 20, (len(few_hint), len(many_hint))
        finally:
            window.deleteLater()
            app.processEvents()


def _gui_construction():
    from listen_to_me import overlay as overlay_module
    from listen_to_me.onboarding import OnboardingWizard
    from listen_to_me.overlay import Overlay
    from listen_to_me.settings_ui import SettingsWindow
    from listen_to_me.theme import apply_theme
    from listen_to_me.widgets import HotkeyCaptureDialog

    app = _ensure_qapp()
    apply_theme(app)

    with tempfile.TemporaryDirectory() as tmp:
        stub = _StubApp(Path(tmp))

        window = SettingsWindow(stub)
        # Sidebar has non-selectable section headers, so nav rows and stack
        # indexes differ; the Home hub is preselected and _show_page maps by title.
        assert window.nav.currentRow() == window._nav_row["Home"]
        assert window.stack.currentIndex() == window._home_index

        # The microphone list is enumerated on the first visit to the Audio
        # page, not during construction (PortAudio can stall for hundreds of
        # ms before anything is on screen). Until then the dropdown holds only
        # the placeholder, so the *config* has to answer for it — reading the
        # placeholder would make Save drop the stored microphone.
        assert window._devices_loaded is False
        window.cfg["input_device"] = 3
        assert window._selected_input_device() == 3
        window.cfg["input_device"] = None
        window._show_page("Audio")
        app.processEvents()
        assert window._devices_loaded is True
        window._show_page("Home")

        # Every page's scroll area is a Tab stop, so none may be an unnamed pane.
        from PySide6.QtWidgets import QScrollArea

        unnamed = [a for a in window.findChildren(QScrollArea) if not a.accessibleName()]
        assert not unnamed, f"{len(unnamed)} scroll area(s) without an accessible name"

        # Home hub: the hotkey renders as key caps, the stored transcript is
        # listed, and the hero mirrors every app state (posted by App via
        # set_app_state). isHidden() not isVisible(): the window isn't shown.
        from PySide6.QtWidgets import QLabel

        from listen_to_me.keymap import pretty_keys

        assert pretty_keys("<ctrl>+<alt>+<space>") == ["Ctrl", "Alt", "Space"]
        assert pretty_keys("<f9>") == ["F9"]
        assert pretty_keys("<ctrl>++") == ["Ctrl", "+"]  # literal plus key kept
        assert pretty_keys("") == []
        assert window.home._chips_row.count() >= 1
        recent_text = " ".join(
            label.text() for label in window.home._recent_frame.findChildren(QLabel)
        )
        assert "A stored transcript" in recent_text
        window.set_app_state("recording")
        assert "Stop" in window.home.record_button.text()
        assert not window.home.cancel_button.isHidden()

        # The take clock the tray and the floating icon carry, on the hero as
        # well: the biggest recording control the app has kept a frozen
        # "Recording" for the whole take. Same format_duration as the other two
        # surfaces, so one second cannot render three ways.
        assert window.home.state_label.text() == "Recording — speak now"
        window.set_app_elapsed(72)
        assert window.home.state_label.text() == "Recording 1:12 — speak now"
        # A value that isn't a clock reads 0:00 rather than raising inside
        # App's poll timer; None means "no tick yet" and keeps the wording the
        # headline had before the first one.
        window.set_app_elapsed(-3)
        assert window.home.state_label.text() == "Recording 0:00 — speak now"
        window.set_app_elapsed(None)
        assert window.home.state_label.text() == "Recording — speak now"
        window.set_app_elapsed(72)

        window.set_app_state("processing")
        assert not window.home.record_button.isEnabled()
        # The transcription starts from the plain word — the take's clock does
        # not carry over — and is counted once App feeds it (only after a few
        # seconds, see app._PROCESSING_CLOCK_AFTER_S): a long take can
        # transcribe for minutes, and a frozen headline reads as a hang.
        assert window.home.state_label.text() == "Transcribing…"
        window.set_app_elapsed(99)
        assert window.home.state_label.text() == "Transcribing for 1:39…"
        window.set_app_elapsed(None)
        assert window.home.state_label.text() == "Transcribing…"
        window.set_app_state("idle")
        assert window.home.record_button.isEnabled()
        assert window.home.cancel_button.isHidden()
        window.set_app_elapsed(99)
        assert window.home.state_label.text() == "Ready to dictate"
        # The next take starts from the wording without a clock again.
        window.set_app_state("recording")
        assert window.home.state_label.text() == "Recording — speak now"
        window.set_app_state("idle")

        # A paused hotkey is named on the hero as well: "Press the hotkey in
        # any app" is the lie the tray status line refuses to tell. The button
        # beside it still records, so it stays enabled, and lifting the pause
        # brings the old line back word for word.
        from listen_to_me import home_page as home_page_module

        idle_hint = window.home.hint_label.text()
        stub.hotkey_paused = True
        window.home.set_state("idle")
        assert window.home.hint_label.text() == home_page_module._PAUSED_HINT
        assert window.home.state_label.text() == "Ready to dictate"
        assert window.home.record_button.isEnabled()
        stub.hotkey_paused = False
        window.home.set_state("idle")
        assert window.home.hint_label.text() == idle_hint, window.home.hint_label.text()

        # Record-button debounce: a double-click emits two clicked signals
        # before the event poll runs — only ONE toggle may be posted, or the
        # recording would start and instantly stop ("too short").
        posts_before = len(stub.posts)
        window.home._toggle()
        window.home._toggle()  # the double-click's second click
        assert stub.posts[posts_before:] == [("toggle",)]

        # Footer, bottom left: the GitHub and Releases buttons next to the
        # version are real controls that open the project and the download page
        # — before them, the only route to either was the tray menu. Clicked
        # with the browser patched out; a check may never launch anything.
        from listen_to_me import RELEASES_URL, REPO_URL
        from listen_to_me import settings_ui as settings_ui_module

        for button, url in (
            (window.repo_button, REPO_URL),
            (window.releases_button, RELEASES_URL),
        ):
            assert button.isEnabled()
            assert url in button.toolTip()
            assert button.accessibleName(), "a footer link has no accessible name"

        # The version — footer and Updates page — can be selected and copied
        # into a bug report, by mouse only, so neither label joins the Tab chain.
        from PySide6.QtCore import Qt

        from listen_to_me import __version__ as _app_version

        for label in (window.version_label, window.update_current_label):
            assert _app_version in label.text(), label.text()
            flags = label.textInteractionFlags()
            assert flags & Qt.TextInteractionFlag.TextSelectableByMouse, (
                f"the version label {label.text()!r} cannot be selected"
            )
            assert not flags & Qt.TextInteractionFlag.TextSelectableByKeyboard

        opened: list[str] = []

        class _FakeBrowser:
            @staticmethod
            def open(url):
                opened.append(url)
                return True

        class _DeadBrowser:
            @staticmethod
            def open(url):
                return False  # no handler registered / BROWSER points nowhere

        real_browser = settings_ui_module.webbrowser
        try:
            settings_ui_module.webbrowser = _FakeBrowser
            window.repo_button.click()
            window.releases_button.click()
            # Distinct targets: a Releases link that lands on the project page
            # is the one thing this button must not do.
            assert opened == [REPO_URL, RELEASES_URL], opened
            # A browser that refuses to open must say so — an unreported
            # failure leaves a button that looks alive and does nothing.
            settings_ui_module.webbrowser = _DeadBrowser
            for button in (window.repo_button, window.releases_button):
                window.footer_status.setText("")
                button.click()
                assert window.footer_status.text(), "a failed browser launch reports nothing"
        finally:
            settings_ui_module.webbrowser = real_browser
            window._footer_status_timer.stop()
            window.footer_status.setText("")

        # Ctrl+S applies — it never closes the window the way Save does — and
        # the Apply button names the key, so the shortcut can be found at all.
        from PySide6.QtGui import QKeySequence

        assert window.apply_shortcut.key() == QKeySequence(QKeySequence.StandardKey.Save)
        apply_keys = window.apply_shortcut.key().toString(
            QKeySequence.SequenceFormat.NativeText
        )
        assert apply_keys and apply_keys in window.apply_button.toolTip(), (
            window.apply_button.toolTip()
        )
        # The write itself is Apply's and needs pynput to validate the hotkey,
        # which the light checks run without — so it is stood in for, and
        # what is asserted is that the key reaches Apply and not Save.
        applied: list[bool] = []
        window._apply_values = lambda: applied.append(True) or True
        window.apply_shortcut.activated.emit()
        try:
            assert applied == [True], "Ctrl+S did not apply the settings"
            assert window.footer_status.text() == "Settings applied ✓", (
                window.footer_status.text()
            )
            assert window.result() == 0, "Ctrl+S closed the window like Save"
        finally:
            del window._apply_values
            window._footer_status_timer.stop()
            window.footer_status.setText("")

        # The at-a-glance cards are controls, not decoration: they must take
        # keyboard focus and open their settings page on Space/Enter. Enter
        # especially — an unaccepted Return would fall through to the dialog's
        # default button (Save) and close the window instead.
        from PySide6.QtCore import QEvent, Qt
        from PySide6.QtGui import QKeyEvent

        for key in (Qt.Key.Key_Return, Qt.Key.Key_Space):
            window._show_page("Home")
            card = window.home.card_mic
            assert card.focusPolicy() != Qt.FocusPolicy.NoFocus, "stat card is not focusable"
            assert card.accessibleName(), "stat card has no accessible name"
            card.setFocus(Qt.FocusReason.TabFocusReason)
            card.keyPressEvent(QKeyEvent(QEvent.Type.KeyPress, key, Qt.KeyboardModifier.NoModifier))
            assert window.nav.currentRow() == window._nav_row["Audio"], key

        # The language card must not show the (ignored) Whisper language for
        # the Parakeet backend — Parakeet always auto-detects.
        stub.cfg.data["backend"] = "parakeet"
        window.home.refresh()
        assert window.home.card_language.value.text() == "Auto-detect"
        stub.cfg.data["backend"] = "faster-whisper"
        window.home.refresh()

        # The Updates check button swaps its label while the check runs. A
        # control that resizes under the cursor can drop the click that is
        # pressing it, so the button is pinned to the wider label — character
        # counts are no proof of that in a proportional font.
        # Deliberately WITHOUT opening the page: _on_page_changed would fire the
        # automatic check, and the checks must never touch the network.
        from listen_to_me.settings_ui import _CHECK_LABEL, _CHECKING_LABEL

        def _laid_out_width(button) -> int:
            # What the user actually sees: a layout gives the button its size
            # hint but never goes below the pinned minimum, and sizeHint() on
            # its own is blind to that pin.
            return max(button.sizeHint().width(), button.minimumWidth())

        idle_width = _laid_out_width(window.update_check_button)
        window.update_check_button.setText(_CHECKING_LABEL)
        assert _laid_out_width(window.update_check_button) == idle_width, (
            "the update check button resizes when it switches to the busy label"
        )
        window.update_check_button.setText(_CHECK_LABEL)

        # Every download outcome that does NOT restart the app has to leave the
        # page idle. The failed-swap path used to reset it by hand and had
        # drifted: it left the progress bar at 100 %, so the failure message sat
        # under a full bar that reads as success.
        window.update_progress.setValue(100)
        window.update_progress.setVisible(True)
        window.update_cancel_button.setVisible(True)
        window._update_busy = True
        window._end_update_download("Could not apply update: boom", error=True)
        assert window.update_progress.isHidden(), "progress bar survives a failed update"
        assert window.update_cancel_button.isHidden(), "cancel button survives a failed update"
        assert window.update_check_button.isEnabled()
        # The install button follows the selected row again rather than being
        # switched on blindly — nothing is listed here, so it says why not.
        from listen_to_me.settings_ui import _INSTALL_DISABLED_TIP

        assert not window.update_button.isEnabled()
        assert window.update_button.toolTip() == _INSTALL_DISABLED_TIP
        assert not window._update_busy
        assert "Could not apply update" in window.update_status.text()
        assert window.update_status.property("role") == "error"  # not a muted note
        # …and the outcome is voiced on Check now, where the focus lands once
        # the button is enabled again; Cancel download is gone, so it says
        # nothing (BACKLOG #72 — the status line is never read out).
        assert window.update_check_button.accessibleDescription() == "Could not apply update: boom"
        assert not window.update_cancel_button.accessibleDescription()
        # While a download runs Cancel download carries it too — the
        # "Cancelling download…" feedback included — and a cancel that lands
        # puts the outcome back on Check now alone.
        window.update_cancel_button.setVisible(True)
        window._update_busy = True
        window._update_cancel_event = None
        window._cancel_update_download()
        assert window.update_cancel_button.accessibleDescription() == "Cancelling download…"
        assert window.update_check_button.accessibleDescription() == "Cancelling download…"
        window._on_update_download_cancelled()
        cancelled = "Download cancelled — nothing was installed."
        assert window.update_check_button.accessibleDescription() == cancelled
        assert not window.update_cancel_button.accessibleDescription()
        # A cancel is no failure: the error style of the failed swap is gone.
        assert window.update_status.property("role") == "hint", "an error style outlived it"
        assert not window._update_busy

        # Assistant connection test. It is the only subsystem whose
        # misconfiguration used to surface after the fact — on a worker thread,
        # attached to a dictation already spoken — so the button must (a) not
        # resize mid-click, (b) refuse a statically broken config instantly
        # without touching the network, and (c) report BOTH outcomes and hand
        # the button back either way. Driven through the slots, never through
        # the worker: a check may not make a request or wait on a thread.
        from listen_to_me.settings_ui import (
            _A_TEST_IDLE,
            _A_TEST_LABEL,
            _A_TESTING_LABEL,
        )

        idle_width = _laid_out_width(window.a_test_button)
        window.a_test_button.setText(_A_TESTING_LABEL)
        assert _laid_out_width(window.a_test_button) == idle_width, (
            "the assistant test button resizes when it switches to the busy label"
        )
        window.a_test_button.setText(_A_TEST_LABEL)

        # The values a test uses are the ones on screen, saved or not — and the
        # enabled checkbox must not gate it: verifying an endpoint BEFORE
        # switching the assistant on is the point of the button.
        window.chk_a_enabled.setChecked(False)
        window.a_url_edit.setText("http://localhost:11434/v1")
        window.a_model_edit.setText("llama3.2")
        values = window._assistant_values()
        assert values["enabled"] and values["model"] == "llama3.2", values
        assert values["base_url"] == "http://localhost:11434/v1", values

        # assistant.timeout was the one DEFAULTS key with no field on any page,
        # so the only way to change it was hand-editing config.json — while it
        # decides how long every dictation is held back by a hung endpoint. It
        # must reach _collect() (Save writes it) and the connection test alike,
        # or the field would silently do nothing.
        window.a_timeout_spin.setValue(45)
        assert window._collect()["assistant"]["timeout"] == 45
        assert window._assistant_values()["timeout"] == 45
        window.a_timeout_spin.setValue(
            SettingsWindow._to_int(stub.cfg["assistant"].get("timeout"), 120)
        )

        # The test follows the profile picked beside the button. It used to
        # build the microphone shape by hand, so the system-audio model
        # override — the one value the two profiles do not share — was never in
        # the request: a green tick for a model the meeting path would not use.
        # Resolved through assistant.profile, so an empty override still means
        # "the shared model" here exactly as it does for a real recording.
        from listen_to_me.choices import SOURCE_MIC, SOURCE_SYSTEM

        window.a_sys_model_edit.setText("qwen2.5:14b")
        assert window._assistant_values(SOURCE_MIC)["model"] == "llama3.2"
        assert window._assistant_values(SOURCE_SYSTEM)["model"] == "qwen2.5:14b"
        window.a_sys_model_edit.setText("")
        assert window._assistant_values(SOURCE_SYSTEM)["model"] == "llama3.2"
        assert [
            window.a_test_source_combo.itemData(row)
            for row in range(window.a_test_source_combo.count())
        ] == [SOURCE_MIC, SOURCE_SYSTEM]

        # A URL without a scheme is answerable without any request: it must be
        # refused on the spot, not by starting a thread that fails later. The
        # message names the profile it refused, for the same reason Save does.
        window.a_url_edit.setText("localhost:11434/v1")
        window._test_assistant()
        assert not window._assistant_busy, "a statically invalid config started a request"
        assert window.a_test_button.isEnabled()
        assert "Cannot test" in window.a_test_status.text(), window.a_test_status.text()
        assert window.a_test_status.property("role") == "error"  # not a muted note
        assert "Microphone dictation" in window.a_test_status.text(), window.a_test_status.text()

        # Both outcomes: the reply is shown (an endpoint can answer and still
        # return something unusable — that is what would be inserted), the
        # error is shown verbatim, and the button comes back in either case.
        window.a_url_edit.setText("http://localhost:11434/v1")
        for drive, expected in (
            (
                lambda: window._on_assistant_tested(
                    window._assistant_gen, "This is a test of the assistant."
                ),
                "test of the assistant",
            ),
            (
                lambda: window._on_assistant_test_failed(
                    window._assistant_gen, "Connection refused"
                ),
                "Connection refused",
            ),
        ):
            window._assistant_busy = True
            window.a_test_button.setEnabled(False)
            window.a_test_button.setText(_A_TESTING_LABEL)
            window.a_test_cancel_button.setEnabled(True)
            window.a_test_source_combo.setEnabled(False)
            drive()
            assert not window._assistant_busy
            assert window.a_test_button.isEnabled()
            assert window.a_test_button.text() == _A_TEST_LABEL
            assert not window.a_test_cancel_button.isEnabled()
            # The profile picker is frozen with the button and comes back with
            # it — a combo left disabled after a finished test is a dead
            # control, and one left live during a test invites reading the
            # answer as the other profile's.
            assert window.a_test_source_combo.isEnabled()
            assert expected in window.a_test_status.text(), window.a_test_status.text()

        # Cancel detaches the waiting worker rather than aborting it: the
        # request is blocked in a single HTTP call with a timeout of up to
        # 600 s behind it, so the answer still arrives — against a generation
        # that has moved on. It must not overwrite what the user is now
        # reading, and the button must come back either way. Without the
        # generation guard the stale reply would land in the status line
        # minutes after the test was called off.
        window._assistant_busy = True
        window.a_test_button.setEnabled(False)
        window.a_test_button.setText(_A_TESTING_LABEL)
        window.a_test_cancel_button.setEnabled(True)
        stale = window._assistant_gen
        # Cancel gives the keyboard focus back to Test connection instead of
        # letting Qt move it on to an unrelated control as Cancel disables.
        window.show()
        window._show_page("Assistant")
        window.a_test_cancel_button.setFocus()
        window._cancel_assistant_test()
        assert window.focusWidget() is window.a_test_button, window.focusWidget()
        window.hide()
        assert not window._assistant_busy
        assert window.a_test_button.isEnabled()
        assert not window.a_test_cancel_button.isEnabled()
        assert "cancelled" in window.a_test_status.text().lower(), window.a_test_status.text()
        assert window.a_test_status.property("role") == "hint", "an error style outlived it"
        # Voiced on the button the focus went back to; Cancel is idle again.
        assert window.a_test_button.accessibleDescription() == window.a_test_status.text()
        assert not window.a_test_cancel_button.accessibleDescription()
        window._on_assistant_tested(stale, "a late answer nobody is waiting for")
        assert "late answer" not in window.a_test_status.text(), window.a_test_status.text()
        window._on_assistant_test_failed(stale, "a late failure nobody is waiting for")
        assert "late failure" not in window.a_test_status.text(), window.a_test_status.text()

        # Cancel with nothing running is a no-op, not a status line claiming a
        # test was called off (the window-close path calls it unconditionally).
        window.a_test_status.setText(_A_TEST_IDLE)
        window._cancel_assistant_test()
        assert window.a_test_status.text() == _A_TEST_IDLE, window.a_test_status.text()

        # "Reset to default…" asks before discarding an edited system prompt.
        # It is free text with no second copy anywhere, setPlainText drops the
        # undo history with it, and the button sits directly above the box it
        # overwrites. An unedited prompt has nothing to lose and resets at once
        # — which is what keeps the flash-only behaviour it was built for.
        from listen_to_me import settings_ui as _settings_module
        from listen_to_me.config import DEFAULT_ASSISTANT_PROMPT as _DEFAULT_PROMPT
        from listen_to_me.settings_ui import _A_PROMPT_RESET_LABEL
        from PySide6.QtWidgets import QMessageBox as _RealPromptBox

        assert _A_PROMPT_RESET_LABEL.endswith("…"), (
            "the label must promise the confirmation it now performs"
        )

        class _FakePromptBox:
            StandardButton = _RealPromptBox.StandardButton
            answer = _RealPromptBox.StandardButton.No
            asked = 0

            @classmethod
            def question(cls, *_args, **_kwargs):
                cls.asked += 1
                return cls.answer

        real_prompt_box = _settings_module.QMessageBox
        _settings_module.QMessageBox = _FakePromptBox
        prompt_before = window.a_prompt_edit.toPlainText()
        try:
            window.a_prompt_edit.setPlainText("Only ever answer in rhyming couplets.")
            window._reset_prompt()  # declined
            assert _FakePromptBox.asked == 1
            assert "rhyming" in window.a_prompt_edit.toPlainText(), (
                "a declined reset threw the edited prompt away anyway"
            )
            _FakePromptBox.answer = _RealPromptBox.StandardButton.Yes
            window._reset_prompt()  # confirmed
            assert _FakePromptBox.asked == 2
            assert window.a_prompt_edit.toPlainText() == _DEFAULT_PROMPT
            # Already the default: no question, still resets and flashes.
            window._reset_prompt()
            assert _FakePromptBox.asked == 2, "asked about a reset with nothing to lose"
            assert window.a_prompt_edit.toPlainText() == _DEFAULT_PROMPT
        finally:
            # Hand the page back as it was found: a later check compares
            # _collect() against the saved snapshot, and a prompt left
            # rewritten here would surface there as an unrelated failure.
            window.a_prompt_edit.setPlainText(prompt_before)
            _settings_module.QMessageBox = real_prompt_box

        # "Reset position" for the floating icon. It exists because dragging is
        # unconstrained and a saved position survives as long as its centre is
        # on some screen, so a stranded icon had no way back but config.json.
        # It must post the action (App owns the overlay) and must be greyed out
        # WITH a reason while the icon is off — there is nothing to move then.
        assert window.overlay_reset_button.isEnabled()  # default config: icon on
        posts_before = len(stub.posts)
        window.overlay_reset_button.click()
        assert stub.posts[posts_before:] == [("reset_overlay_position",)], stub.posts
        stub.cfg.data["overlay"]["enabled"] = False
        window._refresh_overlay_reset_button()
        assert not window.overlay_reset_button.isEnabled()
        assert "switched off" in window.overlay_reset_button.toolTip()
        stub.cfg.data["overlay"]["enabled"] = True
        window._refresh_overlay_reset_button()
        assert window.overlay_reset_button.isEnabled()
        assert "bottom right" in window.overlay_reset_button.toolTip()

        window._show_page("History")  # force History render (lazy on first view)
        assert window.stack.currentIndex() == window._history_index
        window._refresh_history()

        # Replaced transcript rows must be DETACHED, not just taken out of the
        # layout: deleteLater only frees them once the event loop runs, and a
        # still-parented row keeps painting as a ghost behind the rebuilt list
        # (a finished dictation re-renders this page live).
        rows = [
            window._history_layout.itemAt(i).widget()
            for i in range(window._history_layout.count())
            if window._history_layout.itemAt(i).widget() is not None
        ]
        assert rows, "expected at least one rendered transcript row"
        window._refresh_history()

        def _detached(widget) -> bool:
            try:
                return widget.parent() is None
            except RuntimeError:
                return True  # already deleted — it cannot paint either

        assert all(_detached(row) for row in rows)

        # History search: it must narrow the list, report how much of the
        # history matched, and a no-match search must not read like an empty
        # history (the transcripts are still there, just hidden).
        def _history_text() -> str:
            return " ".join(
                label.text() for label in window._history_inner.findChildren(QLabel)
            )

        window.history_filter_edit.setText("corrupt")
        window._refresh_history()  # the debounce timer would need the event loop
        assert "corrupt timestamp" in _history_text()
        assert "A stored transcript" not in _history_text()
        assert "1 of 2" in window.history_count_label.text()
        # Voiced on the field the user is typing in, not only on the label.
        assert window.history_filter_edit.accessibleDescription() == (
            window.history_count_label.text()
        )
        window.history_filter_edit.setText("nothing-matches-this")
        window._refresh_history()
        # "matches", not "contains": a term can now match the row's date as
        # well as its text, so the empty state must not promise otherwise.
        assert "No transcript matches" in _history_text()
        assert window.history_clear_button.isEnabled()  # entries exist, only hidden
        # "Clear history…" names how many transcripts it deletes — all of
        # them, read from the store, not the zero rows this search leaves on
        # screen — and says the search does not narrow it. Declined here, so
        # the two entries the rest of this check reads stay where they are.
        from listen_to_me import settings_ui as _clear_module
        from PySide6.QtWidgets import QMessageBox as _RealClearBox

        class _FakeClearBox:
            StandardButton = _RealClearBox.StandardButton
            asked: list[str] = []

            @classmethod
            def question(cls, _parent, _title, text, *_args, **_kwargs):
                cls.asked.append(text)
                return _RealClearBox.StandardButton.No

            @staticmethod
            def warning(*_args, **_kwargs):
                raise AssertionError("a declined clear reported a failure")

        real_clear_box = _clear_module.QMessageBox
        _clear_module.QMessageBox = _FakeClearBox
        try:
            window._clear_history()
        finally:
            _clear_module.QMessageBox = real_clear_box
        assert len(_FakeClearBox.asked) == 1, _FakeClearBox.asked
        assert "all 2 stored transcripts" in _FakeClearBox.asked[0], _FakeClearBox.asked[0]
        assert "not just the ones listed" in _FakeClearBox.asked[0], _FakeClearBox.asked[0]
        assert len(window.app.history.entries()) == 2, "a declined clear deleted something"
        # "Export…" writes what is listed and "Copy all" copies it, so a
        # filtered-to-empty list has nothing to hand out — an enabled Export
        # would produce an empty file, an enabled Copy all a silent no-op.
        assert not window.history_export_button.isEnabled()
        assert not window.history_copy_all_button.isEnabled()
        window.history_filter_edit.clear()
        window._refresh_history()
        assert "2 transcripts" in window.history_count_label.text()
        assert "A stored transcript" in _history_text()
        assert window.history_export_button.isEnabled()
        assert window.history_copy_all_button.isEnabled()
        assert len(window._history_export_entries) == 2

        # "Export…" opens its save dialog in a real folder — Documents (or
        # home), then wherever the previous export of this run went — never at
        # a bare file name, which Qt resolves against the working directory
        # (the Windows system folder for an app started by its autostart entry).
        from listen_to_me import settings_ui as _export_module

        class _FakeSaveDialog:
            starts: list[str] = []
            answer = ("", "")

            @classmethod
            def getSaveFileName(cls, _parent, _caption, start, *_args, **_kwargs):
                cls.starts.append(start)
                return cls.answer

        real_dialog = _export_module.QFileDialog
        real_last_dir = _export_module._last_export_dir
        _export_module.QFileDialog = _FakeSaveDialog
        _export_module._last_export_dir = None
        try:
            window._export_history()  # cancelled: nothing written, nothing remembered
            first = Path(_FakeSaveDialog.starts[-1])
            assert first.is_absolute(), f"the dialog got a bare file name: {first}"
            assert first.name.startswith("listen-to-me-transcripts-"), first
            assert _export_module._last_export_dir is None, "a cancelled export moved the folder"
            export_dir = Path(tmp) / "exports"
            export_dir.mkdir()
            assert window.history_export_status.isHidden(), "an export line before any export"
            _FakeSaveDialog.answer = (str(export_dir / "notes.txt"), "")
            window._export_history()
            assert "A stored transcript" in (export_dir / "notes.txt").read_text(encoding="utf-8")
            # …and the page says where it went, not only "Exported ✓" for a second.
            assert not window.history_export_status.isHidden(), "a successful export names nothing"
            status = window.history_export_status.text()
            assert status.startswith("Exported 2 transcripts to "), status
            assert str(export_dir / "notes.txt") in status, status
            window._export_history()  # the next one starts where that one went
            assert Path(_FakeSaveDialog.starts[-1]).parent == export_dir, _FakeSaveDialog.starts

            # A failed export drops that line: it describes an earlier file,
            # and under the failure warning it would read as this one's result.
            class _FakeExportBox:
                warned: list[str] = []

                @classmethod
                def warning(cls, _parent, _title, text, *_args, **_kwargs):
                    cls.warned.append(text)

            real_export_box = _export_module.QMessageBox
            _export_module.QMessageBox = _FakeExportBox
            try:
                _FakeSaveDialog.answer = (str(export_dir / "missing" / "notes.txt"), "")
                window._export_history()
            finally:
                _export_module.QMessageBox = real_export_box
            assert len(_FakeExportBox.warned) == 1, _FakeExportBox.warned
            assert window.history_export_status.isHidden(), "a failed export kept the old line"
        finally:
            _export_module.QFileDialog = real_dialog
            _export_module._last_export_dir = real_last_dir

        # A long transcript is collapsed to a preview with a "Show more"
        # toggle, and everything that hands the transcript out keeps handing
        # out all of it. One fifteen-minute meeting rendered in full is many
        # screens of scrolling before yesterday's dictation is even reachable.
        from PySide6.QtWidgets import QPushButton

        from listen_to_me import settings_ui as _history_module
        from listen_to_me.history import preview_text

        # .strip(): the store strips what it is handed, so this is the text
        # the page will actually render and export.
        meeting = ("The meeting went on. " * 120).strip()
        stub.history.add(meeting)
        window._refresh_history()
        collapsed, _cut = preview_text(meeting)
        assert collapsed in _history_text(), "the long transcript was not collapsed"
        assert meeting not in _history_text(), "the long transcript was rendered in full"

        buttons = [
            button
            for button in window._history_inner.findChildren(QPushButton)
            if button.text() == _history_module._HISTORY_MORE_LABEL
        ]
        assert len(buttons) == 1, [b.text() for b in buttons]
        buttons[0].click()
        assert meeting in _history_text(), "Show more did not expand the row"
        assert buttons[0].text() == _history_module._HISTORY_LESS_LABEL
        buttons[0].click()  # …and back, on the same button
        assert meeting not in _history_text()
        assert buttons[0].text() == _history_module._HISTORY_MORE_LABEL

        # A Home row cut at _RECENT_CHARS carries the rest in its tooltip —
        # the meeting is the newest entry, so it is on the page — while a row
        # that already shows everything gets no tooltip at all.
        window.home._refresh_recent()
        recent_labels = [
            label
            for label in window.home._recent_frame.findChildren(QLabel)
            if label.text().startswith(("The meeting went on.", "A stored transcript"))
        ]
        meeting_tips = [
            label.toolTip()
            for label in recent_labels
            if label.text().startswith("The meeting went on.")
        ]
        assert len(meeting_tips) == 1, meeting_tips
        assert meeting_tips[0].count("The meeting went on.") > 20, (
            "the tooltip shows no more than the row"
        )
        assert meeting_tips[0].removesuffix("</p>").endswith("…"), (
            "a capped tooltip does not say it was cut"
        )
        short_tips = [
            label.toolTip()
            for label in recent_labels
            if label.text().startswith("A stored transcript")
        ]
        assert short_tips and not any(short_tips), short_tips
        # The same rest reaches a screen reader, which announces the label's
        # text (the cut row) and never a tooltip: plain text, the tooltip's
        # caps, and nothing on a row that already shows everything.
        meeting_desc = [
            label.accessibleDescription()
            for label in recent_labels
            if label.text().startswith("The meeting went on.")
        ]
        assert meeting_desc[0].count("The meeting went on.") > 20, meeting_desc
        assert meeting_desc[0].endswith("…"), "a capped description does not say it was cut"
        assert "<" not in meeting_desc[0], "the description carries markup"
        assert not any(
            label.accessibleDescription()
            for label in recent_labels
            if label.text().startswith("A stored transcript")
        )
        from listen_to_me.home_page import recent_tooltip

        assert recent_tooltip("Short.", "Short.") == ""
        assert recent_tooltip("", "") == ""
        # The dictated line breaks survive, and the transcript is never markup.
        tip = recent_tooltip("<b>one</b>\ntwo & three", "<b>one</b> two & three")
        assert "&lt;b&gt;one&lt;/b&gt;\ntwo &amp; three" in tip, tip
        assert "pre-wrap" in tip, tip

        # Collapsing is a rendering decision only: the search still matches
        # words the row does not show, and Export/Copy all still carry the
        # whole transcript.
        window.history_filter_edit.setText("meeting went")
        window._refresh_history()
        assert len(window._history_export_entries) == 1
        assert window._history_export_entries[0]["text"] == meeting
        window.history_filter_edit.clear()
        window._refresh_history()

        # A short transcript keeps its full text and offers no toggle at all —
        # "Show more" under a complete transcript promises text that is not
        # there.
        stub.history.remove(meeting)
        window._refresh_history()
        assert not [
            button
            for button in window._history_inner.findChildren(QPushButton)
            if button.text()
            in (_history_module._HISTORY_MORE_LABEL, _history_module._HISTORY_LESS_LABEL)
        ]

        # Ctrl+F reaches the search field from anywhere on this page — the key
        # everyone presses to find something, and the one the Help page's own
        # find field already assumes this page owns. Scoped to the page, so the
        # two searches never compete for it, and it selects what is already in
        # the field so pressing it twice replaces the term instead of appending.
        from PySide6.QtCore import Qt as _QtFind
        from PySide6.QtGui import QKeySequence, QShortcut

        history_page = window.stack.widget(window._history_index)
        find_shortcuts = [
            shortcut
            for shortcut in history_page.findChildren(QShortcut)
            if shortcut.key() == QKeySequence(QKeySequence.StandardKey.Find)
        ]
        assert len(find_shortcuts) == 1, find_shortcuts
        assert (
            find_shortcuts[0].context()
            == _QtFind.ShortcutContext.WidgetWithChildrenShortcut
        )
        window.history_filter_edit.setText("corrupt")
        window._focus_history_filter()
        assert window.history_filter_edit.selectedText() == "corrupt"
        # Esc clears the search instead of reaching reject() and closing the
        # main window with the page and the term in it. _force_close: a missing
        # guard must fail here through the rejected signal, never hang in the
        # unsaved-changes prompt.
        history_rejected: list[bool] = []
        window.rejected.connect(lambda: history_rejected.append(True))
        window._force_close = True
        try:
            assert _press_escape(window.history_filter_edit)
            assert window.history_filter_edit.text() == ""
            assert not history_rejected, "Esc with a search term closed the window"
        finally:
            window._force_close = False
        window._refresh_history()

        # F5 presses Refresh from anywhere on the page — the list does not
        # follow the file while the window is open. Page-scoped like Ctrl+F,
        # named on the button, and it reloads through the button's own path,
        # so the key confirms itself the same way a click does.
        refresh_shortcuts = [
            shortcut
            for shortcut in history_page.findChildren(QShortcut)
            if shortcut.key() == QKeySequence(QKeySequence.StandardKey.Refresh)
        ]
        assert refresh_shortcuts == [window.history_refresh_shortcut], refresh_shortcuts
        assert (
            refresh_shortcuts[0].context()
            == _QtFind.ShortcutContext.WidgetWithChildrenShortcut
        )
        refresh_keys = refresh_shortcuts[0].key().toString(
            QKeySequence.SequenceFormat.NativeText
        )
        assert refresh_keys, "StandardKey.Refresh resolved to no key"
        assert refresh_keys in window._history_refresh_button.toolTip(), (
            window._history_refresh_button.toolTip()
        )
        def _history_row_text() -> str:
            return " ".join(
                label.text() for label in window._history_inner.findChildren(QLabel)
            )

        stub.history.add("Dictated while the window was open")
        assert "Dictated while the window was open" not in _history_row_text()
        refresh_shortcuts[0].activated.emit()
        assert window._history_refresh_button.text() == "Reloaded ✓"
        assert "Dictated while the window was open" in _history_row_text()
        stub.history.remove("Dictated while the window was open")

        # "Clear history" on an empty history did nothing at all when clicked —
        # a greyed-out button says so instead.
        class _NoHistory:
            @staticmethod
            def entries():
                return []

        stored_history = stub.history
        stub.history = _NoHistory()
        try:
            window._refresh_history()
            assert not window.history_clear_button.isEnabled()
            assert not window.history_export_button.isEnabled()
            assert not window.history_copy_all_button.isEnabled()
            assert "No transcripts yet" in _history_text()

            # The Home page renders the same store, and used to promise "your
            # dictations will show up here" whatever the reason it was empty —
            # including the one where nothing will ever be stored again.
            def _home_recent_text() -> str:
                return " ".join(
                    label.text()
                    for label in window.home._recent_frame.findChildren(QLabel)
                )

            window.home._refresh_recent()
            assert "No transcripts yet" in _home_recent_text()
            stub.cfg["history_enabled"] = False
            try:
                window.home._refresh_recent()
                assert "History is off" in _home_recent_text()
            finally:
                stub.cfg["history_enabled"] = True
            # A store that could not be read must not read as an empty one.
            assert "Could not read" in window.home._empty_recent_text(True)
        finally:
            stub.history = stored_history
            window._refresh_history()
            window.home._refresh_recent()
        assert window.history_clear_button.isEnabled()

        # The Parakeet backend ignores the Whisper preset, the spoken language
        # and the initial prompt — those inputs must read as inactive instead of
        # silently doing nothing. (Values are kept, so the dialog stays clean.)
        window.backend_combo.setCurrentIndex(2)  # Parakeet
        assert not window.model_combo.isEnabled()
        assert not window.language_combo.isEnabled()
        assert not window.initial_prompt_edit.isEnabled()
        assert not window.chk_live_typing.isEnabled()
        # …and the card says WHY, or the greyed-out fields just look broken.
        assert "Parakeet" in window._speech_hint.text()
        # Same for the live-typing box on the General page, which used to
        # explain itself in the tooltip only.
        assert not window._live_typing_hint.isHidden()
        assert "Parakeet" in window._live_typing_hint.text(), window._live_typing_hint.text()
        window.backend_combo.setCurrentIndex(0)  # back to faster-whisper
        assert window.language_combo.isEnabled() and window.initial_prompt_edit.isEnabled()
        assert window.model_combo.isEnabled() and window.chk_live_typing.isEnabled()
        assert "Parakeet" not in window._speech_hint.text()
        assert window._live_typing_hint.isHidden()

        # The Text replacements field reports what its rules actually do, live
        # while they are typed. An untouched field stays silent, a working rule
        # is counted, and a mistyped one is named instead of being dropped into
        # the log file only — which is the whole point of the line.
        window.replacements_edit.setPlainText("")
        assert window.replacements_status.isHidden()
        window.replacements_edit.setPlainText("posgres => PostgreSQL")
        assert not window.replacements_status.isHidden()
        assert window.replacements_status.text() == "1 rule active."
        window.replacements_edit.setPlainText("posgres => PostgreSQL\ncuber netes -> Kubernetes")
        status = window.replacements_status.text()
        assert "1 rule active" in status and "line 2 has no “=>”" in status, status
        # Announced with the field, not only as a label beside it.
        assert window.replacements_edit.accessibleDescription() == status
        window.replacements_edit.setPlainText("")

        # The Try field runs those rules — as typed, before Save — over a
        # sentence, and follows both fields: a changed rule changes the answer
        # as much as a changed sentence does. Empty says nothing.
        assert window.replacements_try_result.isHidden()
        window.replacements_edit.setPlainText("posgres => PostgreSQL")
        window.replacements_try_edit.setText("we use posgres at work")
        assert not window.replacements_try_result.isHidden()
        assert window.replacements_try_result.text() == "Result: we use PostgreSQL at work"
        assert (
            window.replacements_try_edit.accessibleDescription()
            == window.replacements_try_result.text()
        )
        # The user's own sentence is shown as text, never rendered as markup.
        assert window.replacements_try_result.textFormat() == Qt.TextFormat.PlainText
        window.replacements_edit.setPlainText("")
        assert window.replacements_try_result.text().startswith("No rule is active yet")
        window.replacements_try_edit.setText("")
        assert window.replacements_try_result.isHidden()

        # Live typing + hold mode + a modifier chord (or a bare character key):
        # App skips live typing for such a take with nothing but a log line.
        # The General page says so under the box while the combination is
        # entered, and Save refuses it the way it refuses an invalid hotkey.
        # The real parser imports pynput, which the light run must not (no X
        # display on the CI runner), so Hotkeys is stood in for with the
        # verdicts _hotkey_default_valid checks against the real one.
        from listen_to_me import settings_ui as _settings_module

        class _FakeHotkeys:
            flags = {
                "<ctrl>+<alt>+<space>": (True, True),
                "<f9>": (False, False),
                "a": (False, True),
            }

            @classmethod
            def validate(cls, combo):
                return combo in cls.flags

            @classmethod
            def combo_flags(cls, combo):
                return cls.flags.get(combo, (True, True))

            @staticmethod
            def equal(combo_a, combo_b):
                return combo_a == combo_b

        class _FakeCriticalBox:
            StandardButton = _settings_module.QMessageBox.StandardButton
            shown: list = []

            @classmethod
            def critical(cls, *args, **_kwargs):
                cls.shown.append(args[-1])

        real_hotkeys, real_box = _settings_module.Hotkeys, _settings_module.QMessageBox
        _settings_module.Hotkeys, _settings_module.QMessageBox = _FakeHotkeys, _FakeCriticalBox
        saved_hotkey = window.hotkey_edit.text()
        try:
            problem = window._live_typing_problem
            assert problem("<ctrl>+<alt>+<space>", "toggle") is None
            assert problem("<ctrl>+<alt>+<space>", "hold") is not None
            assert problem("<f9>", "hold") is None
            assert problem("a", "toggle") is not None
            assert problem("not a hotkey", "hold") is None  # the hotkey check owns that error
            window.chk_live_typing.setChecked(True)
            window.rb_hold.setChecked(True)
            assert not window._live_typing_hint.isHidden()
            assert "modifier" in window._live_typing_hint.text(), window._live_typing_hint.text()
            values = window._collect()
            assert values["live_typing"] and values["hotkey_mode"] == "hold"
            assert window._validate(values) is False
            assert _FakeCriticalBox.shown and "modifier" in _FakeCriticalBox.shown[0]
            window.hotkey_edit.setText("<f9>")  # modifier-free: allowed again
            assert window._live_typing_hint.isHidden()
            assert window._validate(window._collect()) is True
            window.hotkey_edit.setText(saved_hotkey)
            window.rb_toggle.setChecked(True)
            window.chk_live_typing.setChecked(False)
        finally:
            _settings_module.Hotkeys, _settings_module.QMessageBox = real_hotkeys, real_box
            window.hotkey_edit.setText(saved_hotkey)
            window.rb_toggle.setChecked(True)
            window.chk_live_typing.setChecked(False)
        assert window._live_typing_hint.isHidden()

        # A live OS light/dark switch repaints the code-drawn icons (the palette
        # and QSS are theme.py's job): they used to keep the colours they were
        # built with until the window was reopened.
        quick_button, _quick_glyph = window.home._glyph_buttons[0]
        themed = quick_button.icon().pixmap(20, 20).toImage()
        window.home.restyle_icons("#ff0000", "#00ff00")
        assert quick_button.icon().pixmap(20, 20).toImage() != themed
        window._on_color_scheme_changed()
        assert not quick_button.icon().isNull()
        assert not window.nav.item(window._nav_row["Engine"]).icon().isNull()
        assert window._help_browser.toPlainText().strip()

        # This is the app's main window, not a preferences dialog: a plain
        # QDialog offers only a close button, so it could neither be minimized
        # to the taskbar nor maximized.
        from PySide6.QtCore import Qt as _Qt

        assert window.windowFlags() & _Qt.WindowType.WindowMinimizeButtonHint
        assert window.windowFlags() & _Qt.WindowType.WindowMaximizeButtonHint

        # "Always keep it on the clipboard" and "restore the previous clipboard
        # content" contradict each other, and the injector resolves it in favour
        # of the first. A checkbox nothing acts on must not stay tickable: it
        # greys out and the hint says why.
        from listen_to_me.choices import clipboard_copy_label

        saved_clipboard = window._selected_clipboard_mode()
        window.clipboard_combo.setCurrentText(clipboard_copy_label("always"))
        assert not window.chk_restore.isEnabled()
        assert "Always" in window._clipboard_hint.text()
        window.clipboard_combo.setCurrentText(clipboard_copy_label("on_failure"))
        assert window.chk_restore.isEnabled() and not window._clipboard_hint.text()
        assert window._collect()["clipboard_copy"] == "on_failure"
        window.clipboard_combo.setCurrentText(clipboard_copy_label(saved_clipboard))

        # Unsaved-changes tracking: untouched dialog is clean, a toggled
        # checkbox makes it dirty, toggling back makes it clean again.
        assert window._collect() == window._saved_snapshot
        window.chk_beep.setChecked(not window.chk_beep.isChecked())
        assert window._collect() != window._saved_snapshot
        window.chk_beep.setChecked(not window.chk_beep.isChecked())
        assert window._collect() == window._saved_snapshot

        # The start/stop cue row (#469): every style from sounds.CHOICES, the
        # sound and volume round-trip through _collect, the row follows the
        # checkbox (and the platform), and the classic beep — fixed volume in
        # winsound.Beep — greys the slider out.
        from listen_to_me import sounds

        combo, slider = window.beep_sound_combo, window.beep_volume_slider
        assert [combo.itemData(i) for i in range(combo.count())] == [
            key for key, _ in sounds.CHOICES
        ]
        saved_sound, saved_volume = combo.currentIndex(), slider.value()
        on_windows = sys.platform == "win32"
        window.chk_beep.setChecked(True)
        assert combo.isEnabled() is on_windows and window.beep_play_button.isEnabled() is on_windows
        other = next(
            key for key, _ in sounds.CHOICES if key not in (sounds.CLASSIC, combo.currentData())
        )
        combo.setCurrentIndex(combo.findData(other))
        slider.setValue(17 if slider.value() != 17 else 18)
        collected = window._collect()
        assert collected["beep_sound"] == other and collected["beep_volume"] == slider.value()
        assert window.beep_volume_value.text() == f"{slider.value()} %"
        assert slider.isEnabled() is on_windows
        combo.setCurrentIndex(combo.findData(sounds.CLASSIC))
        assert window._collect()["beep_sound"] == sounds.CLASSIC
        assert not slider.isEnabled() and "fixed volume" in slider.toolTip()
        window.chk_beep.setChecked(False)
        assert not combo.isEnabled() and not window.beep_play_button.isEnabled()
        played: list[tuple] = []
        real_play = sounds.play
        sounds.play = lambda *args: played.append(args)  # no audio in a self-test
        try:
            window._preview_beep()
        finally:
            sounds.play = real_play
        assert played == [(sounds.CLASSIC, "start", slider.value())], played
        combo.setCurrentIndex(saved_sound)
        slider.setValue(saved_volume)
        window.chk_beep.setChecked(window._saved_snapshot["beep"])
        assert window._collect() == window._saved_snapshot

        # Read-only dropdowns: free text typed into the (formerly editable)
        # model combo was saved verbatim as the model id and failed only at
        # model load. Custom ids go through the "Custom model id…" sentinel,
        # whose dialog opens on user activation only — selected
        # programmatically it must resolve to the saved model, never to the
        # sentinel text.
        from listen_to_me.choices import CUSTOM_MODEL_LABEL, model_label

        assert not window.model_combo.isEditable()
        sentinel = window.model_combo.count() - 1
        assert window.model_combo.itemText(sentinel) == CUSTOM_MODEL_LABEL
        saved_model = window._selected_model()
        window.model_combo.setCurrentIndex(sentinel)
        assert window._selected_model() == saved_model
        window.model_combo.setCurrentText(model_label(saved_model))
        assert window._collect() == window._saved_snapshot

        # The OpenVINO backend has no pre-converted model for a few presets.
        # Selecting it must re-list the dropdown and swap an incompatible model
        # for the closest one that works, rather than accept a combination that
        # every screen shows as fine and the first transcription then refuses —
        # after the user has already spoken (#112). Leaving the backend puts the
        # original pick back, and the custom-model row is still recognised by
        # label now that the list length depends on the backend.
        from listen_to_me.choices import GERMAN_TURBO_CT2, model_from_label

        window._fill_model_combo("faster-whisper", GERMAN_TURBO_CT2)
        window._model_index = window.model_combo.currentIndex()
        window.backend_combo.setCurrentIndex(1)  # OpenVINO
        assert window._selected_model() == "large-v3-turbo"
        assert window.model_combo.findText(model_label(GERMAN_TURBO_CT2)) < 0
        assert GERMAN_TURBO_CT2 in window._speech_hint.text()
        last = window.model_combo.count() - 1
        assert window.model_combo.itemText(last) == CUSTOM_MODEL_LABEL
        assert not window._is_custom_entry(window.model_combo.itemText(last - 1))
        assert window._is_custom_entry("Someone/private-ct2-model")

        # …and the "Custom model id…" dialog must not smuggle a filtered-out
        # preset back in through the side door: typing one while OpenVINO is
        # selected is refused with a message, and the previous model stays.
        from listen_to_me import settings_ui as _settings_module

        warned: list = []

        class _FakeInput:
            @staticmethod
            def getText(*_args, **_kwargs):
                return ("distil-small.en", True)

        class _FakeBox:
            @staticmethod
            def warning(*args, **_kwargs):
                warned.append(args[-1])

        real_input = _settings_module.QInputDialog
        real_box = _settings_module.QMessageBox
        _settings_module.QInputDialog, _settings_module.QMessageBox = _FakeInput, _FakeBox
        try:
            before = window._selected_model()
            sentinel_row = window.model_combo.count() - 1
            window.model_combo.setCurrentIndex(sentinel_row)
            window._on_model_activated(sentinel_row)
        finally:
            _settings_module.QInputDialog = real_input
            _settings_module.QMessageBox = real_box
        assert warned and "distil-small.en" in warned[0]
        assert window._selected_model() == before
        assert window.model_combo.currentIndex() == window._model_index

        window.backend_combo.setCurrentIndex(0)  # back to faster-whisper
        assert model_from_label(window.model_combo.currentText()) == GERMAN_TURBO_CT2
        # A pick by hand — even re-picking the swapped-in model — cancels the
        # restore, so the hint must stop promising it.
        window.backend_combo.setCurrentIndex(1)  # OpenVINO again: swapped
        assert "comes back" in window._speech_hint.text(), window._speech_hint.text()
        window._on_model_activated(window.model_combo.currentIndex())
        assert "comes back" not in window._speech_hint.text(), window._speech_hint.text()
        window.backend_combo.setCurrentIndex(0)
        assert window._selected_model() == "large-v3-turbo"
        window._fill_model_combo("faster-whisper", saved_model)
        window._model_index = window.model_combo.currentIndex()
        assert window._collect() == window._saved_snapshot

        # Wheel guard: a wheel tick over an unfocused combo/spin box must not
        # change its value (it would scroll the page instead), and the wheel
        # alone can never give the widget focus (StrongFocus, not WheelFocus).
        from PySide6.QtCore import QPoint, QPointF, Qt
        from PySide6.QtGui import QWheelEvent

        assert window.language_combo.focusPolicy() == Qt.FocusPolicy.StrongFocus
        assert window.model_combo.focusPolicy() == Qt.FocusPolicy.StrongFocus
        assert window.max_seconds_spin.focusPolicy() == Qt.FocusPolicy.StrongFocus
        # Mute-target rows are created after the window's guard sweep, so they
        # must guard their own combo on construction.
        window._add_target_row({"name": "", "enabled": False, "mode": "hold", "hotkey": ""})
        row = window._target_rows[-1]
        assert row.mode_combo.focusPolicy() == Qt.FocusPolicy.StrongFocus
        # A blank row has nothing to lose and goes without a question — which
        # is also why the line above can call this unpatched: a modal box here
        # would hang this run.
        window._remove_target_row(row)
        assert row not in window._target_rows

        # A configured row is asked about first. It carries the app's mute
        # keybind, normally looked up in that app's own settings, and there is
        # no undo once Save writes the shortened list.
        from PySide6.QtWidgets import QMessageBox as _RealRemoveBox

        class _FakeRemoveBox:
            StandardButton = _RealRemoveBox.StandardButton
            answer = _RealRemoveBox.StandardButton.No
            asked: list = []

            @classmethod
            def question(cls, *args, **_kwargs):
                cls.asked.append(args[2])  # (parent, title, text, buttons, default)
                return cls.answer

        real_remove_box = _settings_module.QMessageBox
        _settings_module.QMessageBox = _FakeRemoveBox
        try:
            window._add_target_row(
                {"name": "Discord", "enabled": True, "mode": "hold", "hotkey": "<ctrl>+<alt>+m"}
            )
            configured = window._target_rows[-1]
            assert configured.remove_button.text().endswith("…"), (
                "the label must promise the confirmation it now performs"
            )
            window._remove_target_row(configured)  # declined
            assert configured in window._target_rows, "a declined Remove dropped the row"
            assert _FakeRemoveBox.asked and "Discord" in _FakeRemoveBox.asked[-1], (
                _FakeRemoveBox.asked
            )
            _FakeRemoveBox.answer = _RealRemoveBox.StandardButton.Yes
            window._remove_target_row(configured)  # confirmed
            assert configured not in window._target_rows

            # A keybind hotkey_label() cannot parse renders as nothing, so the
            # question must name the app alone rather than trailing an empty
            # pair of brackets.
            window._add_target_row(
                {"name": "", "enabled": True, "mode": "hold", "hotkey": "not-a-combo"}
            )
            unparseable = window._target_rows[-1]
            window._remove_target_row(unparseable)
            assert "()" not in _FakeRemoveBox.asked[-1], _FakeRemoveBox.asked[-1]
            assert unparseable not in window._target_rows

            # The mute keybind is the third hotkey field in this window, and
            # was the only one whose reason appeared nowhere but the modal at
            # Save — after the page had been left, and about one of a dozen
            # stacked rows. It now says so inline, under exactly the condition
            # `_validate` refuses on. The real parser imports pynput, which the
            # light run has not got, so it is stood in for as elsewhere.
            class _FakeMuteHotkeys:
                @staticmethod
                def validate(combo):
                    return combo == "<ctrl>+<alt>+m"

            from listen_to_me import mute_target_row as _mute_row_module

            real_mute_hotkeys = _mute_row_module.Hotkeys
            _mute_row_module.Hotkeys = _FakeMuteHotkeys
            try:
                window._add_target_row(
                    {
                        "name": "Discord",
                        "enabled": True,
                        "mode": "hold",
                        "hotkey": "<ctrl>+<alt>+m",
                    }
                )
                checked = window._target_rows[-1]
                assert not checked._hotkey_error.text()
                # A combination that does not parse is named at once…
                checked.hotkey_edit.setText("not-a-combo")
                assert "not a valid combination" in checked._hotkey_error.text(), (
                    checked._hotkey_error.text()
                )
                # …and the reason rides on the field too, because a label is
                # never announced to a screen reader whose focus is on the Save
                # button that refused.
                assert "not a valid combination" in checked.hotkey_edit.accessibleDescription()
                # A row that is switched off may stay half-configured — Save
                # skips it, so the inline note must not complain about it.
                checked.chk_enabled.setChecked(False)
                assert not checked._hotkey_error.text()
                checked.chk_enabled.setChecked(True)
                assert checked._hotkey_error.text()
                # An EMPTY keybind is "not configured yet", never an error:
                # "Other app…" adds an enabled row without one on purpose, and
                # a red line on a row just created complains about the user's
                # next keystroke.
                checked.hotkey_edit.setText("")
                assert not checked._hotkey_error.text()
                window._remove_target_row(checked)
                assert checked not in window._target_rows

                # A row restored from a config that already holds a broken
                # keybind carries the reason from construction — and it has to
                # be a line inside the row. `setRowVisible(True)` shows the
                # row's widgets, so a label the form had not reparented yet
                # would open as a top-level window of its own instead.
                window._add_target_row(
                    {
                        "name": "Discord",
                        "enabled": True,
                        "mode": "hold",
                        "hotkey": "not-a-combo",
                    }
                )
                born_broken = window._target_rows[-1]
                assert born_broken._hotkey_error.text()
                assert not born_broken._hotkey_error.isWindow()
                assert born_broken._hotkey_error.window() is window
                window._remove_target_row(born_broken)
                assert born_broken not in window._target_rows
            finally:
                _mute_row_module.Hotkeys = real_mute_hotkeys
        finally:
            _settings_module.QMessageBox = real_remove_box

        def wheel_tick(widget):
            event = QWheelEvent(
                QPointF(5, 5),
                QPointF(widget.mapToGlobal(QPoint(5, 5))),
                QPoint(0, -120),
                QPoint(0, -120),
                Qt.MouseButton.NoButton,
                Qt.KeyboardModifier.NoModifier,
                Qt.ScrollPhase.NoScrollPhase,
                False,
            )
            app.sendEvent(widget, event)

        window.language_combo.setCurrentIndex(1)
        wheel_tick(window.language_combo)
        assert window.language_combo.currentIndex() == 1  # unfocused → unchanged
        seconds_before = window.max_seconds_spin.value()
        wheel_tick(window.max_seconds_spin)
        assert window.max_seconds_spin.value() == seconds_before

        # Layout regression guard: the horizontal scroll bar is always off, so
        # a page whose minimum width exceeds the viewport is silently clipped
        # at the right edge (one over-long combo item once did this to
        # General). Visit every page at the default window size and check the
        # scroll content ends up no wider than its viewport. First-visit side
        # effects stay suppressed: the Engine hardware probe would race the
        # stale-generation asserts below, the Updates check would hit the
        # network.
        from PySide6.QtWidgets import QScrollArea

        window._status_probed = True
        window._updates_auto_checked = True
        window.show()
        app.processEvents()
        for title in window._page_index:
            window._show_page(title)
            app.processEvents()
            page = window.stack.widget(window._page_index[title])
            for scroll in page.findChildren(QScrollArea):
                inner_w = scroll.widget().width()
                viewport_w = scroll.viewport().width()
                assert inner_w <= viewport_w, (
                    f"{title} page clipped: content {inner_w}px > viewport {viewport_w}px"
                )
        # Stat-card click routing, with the window still shown: a click lands
        # on the card's child QLabel in practice — the label ignores the press
        # and Qt must propagate it to the card's mouseReleaseEvent handler.
        from PySide6.QtCore import QPoint as _QPoint
        from PySide6.QtTest import QTest

        window._show_page("Home")
        app.processEvents()
        QTest.mouseClick(
            window.home.card_model.value, Qt.MouseButton.LeftButton, pos=_QPoint(2, 2)
        )
        app.processEvents()
        assert window.stack.currentIndex() == window._engine_index

        # A window taller than its screen is brought back inside it, minimum
        # included — a 1366x768 laptop at 125 % scaling offers 614 logical
        # pixels of height, which puts the Save/Cancel row under the taskbar.
        # Height only: the pages sit in scroll areas, so a short window costs a
        # scroll, while a narrow one clips the forms (asserted just above).
        avail_h = window.screen().availableGeometry().height()
        window.setMinimumSize(window.minimumWidth(), avail_h + 200)
        window.resize(window.width(), avail_h + 200)
        window._screen_clamped = False
        window._clamp_to_screen()
        app.processEvents()
        assert window.minimumHeight() <= avail_h, window.minimumHeight()
        assert window.height() <= avail_h, window.height()
        window.setMinimumSize(840, 600)

        window._show_page("General")
        window.hide()

        # Status-card formatters: every probe shape renders a clear verdict.
        fmt_cuda = window._format_cuda_status
        assert fmt_cuda({"available": True, "count": 1, "error": None}).startswith("✓")
        assert fmt_cuda({"available": False, "count": 0, "error": None}).startswith("✗")
        assert fmt_cuda({"available": False, "count": 0, "error": "no ctranslate2"}).startswith("✗")
        # The verdict names the backend it is about — "faster-whisper can use
        # it" under a Parakeet setup read as if the selected engine could not.
        gpu = {"available": True, "count": 1, "error": None}
        assert "the faster-whisper backend" in fmt_cuda(gpu)
        assert "the Parakeet backend" in fmt_cuda(gpu, "parakeet")
        assert "Parakeet" in fmt_cuda({"available": False, "count": 0, "error": None}, "parakeet")
        assert "OpenVINO" in fmt_cuda(gpu, "openvino")
        fmt_ov = window._format_openvino_status
        assert fmt_ov({"installed": False, "devices": [], "error": None}).startswith("✗")
        ov_ok = fmt_ov(
            {"installed": True, "devices": [{"device": "GPU", "name": "Intel Arc"}], "error": None}
        )
        assert ov_ok.startswith("✓") and "Intel Arc" in ov_ok
        assert fmt_ov({"installed": True, "devices": [], "error": "boom"}).startswith("⚠")
        fmt_model = window._format_model_status
        assert fmt_model({"target": "small", "cached": True, "error": None}).startswith("✓")
        assert "not downloaded" in fmt_model({"target": "small", "cached": False, "error": None})
        assert fmt_model({"target": "x", "cached": False, "error": "no conversion"}).startswith("⚠")

        # Applying a probe result fills the card; a stale generation is ignored.
        window._hw_gen = 2
        window._hw_busy = True
        probe = {
            "cuda": {"available": False, "count": 0, "error": None},
            "openvino": {"installed": False, "devices": [], "error": None},
            "model": {"target": "small", "cached": False, "error": None},
            "backend": "faster-whisper",
        }
        window._on_hw_done(1, probe)  # stale → dropped
        assert window.hw_cuda_label.text() == "Not checked yet."
        window._on_hw_done(2, probe)
        assert window.hw_cuda_label.text().startswith("✗") and not window._hw_busy

        # Neither status-card button has a Cancel to take the focus while the
        # probe runs, so the one pressed gets it back when the result lands —
        # Qt alone would leave it on whichever control came next. A probe is
        # marked running so "Auto-configure" awaits it instead of starting one.
        window._status_probed = True  # no hardware probe on opening Engine
        window.show()
        window._show_page("Engine")
        window.autoconfig_button.setFocus()
        window._hw_gen = 3
        window._hw_busy = True
        window._auto_configure()
        assert not window.autoconfig_button.isEnabled()
        assert window.focusWidget() is not window.autoconfig_button, window.focusWidget()
        window._autoconfig_pending = False  # the recommendation has checks of its own
        window._on_hw_done(3, probe)
        assert window.hw_refresh_button.isEnabled() and window.autoconfig_button.isEnabled()
        assert window.focusWidget() is window.autoconfig_button, window.focusWidget()
        window._set_autoconfig_status("")
        window._show_page("General")
        window.hide()

        # "Running on": the device + precision the loaded model really uses,
        # read off the app's transcriber on the main thread — nothing to show
        # before the first load, afterwards the resolved pair, flagged when the
        # config left the choice to "auto" (the question the line answers).
        assert "nothing loaded yet" in window.hw_runtime_label.text()
        stub.transcriber.runtime = ("cpu", "int8")
        window._refresh_runtime_status()
        running = window.hw_runtime_label.text()
        assert running == "CPU · int8 (auto)", running
        stub.cfg.data["device"], stub.cfg.data["compute_type"] = "cpu", "int8"
        window._refresh_runtime_status()
        assert window.hw_runtime_label.text() == "CPU · int8", window.hw_runtime_label.text()
        stub.cfg.data["device"], stub.cfg.data["compute_type"] = "auto", "auto"
        stub.transcriber.runtime = None
        window._refresh_runtime_status()
        assert "nothing loaded yet" in window.hw_runtime_label.text()
        fmt_runtime = window._format_runtime_status
        assert fmt_runtime(("GPU", "int8"), ("auto", "int8")) == "GPU · int8 (auto)"
        assert fmt_runtime(("cuda", "float16"), ("cuda", "float16")) == "CUDA · float16"
        assert "engine" in fmt_runtime(("auto", "default"), ("auto", "auto"))

        # The clipping guard above only ever renders short strings, which is
        # why this trap survived it: a wrapping QLabel reports its longest
        # *word* as its minimum width, and a Windows path, a URL or a repo id
        # has nothing to wrap at. One such status line used to push the whole
        # page past its viewport. Every label whose text is composed from a
        # probe, a path or an exception must therefore stay elastic — what the
        # layout really asks for is the widget item's minimum, so measure that.
        # The autostart line under "Start with the system" is voiced on the
        # checkbox: a sibling label is never announced with it, and a stale or
        # switched-off entry is invisible on the checkbox alone.
        from . import autostart as _autostart

        real_describe = _autostart.describe
        try:
            _autostart.describe = lambda desired: (False, "⚠ The registered entry is stale.")
            window._refresh_autostart_status()
            assert window.chk_autostart.accessibleDescription() == "⚠ The registered entry is stale."
            # …and styled as the failure it is, not as the muted note beside it.
            assert window.autostart_status.property("role") == "error"
            _autostart.describe = lambda desired: (True, "")
            window._refresh_autostart_status()
            assert window.chk_autostart.accessibleDescription() == "", "stale status voiced"
            assert window.autostart_status.property("role") == "hint", "an error style outlived it"
        finally:
            _autostart.describe = real_describe

        # The hotkey test names the keys to press as key caps, like the tray
        # and the key picker — not as the pynput token the field holds.
        from listen_to_me import settings_ui as _hotkey_test_module

        class _SilentHotkeys(_hotkey_test_module.Hotkeys):
            # No pynput in the smoke job: validate and the listener are stubs.
            validate = staticmethod(lambda combo: True)

            def register(self, combo, mode="toggle"):
                pass

            def stop(self):
                pass

        real_hotkeys = _hotkey_test_module.Hotkeys
        typed = window.hotkey_edit.text()
        _hotkey_test_module.Hotkeys = _SilentHotkeys
        try:
            window.hotkey_edit.setText("<ctrl>+<alt>+m")
            # The button disables itself while listening; the focus it loses
            # comes back when the test ends, and the status is voiced on it.
            window.show()
            window._show_page("General")
            window.hotkey_test_button.setFocus()
            window._test_hotkey()
            prompt = window.hotkey_test_status.text()
            assert prompt == "Press Ctrl+Alt+M now…", prompt
            assert window.hotkey_test_button.accessibleDescription() == prompt
            window._finish_hotkey_test("done")
            assert window.focusWidget() is window.hotkey_test_button, window.focusWidget()
            assert window.hotkey_test_button.accessibleDescription() == "done"
            window.hide()
        finally:
            _hotkey_test_module.Hotkeys = real_hotkeys
            window.hotkey_edit.setText(typed)

        from PySide6.QtWidgets import QWidgetItem

        long_path = (
            r"C:\Users\a.verylongusername\AppData\Local\Programs\ListenToMe"
            r"\models\huggingface\hub\models--openai--whisper-large-v3"
        )
        for name, label in {
            "CUDA status": window.hw_cuda_label,
            "OpenVINO status": window.hw_ov_label,
            "model status": window.hw_model_label,
            "running on": window.hw_runtime_label,
            "transcription test": window.diag_status,
            "microphone test": window.mic_status,
            "hotkey test": window.hotkey_test_status,
            "update check": window.update_status,
            "autostart": window.autostart_status,
        }.items():
            label.setText(f"failed: {long_path}")
            label.setVisible(True)  # the autostart line hides itself when empty
            demanded = QWidgetItem(label).minimumSize().width()
            assert 0 < demanded <= label.minimumWidth(), (
                f"{name} label demands {demanded}px for its longest word "
                f"(elastic floor {label.minimumWidth()}px) — that widens the page"
            )

        # Update download feedback: a bare percentage says nothing about a
        # few-hundred-MB transfer, so the status line carries the sizes — and
        # keeps reporting progress when the server sends no Content-Length.
        window._update_download_label = "v2026.07.30.1"
        voiced = window.update_check_button.accessibleDescription()
        window._on_update_progress(50 * 1024 * 1024, 200 * 1024 * 1024)
        assert window.update_progress.value() == 25
        assert "50.0 MB of 200.0 MB" in window.update_status.text()
        window._on_update_progress(1024 * 1024, 0)  # unknown total → indeterminate
        assert window.update_progress.maximum() == 0
        assert "1.0 MB so far" in window.update_status.text()
        # The ticks stay off the accessible description: one per 256 KB chunk
        # would flood a screen reader (BACKLOG #72).
        assert window.update_check_button.accessibleDescription() == voiced

        # A failed check carries the minute it failed, like the verdict does:
        # left on screen, an old network hiccup read as the current state.
        import re

        window._on_update_check_failed("the server did not answer in time.")
        failed = window.update_status.text()
        assert re.fullmatch(
            r"Update check failed at \d{2}:\d{2}: the server did not answer in time\.",
            failed,
        ), failed
        assert window.update_status.property("role") == "error"
        assert window.update_check_button.accessibleDescription() == failed

        # Idle guard: a hotkey press still queued in App is applied before the
        # state is read, so a test can't take the microphone/listener while a
        # recording is starting behind it.
        stub.queued_state = "recording"
        assert window._app_busy()
        stub.state = "idle"
        assert not window._app_busy()

        # Cancel plumbing: Cancel stops the diagnostic, re-enables the buttons
        # and makes everything the detached worker still emits stale. Started
        # through the microphone test widget against a stand-in engine that
        # answers at once: its result is then queued, undelivered until the
        # events are processed — after the Cancel, i.e. stale.
        class _AnsweringEngine:
            @staticmethod
            def mic_test(device, seconds=3.0, on_level=None, is_cancelled=None):
                return {"peak": 0.5, "rms": 0.1, "seconds": seconds, "verdict": "ok"}

        window._diag = _AnsweringEngine()
        assert window.mic_test.start()
        window.mic_test._worker.join(5)
        cancel = window.mic_test._cancel_event
        assert window._diag_busy and window.mic_cancel_button.isEnabled()
        assert not window.mic_test_button.isEnabled()
        # A recording test owns the microphone: the global hotkey is paused so
        # a press can't open a second input stream on the same device.
        assert not stub.hotkeys.running
        window._cancel_diagnostic()
        assert cancel.is_set() and not window._diag_busy
        assert stub.hotkeys.running
        assert not window.mic_cancel_button.isEnabled()
        # Cool-down: the start buttons come back only after the timer, so a
        # restart can't race the worker that was just detached.
        assert window._diag_cooldown_timer.isActive()
        assert not window.mic_test_button.isEnabled()
        window._end_diag_cooldown()
        assert window.mic_test_button.isEnabled()
        assert "cancelled" in window.mic_status.text()
        app.processEvents()  # the worker's queued result arrives now
        assert "cancelled" in window.mic_status.text()  # stale result ignored
        assert not window._diag_busy and not window.mic_test.is_running()

        overlay = Overlay(stub)
        for state in ("recording", "processing", "idle"):
            overlay.set_state(state)
        overlay.reposition_bubble()

        # Overlay watchdog: enabling arms it; a re-assert after the OS dropped
        # the window (simulated by hiding it natively) shows it again — the
        # hard path (post-resume / monitor change) too; disabling stops it.
        overlay.set_visible(True)
        assert overlay._watchdog.isActive()
        assert overlay._watchdog.interval() == 5_000, "the probe cadence regressed"

        def _healthy_tick():
            """One tick with the probes reporting a healthy icon.

            The win32 probes read real OS state (expose, WS_VISIBLE, DWM
            cloaking) that no CI runner guarantees — the frozen Windows build
            failed exactly here, on an icon Qt had shown but not yet painted.
            What these assertions are about is the ladder, so the verdict is
            stubbed; the probe itself gets its own guard further down.
            """
            overlay._dropped_reason = lambda: None
            try:
                overlay._watchdog_tick()
            finally:
                del overlay._dropped_reason
        overlay.win.hide()
        overlay._reassert()
        assert overlay.win.isVisible()
        overlay.win.hide()
        overlay._reassert(hard=True)
        assert overlay.win.isVisible()

        # The tick repairs what its probes report — a Qt-hidden window is
        # re-shown, and a healthy tick afterwards ends the drop episode.
        overlay.win.hide()
        overlay._watchdog_tick()
        assert overlay.win.isVisible(), "the tick did not repair a hidden icon"
        assert overlay._drop_streak == 1
        _healthy_tick()
        assert overlay._drop_streak == 0

        # A position stranded outside every screen (a pure resolution change
        # fires no screenAdded/Removed signal) is brought back by the tick.
        overlay.win.move(-4000, -4000)
        overlay._watchdog_tick()
        assert overlay._on_any_screen(), "the tick did not rescue a stranded icon"
        _healthy_tick()  # healthy again → the episode ends

        # A drag in progress is proof the icon is on screen — and a repair
        # mid-drag would abort the drag, so the tick must stand down.
        overlay.win.hide()
        overlay.win._drag_start = (QPoint(0, 0), QPoint(0, 0))
        overlay._watchdog_tick()
        assert not overlay.win.isVisible(), "the tick fought a drag in progress"
        overlay.win._drag_start = None
        overlay._watchdog_tick()
        assert overlay.win.isVisible()
        _healthy_tick()  # healthy again → the episode ends

        # A tick arriving far too late means the machine was suspended —
        # the window is hard-reshown without waiting for a probe.
        overlay.win.hide()
        overlay._last_tick -= 100.0
        overlay._watchdog_tick()
        assert overlay.win.isVisible(), "no hard re-show after a resume"
        assert overlay._drop_streak == 0

        # The ladder throttles: a drop that survives its repair (a probe that
        # cannot be satisfied on this setup) is retried every 6th tick — once
        # by rebuilding the native window — never on every 5 s tick.
        repairs = []
        overlay._dropped_reason = lambda: "stubbed drop"  # instance shadows method
        overlay._reassert = lambda hard=False: repairs.append("hard" if hard else "soft")
        overlay._recreate_window = lambda: repairs.append("recreate")
        for _ in range(13):
            overlay._watchdog_tick()
        assert repairs == ["hard", "recreate", "hard"], repairs
        del overlay._dropped_reason, overlay._reassert, overlay._recreate_window
        _healthy_tick()
        assert overlay._drop_streak == 0 and overlay.win.isVisible()

        # The last rung actually works on this platform: destroying the
        # native window and re-asserting brings a visible icon back.
        overlay._recreate_window()
        assert overlay.win.isVisible(), "the native rebuild lost the icon"

        # Always-on-top is a setting, applied without a restart: the flag
        # follows the config on both windows, a visible icon stays visible
        # across the native rebuild Qt does for a flag change, and turning it
        # off stops the watchdog forcing the icon back over everything.
        from PySide6.QtCore import Qt as _QtNs

        on_top = _QtNs.WindowType.WindowStaysOnTopHint
        assert overlay.win.windowFlags() & on_top, "the icon should start on top"
        stub.cfg["overlay"]["always_on_top"] = False
        overlay.apply_always_on_top()
        assert not overlay.win.windowFlags() & on_top, "the setting did not reach the icon"
        assert not overlay.bubble.windowFlags() & on_top, "the bubble ignored the setting"
        assert overlay.win.isVisible(), "the flag change lost the icon"
        assert not overlay._always_on_top
        # …and with it off, a healthy tick leaves the z-order alone: raising
        # the icon every 5 s would fight whatever the user just focused.
        raises = []
        overlay.win.raise_ = lambda: raises.append(1)
        _healthy_tick()
        assert not raises, "a healthy tick raised the icon although it may be covered"
        overlay.win.hide()  # …but a real repair still shows and raises it
        overlay._watchdog_tick()
        assert raises and overlay.win.isVisible()
        del overlay.win.raise_
        _healthy_tick()
        stub.cfg["overlay"]["always_on_top"] = True
        overlay.apply_always_on_top()
        assert overlay.win.windowFlags() & on_top and overlay.win.isVisible()

        # A stripped z-order is repaired in place: the tick must not treat it
        # as a drop (no hide()/show() flicker for a window that is only
        # buried) and must not escalate the ladder.
        overlay._dropped_reason = lambda: overlay_module._TOPMOST_LOST
        overlay._watchdog_tick()
        assert overlay._drop_streak == 0, "a lost z-order escalated like a real drop"
        assert overlay.win.isVisible() and overlay._topmost_lost
        del overlay._dropped_reason
        _healthy_tick()
        assert not overlay._topmost_lost, "the z-order episode never ended"

        # The win32 probe path itself, which no Linux run reaches on its own
        # (it sits behind a sys.platform check) — and which is where the
        # frozen Windows build failed: Qt clears the expose state until the
        # platform has painted the window, so a just-repaired icon reports
        # isExposed() == False and counting that on the spot made every
        # repair look like it had failed.
        class _Handle:
            def __init__(self, exposed):
                self._exposed = exposed

            def isExposed(self):
                return self._exposed

        real_platform, real_handle = overlay_module.sys.platform, overlay.win.windowHandle
        try:
            overlay_module.sys.platform = "win32"
            overlay.win.windowHandle = lambda: _Handle(False)
            overlay._unexposed = False
            assert overlay._dropped_reason() is None, "a just-shown window counted as dropped"
            assert overlay._dropped_reason() == overlay_module._UNEXPOSED, (
                "an icon that stays unexposed must be reported"
            )
            overlay.win.windowHandle = lambda: _Handle(True)
            overlay._dropped_reason()  # an exposed tick clears it again…
            overlay.win.windowHandle = lambda: _Handle(False)
            assert overlay._dropped_reason() is None, "an exposed tick must clear the debounce"
        finally:
            overlay_module.sys.platform = real_platform
            overlay.win.windowHandle = real_handle

        # Screen-change bursts (one geometryChanged per screen) coalesce into
        # one settle pass instead of re-placing once per signal.
        overlay._on_screens_changed()
        overlay._on_screens_changed()
        assert overlay._settle_timer.isActive()
        overlay._settle_timer.stop()
        overlay._on_screens_settled()
        assert overlay.win.isVisible()

        overlay.set_visible(False)
        assert not overlay._watchdog.isActive()
        overlay._reassert()  # disabled → must stay hidden
        assert not overlay.win.isVisible()

        # Reset position: an icon dragged almost off screen (drag is
        # unconstrained by design) must be recoverable without editing
        # config.json. It has to move AND persist — a reset that is not written
        # back would be undone by the next launch, which is exactly when the
        # stranded position hurts.
        stranded = (-4000, -4000)
        overlay.win.move(*stranded)
        overlay.reset_position()
        assert (overlay.win.x(), overlay.win.y()) != stranded, "the icon was not moved"
        assert (stub.cfg["overlay"]["x"], stub.cfg["overlay"]["y"]) == (
            overlay.win.x(),
            overlay.win.y(),
        ), "the reset position was not persisted"
        # …and it lands where a first run would have put it, so "reset" and
        # "never moved" cannot drift apart.
        from PySide6.QtGui import QGuiApplication as _QGuiApp

        assert (overlay.win.x(), overlay.win.y()) == overlay._default_corner(
            _QGuiApp.primaryScreen().availableGeometry()
        )

        dialog = HotkeyCaptureDialog(None)
        # What the display line shows is voiced on the dialog (no control there
        # takes focus), refusals included.
        dialog._set_display("(unsupported key — try another)", refusal=True)
        assert dialog.accessibleDescription() == "(unsupported key — try another)"

        # The first-run wizard: build, exercise the backend-dependent device
        # rows of its manual engine fields, then apply — the chosen values must
        # land in the config dict. _apply() instead of accept(): accept
        # re-validates the current page, and the hotkey validation imports
        # pynput (absent on the CI runner). The hardware probe is a stand-in
        # (an empty status: nothing found) on a thread joined right here.
        wizard = OnboardingWizard(stub.cfg, probe=lambda _snapshot: {})
        wizard.engine_page._probe_thread.join(5)
        app.processEvents()
        wizard.restart()
        engine = wizard.engine_page
        assert wizard.language_combo.focusPolicy() == Qt.FocusPolicy.StrongFocus  # wheel guard
        assert engine.backend_combo.focusPolicy() == Qt.FocusPolicy.StrongFocus
        assert not engine.model_combo.isEditable()  # read-only — presets only
        engine.manual_radio.setChecked(True)
        engine.backend_combo.setCurrentIndex(1)  # OpenVINO → Intel device row
        assert "OpenVINO" in engine._engine_note.text()
        # Parakeet ignores the language chosen on the previous wizard page and
        # runs its own models — the page must say so instead of dropping the
        # choice silently, and offer its model instead of Whisper's.
        engine.backend_combo.setCurrentIndex(2)  # Parakeet
        assert "Parakeet" in engine._engine_note.text()
        assert engine._engine_form.isRowVisible(engine.pk_model_combo)
        assert not engine._engine_form.isRowVisible(engine.model_combo)
        engine.backend_combo.setCurrentIndex(0)  # back to faster-whisper
        assert not engine._engine_note.text()
        assert not engine._engine_form.isRowVisible(engine.pk_model_combo)

        # The OpenVINO backend has no conversion for a few presets. Picking one
        # of those must not survive the switch — the wizard swaps in the closest
        # model that works, says so, and restores the original when the backend
        # moves on (#112).
        engine._fill_model_combo("faster-whisper", GERMAN_TURBO_CT2)
        engine.backend_combo.setCurrentIndex(1)  # OpenVINO
        assert model_from_label(engine.model_combo.currentText()) == "large-v3-turbo"
        assert GERMAN_TURBO_CT2 in engine._engine_note.text()
        assert engine.model_combo.findText(model_label(GERMAN_TURBO_CT2)) < 0  # filtered out
        engine.backend_combo.setCurrentIndex(0)  # back to faster-whisper
        assert model_from_label(engine.model_combo.currentText()) == GERMAN_TURBO_CT2
        engine._fill_model_combo("faster-whisper", "small")
        wizard._apply()
        assert stub.cfg["backend"] == "faster-whisper"
        assert stub.cfg["model"] == "small"  # preset label round-trips to the id

        app.processEvents()

        # A model download's byte progress reaches this page's bar *and* the
        # floating icon, and every way a diagnostic ends clears the icon again
        # — a display left at 62% forever is wrong whatever happened (#110).
        window._model_download_label = "small"
        gen = window._diag_gen
        window._on_model_progress(gen, 50 * 1024 * 1024, 200 * 1024 * 1024)
        assert window.diag_progress.value() == 25
        assert stub.progress_reports[-1][1] == 0.25
        # An unknown total means an indeterminate bar and no percentage.
        window._on_model_progress(gen, 50 * 1024 * 1024, 0)
        assert window.diag_progress.maximum() == 0
        assert stub.progress_reports[-1][1] is None
        window._set_diag_busy(False)
        assert stub.progress_reports[-1][0] is None
        # A report from a detached (cancelled/superseded) worker is ignored.
        window.diag_progress.setRange(0, 100)
        window.diag_progress.setValue(7)
        window._on_model_progress(gen + 1, 1, 2)
        assert window.diag_progress.value() == 7

        # "Reset to factory settings" is the one destructive button in this
        # window. It must ask first, and a confirmed reset hands the work to
        # App — which owns the hotkey, the OS autostart entry and the wizard —
        # instead of rewriting values behind the user's back. Declining leaves
        # everything alone; confirming closes the window without the
        # unsaved-changes prompt, since those edits are being discarded anyway.
        from PySide6.QtWidgets import QMessageBox as _RealBox

        class _FakeBox:
            StandardButton = _RealBox.StandardButton
            answer = _RealBox.StandardButton.Cancel
            informed: list = []

            @classmethod
            def question(cls, *_args, **_kwargs):
                return cls.answer

            @classmethod
            def information(cls, *args, **_kwargs):
                cls.informed.append(args[-1])

        real_box = _settings_module.QMessageBox
        _settings_module.QMessageBox = _FakeBox
        try:
            # Not while a take is running: the reset re-registers the hotkey and
            # hands the key picker to the wizard, which would lose the dictation.
            before = len(stub.posts)
            stub.state = "recording"
            window._factory_reset()
            stub.state = "idle"
            assert len(stub.posts) == before
            assert _FakeBox.informed and "recording" in _FakeBox.informed[0]
            assert window._force_close is False

            window._factory_reset()  # declined
            assert len(stub.posts) == before
            assert window._force_close is False
            _FakeBox.answer = _RealBox.StandardButton.Reset
            window._factory_reset()  # confirmed
            assert ("factory_reset",) in stub.posts
            assert window._force_close is True
        finally:
            _settings_module.QMessageBox = real_box

        # force_close bypasses the unsaved-changes prompt even when dirty —
        # App._quit relies on that; a modal box here would hang this run.
        window.chk_beep.setChecked(not window.chk_beep.isChecked())
        window._force_close = True
        window.reject()

        dialog.deleteLater()
        wizard.deleteLater()
        overlay.destroy()
        window.deleteLater()
        app.processEvents()


def _no_speech_report_names_its_own_source():
    """A take that produced no text names the device that delivered nothing
    (#191) — and the microphone wording stays what the rest of the app
    documents, character for character.

    A system-audio take whose loopback device carried digital silence used to
    read "No sound reached the microphone — check the input device … and
    whether the microphone is muted": that sends the user to a device, and a
    setting, that is working perfectly, while the fixes for this source are
    different ones (nothing was playing, the wrong monitor is selected, Stereo
    Mix is enabled but not routed). Same class of bug as the wording
    `stream_died` and `auto_stop` already fixed.

    The sentence being right is only half of it, so `App._notify_no_speech` is
    borrowed unbound onto a stub as well: the source has to reach the wording
    from the take, and the verdict the caller already computed has to be the
    one it reports.

    Whether the message is *forced* is part of that job: a take whose clip
    carried no signal names a device problem that is fixed in seconds once
    something says so, so it is forced past the notification settings — and the
    verdicts it forces for are the filler filter's own `_NO_SIGNAL_VERDICTS`,
    read from the module rather than kept as a second copy of the same two
    strings."""
    from listen_to_me import app as app_module
    from listen_to_me import diagnostics as diagnostics_module
    from listen_to_me.app import App
    from listen_to_me.choices import SOURCE_MIC, SOURCE_SYSTEM
    from listen_to_me.diagnostics import no_speech_message
    from listen_to_me.system_audio import system_audio_help

    # The microphone wording, written out rather than probed: it is the
    # sentence README.md and the Help page describe, and a diagnosis that
    # drifts is one the documentation no longer matches.
    mic_silent = (
        "No sound reached the microphone — check the input device under "
        "Settings → Audio and whether the microphone is muted."
    )
    mic_quiet = (
        "The microphone signal was too quiet to recognize anything — move "
        "closer to it or raise its input volume (Settings → Audio)."
    )
    assert no_speech_message("silent") == mic_silent
    assert no_speech_message("quiet") == mic_quiet
    assert no_speech_message("silent", source=SOURCE_MIC) == mic_silent
    assert no_speech_message("quiet", source=SOURCE_MIC) == mic_quiet

    # The second source gets its own two, and neither may send the user to a
    # microphone setting.
    sys_silent = no_speech_message("silent", source=SOURCE_SYSTEM)
    sys_quiet = no_speech_message("quiet", source=SOURCE_SYSTEM)
    for message in (sys_silent, sys_quiet):
        assert "microphone" not in message.lower(), message
        assert "system audio" in message.lower(), message
        assert "Settings → Audio" in message, message
    assert sys_silent != sys_quiet
    # …and the silent one carries the platform's own "how to get a loopback
    # device" sentence, from the single place that wording lives.
    assert system_audio_help() in sys_silent, sys_silent

    # A verdict the classifier could not produce falls back to the generic
    # sentence for both sources: a diagnosis is the one thing this must never
    # invent.
    generic = "No speech detected."
    for verdict in ("ok", "unknown", "", "Silent", "QUIET", None):
        for source in (SOURCE_MIC, SOURCE_SYSTEM):
            assert no_speech_message(verdict, source=source) == generic, (verdict, source)
    # An unregistered source reads as the microphone, like every other message
    # about a take (choices.known_source logs it on the way through).
    for unknown in ("loopback", "", None, 3):
        assert no_speech_message("silent", source=unknown) == mic_silent, repr(unknown)

    class _Recorder:
        stream_format = "48000 Hz, 2 ch, float32"
        resampling = True
        dropped_buffers = 0

    class _App:
        # Borrowed unbound: a real App needs a tray, a recorder and a
        # transcriber, while this path reads three attributes off one.
        _notify_no_speech = App._notify_no_speech

        def __init__(self):
            self.recorder = _Recorder()
            self.notified: list[tuple[str, bool]] = []

        def notify(self, message, force=False):
            self.notified.append((message, force))

    driven = {"verdict": "silent"}
    real_stats = diagnostics_module.clip_stats
    diagnostics_module.clip_stats = lambda clip: {
        "peak": 0.0, "rms": 0.0, "seconds": 1.0, "verdict": driven["verdict"],
    }
    try:
        # The take's source decides the wording …
        app = _App()
        app._notify_no_speech([], SOURCE_SYSTEM, "silent")
        assert app.notified == [(sys_silent, True)], app.notified
        app = _App()
        app._notify_no_speech([], SOURCE_MIC, "quiet")
        assert app.notified == [(mic_quiet, True)], app.notified
        # … and the microphone is the default, which is what every caller that
        # predates the second source relies on.
        app = _App()
        app._notify_no_speech([], verdict="silent")
        assert app.notified == [(mic_silent, True)], app.notified
        # A caller that computed no verdict leaves it best-effort here: the
        # statistics decide the wording, and failing to compute them costs the
        # diagnosis, never the message.
        driven["verdict"] = "quiet"
        app = _App()
        app._notify_no_speech([], SOURCE_SYSTEM)
        assert app.notified == [(sys_quiet, True)], app.notified
        # Forced only for the verdicts that name a fixable device problem —
        # "no speech" itself stays an ordinary notification.
        for quiet_verdict in ("ok", "unknown"):
            assert quiet_verdict not in app_module._NO_SIGNAL_VERDICTS, quiet_verdict
            app = _App()
            app._notify_no_speech([], SOURCE_MIC, quiet_verdict)
            assert app.notified == [(generic, False)], app.notified
        # …and every verdict that *is* one of them is forced, with the wording
        # diagnostics gives that verdict.
        for verdict in app_module._NO_SIGNAL_VERDICTS:
            app = _App()
            app._notify_no_speech([], SOURCE_MIC, verdict)
            expected = (no_speech_message(verdict, source=SOURCE_MIC), True)
            assert app.notified == [expected], (verdict, app.notified)
        # The set it reads is the filler filter's gate, not a second literal
        # holding the same two strings: driven through the module constant, so
        # a check that would pass just as well with two copies goes red here.
        # A verdict added to the tuple therefore cannot leave the notification
        # disagreeing with the transcript that was dropped for it.
        real_verdicts = app_module._NO_SIGNAL_VERDICTS
        try:
            app_module._NO_SIGNAL_VERDICTS = ("quiet", "muted")
            for forced in ("quiet", "muted"):
                app = _App()
                app._notify_no_speech([], SOURCE_MIC, forced)
                assert app.notified[-1][1] is True, (forced, app.notified)
            # The other half of the rule stays where it is: the *wording* is
            # diagnostics.no_speech_message's own membership test, so a verdict
            # this app has learned and that module has not reads as the generic
            # sentence — forced, but generic (the comment at the call site says
            # so, and this is the behaviour it warns about).
            assert app.notified == [(generic, True)], app.notified
            # "silent" is no longer in the tuple, so it is no longer forced.
            app = _App()
            app._notify_no_speech([], SOURCE_MIC, "silent")
            assert app.notified == [(mic_silent, False)], app.notified
        finally:
            app_module._NO_SIGNAL_VERDICTS = real_verdicts
        # Dropped buffers are a third reason for an empty transcript and the
        # one the recorder can count: named where the user is already being
        # told the take came back empty, and only there.
        app = _App()
        app.recorder.dropped_buffers = 4
        app._notify_no_speech([], SOURCE_MIC, "ok")
        message, force = app.notified[-1]
        assert message.startswith(generic) and "4 audio buffers were dropped" in message
        assert "overloaded" in message and force is False
        # The stream format stays out of the notification: it is what somebody
        # debugs from the log file, and it says nothing to the user reading it.
        assert "48000" not in message and "float32" not in message
    finally:
        diagnostics_module.clip_stats = real_stats


def _an_unknown_source_is_logged_not_answered_silently():
    """A recording source the app does not know is answered *and* logged; the
    payload-free one is answered silently, on purpose (#191).

    `choices.known_source` is the registry the routing goes through:
    `app.event_source` picks the source an event belongs to, `app.hotkey_mode`
    reads that source's own config section, `choices.source_label` names it.
    All three used to fall through to the microphone for anything they did not
    recognize. For a payload-free `post("toggle")` that is the right answer —
    the tray, the floating icon and the Home button have always posted one and
    it means the microphone — but it was also the answer for a source that
    exists and is simply not listed: a third source would be recorded from the
    wrong device, read from the wrong config section and called "microphone"
    in every notification, with no exception and no log line anywhere.

    So the fall-through stays (a hotkey press has to start something, and a
    take that is really running has to be described somehow) and it is pinned
    here so nobody "fixes" it into a refusal — while a value that *names*
    something unregistered is logged once, which is what keeps the guess from
    being invisible."""
    import logging

    from listen_to_me import app as app_module
    from listen_to_me import choices as choices_module
    from listen_to_me.app import _HOTKEY_SECTIONS, event_source, hotkey_mode
    from listen_to_me.choices import (
        SOURCE_MIC,
        SOURCE_SYSTEM,
        SOURCES,
        known_source,
        source_label,
    )

    # Every registered source resolves to itself, to a label of its own and to
    # a hotkey section of its own. A source missing from either table is the
    # silent wrong answer both registries exist to stop: it would be named
    # after the microphone, and routed by the microphone's mode — which is how
    # a hold-mode take ends up waiting for a release event nobody posts.
    assert SOURCES == (SOURCE_MIC, SOURCE_SYSTEM), SOURCES
    assert set(_HOTKEY_SECTIONS) == set(SOURCES), _HOTKEY_SECTIONS
    assert _HOTKEY_SECTIONS[SOURCE_MIC] is None  # the top level, where it always was
    assert _HOTKEY_SECTIONS[SOURCE_SYSTEM] == "system_audio"
    labels = {source: source_label(source) for source in SOURCES}
    assert labels == {SOURCE_MIC: "microphone", SOURCE_SYSTEM: "system audio"}, labels
    assert len(set(labels.values())) == len(SOURCES), "two sources with one name"
    for source in SOURCES:
        assert known_source(source) == source
        assert event_source(source) == source
    cfg = {"hotkey_mode": "toggle", "system_audio": {"hotkey_mode": "hold"}}
    assert hotkey_mode(cfg, SOURCE_MIC) == "toggle"
    assert hotkey_mode(cfg, SOURCE_SYSTEM) == "hold"

    records: list[tuple[int, str]] = []

    class _Capture(logging.Handler):
        def emit(self, record):
            records.append((record.levelno, record.getMessage()))

    handler = _Capture()
    choices_module.log.addHandler(handler)
    app_module.log.addHandler(handler)
    # Module state: the values already named, so one of them is reported once
    # instead of on every notification about the take.
    already_logged = choices_module._UNKNOWN_SOURCES_LOGGED
    choices_module._UNKNOWN_SOURCES_LOGGED = set()
    try:
        # No source named at all — the documented, silent case. This is the
        # payload every surface but the system-audio listener posts.
        assert known_source(None) is None
        assert event_source(None) == SOURCE_MIC
        assert source_label(None) == "microphone"
        assert hotkey_mode(cfg, None) == "toggle"
        assert records == [], records

        # A value that names something unregistered: answered the same way,
        # never silently.
        for unknown in ("loopback", "sytem", "SYSTEM", 7, True, ""):
            records.clear()
            assert known_source(unknown) is None, repr(unknown)
            assert event_source(unknown) == SOURCE_MIC, repr(unknown)
            assert source_label(unknown) == "microphone", repr(unknown)
            assert hotkey_mode(cfg, unknown) == "toggle", repr(unknown)
            assert records, f"{unknown!r} was answered with nothing in the log"
            # Once per value, however many messages the take produces — this
            # runs on every notification, and a log nobody reads is as good as
            # no log at all.
            assert len(records) == 1, records
            level, message = records[0]
            assert level >= logging.WARNING, records
            assert repr(unknown) in message, (unknown, message)
            assert "microphone" in message, message
        # An unhashable payload cannot raise inside a notification path (the
        # registry is compared by ==, and the log is keyed by repr).
        records.clear()
        assert source_label(["mic"]) == "microphone"
        assert known_source({"source": "mic"}) is None
        assert len(records) == 2, records

        # A REGISTERED source with no hotkey section of its own is a wiring
        # mistake, not untrusted input — so it is loud, but it still answers:
        # reading the microphone's mode is wrong, and crashing the event drain
        # that calls this would be worse.
        records.clear()
        real_sections = app_module._HOTKEY_SECTIONS
        app_module._HOTKEY_SECTIONS = {SOURCE_MIC: None}
        try:
            assert hotkey_mode(cfg, SOURCE_SYSTEM) == "toggle"
        finally:
            app_module._HOTKEY_SECTIONS = real_sections
        assert records and any(level >= logging.ERROR for level, _m in records), records
        assert any(SOURCE_SYSTEM in message for _level, message in records), records
    finally:
        choices_module.log.removeHandler(handler)
        app_module.log.removeHandler(handler)
        choices_module._UNKNOWN_SOURCES_LOGGED = already_logged


def _only_a_microphone_take_mutes_other_apps():
    """The mute integration belongs to a dictation, and only to one (#191).

    Muting Discord for the duration of a take exists to keep a dictation out
    of a call. A system-audio take has no dictation to hide — it *is* recording
    that call — so activating there mutes the user in the meeting they just
    started recording, for up to the 900 s cap, with nothing on screen
    explaining it. It would also mis-fire twice over, because
    `integrations._hold_mode_hotkey` reads `cfg["hotkey_mode"]` /
    `cfg["hotkey"]`, always the MICROPHONE's: with mic=toggle and system=hold
    its guard sees no held chord and taps toggle keybinds through the
    physically held system-audio chord — the corruption that guard was written
    to prevent — while the reverse pair skips targets with a forced
    notification about a hotkey nobody is holding.

    The deactivation stays unconditional, and that is the second half of the
    rule: it is the cleanup path, it is a no-op when nothing was activated,
    and no cleanup path may be the thing that leaves a target app stuck muted.

    `App._set_state` is borrowed unbound onto a stub, as the `_handle` and
    `_process` checks do it — and the transitions it drives besides the
    integration are asserted with it, because `App.state` is the single source
    of truth and the tray, the overlay and the mute targets move together."""
    from listen_to_me.app import STATE_IDLE, STATE_PROCESSING, STATE_RECORDING, App
    from listen_to_me.choices import SOURCE_MIC, SOURCE_SYSTEM

    class _Integrations:
        def __init__(self):
            self.calls: list[str] = []
            self.fail = False

        def on_recording_start(self):
            self.calls.append("start")
            if self.fail:
                raise RuntimeError("the mute keybind worker died")

        def on_recording_stop(self):
            self.calls.append("stop")
            if self.fail:
                raise RuntimeError("the mute keybind worker died")

    class _Tray:
        def __init__(self):
            self.states: list[str] = []

        def set_state(self, state):
            self.states.append(state)

    class _Overlay:
        def __init__(self):
            self.states: list[str] = []

        def set_state(self, state):
            self.states.append(state)

    class _App:
        _set_state = App._set_state

        def __init__(self, source=SOURCE_MIC, state=STATE_IDLE):
            self.state = state
            if source is not None:
                self._source = source
            self.integrations = _Integrations()
            self.tray = _Tray()
            self.overlay = _Overlay()
            self._settings_window = None
            self.cleared = 0

        def _clear_progress(self):
            self.cleared += 1

    # A microphone take: muted for exactly the duration of the recording.
    take = _App(SOURCE_MIC)
    take._set_state(STATE_RECORDING)
    assert take.integrations.calls == ["start"], take.integrations.calls
    take._set_state(STATE_PROCESSING)
    assert take.integrations.calls == ["start", "stop"], take.integrations.calls
    # Every face of the state machine moved with it, and every transition ends
    # a download display that was running for the previous state.
    assert take.state == STATE_PROCESSING
    assert take.tray.states == [STATE_RECORDING, STATE_PROCESSING]
    assert take.overlay.states == take.tray.states
    assert take.cleared == 2

    # A system-audio take: nothing is muted at all …
    take = _App(SOURCE_SYSTEM)
    take._set_state(STATE_RECORDING)
    assert take.integrations.calls == [], take.integrations.calls
    assert take.tray.states == [STATE_RECORDING] and take.state == STATE_RECORDING

    # … and the cleanup still runs on every exit from RECORDING, for both
    # sources: finish, cancel, too-short and auto-stop all come through here,
    # and a no-op deactivation is cheaper than a target left muted.
    for source in (SOURCE_MIC, SOURCE_SYSTEM):
        for leaving in (STATE_PROCESSING, STATE_IDLE):
            take = _App(source, state=STATE_RECORDING)
            take._set_state(leaving)
            assert take.integrations.calls == ["stop"], (source, leaving, take.integrations.calls)

    # A second RECORDING transition is not a second activation (the mute would
    # be held one deeper than the recording that owns it).
    take = _App(SOURCE_MIC, state=STATE_RECORDING)
    take._set_state(STATE_RECORDING)
    assert take.integrations.calls == [], take.integrations.calls
    # …and a transition between two states that are not RECORDING touches
    # neither side.
    take = _App(SOURCE_MIC, state=STATE_PROCESSING)
    take._set_state(STATE_IDLE)
    assert take.integrations.calls == [], take.integrations.calls

    # A take with no source at all is the microphone: `_source` only exists
    # once a take has started, and `_take_source` defaults for exactly that.
    take = _App(None)
    take._set_state(STATE_RECORDING)
    assert take.integrations.calls == ["start"], take.integrations.calls

    # An integration that raises may not abort the transition — the state is
    # what the tray, the overlay and the next hotkey press all read, and a
    # mute helper failing must not leave the app between two states.
    for source, state, target in (
        (SOURCE_MIC, STATE_IDLE, STATE_RECORDING),
        (SOURCE_MIC, STATE_RECORDING, STATE_IDLE),
    ):
        take = _App(source, state=state)
        take.integrations.fail = True
        take._set_state(target)
        assert take.state == target and take.tray.states == [target]
        assert take.integrations.calls, "the integration was not even called"


def _the_parsers_bound_the_lines_they_walk():
    """Both hand-edited lists stop walking at a line ceiling — and say so.

    The entry caps cannot bound the work, and that is why there are two of
    them: a blank line, a `#` comment, a duplicate and a punctuation-only line
    are each skipped *before* the entry cap is consulted, so a pasted list of
    200 000 of them produced no entry at all, the cap never fired, and the
    whole file was walked after every dictation on the worker thread the user
    is waiting for — and again on every keystroke in the settings field, which
    re-parses with no debounce. The `issues` lists have their own cap for the
    same reason: they used to grow with the file, building strings nobody could
    ever see.

    The ceiling, never a timing: a wall-clock assertion would go red on a
    loaded CI runner for reasons that have nothing to do with this rule. And
    the status line has to name the truncation, because a prefix reported as
    the whole list is the same silent shortening in a different place."""
    from listen_to_me.app import _MAX_COLLECTED_ISSUES as _MAX_RULE_ISSUES
    from listen_to_me.app import (
        _MAX_REPLACEMENT_LINES,
        _MAX_REPLACEMENT_RULES,
        describe_replacements,
        parse_replacements,
    )
    from listen_to_me.fillers import _MAX_COLLECTED_ISSUES as _MAX_PHRASE_ISSUES
    from listen_to_me.fillers import (
        _MAX_FILLER_LINES,
        _MAX_FILLER_PHRASES,
        describe_filler_phrases,
        parse_filler_phrases,
    )

    # Four lines per entry, so a fully commented, blank-line-separated list of
    # the maximum number of entries still fits underneath the ceiling.
    assert _MAX_FILLER_LINES == _MAX_FILLER_PHRASES * 4
    assert _MAX_REPLACEMENT_LINES == _MAX_REPLACEMENT_RULES * 4

    # --- the filler phrase list ------------------------------------------
    # Nothing in this spec counts towards the phrase cap: one phrase, then
    # comments, punctuation-only lines and duplicates of it, forever.
    junk = "\n".join(["Vielen Dank", "# a comment", "...", "Vielen Dank"] * 3000)
    assert len(junk.splitlines()) > _MAX_FILLER_LINES * 5
    issues: list[str] = []
    counts: dict = {}
    assert parse_filler_phrases(junk, issues, counts) == ["vielen dank"]
    assert counts["unread_lines"] is True, counts
    # Exactly the junk inside the ceiling, and not one line more.
    assert counts["ignored"] == _MAX_FILLER_LINES // 4, counts
    # The strings kept for the status stop at their own cap; the rest are
    # counted, which is all the status needs to stay exact.
    assert len(issues) == _MAX_PHRASE_ISSUES, len(issues)
    status = describe_filler_phrases(junk)
    assert f"{_MAX_FILLER_LINES // 4} lines ignored" in status, status
    assert f"and {_MAX_FILLER_LINES // 4 - _MAX_PHRASE_ISSUES} more" in status, status
    assert f"Only the first {_MAX_FILLER_LINES} lines are read." in status, status

    # The ceiling itself: a phrase on the last line the parser reads is in
    # force, the same phrase one line further down is never seen.
    head = ["# filler"] * (_MAX_FILLER_LINES - 1)
    counts = {}
    assert parse_filler_phrases("\n".join([*head, "Vielen Dank"]), None, counts) == ["vielen dank"]
    # Being handed the line past the ceiling is the proof that one exists, so
    # a spec of exactly _MAX_FILLER_LINES lines is parsed whole and says so.
    assert counts["unread_lines"] is False, counts
    counts = {}
    assert parse_filler_phrases("\n".join([*head, "# filler", "Vielen Dank"]), None, counts) == []
    assert counts["unread_lines"] is True, counts
    # A walk that was cut short still reports itself, even with nothing to
    # report about the part it read: 200 000 lines of comments produce no
    # phrase and no bad line, and staying quiet about them is the shortening
    # the sentence exists to prevent.
    unread = describe_filler_phrases("\n".join(["# filler"] * (_MAX_FILLER_LINES + 1)))
    assert unread == (
        f"0 phrases active. Only the first {_MAX_FILLER_LINES} lines are read."
    ), unread

    # --- the replacement rules -------------------------------------------
    # Same shape: one rule, then comments, blank lines and lines with no "=>"
    # in them — none of which reach the rule cap.
    rule_junk = "\n".join(["a => b"] + ["# a comment", "posgres -> PostgreSQL", ""] * 2000)
    assert len(rule_junk.splitlines()) > _MAX_REPLACEMENT_LINES * 2
    issues = []
    counts = {}
    rules = parse_replacements(rule_junk, issues, counts)
    assert rules == [("a", "b")], rules
    assert counts["unread_lines"] is True, counts
    assert len(issues) == _MAX_RULE_ISSUES, len(issues)
    status = describe_replacements(rule_junk)
    # "50+" once the collection cap was hit: the parser stopped collecting
    # there and does not know the real total, and a count that quietly
    # understates is worse than one that admits where it stops.
    assert f"{_MAX_RULE_ISSUES}+ lines ignored" in status, status
    assert f"Only the first {_MAX_REPLACEMENT_LINES} lines are read." in status, status
    # The ceiling: a rule on the last line read is in force, one line further
    # down is not read at all.
    head = ["# rule"] * (_MAX_REPLACEMENT_LINES - 1)
    counts = {}
    assert parse_replacements("\n".join([*head, "a => b"]), None, counts) == [("a", "b")]
    # Being handed the line past the ceiling is the proof that one exists, so a
    # spec of exactly _MAX_REPLACEMENT_LINES lines is read whole and says so.
    assert counts["unread_lines"] is False, counts
    counts = {}
    assert parse_replacements("\n".join([*head, "# rule", "a => b"]), None, counts) == []
    assert counts["unread_lines"] is True, counts
    # The same cut-short walk with nothing to report about the part it read —
    # the half that used to stay silent. `describe_replacements` returned ""
    # here, because its early return fired on "no rules and no bad lines"
    # before the ceiling was ever mentioned, so a pasted file whose every line
    # is a comment past the ceiling said nothing at all. Both parsers now
    # answer the same input the same way.
    rule_unread = describe_replacements("\n".join(["# rule"] * (_MAX_REPLACEMENT_LINES + 1)))
    assert rule_unread == (
        f"0 rules active. Only the first {_MAX_REPLACEMENT_LINES} lines are read."
    ), rule_unread
    # Both caps are their own sentence, and only one of them fires: whichever
    # ceiling came first is the one that says what happened to the rest.
    over_the_rule_cap = "\n".join(f"w{n} => x" for n in range(_MAX_REPLACEMENT_RULES + 5))
    capped = describe_replacements(over_the_rule_cap)
    assert capped.endswith(f"Only the first {_MAX_REPLACEMENT_RULES} rules are used."), capped
    assert f"{_MAX_REPLACEMENT_LINES} lines" not in capped, capped
    phrase_capped = describe_filler_phrases(
        "\n".join(f"phrase {n}" for n in range(_MAX_FILLER_PHRASES + 5))
    )
    assert phrase_capped.endswith(
        f"Only the first {_MAX_FILLER_PHRASES} phrases are used."
    ), phrase_capped
    assert f"{_MAX_FILLER_LINES} lines" not in phrase_capped, phrase_capped


def _assistant_destination_names_where_a_recording_goes():
    """The disclosure on the System audio assistant card: where the transcript
    of a recorded playback would be sent.

    The defaults are safe — `assistant.system_audio.enabled` ships off — but
    the consequence of switching it on is invisible at the switch: the endpoint
    is configured two cards above, so a base URL entered months ago for
    dictation cleanup quietly becomes the destination for a recording of other
    people. `_endpoint_destination` is static and pure so the wording can be
    checked without a window; the live refresh is asserted in `settings window
    edits the new options`.

    Two rules the sentence must never break. Only the host is ever rendered —
    a base URL may carry credentials in its userinfo and this label sits in a
    window people screenshot — and a URL it cannot read gets a neutral
    sentence rather than a claim about where the audio goes."""
    from listen_to_me.settings_ui import SettingsWindow

    destination = SettingsWindow._endpoint_destination

    # Loopback: the recording never leaves the machine. The test is
    # `assistant._warn_if_key_travels_in_clear`'s, down to the `.localhost`
    # suffix rule and the IP literals — the same question decides there
    # whether the API key leaves this computer and here whether the recording
    # does, and two differently-wrong copies would be worse than one.
    for url in (
        "http://localhost:11434/v1",
        "http://LOCALHOST:11434/v1",
        "http://ollama.localhost/v1",
        "http://127.0.0.1:11434/v1",
        "https://127.9.9.9/v1",
        "http://[::1]:8080/v1",
    ):
        for enabled in (True, False):
            text = destination(url, enabled=enabled)
            assert "this computer" in text and "stays on it" in text, (url, text)
            assert "leaves this machine" not in text, (url, text)
            assert "unencrypted" not in text, (url, text)

    # A remote host: it leaves the machine, and the sentence says so.
    remote = destination("https://api.example.com/v1", enabled=True)
    assert "“api.example.com”" in remote, remote
    assert "not this computer" in remote and "leaves this machine" in remote
    # https is not called out — only the wire that really is in the clear.
    assert "unencrypted" not in remote, remote
    plain = destination("http://api.example.com/v1", enabled=True)
    assert "leaves this machine" in plain and "plain http" in plain
    assert "unencrypted" in plain, plain
    # A remote IP literal is remote too (the loopback test is by address, not
    # by "it looks like a name").
    assert "leaves this machine" in destination("http://198.51.100.7/v1", enabled=True)

    # Only the host, never the URL and never the credentials in it.
    secret = destination("https://alice:s3cr3t@api.example.com/v1", enabled=False)
    assert "“api.example.com”" in secret, secret
    assert "s3cr3t" not in secret and "alice" not in secret, secret
    assert "https://" not in secret and "/v1" not in secret, secret

    # The tense carries the switch: the sentence is never hidden while the
    # profile is off, because off is exactly the state the decision is made in
    # — and a disclosure that appears only after the tick is one the tick could
    # not use.
    off = destination("https://api.example.com/v1", enabled=False)
    assert off.startswith("Switched on, this sends the transcript"), off
    assert remote.startswith("The transcript of every recorded playback is sent to"), remote
    # Same destination either way — only the tense may differ.
    assert off.endswith(remote.split("to ", 1)[1]), off

    # Nothing set, and something unreadable: a neutral sentence, and never a
    # destination claim. "http://[oops" makes urlparse itself raise (an
    # unclosed IPv6 literal), which must not be what breaks the page.
    for nothing in ("", "   ", None):
        text = destination(nothing, enabled=True)
        assert "No API base URL is set" in text, text
        assert "nowhere for a transcript to go" in text, text
    for unreadable in ("http://[oops", "http://", "localhost:11434/v1", "not a url"):
        text = destination(unreadable, enabled=True)
        assert "names no host" in text, (unreadable, text)
        assert "check it before switching this on" in text, (unreadable, text)
    for blind in ("", "   ", None, "http://[oops", "http://", "not a url"):
        for enabled in (True, False):
            text = destination(blind, enabled=enabled)
            assert "stays on it" not in text, (blind, text)
            assert "leaves this machine" not in text, (blind, text)
            assert "“" not in text, (blind, text)  # no host to quote


def _assistant_api_key_can_be_shown():
    """The Assistant page's API key can be revealed to check what was pasted,
    and is masked again as soon as the page is left.

    Behind the dots a key with a stray space, or one from the wrong account,
    looks exactly like the right one; the first sign used to be a 401 from the
    connection test. The reveal must not outlive the visit: this window gets
    screenshotted for bug reports, and a key left in clear text on a page
    nobody is looking at is one the next screenshot carries."""
    from PySide6.QtWidgets import QLineEdit

    from listen_to_me.settings_ui import SettingsWindow
    from listen_to_me.theme import apply_theme

    app = _ensure_qapp()
    apply_theme(app)
    masked = QLineEdit.EchoMode.Password

    with tempfile.TemporaryDirectory() as tmp:
        stub = _StubApp(Path(tmp))
        stub.cfg["assistant"]["api_key"] = "sk-test-123"
        window = SettingsWindow(stub)
        try:
            edit, button = window.a_key_edit, window.a_key_show_button
            # Masked by default, and the toggle says what it would do.
            assert edit.echoMode() == masked
            assert not button.isChecked()
            assert button.text() == "Show", button.text()
            assert button.accessibleName() == "Show the API key"
            assert edit.accessibleName() == "API key"
            # Not the dialog's default button: Enter in the key field still
            # reaches Save, never this toggle.
            assert not button.autoDefault()

            window._show_page("Assistant")
            button.click()
            assert edit.echoMode() == QLineEdit.EchoMode.Normal
            assert button.isChecked()
            assert button.text() == "Hide", button.text()
            assert button.accessibleName() == "Hide the API key"
            button.click()
            assert edit.echoMode() == masked
            assert button.text() == "Show"

            # Leaving the page masks it again and resets the toggle with it, so
            # the two can never disagree.
            button.click()
            assert edit.echoMode() == QLineEdit.EchoMode.Normal
            window._show_page("Home")
            assert edit.echoMode() == masked
            assert not button.isChecked()
            assert button.text() == "Show"

            # The reveal changes how the key is drawn, never what is saved.
            assert window._collect()["assistant"]["api_key"] == "sk-test-123"
        finally:
            window.deleteLater()
            app.processEvents()


def _assistant_connection_fields_show_their_shape():
    """A cleared API base URL or Model field shows the shape it expects.

    The shape is only checked at Save / Test connection, and the tooltip's
    example needs a hover first — an empty field said nothing at all. The
    placeholder is a hint, never a value: what is saved stays exactly what was
    typed, empty included, so Save still names the missing field."""
    from listen_to_me.settings_ui import SettingsWindow
    from listen_to_me.theme import apply_theme

    app = _ensure_qapp()
    apply_theme(app)

    with tempfile.TemporaryDirectory() as tmp:
        stub = _StubApp(Path(tmp))
        stub.cfg["assistant"]["base_url"] = ""
        stub.cfg["assistant"]["model"] = ""
        window = SettingsWindow(stub)
        try:
            url, model = window.a_url_edit, window.a_model_edit
            assert url.text() == "" and model.text() == ""
            assert url.placeholderText() == "e.g. http://localhost:11434/v1", url.placeholderText()
            assert model.placeholderText() == "e.g. llama3.2", model.placeholderText()
            collected = window._collect()["assistant"]
            assert collected["base_url"] == "" and collected["model"] == "", collected
            # A saved value is shown as itself; the hint only fills the gap.
            url.setText("http://example.invalid/v1")
            assert window._collect()["assistant"]["base_url"] == "http://example.invalid/v1"
        finally:
            window.deleteLater()
            app.processEvents()


def _saved_empty_prompt_shows_what_was_stored():
    """BR-06 (#489): a prompt field saved empty shows the built-in prompt the
    save stored for it.

    `_collect` writes the default for an empty field, so the profile keeps
    working — but the field stayed blank after Apply: the page said "no
    prompt" while the next take was rewritten with one. Both profiles, and a
    prompt the user did write is left exactly as written. Nothing is left
    "unsaved" by the correction."""
    from listen_to_me.config import DEFAULT_ASSISTANT_PROMPT, DEFAULT_SYSTEM_AUDIO_PROMPT
    from listen_to_me.settings_ui import SettingsWindow

    _ensure_qapp()
    with tempfile.TemporaryDirectory() as tmp:
        stub = _StubApp(Path(tmp))
        window = SettingsWindow(stub)
        try:
            # Validation needs pynput, which the light run lacks — the prompt
            # fields are not what it checks here (both profiles are off).
            window._validate = lambda values: True
            window.a_prompt_edit.setPlainText("   ")
            window.a_sys_prompt_edit.setPlainText("")
            assert window._apply_values()
            assert stub.cfg["assistant"]["system_prompt"] == DEFAULT_ASSISTANT_PROMPT
            assert window.a_prompt_edit.toPlainText() == DEFAULT_ASSISTANT_PROMPT
            assert window.a_sys_prompt_edit.toPlainText() == DEFAULT_SYSTEM_AUDIO_PROMPT
            assert window._collect() == window._saved_snapshot, "the correction reads as an edit"
            window.a_prompt_edit.setPlainText("my own prompt")
            assert window._apply_values()
            assert window.a_prompt_edit.toPlainText() == "my own prompt"
            assert stub.cfg["assistant"]["system_prompt"] == "my own prompt"
        finally:
            window.force_close()


def _save_refuses_an_assistant_profile_with_no_prompt():
    """Save refuses an enabled assistant profile that cannot produce a
    request, names the profile it means, and puts the caret in the field the
    message talked about.

    Both halves were wrong before. A blank prompt was reported nowhere at all
    (`assistant._gate` read such a profile as disabled, so `_validate` skipped
    it and one log line per process was the only trace), and every answer that
    was not `base_url` landed on the MODEL field — so the one message about a
    prompt pointed at a box that was already filled in. With two profiles on
    the page that matters twice over: the message has to say *which* one, and
    the caret is what a screen reader follows, since focus is otherwise still
    on the Save button that refused.

    `Hotkeys` and `QMessageBox` are stood in for as in `settings window edits
    the new options`: the real parser imports pynput, which needs an X display
    the CI runner has not got, and a modal box would hang this run."""
    from listen_to_me import settings_ui as _settings_module
    from listen_to_me.settings_ui import SettingsWindow
    from listen_to_me.theme import apply_theme

    app = _ensure_qapp()
    apply_theme(app)

    class _FakeHotkeys:
        @staticmethod
        def validate(combo):
            return True

        @staticmethod
        def combo_flags(combo):
            return (True, True)

        @staticmethod
        def equal(combo_a, combo_b):
            return combo_a == combo_b

    class _FakeCriticalBox:
        StandardButton = _settings_module.QMessageBox.StandardButton
        shown: list = []

        @classmethod
        def critical(cls, *args, **_kwargs):
            cls.shown.append(args[-1])

    with tempfile.TemporaryDirectory() as tmp:
        stub = _StubApp(Path(tmp))
        window = SettingsWindow(stub)
        real_hotkeys, real_box = _settings_module.Hotkeys, _settings_module.QMessageBox
        _settings_module.Hotkeys = _FakeHotkeys
        _settings_module.QMessageBox = _FakeCriticalBox
        try:
            # Both profiles on, both usable: nothing to report.
            values = window._collect()
            values["assistant"] = {
                "enabled": True,
                "base_url": "http://localhost:11434/v1",
                "api_key": "",
                "model": "llama3.2",
                "system_prompt": "punctuate the dictation",
                "temperature": 0.2,
                "timeout": 90,
                "system_audio": {
                    "enabled": True,
                    "model": "",
                    "system_prompt": "write the minutes",
                },
            }
            assert window._validate(values) is True
            assert not _FakeCriticalBox.shown, _FakeCriticalBox.shown

            def _refused(broken, named, reason, field):
                _FakeCriticalBox.shown.clear()
                collected = window._collect()
                collected["assistant"] = broken
                assert window._validate(collected) is False, (named, reason)
                message = _FakeCriticalBox.shown[-1]
                assert f"“{named}”" in message, message
                assert reason in message, message
                # The page the field is on, and the field itself: focus is
                # what scrolls it into view and what a screen reader reads.
                assert window.focusWidget() is field, (named, reason)

            good = values["assistant"]
            # A blank prompt, per profile — and never the other profile's box.
            for blank in ("", "   ", None, 5):
                _refused(
                    {**good, "system_prompt": blank},
                    "Microphone dictation",
                    "no system prompt is set",
                    window.a_prompt_edit,
                )
                _refused(
                    {**good, "system_audio": {**good["system_audio"], "system_prompt": blank}},
                    "System audio",
                    "no system prompt is set",
                    window.a_sys_prompt_edit,
                )
            # A profile that is switched off may stay half-configured, like a
            # disabled mute row — and the two are checked separately, because
            # the connection is shared: the microphone profile being off does
            # not make a missing base URL harmless for the other one.
            assert window._validate(
                {
                    **window._collect(),
                    "assistant": {**good, "enabled": False, "system_prompt": ""},
                }
            ) is True
            _refused(
                {
                    **good,
                    "enabled": False,
                    "system_prompt": "",
                    "system_audio": {**good["system_audio"], "system_prompt": ""},
                },
                "System audio",
                "no system prompt is set",
                window.a_sys_prompt_edit,
            )
            # The two answers whose field is NOT the profile's own box: the
            # base URL is the shared one on the Connection card, and a model
            # that is only missing from the shared field has to be filled in
            # there — an empty per-profile override means "use the shared
            # one", so pointing at the override would name a box whose empty
            # value is correct.
            _refused(
                {**good, "base_url": ""},
                "Microphone dictation",
                "no API base URL is set",
                window.a_url_edit,
            )
            _refused(
                {**good, "base_url": "localhost:11434"},
                "Microphone dictation",
                "must start with http:// or https://",
                window.a_url_edit,
            )
            _refused(
                {**good, "model": ""},
                "Microphone dictation",
                "no model name is set",
                window.a_model_edit,
            )
            _refused(
                {**good, "enabled": False, "model": ""},
                "System audio",
                "no model name is set",
                window.a_model_edit,
            )
        finally:
            _settings_module.Hotkeys, _settings_module.QMessageBox = real_hotkeys, real_box
            window.deleteLater()
            app.processEvents()


def _update_verdict(status: str) -> str:
    """The Updates page's check verdict without its "Checked at HH:MM." stamp.

    Asserts the stamp is there: a verdict left on screen for hours read
    exactly like a fresh one, and the stamp is what tells them apart."""
    import re

    match = re.fullmatch(r"(.+) Checked at \d{2}:\d{2}\.", status)
    assert match, status
    return match.group(1)


def _settings_updates_lists_the_release_history():
    """The Updates page is a release history, not only a list of updates
    (#314): newer releases, then the running build — marked, its changelog on
    screen when nothing is newer — then older ones, ten more per "Show more"
    from the list already fetched.

    Only newer rows can be installed. The installed and older rows show their
    changelog but grey the install button out with their own reason, and
    `_install_selected_update` refuses them too, so no path leads to a
    downgrade. While a download runs the button belongs to it: picking another
    row must not confirm a version the running download would not install.
    A list cut off at the API's page size never claims to be every release.

    Driven through the slots with a fake release list — opening the page would
    start a real check, and the checks never touch the network. The worker
    threads are stood in for by one that never starts, and
    `updater.current_version` and `can_self_update` are too, so the run inside
    the packaged exe (which CAN self-update) sees the same page.
    """
    import threading
    import types

    from listen_to_me import settings_ui as _settings_module
    from listen_to_me import updater
    from listen_to_me.settings_ui import (
        _INSTALL_BUSY_TIP,
        _INSTALL_CHECKING_TIP,
        _INSTALL_OLDER_TIP,
        _INSTALL_RUNNING_TIP,
        _RELEASE_INSTALLED_MARK,
        SettingsWindow,
    )
    from listen_to_me.theme import apply_theme

    class _Unstarted:
        """A worker thread that never runs: no request, nothing to wait on."""

        def __init__(self, target=None, name=None, daemon=None):
            self.target = target

        def start(self):
            pass

    app = _ensure_qapp()
    apply_theme(app)

    def mk(day):
        tag = f"v2026.07.{day:02d}.1"
        return updater.Release(
            tag=tag, name=tag, body=f"Changelog of {tag}",
            published_at=f"2026-07-{day:02d}T00:00:00Z",
            html_url=f"https://github.com/fo0/listen-to-me/releases/tag/{tag}",
            prerelease=False, asset_url="https://github.com/fo0/listen-to-me/a.exe",
            asset_name="a.exe", asset_size=2 * 1024 * 1024,
        )

    # 30 releases, newest first, as fetch_releases hands them over.
    releases = [mk(day) for day in range(30, 0, -1)]
    step = updater.RELEASE_HISTORY_STEP
    real_current, real_self_update = updater.current_version, updater.can_self_update
    real_threading = _settings_module.threading

    def running(day):
        updater.current_version = lambda: (2026, 7, day, 1)

    with tempfile.TemporaryDirectory() as tmp:
        window = SettingsWindow(_StubApp(Path(tmp)))
        opened: list = []
        downloads: list = []
        window._launch_browser = lambda url, what: opened.append(url) or True
        window._start_update_download = downloads.append
        lst, button = window.update_list, window.update_button
        try:
            _settings_module.threading = types.SimpleNamespace(
                Thread=_Unstarted, Event=threading.Event
            )
            updater.can_self_update = lambda: False
            assert window.update_list.accessibleName() == "Release history"
            assert not window.update_more_button.isEnabled()
            assert window.update_more_button.toolTip()

            def labels():
                return [lst.item(row).text() for row in range(lst.count())]

            def marked():
                return [i for i, t in enumerate(labels()) if t.endswith(_RELEASE_INSTALLED_MARK)]

            # Three newer: one step of rows, the running build marked after them.
            running(27)
            window._on_update_check_done(releases)
            assert lst.count() == step, lst.count()
            assert marked() == [3], labels()
            assert _update_verdict(window.update_status.text()) == "3 newer releases available."
            assert window.update_more_hint.text() == f"Showing {step} of 30 releases."
            assert window.update_more_button.isEnabled()
            # The latest is preselected and installable.
            assert lst.currentRow() == 0
            assert "v2026.07.30.1" in window.update_changelog.toPlainText()
            assert button.isEnabled() and button.text() == "Open release page"
            updater.can_self_update = lambda: True
            window._on_release_selected(0)
            assert button.isEnabled() and button.text() == "Download && install…"
            updater.can_self_update = lambda: False
            # The running build: its changelog, nothing to install — not even
            # past the greyed-out button.
            lst.setCurrentRow(3)
            assert "v2026.07.27.1" in window.update_changelog.toPlainText()
            assert not button.isEnabled() and button.toolTip() == _INSTALL_RUNNING_TIP
            window._install_selected_update()
            assert not opened and not downloads, (opened, downloads)
            # An older one: its changelog, and no downgrade — not even past the
            # greyed-out button.
            lst.setCurrentRow(5)
            assert "v2026.07.25.1" in window.update_changelog.toPlainText()
            assert not button.isEnabled() and button.toolTip() == _INSTALL_OLDER_TIP
            window._install_selected_update()
            assert not opened and not downloads, (opened, downloads)
            # A download that ends badly hands the button back to the row the
            # user is on — an older row stays refused.
            window._end_update_download("Download failed: boom")
            assert not button.isEnabled() and button.toolTip() == _INSTALL_OLDER_TIP
            lst.setCurrentRow(1)
            window._end_update_download("Download failed: boom")
            assert button.isEnabled()
            window._install_selected_update()
            assert opened == [releases[1].html_url], opened
            opened.clear()

            # A running download owns the button. Another newer row shows its
            # changelog, but offers no install: the running download is the
            # one that would land, not the version just confirmed.
            SettingsWindow._start_update_download(window, releases[1])
            assert window._update_busy
            assert not button.isEnabled() and button.toolTip() == _INSTALL_BUSY_TIP
            lst.setCurrentRow(2)
            assert "v2026.07.28.1" in window.update_changelog.toPlainText()
            assert not button.isEnabled() and button.toolTip() == _INSTALL_BUSY_TIP
            window._install_selected_update()
            assert not opened and not downloads, (opened, downloads)
            # Once it ends, the button follows the selected row again.
            window._end_update_download("Download cancelled — nothing was installed.")
            assert button.isEnabled() and button.text() == "Open release page"

            # Show more: the next step of older rows, the selection untouched.
            lst.setCurrentRow(5)
            window.update_more_button.click()
            assert lst.count() == 2 * step, lst.count()
            assert lst.currentRow() == 5
            assert "v2026.07.25.1" in window.update_changelog.toPlainText()
            assert window.update_more_hint.text() == f"Showing {2 * step} of 30 releases."
            assert marked() == [3]
            # The last step greys the button out: keyboard focus goes to the
            # list the rows went into, not to whatever follows in Tab order.
            window.show()
            window.update_more_button.setFocus()
            assert window.focusWidget() is window.update_more_button, window.focusWidget()
            window.update_more_button.click()
            assert lst.count() == 30
            assert window.focusWidget() is lst, window.focusWidget()
            assert lst.currentRow() == 5, "focus moved the selection"
            # Everything listed: no more to show, and the button says so.
            assert window.update_more_hint.text() == "Showing all 30 releases."
            assert not window.update_more_button.isEnabled()
            assert window.update_more_button.toolTip()
            window._show_more_releases()
            assert lst.count() == 30

            # A check empties the list and says why the button is out; its
            # result starts over at the default window.
            window._check_updates()
            assert lst.count() == 0 and not window.update_more_button.isEnabled()
            assert not button.isEnabled() and button.toolTip() == _INSTALL_CHECKING_TIP
            window._on_update_check_done(releases)
            assert lst.count() == step and lst.currentRow() == 0

            # GitHub filled its page: older releases exist that were not
            # fetched, so the list never says it holds all of them.
            window._on_update_check_done(releases, False)
            assert window.update_more_hint.text() == f"Showing {step} of the latest 30 releases."
            window.update_more_button.click()
            window.update_more_button.click()
            assert window.update_more_hint.text() == "Showing the latest 30 releases."
            assert not window.update_more_button.isEnabled()
            assert "releases page" in window.update_more_button.toolTip()

            # Nothing newer: the running build is preselected, changelog shown.
            running(30)
            window._on_update_check_done(releases)
            assert _update_verdict(window.update_status.text()) == "You're on the latest version."
            assert lst.count() == step and marked() == [0]
            assert lst.currentRow() == 0
            assert "v2026.07.30.1" in window.update_changelog.toPlainText()
            assert not button.isEnabled() and button.toolTip() == _INSTALL_RUNNING_TIP

            # More newer than a step: all of them, plus the running build.
            running(18)
            window._on_update_check_done(releases)
            assert lst.count() == 13 and marked() == [12], labels()
            assert lst.currentRow() == 0 and button.isEnabled()
            window.update_more_button.click()
            assert lst.count() == 23

            # A dev build: everything is newer, nothing is marked.
            updater.current_version = lambda: updater.parse_version("0.0.0.dev0")
            window._on_update_check_done(releases)
            assert lst.count() == 30 and not marked()
            assert _update_verdict(window.update_status.text()) == "30 newer releases available."
            assert not window.update_more_button.isEnabled()

            # Running a build the list does not carry, nothing newer: older
            # rows only, none marked, the first one shown but not installable.
            updater.current_version = lambda: (2026, 8, 1, 1)
            window._on_update_check_done(releases)
            assert lst.count() == step and not marked()
            assert lst.currentRow() == 0
            assert "v2026.07.30.1" in window.update_changelog.toPlainText()
            assert not button.isEnabled() and button.toolTip() == _INSTALL_OLDER_TIP

            # Nothing published at all.
            window._on_update_check_done([])
            assert lst.count() == 0 and window.update_more_hint.isHidden()
            assert not window.update_more_button.isEnabled()
            assert not button.isEnabled() and "nothing to install" in button.toolTip()
        finally:
            updater.current_version, updater.can_self_update = real_current, real_self_update
            _settings_module.threading = real_threading
            window.deleteLater()
            app.processEvents()


def _home_stat_cards_are_buttons():
    """The Home page's at-a-glance cards are buttons to a screen reader — and
    still look and act like the cards they were (#423).

    A card took focus and opened its Settings page on Space, Enter and a
    click, but it was a QFrame, and Qt picks the accessible interface by the
    widget's class: role "Border", one action, "Set Focus". A screen reader
    announced a frame and offered nothing to press (WCAG 4.1.2). The card is
    a QAbstractButton now, which is what makes Qt report "Button" with a
    "Press" action — asserted here on the real Home page, by pressing each
    card through that interface.

    The interface has to stay Qt's own. The other route to the same role, a
    Python QAccessibleWidget returned from a QAccessible.installFactory
    callback, was measured for #423: PySide's factory glue keeps a reference
    to every interface it hands out until the application quits (900 of 900
    still alive after their widgets were destroyed) and never transfers
    ownership, so that Qt's cache deletes an object Python still owns. That
    ran clean here only because of how shiboken invalidates the wrapper — not
    something to rest a native object's lifetime on. Hence the ownership
    assertion, and a round of cards built, pressed and destroyed while their
    interface is cached, which must leave nothing behind.

    The look is compared against a twin: the frame the card used to be, same
    property, same contents. A button class draws nothing by itself and keeps
    no border inset, so both are restated in _StatCard — and the style rule
    has to name both classes, because the Recent transcripts panel is still a
    frame wearing it. The twins are never shown: a hidden widget is neither
    hovered nor focused, wherever the pointer of the machine running this
    happens to be. The focus ring needs a window that really took the focus,
    which a build machine may refuse; the check says so instead of failing.
    """
    import gc
    import time
    import weakref

    import shiboken6
    from PySide6.QtCore import QEvent, Qt
    from PySide6.QtGui import QAccessible, QColor, QKeyEvent
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QVBoxLayout, QWidget

    from listen_to_me.home_page import _StatCard
    from listen_to_me.settings_ui import SettingsWindow
    from listen_to_me.theme import ACCENT, apply_theme

    app = _ensure_qapp()
    apply_theme(app)

    def _button_interface(card):
        iface = QAccessible.queryAccessibleInterface(card)
        assert iface is not None, "stat card has no accessible interface"
        assert iface.role() == QAccessible.Role.Button, iface.role()
        assert not shiboken6.createdByPython(iface), "the card's interface is a Python object"
        assert not shiboken6.ownedByPython(iface), "Python owns the card's interface"
        actions = iface.actionInterface()
        assert actions is not None, "stat card offers no actions"
        assert actions.pressAction() in actions.actionNames(), actions.actionNames()
        return iface, actions

    def _until(done) -> bool:
        # QAccessibleButton presses through animateClick(): clicked follows
        # about 100 ms later, off a timer.
        deadline = time.monotonic() + 3.0
        while not done() and time.monotonic() < deadline:
            QTest.qWait(10)
        return done()

    # --- role, name, description and Press, on the real Home page ----------
    with tempfile.TemporaryDirectory() as tmp:
        window = SettingsWindow(_StubApp(Path(tmp)))
        try:
            home = window.home
            targets = (
                (home.card_model, "Engine"),
                (home.card_language, "Engine"),
                (home.card_mic, "Audio"),
            )
            for card, page in targets:
                window._show_page("Home")
                iface, actions = _button_interface(card)
                # The explicit name wins over an (empty) button text, and its
                # "&" is not eaten as a mnemonic marker.
                name = iface.text(QAccessible.Text.Name)
                assert name and name == card.accessibleName(), name
                described = iface.text(QAccessible.Text.Description)
                assert described and described == card.accessibleDescription(), described
                actions.doAction(actions.pressAction())
                assert _until(lambda: window.nav.currentRow() == window._nav_row[page]), (
                    f"Press on {name!r} did not open {page}"
                )
                del iface, actions
            assert home.card_model.accessibleName() == "Engine & model — open in Settings"

            # Still the card it was for the keyboard: Enter and Space are
            # asserted in "Qt UI construction"; every other key goes on to the
            # page (the arrow keys scroll it) instead of moving the focus the
            # way QAbstractButton's own handler would.
            for key in (Qt.Key.Key_Down, Qt.Key.Key_Up, Qt.Key.Key_Left, Qt.Key.Key_Right):
                event = QKeyEvent(QEvent.Type.KeyPress, key, Qt.KeyboardModifier.NoModifier)
                home.card_mic.keyPressEvent(event)
                assert not event.isAccepted(), f"the card swallows {key}"

            # The focus ring, where this machine lets the window take focus.
            window._show_page("Home")
            window.show()
            window.activateWindow()
            card = home.card_mic
            card.setFocus(Qt.FocusReason.TabFocusReason)
            app.processEvents()
            ring_note = ""
            if card.hasFocus():
                image = card.grab().toImage()
                ring = image.pixelColor(image.width() // 2, 0)
                assert ring == QColor(ACCENT), f"focused card is ringed {ring.name()}"
            else:
                ring_note = "focus ring not rendered: the window could not take the focus here"
            window.hide()
        finally:
            _delete_now(app, window)

    # --- the look: identical to the frame it replaces ------------------------
    def _fill(box, title: str, value: str, detail: str) -> None:
        for text, role in ((title.upper(), "cardTitle"), (value, "cardValue"), (detail, "hint")):
            label = QLabel(text)
            label.setProperty("role", role)
            label.setWordWrap(role != "cardTitle")
            box.addWidget(label)
        box.addStretch(1)

    title, value, detail = "Microphone", "System default", "max. 300 s per recording"
    host = QWidget()
    row = QHBoxLayout(host)
    row.setSpacing(10)
    frame = QFrame()
    frame.setProperty("card", "stat")
    frame_box = QVBoxLayout(frame)
    frame_box.setContentsMargins(14, 12, 14, 12)
    frame_box.setSpacing(4)
    _fill(frame_box, title, value, detail)
    card = _StatCard(title, lambda: None)
    card.value.setText(value)
    card.detail.setText(detail)
    for widget in (frame, card):
        widget.setToolTip("Click to change this in Settings.")
        row.addWidget(widget, 1)
    try:
        for width in (640, 420):  # the detail line wraps at the narrow one
            host.resize(width, 180)
            frame_image, card_image = frame.grab().toImage(), card.grab().toImage()
            assert frame.size() == card.size(), (frame.size(), card.size())
            assert frame.sizeHint() == card.sizeHint(), (frame.sizeHint(), card.sizeHint())
            assert frame.minimumSizeHint() == card.minimumSizeHint()
            assert frame.contentsRect() == card.contentsRect()
            frame_labels = [label.geometry() for label in frame.findChildren(QLabel)]
            card_labels = [label.geometry() for label in card.findChildren(QLabel)]
            assert frame_labels == card_labels, (frame_labels, card_labels)
            assert card_image == frame_image, (
                f"the card no longer renders like its frame at {width}px"
            )
            # …and the twin itself is styled: equal renders of two unstyled
            # widgets would pass the line above on nothing.
            middle = card_image.width() // 2
            assert card_image.pixelColor(middle, 0) != card_image.pixelColor(middle, 4), (
                "the card draws no border"
            )
    finally:
        _delete_now(app, host)

    # --- lifetime: build, press, destroy with the interface cached -----------
    opened: list[int] = []
    cards = []
    for index in range(24):
        card = _StatCard("Language", lambda index=index: opened.append(index))
        card.value.setText("Auto-detect")
        card.sync_accessible_description()
        cards.append(weakref.ref(card))
        iface, actions = _button_interface(card)
        actions.doAction(actions.pressAction())
        if index % 2:
            # Wait for the press; otherwise the card dies with it pending.
            assert _until(lambda: opened and opened[-1] == index), index
        del iface, actions
        gc.collect()
        # Python dropped its reference; Qt's cached interface is still there.
        again = QAccessible.queryAccessibleInterface(card)
        assert again.role() == QAccessible.Role.Button
        del again
        _delete_now(app, card)
        del card
        gc.collect()
    QTest.qWait(150)  # any press still pending would land on a dead card now
    gc.collect()
    alive = sum(1 for ref in cards if ref() is not None)
    assert not alive, f"{alive} of {len(cards)} destroyed cards are still referenced"
    assert opened == [index for index in range(24) if index % 2], opened
    return ring_note


def _hero_and_icon_contrast():
    """Hero hint text and light-mode microphone icons meet WCAG contrast, and
    the system-audio badge alters the rendered icon (#471)."""
    from listen_to_me import icons, theme

    hero_hint = "#eef1ff"
    assert hero_hint in theme._qss(theme._LIGHT), "heroHint colour missing from stylesheet"
    for stop_name, stop_color in (("HERO_START", theme.HERO_START), ("HERO_END", theme.HERO_END)):
        ratio = _contrast(hero_hint, stop_color)
        assert ratio >= 4.5, f"heroHint vs {stop_name} ({stop_color}): {ratio:.2f}:1"

    light_sidebar = theme._LIGHT["sidebar"]
    light_taskbar = "#f3f3f3"
    assert light_sidebar == "#eceff5", light_sidebar
    for state in ("idle", "app", "processing"):
        img = icons.mic_image(state, size=64, light_bg=True)
        r, g, b, a = img.getpixel((32, 22))
        assert a == 255, f"expected opaque mic capsule for {state!r}, got alpha={a}"
        rendered = f"#{r:02x}{g:02x}{b:02x}"
        for surface_name, surface in (("light sidebar", light_sidebar), ("light taskbar", light_taskbar)):
            ratio = _contrast(rendered, surface)
            assert ratio >= 3.0, f"mic_image({state!r}, light_bg=True) {rendered} vs {surface_name}: {ratio:.2f}:1"

    for light_bg in (False, True):
        plain = icons.mic_image("recording", size=64, light_bg=light_bg)
        badged = icons.mic_image("recording", size=64, light_bg=light_bg, badge="system")
        assert badged.tobytes() != plain.tobytes(), f"system badge did not change pixels (light_bg={light_bg})"


def _bundled_changelog_parser():
    """Bundled CHANGELOG.md parses cleanly, strips release boilerplate, caps
    summaries at 5 items, and escapes HTML in rendered output (#471)."""
    from listen_to_me import changelog

    text = changelog.changelog_text()
    assert text.strip(), "bundled CHANGELOG.md is empty or missing"

    sections = changelog.parse_changelog()
    assert sections and any(s.entries for s in sections), "parse_changelog() found no entries"

    heading, highlights = changelog.latest_highlights(limit=5)
    assert heading, "latest_highlights() returned an empty heading"
    assert 1 <= len(highlights) <= 5, len(highlights)

    release_body = "\n".join(
        [
            "Portable single-file Windows build — download `ListenToMe-v9.9.9.exe`, "
            "lives in the system tray; no installation required.",
            "> Windows SmartScreen may warn on first run — click More info → Run anyway.",
            "",
            "### Changes",
            "- **Feature one** — crisp details (1234567)",
            "- **Feature two** — second item (89abcdef)",
            "- **Feature three** — third item",
            "- **Feature four** — fourth item",
            "- **Feature five** — fifth item",
            "- **Feature six** — sixth item should be capped",
            "- **Feature seven** — seventh item should be capped",
        ]
    )
    bullets = changelog.extract_release_bullets(release_body, limit=5)
    assert len(bullets) == 5, bullets
    joined = " ".join(bullets).lower()
    assert "smartscreen" not in joined and "portable single-file" not in joined, bullets
    assert "run anyway" not in joined and "1234567" not in joined, bullets

    unsafe = [
        changelog.ChangelogSection(
            version="v1.0.0 <script>alert(1)</script>",
            date="2026-12-07",
            entries=(
                changelog.ChangelogEntry(
                    category="Added <script>x</script>",
                    title="Safe <script>title</script>",
                    detail="Detail <script>body</script>",
                ),
            ),
        )
    ]
    rendered = changelog.changelog_html(unsafe)
    assert "<script>" not in rendered.lower(), rendered
    assert "&lt;script&gt;" in rendered, rendered


def _info_button_and_hotkey_dialog():
    """InfoButton is keyboard-focusable with accessibility metadata and clean
    recolor(); HotkeyCaptureDialog wraps its display, has >= 400 px width, and
    explains its disabled OK button via tooltip (#471)."""
    from PySide6.QtCore import Qt

    from listen_to_me import theme, widgets

    app = _ensure_qapp()
    theme.apply_theme(app)

    btn = widgets.InfoButton("Explains this setting.", accessible_name="About sample option")
    try:
        assert btn.focusPolicy() != Qt.FocusPolicy.NoFocus, btn.focusPolicy()
        assert btn.accessibleName() == "About sample option", btn.accessibleName()
        assert btn.accessibleDescription() == "Explains this setting.", btn.accessibleDescription()
        assert btn.toolTip() == "Explains this setting.", btn.toolTip()
        btn.recolor()
        assert not btn.icon().isNull(), "InfoButton icon is null after recolor()"
    finally:
        _delete_now(app, btn)

    # Every (i) button in Settings names the option it explains: none falls
    # back to the generic "More information", and no two share a name.
    from listen_to_me.settings_ui import SettingsWindow

    with tempfile.TemporaryDirectory() as tmp:
        window = SettingsWindow(_StubApp(Path(tmp)))
        try:
            names = [b.accessibleName() for b in window.findChildren(widgets.InfoButton)]
            assert names and "More information" not in names, names
            assert len(names) == len(set(names)), names
        finally:
            _delete_now(app, window)

    dlg = widgets.HotkeyCaptureDialog()
    try:
        assert dlg._display.wordWrap() is True, "HotkeyCaptureDialog._display is not word-wrapped"
        assert dlg.minimumWidth() >= 400, dlg.minimumWidth()
        assert not dlg._ok_button.isEnabled(), "OK button should start disabled"
        assert dlg._ok_button.toolTip().strip(), "disabled OK button has no tooltip"
    finally:
        _delete_now(app, dlg)


def _settings_search_popup_and_disambiguation():
    """SettingsSearch widens its completer popup to >= 400 px and disambiguates
    duplicate labels on the same page so neither Audio max-length setting is
    dropped (#471)."""
    from listen_to_me import theme
    from listen_to_me.settings_ui import SettingsWindow

    app = _ensure_qapp()
    theme.apply_theme(app)

    with tempfile.TemporaryDirectory() as tmp:
        window = SettingsWindow(_StubApp(Path(tmp)))
        try:
            popup = window.settings_search.completer.popup()
            assert popup.minimumWidth() >= 400, popup.minimumWidth()

            window.settings_search.refresh()
            audio_max = [
                key
                for key in window.settings_search._index
                if "Max recording length (s)" in key and key.endswith("Audio")
            ]
            assert len(audio_max) == 2, f"expected 2 Audio max-length entries, got {audio_max}"
            lowered = [k.lower() for k in audio_max]
            assert any("microphone" in k for k in lowered), audio_max
            assert any("system audio" in k for k in lowered), audio_max
            targets = {window.settings_search._index[k][1] for k in audio_max}
            assert len(targets) == 2, "duplicate Audio max-length entries point to the same widget"
        finally:
            _delete_now(app, window)


def _home_whats_new_and_persistent_update_state():
    """Home What's New dialog, processing-state cancel button, and
    App.record_update_check() propagation across app, tray, sidebar badge,
    Home alert bar, and Updates banner without a network call (#471)."""
    from PySide6.QtCore import QRect
    from PySide6.QtWidgets import QLabel

    from listen_to_me import theme, tray as tray_module, updater
    from listen_to_me.app import App
    from listen_to_me.settings_ui import SettingsWindow
    from listen_to_me.whats_new_dialog import WhatsNewDialog

    app = _ensure_qapp()
    theme.apply_theme(app)

    with tempfile.TemporaryDirectory() as tmp:
        stub = _StubApp(Path(tmp))
        stub.available_update = None
        stub.available_releases = []
        stub.update_checked_at = ""
        stub.tray = None
        stub._settings_window = None
        stub.record_update_check = App.record_update_check.__get__(stub, type(stub))

        tray = tray_module.Tray(stub)
        tray.start()
        stub.tray = tray
        window = SettingsWindow(stub)
        stub._settings_window = window
        try:
            home = window.home
            assert home.whats_new_button is not None and home.whats_new_button.text().strip()

            dlg = WhatsNewDialog(window)
            try:
                bullets = [
                    lbl for lbl in dlg.findChildren(QLabel) if lbl.text().startswith("• ")
                ]
                assert 1 <= len(bullets) <= 5, len(bullets)
                # Expanding the full changelog grows the dialog, but never
                # past the height the screen has to offer (a 1600×900 laptop
                # at 150 %: ~570 px — the offscreen screen is far taller).
                class _ShortScreen:
                    def availableGeometry(self):
                        return QRect(0, 0, 1067, 540)

                dlg.screen = lambda: _ShortScreen()
                dlg.show()
                dlg.move(0, 300)  # low on the screen: growing has to move it up
                app.processEvents()  # the frame margins are known once it is up
                dlg._toggle_full_changelog()
                assert not dlg.full_browser.isHidden(), "full changelog stayed hidden"
                frame = dlg.frameGeometry()
                assert frame.height() <= 540, frame
                assert frame.top() >= 0 and frame.bottom() <= 539, frame
                # The keyboard lands in the history it just opened, and is
                # back on the toggle once it collapses.
                assert dlg.focusWidget() is dlg.full_browser, dlg.focusWidget()
                dlg._toggle_full_changelog()
                assert dlg.full_browser.isHidden(), "full changelog stayed open"
                assert dlg.focusWidget() is dlg.toggle_button, dlg.focusWidget()
            finally:
                _delete_now(app, dlg)

            home.set_state("processing")
            assert not home.cancel_button.isHidden(), "cancel_button hidden during processing"
            assert home.cancel_button.text() == "Don't insert", home.cancel_button.text()
            home.set_state("idle")
            assert home.cancel_button.isHidden(), "cancel_button should hide when idle"

            # Use a CalVer tag strictly newer than any stamped release build
            # (desktop-release.yml stamps YYYY.MM.DD.<run>, so "v99.0.0" is
            # older than a real Windows exe's "2026.12.07.N" version).
            future_tag = "v9999.12.31.1"
            release = updater.Release(
                tag=future_tag,
                name=future_tag,
                body="- Faster local transcription\n- Higher contrast light icons",
                published_at="9999-12-31T00:00:00Z",
                html_url=f"https://github.com/fo0/listen-to-me/releases/tag/{future_tag}",
                prerelease=False,
                asset_url=f"https://github.com/fo0/listen-to-me/releases/download/{future_tag}/ListenToMe-{future_tag}.exe",
                asset_name=f"ListenToMe-{future_tag}.exe",
                asset_size=123_456,
            )
            stub.record_update_check([release], checked_at="12:34")

            assert stub.available_update is release, stub.available_update
            assert tray._act_updates is not None
            assert tray._act_updates.text().startswith(f"Update available ({future_tag})"), (
                tray._act_updates.text()
            )
            nav_item = window.nav.item(window._nav_row["Updates"])
            assert nav_item is not None and "•" in nav_item.text(), nav_item.text()
            assert future_tag in nav_item.toolTip(), nav_item.toolTip()
            assert not home._alert_bar.isHidden(), "Home alert bar stayed hidden"
            assert home._alert_action.text() == "Review && update", home._alert_action.text()
            assert future_tag in home._alert_label.text(), home._alert_label.text()
            # The action button carries the alert it belongs to for a screen reader.
            voiced = home._alert_action.accessibleDescription()
            assert voiced.startswith(f"{home._alert_label.text()}. "), voiced
            assert voiced.endswith(home._alert_action.toolTip()), voiced
            assert window._updates_auto_checked is True, "Updates page would re-query network"
            assert future_tag in window.update_banner_title.text(), window.update_banner_title.text()
        finally:
            _delete_now(app, window)
            tray.stop()


def _help_categorization_and_deep_linking():
    """Help topics cover all 4 categories (>= 18 topics), the Help browser has
    no noisy tooltip, and show_help_page('system-audio') switches to Help and
    syncs help_topic_combo (#471)."""
    from listen_to_me import help_content, theme
    from listen_to_me.settings_ui import SettingsWindow

    choices = help_content.help_topic_choices()
    assert len(choices) >= 18, len(choices)
    categories = {label.split(": ", 1)[0] for _topic_id, label in choices}
    expected = {"Quick Reference", "Engines & Hardware", "Features", "Troubleshooting"}
    assert expected <= categories, f"missing help categories: {expected - categories}"

    app = _ensure_qapp()
    theme.apply_theme(app)

    with tempfile.TemporaryDirectory() as tmp:
        window = SettingsWindow(_StubApp(Path(tmp)))
        try:
            assert window._help_browser.toolTip() == "", window._help_browser.toolTip()
            window.show_help_page("system-audio")
            assert window.nav.currentRow() == window._nav_row["Help"], window.nav.currentRow()
            assert window.help_topic_combo.currentData() == "system-audio", (
                window.help_topic_combo.currentData()
            )
        finally:
            _delete_now(app, window)


def _overlay_live_preview_line_cap():
    """Overlay.show_live() caps a 40-line live input so the bubble stays
    within the screen's available height (#471)."""
    from listen_to_me.overlay import Overlay, _LIVE_MAX_LINES

    _ensure_qapp()

    with tempfile.TemporaryDirectory() as tmp:
        overlay = Overlay(_StubApp(Path(tmp)))
        try:
            overlay.set_visible(True)
            geo = overlay._screen_geometry()
            lines = [f"Live line {i:02d}" for i in range(1, 41)]
            overlay.show_live("\n".join(lines))
            shown = overlay.bubble._label.text()
            assert shown.startswith("…"), shown
            assert len(shown.splitlines()) <= _LIVE_MAX_LINES, len(shown.splitlines())
            assert lines[-1] in shown, shown
            assert overlay.bubble.height() <= geo.height(), (
                f"live bubble {overlay.bubble.height()} px > screen {geo.height()} px"
            )
        finally:
            overlay.destroy()


# --------------------------------------------------------------- runners


def _report(lines: list[str], ok: bool) -> int:
    report = "\n".join(lines) + f"\n\nRESULT: {'PASS' if ok else 'FAIL'}\n"
    log_path = Path(tempfile.gettempdir()) / "listen-to-me-selftest.log"
    try:
        log_path.write_text(report, encoding="utf-8")
    except Exception:
        pass
    try:
        print(report)
    except Exception:
        pass
    return 0 if ok else 1


def _run_checks(checks, imports=()) -> int:
    lines: list[str] = []
    ok = True

    def check(name, fn):
        nonlocal ok
        try:
            # A check may return a string to have it land in the report: that
            # is how a check that could not mean anything here (no
            # sounddevice, not Windows) says so instead of reading as a plain
            # OK, and how one worth a value — the PortAudio version the exe
            # loaded — puts it where the release log is read. Anything else a
            # check returns is ignored; the import probes below return modules.
            note = fn()
            suffix = f" — {note}" if isinstance(note, str) and note else ""
            lines.append(f"OK   {name}{suffix}")
        except Exception:
            ok = False
            lines.append(f"FAIL {name}\n{traceback.format_exc()}")

    for name, fn in checks:
        check(name, fn)
    for module in imports:
        check(f"import {module}", lambda m=module: __import__(m))
    return _report(lines, ok)


# Light checks need only PySide6 + Pillow — safe on a headless Linux CI runner.
# pynput is deliberately excluded: importing it needs an X display, which the
# offscreen CI job doesn't have. It's covered by the full run() on Windows.
_LIGHT_CHECKS = [
    ("config roundtrip", _config_roundtrip),
    ("config defaults", _config_defaults),
    ("config survives corrupt sections", _config_survives_corrupt_sections),
    ("config survives a scalar source section", _config_survives_a_scalar_source_section),
    ("config guards scalar types", _config_guards_scalar_types),
    ("config beep cue is held to known values", _config_beep_cue_is_held_to_known_values),
    ("sounds render valid scaled cached WAVs", _sounds_render_valid_scaled_cached_wavs),
    ("config read failure never costs the file", _config_read_failure_never_costs_the_file),
    ("config factory reset", _config_factory_reset),
    ("history normalizes entries", _history_normalizes_entries),
    ("history latest transcript", _history_latest_transcript),
    ("copy last transcript says why there is nothing",
     _copy_last_transcript_says_why_there_is_nothing),
    ("history search matching", _history_search_matching),
    ("history search matches the date", _history_search_matches_the_date),
    ("history search takes phrases and exclusions", _history_search_takes_phrases_and_exclusions),
    ("history preview cuts long transcripts", _history_preview_cuts_long_transcripts),
    ("history deletes one entry", _history_delete_one_entry),
    ("history deletes transcripts by age", _history_deletes_transcripts_by_age),
    ("history refuses to overwrite an unreadable file",
     _history_refuses_to_overwrite_an_unreadable_file),
    ("history export format", _history_export_format),
    ("history export opens in a real folder", _history_export_start_path),
    ("history clear names what it deletes", _history_clear_prompt),
    ("history inserts a retried take where it was recorded",
     _history_inserts_a_retried_take_where_it_was_recorded),
    ("failed takes are kept for a retry", _failed_takes_are_kept_for_a_retry),
    ("failed takes stay on this machine", _failed_takes_stay_on_this_machine),
    ("CLI flags", _cli_flags),
    ("recording length warning", _recording_length_warning),
    ("take is warned about its own cap", _take_is_warned_about_its_own_cap),
    ("recorder cap can be extended", _recorder_cap_can_be_extended),
    ("heads-up click keeps the take going", _heads_up_click_keeps_the_take_going),
    (
        "system-audio transcript can go to the clipboard",
        _system_audio_transcript_can_go_to_the_clipboard,
    ),
    ("text replacements", _text_replacements),
    ("replacement rules report what was skipped", _replacement_rules_report_what_was_skipped),
    ("replacement rules can be tried", _replacement_rules_can_be_tried),
    ("filler filter drops a silent take", _filler_filter_drops_a_silent_take),
    ("filler phrases report what was skipped", _filler_phrases_report_what_was_skipped),
    ("filler take inserts nothing", _filler_take_inserts_nothing),
    ("implausible take inserts nothing", _implausible_take_inserts_nothing),
    ("withheld transcript is not inserted", _withheld_transcript_is_not_inserted),
    ("failed take is kept and retried", _failed_take_is_kept_and_retried),
    ("notifications lead to the place they name", _notifications_lead_to_the_place_they_name),
    ("hiding the icon says where it comes back", _hiding_the_icon_says_where_it_comes_back),
    ("the parsers bound the lines they walk", _the_parsers_bound_the_lines_they_walk),
    ("missing microphone falls back", _missing_microphone_falls_back),
    ("loopback device is ranked and resolved", _loopback_device_is_ranked_and_resolved),
    ("PortAudio DLL path is prepended only in a frozen bundle", _portaudio_path_prepend),
    ("the bundled PortAudio can be switched off", _bundled_portaudio_can_be_switched_off),
    ("outputs are counted once per device, not once per host API",
     _portaudio_counts_one_entry_per_output),
    ("the recording path asks PortAudio nothing", _recording_path_asks_portaudio_nothing),
    ("assistant failure is actionable", _assistant_failure_is_actionable),
    ("empty transcript names the microphone", _empty_transcript_names_the_microphone),
    ("microphone silence is reported while recording",
     _microphone_silence_is_reported_while_recording),
    ("quit asks while a take would be lost", _quit_asks_while_a_take_would_be_lost),
    ("silence stops a toggle take", _silence_stops_a_toggle_take),
    ("no-speech report names its own source", _no_speech_report_names_its_own_source),
    ("recorder events carry their take", _recorder_events_carry_their_take),
    ("a modifier-only toggle hotkey fires on a clean release",
     _hotkey_modifier_only_toggle),
    ("hotkeys route to their own source", _hotkeys_route_to_their_own_source),
    ("an unknown source is logged, not answered silently",
     _an_unknown_source_is_logged_not_answered_silently),
    ("assistant config is checked", _assistant_config_is_checked),
    ("assistant profiles follow the source", _assistant_profiles_follow_the_source),
    ("assistant destination names where a recording goes",
     _assistant_destination_names_where_a_recording_goes),
    ("assistant API key can be shown", _assistant_api_key_can_be_shown),
    ("assistant connection fields show their shape",
     _assistant_connection_fields_show_their_shape),
    ("recorder start failure resets", _recorder_start_failure_resets),
    ("injector paste fallback", _injector_paste_falls_back_to_typing),
    ("injector clipboard policy", _injector_clipboard_policy),
    ("append space spaces consecutive takes", _append_space_spaces_consecutive_takes),
    ("drop final period reaches only the cursor", _drop_final_period_reaches_only_the_cursor),
    ("history word becomes a replacement rule", _history_word_becomes_replacement_rule),
    ("clipboard copy is announced", _clipboard_copy_is_announced),
    ("copy button reports a failure", _copy_button_reports_failure),
    ("theme scrollbar contrast", _theme_scrollbar_contrast),
    ("theme accent text contrast", _theme_accent_text_contrast),
    ("theme assets stay out of shared temp", _theme_assets_stay_out_of_shared_temp),
    ("mute integrations no-op", _integrations_noop),
    ("only a microphone take mutes other apps", _only_a_microphone_take_mutes_other_apps),
    ("mute keybind uses virtual keys", _mute_keybind_uses_virtual_keys),
    ("mute keybind waits for the hotkey", _mute_keybind_waits_for_the_hotkey),
    ("mute keybind survives a superseded stop", _mute_keybind_survives_a_superseded_stop),
    ("mute keybind worker failure is logged", _mute_keybind_worker_failure_is_logged),
    ("mute presets are usable", _mute_presets_are_usable),
    ("mute targets are validated", _mute_targets_are_validated),
    ("mute keybind hold-mode guard", _mute_keybind_hold_mode_guard),
    ("injector waits for quiet modifiers", _injector_waits_for_quiet_modifiers),
    ("config redacts secrets in warnings", _config_redacts_secrets_in_warnings),
    ("config clamps out-of-range values", _config_clamps_out_of_range_values),
    ("updater caps the download size", _updater_caps_the_download_size),
    ("recorder counts dropped buffers", _recorder_counts_dropped_buffers),
    ("single-instance guard", _single_instance_guard),
    ("activation port is exclusive", _activation_port_is_exclusive),
    ("activation socket failure degrades", _activation_socket_failure_degrades),
    ("activation handshake has a deadline", _activation_handshake_has_a_deadline),
    ("live typing logic", _live_typing_logic),
    ("icon render", _icon_render),
    ("key picker key mapping", _key_mapping),
    ("autostart entry refresh", _autostart_refresh),
    ("autostart reports a failed registration", _autostart_reporting),
    ("updater version logic", _updater_logic),
    ("updater release history window", _updater_release_history_window),
    ("updater follows the insecure-SSL switch", _updater_follows_insecure_ssl_switch),
    ("insecure SSL switch", _insecure_ssl_switch),
    ("insecure SSL huggingface httpx API", _insecure_ssl_hub_httpx),
    ("std stream stub (windowed build)", _std_stream_stub),
    ("download progress logic", _download_progress_logic),
    ("transcriber cache probe", _transcriber_cache_probe),
    ("CUDA error detection", _cuda_error_detection),
    ("transcriber CPU fallback", _transcriber_cpu_fallback),
    ("compute type resolution", _compute_type_resolution),
    ("model unload frees and reports", _model_unload),
    ("model unload covers the settings diagnostics", _model_unload_covers_settings_diagnostics),
    ("foreign-script runs are stripped", _hallucination_script_filter),
    ("segment drop reasons", _hallucination_segment_drop_reason),
    ("whisper decode carries the hallucination guards", _whisper_decode_guards),
    ("whisper gets the prompt tail it reads", _whisper_prompt_window),
    ("implausible transcripts are named", _hallucination_implausible_reason),
    ("prompt tail fits the window", _hallucination_prompt_tail),
    ("speech bounds", _hallucination_speech_bounds),
    ("openvino pipeline properties", _openvino_pipeline_properties),
    ("openvino backend logic", _openvino_backend_logic),
    ("openvino decode carries the hallucination guards", _openvino_decode_guards),
    ("parakeet backend logic", _parakeet_backend_logic),
    ("parakeet model registry", _parakeet_model_registry),
    ("CPU threads resolution", _cpu_threads_resolution),
    ("diagnostics engine", _diagnostics_engine),
    ("hardware/status probes", _hardware_probes),
    ("engine recommendation matrix", _engine_recommendation_matrix),
    ("engine recommendation reads the probe", _engine_recommendation_reads_the_probe),
    ("engine recommendation optimizes for the chosen device", _engine_recommendation_targets),
    ("engine recommendation weighs focus and live typing", _engine_recommendation_focus_and_live_typing),
    ("help content renders", _help_content_renders),
    ("help page find", _help_page_find),
    ("escape clears a search field", _escape_clears_a_search_field),
    ("Qt icon conversion", _qt_icons),
    ("clipboard copy falls back to Qt", _clipboard_copy_falls_back_to_qt),
    ("glyph icons render", _glyph_icons),
    ("keyboard focus stays visible", _theme_focus_visible),
    ("disabled buttons look disabled", _theme_disabled_visible),
    ("voice mic widget", _voice_mic_widget),
    ("overlay position is anchored to its monitor", _overlay_position_is_anchored_to_its_monitor),
    ("overlay icon size follows the setting", _overlay_icon_size_follows_the_setting),
    ("overlay preview anchor places the bubble", _overlay_preview_anchor_places_the_bubble),
    ("overlay preview follows the pointer", _overlay_preview_follows_the_pointer),
    ("overlay bubble caps a long transcript", _overlay_bubble_caps_a_long_transcript),
    ("the poll ticks the cursor preview", _the_poll_ticks_the_cursor_preview),
    ("the take starts the preview its anchor needs", _the_take_starts_the_preview_its_anchor_needs),
    ("overlay preview anchor round-trips", _overlay_preview_anchor_round_trips),
    ("overlay counts the recording time", _overlay_counts_the_recording_time),
    ("overlay lists recent transcripts", _overlay_lists_recent_transcripts),
    ("overlay menu follows the state", _overlay_menu_follows_the_state),
    ("tray names the hotkey", _tray_names_the_hotkey),
    ("tray notification click is forwarded", _tray_notification_click_is_forwarded),
    ("settings window reopens as it was left", _settings_window_reopens_as_it_was_left),
    ("settings can be found by name", _settings_can_be_found_by_name),
    ("settings pages step with Ctrl+Tab", _settings_pages_step_with_ctrl_tab),
    ("settings search takes Ctrl+F", _settings_search_takes_ctrl_f),
    ("tray counts the recording time", _tray_counts_the_recording_time),
    ("transcription is counted", _transcription_is_counted),
    ("too short take explains hold mode", _too_short_take_explains_hold_mode),
    ("tray lists recent transcripts", _tray_lists_recent_transcripts),
    ("hotkey pause is visible and temporary", _hotkey_pause_is_visible_and_temporary),
    ("tray click opens the window", _tray_click_opens_the_window),
    ("the log file can be reached", _the_log_file_can_be_reached),
    ("tray switches the dictation language", _tray_switches_the_dictation_language),
    ("tray switches the microphone", _tray_switches_the_microphone),
    ("tray switches the assistant", _tray_switches_the_assistant),
    ("floating icon switch reaches open settings", _icon_switch_reaches_open_settings),
    ("assistant rewrite keeps the original", _assistant_rewrite_keeps_the_original),
    ("tray survives a missing notification area", _tray_survives_a_missing_notification_area),
    ("source-aware controls stop their take", _source_aware_controls_stop_their_take),
    ("surfaces name an unreadable history", _surfaces_name_an_unreadable_history),
    ("history page lists a failed take", _history_page_lists_a_failed_take),
    ("settings window edits the new options", _settings_window_edits_the_new_options),
    ("settings engine offers the Parakeet model and CPU threads",
     _settings_engine_offers_the_parakeet_model_and_cpu_threads),
    ("settings names a prompt beyond the window", _settings_prompt_window_hint),
    ("settings engine auto-configures for this PC",
     _settings_engine_auto_configures_for_this_pc),
    ("microphone test widget", _microphone_test_widget),
    ("settings audio tests the microphone through the widget",
     _settings_audio_tests_the_microphone_through_the_widget),
    ("setup wizard recommends the engine for this PC",
     _setup_wizard_recommends_the_engine_for_this_pc),
    ("app disposes the setup wizard", _app_disposes_the_setup_wizard),
    ("wizard hotkey error follows the field", _wizard_hotkey_error_follows_the_field),
    ("wizard asks before dropping choices", _wizard_asks_before_dropping_choices),
    ("system audio picker reads as an output picker",
     _system_audio_picker_reads_as_an_output_picker),
    ("system audio hint names the outputs it cannot record",
     _system_audio_hint_names_the_outputs_it_cannot_record),
    ("save refuses an assistant profile with no prompt",
     _save_refuses_an_assistant_profile_with_no_prompt),
    ("saved empty prompt shows what was stored", _saved_empty_prompt_shows_what_was_stored),
    ("settings updates lists the release history",
     _settings_updates_lists_the_release_history),
    ("home stat cards are buttons to a screen reader", _home_stat_cards_are_buttons),
    ("hero and light/dark icon contrast", _hero_and_icon_contrast),
    ("bundled changelog parser", _bundled_changelog_parser),
    ("info button and hotkey capture dialog", _info_button_and_hotkey_dialog),
    ("settings search popup and duplicate disambiguation",
     _settings_search_popup_and_disambiguation),
    ("home what's new and persistent update state",
     _home_whats_new_and_persistent_update_state),
    ("help categorization and deep-linking", _help_categorization_and_deep_linking),
    ("overlay live preview line cap", _overlay_live_preview_line_cap),
    ("Qt UI construction", _gui_construction),
]

def _insecure_hub_client_builds():
    """The insecure/default clients for huggingface_hub >= 1.0 actually
    construct against the bundled hub, and are the same client type the hub's
    own factory builds (catches kwargs drift and an httpx/httpx2 mismatch at
    release time). Skipped by version only — hub < 1.0 is requests-based — and
    said so; an ImportError past that point fails the check: skipping on a
    missing ``httpx`` is how #312 got through, and hub 2.x installs none."""
    try:
        import huggingface_hub
    except ImportError:
        return "SKIPPED: huggingface_hub is not installed"
    version = huggingface_hub.__version__
    if int(version.split(".")[0]) < 1:
        return f"SKIPPED: huggingface_hub {version} is requests-based"
    from huggingface_hub.utils._http import default_client_factory

    from listen_to_me import netutil

    reference = default_client_factory()
    try:
        for verify in (False, True):
            client = netutil._build_hub_client(verify=verify)
            try:
                assert type(client) is type(reference), (
                    f"{type(client).__module__}.{type(client).__name__} is not the hub's "
                    f"{type(reference).__module__}.{type(reference).__name__}"
                )
            finally:
                client.close()
    finally:
        reference.close()


def _portaudio_supports_wasapi_loopback():
    """What the release build's own portaudio.dll promises (#194): WASAPI
    loopback, so *any* output device can be captured — no "Stereo Mix", no
    virtual cable. This is the only check that can catch a DLL built without
    WASAPI, or a bundle whose DLL was never picked up, and it can only run on
    the built exe: the Linux CI job installs no sounddevice and has no WASAPI
    at all (its monitor sources are a different mechanism, already covered by
    "loopback device is ranked and resolved").

    Two halves, and the failure message says which one gave way plus the
    version string that answered — this check exists to be read out of a
    release build's self-test log, where nobody can re-run it interactively.
    The device half is skipped on a machine with no output device (a CI runner
    with no audio hardware has nothing to enumerate a loopback for), so it
    reports what it could not test instead of failing on it.

    Both counts come from ONE host API (`portaudio.preferred_hostapi`, WASAPI
    here) and the message names it. Counted across all of them, a runner
    reporting an MME or DirectSound pseudo-output while WASAPI enumerates no
    render endpoint would fail this gate on a perfectly correct build — the
    ratio has to be "loopback twins of WASAPI outputs", because only WASAPI
    emits the twins. A host API that cannot be resolved is reported as such,
    for the same reason: not counted is not the same as none there.
    """
    try:
        import sounddevice  # noqa: F401
    except ImportError:
        return "SKIPPED: sounddevice is not installed"
    if not sys.platform.startswith("win"):
        return f"SKIPPED: WASAPI loopback is Windows-only, this is {sys.platform}"
    from listen_to_me import portaudio

    info = portaudio.describe()
    version = info.get("version") or "unknown"
    where = f"loaded {info.get('library')!r}, {info.get('path_note')}"
    if not info.get("loopback_supported"):
        raise AssertionError(
            f"PaWasapi_IsLoopback is not reachable in the loaded library ({version}) — "
            f"the bundled {portaudio.DLL_NAME} was not loaded, or was built without "
            f"WASAPI. {where}, errors={info.get('errors')}"
        )
    hostapi = info.get("hostapi")
    if not hostapi:
        return (
            f"{version} supports loopback; no host API could be resolved, so no device "
            f"was counted ({where}, errors={info.get('errors')})"
        )
    outputs = int(info.get("output_devices") or 0)
    loopbacks = int(info.get("loopback_devices") or 0)
    if outputs and not loopbacks:
        raise AssertionError(
            f"The loaded library ({version}) exports PaWasapi_IsLoopback but enumerated "
            f"no input device carrying the '[Loopback]' marker, although the machine "
            f"reports {outputs} output device(s) on {hostapi} — loopback enumeration is "
            f"missing. {where}"
        )
    if not outputs:
        return f"{version} supports loopback; no output device on {hostapi} to enumerate one for"
    return f"{version}, {loopbacks} loopback input(s) for {outputs} output(s) on {hostapi}"


_FULL_EXTRA = [
    ("default hotkey parses", _hotkey_default_valid),
    ("audio band levels", _band_levels),
    ("resampler converts without aliasing", _resampler_converts_without_aliasing),
    ("recorder falls back to the native format", _recorder_falls_back_to_the_native_format),
    ("clip stats verdicts", _clip_stats_verdicts),
    ("silence trim keeps its pad", _hallucination_trim_silence),
    ("insecure hub client builds", _insecure_hub_client_builds),
    ("PortAudio supports WASAPI loopback", _portaudio_supports_wasapi_loopback),
]

_BUNDLED_IMPORTS = [
    "numpy",
    "sounddevice",
    "faster_whisper",
    "ctranslate2",
    "onnxruntime",
    "av",
    "openvino_genai",  # optional [openvino] extra, but bundled in the Windows exe
    "onnx_asr",  # optional [parakeet] extra, but bundled in the Windows exe
    "huggingface_hub",  # model downloads for all backends (transitive via faster-whisper)
    "pynput.keyboard",
    "PIL.Image",
    "pyperclip",
    "requests",
    "PySide6.QtCore",
    "PySide6.QtGui",
    "PySide6.QtWidgets",
]


def gui_smoke() -> int:
    """Light checks only (no heavy runtime deps) — used by the Linux CI job."""
    return _run_checks(_LIGHT_CHECKS)


def run() -> int:
    """Full self-test for the packaged executable: UI checks + every bundled
    runtime dependency importable."""
    return _run_checks(_LIGHT_CHECKS + _FULL_EXTRA, _BUNDLED_IMPORTS)
