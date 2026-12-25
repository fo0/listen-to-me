"""Application core: state machine, event loop, wiring of all components.

Threading model:
- main thread: Qt event loop (QApplication) + a QTimer that drains the event
  queue, so every state transition and all GUI work happens here.
- hotkey threads: the pynput global hotkey listeners — one for the microphone,
  one for the second recording source (system audio, #191); each names its
  source in the event payload.
- worker thread: transcription + assistant + text injection
All background threads talk to the main thread via App.post(); helpers that
would touch the tray/GUI from a worker (notify) post instead of calling in.
"""

from __future__ import annotations

import logging
import logging.handlers
import os
import queue
import signal
import sys
import threading
import time
from typing import TYPE_CHECKING, NoReturn
from urllib.parse import urlsplit

if TYPE_CHECKING:
    from .updater import Release

from . import APP_NAME, REPO_URL, __version__
from . import (
    assistant,
    audio_file,
    autostart,
    device_picks,
    device_scan,
    foreground,
    netutil,
    portaudio,
    singleinstance,
    sounds,
)
from .audio import MAX_RECORDING_SECONDS, SAMPLE_RATE, Recorder
from .autoupdate import EVENT as AUTO_UPDATE_EVENT
from .autoupdate import AutoUpdater, checks_enabled, tick_auto_update
from .engine_fallback import EVENT as ENGINE_FALLBACK_EVENT
from .engine_fallback import EngineFallback
from .esc_cancel import EscCancel
from .choices import (
    LANGUAGES,
    SOURCE_FILE,
    SOURCE_MIC,
    SOURCE_SYSTEM,
    SYSTEM_DEFAULT_DEVICE,
    input_device_choices,
    input_device_name_from_label,
    known_source,
    language_label,
    resolve_input_device,
    source_label,
)
from .config import (
    Config,
    beep_cue,
    clamp_setting,
    config_dir,
    failed_takes_dir,
    inserts_system_audio,
    log_path,
)
from .failed_takes import FailedTakes, start_purge
from .failed_takes_flow import (
    MIN_TAKE_SECONDS,
    PURGE_INTERVAL_S,
    KeptTake,
    TakeEngine,
    add_to_history,
    emptied_by_rules,
    end_retry,
    finish_retry,
    implausible_retry,
    no_speech,
    note_stored,
    purge_when_due,
    refresh_history_page,
    report_failure,
    retry_failed,
    transcribe,
    unwritten_note,
)
from .failed_takes_text import (
    EMPTY_FILLER,
    INTERRUPTED_ERROR,
    MAX_RETENTION_DAYS,
    MIN_RETENTION_DAYS,
    RETRY_BUSY,
    RETRY_GONE,
    RETRY_UNREADABLE,
    RETRY_WITHHOLD,
    STATUS_OK,
    UNWRITTEN_KEPT_NOTE,
)
from .fillers import EMPTY_TRANSCRIPT, is_filler
from .foreground import textless_front
from .hallucination import implausible_reason
from .history import TranscriptHistory, start_prune
from .hotkeys import Hotkeys
from .injector import Injector, ModifierHeldError, sanitize_typed_text
from .integrations import MuteIntegrations, modifier_hold_target
from .livetype import LiveTyper
from .playback import EVENT as PLAYBACK_DONE, Player
from .system_audio import resolve_loopback_device, system_audio_help, unlisted_default_output
from .transcriber import _PREVIEW_WINDOW_SECONDS, create_transcriber

log = logging.getLogger(__name__)

STATE_IDLE = "idle"
STATE_RECORDING = "recording"
STATE_PROCESSING = "processing"

_instance_lock = None  # keeps the single-instance claim alive for the process lifetime

_LIVE_PREVIEW_INTERVAL = 2.5  # seconds between partial transcriptions

# How long before the maximum recording length the heads-up goes out.
_LENGTH_WARNING_SECONDS = 30

# How long a transcription runs before the tray, the floating icon and the Home
# hero start counting it ("Transcribing for 0:05…"). A dictation is done well
# before this and keeps the plain "Transcribing…"; a long system-audio take on
# the CPU can take minutes, and a status that never moves reads as a hang.
_PROCESSING_CLOCK_AFTER_S = 5

# How far into a microphone take the captured audio is checked once for a dead
# device (see `silent_microphone_message`). Long enough for the stream to have
# delivered real buffers and for a breath or a room to register on a working
# microphone, short enough that the user has not dictated a paragraph yet.
_SILENT_MIC_CHECK_SECONDS = 3.0


def still_transcribing_message(elapsed, retrying: bool = False) -> str:
    """The answer to a hotkey press while the previous take is transcribed —
    or, `retrying`, a kept recording transcribed again from Settings → History
    (#363, #506 — failed or not), which is no "previous recording" of the
    hotkey just pressed.

    Names how long that has taken once it is long enough to be counted on
    screen (`_PROCESSING_CLOCK_AFTER_S`): someone pressing the hotkey a second
    time minutes after a long take ended is asking whether the app is still
    working at all, and "still transcribing" alone cannot say. Never raises —
    a value that is not a clock drops the clause, never the message.
    """
    import math

    from .tray import format_duration

    try:
        seconds = float(elapsed)
    except (TypeError, ValueError, OverflowError):
        seconds = 0.0
    what = (
        "Still transcribing a kept recording again from Settings → History"
        if retrying
        else "Still transcribing the previous recording"
    )
    if not (math.isfinite(seconds) and seconds >= _PROCESSING_CLOCK_AFTER_S):
        return f"{what}…"
    return f"{what} ({format_duration(seconds)} so far)…"


def _still_busy_message(app) -> str:
    """`still_transcribing_message` for the app's running transcription. A
    module function for the reason `_take_source` is one."""
    retrying = bool(getattr(app, "retrying_take", None))
    return still_transcribing_message(app._processing_elapsed(), retrying=retrying)


def length_extension(max_seconds, step, ceiling: int = MAX_RECORDING_SECONDS) -> int:
    """How many seconds a click on the max-length heads-up adds to a take
    running at `max_seconds` — 0 when nothing can be added.

    `step` is the cap the take was started with, so a dictation (300 s by
    default) gets another five minutes and a recorded meeting (900 s) another
    fifteen: the user already said how long a take of that source should run.
    Bounded by the recorder's own memory ceiling, which a take never passes
    however often it is extended. Garbage falls through to 0, never raises —
    this runs inside the 100 ms poll like `length_warning_message`.
    """
    try:
        cap = int(float(max_seconds))
        add = int(float(step))
    except (TypeError, ValueError, OverflowError):
        return 0
    return max(0, min(add, int(ceiling) - cap))


def _duration_words(seconds: int) -> str:
    """`seconds` as a phrase for a sentence: "5 minutes", "1 minute", "90 seconds"."""
    if seconds >= 60 and seconds % 60 == 0:
        minutes = seconds // 60
        return f"{minutes} minute{'s' if minutes != 1 else ''}"
    return f"{seconds} second{'s' if seconds != 1 else ''}"


def length_warning_message(
    elapsed: float,
    max_seconds,
    warn_seconds: float = _LENGTH_WARNING_SECONDS,
    *,
    extend_by: int = 0,
) -> str | None:
    """The heads-up for a take that has been running `elapsed` seconds, or
    None when none is due.

    The maximum recording length used to be invisible until it hit: the take
    was cut off mid-sentence with "Maximum recording length reached." and
    everything said past that point was never captured at all. One warning in
    the closing seconds is enough to wrap the sentence up (or to stop and
    continue in a second take).

    Silent for a cap that is not comfortably longer than the warning window
    itself — warning at 30 of 45 seconds is noise about a limit that short
    because the user asked for it. NaN/None/garbage from a hand-edited config
    falls through the `not (... > ...)` guards to None rather than raising
    inside the 100 ms poll.
    """
    try:
        cap = float(max_seconds)
    except (TypeError, ValueError):
        return None
    if not cap > warn_seconds * 2:
        return None
    remaining = cap - float(elapsed)
    if not 0 < remaining <= warn_seconds:
        return None
    message = (
        f"{int(round(remaining))} seconds left of the {int(cap)} s maximum "
        "recording length — the recording stops by itself then."
    )
    if extend_by > 0:
        # The click on this notification is the way to keep going (see
        # App._extend_take): stopping mid-sentence and starting a second take
        # loses the words in between and splits one text into two insertions.
        message += (
            f" Click this notification to keep recording for up to "
            f"{_duration_words(int(extend_by))} longer."
        )
    return message


def silent_microphone_message(verdict: str, source: str = SOURCE_MIC) -> str | None:
    """The early warning for a microphone take that has carried no signal at
    all for its first `_SILENT_MIC_CHECK_SECONDS`, or None when none is due.

    A dead microphone — the wrong input device, a hardware mute switch, an OS
    permission that was revoked — used to be noticed only after the take:
    "No sound reached the microphone …" arrives once the user has finished
    speaking, and everything said into the dead device is lost. This goes out
    while the recording is still running, so the fix costs one sentence
    instead of the whole dictation.

    Only the "silent" verdict counts: "quiet" is what a working microphone
    reports before the user has started to speak, and a warning about that
    would interrupt every take that begins with a pause. Only the microphone:
    a system-audio take is silent until something plays, which is normal.
    Takes the verdict of `diagnostics.clip_stats` so it says the same as the
    finished-take message and the microphone test on the Audio page.
    """
    if source != SOURCE_MIC or verdict != "silent":
        return None
    return (
        f"No sound has reached the microphone in the first {int(_SILENT_MIC_CHECK_SECONDS)} "
        "seconds — the recording is still running. Check the input device under "
        "Settings → Audio and whether the microphone is muted."
    )


# How a message names the source a take records from (#191) now lives in
# choices.py — `source_label`, imported above and therefore still reachable as
# `app.source_label`. The wording is load bearing (a system-audio take
# reporting "the microphone stream ended unexpectedly" sends the user to a
# setting, and a device, that is working fine), and five modules build a
# message about the same take: none of them should have to import this one —
# the heaviest in the package — to name it.

# Where a source's own hotkey settings live in the config. `None` is the top
# level, where the microphone's `hotkey` / `hotkey_mode` have always been; the
# second source keeps the same key names inside its own section. One entry per
# registered source (`choices.SOURCES`): a source missing from here would be
# routed by the microphone's mode instead, which is how a hold-mode take ends
# up waiting for a release event that is never posted.
_HOTKEY_SECTIONS = {SOURCE_MIC: None, SOURCE_SYSTEM: "system_audio"}


def event_source(payload) -> str:
    """Which recording source a `toggle`/`hotkey_*` event belongs to.

    Only the system-audio listener names itself. Everything else — the tray's
    and the floating icon's "Start recording", the Home page's button, any
    event posted with no payload at all — is the microphone. Decided in one
    place rather than at every branch of `_handle`, so a payload that is not a
    source (the plain `None` of `post("toggle")`) can never route a take to the
    wrong device.

    Membership in `choices.SOURCES` does the routing, so a registered source
    routes to itself and adding a third one is that tuple plus a section below.
    A payload that names something *unregistered* still reads as the microphone
    — a hotkey press has to start something — but is logged on the way through
    (`choices.known_source`) instead of being answered silently.
    """
    return known_source(payload) or SOURCE_MIC


def hotkey_mode(cfg, source: str) -> str:
    """The press/release mode of the hotkey that owns `source`.

    The two hotkeys are configured separately (`hotkey_mode` vs.
    `system_audio.hotkey_mode`), so a press has to be routed by its own: taking
    the microphone's "hold" for a system-audio press would start a take whose
    release event never comes, and it would sit there until the maximum length
    cut it off. The section comes from `_HOTKEY_SECTIONS`, so a registered
    source can no longer fall through to the microphone's mode unheard.
    """
    resolved = known_source(source) or SOURCE_MIC
    if resolved not in _HOTKEY_SECTIONS:
        # A registered source with no section of its own is a wiring mistake,
        # not untrusted input — so it is loud, but it still answers: reading
        # the microphone's mode is wrong, and crashing the event drain that
        # calls this would be worse.
        log.error("recording source %r has no hotkey section — reading the microphone's", resolved)
    section = _HOTKEY_SECTIONS.get(resolved)
    keys = cfg if section is None else cfg[section]
    return keys["hotkey_mode"]


def auto_stop_seconds(cfg, source: str) -> float:
    """Seconds of quiet after speech that end a take by itself, 0 = never.

    Only a microphone take in toggle mode: in hold mode releasing the key is
    the stop, and a take that ended while the key is still held would leave
    the release to start nothing; a system-audio take is a meeting or a video,
    whose pauses are not its end.
    """
    if source != SOURCE_MIC or hotkey_mode(cfg, SOURCE_MIC) == "hold":
        return 0.0
    try:
        seconds = float(clamp_setting("auto_stop_silence", cfg["auto_stop_silence"], 0, 30))
    except (TypeError, ValueError):
        return 0.0
    return seconds if seconds > 0 else 0.0


def too_short_message(cfg, source: str) -> str:
    """What a take shorter than the 0.3 s floor is answered with.

    In hold mode such a take is almost always a tap: the hotkey was pressed and
    let go the way toggle mode is used, and "too short" alone does not say the
    one thing someone new to push-to-talk is missing — the key has to stay down
    while speaking. So hold mode names the combination and says so. The source
    is the take's own, because the two hotkeys have their own modes. An empty
    combination (the second source switched off, its take started from a menu)
    means no hotkey started this take, and the hint is left out.

    Never raises: it answers a finished take on the Qt main thread, and a
    config that cannot be read costs the hint, never the message.
    """
    base = "Recording too short — nothing inserted."
    try:
        if hotkey_mode(cfg, source) != "hold":
            return base
        section = _HOTKEY_SECTIONS.get(known_source(source) or SOURCE_MIC)
        keys = cfg if section is None else cfg[section]
        phrase = _hotkey_phrase(keys["hotkey"])
    except Exception:
        log.debug("could not read the hotkey for the too-short message", exc_info=True)
        return base
    if not phrase:
        return base
    return f"{base} In hold mode, keep{phrase} held down while you speak."


# --- the four helpers below take the app rather than being App methods ---
# `App._handle`, `App._register_hotkey` and `App._toggle_hotkey_pause` are
# borrowed *unbound* by the headless self-test, onto stubs that define a
# handful of attributes and nothing else. Anything those paths reach for has to
# work on such an object, which a new App method would not — so the second
# source is read through attributes, with the pre-#191 behaviour as the
# default (same reasoning as `tray._paused`).


def _take_source(app) -> str:
    """The source the app's running (or most recent) take records from."""
    return getattr(app, "_source", SOURCE_MIC)


# The clip verdicts that mean "nothing was really spoken" (see `_clip_verdict`
# and the filler filter in `_process`). Membership, not `!= "ok"`, so anything
# else — "unknown" from a classifier that could not run, a verdict diagnostics
# grows later — keeps the transcript. That direction costs the filter; the
# other one costs the user their words.
_NO_SIGNAL_VERDICTS = ("silent", "quiet")


def _clip_verdict(audio) -> str:
    """`diagnostics.clip_stats`' verdict for a whole take — "silent", "quiet",
    "ok", or "unknown" when it could not be computed at all.

    Computed once per take and passed on: the filler filter decides with it
    whether a phrase the model may have invented is dropped, and
    `_notify_no_speech` picks its wording from it. Running the statistics twice
    over the same array is waste in the one place the user is already waiting
    for their text.

    "unknown" is an answer, not an exception: numpy missing from a stripped
    install, or an array the classifier chokes on. Callers treat it as "the
    audio says nothing either way" — never as a reason to drop anything.

    A module function rather than an App method, for the reason the four
    helpers above are: `App._process` is borrowed unbound by the headless
    self-test onto a stub that defines a handful of attributes and nothing
    else.
    """
    try:
        from .diagnostics import clip_stats

        return str(clip_stats(audio)["verdict"])
    except Exception:
        log.debug("could not classify the recorded audio", exc_info=True)
        return "unknown"


def _block_peaks(audio) -> list[tuple[float, float]]:
    """`diagnostics.block_peaks`, imported where it runs like `_clip_verdict`
    — and a module function so the self-test can stub it on the CI runner,
    which has no numpy."""
    from .diagnostics import block_peaks

    return block_peaks(audio)


def _silence_watch(cfg, source: str):
    """A fresh `diagnostics.SilenceWatch` for a take, or None when the take
    does not stop by itself (`auto_stop_seconds`)."""
    seconds = auto_stop_seconds(cfg, source)
    if not seconds:
        return None
    from .diagnostics import SilenceWatch

    return SilenceWatch(seconds)


def _notify_source_busy(app, source: str) -> None:
    """Refuse a hotkey (or a menu click) for one source while the other one is
    recording, out loud.

    The alternative — letting the second hotkey stop the running take — is the
    worst outcome the two sources have between them: a system-audio hotkey
    pressed during a dictation would insert that dictation into whatever window
    happens to be focused, and the microphone hotkey would end a recorded
    meeting the same way. So the press does nothing but say why, because a
    hotkey that silently does nothing is the one thing it must not do.

    Not forced, exactly like the "Still transcribing…" message next to it: this
    is a transient collision between two hotkeys, not a device or settings
    problem the user has to go and fix.
    """
    running = source_label(_take_source(app))
    log.info("%s hotkey ignored — a %s recording is running", source, running)
    app.notify(f"A {running} recording is already running — stop that one first.")


def _hotkey_phrase(combo) -> str:
    """' “Ctrl+Alt+M”' for a notification sentence, or "" when the combination
    cannot be rendered — then the sentence reads without it. Never the raw
    pynput token ('<ctrl>+<alt>+m'): the tray, the Home page and the floating
    icon all show key caps, and keymap.hotkey_label exists for this. Imported
    here because keymap imports QtCore (lazy-import rule)."""
    try:
        from .keymap import hotkey_label

        label = hotkey_label(str(combo or ""))
    except Exception:
        log.debug("could not render the hotkey %r for a notification", combo, exc_info=True)
        return ""
    return f" “{label}”" if label else ""


def _stop_hotkeys(app) -> None:
    """Stop both global listeners. Every path that suspends the hotkey has to
    take the second source with it — a pause that left the system-audio
    listener live would still start recordings on a hotkey the user just
    switched off."""
    app.hotkeys.stop()
    listener = getattr(app, "system_hotkeys", None)
    if listener is not None:
        listener.stop()
    escape = getattr(app, "esc_cancel", None)
    if escape is not None:
        escape.disarm()


def _sync_esc_cancel(app, state: str) -> None:
    """Listen for the Esc that discards a take while a microphone take runs,
    and only then (the `esc_cancels` setting). Not while the hotkey is paused:
    another app wants the keyboard. getattr: stubs borrow `_set_state`."""
    escape = getattr(app, "esc_cancel", None)
    if escape is None:
        return
    escape.disarm()
    if state != STATE_RECORDING or _take_source(app) != SOURCE_MIC:
        return
    if not app.cfg["esc_cancels"] or app.hotkey_paused:
        return
    try:
        escape.arm(app._recording_id, app.cfg["hotkey"], app.cfg["hotkey_mode"] == "hold")
    except Exception:
        log.exception("could not listen for Esc — it does not cancel this recording")


def _hotkey_held(app) -> bool:
    """Whether a hold-mode hotkey is down right now, for either source.
    getattr: the headless self-test registers through stub listeners."""
    listeners = (app.hotkeys, getattr(app, "system_hotkeys", None))
    idle = app.state == STATE_IDLE
    return any(hasattr(listener, "held") and listener.held(idle) for listener in listeners)


def _hotkeys_borrowed(app) -> bool:
    """Whether the settings window has taken the listeners away for a test or
    the key picker. False for a window Qt has already deleted."""
    try:
        window = getattr(app, "_settings_window", None)
        return bool(getattr(window, "hotkeys_borrowed", False))
    except RuntimeError:
        return False


def _guarded_hotkeys(app) -> tuple[str, str, str]:
    """The combinations that must not operate the app's own windows: both saved
    hotkeys, paused or not, and the one "Test hotkey" in the settings window
    listens for, which may not be saved yet."""
    tested = getattr(app._settings_window, "tested_hotkey", "")
    return app.cfg["hotkey"], app.cfg["system_audio"]["hotkey"], tested


def _register_system_hotkey(app, mic_combo: str) -> None:
    """(Re-)register the hotkey of the second recording source (#191).

    An empty combo is the documented "feature off" state, and the listener is
    then stopped rather than left running from a previous configuration —
    clearing the combination has to switch the source off for real.

    A combo equal to the microphone's is refused (order-insensitively, so
    "<alt>+<ctrl>+m" is caught against "<ctrl>+<alt>+m"): two listeners on one
    chord both fire, so one source would start the take and the other would
    immediately report that a recording of the other kind is already running.
    A combo that merely contains the other one (or the reverse) is fine: each
    listener is told about the other's combination, and the larger one wins
    (Hotkeys.register). Reported once per clashing combination — this runs on every save, every
    finished hotkey test and every closed key picker, and the complaint belongs
    to the configuration, not to those events.
    """
    listener = getattr(app, "system_hotkeys", None)
    if listener is None:
        return
    scfg = app.cfg["system_audio"]
    combo = str(scfg["hotkey"] or "").strip()
    if not combo:
        listener.stop()
        app._hotkey_clash_notified = object()
        return
    try:
        clashes = Hotkeys.equal(combo, str(mic_combo or ""))
    except Exception:
        # Cannot compare (no pynput at all): let the registration below try
        # instead of silently disabling the feature — the microphone's own
        # register() has already reported that case out loud.
        log.debug("could not compare the two hotkey combos", exc_info=True)
        clashes = False
    if clashes:
        listener.stop()
        log.warning("system-audio hotkey %r is the microphone hotkey — not registered", combo)
        if app._hotkey_clash_notified != combo:
            app._hotkey_clash_notified = combo
            # Forced: the second source is silently dead until this is changed,
            # which is exactly what the user would blame the feature for.
            app.notify(
                f"The system-audio hotkey{_hotkey_phrase(combo)} is the same as the dictation "
                "hotkey — it stays off until you give it its own combination.",
                force=True,
            )
        return
    app._hotkey_clash_notified = object()
    try:
        listener.register(combo, mode=scfg["hotkey_mode"], other=str(mic_combo or ""))
    except Exception:
        log.exception("failed to register the system-audio hotkey %r", combo)
        app.notify(
            f"Could not register the system-audio hotkey{_hotkey_phrase(combo)} — "
            "change it in Settings.",
            force=True,
        )


# Hard cap on the rule list. A hand-edited config is untrusted input, and the
# rules are compiled and applied after every single dictation.
_MAX_REPLACEMENT_RULES = 500
# …and on the *lines walked*, which is the cap that actually bounds the work:
# the rule cap only stops at accepted rules, so blank lines, `#` comments and
# malformed lines were free — 200 000 of them cost ~90 ms (and ~140 ms while
# collecting the issues, plus a log line each) after every single dictation, on
# the worker thread, for zero rules. Four times the rule cap, so a full list
# can be written with a comment and a blank line around every rule and still
# fit. Mirrors fillers.parse_filler_phrases, which is capped the same way.
_MAX_REPLACEMENT_LINES = _MAX_REPLACEMENT_RULES * 4
# How many skipped lines describe_replacements names before it counts the rest:
# the status is one line under a text field, and a rule list pasted in from
# somewhere else can have dozens of bad lines.
_MAX_REPORTED_ISSUES = 3
# How many are collected at all. The status names three and counts the rest, so
# past a few dozen the exact number is not information any more — and the
# `issues` list belongs to the caller, which is a Qt widget refreshing on every
# keystroke. Where the cap bites, describe_replacements says "50+" rather than
# a total it no longer knows.
_MAX_COLLECTED_ISSUES = 50


def _collect_issue(issues: list[str] | None, issue: str) -> None:
    """Append `issue` to the caller's optional list, up to the collection cap.

    A no-op without a list (the dictation path passes none) and a no-op once
    the cap is reached: the report names three of them, and holding thousands
    of short strings for a status line nobody can read is the kind of work a
    hand-edited config should not be able to ask for.
    """
    if issues is not None and len(issues) < _MAX_COLLECTED_ISSUES:
        issues.append(issue)


def parse_replacements(
    spec: str, issues: list[str] | None = None, counts: dict | None = None
) -> list[tuple[str, str]]:
    """The `find => replace` rules in `spec`, in the order they are written.

    One rule per line. Blank lines and lines starting with `#` are comments; a
    line without the `=>` separator is skipped with a warning rather than
    failing the list, because this is hand-edited text and one typo must not
    cost the other rules. An empty right-hand side is allowed on purpose — it
    deletes the word (a stock filler this speaker never wants written out).

    Pass a list as `issues` to collect the lines that were skipped, as short
    phrases naming each one ("line 4 has no “=>”"). The skips only ever reached
    the log file, which is not where anyone editing the rules is looking — see
    `describe_replacements`, the one caller that wants them. The list is
    appended to and never read here, so the rules a call returns are exactly
    the same with and without it, and it is capped at _MAX_COLLECTED_ISSUES.
    Only per-line problems land in it; hitting either cap is not one of them,
    and `describe_replacements` reports those from the counts instead.

    Two caps, because they bound different things: _MAX_REPLACEMENT_RULES stops
    the rules that get compiled and applied, and _MAX_REPLACEMENT_LINES stops
    the *walk* — a spec that is 200 000 comment or malformed lines produces no
    rules at all, so the rule cap never fires and the whole file was walked
    after every dictation, on the worker thread the user is waiting for.

    Pass a dict as `counts` to learn what the line ceiling cost: `unread_lines`
    is True when it stopped the walk with text left over. That is the one thing
    neither the rules nor the issues can show — a spec of nothing but comments
    produces neither of them — and it is what lets `describe_replacements` stay
    exact about reporting a prefix instead of the whole list.
    `fillers.parse_filler_phrases` reports the same key, plus an `ignored`
    total this parser does not need: it collects only the three bad lines its
    status can name, while this one keeps fifty and says "50+" where it stopped.

    Qt-free and side-effect free so the rule syntax is testable headlessly.
    """
    rules: list[tuple[str, str]] = []
    unread_lines = False
    for number, line in enumerate(str(spec or "").splitlines(), start=1):
        if number > _MAX_REPLACEMENT_LINES:
            # Getting handed this line is the proof that one exists, so the flag
            # is set only when something really was left unread — a spec of
            # exactly _MAX_REPLACEMENT_LINES lines is read whole and says so.
            unread_lines = True
            log.warning(
                "replacement rules are longer than %d lines — the rest is ignored",
                _MAX_REPLACEMENT_LINES,
            )
            break
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        if "=>" not in line:
            log.warning("replacement rule on line %d has no “=>” separator, ignored: %.60r", number, line)
            _collect_issue(issues, f"line {number} has no “=>”")
            continue
        find, replace = line.split("=>", 1)
        find = find.strip()
        if not find:
            log.warning("replacement rule on line %d has an empty search term, ignored", number)
            _collect_issue(issues, f"line {number} has nothing to search for")
            continue
        rules.append((find, replace.strip()))
        if len(rules) >= _MAX_REPLACEMENT_RULES:
            log.warning("more than %d replacement rules — the rest is ignored", _MAX_REPLACEMENT_RULES)
            break
    if counts is not None:
        counts["unread_lines"] = unread_lines
    return rules


def describe_replacements(spec: str) -> str:
    """The one-line status for the Text replacements field: how many rules are
    in force, and which lines were thrown away.

    A rule with a typo — an arrow written as `->`, a line whose left-hand side
    is empty — is skipped silently as far as the user is concerned: the warning
    goes to the log file, and the field looks exactly like one whose rules all
    work. The next dictation is then the first hint that a correction never
    happened, and the line that caused it is not named anywhere. This is that
    line, shown under the field while it is being edited.

    Empty for an empty field: a field nobody has written in yet needs its
    placeholder, not a count of zero.

    A list long enough to hit the line ceiling gets its own sentence, and that
    sentence has to survive the empty case: 2 000 lines of comments produce no
    rule and no bad line either, so an early return that looked at those two
    alone said nothing at all about a spec whose tail was never read — the same
    silent shortening this line exists to prevent. Such a walk therefore reports
    "0 rules active" plus the ceiling, exactly like its sibling
    `fillers.describe_filler_phrases`, whose status is read next to this one.
    """
    issues: list[str] = []
    counts: dict = {}
    rules = parse_replacements(spec, issues, counts)
    if not rules and not issues and not counts.get("unread_lines"):
        return ""
    status = f"{len(rules)} rule{'' if len(rules) == 1 else 's'} active"
    if issues:
        shown = issues[:_MAX_REPORTED_ISSUES]
        listed = ", ".join(shown)
        hidden = len(issues) - len(shown)
        if hidden:
            listed += f", and {hidden} more"
        # "50+" once the collection cap was hit: the parser stopped collecting
        # there and does not know the real total, and a count that quietly
        # understates is worse than one that admits where it stops.
        total = len(issues)
        counted = f"{total}+" if total >= _MAX_COLLECTED_ISSUES else str(total)
        status += f" · {counted} line{'' if total == 1 else 's'} ignored: {listed}"
    status += "."
    if len(rules) >= _MAX_REPLACEMENT_RULES:
        # Its own sentence, not one of the ignored lines: the parser stops
        # counting at the cap, so it does not know how many lines came after it.
        status += f" Only the first {_MAX_REPLACEMENT_RULES} rules are used."
    elif counts.get("unread_lines"):
        # The other cap, and only when the rule cap did not fire: a list this
        # long that still holds fewer than the maximum number of rules is
        # mostly comments or typos, and the lines past the ceiling were never
        # read at all — a truncation nothing else on this line would mention.
        # From the parser's own flag, not a second splitlines() over a spec
        # whose size is the reason the ceiling exists.
        status += f" Only the first {_MAX_REPLACEMENT_LINES} lines are read."
    return status


def preview_replacements(sample: str, spec: str) -> str:
    """The line under the Text replacements "Try" field: what the rules in
    `spec` make of the sentence `sample`.

    `describe_replacements` says which lines were accepted, not what they do.
    Whether a rule catches the word at the start of a sentence, leaves a
    longer word alone ("scala => Scala" and "scalable"), or needs the words of
    a two-word term in exactly the order Whisper writes them was only found
    out by dictating and reading what arrived at the cursor. This runs the
    same rule application a finished transcript goes through (`_apply_rules`,
    behind `apply_replacements`), so the answer is the one a dictation would
    get — for the rules alone: the assistant runs before them and is not part
    of the preview.

    Empty for an empty sample (nothing typed yet needs its placeholder, not a
    verdict). "Unchanged" rather than "no rule matched": a rule that finds the
    word already spelled its way matches and changes nothing, and that is the
    fact the user can act on. Never raises — `_apply_rules` does not.
    """
    sample = str(sample or "")
    if not sample.strip():
        return ""
    rules = parse_replacements(spec)
    if not rules:
        return "No rule is active yet — write one in the field above to try it here."
    result = _apply_rules(sample, rules)
    if result == sample:
        return "Unchanged — no rule changes this sentence."
    if replacements_left_nothing(sample, result, rules):
        return "Result: nothing — the rules delete every word of it."
    return f"Result: {result}"


# The longest selection the History page offers to turn into a text
# replacement. A rule is for a word or a short term Whisper keeps getting
# wrong; a selected sentence is a copy, not a misheard word.
_MAX_RULE_SELECTION = 80
# What a selection is trimmed of before it becomes the search side of a rule:
# a word selected by double-click or drag usually brings the comma, period or
# quote next to it along, and whole-word matching would then never fire. "#"
# too: a rule line that starts with it is a comment.
_RULE_SELECTION_TRIM = " \t#.,;:!?…\"'“”„‘’‚«»()[]{}"


def replacement_rule_for(selected: str) -> str | None:
    """The search side of a text replacement rule for the text `selected` in a
    History transcript — None when that selection cannot be one.

    Not a rule: nothing (left) after trimming the punctuation around it, a
    selection across a line break (a rule is one line), one that contains the
    "=>" separator (it would split there) or one longer than
    _MAX_RULE_SELECTION. Qt-free, so the History page's context menu and its
    self-test share one answer.
    """
    text = str(selected or "")
    if any(ch in text for ch in "\n\r\u2028\u2029"):
        return None
    text = " ".join(text.split()).strip(_RULE_SELECTION_TRIM)
    if not text or "=>" in text or len(text) > _MAX_RULE_SELECTION:
        return None
    return text


def nothing_to_copy_message(history, history_enabled) -> str:
    """Why "Copy last transcript" has nothing to put on the clipboard.

    `TranscriptHistory.latest()` answers "" for three different stores, and
    the menu entry used to say "No transcript in the history yet." for all of
    them. Two of those are the wrong news. A history file that cannot be read
    still holds every transcript — "yet" sends the user off to dictate again
    while the one they are after is in the file — and a history that is
    switched off will never fill up, so the same sentence came back on every
    click with nothing pointing at the setting that decides it. The tray and
    floating-icon "Recent transcripts" submenus, the Home page and the History
    page already tell the three apart; this is the one surface that did not.

    `latest()` keeps its contract (never an exception into a menu handler):
    this is a second read, only on the path where there was nothing to copy,
    and it swallows everything as well. An unreadable file outranks the
    switch — it holds transcripts whether or not new ones are being stored.
    """
    from .history import HistoryUnavailable

    try:
        history.entries()
    except HistoryUnavailable:
        return (
            "Could not read the transcript history, so there is nothing to copy. "
            "Settings → History names the file."
        )
    except Exception:
        log.exception("could not read the transcript history")
        return "Could not read the transcript history."
    if not history_enabled:
        return (
            "Nothing to copy — the history is off, so transcripts are not stored. "
            "Turn on “Keep a history of transcribed text” in Settings → History."
        )
    return "No transcript in the history yet."


# What "Copy last transcript" says when the newest transcript is not in the
# history while older ones are: there is something stored, but not what the
# entry promises. Two causes, two sentences — the switch is the wrong place to
# send someone whose history is on and whose disk refused the write. Each names
# a place a click on the notification opens (Settings → History, the log file).
LAST_TRANSCRIPT_UNSTORED_MESSAGE = (
    "The last transcript was not stored, so it cannot be copied — see "
    "“Keep a history of transcribed text” in Settings → History. Older "
    "transcripts are under “Recent transcripts”."
)
LAST_TRANSCRIPT_UNWRITTEN_MESSAGE = (
    "The last transcript could not be written to the history, so it cannot be "
    "copied — see the log file. Older transcripts are under “Recent transcripts”."
)


# What "Hide floating icon" on the icon's own menu says. The click removes the
# very surface it was made on, and the way back (the tray entry, the Overlay
# page) was nowhere in sight — so the icon went away without a word. Leads with
# "Settings → Overlay" so a click on the notification opens that page.
OVERLAY_HIDDEN_MESSAGE = (
    "Floating icon hidden. Bring it back in Settings → Overlay, or with "
    "“Show floating icon” in the tray menu."
)


def _endpoint_host(url) -> str:
    """The host (and port) of an assistant base URL, for a sentence.

    Never the netloc: a URL may carry "user:password@" in front of the host,
    and a notification is no place for a credential.
    """
    if netutil.host_is_doubtful(str(url)):
        return "the configured endpoint"
    try:
        parts = urlsplit(str(url))
        host = parts.hostname or ""
        if ":" in host:  # IPv6, bracketed again so the port stays readable
            host = f"[{host}]"
        if host and parts.port:
            host = f"{host}:{parts.port}"
    except ValueError:  # an unparsable port
        host = ""
    return host or "the configured endpoint"


# The pages of the main window a notification can name as "Settings → <Page>".
# Mirrors SettingsWindow's sidebar (the self-test holds the two together); Home
# is left out, no message sends anybody there.
NOTIFICATION_PAGES = (
    "General",
    "Engine",
    "Audio",
    "Overlay",
    "Integrations",
    "Assistant",
    "History",
    "Updates",
    "Help",
)


def notification_target(message) -> tuple[str, str] | None:
    """Where a click on the notification `message` should take the user.

    Many notifications end on a place to act — "Settings → Audio", "it is in
    Settings → History", "see the log file", "tray menu → Help" — and a
    notification was a dead end: reading it, then walking the tray menu and the
    sidebar to the place it named. Returns ("page", title) for a page of the
    main window, ("log", "") for the log file, or None when the message names
    nowhere to go (a click then does nothing, as it always did). When a message
    names several places, the first one wins — that is the one it leads with.

    Only this app's own page titles count: an integration's note may name
    another program's "Settings → Keybinds", which is no page here. "No log
    file at …" / "Could not open the log file" are not pointers to it — opening
    it is what just failed — so only "see the log file" is.
    """
    import re

    text = str(message or "")
    found: list[tuple[int, tuple[str, str]]] = []
    for match in re.finditer(r"Settings → (\w+)", text):
        if match.group(1) in NOTIFICATION_PAGES:
            found.append((match.start(), ("page", match.group(1))))
    for pattern, target in (
        (r"tray menu → Check for updates", ("page", "Updates")),
        (r"\bopen Updates\b", ("page", "Updates")),
        (r"tray menu → Help", ("page", "Help")),
        (r"\bsee the log file\b", ("log", "")),
    ):
        match = re.search(pattern, text, flags=re.IGNORECASE)
        if match:
            found.append((match.start(), target))
    return min(found)[1] if found else None


def withheld_message(kept: bool, *, done: bool, history_enabled: bool = True) -> str:
    """What "Don't insert this transcript" says — when it is chosen while the
    take is still being transcribed (`done=False`), and once the transcript
    the user held back has arrived (`done=True`).

    `kept` is whether the transcript goes (or went) into the history. With the
    history switched off, holding it back means it is gone, and the message
    must say so instead of pointing at a page that will not have it; a history
    that is on but could not be written is named as the failure it is.
    """
    if not done:
        if kept:
            return (
                "The transcript will not be inserted — it will be in Settings → History "
                "when the transcription is done."
            )
        return (
            "The transcript will not be inserted — the history is off, so it will be "
            "discarded."
        )
    if kept:
        return "Transcript not inserted, as requested — it is in Settings → History."
    if history_enabled:
        return (
            "Transcript not inserted, as requested — and it could not be saved to the "
            "history. See the log file."
        )
    return "Transcript not inserted, as requested — the history is off, so it was discarded."


def _note_foreground() -> None:
    """Remember the window the user works in, for the tray menu to give the
    front back to (`foreground`) — a menu or an open list of the app is not one."""
    from PySide6.QtWidgets import QApplication

    if QApplication.activePopupWidget() is None:
        foreground.remember()


def uninserted_text_place(app, text: str, kept: bool) -> str:
    """Where the `text` of a failed insertion is when no recovery copy went to
    the clipboard — the rest of the sentence that reports the failure.

    `kept` is whether the transcript is in the history. "Copy it from
    Settings → History" was said whatever became of it (#534): with the
    history off and the clipboard copy off (or failing) the text is gone, and
    the message says so and names the setting that keeps the next one; after a
    history write that failed, its kept recording still has the words. Takes
    the app for the reason `_take_source` does: the self-test's stubs.
    """
    if kept:
        return "copy it from Settings → History."
    if app.injector.clipboard_has(text):  # left there by the paste that failed
        return "it is on the clipboard, press Ctrl+V."
    if app.cfg["history_enabled"]:
        # The recording of the take being processed, if it has one.
        return f"and it {unwritten_note(app, getattr(app, 'running_take', None))}"
    why = (
        "the history and the clipboard copy are both off"
        if app.injector.clipboard_mode() == "off"
        else "the history is off and the clipboard could not be written"
    )
    return (
        f"it was discarded: {why}. Turn on “Keep a history of transcribed text” in "
        "Settings → History to keep the next one."
    )


def quit_question(state: str, retrying: bool = False, kept: bool = False) -> str | None:
    """What to ask before Quit from a menu ends the app, or None when nothing
    would be lost.

    A take is gone with the process: a running recording only exists in the
    recorder's memory, and a transcription runs on a daemon thread that is
    killed mid-decode — its text never reaches the cursor, the clipboard or
    the history. "Quit" sits at the bottom of both menus, right under the
    entries used during a take, so one slip used to cost the dictation.

    `kept`: the take's recording was written to disk before its
    transcription started (failed_takes_flow.KeptTake, #506) — a
    quit costs the insertion, not the words: the next start lists the take
    in Settings → History as a failed row to retry. Still asked, since the
    text will not reach the cursor.

    A `retrying` transcription is the exception: it reads a recording kept on
    disk (failed_takes.py), which stays there for the next Retry whether or
    not this one finishes.
    """
    if state == STATE_PROCESSING and retrying:
        return None
    if state == STATE_RECORDING:
        return (
            "A recording is still running. If you quit now, what was recorded so far "
            "is lost."
        )
    if state == STATE_PROCESSING and kept:
        return (
            "A recording is still being transcribed. If you quit now, its text is not "
            "inserted — the recording stays in Settings → History as a failed row, "
            "so you can retry it there."
        )
    if state == STATE_PROCESSING:
        return (
            "A recording is still being transcribed. If you quit now, its text is lost — "
            "it is neither inserted nor kept in the history."
        )
    return None


def _take_kept(app) -> bool:
    """Whether the running take's recording is on disk — its `KeptTake` has an
    entry. Not the history switch: with it on, a write that failed (full disk,
    refused directory) or a take too short to keep has no recording, and a
    quit then costs the words. getattr: `_request_quit` is borrowed by stubs."""
    take = getattr(app, "running_take", None)
    return getattr(take, "entry", None) is not None


def _stop_playback(app) -> None:
    """Stop a kept recording playing from Settings → History, if one is.
    getattr: `App._set_state` is borrowed by stubs that predate the player."""
    player = getattr(app, "player", None)
    if player is None:
        return
    try:
        player.stop()
    except Exception:
        log.exception("could not stop the playback")


def _devices_outdated(source: str, pick: device_picks.Pick, unusable: bool) -> bool:
    """Whether a take has to have the audio devices listed anew before it goes
    by the list. `unusable`: the list does not have what the take was meant to
    record from.

    Where Windows says cheaply whether its recording devices changed, that
    decides — also for a pick that is listed and for the system default: both
    are MME numbers of the last scan, which may open the device behind them by
    now (`winmm`). It says nothing about outputs, so a missing system-audio
    device — a picked one, or the default output's under "Automatic" — is
    always looked for, as is everything where nothing says anything: only a new
    scan finds a device that is back. And so is a pick that no scan has missed
    yet: found missing by a later one, it would be reported twice."""
    changed = device_scan.inputs_changed()
    return bool(changed) or (
        unusable and (changed is None or pick.missing is None or source == SOURCE_SYSTEM)
    )


def _look_for_default_output(app, rescanned: bool) -> bool:
    """Whether a system-audio take on "Automatic" has to have the devices listed
    anew to find the output Windows plays through. One that a re-scan did not
    bring is looked for again only after the default has changed: an output
    without a loopback device would cost a re-scan at every take."""
    unlisted = unlisted_default_output()
    if unlisted is None or rescanned:
        if unlisted not in (None, app._output_not_found):
            log.warning(
                "system audio: no loopback device for %r, which Windows plays through — "
                "recording another output", unlisted,
            )
        app._output_not_found = unlisted
    return unlisted != app._output_not_found


def _name_picked_device(app, source: str) -> None:
    """Store the name of the device a take just used, for a config that knows
    it by its index alone (from before names were stored)."""
    pick = device_picks.stored(app.cfg, source)
    if pick.index is None or pick.name:
        return
    devices = device_scan.list_inputs()
    if device_picks.remember_name(app.cfg, source, devices):
        app._refill_device_lists(device_scan.Scan(devices, devices))
        _say_adopted_device(app, source)


def _say_adopted_device(app, source: str) -> None:
    """Say which device has just been given a name by its index alone: whether
    it is the one that was picked, the index cannot tell. A missing one is
    named by the note of the take that misses it."""
    pick = device_picks.stored(app.cfg, source)
    if pick.name and pick.missing is None:
        app.notify(
            f"Selected device ({source_label(source)}): “{pick.name}”. Only its number "
            "was stored so far, and numbers shift — if this is not the one you picked, "
            "select it again under Settings → Audio.",
            force=True,
        )


def _fallback_take_failed(app, exc: BaseException, transcriber) -> None:
    """Tell the VRAM fallback that a take failed on `transcriber` — one that
    cannot load hands back to the main engine (`EngineFallback.take_failed`).
    getattr: `App._process` runs on stubs that predate the fallback."""
    fallback = getattr(app, "engine_fallback", None)
    if fallback is None:
        return
    try:
        fallback.take_failed(exc, transcriber)
    except Exception:
        log.exception("could not hand the failed take to the engine fallback")


def _keep_everything_stored(cfg) -> None:
    """Put values that delete nothing into a `cfg` that holds only the defaults
    because config.json could not be read (`Config.load_failed`).

    By the defaults, the start would remove the autostart entry, purge the
    recordings past one day and trim the history to 200. Seeded into the
    values themselves rather than checked where they are read: the first save
    of anything — a tray toggle, a dragged icon — writes the whole dict, and
    from then on whatever stands in it is the user's setting, which Settings
    shows and the next start acts on. The history stays on for the same
    reason: a transcript stored by mistake can be deleted, one not stored is
    gone. Automatic updates go off, because "on" is only the default and the
    file may say otherwise (`autoupdate.checks_enabled`)."""
    cfg["history_max"] = 5000  # the most Settings offers
    cfg["history_days"] = 0  # no age limit
    cfg["recording_retention_days"] = MAX_RETENTION_DAYS
    cfg["auto_update"] = False
    try:
        cfg["autostart"] = autostart.stored_command() is not None
    except Exception:
        # "No entry" is an answer, not an error: something is there that cannot
        # be looked at right now, so it is not taken for unwanted.
        log.exception("could not look up the autostart entry — keeping autostart on")
        cfg["autostart"] = True


def _retention_days(cfg):
    """How many days a take's recording is kept: "recording_retention_days"
    held to the range Settings offers — for the store at startup and again
    whenever the settings are applied."""
    return clamp_setting(
        "recording_retention_days",
        cfg["recording_retention_days"],
        MIN_RETENTION_DAYS,
        MAX_RETENTION_DAYS,
    )


def assistant_failure_message(exc: BaseException, secrets: tuple[str, ...] = ()) -> str:
    """What to show when the assistant could not clean up a finished dictation.

    The Assistant page's "Test connection" has translated transport failures
    into one actionable sentence since it existed, but this — the path that
    fires after a *real* dictation — still put the raw exception in the
    notification: `requests` renders an endpoint that is simply not running as
    its whole transport chain ("HTTPSConnectionPool(host='localhost',
    port=11434): Max retries exceeded with url: … NewConnectionError(…)"), a
    stack-trace fragment where a next step belongs, in the one place the user
    is not sitting in the settings window looking for it.

    The app's own wording (`AssistantError`, e.g. a base_url the config check
    rejected) and an HTTP status from raise_for_status pass through —
    describe_error only rewrites the transport failures, and takes `secrets`
    (`assistant.secrets`) out of everything else.

    Always closes on the transcript, which is never lost to an assistant
    failure: the take goes on with the unrefined one. Not on where that ends
    up, which is open at this point — the cursor, the clipboard, only the
    history, or nowhere, when the replacement rules delete all of it.
    """
    reason = str(netutil.describe_error(exc, secrets)).strip()
    # The translated sentences end in a full stop; a passed-through exception
    # message (or a bare class name) does not, and would run straight into the
    # next sentence.
    if reason and reason[-1] not in ".!?":
        reason += "."
    return f"Assistant failed: {reason} Continuing with the raw transcript."


def apply_replacements(text: str, spec: str) -> str:
    """`text` with the user's `find => replace` rules applied, in order.

    Whisper mis-hears the same domain words the same way every time — a product
    name, a colleague's surname, an acronym — and the initial prompt only
    *biases* recognition, it cannot guarantee a spelling. These rules are the
    deterministic second half of that: what the recognizer got wrong anyway is
    corrected before the text reaches the cursor.

    Matching is case-insensitive and on whole words, and the replacement is
    inserted exactly as written — one rule therefore catches the word at the
    start of a sentence as well as inside it, and always produces the spelling
    the user typed. The word-boundary guards are only added on a side that
    starts/ends with a word character, so a rule for “z.B.” or “:-)” still
    matches.

    Never raises: this runs on the worker thread between a finished dictation
    and its insertion, so a bad rule (a search term that is somehow not
    compilable even escaped) must cost the correction, never the transcript.
    """
    if not text:
        return text
    return _apply_rules(text, parse_replacements(spec))


def replacements_left_nothing(text: str, result: str, rules: list[tuple[str, str]]) -> bool:
    """Whether `rules` deleted everything that was said in `text`, so `result`
    (what `_apply_rules` made of it) is empty or only the punctuation around
    it — "Thank you." with the rule ``thank you =>`` is a lone ".", which
    nobody dictated.

    A transcript that had no words to begin with is not the rules' doing, and
    punctuation a rule writes for a word (``punkt => .``) is wanted output —
    one that only restyles punctuation (``... => …``) puts nothing there.
    Only punctuation counts: an emoji or a symbol is kept, whoever wrote it.
    Takes the parsed rules for the reason `_apply_rules` does.
    """
    import unicodedata

    def bare(part: str) -> bool:
        return all(ch.isspace() or unicodedata.category(ch).startswith("P") for ch in part)

    if not result.strip():
        return bool(text.strip())
    if bare(text) or not bare(result):
        return False
    for find, replace in rules:
        changed = _apply_rules(text, [(find, replace)])
        if changed != text and replace and bare(replace) and not bare(find):
            return False
        text = changed
    return True


def _apply_rules(text: str, rules: list[tuple[str, str]]) -> str:
    """`apply_replacements` for rules that are already parsed.

    Split out for `preview_replacements`, which parses the rules itself to
    tell "no rule is active" from "no rule changes this" and must not parse
    them a second time: the parser logs a warning for every malformed line,
    and the preview re-runs on every keystroke in either field. `App._process`
    needs the rules more than once per take as well. The regex
    construction stays in this one place, so the preview can never apply a
    rule differently from a dictation.
    """
    if not rules:
        return text
    import re

    for find, replace in rules:
        try:
            pattern = re.escape(find)
            if find[0].isalnum() or find[0] == "_":
                pattern = r"\b" + pattern
            if find[-1].isalnum() or find[-1] == "_":
                pattern = pattern + r"\b"
            if not replace:
                # An empty right-hand side deletes the word — and the blank
                # that separated it from its neighbour with it. Removing the
                # word alone left "over the  dog" in the inserted text and in
                # the history (#489). Spaces and tabs only: a line break next
                # to the word is the text's structure, not its spacing.
                text = re.sub(
                    r"([ \t]*)" + pattern + r"([ \t]*)",
                    lambda m: " " if m.group(1) and m.group(2) else "",
                    text,
                    flags=re.IGNORECASE,
                )
                continue
            # A backslash or \1 in the replacement is literal text here, not a
            # group reference — the user wrote a word, not a regex.
            text = re.sub(pattern, replace.replace("\\", r"\\"), text, flags=re.IGNORECASE)
        except Exception:
            log.exception("replacement rule %r could not be applied", find)
    return text


class App:
    def __init__(self):
        self.cfg = Config()
        if self.cfg.load_failed:
            _keep_everything_stored(self.cfg)
        # Before any component that talks to the network is created, so even
        # the first model download honours the corporate-proxy SSL opt-out.
        netutil.apply_insecure_ssl(bool(self.cfg["insecure_ssl"]))
        self.state = STATE_IDLE
        self.events: queue.Queue = queue.Queue()
        self.recorder = Recorder()
        self.transcriber = create_transcriber(self.cfg)
        # Swaps self.transcriber for a second engine while the graphics
        # memory is nearly full (#524); started at the end of __init__.
        self.engine_fallback = EngineFallback(self)
        self.injector = Injector(self.cfg)
        # Forced notifications: a mute target that is skipped is a settings
        # problem the user has to fix, not a status message to suppress.
        self.integrations = MuteIntegrations(
            self.cfg, notify=lambda message: self.notify(message, force=True)
        )
        self.history = TranscriptHistory(
            self.cfg.path.parent / "history.json",
            max_entries=clamp_setting("history_max", self.cfg["history_max"], 10, 5000),
            max_age_days=clamp_setting("history_days", self.cfg["history_days"], 0, 3650),
        )
        # Expired transcripts go off the startup path now and hourly from
        # _poll, together with the expired failed takes (purge_when_due).
        start_prune(self.history)
        # The audio of every take, kept for "recording_retention_days" so it
        # can be transcribed again from Settings → History (#363, #506) —
        # machine-local, never in the roaming config folder (see
        # config.failed_takes_dir). Off the startup path: a take the last run
        # left "pending" (a quit or a crash mid-transcription) is marked
        # failed, then the expired ones are purged — and hourly from _poll
        # (purge_when_due).
        self.failed_takes = FailedTakes(
            failed_takes_dir(),
            retention_days=_retention_days(self.cfg),
        )
        start_purge(
            self.failed_takes,
            interrupted_before=time.time(),
            interrupted_error=INTERRUPTED_ERROR,
        )
        self._next_purge = time.monotonic() + PURGE_INTERVAL_S
        # The id of the kept take being transcribed again, or None — read by
        # the History page to label that row's button (see _retry_take).
        self.retrying_take: str | None = None
        # The fresh take being transcribed, as kept on disk (KeptTake) — set by
        # the worker, cleared by its "done"; read by the quit question.
        self.running_take: KeptTake | None = None
        # Plays a kept recording from Settings → History (#506). Its end comes
        # back as a PLAYBACK_DONE event; a recording starting stops it.
        self.player = Player(self.post, lambda message: self.notify(message, force=True))
        # Both listeners name their source in the payload — the handler could
        # default a missing one to the microphone, but an event that says which
        # source it belongs to is what keeps a system-audio press from ever
        # being read as a dictation.
        self.hotkeys = Hotkeys(
            lambda: self.post("hotkey_press", SOURCE_MIC),
            lambda: self.post("hotkey_release", SOURCE_MIC),
            self.integrations.holds,
            mutes=True,
        )
        # The second recording source (#191): what the computer plays, on its
        # own hotkey. Two pynput listeners coexist fine; this one is only
        # registered while a combo is configured (see _register_system_hotkey),
        # so the feature costs nothing while it is off.
        self.system_hotkeys = Hotkeys(
            lambda: self.post("hotkey_press", SOURCE_SYSTEM),
            lambda: self.post("hotkey_release", SOURCE_SYSTEM),
            self.integrations.holds,
        )
        self.esc_cancel = EscCancel(lambda take: self.post("escape", take), self.integrations.holds)
        # Imported here (not at module top) so `--version`/`--selftest` don't
        # pull in Qt just to import app.py.
        from .tray import Tray

        self.tray = Tray(self)
        self.qapp = None
        self.overlay = None
        self._settings_window = None
        self._wizard = None  # the setup wizard while it is open (_run_onboarding)
        # Size, position and maximized state of the last settings window that
        # was closed (QWidget.saveGeometry), so the next one opens the same
        # way. Session only — see SettingsWindow.done.
        self.settings_geometry = None
        self._poll_timer = None
        self._recording_id = 0  # invalidates live-preview workers of old takes
        self._recording_started = 0.0  # monotonic start of the running take
        self._processing_started = 0.0  # monotonic start of its transcription
        self._length_warned = False  # one max-length heads-up per take
        self._silence_checked = False  # one dead-microphone check per take
        # The running take's auto-stop on silence (None = off for this take),
        # and the recorder frame its next look starts at.
        self._silence_watch = None
        self._silence_frame = 0
        # Set by "Don't insert this transcript" while the take that owns it is
        # transcribed: the model cannot be stopped mid-decode, but its result
        # can be kept away from the cursor. One Event per take, handed to its
        # worker, so a flag left over from one take can never hold back the
        # next one's text.
        self._withhold: threading.Event | None = None
        # Makes the worker's "insert or hold back" decision and a click on the
        # entry one step each, so a click can never be told "will not be
        # inserted" about a text whose insertion has already begun.
        self._withhold_lock = threading.Lock()
        # Which source the running take records from, and the length cap that
        # belongs to it: the two sources have separate caps (max_seconds vs.
        # system_audio.max_seconds), so the running take's own cap is
        # remembered here instead of being re-read — from the wrong key — while
        # it runs. 0 until the first take: length_warning_message stays silent
        # for a cap that short, so there is no window with a wrong warning.
        self._source = SOURCE_MIC
        self._take_max_seconds = 0
        # What a click on the max-length heads-up adds to the running take —
        # the cap it was started with (see length_extension) — and that
        # heads-up itself as (message, take id) while it can still be acted
        # on, so the click is recognised by its text and tied to its take.
        self._take_extend_step = 0
        self._length_offer: tuple[str, int] | None = None
        # The disappearance the "recording from something else instead" notice
        # was last shown for, so a device that stays unplugged does not repeat
        # it before every single take. One marker per source: the microphone
        # and the loopback device are configured separately, and a take on one
        # must not swallow the other's notice.
        self._device_fallback_notified = {SOURCE_MIC: object(), SOURCE_SYSTEM: object()}
        # The default output a re-scan found no loopback device for.
        self._output_not_found: str | None = None
        # The system-audio combo the "same as the microphone hotkey" clash was
        # last reported for — _register_hotkey runs on every save, every
        # finished hotkey test and every closed key picker, and the complaint
        # belongs to the configuration, not to those events.
        self._hotkey_clash_notified = object()
        self._clock_seconds = -1  # whole second the tray clock currently shows
        # Global hotkey suspended by the user (tray menu → Pause hotkey).
        # Deliberately not a config key — see _toggle_hotkey_pause.
        self.hotkey_paused = False
        # Settings changed the hotkey while it was held; the listener for the
        # new one starts once it is let go and the app is idle — see
        # _register_hotkey.
        self._hotkey_waiting = False
        # (rewrite, recognized text) of the newest transcript when the
        # assistant changed it — memory only, for "Copy last transcript
        # without the assistant" (tray and floating icon menus). The rewrite
        # is what was inserted and stored, so without this an assistant that
        # mangled a dictation (or turned a meeting into a summary) left no way
        # back to the words themselves.
        self.assistant_original: tuple[str, str] | None = None
        # True while the newest transcript is one the history does not hold
        # (history off, or its write failed): "Copy last transcript" must then
        # not hand over the older one that happens to be stored (#489). Set by
        # the `process` worker next to `assistant_original`, read by the menu
        # handler on the main thread.
        self.last_transcript_unstored = False
        # When that transcript was recorded: "Transcribe again" on its take, or
        # on one recorded since, stores a newest transcript after all and ends
        # the refusal (#534, `failed_takes_flow.note_stored`).
        self.unstored_since = 0.0
        self._live_typer = None  # per-take live-typing worker (livetype.py)
        # True while one of the app's own windows has the focus, on something
        # that takes no text: an insertion would go nowhere, or press the
        # focused button. Kept on the main thread (_note_focus), read by the
        # workers right before they insert.
        self.own_window_focused = False
        self._quitting = False  # set by _quit; guards UI opened after shutdown
        self._quit_asking = False  # the "quit anyway?" question is open
        # True while a factory reset is running its (modal, nested) wizard —
        # see _factory_reset.
        self._resetting = False
        # True while a download is showing on the icon/tray (see _set_progress).
        self._progress_active = False
        # Latest update check result — populated on the main thread via
        # record_update_check() so the tray, Home alert bar and Updates page
        # stay in sync without re-querying GitHub on every open.
        self.available_update: Release | None = None
        self.available_releases: list[Release] = []
        self.update_checked_at: str = ""
        self.update_history_complete: bool = True
        # Automatic updates (#508, autoupdate.py) — idle on builds that
        # cannot replace their own exe, or while the setting is off.
        self.auto_updater = AutoUpdater(self)
        self.engine_fallback.sync()

    def post(self, kind: str, payload=None) -> None:
        """Thread-safe: queue an event for the main loop."""
        self.events.put((kind, payload))

    def notify(self, message: str, force: bool = False) -> None:
        """Thread-safe desktop notification: routed through the event queue so
        the tray's showMessage() is always invoked on the Qt main thread."""
        self.post("notify", (message, force))

    def progress(
        self, label: str | None, fraction: float | None, done: int = 0, total: int = 0
    ) -> None:
        """Thread-safe progress report for a running download (#110).

        The transcribers' download watchers and the updater call this from
        worker threads, so like notify() it only queues — the floating icon
        and the tray are updated by the main-thread drain. `label=None` means
        the download ended and the display goes back to the plain state icon —
        which is why `label` is annotated optional: that sentinel is the whole
        end-of-download protocol, not an accident.
        """
        self.post("progress", None if label is None else (str(label), fraction, done, total))

    def run(self) -> None:
        from PySide6.QtCore import QTimer
        from PySide6.QtWidgets import QApplication

        from .hotkey_guard import HotkeyGuard
        from .overlay import Overlay
        from .theme import apply_theme

        # sys.argv[:1] keeps our own --selftest/--version flags away from Qt.
        self.qapp = QApplication.instance() or QApplication(sys.argv[:1])
        self.qapp.setApplicationName(APP_NAME)
        self.qapp.setApplicationDisplayName(APP_NAME)
        # A tray app must survive with no open windows; otherwise closing the
        # settings window would quit it.
        self.qapp.setQuitOnLastWindowClosed(False)
        self._watch_focus()
        # Our own windows get the keys of a hotkey as well; no control may act
        # on them. Read per key press, so a changed combination needs no word.
        self._hotkey_guard = HotkeyGuard(self.qapp, lambda: _guarded_hotkeys(self))
        apply_theme(self.qapp)

        self.tray.start()
        if _instance_lock is not None:
            # A second launch of the app pings us instead of starting again;
            # surface this instance then (thread-safe via the event queue).
            _instance_lock.start_server(lambda: self.post("activate"))
        self._register_hotkey()
        self._sync_autostart()
        try:
            self.overlay = Overlay(self)
            self.overlay.set_visible(bool(self.cfg["overlay"]["enabled"]))
        except Exception:
            log.exception("could not create the floating overlay icon")
        if self.cfg.load_failed:
            # The settings exist but could not be read (locked/corrupt file):
            # the app is running on defaults right now, which looks like every
            # setting was reset — say so instead of letting the user discover
            # it hotkey by hotkey. Save() preserves the file as config.json.bad.
            self.notify(
                "The settings file could not be read — running on defaults. Stored "
                "transcripts, recordings and autostart stay, and new transcripts "
                "are kept too. Saving any setting preserves the old file as config.json.bad.",
                force=True,
            )
        # The relaunch after an automatic update comes back in the tray, the
        # way an autostart launch does — no window at an arbitrary moment.
        quiet_restart = self.auto_updater.start()
        if self.cfg.first_run:
            # Very first launch (no config file existed): walk the user through
            # the essential choices instead of dropping them into full Settings.
            QTimer.singleShot(300, self._run_onboarding)
        elif not self.cfg["start_in_tray"] and not quiet_restart:
            # Make the freshly started app visible instead of hiding in the
            # tray right away (configurable in Settings → General).
            QTimer.singleShot(300, self._open_settings)

        # With automatic updates running, their own first check is the startup
        # check (it runs whatever update_check_on_start says, see ADR-0014).
        if self.cfg["update_check_on_start"] and not checks_enabled(self.cfg):
            threading.Thread(
                target=self._startup_update_check, name="update-startup", daemon=True
            ).start()

        self._poll_timer = QTimer()
        self._poll_timer.timeout.connect(self._poll)
        self._poll_timer.start(100)
        if sys.platform != "win32":
            signal.signal(signal.SIGTERM, self._note_sigterm)
        log.info("%s %s started (hotkey: %s)", APP_NAME, __version__, self.cfg["hotkey"])
        self.qapp.exec()

    def _watch_focus(self) -> None:
        """Keep `own_window_focused` current: a focus that moves between the
        app's widgets and one that enters or leaves the app are two signals."""
        self.qapp.focusChanged.connect(self._note_focus)
        self.qapp.focusWindowChanged.connect(self._note_focus)

    def _note_focus(self, *_args) -> None:
        """The keyboard focus moved, inside the app or to or from it."""
        from .qtutil import own_window_takes_no_text

        self.own_window_focused = own_window_takes_no_text()

    # ------------------------------------------------------------- events

    def _note_sigterm(self, signum, _frame) -> None:
        """A logout or `kill`: have `_poll` quit, which lets go of the
        push-to-mute keys a take holds down in another app (BACKLOG 109). Only
        a flag, because this interrupts the main thread anywhere, also while
        it holds the lock of the event queue. A second one ends the process at
        once, as without this handler."""
        self._terminated = True
        signal.signal(signum, signal.SIG_DFL)

    def _poll(self) -> None:
        # Invoked every 100 ms by the QTimer, which re-arms itself.
        # Without the question of `_request_quit`: nobody may be there.
        if getattr(self, "_terminated", False) and not self._quitting:
            log.info("SIGTERM received")
            self._quit()
            return
        if sys.platform == "win32":
            _note_foreground()
        # What is still queued behind a quit is dropped: a hotkey press there
        # would start a take in an app that is already torn down. getattr: stubs.
        try:
            while not getattr(self, "_quitting", False):
                kind, payload = self.events.get_nowait()
                try:
                    self._handle(kind, payload)
                except Exception:
                    log.exception("error handling event %r", kind)
        except queue.Empty:
            pass
        if getattr(self, "_quitting", False):
            return
        if (
            # A combination saved while the old one was down (_register_hotkey).
            # Asked for here and not on the release, which may never come.
            getattr(self, "_hotkey_waiting", False)
            and self.state == STATE_IDLE
            and not _hotkey_held(self)
        ):
            self._register_hotkey()
        escape = getattr(self, "esc_cancel", None)
        if escape is not None:
            escape.tick()
        self._check_length_warning()
        self._check_silent_microphone()
        self._check_silence_auto_stop()
        self._tick_recording_clock()
        purge_when_due(self)
        tick_auto_update(self)
        if self.overlay is not None:
            # Rides this timer for the same reason the two calls above do: the
            # alternative is a second timer that would have to be started and
            # stopped with every take, and a pointer that has not moved costs
            # nothing here — the tick returns before it touches the window.
            # Last in the poll, so a bubble a drained event has just put up is
            # followed in the same tick. No try/except around it: the tick
            # swallows and logs its own failures, exactly like _poll_levels;
            # the None guard is the Overlay(self) construction in run(), which
            # is allowed to fail without taking the app with it.
            self.overlay.tick_cursor_preview()

    def _check_length_warning(self) -> None:
        """Warn once, shortly before the maximum length ends the running take.

        Rides the 100 ms timer that already drains the event queue instead of
        owning a timer that would have to be started and stopped with every
        take: the check is two comparisons on the main thread, and it can
        never outlive a recording it no longer belongs to.

        The cap is the one the running take was started with (`_start_recording`
        stores it), not a fresh read of the config: the two sources have
        different caps, so re-reading `max_seconds` here would warn a
        system-audio take about a limit that is not its own — and it is the
        value the recorder was opened with that this take really stops at.
        """
        if self._length_warned or self.state != STATE_RECORDING:
            return
        extend_by = length_extension(self._take_max_seconds, self._take_extend_step)
        message = length_warning_message(
            time.monotonic() - self._recording_started,
            self._take_max_seconds,
            extend_by=extend_by,
        )
        if message is None:
            return
        # Latched before notifying, so a failure downstream cannot turn this
        # into one notification per poll tick for the rest of the take.
        self._length_warned = True
        # Kept for the click on it (_extend_take): the text says which
        # notification it is, the take id that it still belongs to this take.
        self._length_offer = (message, self._recording_id) if extend_by else None
        self.notify(message)

    def _extend_take(self, message) -> bool:
        """A click on the max-length heads-up: keep the running take going.

        The heads-up used to be all the user got — wrap the sentence up in
        the closing seconds, or lose what is said past the cap. A meeting that
        overruns or a dictation that is not done yet is exactly where neither
        is wanted, so the notification offers more time and the click takes
        it: the recorder's cap moves up by `length_extension`, the stream is
        never interrupted, and a fresh heads-up comes before the new end.

        Returns whether `message` was that offer — True also when it can no
        longer be honoured (the take ended, or a later one is running; the
        click then does nothing, like a click on "Recording cancelled.") —
        and False for every other notification, which `_follow_notification`
        then handles as before. One click per offer: it is cleared first.
        """
        offer = self._length_offer
        if offer is None or message != offer[0]:
            return False
        self._length_offer = None
        if self.state != STATE_RECORDING or offer[1] != self._recording_id:
            log.info("max-length heads-up clicked after its take ended — nothing to extend")
            return True
        extend_by = length_extension(self._take_max_seconds, self._take_extend_step)
        cap = self.recorder.extend(extend_by) if extend_by else None
        if cap is None:
            # The cap was reached between the heads-up and the click: the
            # recorder has stopped and its auto-stop is already queued.
            self.notify(
                "Too late to keep recording — the maximum length was already reached."
            )
            return True
        from .tray import format_duration

        self._take_max_seconds = cap
        # Armed again, so the new end gets its own heads-up (and offer).
        self._length_warned = False
        log.info("take %s extended by the user to %d s", self._recording_id, cap)
        self.notify(f"Recording extended — it now stops by itself at {format_duration(cap)}.")
        return True

    def _check_silent_microphone(self) -> None:
        """Warn once, while the take is still running, when the microphone has
        delivered nothing but digital silence for its first seconds.

        Rides the 100 ms poll like `_check_length_warning` and looks exactly
        once per take, when it turns `_SILENT_MIC_CHECK_SECONDS` old (a few
        seconds of 16 kHz mono, so the one snapshot is cheap). Latched first,
        so a failure can never repeat every 100 ms. A capture shorter than it
        should be by then — a device slow to start delivering — is not judged:
        a false alarm sends the user to fix a microphone that works.
        """
        if self._silence_checked or self.state != STATE_RECORDING:
            return
        if time.monotonic() - self._recording_started < _SILENT_MIC_CHECK_SECONDS:
            return
        self._silence_checked = True
        if self._source != SOURCE_MIC:
            return
        try:
            audio = self.recorder.snapshot()
        except Exception:
            log.debug("could not read the running take for the silence check", exc_info=True)
            return
        if len(audio) < SAMPLE_RATE * (_SILENT_MIC_CHECK_SECONDS - 1):
            return
        message = silent_microphone_message(_clip_verdict(audio), self._source)
        if message is None:
            return
        log.warning(
            "the microphone delivered only silence in the first %.0f s of the take",
            _SILENT_MIC_CHECK_SECONDS,
        )
        # Forced for the reason the finished take's "silent" message is: a
        # device the user has to fix, not a status to be suppressed.
        self.notify(message, force=True)

    def _check_silence_auto_stop(self) -> None:
        """End a toggle-mode microphone take once it has gone quiet after
        speech for `auto_stop_silence` seconds (`diagnostics.SilenceWatch`).

        Rides the 100 ms poll like the two checks above and reads only the
        audio that arrived since the previous tick (`snapshot(start_frame=…)`),
        so the cost per tick stays one tenth of a second of samples however
        long the take runs. Stops through `_finish_recording`, exactly like a
        second hotkey press, so the take is transcribed and inserted as usual.
        A capture that cannot be read is left alone — the hotkey still works.
        """
        watch = self._silence_watch
        if watch is None or self.state != STATE_RECORDING:
            return
        try:
            audio = self.recorder.snapshot(start_frame=self._silence_frame)
            if not len(audio):
                return
            self._silence_frame += len(audio)
            due = watch.feed(_block_peaks(audio))
        except Exception:
            log.debug("could not read the running take for the silence auto-stop", exc_info=True)
            return
        if not due:
            return
        self._silence_watch = None  # once per take, whatever happens below
        log.info("stopping the take after %.0f s of silence", watch.seconds)
        # Guarded like every handler `_poll` drains: a failure here must not
        # cost this tick the clock, the purge and the cursor preview below.
        try:
            self._finish_recording()
        except Exception:
            log.exception("could not stop the take after the silence")

    def _processing_elapsed(self) -> float:
        """Seconds the running transcription has taken, 0 outside one."""
        if self.state != STATE_PROCESSING:
            return 0.0
        return max(0.0, time.monotonic() - self._processing_started)

    def _tick_recording_clock(self) -> None:
        """Count the running take up in the tray status and on the floating
        icon, once per second — and, once it has run for
        `_PROCESSING_CLOCK_AFTER_S`, the transcription that follows it.

        Rides the 100 ms timer that already drains the event queue (same
        reasoning as the length warning) and only touches the two surfaces when
        the whole second changed — the labels are rebuilt once a second, not
        sixty times. `_set_state` writes the clock-free label on every
        transition, so leaving RECORDING clears the counter by itself.

        Every surface is fed, and each in its own try: the floating icon is
        the control that never leaves the screen while the user speaks, the
        Home hero is the one in front of whoever dictates from the window, so
        a take clock only the tray carries is missing exactly where it is being
        looked for — and a failure on one of them must not cost the others
        their update.
        """
        if self.state == STATE_RECORDING:
            seconds = int(time.monotonic() - self._recording_started)
        elif self.state == STATE_PROCESSING:
            seconds = int(self._processing_elapsed())
            if seconds < _PROCESSING_CLOCK_AFTER_S:
                # A dictation is transcribed before this; its surfaces keep the
                # plain "Transcribing…" instead of flashing a 0:01.
                return
        else:
            self._clock_seconds = -1
            return
        if seconds == self._clock_seconds:
            return
        self._clock_seconds = seconds
        try:
            self.tray.set_elapsed(seconds)
        except Exception:
            log.debug("could not update the tray recording clock", exc_info=True)
        if self.overlay is not None:
            try:
                self.overlay.set_elapsed(seconds)
            except Exception:
                log.debug("could not update the overlay recording clock", exc_info=True)
        if self._settings_window is not None:
            # Same handling as in _set_state: a window already deleted by
            # _open_settings raises RuntimeError on attribute access, and a
            # clock tick must never be what takes the app down.
            try:
                self._settings_window.set_app_elapsed(seconds)
            except RuntimeError:
                self._settings_window = None
            except Exception:
                log.debug("could not update the Home recording clock", exc_info=True)

    def _handle(self, kind: str, payload) -> None:
        if kind == "toggle":
            source = event_source(payload)
            if self.state == STATE_IDLE:
                self._start_recording(source)
            elif self.state == STATE_RECORDING:
                if _take_source(self) != source:
                    _notify_source_busy(self, source)
                else:
                    self._finish_recording()
            else:
                self.notify(_still_busy_message(self))
        elif kind == "hotkey_press":
            source = event_source(payload)
            # That source's own mode: the two hotkeys are configured
            # separately, and reading the microphone's mode for a system-audio
            # press would leave a hold-mode take running with no release.
            if hotkey_mode(self.cfg, source) == "hold":
                # push-to-talk: start on press, stop on release
                if self.state == STATE_IDLE:
                    self._start_recording(source)
                elif self.state == STATE_RECORDING and _take_source(self) != source:
                    _notify_source_busy(self, source)
                elif self.state == STATE_PROCESSING:
                    # Same feedback as the toggle branch: the user is already
                    # speaking into a dead mic — silence here loses dictation.
                    self.notify(_still_busy_message(self))
            else:
                self._handle("toggle", source)
        elif kind == "hotkey_release":
            source = event_source(payload)
            if (
                # Whatever the mode says now: only a hold-mode listener reports
                # a release, and Save may have come between it and this event.
                self.state == STATE_RECORDING
                # Only the source that started this take may stop it: releasing
                # the *other* hotkey mid-take would insert a recorded meeting
                # into whatever window the dictation was meant for.
                and _take_source(self) == source
            ):
                self._finish_recording()
        elif kind == "preview_text":
            if self.overlay is not None and self.state == STATE_RECORDING:
                self.overlay.show_live(str(payload))
        elif kind == "flash_text":
            if self.overlay is not None and self.cfg["overlay"]["show_preview"]:
                self.overlay.flash(str(payload))
        elif kind == "toggle_hotkey_pause":
            self._toggle_hotkey_pause()
        elif kind == "toggle_overlay":
            ocfg = self.cfg["overlay"]
            ocfg["enabled"] = not ocfg["enabled"]
            if not self.cfg.save():
                self.notify("Could not save the settings — see the log file.", force=True)
            if self.overlay is not None:
                self.overlay.set_visible(bool(ocfg["enabled"]))
            self.tray.set_state(self.state)  # refresh the "Show floating icon" tick
            self._sync_overlay_switch()
        elif kind == "hide_overlay":
            self._hide_overlay()
        elif kind == "set_language":
            self._set_language(str(payload))
        elif kind == "set_input_device":
            self._set_input_device(payload)
        elif kind == "toggle_assistant":
            self._toggle_assistant()
        elif kind == "reset_overlay_position":
            self._reset_overlay_position()
        elif kind == "unload_model":
            self._unload_model()
        elif kind == "cancel":
            if self.state == STATE_PROCESSING:
                self._withhold_transcript()
            else:
                self._cancel_recording()
        elif kind == "escape":
            # The setting again: it may have been switched off during the take.
            if self._owns_take(payload) and self.cfg["esc_cancels"]:
                self._cancel_recording()
        elif kind == "copy_last":
            self._copy_last_transcript()
        elif kind == "copy_original":
            self._copy_original_transcript()
        elif kind == "copy_text":
            self._copy_transcript(str(payload))
        elif kind == "auto_stop":
            if self._owns_take(payload):
                # The two sources have their own caps, so the message names
                # which one hit. The microphone wording is unchanged — it is
                # the sentence the rest of the app documents.
                extra = "" if _take_source(self) == SOURCE_MIC else " for system audio"
                self.notify(f"Maximum recording length{extra} reached.")
                self._finish_recording()
        elif kind == "stream_died":
            # The input stream ended on its own (device unplugged, PortAudio
            # abort): finish with what was captured instead of showing a
            # recording that silently stopped listening. Named after the source
            # that died — "the microphone stream" for a system-audio take would
            # send the user to a device that is working fine.
            if self._owns_take(payload):
                self.notify(
                    f"The {source_label(_take_source(self))} stream ended unexpectedly.",
                    force=True,
                )
                self._finish_recording()
        elif kind == "done":
            self.running_take = None
            end_retry(self)  # before the state change: its re-render reads it
            self._set_state(STATE_IDLE)
        elif kind == "take_kept":
            refresh_history_page(self)
        elif kind == "retry_take":
            self._retry_take(payload)
        elif kind == "transcribe_file":
            self._transcribe_file(payload)
        elif kind == PLAYBACK_DONE:
            player = getattr(self, "player", None)  # stubs borrow _handle too
            if player is not None:
                player.finished(payload)
        elif kind == "notify":
            message, force = payload if isinstance(payload, tuple) else (payload, False)
            self.tray.notify(str(message), force=bool(force))
        elif kind == "progress":
            self._set_progress(payload)
        elif kind == "activate":
            self._activate_from_second_launch()
        elif kind == "settings":
            self._open_settings()
        elif kind == "updates":
            self._open_updates()
        elif kind == "update_check_result":
            if isinstance(payload, tuple) and len(payload) == 3:
                releases, checked_at, complete = payload
            elif isinstance(payload, tuple) and len(payload) == 2:
                releases, checked_at = payload
                complete = True
            else:
                releases, checked_at, complete = [], "", True
            self.record_update_check(releases, checked_at, complete=bool(complete))
            if self.available_update is not None:
                self.notify(
                    f"Update available: {self.available_update.tag} — open Updates to review and install."
                )
        elif kind == ENGINE_FALLBACK_EVENT:
            if self.engine_fallback.apply(bool(payload)):
                self._show_running_engine()
        elif kind == AUTO_UPDATE_EVENT:
            self.auto_updater.handle(payload)
        elif kind == "help":
            topic = payload.strip() if isinstance(payload, str) else ""
            self._open_help(topic)
        elif kind == "history":
            self._open_history()
        elif kind == "open_config":
            self._open_config_folder()
        elif kind == "open_log":
            self._open_log_file()
        elif kind == "notification_clicked":
            self._follow_notification(payload)
        elif kind == "factory_reset":
            self._factory_reset()
        elif kind == "quit_request":
            from PySide6.QtCore import QTimer

            # From its own timer, for the reason _factory_reset gives: the
            # question inside this slot would keep the queue from draining, and
            # with it the hotkey press that ends the take it asks about.
            QTimer.singleShot(0, self._request_quit)

    # ---------------------------------------------------------- recording

    def _owns_take(self, recording_id) -> bool:
        """Whether a recorder-originated event still belongs to the running take.
        `auto_stop`/`stream_died` are posted from PortAudio's callback thread and
        can sit up to 100 ms in the queue, so one from take A drained after a
        stop-A/start-B pair would otherwise stop take B with A's message."""
        if self.state != STATE_RECORDING:
            return False
        return recording_id is None or recording_id == self._recording_id

    @property
    def recording_source(self) -> str:
        """Which source the running (or most recent) take records from.

        The tray labels its two start/stop entries from this, so that surface
        reads a public property rather than the private attribute — and gets
        the same answer `_handle` routes by.
        """
        return _take_source(self)

    def _rescan_devices(self) -> bool:
        """For a take that cannot go by the device list any more: have
        PortAudio list the devices again (`device_scan.rescan`). False when
        nothing was re-scanned."""
        # Its stream would rule the re-scan out, and the take ends it anyway.
        _stop_playback(self)
        sources = (SOURCE_MIC, SOURCE_SYSTEM)
        unnamed = [key for key in sources if not device_picks.stored(self.cfg, key).name]
        try:
            scan = device_picks.rescan(self.cfg)
        except Exception:
            log.exception("could not re-scan the audio devices")
            return False
        if scan is None:
            return False
        self._refill_device_lists(scan)
        for source in unnamed:
            _say_adopted_device(self, source)
        return True

    def _refill_device_lists(self, scan: device_scan.Scan) -> None:
        """The device lists on screen hold the indices of the old list: Save
        would store a stranger if the open window were not refilled."""
        for window in (self._settings_window, self._wizard):
            if window is None:
                continue
            try:
                window.devices_rescanned(scan)
            except Exception:  # RuntimeError: the window is already deleted
                log.warning("could not refill an open device list", exc_info=True)

    def _start_recording(self, source: str = SOURCE_MIC, *, rescanned: bool = False) -> None:
        """Start a take from `source`. `rescanned` marks the second attempt, on
        the device list read anew after the first could not go by the old."""
        # Reserved before start(): the callbacks are handed to the recorder
        # here, and a stream that dies during start() already fires them.
        take = self._recording_id + 1
        system = source == SOURCE_SYSTEM
        pick = device_picks.stored(self.cfg, source)
        if system:
            scfg = self.cfg["system_audio"]
            # A refusal means REFUSE the take — it does NOT mean "the system
            # default", the one place this contract differs from
            # resolve_input_device. The default input *is* a microphone:
            # recording the room while the user asked for what the computer
            # plays is a wrong result, not a degraded one, and nothing about
            # the transcript would give it away (system_audio.py). Read by
            # name, because the two functions have the identical signature and
            # only the flag cannot be mistaken for the sibling's meaning.
            choice = resolve_loopback_device(
                scfg["device"], name=pick.name, missing=pick.missing
            )
            device, device_note = choice.index, choice.note
        else:
            # PortAudio indices are positional: unplugging the configured
            # microphone (or plugging anything else in) makes the stored index
            # point at nothing or at another device. Resolve before opening the
            # stream so the take survives on the system default instead of dying
            # with a raw PortAudio error naming no fix.
            device, device_note = resolve_input_device(
                self.cfg["input_device"], name=pick.name, missing=pick.missing
            )
        # After the resolution, whose reading of the list may be this session's
        # first scan. Once: what the new list does not have is not there.
        unusable = device_note is not None or (
            system and pick.index is None and _look_for_default_output(self, rescanned)
        )
        if not rescanned and _devices_outdated(source, pick, unusable):
            if self._rescan_devices():
                self._start_recording(source, rescanned=True)
                return
            if device_scan.inputs_changed():
                # Something still has a stream open, a playback on its way out
                # for one, and by the old list any device may be another one.
                self.notify(
                    "The audio devices have just changed while one was still in use — "
                    "nothing was recorded. Press the hotkey again.",
                    force=True,
                )
                return
        if system:
            if choice.refuse:
                note = choice.note or (
                    "No device for recording what the computer plays was found — "
                    "nothing was recorded. " + system_audio_help()
                )
                log.warning("system-audio take refused: %s", note)
                # Forced: nothing at all was recorded, and the note is the only
                # place the fix is named.
                self.notify(note, force=True)
                return
            cap = clamp_setting("system_audio.max_seconds", scfg["max_seconds"], 10, 3600)
        else:
            cap = clamp_setting("max_seconds", self.cfg["max_seconds"], 10, 3600)
        try:
            self.recorder.start(
                device=device,
                max_seconds=cap,
                on_limit=lambda: self.post("auto_stop", take),
                on_ended=lambda: self.post("stream_died", take),
                # A loopback device is why the recorder has this switch: many
                # offer only 48 kHz stereo, and letting WASAPI convert beats
                # resampling in our own callback. Deliberately off for the
                # microphone, which opens at 16 kHz mono wherever it can — and
                # where it cannot, the recorder's native-format fallback (not
                # gated on this switch) records at the device's own rate and
                # converts in the callback instead of losing the take.
                os_convert=system,
            )
        except Exception as exc:
            # A device unplugged since PortAudio listed it only shows here: it
            # is still in the list. Once, with everything resolved anew.
            if not rescanned:
                log.warning("could not start recording — re-scanning the devices", exc_info=True)
                if self._rescan_devices():
                    # Spent: a late event of the failed stream carries this id
                    # and must not end the take that follows.
                    self._recording_id = take
                    self._start_recording(source, rescanned=True)
                    return
            log.exception("could not start recording")
            if "querying device -1" in str(exc):  # PortAudio's "no default input"
                reason = (
                    "no microphone was found. Connect one, or pick it in Settings → Audio."
                )
            else:
                reason = str(exc)
            self.notify(f"Could not start recording: {reason}", force=True)
            return
        if device_note is not None:
            if not system:
                log.warning(
                    "input device %s (%r) is gone — recording with the system default",
                    pick.index, pick.name,
                )
            # The system-audio case logs inside resolve_loopback_device, which
            # is where both device *names* are known.
            # Forced (this is a device problem the user has to fix in the
            # settings), but only once per disappearance: the alternative is an
            # interruption before every dictation until the microphone comes
            # back. Per source, so the two cannot suppress each other.
            gone = pick.missing or (pick.index, pick.name)
            if self._device_fallback_notified.get(source) != gone:
                self._device_fallback_notified[source] = gone
                self.notify(device_note, force=True)
        else:
            # Plugged back in — re-arm, so a second disappearance is reported
            # again instead of being swallowed by the first one's marker.
            self._device_fallback_notified[source] = object()
            _name_picked_device(self, source)
        self._source = source
        self._take_max_seconds = cap
        self._take_extend_step = cap
        self._length_offer = None
        # Bump on every take so a lingering worker from a previous recording
        # sees a changed id and exits, even if this take has no worker. Before
        # the state change: _set_state re-enters RECORDING first, and a stale
        # worker that wakes in between must not mistake it for its own take.
        self._recording_id = take
        self._recording_started = time.monotonic()
        self._length_warned = False
        self._silence_checked = False
        try:
            self._silence_watch = _silence_watch(self.cfg, source)
        except Exception:
            log.exception("could not set up the silence auto-stop — the hotkey stops this take")
            self._silence_watch = None
        self._silence_frame = 0  # the recorder counts this take's frames from 0
        self._clock_seconds = -1  # the next poll renders this take's 0:00
        self._set_state(STATE_RECORDING)
        # Not for a system-audio take: the loopback device records what the
        # computer plays, so the start cue (up to ~0.75 s) would land in the
        # take itself, masking its first words and inviting Whisper to
        # transcribe the tone. The overlay and tray still show the state;
        # the stop cue plays after recorder.stop() and is safe for both.
        if source != SOURCE_SYSTEM:
            self._beep("start")
        ocfg = self.cfg["overlay"]
        # The overlay preview may run for both sources — it only shows text.
        #
        # THE TRAP: the bubble's own visibility rule and this gate — the
        # *producer* of the text in it — are two different conditions, and
        # they drifted apart once already (#196). `Overlay.set_state` puts the
        # bubble up on `live_preview` alone, so with the cursor anchor and the
        # floating icon switched off it came up at the pointer reading
        # "● Listening…" and nothing ever replaced that: neither
        # `_live_preview_loop` nor a `post_preview=True` LiveTyper had been
        # started. Any change to either condition has to be made to both.
        #
        # `enabled` still counts for the icon anchor: there `_show_bubble`
        # refuses to draw beside an icon that is not on screen, so a decode
        # loop for it would spend the model on partials thrown away. Hence the
        # anchor-aware gate rather than dropping `enabled` outright.
        #
        # Imported here, not at module scope: overlay.py imports PySide6 at
        # module scope, and app.py is what `python -m listen_to_me --version`
        # loads — a hoisted import here would pull Qt into a flag that must
        # load none of it (measured, not assumed). Same rule as `run()`'s own
        # `from .overlay import Overlay`; by the time a take starts, that one
        # has long since put the module in sys.modules.
        from .overlay import ANCHOR_CURSOR, preview_anchor

        want_preview = bool(
            ocfg["live_preview"]
            and (
                ocfg["enabled"]
                # Narrowed through overlay's own reader, so an unplaceable
                # hand-edited value gates like the icon it degrades to.
                or preview_anchor(ocfg.get("preview_anchor")) == ANCHOR_CURSOR
            )
        )
        self._live_typer = None
        # Live typing is the microphone's alone. _live_typing_gate reasons about
        # the *microphone* hotkey — whether our own injected keystrokes could
        # re-fire it — which says nothing at all about the system-audio combo;
        # and typing a meeting into the focused window while it is still being
        # recorded is not what the second source is for.
        if self.cfg["live_typing"] and not system:
            reason = self._live_typing_gate()
            if reason is None:
                # The live typer runs the decode loop, so it also feeds the
                # overlay preview — never both loops competing for the model.
                self._live_typer = LiveTyper(self, self._recording_id, post_preview=want_preview)
                self._live_typer.start()
            else:
                log.info("live typing stays off for this take: %s", reason)
        if self._live_typer is None:
            if want_preview:
                threading.Thread(
                    target=self._live_preview_loop,
                    args=(self._recording_id,),
                    name="live-preview",
                    daemon=True,
                ).start()
            else:
                # Neither the live typer nor the preview loop will load the
                # model for this take, so nothing else would — and the load
                # would land after the last word instead of during the take.
                self._warm_up_model()

    def _live_typing_gate(self) -> str | None:
        """Why live typing must stay off for this take (None = it can run).

        Asked about the microphone hotkey only, because live typing itself is
        microphone-only (see `_start_recording`): every rule below is about our
        own injected keystrokes re-firing the combination that started the take.

        Hold mode is only safe with a hotkey that (a) contains no modifier —
        off Windows the modifier state can't be polled while the chord is held,
        and on Windows a held modifier would defer every chunk to the very end
        anyway — and (b) contains no key our own typing could synthesize (a
        character key or Space), which the hold listener would misread as the
        hotkey being released, stopping the recording mid-sentence.

        Toggle mode tolerates modifier chords (our plain typing never completes
        them), but a bare typable key as the toggle hotkey would be pressed by
        our own injected keystrokes and toggle-stop the take mid-sentence.

        A push-to-mute keybind with a modifier keeps that key down for the whole
        take, whatever the hotkey is (`modifier_hold_target`).
        """
        if not hasattr(self.transcriber, "preview_segments"):
            return "backend provides no live segments"
        try:
            has_modifier, has_typable = Hotkeys.combo_flags(self.cfg["hotkey"])
        except Exception:
            log.exception("could not analyze the hotkey combo")
            return "hotkey combo could not be analyzed"
        if self.cfg["hotkey_mode"] == "hold":
            if has_modifier:
                return "hold-mode hotkey contains a modifier key"
            if has_typable:
                return "hold-mode hotkey contains a typable key"
        elif has_typable and not has_modifier:
            return "hotkey is a bare typable key our own typing would press"
        target = modifier_hold_target(self.cfg["integrations"])
        if target is not None:
            return f"muting {target.get('name') or 'an app'} holds a modifier key down"
        return None

    def _take_active(self, recording_id: int) -> bool:
        """Whether the given take is still recording and hasn't been superseded
        by a newer one. Polled by per-take workers (live typing)."""
        return self.state == STATE_RECORDING and recording_id == self._recording_id

    def _finish_recording(self) -> None:
        live, self._live_typer = self._live_typer, None
        audio = None
        if self.recorder.thread_bound or self.recorder.seconds < MIN_TAKE_SECONDS:
            # Not left to the worker when no other thread may stop it, nor when
            # the take is perhaps too short to keep, which only all of it can
            # tell: whoever let go too early presses again at once, and that
            # press is refused while a take is processed.
            audio = self.recorder.stop()
            if len(audio) / SAMPLE_RATE < MIN_TAKE_SECONDS:
                # In place of the stop cue — played one after the other, the
                # second would only cut the first off.
                self._beep("fail")
                if live is not None:
                    live.hand_over()  # discarded: the worker must not type into idle
                self._set_state(STATE_IDLE)
                self.notify(too_short_message(self.cfg, _take_source(self)))
                return
        # Before the state is announced: what shows it asks whether this take is
        # inserted (`tray.never_inserted`), and a file's flag stays until now.
        self._withhold = withhold = threading.Event()
        self._set_state(STATE_PROCESSING)
        # The source travels with the take, not read from self in the worker:
        # the next take may start while this one is still being transcribed,
        # and the assistant profile belongs to the audio being processed.
        threading.Thread(
            target=self._end_take,
            args=(audio, live, _take_source(self), withhold),
            name="process",
            daemon=True,
        ).start()

    def _end_take(self, audio, live, source: str, withhold: threading.Event) -> None:
        """Worker thread: stop the recorder and `_process` what it recorded —
        `audio`, when `_finish_recording` has stopped it already. Stopping waits
        for the audio driver, and on the main thread the app hung with it (#543)."""
        try:
            if audio is None:
                audio = self.recorder.stop()
        except Exception as exc:
            log.exception("could not stop the recording")
            if live is not None:
                live.hand_over()
            self._beep("fail")
            self.notify(f"The recording could not be read: {exc}", force=True)
            self.post("done")  # or the app would stay in "Transcribing…"
            return
        self._beep("stop")
        self._process(audio, live, source, withhold)

    def _cancel_recording(self) -> None:
        if self.state != STATE_RECORDING:
            return
        self.recorder.stop()
        # Live-typed text stays where it is — append-only typing has no way to
        # take it back. hand_over() (result discarded) disarms the worker for
        # good: relying on the state change alone leaves a window where a
        # worker mid-tick still types the cancelled take's pending text.
        live, self._live_typer = self._live_typer, None
        if live is not None:
            live.hand_over()
        self._set_state(STATE_IDLE)
        self.notify("Recording cancelled.")

    def _withhold_transcript(self) -> None:
        """"Don't insert this transcript": the cancel entry while a take is
        being transcribed.

        A fifteen-minute system-audio take can transcribe for minutes, and by
        the time it is done the cursor is wherever the user went in between —
        the text would be pasted into that window. Decoding cannot be stopped
        halfway, but the result can be kept away from the cursor: the worker
        checks this take's Event right before inserting and stores the
        transcript in the history instead. Main thread only (an event handler).
        """
        if self.state != STATE_PROCESSING:
            return
        if getattr(self, "retrying_take", None):
            # A retried recording (#363) never reaches the cursor, so there is
            # nothing to hold back — and "it will be in Settings → History" or
            # "it will be discarded" would both be guesses about a transcript
            # whose way out (history or clipboard) the worker decides.
            self.notify(RETRY_WITHHOLD)
            return
        with self._withhold_lock:
            withhold = self._withhold
            if withhold is not None:
                withhold.set()
        if withhold is None:
            # The worker has already started inserting (it drops the Event
            # when it does): saying "will not be inserted" now would be a lie.
            self.notify("Too late — the transcript is already being inserted.")
            return
        log.info("the running transcription will not be inserted (user request)")
        self.notify(withheld_message(bool(self.cfg["history_enabled"]), done=False))

    def _retry_take(self, take_id) -> None:
        """Settings → History → Retry: transcribe a take's kept audio again
        (#363) — a failed one, or any other kept recording (#506), whatever
        its status. Main thread (an event handler).

        Only from idle: the take runs through `_process` like a finished
        recording, so it holds PROCESSING — which blocks a new take exactly
        as a transcription after a recording does — and the worker's "done"
        brings the app, and the History page `_set_state` re-renders, back.
        The audio is read by the worker, not here: an hour-long take is a
        long read to freeze the window for. The tray's "Don't insert this
        transcript" answers a retry on its own (`_withhold_transcript`).
        """
        if self.state != STATE_IDLE:
            self.notify(RETRY_BUSY, force=True)
            refresh_history_page(self)  # the button already reads "Retrying…"
            return
        try:
            # Looked up and pinned in one step: the purge must not take the
            # take while it is retried (FailedTakes.pin); "done" unpins it.
            entry = self.failed_takes.pin(take_id)
        except Exception:
            log.exception("could not read the recordings kept for a retry")
            self.notify(RETRY_UNREADABLE, force=True)
            refresh_history_page(self)
            return
        if entry is None:
            self.notify(RETRY_GONE, force=True)
            refresh_history_page(self)
            return
        log.info("retrying the transcription of the kept recording %s", entry["id"])
        self.retrying_take = entry["id"]
        self._set_state(STATE_PROCESSING)
        threading.Thread(
            target=self._process,
            args=(None, None, entry["source"]),
            kwargs={"retry": entry},
            name="retry",
            daemon=True,
        ).start()

    def _transcribe_file(self, path) -> None:
        """Settings → History → "Transcribe a file…" (`audio_file`). Main thread
        (an event handler), and only from idle, for the reasons `_retry_take`
        gives. Only with the history on, where the transcript goes."""
        if self.state != STATE_IDLE or not self.cfg["history_enabled"]:
            busy = self.state != STATE_IDLE
            self.notify(audio_file.BUSY if busy else audio_file.HISTORY_OFF, force=True)
            return
        self._withhold = take = audio_file.FileTake(path)
        self._set_state(STATE_PROCESSING)
        threading.Thread(
            target=self._process_file, args=(take,), name="file", daemon=True
        ).start()

    def _process_file(self, take: audio_file.FileTake) -> None:
        """Worker thread: decode the file and `_process` it like a finished take."""
        try:
            audio = audio_file.load(take.path)
        except Exception as exc:
            log.warning("could not read %s", take.path, exc_info=True)
            self.notify(audio_file.load_error_message(take.path, exc), force=True)
            self.post("done")
            return
        self._process(audio, None, SOURCE_FILE, take)

    def _process(
        self,
        audio,
        live=None,
        source: str = SOURCE_MIC,
        withhold: threading.Event | None = None,
        *,
        retry: dict | None = None,
    ) -> None:
        """Worker thread: transcribe, optionally refine, insert at the cursor.

        With live typing (`live` is this take's LiveTyper), part of the
        transcript was already typed while recording: only the audio after its
        committed offset is transcribed here, and only the still-missing text
        is typed (never pasted). The assistant is skipped in that case — it
        rewrites the whole text, but the typed part can't be taken back
        (append-only by design).

        `source` is the take's recording source and only decides which
        assistant profile post-processes the transcript — a dictation wants
        punctuation, a recorded meeting wants minutes (assistant.profile).

        `withhold` is this take's "Don't insert this transcript" flag (see
        _withhold_transcript): once set, the transcript is stored in the
        history and nothing more reaches the cursor or the clipboard.

        `retry` is the entry of a kept recording transcribed again (#363,
        #506, see `_retry_take`): `audio` is None then and read from the store
        here. Its transcript goes through every step a take's does — filler
        filter, implausibility check, the assistant profile of its source,
        replacement rules — but never to the cursor (`failed_takes_flow.finish_retry`).

        A fresh take's audio is kept before anything else happens to it
        (`failed_takes_flow.KeptTake`, #506), and every way out of here
        settles that recording: "ok", "empty" or "failed"."""
        # The whole take, kept before live typing slices the already committed
        # part off `audio` below: a recording that produced no text is
        # diagnosed from everything the microphone delivered, not from
        # whatever tail was left over — and it is what is kept for a retry.
        captured = audio
        engine = TakeEngine(self)  # the one the checks below ask about, too
        # This take's recording in the store, "pending" until one of the ways
        # out below settles it. Outside the try, so the failure path can
        # always read it; it never raises (and never costs the take).
        take = KeptTake(self, captured, source) if retry is None else None
        if take is not None:
            self.running_take = take
            if take.entry is not None:
                # Its "Transcribing…" row: an open History page is otherwise
                # not told before the transcription is over (#534).
                self.post("take_kept")
        try:
            if retry is not None and audio is None:
                audio = captured = self.failed_takes.load_audio(retry["id"])
            prefix = ""
            pending, typed_any = "", False
            if live is not None:
                # Wait for a decode that was mid-tick to finish; the loop
                # itself exits promptly once the state left RECORDING.
                live.join(timeout=60)
                if live.is_alive():
                    log.warning("live typing worker still busy — using its last committed state")
                # Take the untyped remainder over even when the worker outlived
                # the join: a hung decode/injection that resumes later must not
                # type its `pending` a second time (duplicate words).
                pending, typed_any = live.hand_over()
                prefix = live.committed_text
                audio = audio[live.committed_frames :]
            text = ""
            if len(audio) / SAMPLE_RATE >= MIN_TAKE_SECONDS:
                # Once more by itself after a failure, for a fresh take
                # ("transcription_auto_retry"); a manual retry runs once.
                try:
                    text = transcribe(self, engine, audio, auto_retry=retry is None)
                except Exception as exc:
                    _fallback_take_failed(self, exc, engine.transcriber)
                    raise
            full_text = f"{prefix} {text}" if prefix and text else (prefix or text)
            if not full_text:
                no_speech(self, captured, source, _clip_verdict(captured), retry, take)
                return
            # Text this take already put at the cursor. Live typing is
            # append-only and cannot take anything back, so the filler filter
            # below must not run once something was typed: dropping the
            # transcript then would leave the typed part on screen while the
            # app reports "no speech" and writes nothing to the history — the
            # one outcome worse than the hallucination itself. Armed but silent
            # live typing (nothing committed, nothing pending) is not that
            # case, and the filter applies to it normally.
            typed_already = live is not None and bool(typed_any or prefix)
            if self.cfg["filler_filter"] and not typed_already:
                # Before the assistant and before apply_replacements: there is
                # nothing to gain from sending a hallucination to an LLM, and a
                # replacement rule that rewrote it would only hide it from the
                # filter. Applies to both sources — a silent loopback device
                # produces exactly the same invented sentence.
                matched = is_filler(full_text, self.cfg["filler_phrases"])
                if matched == EMPTY_TRANSCRIPT:
                    # A fixed marker, not one of the configured phrases —
                    # printing it as one would invent a list entry. Dropped
                    # whatever the audio says, unlike a phrase match below:
                    # there is no letter and no digit in this transcript, so
                    # nothing anybody said can be lost with it, and a lone
                    # ellipsis or music glyph at the cursor is not a take
                    # somebody wants back.
                    log.info("transcript dropped: no letter or digit in %.60r", full_text)
                    no_speech(
                        self, captured, source, _clip_verdict(captured), retry, take,
                        "Dropped — the transcript held no letter or digit.",
                    )
                    return
                if matched is not None:
                    # The phrase list alone cannot tell a hallucinated "Vielen
                    # Dank." from a dictated one — the clip can. This filter
                    # exists for a take with NO speech (near-silence decodes to
                    # a subtitle-style closing phrase, with high confidence),
                    # so a take that *had* speech is never filtered however it
                    # reads: two of the shipped phrases are complete messages
                    # people dictate constantly in this project's own default
                    # language, and dropping one leaves nothing at the cursor,
                    # nothing in the history and nothing on the clipboard —
                    # there is no recovery path from it at all.
                    verdict = _clip_verdict(captured)
                    if verdict not in _NO_SIGNAL_VERDICTS:
                        # Includes a verdict that could not be computed: fail
                        # towards keeping the user's words.
                        log.info(
                            "filler phrase %r kept — the clip carries a signal (verdict %r)",
                            matched, verdict,
                        )
                    else:
                        log.info(
                            "transcript dropped as filler: %.80r matched the phrase %r "
                            "(clip verdict %r)",
                            full_text, matched, verdict,
                        )
                        # Reported exactly like a take that produced no text at
                        # all, which is what this take really was: nothing is
                        # inserted, and nothing goes into the history either.
                        no_speech(self, captured, source, verdict, retry, take, EMPTY_FILLER)
                        return
            if not typed_already:
                # A decoder loop, a prompt echo or more text than the audio can
                # hold is not what was said (#293) — kept in the history, never
                # pasted. Skipped after live typing like the filter above, and
                # only the Whisper backends read the prompt they could echo.
                seconds = len(audio) / SAMPLE_RATE
                # Asked of the engine that ran, not of the config, which names
                # the main engine also while the VRAM fallback transcribes
                # (#534). getattr: `_process` runs on stubs without the name.
                backend = getattr(engine.transcriber, "backend", self.cfg["backend"])
                whisper = backend in ("faster-whisper", "openvino")
                prompt = self.cfg["initial_prompt"] if whisper else ""
                # What the decode actually read, where the backend says: the
                # OpenVINO one gives a take under 3 s of (trimmed) audio no
                # prompt at all, and a prompt nobody gave cannot be echoed —
                # "Kubernetes, Docker, Helm." is then just those three words.
                prompt = getattr(engine.transcriber, "last_prompt", prompt)
                # The length rule only for the microphone: nobody speaks 30
                # characters a second, but a recording played at 2× does. The
                # loop and echo rules hold for both sources.
                measured = seconds if source == SOURCE_MIC else None
                reason = implausible_reason(full_text, measured, prompt)
                if reason:
                    log.warning(
                        "transcript not inserted — %s (%d chars from %.1fs)",
                        reason, len(full_text), seconds,
                    )
                    if live is None:
                        # Stored as the normal path stores a transcript, with
                        # the user's replacement rules applied (not after live
                        # typing, which skips them as well).
                        rules = parse_replacements(self.cfg["replacements"])
                        corrected = _apply_rules(full_text, rules)
                        if replacements_left_nothing(full_text, corrected, rules):
                            emptied_by_rules(self, retry, take)
                            return
                        full_text = corrected
                    if retry is not None:
                        implausible_retry(self, retry, reason, full_text)
                        return
                    kept = False
                    if self.cfg["history_enabled"]:
                        try:
                            add_to_history(self, full_text, take)
                            kept = True
                        except Exception:
                            log.exception("could not add transcript to history")
                    # A transcript exists, stored or not: the recording is no
                    # failed one (the History page lists it on its own when
                    # no transcript joins it).
                    take.settle(STATUS_OK)
                    note_stored(self, take, kept)
                    if kept:
                        where = "It is in Settings → History."
                    elif self.cfg["history_enabled"]:
                        note = unwritten_note(self, take)
                        recorded = note == UNWRITTEN_KEPT_NOTE
                        where = f"It {note}" if recorded else f"It was discarded — it {note}"
                    else:
                        where = "It was discarded."
                    self.notify(
                        "Transcript not inserted — it looks like a recognition error "
                        f"({reason}). {where}",
                        force=True,
                    )
                    self._beep("fail")
                    return
            # A file is a recording somebody made, like a meeting, and no dictation.
            profile = SOURCE_SYSTEM if source == SOURCE_FILE else source
            acfg = assistant.profile(self.cfg["assistant"], profile)
            # The transcript as recognized, while the assistant's rewrite is
            # the one inserted and stored — see `assistant_original`.
            original = None
            if acfg["enabled"]:
                if live is not None:
                    log.info("assistant post-processing skipped — text was live-typed")
                else:
                    try:
                        recognized = text
                        text = assistant.refine(text, acfg)
                        full_text = text
                        original = recognized
                    except Exception as exc:
                        # Not log.exception: the errors of a request quote its
                        # URL and headers, and those hold the credentials.
                        secrets = assistant.secrets(acfg)
                        log.error(
                            "assistant post-processing failed\n%s",
                            netutil.describe_traceback(exc, secrets),
                        )
                        self.notify(assistant_failure_message(exc, secrets), force=True)
            if live is None:
                # Last, so the user's own rules are the final word — the
                # assistant rewrites the whole text and would otherwise be free
                # to undo them. Skipped for live typing for the same reason the
                # assistant is: part of the text is already at the cursor and
                # append-only typing cannot take it back, so a correction here
                # would only reach the tail and leave history disagreeing with
                # what was actually typed.
                rules = parse_replacements(self.cfg["replacements"])
                corrected = _apply_rules(full_text, rules)
                if replacements_left_nothing(full_text, corrected, rules):
                    emptied_by_rules(self, retry, take)
                    return
                text = full_text = corrected
            if retry is not None:
                finish_retry(self, retry, full_text)
                return
            # Record before inserting so the transcript is kept even if the
            # insertion into the target window fails.
            kept = False
            if self.cfg["history_enabled"]:
                try:
                    # At the take's own time — the value its kept recording
                    # carries, which is what joins the two on the History
                    # page (without a recording the history stamps it).
                    add_to_history(self, full_text, take)
                    kept = True
                except Exception:
                    log.exception("could not add transcript to history")
            # Settled here, before anything is inserted: a failure from now
            # on (the target window, live typing) does not make this a failed
            # take — its transcript exists.
            take.settle(STATUS_OK)
            if kept and original is not None:
                # Same replacement rules as the rewrite, so the two differ
                # only by what the assistant did.
                original = _apply_rules(original, rules)
            self.assistant_original = (
                (full_text, original) if kept and original and original != full_text else None
            )
            note_stored(self, take, kept)
            held = False
            if withhold is not None:
                # Read as late as possible: a click that arrives while the
                # assistant is still rewriting the text must still count. Once
                # the answer is "insert", the Event is dropped under the same
                # lock, so a later click is told it came too late.
                with self._withhold_lock:
                    held = withhold.is_set()
                    if not held and self._withhold is withhold:
                        self._withhold = None
            if isinstance(withhold, audio_file.FileTake):
                note = "" if kept else unwritten_note(self, take)
                self.notify(audio_file.done_message(withhold, note), force=True)
                return
            if held:
                # Live typing's remainder is held back too — what was typed
                # during the recording is final, append-only cannot take it back.
                log.info("transcript held back by the user (%d chars)", len(full_text))
                self.notify(
                    withheld_message(
                        kept, done=True, history_enabled=bool(self.cfg["history_enabled"])
                    ),
                    force=True,
                )
                return
            if source == SOURCE_SYSTEM and not inserts_system_audio(self.cfg):
                if self._copy_system_transcript(full_text, kept):
                    self.post("flash_text", full_text)
                    return
            if live is not None:
                # Flush what live typing still owes: text committed but not yet
                # typed (a modifier was held), plus the transcript of the rest.
                rest = sanitize_typed_text(text)
                if pending:
                    rest = f"{pending} {rest}" if rest else pending
                # The transcript's end is in this remainder, so its final period
                # is too — unless every word already went out during the take,
                # where append-only typing cannot take it back.
                rest = self.injector.cursor_text(rest)
                # append_space ends live typing like any other insertion —
                # also when the whole text already went out during the take.
                tail = self.injector.trailing_space() if (rest or typed_any) else ""
                owed = ((" " if typed_any else "") + rest if rest else "") + tail
                leftover = ""
                # As in _insert_transcript: a take stopped on the Home page.
                front = textless_front(self, foreground.PASSING_S) if owed else ""
                if owed:
                    leftover = owed if front else self.injector.type_plain_blocking(owed)
                    if tail:
                        # A space that could not go out is nothing to recover.
                        leftover = leftover.rstrip()
                if leftover:
                    # Only the untyped remainder goes to the clipboard: pasting
                    # the whole transcript would duplicate what was typed.
                    why = f"{front} has the focus" if front else self.injector.blocked_by
                    # Whether any of it is at the cursor: from the take, or
                    # just now, before the typing stopped.
                    some = typed_any or len(leftover) < len(owed.rstrip())
                    if self._copy_for_recovery(leftover):
                        part = "the rest of " if some else ""
                        paste = "press Ctrl+V where you want it" if front else "press Ctrl+V"
                        self.notify(
                            f"{why} — {part}the transcript is on the clipboard, {paste}.",
                            force=True,
                        )
                    else:
                        part = "part of " if some else ""
                        self.notify(
                            f"{why} — {part}the transcript "
                            f"was not typed — {uninserted_text_place(self, leftover, kept)}",
                            force=True,
                        )
                    if not some:
                        self._beep("fail")
                elif self.injector.clipboard_mode() == "always":
                    # Live typing never touches the clipboard by itself.
                    if self.injector.copy_to_clipboard(full_text):
                        self._notify_copied(full_text)
            else:
                self._insert_transcript(full_text)
            self.post("flash_text", full_text)
        except Exception as exc:
            log.exception("processing failed")
            if retry is not None:
                retry_failed(self, retry, exc, engine)
            else:
                report_failure(self, exc, take, engine)
        finally:
            self.post("done")

    def _notify_no_speech(
        self, audio, source: str = SOURCE_MIC, verdict: str | None = None
    ) -> None:
        """Report a take that produced no text — naming the device that
        delivered nothing instead of leaving the recognition to take the blame.

        `source` decides which device the diagnosis names: a system-audio take
        whose loopback device carries digital silence used to read "No sound
        reached the microphone — check the input device … and whether the
        microphone is muted", which points at a device that is working fine.
        Same class as the wording `stream_died` and `auto_stop` already fixed.

        `verdict` is this take's `_clip_verdict`, computed once by the caller.
        Left out it is computed here, so this stays best-effort either way: the
        statistics only decide the wording, and failing to compute them costs
        the diagnosis, never the message.

        Runs on the processing thread (notify() posts, so this stays off Qt).
        Forced only for the verdicts in `_NO_SIGNAL_VERDICTS`, the ones whose
        message names a fixable device problem — "no speech" itself stays an
        ordinary notification.
        """
        from .diagnostics import no_speech_message

        if source == SOURCE_FILE:  # no device to check
            self.notify("No speech was recognized in the file.", force=True)
            return
        if verdict is None:
            verdict = _clip_verdict(audio)
        message = no_speech_message(verdict, source=source)
        # The format the stream actually ran at — log only, never in the
        # notification: a loopback device delivering silence at 48 kHz stereo
        # is exactly the take somebody debugs from the log file afterwards,
        # while the numbers say nothing to the user reading the message.
        log.info(
            "%s take produced no text (verdict %s, stream %s%s)",
            source_label(source), verdict, self.recorder.stream_format,
            ", converted to 16 kHz mono" if self.recorder.resampling else "",
        )
        # Dropped audio buffers (PortAudio input overflow) are a third reason
        # for an empty transcript, and the one the recorder can actually
        # count: named here, where the user is already being told the take
        # came back empty, and only then — a take that transcribed fine needs
        # no notification about it (the recorder logged it).
        dropped = self.recorder.dropped_buffers
        if dropped:
            log.warning("%d audio buffers were dropped during this recording", dropped)
            message += (
                f" {dropped} audio buffers were dropped during the recording — the "
                "system was overloaded."
            )
        # The filter gate's own tuple, deliberately not a second copy of the
        # same two strings: "the clip carried no signal" is one property of the
        # take, read in `_process` to drop a transcript and here to force the
        # message about it, and two literals drift apart the first time a
        # verdict is added. `diagnostics.no_speech_message` still owns its own
        # membership test for the *wording*, so a verdict added here has to be
        # taught there too — otherwise this forces the generic sentence.
        self.notify(message, force=verdict in _NO_SIGNAL_VERDICTS)
        self._beep("fail")

    def _insert_transcript(self, text: str) -> None:
        """Insert `text` at the cursor and say where it ended up.

        A successful insertion is silent — the text is visibly there. But a
        transcript that stayed on the clipboard has to be announced: the app
        cannot see whether the focused window took the paste, so with no text
        field under the cursor the insertion "succeeds" into nothing and only
        this message tells the user that Ctrl+V still produces the text.
        At most one notification per recording: a failed insertion has its own
        (forced) message and returns instead of also confirming the copy.

        With one of the app's own windows in front — a take stopped with the
        Home page's button — or the Windows taskbar, the target window is not
        known, so the text goes to the clipboard. Decided now, not when the
        take was stopped: whoever changed to the target meanwhile gets the
        insertion — also while the taskbar still has the focus from the click
        that changes to it.
        """
        # What `_process` just noted about this very transcript.
        kept = not getattr(self, "last_transcript_unstored", False)
        front = textless_front(self, foreground.PASSING_S)
        if front:
            log.info("transcript not inserted — %s has the focus", front)
            where = (
                "it is on the clipboard, press Ctrl+V where you want it."
                if self._copy_for_recovery(text)
                else uninserted_text_place(self, text, kept)
            )
            self.notify(
                f"{front} has the focus, so the text was not inserted — {where}", force=True
            )
            self._beep("fail")
            return
        try:
            on_clipboard = self.injector.insert(text)
        except ModifierHeldError:
            # User behaviour, not a fault: a modifier stayed physically down for
            # the whole settle wait, so nothing was sent. A warning, not a
            # traceback — and the message names the cause the user can fix.
            log.warning("transcript not inserted — a modifier key was held down")
            where = (
                "it is on the clipboard, press Ctrl+V."
                if self._copy_for_recovery(text)
                else uninserted_text_place(self, text, kept)
            )
            self.notify(
                f"A modifier key was held down, so the text was not inserted — {where}",
                force=True,
            )
            self._beep("fail")
            return
        except Exception as exc:
            # The transcript itself worked — say so instead of letting this
            # surface as "Transcription failed", and point at the place the
            # text can be recovered from.
            log.exception("could not insert the transcript")
            if self._copy_for_recovery(text):
                self.notify(
                    f"Could not insert the text ({exc}) — it is on the "
                    "clipboard, press Ctrl+V.",
                    force=True,
                )
            else:
                where = uninserted_text_place(self, text, kept)
                self.notify(f"Could not insert the text ({exc}) — {where}", force=True)
            self._beep("fail")
            return
        if on_clipboard:
            self._notify_copied(text)

    def _copy_system_transcript(self, text: str, kept: bool) -> bool:
        """Hand a system-audio transcript over on the clipboard instead of the
        cursor (`system_audio.insert_at_cursor` off); True when nothing is
        left for the caller to do.

        A recorded meeting is transcribed minutes after it started, and by
        then the cursor is in whatever the user moved on to — "Don't insert
        this transcript" fixes that one take, this fixes it for every one.
        The text leaves exactly as the history keeps it (no added space, no
        dropped period: those shape what reaches a cursor).

        A copy that fails must not lose the transcript: with the history
        holding it, the user is pointed there; without, False lets the caller
        insert it at the cursor after all — the place the user did not pick,
        but the one that still has the text.
        """
        if self.injector.copy_to_clipboard(text):
            self._notify_copied(text)
            return True
        if kept:
            self.notify(
                "Could not copy the system-audio transcript to the clipboard — it is "
                "in Settings → History.",
                force=True,
            )
            return True
        log.warning("system-audio transcript not copied and not in the history — inserting it")
        return False

    def _notify_copied(self, text: str) -> None:
        """Confirm a transcript that is now on the clipboard.

        Same wording and preview as the tray's "Copy last transcript", because
        it is the same promise — and the preview is what makes the message
        useful: it says *which* text a Ctrl+V would produce. Not forced; this
        is a success message, so the notifications setting decides.
        """
        preview = text if len(text) <= 60 else text[:60].rstrip() + "…"
        self.notify(f"Copied to the clipboard: {preview}")

    def _copy_for_recovery(self, text: str) -> bool:
        """Put a transcript the app could not insert on the clipboard, so it is
        one Ctrl+V away instead of four clicks into Settings → History.

        Returns whether it really got there — the caller words its notification
        after it, because promising a clipboard that stayed empty is worse than
        naming the history. Disabled by `clipboard_copy = "off"`; runs on the
        processing thread, so it goes through the injector (pyperclip, no Qt).
        """
        if self.injector.clipboard_mode() == "off":
            return False
        return self.injector.copy_to_clipboard(text)

    def _set_language(self, code: str) -> None:
        """Tray → "Dictation language": switch the recognition language now.

        Nothing is reloaded. The transcriber reads ``cfg["language"]`` on every
        take and the model itself is language-independent, so the next
        recording already uses the new one — which is what makes this worth a
        menu entry rather than a trip through Settings → Engine.

        An open settings window is corrected instead of left alone: its
        Language combo still holds the value the window was built with, and
        pressing Save there would write that straight back over the choice
        just made. Same guarded access as `_set_state` — Qt may have destroyed
        the window since, which surfaces as RuntimeError on attribute access.
        """
        if code not in {known for known, _label in LANGUAGES}:
            # The tray builds these events from that same list, so a code that
            # is not in it means the two drifted — a log line, not a silent
            # write of an unusable language into the config.
            log.warning("ignoring an unknown dictation language %r", code)
            return
        if self.cfg["language"] == code:
            return
        self.cfg["language"] = code
        # One notification, not a confirmation stacked on top of a failure:
        # the language really did change either way (the next take uses it),
        # and what a failed write costs is only that it survives a restart.
        # force: the menu closed itself, so this is the choice's only receipt.
        label = language_label(code)
        if self.cfg.save():
            self.notify(f"Dictation language: {label}", force=True)
        else:
            self.notify(
                f"Dictation language: {label} — but the settings could not be saved, "
                "so the old one is back after a restart. See the log file.",
                force=True,
            )
        window = self._settings_window
        if window is None:
            return
        try:
            window.sync_language()
        except RuntimeError:
            self._settings_window = None
        except Exception:
            log.exception("could not update the open settings window's language")

    def _set_input_device(self, index) -> None:
        """Tray → "Microphone": record the next take from another input device.

        `index` is a PortAudio input index, None for the system default. A
        running take keeps its open stream — the switch applies from the next
        one, and the receipt says so then. The open settings window is
        corrected exactly as for the language, so its Save cannot write the
        old device back.
        """
        if index is not None and (isinstance(index, bool) or not isinstance(index, int)):
            log.warning("ignoring an invalid input device %r", index)
            return
        try:
            _values, label = input_device_choices(index)
        except Exception:
            log.exception("could not name the chosen input device")
            label = SYSTEM_DEFAULT_DEVICE if index is None else f"device {index}"
        pick = device_picks.Pick(index, input_device_name_from_label(label))
        configured = self.cfg["input_device"]
        stored = device_picks.stored(self.cfg, SOURCE_MIC)
        # The index of a microphone that is gone may be this one's by now, and
        # a hand-edited `true` equals 1 in Python and must not pass for it.
        if (
            configured == index
            and not isinstance(configured, bool)
            and stored.missing is None
            and stored.name in ("", pick.name)
        ):
            return
        device_picks.store(self.cfg, SOURCE_MIC, pick)
        label = label.split(": ", 1)[-1]  # the index means nothing in a sentence
        when = " — from the next recording" if self.state == STATE_RECORDING else ""
        if self.cfg.save():
            self.notify(f"Microphone: {label}{when}", force=True)
        else:
            self.notify(
                f"Microphone: {label}{when} — but the settings could not be saved, "
                "so the old one is back after a restart. See the log file.",
                force=True,
            )
        window = self._settings_window
        if window is None:
            return
        try:
            window.sync_input_device()
        except RuntimeError:
            self._settings_window = None
        except Exception:
            log.exception("could not update the open settings window's input device")

    def _toggle_assistant(self) -> None:
        """Tray → "Assistant post-processing": flip the microphone profile.

        Only the microphone profile: the system-audio switch stays on the
        Assistant page, beside the line that names where recorded meetings
        would be sent. Switching on a profile that cannot produce a request is
        refused here, where the user still has the Settings page to fix it in —
        the same check Save runs — instead of failing after the next dictation.
        The open settings window is corrected as for the language.
        """
        acfg = self.cfg["assistant"]
        turn_on = not assistant.profile(acfg, SOURCE_MIC)["enabled"]
        if turn_on:
            problem = assistant.config_problem(assistant.profile(dict(acfg, enabled=True)))
            if problem is not None:
                self.notify(
                    f"Assistant post-processing stays off — {problem[1]}. "
                    "Set it up in Settings → Assistant.",
                    force=True,
                )
                return
        acfg["enabled"] = turn_on
        if turn_on:
            resolved = assistant.profile(acfg, SOURCE_MIC)
            text = (
                f"Assistant post-processing: on — dictations go to {resolved['model']} "
                f"at {_endpoint_host(resolved['base_url'])}"
            )
        else:
            text = "Assistant post-processing: off — dictations are inserted as recognized"
        if self.cfg.save():
            self.notify(f"{text}.", force=True)
        else:
            self.notify(
                f"{text} — but the settings could not be saved, so the old switch "
                "is back after a restart. See the log file.",
                force=True,
            )
        window = self._settings_window
        if window is None:
            return
        try:
            window.sync_assistant()
        except RuntimeError:
            self._settings_window = None
        except Exception:
            log.exception("could not update the open settings window's assistant switch")

    def _copy_last_transcript(self) -> None:
        """Put the most recent transcript back on the clipboard.

        Recovery in one click for the case the app already tells users about:
        an insertion that failed, a paste that landed in the wrong window, a
        transcript overwritten by the next copy. The alternative — open
        Settings, walk the sidebar to History, find the entry, press its Copy
        button — is four steps for the text the user just dictated.

        Reading the history is what belongs here; the clipboard itself is
        `_copy_transcript`, shared with the tray's recent-transcripts menu.
        """
        try:
            text = self.history.latest()
        except Exception:
            log.exception("could not read the transcript history")
            self.notify("Could not read the transcript history.", force=True)
            return
        if text and getattr(self, "last_transcript_unstored", False):
            # The newest transcript never reached the history, so `text` is an
            # older one. Copying it under "last transcript" — with a "Copied
            # to the clipboard" receipt — hands the user words they did not
            # just dictate (#489). Say why instead; the stored ones stay one
            # click away under "Recent transcripts".
            self.notify(
                LAST_TRANSCRIPT_UNWRITTEN_MESSAGE
                if self.cfg["history_enabled"]
                else LAST_TRANSCRIPT_UNSTORED_MESSAGE,
                force=True,
            )
            return
        if not text:
            # Never a silent no-op — and never "yet" for a history that is off
            # or a file that could not be read (see nothing_to_copy_message).
            self.notify(
                nothing_to_copy_message(self.history, bool(self.cfg["history_enabled"])),
                force=True,
            )
            return
        self._copy_transcript(text)

    def _copy_original_transcript(self) -> None:
        """Tray / floating icon → "Copy last transcript without the assistant".

        Offered only while the newest stored transcript is an assistant
        rewrite: anything that replaced it since — a newer take, a deleted
        entry, a cleared history — also drops the recognized text, so a
        cleared history leaves nothing of it behind in this menu either.
        """
        from .tray import current_assistant_original

        # The same rule that decides whether the tray offers the entry, so a
        # click can never be refused for a reason the menu did not apply.
        pair = current_assistant_original(self)
        if pair is None:
            self.assistant_original = None
            self.notify(
                "Nothing to copy — the newest transcript is not an assistant "
                "rewrite (any more). “Copy last transcript” copies it as it is.",
                force=True,
            )
            return
        self._copy_transcript(pair[1])

    def _copy_transcript(self, text: str) -> None:
        """Put one transcript on the clipboard and say how that went.

        Shared by the tray's "Copy last transcript" and by every entry of its
        "Recent transcripts" submenu, so the two can never drift into different
        wording or a different clipboard path. Main thread only (posted as an
        event): the fallback inside copy_to_clipboard is Qt's.
        """
        if not text:
            # An entry the store would not have accepted (a hand-edited
            # history.json) — never a silently empty clipboard action.
            self.notify("That transcript is empty — nothing to copy.", force=True)
            return
        from .qtutil import copy_to_clipboard

        if copy_to_clipboard(text):
            self._notify_copied(text)
        else:
            self.notify(
                "Could not copy to the clipboard — open Settings → History to copy it there.",
                force=True,
            )

    def _live_preview_loop(self, recording_id: int) -> None:
        """Worker thread: periodically transcribe the audio captured so far
        and push a rolling preview to the overlay bubble. Skips a round when
        the transcriber is busy.

        Loading the model here (with a notification, so a first-use download
        isn't silent) both warms it up for the final pass and lets the preview
        work on the very first take instead of showing nothing until loaded.
        """
        try:
            self.transcriber.ensure_loaded(notify=self.notify, progress=self.progress)
        except Exception:
            log.exception("live preview model load failed — disabling for this take")
            return
        while self.state == STATE_RECORDING and recording_id == self._recording_id:
            time.sleep(_LIVE_PREVIEW_INTERVAL)
            if self.state != STATE_RECORDING or recording_id != self._recording_id:
                return
            # Only grab the tail the preview actually uses — snapshotting the
            # whole growing buffer every tick would be O(n²) on long takes.
            audio = self.recorder.snapshot(max_frames=_PREVIEW_WINDOW_SECONDS * SAMPLE_RATE)
            if len(audio) < SAMPLE_RATE:  # wait for at least ~1 s of audio
                continue
            try:
                text = self.transcriber.preview(audio)
            except Exception:
                log.exception("live preview transcription failed — disabling for this take")
                return
            if text and self.state == STATE_RECORDING and recording_id == self._recording_id:
                self.post("preview_text", text)

    def _warm_up_model(self) -> None:
        """Start loading the transcription model while the take is still running.

        The model is loaded on first use, and that used to be *after* the user
        stopped speaking: the first dictation of a session paid the whole load
        — on the very first run the download too — as dead time between the
        last word and the inserted text, even though the app knew a
        transcription was coming the moment the recording started. Speaking is
        exactly the window that load fits into: the audio is buffered by
        PortAudio's callback thread either way.

        `ensure_loaded` is the same idempotent, locked call `_process` makes,
        so the transcription afterwards either finds the model ready or waits
        for this thread to finish it — never a second load, and never a load of
        something else (the transcriber is captured here, so a backend switched
        mid-take leaves this thread warming the instance it was started for).

        Only started when no other loop already loads the model for this take,
        and silent on failure: this is a head start, not the transcription. The
        real attempt in `_process` runs the same call and reports what goes
        wrong there — reporting it twice would blame the wrong moment for it.
        """
        transcriber = self.transcriber
        try:
            if transcriber.loaded:
                return
        except Exception:
            log.debug("could not check whether the model is loaded", exc_info=True)
            return

        def load():
            try:
                # notify/progress are passed on: a first-run download is
                # minutes long, and hiding it until the take ends is what the
                # download progress display exists to prevent.
                transcriber.ensure_loaded(notify=self.notify, progress=self.progress)
            except Exception:
                log.debug("model warm-up failed — the transcription reports it", exc_info=True)

        threading.Thread(target=load, name="model-warmup", daemon=True).start()

    # ------------------------------------------------------------ helpers

    def _set_progress(self, payload) -> None:
        """Show (or clear) a running download on the floating icon and in the
        tray tooltip. Main thread only — App.progress() is what workers call.

        `payload` is (label, fraction, done, total) while a download runs and
        None once it is over; `fraction` stays None whenever the total size is
        unknown, and the icon then shows an indeterminate ring instead of a
        made-up percentage.
        """
        from .progress import progress_text

        # "or None": a report that renders to nothing is no report — a blank
        # tooltip next to a spinning ring says less than the state line does.
        text = None if payload is None else (progress_text(*payload) or None)
        fraction = payload[1] if (payload is not None and text is not None) else None
        self._progress_active = text is not None
        try:
            self.tray.set_progress(text)
        except Exception:
            log.debug("tray progress update failed", exc_info=True)
        if self.overlay is not None:
            try:
                self.overlay.set_progress(fraction, text)
            except Exception:
                log.debug("overlay progress update failed", exc_info=True)

    def _clear_progress(self) -> None:
        """Drop a progress display that is no longer current. The backstop for
        a watcher whose final "download over" report never arrived (a killed
        worker, a report lost to a shutdown): every state change ends any
        download that was running for it."""
        if self._progress_active:
            self._set_progress(None)

    def _set_state(self, state: str) -> None:
        previous = self.state
        self.state = state
        self._clear_progress()
        # Every state starts its own clock: the next tick must render even when
        # its whole second happens to equal the one the last state showed.
        self._clock_seconds = -1
        if state == STATE_PROCESSING and previous != STATE_PROCESSING:
            self._processing_started = time.monotonic()
        if state == STATE_RECORDING and previous != STATE_RECORDING:
            # A kept recording playing from Settings → History would be heard
            # by the microphone and recorded by a system-audio take.
            _stop_playback(self)
        # Mute configured apps (Discord, …) for exactly the duration of the
        # recording. Deactivation on any exit from RECORDING (finish, cancel,
        # too-short, auto-stop) happens here — always before _process pastes,
        # since that runs only after the PROCESSING transition below.
        #
        # Only a MICROPHONE take activates it (#191). The integration exists to
        # keep a dictation out of a call; a system-audio take has no dictation
        # to hide — it is recording that call — so muting there mutes the user
        # in the meeting they just started recording, for up to the 900 s cap,
        # with nothing on screen explaining it. It would also mis-fire twice
        # over: `integrations._hold_mode_hotkey` reads cfg["hotkey_mode"] /
        # cfg["hotkey"], always the *microphone's*, so with mic=toggle and
        # system=hold its guard sees no held chord and taps toggle keybinds
        # through the physically held system-audio chord — the corruption that
        # guard was written to prevent — while the reverse pair skips targets
        # with a forced notification about a hotkey nobody is holding. Making
        # muting-while-recording-system-audio possible would need its own
        # switch AND a source-aware `_hold_mode_hotkey`; until then the feature
        # stays what README.md promises it is: "while you dictate".
        #
        # The deactivation stays unconditional. It is the cleanup path, it is a
        # no-op when nothing was activated, and no cleanup path may be the
        # thing that leaves a target app stuck muted.
        try:
            if state == STATE_RECORDING and previous != STATE_RECORDING:
                if _take_source(self) == SOURCE_MIC:
                    self.integrations.on_recording_start()
            elif previous == STATE_RECORDING and state != STATE_RECORDING:
                self.integrations.on_recording_stop()
        except Exception:
            log.exception("mute integration failed during state change")
        _sync_esc_cancel(self, state)
        self.tray.set_state(state)
        if self.overlay is not None:
            try:
                self.overlay.set_state(state)
            except Exception:
                log.debug("overlay state update failed", exc_info=True)
        if self._settings_window is not None:
            # Keep the Home hero in sync. A closed-but-still-referenced window
            # is fine (its widgets outlive the close), and one already deleted
            # by _open_settings raises RuntimeError on attribute access — which
            # must never abort a state transition.
            try:
                self._settings_window.set_app_state(state)
            except RuntimeError:
                self._settings_window = None

    def _beep(self, cue: str) -> None:
        """The recording cue — ``"start"``, ``"stop"`` or ``"fail"`` — in the
        style and at the volume the settings name. Non-blocking; a no-op off
        Windows.

        ``"fail"`` follows a take that put nothing at the cursor: too short,
        no speech, a transcript held back as a recognition error, a failed
        transcription or insertion. Whoever dictates without watching the
        screen otherwise hears the same stop cue for a take that worked and
        one that did not. Not after a take the user withheld or cancelled,
        nor a system-audio transcript sent to the clipboard on purpose."""
        if not self.cfg["beep"]:
            return
        style, volume = beep_cue(self.cfg)
        sounds.play(style, cue, volume)

    def _sync_autostart(self, repair_block: bool = False) -> None:
        """Match the OS autostart entry to the setting — and say so when that
        failed. A registration that silently doesn't take is indistinguishable
        from a working one until the machine is rebooted and the app isn't
        there, so this never fails quietly."""
        problem = autostart.sync(bool(self.cfg["autostart"]), repair_block=repair_block)
        if problem:
            self.notify(f"“Start with the system” is not active: {problem}.", force=True)

    def _register_hotkey(self) -> None:
        """(Re-)register both global hotkeys from the config, or leave them
        stopped or running while something else has a claim on them. Every
        caller comes through here, so the guards below hold for all of them."""
        if getattr(self, "_quitting", False):  # getattr: stubs borrow this
            # A key picker or a test the shutdown closed hands the listener
            # back once its nested event loop unwinds — after _quit stopped it.
            return
        self._hotkey_waiting = False
        if self.hotkey_paused:
            # Every path that hands the listener back (settings saved, hotkey
            # test finished, key picker closed) comes through here, so the
            # pause survives all of them instead of being undone by the next
            # unrelated action.
            _stop_hotkeys(self)
            log.info("hotkey stays paused — not registering")
            return
        if _hotkeys_borrowed(self):
            # Saving the settings during a test that records would arm the
            # hotkey over it. The window re-registers when it is done.
            log.info("hotkey in use by the settings window — not registering")
            return
        if _hotkey_held(self):
            # A new listener never saw the key go down: it would miss the
            # release, so the take would run on to its length cap, and once a
            # take has ended otherwise (cap, Cancel, a click) it would read the
            # next repeat of the held key as a press. _poll asks again.
            self._hotkey_waiting = True
            log.info("hotkey is held — registering once it is released")
            return
        combo = self.cfg["hotkey"]
        try:
            self.hotkeys.register(
                combo,
                mode=self.cfg["hotkey_mode"],
                other=str(self.cfg["system_audio"]["hotkey"] or "").strip(),
            )
        except Exception:
            log.exception("failed to register hotkey %r", combo)
            self.notify(
                f"Could not register the hotkey{_hotkey_phrase(combo)} — change it in Settings.",
                force=True,
            )
        # Last and in its own function: whatever the second source does here —
        # unconfigured, unparseable, clashing — must never be what keeps the
        # dictation hotkey above from being registered.
        _register_system_hotkey(self, combo)

    def _toggle_hotkey_pause(self) -> None:
        """Suspend or resume the global hotkeys without touching the settings.

        Both of them (#191): the pause exists because another app wants the
        keyboard, and a second listener that kept firing would defeat exactly
        that. One switch, so there is no half-paused state to explain in the
        tray status line.

        The hotkey is global by definition: while a game, a remote session or
        another app wants the same combination, the only way out so far was to
        open Settings and change (or clear) it — and to remember what it was
        afterwards. Pausing costs one click and leaves the combination alone.

        Never persisted. A pause that survived a restart would be
        indistinguishable from an app that stopped working, with nothing on
        screen at logon to explain it; the tray status line and a forced
        notification say it out loud for the same reason.

        Refused while a take is running: in hold mode the release event would
        never arrive, so the recording would sit there until the maximum length
        cut it off — and stopping it for the user would insert text into
        whatever window the tray click just focused.
        """
        if self.state != STATE_IDLE:
            self.notify("Finish the current recording before pausing the hotkey.", force=True)
            self.tray.set_state(self.state)  # put the menu tick back
            return
        self.hotkey_paused = not self.hotkey_paused
        if self.hotkey_paused:
            _stop_hotkeys(self)
            self.notify(
                "Hotkey paused — switch it back on in the tray or floating-icon "
                "menu when you need it.",
                force=True,
            )
        else:
            self._register_hotkey()
            self.notify("Hotkey active again.", force=True)
        log.info("global hotkey %s by the user", "paused" if self.hotkey_paused else "resumed")
        self.tray.set_state(self.state)
        # The tray is not the only surface that tells the user to press the
        # hotkey: the floating icon's tooltip and the Home hero do too. A pause
        # is no state transition, so nothing else would re-render them, and
        # both kept naming a key that does nothing. Guarded like _set_state:
        # neither may be what makes the pause itself fail.
        if self.overlay is not None:
            try:
                self.overlay.refresh_status()
            except Exception:
                log.debug("could not show the hotkey pause on the overlay", exc_info=True)
        if self._settings_window is not None:
            try:
                self._settings_window.home.set_state(self.state)
            except RuntimeError:
                self._settings_window = None
            except Exception:
                log.debug("could not show the hotkey pause on the Home page", exc_info=True)

    def apply_settings(self) -> None:
        """Called by the settings window after the config was saved.

        The Whisper model is not reloaded here: Transcriber.ensure_loaded()
        compares its cached model against the config on every use. A session CPU
        fallback likewise clears itself once the device/compute type changes, so
        an explicit device change (e.g. back to CUDA) is retried automatically.
        """
        netutil.apply_insecure_ssl(bool(self.cfg["insecure_ssl"]))
        self._register_hotkey()
        # A backend switch needs a fresh transcriber, and the VRAM fallback
        # (#524) its second engine and its check thread: all of it is the
        # fallback's own to bring in line.
        self.engine_fallback.sync()
        # repair_block: saving the settings is the explicit user action that
        # may switch a Windows-disabled entry back on (see autostart.sync).
        self._sync_autostart(repair_block=True)
        self.history.max_entries = clamp_setting("history_max", self.cfg["history_max"], 10, 5000)
        self.history.max_age_days = clamp_setting(
            "history_days", self.cfg["history_days"], 0, 3650
        )
        # Synchronously: the settings window re-renders its History page right
        # after this returns, and a shortened limit must show there at once.
        self.history.prune()
        # The recordings follow at once, off this thread: the History page's
        # listing purges too, but only while it is on screen — and a lowered
        # retention must not wait for the hourly purge to delete audio.
        self.failed_takes.set_retention_days(_retention_days(self.cfg))
        start_purge(self.failed_takes)
        self.tray.set_state(self.state)
        if self.overlay is not None:
            # Order matters: the always-on-top flag rebuilds the native window
            # and hides it, so visibility is (re-)applied afterwards.
            self.overlay.apply_always_on_top()
            self.overlay.apply_size()
            self.overlay.apply_fade()
            self.overlay.set_visible(bool(self.cfg["overlay"]["enabled"]))

    def _factory_reset(self) -> None:
        """Settings → General → "Reset to factory settings": every setting back
        to DEFAULTS, then the first-run wizard again.

        The defaults are applied *before* the wizard opens, not after it
        finishes: the wizard can be cancelled, and what has to be running then
        is the reset app — a configuration the user just discarded must not
        keep driving the hotkey and the autostart entry behind a cancelled
        dialog. apply_settings() re-registers the hotkey, syncs autostart off,
        rebuilds the transcriber for the default backend and re-applies the
        overlay visibility; the icon's saved position is gone with the config,
        so it is moved back explicitly.
        """
        if self._quitting or self._resetting:
            # The wizard below runs a nested event loop, during which the queue
            # keeps draining — a second click before the settings window closed
            # would otherwise stack a second wizard on top of the first.
            return
        self._resetting = True
        try:
            saved = self.cfg.reset()
            self.apply_settings()
            if self.overlay is not None:
                try:
                    self.overlay.reapply_position()
                except Exception:
                    log.exception("could not move the floating icon back after the reset")
            if not saved:
                self.notify(
                    "The settings were reset, but could not be written to disk — "
                    "your previous settings will be back after a restart. "
                    "See the log file.",
                    force=True,
                )
        except BaseException:
            self._resetting = False
            raise
        log.info("factory reset applied — starting the setup wizard")
        from PySide6.QtCore import QTimer

        # Not from here: this runs inside the poll timer's own slot, and Qt does
        # not fire a timer again while its slot is still running. The wizard's
        # event loop would keep the queue from draining — Quit, a second launch
        # and the hotkey all dead until the wizard closes.
        QTimer.singleShot(0, self._onboard_after_reset)

    def _onboard_after_reset(self) -> None:
        try:
            self._run_onboarding()
        finally:
            self._resetting = False

    def _run_onboarding(self) -> None:
        """First launch: modal setup wizard for the essential settings. A
        completed wizard saves and applies its choices; a skipped (or crashed)
        one falls back to opening Settings so the app is visibly running."""
        from .onboarding import OnboardingWizard

        # A settings window still open here (second launch in the first 300 ms,
        # or right before a factory reset) shows the values from before the
        # wizard, and its Save would write them over the wizard's.
        window = getattr(self, "_settings_window", None)  # getattr: stubs
        if window is not None:
            self._settings_window = None
            try:
                window.force_close()
                window.deleteLater()
            except RuntimeError:
                pass  # C++ side already gone
        try:
            # app=self: the wizard's key picker pauses our live global hotkey,
            # or pressing the (already registered) combination while picking
            # would start a real recording behind the modal wizard.
            wizard = self._wizard = OnboardingWizard(self.cfg, app=self)
            try:
                accepted = bool(wizard.exec())
            finally:
                self._wizard = None
                # Destroyed by Qt on this (the GUI) thread, never by Python's
                # cycle collector: the wizard's pages hold bound methods of
                # it, so dropping the last name leaves a reference cycle, and
                # the collector runs on whichever thread trips it — the
                # wizard's own hardware probe or the model warm-up, both busy
                # importing — and a QWidget destroyed off the GUI thread
                # crashes the app.
                wizard.deleteLater()
        except Exception:
            log.exception("onboarding wizard failed — opening Settings instead")
            self._open_settings()
            return
        if self._quitting:
            # Quit was chosen while the wizard was open: its nested event loop
            # was broken out of — don't resurrect any UI mid-shutdown.
            return
        if accepted:
            if not self.cfg.save():
                self.notify("Could not save the settings — see the log file.", force=True)
            self.apply_settings()
        else:
            self._open_settings()

    def _activate_from_second_launch(self) -> None:
        """A second launch of the app pinged this instance: give the user
        visible feedback instead of the silent nothing a swallowed duplicate
        start would produce — re-assert the overlay (the OS may have dropped
        it, which is usually *why* the user started the app again) and bring
        the settings window up."""
        if self._quitting:
            return
        log.info("second launch detected — showing this instance")
        self.notify(f"{APP_NAME} is already running.", force=True)
        if self.overlay is not None and self.cfg["overlay"]["enabled"]:
            self.overlay.set_visible(True)
        self._open_settings()

    def _open_settings(self) -> None:
        """Show the settings window — or the setup wizard while it is open.

        Every way into Settings, Help, History and Updates ends here. A window
        built behind the wizard would hold the values from before it: after
        Finish it counted them as unsaved changes and offered to save them over
        the wizard's choices.
        """
        wizard = getattr(self, "_wizard", None)  # getattr: stubs borrow this
        if wizard is not None:
            from PySide6.QtWidgets import QApplication

            if wizard.isMinimized():
                wizard.showNormal()
            # Its own question or key picker, where one is open on top of it.
            front = QApplication.activeModalWidget() or wizard
            front.raise_()
            front.activateWindow()
            return
        from PySide6.QtCore import Qt

        from .settings_ui import SettingsWindow

        window, self._settings_window = self._settings_window, None
        if window is not None:
            try:
                if window.isVisible():
                    self._settings_window = window
                    if window.isMinimized():
                        # Not showNormal(): one minimized while maximized is
                        # to come back maximized.
                        window.setWindowState(
                            window.windowState() & ~Qt.WindowState.WindowMinimized
                        )
                    window.raise_()
                    window.activateWindow()
                    return
            except RuntimeError:
                window = None  # C++ side already gone — build a fresh window
            if window is not None:
                # A closed window must be destroyed, not just dropped: PySide's
                # signal-connection bookkeeping keeps the wrapper (and every
                # pixmap it built) alive, so each open/close cycle would retain
                # a whole window. _set_state tolerates the deleted wrapper.
                try:
                    window.deleteLater()
                except RuntimeError:
                    pass
        self._settings_window = SettingsWindow(self)
        self._settings_window.show()
        self._settings_window.raise_()
        self._settings_window.activateWindow()

    def _follow_notification(self, message) -> None:
        """A click on a desktop notification: open the place it names (see
        notification_target). A message that names nowhere is left alone —
        opening a window on every click would turn "Recording cancelled." into
        a window nobody asked for. The max-length heads-up is the one
        notification whose click acts on the take instead (see _extend_take)."""
        if self._extend_take(message):
            return
        target = notification_target(message)
        if target is None:
            return
        kind, page = target
        if kind == "log":
            self._open_log_file()
            return
        self._open_settings()
        if self._settings_window is not None:
            try:
                self._settings_window.show_page(page)
            except Exception:
                log.debug("could not open the %s page", page, exc_info=True)

    def _open_updates(self) -> None:
        self._open_settings()
        if self._settings_window is not None:
            try:
                self._settings_window.show_updates_page()
            except Exception:
                log.debug("could not open the updates page", exc_info=True)

    def _open_help(self, topic_id: str = "") -> None:
        self._open_settings()
        if self._settings_window is not None:
            try:
                if topic_id:
                    try:
                        self._settings_window.show_help_page(topic_id)
                        return
                    except TypeError:
                        pass
                self._settings_window.show_help_page()
            except Exception:
                log.debug("could not open the help page", exc_info=True)

    def _open_history(self) -> None:
        """The "Open history…" entry closing both "Recent transcripts" submenus:
        the settings window on its History page."""
        self._open_settings()
        if self._settings_window is not None:
            try:
                self._settings_window.show_page("History")
            except Exception:
                log.debug("could not open the history page", exc_info=True)

    def record_update_check(
        self,
        releases: list[Release],
        checked_at: str = "",
        *,
        complete: bool = True,
    ) -> None:
        """Store the latest release check on App and push it to open UI surfaces.

        Main-thread safe: updates ``available_releases``, ``update_checked_at``
        and ``available_update`` (newest release strictly newer than
        ``__version__``), then notifies the tray and any open settings window.
        """
        from . import updater

        items = list(releases or [])
        self.available_releases = items
        self.update_checked_at = str(checked_at or "")
        self.update_history_complete = bool(complete)
        newer = [r for r in items if updater.is_newer(r.tag, __version__)]
        newer.sort(key=lambda r: r.version, reverse=True)
        self.available_update = newer[0] if newer else None
        tag = self.available_update.tag if self.available_update is not None else None
        if self.tray is not None and hasattr(self.tray, "set_available_update"):
            try:
                self.tray.set_available_update(tag)
            except Exception:
                log.debug("could not update tray available-update badge", exc_info=True)
        win = self._settings_window
        if win is not None:
            try:
                if hasattr(win, "set_available_update"):
                    win.set_available_update(
                        self.available_update,
                        self.available_releases,
                        self.update_checked_at,
                    )
                elif hasattr(win, "home") and hasattr(win.home, "set_available_update"):
                    win.home.set_available_update(
                        self.available_update,
                        self.update_checked_at,
                    )
            except RuntimeError:
                self._settings_window = None
            except Exception:
                log.debug("could not push update state to settings window", exc_info=True)

    def _startup_update_check(self) -> None:
        """Background: fetch releases and post the result to the main thread.
        Best-effort — a network/API failure is silent."""
        try:
            from . import updater

            releases, complete = updater.fetch_release_history(
                include_prerelease=bool(self.cfg["include_prereleases"])
            )
        except Exception:
            log.debug("startup update check failed", exc_info=True)
            return
        self.post("update_check_result", (releases, time.strftime("%H:%M"), complete))

    def _sync_overlay_switch(self) -> None:
        """Hand a floating-icon switch made outside the settings window (tray
        menu, the icon's own menu) to an open one. Its Save writes the Overlay
        page's checkbox as it stands, so a window opened before the switch
        silently undid it (#489) — the same trap `_set_language` and
        `_toggle_assistant` close for their settings. Main thread only.
        """
        window = self._settings_window
        if window is None:
            return
        try:
            window.sync_overlay()
        except RuntimeError:
            self._settings_window = None
        except Exception:
            log.exception("could not update the open settings window's floating-icon switch")

    def _hide_overlay(self) -> None:
        """"Hide floating icon" on the icon's own right-click menu.

        Not the tray's toggle: that one flips the setting, and a menu left
        open across a tray click would then bring back the icon it was asked
        to hide. Says where the icon comes back from, because the surface the
        click was made on is the one that just went away.
        """
        ocfg = self.cfg["overlay"]
        if not ocfg["enabled"]:
            # Already off: still take the icon down (the entry was clicked on
            # it, so it is on screen), but there is no setting to change and
            # nothing new to report.
            if self.overlay is not None:
                self.overlay.set_visible(False)
            return
        ocfg["enabled"] = False
        saved = self.cfg.save()
        if self.overlay is not None:
            self.overlay.set_visible(False)
        self.tray.set_state(self.state)  # refresh the "Show floating icon" tick
        self._sync_overlay_switch()
        if saved:
            self.notify(OVERLAY_HIDDEN_MESSAGE)
        else:
            self.notify("Could not save the settings — see the log file.", force=True)

    def unload_test_copy(self) -> bool:
        """Free the model an open Settings window's test loaded, for the VRAM
        fallback's switch; returns whether a copy leaves the graphics card
        with it. Main thread. A test that is running keeps its copy until it
        ends (`SettingsWindow._after_model_diagnostic`) — that may be before
        the next reading, so it counts as well."""
        window = self._settings_window
        if window is None:
            return False
        try:
            on_card = window.test_copy_on_card()  # nothing to read afterwards
            return window.unload_diagnostics_model() in ("unloaded", "busy") and on_card
        except Exception:
            log.exception("could not unload the settings diagnostics model")
            return False

    def _show_running_engine(self) -> None:
        """The VRAM fallback switched the engine: an open settings window
        still names the one that was running before."""
        window = self._settings_window
        if window is None:
            return
        try:
            window.engine_switched()
        except RuntimeError:
            self._settings_window = None
        except Exception:
            log.exception("could not show the engine switch in the settings window")

    def _unload_model(self) -> None:
        """Free the memory the transcription models hold: the app's own and the
        one an open Settings window's diagnostics loaded ("Download / load
        model", "Test transcription") — that copy is as large as the app's.

        Reported either way, forced past the notification setting: the entry
        was clicked on purpose, and "nothing happened" would be
        indistinguishable from "freed". The next take loads the model again
        (`_warm_up_model` starts that the moment the recording does).
        """
        if self.state != STATE_IDLE:
            self.notify(
                "The model is in use — unload it once the recording or "
                "transcription has finished.",
                force=True,
            )
            return
        results: list[str] = []
        failed = False
        try:
            results.append(self.transcriber.unload())
        except Exception:
            log.exception("could not unload the transcription model")
            failed = True
        window = self._settings_window
        if window is not None:
            # Python-side only, so a window _open_settings deleted still
            # answers here; a RuntimeError from it is the backend's, not
            # Qt's — model_unloaded() below is where a deleted one shows.
            try:
                results.append(window.unload_diagnostics_model())
            except Exception:
                log.exception("could not unload the settings diagnostics model")
                failed = True
        if "unloaded" in results:
            if window is not None:
                try:
                    window.model_unloaded()
                except RuntimeError:
                    self._settings_window = None
                except Exception:
                    log.debug("could not refresh the settings window", exc_info=True)
            message = (
                "Model unloaded — its memory is free again. The next "
                "recording loads it back automatically."
            )
            if "busy" in results:
                # Either side: the app's own may be warming up while idle.
                message += (
                    " Another copy is loading or in use right now and stays "
                    "loaded — try again in a moment."
                )
            elif failed:
                message += " Another copy could not be unloaded — see the log file."
            self.notify(message, force=True)
        elif failed:
            self.notify("Could not unload the model — see the log file.", force=True)
        elif "busy" in results:
            self.notify(
                "The model is loading or in use right now — try again in a moment.",
                force=True,
            )
        else:
            self.notify("No model is loaded — there is nothing to free.", force=True)

    def _reset_overlay_position(self) -> None:
        """Move the floating icon back to its default corner.

        Reported either way. The icon may be switched off (nothing to move) or
        the move may fail, and a menu entry that silently does nothing is the
        one outcome this must not have — the user is reaching for it precisely
        because the icon is not where they can see it.
        """
        if self.overlay is None or not self.cfg["overlay"]["enabled"]:
            self.notify(
                "The floating icon is switched off — turn it on first "
                "(tray menu → Show floating icon).",
                force=True,
            )
            return
        try:
            self.overlay.reset_position()
        except Exception:
            log.exception("could not reset the overlay position")
            self.notify("Could not move the floating icon — see the log file.", force=True)
            return
        self.notify("Floating icon moved back to the bottom right.")

    def _open_config_folder(self) -> None:
        folder = self.cfg.path.parent
        folder.mkdir(parents=True, exist_ok=True)
        from .config import open_path

        # A failed launch only logs inside open_path; without a word here the
        # menu entry reads as dead. The path is the useful half of the reply.
        if not open_path(folder):
            self.notify(f"Could not open the config folder — it is {folder}.", force=True)

    def _open_log_file(self) -> None:
        """Tray → More → "Open log file": show the file a dozen notifications name.

        "See the log file." is what this app says when saving fails, when the
        clipboard fails, when the floating icon cannot be moved — and until
        now it named a file with no path, no menu entry and one line in the
        README's autostart section pointing at "Open config folder". The
        sentence asked the user to read something the app would not show them.

        Both ways this can fail are reported rather than logged into the very
        file the user cannot reach: no file at that path, and no handler for a
        .log file, which is the ordinary case on a fresh Windows install where
        the extension is unregistered. Each message names the full path — a
        support instruction can then ask for that file by name even when
        neither branch could open it.
        """
        from .config import log_path, open_path

        path = log_path()
        if not path.exists():
            # `_setup_logging` opens the handler on every start, so the file
            # exists unless creating it failed — a read-only or missing config
            # directory. "Not written yet" would be the wrong promise.
            self.notify(
                f"No log file at {path} — this start could not create one, so "
                "there is nothing to open.",
                force=True,
            )
            return
        if not open_path(path):
            # The folder is the fallback worth offering: it always opens, and
            # the file is sitting in it.
            self.notify(
                f"Could not open the log file — it is {path}. "
                "Use “More → Open config folder” in the tray menu and open it from there.",
                force=True,
            )

    def _request_quit(self) -> None:
        """Quit chosen in the tray or floating-icon menu: ask first while a take
        would be lost (`quit_question`), quit straight away otherwise.

        Only the menus come through here. The updater's restart calls `_quit`
        directly and must never stall on a question nobody may be there to
        answer. The box runs a nested event loop, during which the queue keeps
        draining (`_handle` starts this outside the poll timer's slot): the
        take can be stopped and finishes behind it, a second Quit click is
        dropped instead of stacking a second box, and a shutdown that began
        meanwhile (the updater) is not run a second time.
        """
        if self._quitting or self._quit_asking:
            return
        question = quit_question(
            self.state, bool(getattr(self, "retrying_take", None)), kept=_take_kept(self)
        )
        if question is not None:
            self._quit_asking = True
            try:
                confirmed = self._confirm_quit(question)
            finally:
                self._quit_asking = False
            if not confirmed or self._quitting:
                return
        self._quit()

    def _confirm_quit(self, question: str) -> bool:
        """The modal "quit anyway?" box; True when the user chose Quit. Keep
        running is the default button, so a reflexive Enter keeps the take."""
        from PySide6.QtCore import Qt
        from PySide6.QtWidgets import QMessageBox

        box = QMessageBox(QMessageBox.Icon.Question, f"Quit {APP_NAME}?", question)
        quit_button = box.addButton("&Quit", QMessageBox.ButtonRole.AcceptRole)
        keep_button = box.addButton("&Keep running", QMessageBox.ButtonRole.RejectRole)
        box.setDefaultButton(keep_button)
        box.setEscapeButton(keep_button)
        # Opened from the tray or the floating icon, with no window of ours
        # in front: without this it can come up behind the app being used.
        box.setWindowFlag(Qt.WindowType.WindowStaysOnTopHint, True)
        try:
            box.exec()
            return box.clickedButton() is quit_button
        finally:
            box.deleteLater()

    def _quit(self) -> None:
        log.info("shutting down")
        self._quitting = True
        if self._poll_timer is not None:
            self._poll_timer.stop()
        try:
            if self.recorder.active:
                self.recorder.stop()
        except Exception:
            log.debug("error stopping the recorder during shutdown", exc_info=True)
        # The state stays RECORDING through teardown — disarm a live-typing
        # worker explicitly or it may keep typing while the app shuts down.
        live, self._live_typer = self._live_typer, None
        if live is not None:
            try:
                live.hand_over()
            except Exception:
                log.debug("error disarming the live typer during shutdown", exc_info=True)
        try:
            self.integrations.reset()  # never leave a target app stuck muted
        except Exception:
            log.debug("error resetting mute integrations", exc_info=True)
        # Close the settings window BEFORE stopping the hotkeys: a running
        # hotkey test re-registers the global listener on close, which would
        # otherwise resurrect it after the stop below. force_close skips the
        # unsaved-changes prompt — a modal question would stall the shutdown
        # (and an updater restart) until answered.
        if self._settings_window is not None:
            try:
                self._settings_window.force_close()
            except Exception:
                log.debug("error closing the settings window during shutdown", exc_info=True)
        # The setup wizard for the same reasons, and one more: it asks before it
        # closes, and qapp.quit() below closes every window first — "Keep
        # setting up" would call the quit off with everything here torn down.
        if self._wizard is not None:
            try:
                self._wizard.force_close()
            except Exception:
                log.debug("error closing the setup wizard during shutdown", exc_info=True)
        _stop_hotkeys(self)
        self.engine_fallback.stop()
        self.tray.stop()
        if self.overlay is not None:
            try:
                self.overlay.destroy()
            except Exception:
                log.debug("error destroying overlay", exc_info=True)
        if self.qapp is not None:
            self.qapp.quit()


# ----------------------------------------------------------------- startup


def _ensure_std_streams() -> None:
    """Give the process usable std streams when it has none.

    A PyInstaller ``--windowed`` build runs without a console: ``sys.stdout``
    and ``sys.stderr`` are None. Libraries assume they exist — huggingface_hub's
    tqdm progress bar writes to ``sys.stderr`` during a model download, which
    crashed the whole transcription with "'NoneType' object has no attribute
    'write'". Devnull streams make any such write a harmless no-op. Called
    after ``_setup_logging`` so the real log handlers are already decided."""
    for name in ("stdout", "stderr"):
        if getattr(sys, name) is None:
            setattr(sys, name, open(os.devnull, "w", encoding="utf-8"))


def _setup_logging() -> None:
    handlers: list[logging.Handler] = []
    file_error: Exception | None = None
    try:
        # log_path(), not a name spelled here: the tray's "Open log file"
        # resolves the same helper, and a second spelling is how a menu entry
        # ends up opening a file nothing writes to.
        target = log_path()
        target.parent.mkdir(parents=True, exist_ok=True)
        handlers.append(
            logging.handlers.RotatingFileHandler(
                target, maxBytes=512 * 1024, backupCount=2, encoding="utf-8"
            )
        )
    except Exception as exc:
        # Remembered rather than logged: there is no logging yet. Reported below
        # so a windowed build that lost its only log file says so somewhere
        # instead of just going quiet.
        file_error = exc
    if sys.stderr is not None:  # absent in --windowed PyInstaller builds
        handlers.append(logging.StreamHandler())
    formatter = netutil.RedactingFormatter("%(asctime)s %(levelname)s %(name)s: %(message)s")
    for handler in handlers:
        handler.setFormatter(formatter)
    logging.basicConfig(level=logging.INFO, handlers=handlers or [logging.NullHandler()])
    if file_error is not None:
        log.warning("could not open the log file — logging to stderr only (%s)", file_error)


def _usage() -> str:
    """The `--help` text, naming the config directory this machine really uses.

    Built here rather than baked into a module constant: the directory depends
    on APPDATA/XDG_CONFIG_HOME, which belongs to the environment of the run
    asking for help, and resolving it at import time would put that lookup in
    front of `--version` too.

    Naming the resolved path is the whole point of the line. `--help` is what
    someone reaches for when the GUI does not come up, and that is exactly when
    the tray menu's "Open config folder" — the only other place the location is
    named — cannot be clicked. Sending them to look for "the platform config
    dir" left them guessing between three different conventions.

    A directory that cannot be resolved falls back to the wording this text
    always had: help that prints is worth more than help that is exact.
    """
    try:
        location = f"the config dir — on this machine:\n  {config_dir()}\n"
    except Exception:
        # No logging is configured yet (main() sets it up further down), and a
        # help text is not the place to start it — the fallback says the same
        # thing in general terms and nothing is lost but the exact path.
        location = "the platform config dir.\n"
    return f"""\
{APP_NAME} — push-to-talk voice typing. Started without a flag it runs as a
tray app; everything else is configured in its settings window, not here.

Usage: listen-to-me [--version | --selftest | --help]

  --version     Print the version and exit. Imports no Qt, so it works before
                the GUI dependencies are installed.
  --selftest    Run the packaging self-test and exit with its result (0 = pass).
                Needs every runtime dependency.
  -h, --help    Show this help and exit.

Settings live in config.json in {location}\
The tray menu's "More → Open config folder" points at it. Full docs: {REPO_URL}"""

_FLAGS = ("--version", "--selftest", "--help", "-h")

# Spellings other tools use for the same two questions, too short or too far
# from ours for a similarity match to find them. Keys are lowercase, like the
# argument they are compared with.
_FLAG_ALIASES = {"-v": "--version", "-?": "--help", "/?": "--help"}


def _closest_flag(arg: str) -> str | None:
    """The flag an unrecognized `arg` was most likely meant to be, or None.

    The refusal used to name the argument and point at `--help`, which leaves
    the user to spot the typo themselves in a list of three. Naming the likely
    flag turns `--verison` into an answer that only needs retyping. Case is
    ignored (`--VERSION`), a few other tools' spellings are mapped by hand
    (`-v`, `/?`), and anything that is not close to a real flag — `-x`, a
    file path — gets no suggestion: a wrong guess would be worse than none.
    Pure and Qt-free, like the rest of the flag handling.
    """
    import difflib

    lowered = arg.lower()
    if lowered in _FLAGS:
        return lowered
    if lowered in _FLAG_ALIASES:
        return _FLAG_ALIASES[lowered]
    matches = difflib.get_close_matches(lowered, _FLAGS, n=1, cutoff=0.6)
    return matches[0] if matches else None


def _end_process(code: int) -> NoReturn:
    """End the process with the exit code `code`, without the interpreter's own
    exit. The last step of a run of the app; `App._quit` came before.

    The interpreter waits for the workers of every `ThreadPoolExecutor`, even
    of one that a daemon thread uses, and `huggingface_hub` downloads a model's
    files in one. A Quit during a download left a process without a window that
    kept the single-instance lock, and the exe an update wants to replace,
    until the model was complete (#534).

    Of what the interpreter's exit did, the app needs two things, done here:

    - Qt is taken down. That hands a text copied in one of our windows over to
      Windows, or to an X11 clipboard manager; it would go with the process.
    - The log and the std streams are flushed.

    The rest is released by the system with the process: audio streams,
    connections, file locks.

    Always, not only while a download runs: its workers are daemon threads like
    our own, which are always there, so nothing public tells them apart. And a
    way out that every quit takes does not break unnoticed.
    """
    try:
        qt_core = sys.modules.get("PySide6.QtCore")  # absent when it failed to import
        qapp = None if qt_core is None else qt_core.QCoreApplication.instance()
        if qapp is not None:
            qapp.shutdown()
    except Exception:
        log.exception("could not take Qt down")
    for flush in (logging.shutdown, sys.stdout.flush, sys.stderr.flush):
        try:
            flush()
        except Exception:
            pass  # a full disk, a closed pipe: nowhere left to say so
    os._exit(code)


def main(argv=None) -> int:
    # First statement of the process, deliberately ahead of the flag handling:
    # in a frozen build this prepends the bundle directory to PATH so that the
    # newer portaudio.dll we ship is the one `sounddevice` loads (#194 — see
    # portaudio.py for the load order it exploits). It has to run before the
    # flags because main() returns for --version, --help and --selftest before
    # _setup_logging() is ever reached, and --selftest is the one run that can
    # actually verify the DLL: placed after the flag block, the self-test would
    # check the binary it was not given. It costs --version/--help nothing —
    # this is os.environ work only, no Qt and no sounddevice — so there is no
    # reason to move it down, and this comment is here because moving it down
    # is what a later tidy-up would do.
    portaudio.prepare_library_path()
    args = list(sys.argv[1:] if argv is None else argv)
    # Own flags only — they are stripped before Qt sees sys.argv (see App.run),
    # so an unrecognized one is nobody's and would otherwise be swallowed: the
    # app would come up as if nothing had been asked of it. A GUI launched from
    # a shortcut or the autostart entry never passes arguments, so refusing the
    # ones we don't know costs nothing and turns a typo into an answer.
    unknown = [arg for arg in args if arg not in _FLAGS]
    if unknown:
        # Checked before the known flags, not after: `--verison --version`
        # answering with the version would hide the typo it was asked about.
        stream = sys.stderr or sys.stdout
        print(f"{APP_NAME}: unknown option: {unknown[0]}", file=stream)
        suggestion = _closest_flag(unknown[0])
        if suggestion:
            print(f"Did you mean {suggestion}?", file=stream)
        print("Try --help for the three flags this app has.", file=stream)
        return 2
    if "--help" in args or "-h" in args:
        print(_usage())
        return 0
    if "--version" in args:
        print(f"{APP_NAME} {__version__}")
        return 0
    if "--selftest" in args:
        from .selftest import run as run_selftest

        return run_selftest()

    _setup_logging()
    _ensure_std_streams()

    # OS-level single-instance guard (named mutex / flock — see
    # singleinstance.py for why a TCP port bind was not reliable on Windows).
    # A refused start pings the running instance so it shows itself.
    global _instance_lock
    _instance_lock = singleinstance.acquire()
    if _instance_lock is None:
        log.info("another instance is already running — pinged it to show itself")
        print(f"{APP_NAME} is already running.", file=sys.stderr or sys.stdout)
        return 0

    try:
        from . import updater

        updater.cleanup_stale_update()
    except Exception:
        logging.getLogger(__name__).exception("stale update cleanup failed")
    code = 0
    try:
        App().run()
    except Exception:
        logging.getLogger(__name__).exception("fatal error")
        code = 1
    _end_process(code)  # does not return
