"""System tray icon and menu (QSystemTrayIcon)."""

from __future__ import annotations

import logging
import webbrowser

from PySide6.QtCore import QTimer
from PySide6.QtGui import QAction, QActionGroup
from PySide6.QtWidgets import QApplication, QMenu, QSystemTrayIcon

from . import APP_NAME, REPO_URL, device_picks, foreground
from .app_messages import nothing_to_copy_message
from .assistant import profile as assistant_profile
from .audio_file import FileTake
from .choices import (
    LANGUAGES,
    SOURCE_MIC,
    SOURCE_SYSTEM,
    SYSTEM_DEFAULT_DEVICE,
    absent_microphone_label,
    input_device_choices,
    input_device_from_label,
    language_label,
    listed_microphone,
    microphone_in_use,
    source_label,
)
from .config import inserts_system_audio
from .engine_fallback import running_config
from .history import entry_timestamp
from .key_hints import with_cancel_key, with_insert_last_key
from .keymap import hotkey_label
from .menu_keys import menu_text
from .qtutil import busy_cursor, tray_icon

log = logging.getLogger(__name__)

# How many of the latest transcripts the tray lists, and how much of one fits
# on a menu line before it is elided.
_RECENT_LIMIT = 5
_RECENT_CHARS = 56

# Started from the OS autostart, the app can be up before the shell's
# notification area is: the icon is then silently dropped and never appears.
_RETRY_MS = 2000
_RETRY_LIMIT = 30  # ~1 minute of logging in is enough for any machine

_STATE_LABELS = {
    "idle": "Idle — press the hotkey to record",
    "recording": "Recording…",
    "processing": "Transcribing…",
}

# Shown instead of the idle status while the global hotkey is suspended: an app
# that looks idle while its hotkey does nothing is indistinguishable from a
# broken one, and this line is the first place anyone looks.
_PAUSED_LABEL = "Hotkey paused — switch it back on in this menu"

# What ends a take while the hotkey is suspended: this menu's own Stop entry,
# which starts with these words for either source.
_PAUSED_STOP_HINT = "click “Stop recording” in this menu"

# The two labels of the second source's entry (#191). Both name the source:
# with two start entries in one menu, a bare "Stop recording" would not say
# which of the two takes it ends.
_SYSTEM_START_LABEL = "Record system audio"
_SYSTEM_STOP_LABEL = "Stop recording system audio (insert text)"
# …and what Stop says when that source's transcript goes to the clipboard
# instead of the cursor (`system_audio.insert_at_cursor` off).
_SYSTEM_STOP_COPY_LABEL = "Stop recording system audio (copy text)"


def system_stop_label(cfg) -> str:
    """The Stop entry for a running system-audio take, naming where its
    transcript will go — the tray and the floating icon's menu both read it,
    so the two can never promise different destinations."""
    return _SYSTEM_STOP_LABEL if inserts_system_audio(cfg) else _SYSTEM_STOP_COPY_LABEL


# The cancel entry's two faces. While a take records it discards the take;
# while one is transcribed the decode cannot be stopped, but its result can be
# kept away from the cursor — by then the user may well be typing in another
# window, which is where a long take's text would otherwise be pasted.
_CANCEL_LABEL = "Cancel recording"
_ASSISTANT_LABEL = "Assistant post-processing"
_WITHHOLD_LABEL = "Don't insert this transcript"
_WITHHOLD_TOOLTIP = (
    "The transcription keeps running, but its text will not be inserted at the "
    "cursor — it goes to Settings → History instead."
)
# With the history off there is no "instead": the text held back is gone, and
# the entry has to say so before the click, not the notification after it.
_DISCARD_LABEL = "Discard this transcript"
_DISCARD_TOOLTIP = (
    "The transcription keeps running, but its text will not be inserted at the "
    "cursor — and the history is off, so it is not kept anywhere."
)


def cancel_entry(state: str, history_enabled: bool = True) -> tuple[str, str] | None:
    """(label, tooltip) of the cancel entry in `state`, or None to hide it.
    `history_enabled`: whether a transcript that is held back is still kept.

    Shared by the tray and the floating icon's menu, so the two can never
    offer the entry in different states or under different names.
    """
    if state == "recording":
        return _CANCEL_LABEL, "Discard the running recording — nothing is inserted."
    if state == "processing":
        if history_enabled:
            return _WITHHOLD_LABEL, _WITHHOLD_TOOLTIP
        return _DISCARD_LABEL, _DISCARD_TOOLTIP
    return None


def never_inserted(app) -> bool:
    """Whether what is being transcribed stays away from the cursor anyway: a
    kept recording transcribed again or a file (`audio_file`). There is no
    insertion to announce or to hold back then. Only asked while something is
    transcribed. getattr keeps the self-test's App stubs working."""
    return bool(getattr(app, "retrying_take", None)) or isinstance(
        getattr(app, "_withhold", None), FileTake
    )


def _apply_cancel_entry(action, state: str, app) -> None:
    """Show, name and describe a menu's cancel entry for `state`."""
    entry = None
    if state != "processing" or not never_inserted(app):
        entry = cancel_entry(state, bool(app.cfg["history_enabled"]))
    action.setVisible(entry is not None)
    if entry is not None:
        action.setText(menu_text("cancel", entry[0]))
        action.setToolTip(with_cancel_key(app, entry[1]) if state == "recording" else entry[1])


# Why the entries that would start or pause something are greyed out while App
# would only refuse the click.
_RECORDING_TOOLTIP = "Stop the running recording first."
_PROCESSING_TOOLTIP = "Available again when the running transcription is done."
_PAUSE_TOOLTIP = (
    "Stop the global hotkey from firing until you switch it back on — "
    "for a game or another app that needs the same keys. The "
    "combination itself is kept, and the pause is forgotten on restart."
)
_SYSTEM_TOOLTIP = (
    "Record what the computer plays (a call, a meeting, a video) instead of "
    "the microphone, through the device chosen under Settings → Audio "
    "(automatic by default). No hotkey needed for this entry."
)
_COPY_TOOLTIP = "Put the text of the most recent recording back on the clipboard."


# The "Dictation language" submenu's own line, which also names the language in
# use ("Dictation language: German — Deutsch [de]") — see _sync_language_title.
_LANGUAGE_TITLE = "Dictation language"
# The same for the "Microphone" submenu ("Microphone: USB Headset") — see
# _sync_mic_title, which names it without asking PortAudio.
_MIC_TITLE = "Microphone"

# Shown instead of the language list while the Parakeet backend is running:
# it detects the language itself and ignores the setting, exactly as the Home
# page and the Engine page already say. Thirty-five entries that change
# nothing would be the silent no-op this menu exists to avoid.
_LANGUAGE_PARAKEET_NOTE = "Parakeet detects the language itself"
# The same for a single-language Parakeet model (the German fine-tune): it
# ignores the setting too, and knows one language instead of detecting any.
_LANGUAGE_PARAKEET_SINGLE_NOTE = "This Parakeet model knows {language} only"


def format_duration(seconds) -> str:
    """`seconds` as ``m:ss`` — ``h:mm:ss`` once a take passes the hour.

    Deliberately unshakeable about its input: it renders a value derived from a
    clock into a label that is rebuilt every second inside the app's poll
    timer, and a status line must never be the thing that raises there. A
    negative value (a clock read before the take was stamped) and anything
    unusable read 0:00.
    """
    try:
        total = int(float(seconds))
    except (TypeError, ValueError, OverflowError):
        return "0:00"
    total = max(0, total)
    hours, rest = divmod(total, 3600)
    minutes, secs = divmod(rest, 60)
    if hours:
        return f"{hours}:{minutes:02d}:{secs:02d}"
    return f"{minutes}:{secs:02d}"


def transcribing_label(elapsed=None) -> str:
    """The status of a take that is being transcribed, with how long that has
    taken so far once App starts counting it.

    A dictation transcribes in a second or two, but a fifteen-minute
    system-audio take on the CPU can take minutes — and a "Transcribing…" that
    does not change for minutes cannot be told from an app that hung. App only
    hands a clock over once the transcription has run for a few seconds
    (`app._PROCESSING_CLOCK_AFTER_S`), so a normal dictation keeps the plain
    word. "for": the clock counts the work, and "Transcribing 1:12…" would read
    as the length of the recording. One function for the tray, the floating
    icon and the Home hero, so the three cannot word the same second three ways.
    """
    if elapsed is None:
        return _STATE_LABELS["processing"]
    return f"Transcribing for {format_duration(elapsed)}…"


def recent_entry_label(
    entry: dict, max_chars: int = _RECENT_CHARS, *, number: int | None = None
) -> str:
    """One menu line for a stored transcript: its text on a single line, elided.

    A menu item is one line whatever the dictation did, so the line breaks a
    dictated paragraph carries are folded into spaces rather than dropping the
    text after the first one. Qt reads a single ``&`` as the mnemonic marker
    and would swallow it while underlining the next letter — the entry would
    then advertise text it does not contain, so every ``&`` is doubled.

    str(): history.json is untrusted input and the store's own normalization
    is not this function's to assume.

    ``number`` (1–9) leads the line with that digit as its access key, the way
    a "recent files" list is numbered: with the submenu open, pressing ``2``
    copies the one before last. The menus had no mnemonics at all, so from the
    keyboard every transcript was reached by arrowing down past the ones above
    it. Outside 1–9 no key is given rather than one Qt would cut to its first
    digit.
    """
    text = " ".join(str(entry.get("text", "")).split())
    if len(text) > max_chars:
        text = text[:max_chars].rstrip() + "…"
    text = text.replace("&", "&&")
    if number is not None and 1 <= number <= 9:
        return f"&{number} {text}"
    return text


# The words as recognized, when the assistant rewrote the newest transcript.
# Shared with the floating icon's menu, which carries the same entry.
_ORIGINAL_LABEL = "Copy last transcript without the assistant"
_ORIGINAL_TOOLTIP = (
    "Put the newest transcript on the clipboard as it was recognized, "
    "before the assistant rewrote it. Kept until the next transcript."
)

# The last entry of both "Recent transcripts" submenus. The submenu is bounded
# to a few transcripts — the History page is the archive — and the way there
# from either icon was Settings…, then the sidebar: the one dictation that had
# just scrolled off the list was the one that took the longest to reach.
# "H" is its access key: the transcripts above it are keyed 1–5, so without
# one the keyboard still had to arrow past all of them to get here.
_HISTORY_LINK_LABEL = "Open &history…"


def current_assistant_original(app) -> tuple[str, str] | None:
    """`app.assistant_original` while the newest stored transcript is still
    that rewrite, else None.

    The pair is memory only and outlives anything the History page does: once
    the rewrite was deleted, the history cleared or a newer entry stored, the
    newest transcript is no longer the one it belongs to, and "Copy last
    transcript without the assistant" would only answer "Nothing to copy" —
    so the entry must not be offered (#493), and the click refuses on the same
    rule. Reads the history file — only while there is a pair at all — so main
    thread only: a menu opening, a state change, a click. Touches nothing —
    the recording worker may be setting a newer pair at the same moment.
    getattr keeps the self-test's App stubs working.
    """
    pair = getattr(app, "assistant_original", None)
    if pair is None:
        return None
    try:
        latest = app.history.latest()
    except Exception as exc:
        log.warning("could not read the transcript history: %s", exc)
        return None
    return pair if latest == pair[0] else None


def _sync_copy_entry(action, app) -> None:
    """Grey "Copy last transcript" out while there is nothing to copy, and let
    its tooltip say why, in the words the refused click has.

    Reads the history file, so only for a menu that is on screen or about to
    be. A newest transcript that was never stored keeps the entry clickable:
    it reads like a normal history here, and App's answer explains it (#489).
    """
    try:
        if app.history.latest():
            action.setEnabled(True)
            action.setToolTip(with_insert_last_key(app, _COPY_TOOLTIP))
            return
        action.setToolTip(
            nothing_to_copy_message(app.history, bool(app.cfg["history_enabled"]))
        )
        action.setEnabled(False)
    except Exception:
        log.debug("could not check the history for the menu", exc_info=True)
        action.setEnabled(True)  # the click names the problem


def _apply_updates_entry(action, tag: str | None) -> None:
    """Name the updates entry after the newer version `tag`, if there is one."""
    if tag:
        action.setText(menu_text("updates", f"Update available ({tag})…"))
        action.setToolTip(f"Version {tag} is ready — open Updates to review and install.")
    else:
        action.setText(menu_text("updates", _UPDATES_DEFAULT_LABEL))
        action.setToolTip(_UPDATES_DEFAULT_TOOLTIP)


def sync_shared_entries(surface, state: str, *, opening: bool) -> None:
    """Bring the entries both menus have in step with the app.

    `surface` is the Tray or the Overlay: one body, so the twins can never
    describe the same take differently. An entry whose click App would only
    refuse is greyed out in place — the ones with nothing to act on at all
    (cancel, the assistant's original) are hidden instead, see `cancel_entry`.
    `opening`: the menu is about to be shown, which is worth a look at the
    history file; a mere state change is only while the menu is on screen.
    """
    app = surface.app
    source = surface._source() if state == "recording" else None
    refused = {"recording": _RECORDING_TOOLTIP, "processing": _PROCESSING_TOOLTIP}.get(state)

    stops = source == SOURCE_MIC
    label = "Stop recording (insert text)" if stops else "Start recording"
    tip = "Stop the running recording and insert the transcript."
    surface._act_toggle.setText(menu_text("toggle", label))
    surface._act_toggle.setToolTip(tip if stops else refused or "Start a microphone recording.")
    surface._act_toggle.setEnabled(stops or refused is None)

    stops = source == SOURCE_SYSTEM
    label = system_stop_label(app.cfg) if stops else _SYSTEM_START_LABEL
    tip = "Stop the running system-audio recording and transcribe it."
    surface._act_system.setText(menu_text("system", label))
    surface._act_system.setToolTip(tip if stops else refused or _SYSTEM_TOOLTIP)
    surface._act_system.setEnabled(stops or refused is None)

    _apply_cancel_entry(surface._act_cancel, state, app)
    surface._act_original.setVisible(current_assistant_original(app) is not None)
    if opening or surface._menu.isVisible():
        _sync_copy_entry(surface._act_copy, app)
    # Re-read rather than left to the click that toggled it: App refuses to
    # pause during a take, and the tick has to go back where it was.
    surface._act_pause.setChecked(surface._paused())
    surface._act_pause.setToolTip(refused or _PAUSE_TOOLTIP)
    surface._act_pause.setEnabled(refused is None)


def add_history_link(menu: QMenu, app) -> None:
    """End a "Recent transcripts" submenu with the way to the full History page.

    Added whatever the list above it says: with no transcripts the page is
    still where the history switch and a failed take kept for a retry are, and
    with an unreadable file it is where that file is named and can be cleared.
    Shared by the tray and the floating icon so the two submenus stay twins.
    """
    menu.addSeparator()
    action = menu.addAction(_HISTORY_LINK_LABEL)
    action.setToolTip("Every stored transcript — search, export, delete — in Settings → History.")
    action.triggered.connect(lambda: app.post("history"))


def fill_recent_menu(menu: QMenu, app, logger: logging.Logger, surface: str, post=None) -> None:
    """(Re-)build a "Recent transcripts" submenu from the history file.

    The one body behind the tray's submenu and the floating icon's twin, so the
    two cannot drift into two interpretations of the same list. `logger` and
    `surface` ("tray" / "overlay") keep each caller's log line as it was;
    `post` is what a chosen transcript goes through, `app.post` when left out.
    """
    post = post or app.post
    menu.clear()
    try:
        entries = app.history.entries()[:_RECENT_LIMIT]
    except Exception:
        logger.exception("could not read the transcript history for the %s menu", surface)
        failed = menu.addAction("Could not read the history")
        failed.setEnabled(False)
        add_history_link(menu, app)
        return
    if not entries:
        empty = menu.addAction("No transcripts yet")
        empty.setEnabled(False)
        add_history_link(menu, app)
        return
    for number, entry in enumerate(entries, 1):
        text = str(entry.get("text", ""))
        action = menu.addAction(recent_entry_label(entry, number=number))
        stamp = entry_timestamp(entry)
        # The label is elided and stripped of its line breaks — the tooltip
        # carries when it was dictated, which is how two similar-looking
        # transcripts are told apart.
        action.setToolTip(f"{stamp} — copy this transcript" if stamp else "Copy this transcript")
        action.triggered.connect(lambda _checked=False, t=text: post("copy_text", t))
    add_history_link(menu, app)


def state_label(
    state: str, cfg, elapsed=None, paused: bool = False, source: str = SOURCE_MIC
) -> str:
    """The tray's one-line status, naming the combination that acts on it.

    "Press the hotkey" is the one thing the tray can't assume the user knows:
    it is configurable, it was chosen once in a wizard, and the tray icon is
    exactly where someone looks after forgetting it. Spelling it out costs a
    lookup per state change and saves opening the settings window.

    `elapsed` (seconds) puts the running take's clock into the recording
    status — and, while a take is transcribed, how long that has taken
    (`transcribing_label`) — `paused` replaces the idle status while the global
    hotkey is suspended, and the hotkey a running take names. Both are opt-in
    per call rather than read from the app, so every caller that only knows the
    state keeps the wording it always had — and so the label stays a pure
    function of its arguments.

    `source` is the recording source of the running take (#191) and changes the
    recording status only. That take is stopped by *its own* hotkey, so naming
    the dictation combination during a system-audio recording would name the
    one key that does not end it; the second source's combination lives in
    `system_audio.hotkey` and its verb in `system_audio.hotkey_mode`. Every
    other state is about starting a dictation, whose hotkey is the
    microphone's — which is also why the default keeps every existing caller's
    wording exactly as it was.

    Falls back to the generic wording when the combination can't be rendered
    (an empty or unusable `hotkey` in the config) — never to a raw pynput
    token in the middle of a sentence. For the second source an empty
    combination is its documented "off" state, so such a take was started from
    a menu entry: the status then says what is recording and invents no key.
    """
    if paused and state == "idle":
        # Naming the hotkey here would be a lie: pressing it does nothing.
        return _PAUSED_LABEL
    generic = _STATE_LABELS.get(state, state)
    system = state == "recording" and source == SOURCE_SYSTEM
    if state == "recording" and (elapsed is not None or system):
        # A speaker has no clock, and the take has a cap: without this the only
        # feedback about a running recording was the heads-up 30 s before it.
        # The source is named for the reason the floating icon names it
        # (overlay._recording_label): a bare "Recording…" over a system-audio
        # take reads as an open microphone, and both end up at the cursor.
        clock = "" if elapsed is None else f" {format_duration(elapsed)}"
        what = f"Recording {source_label(SOURCE_SYSTEM)}" if system else "Recording"
        generic = f"{what}{clock}…"
    if state == "processing":
        # No hotkey to name: a press now only says "still transcribing".
        return transcribing_label(elapsed)
    if state not in ("idle", "recording"):
        return generic
    if paused:  # recording: the same lie, about the key that stops the take
        return f"{generic} {_PAUSED_STOP_HINT}"
    try:
        # The two sources are configured separately, and the key names inside
        # the system_audio section are the same as the top-level ones.
        keys = cfg["system_audio"] if system else cfg
        combo = hotkey_label(keys["hotkey"])
        hold = keys["hotkey_mode"] == "hold"
    except Exception:
        log.debug("could not render the hotkey for the tray status", exc_info=True)
        return generic
    if not combo:
        return generic
    if state == "recording":
        # Hold mode stops on release, so "press it again" would be wrong.
        return f"{generic} {'release' if hold else 'press'} {combo} to stop"
    return f"Idle — press {combo} to record"


UNLOAD_MODEL_TOOLTIP = (
    "Free the memory the transcription model occupies. The next recording "
    "loads it back automatically — that one take starts a little slower."
)
_RESET_OVERLAY_LABEL = "Reset floating icon position"
_RESET_OVERLAY_TOOLTIP = (
    "Bring the floating icon back to the bottom right — for when it "
    "was dragged off screen or a monitor change left it somewhere "
    "unreachable."
)
_RESET_OVERLAY_DISABLED_TOOLTIP = (
    "The floating icon is switched off — enable “Show floating icon” first."
)
_UPDATES_DEFAULT_LABEL = "Check for updates…"
_UPDATES_DEFAULT_TOOLTIP = "Check whether a newer version is available."


def _make_tray_icon(state: str, *, badge: str | None = None):
    """Build the tray QIcon, forwarding `badge` when `tray_icon` supports it."""
    if badge is not None:
        try:
            return tray_icon(state, badge=badge)
        except TypeError:
            pass
    return tray_icon(state)


def _state_icon(state: str, source: str):
    """The tray QIcon for `state`, badged while a system-audio take records."""
    badge = "system" if state == "recording" and source == SOURCE_SYSTEM else None
    return _make_tray_icon(state, badge=badge)


class Tray:
    def __init__(self, app):
        self.app = app
        self._icon = None
        self._menu = None
        self._act_state = None
        self._act_toggle = None
        self._act_system = None  # the second source's start/stop entry (#191)
        self._act_cancel = None
        self._act_copy = None
        self._act_pause = None
        self._act_assistant = None
        self._act_original = None
        self._act_overlay = None
        self._act_reset = None
        self._act_unload = None
        self._act_updates = None
        self._available_update: str | None = None
        self._recent_menu = None
        self._more_menu = None
        self._language_menu = None
        self._language_group = None
        self._mic_menu = None
        self._mic_group = None
        self._retry_timer = None
        self._retries = 0
        # Text of a running download; while set it owns the tooltip and
        # the status line (see set_progress).
        self._progress: str | None = None
        # The notification on screen, for the click on it: Qt's messageClicked
        # carries no text, and a new message replaces the previous one.
        self._last_message: str | None = None

    def start(self) -> None:
        app = self.app
        idle_label = state_label("idle", app.cfg)
        self._icon = QSystemTrayIcon(_make_tray_icon("idle"))
        self._icon.setToolTip(f"{APP_NAME} — {idle_label}")

        menu = QMenu()
        self._menu = menu

        self._act_state = QAction(menu)
        self._show_status(idle_label)
        self._act_state.setEnabled(False)
        menu.addAction(self._act_state)
        menu.addSeparator()

        self._act_toggle = QAction(menu)  # named by sync_shared_entries
        self._act_toggle.triggered.connect(lambda: self._post_from_menu("toggle"))
        menu.addAction(self._act_toggle)

        # The second recording source (#191): what the computer plays — a call,
        # a meeting, a video — instead of the microphone. Its own entry rather
        # than a mode switch on the one above, so a click here can never change
        # what the dictation hotkey records.
        #
        # Deliberately never greyed out with "no hotkey set":
        # this entry needs neither the hotkey (it posts the toggle itself) nor a
        # configured device (App resolves the loopback device, auto-picks the
        # best candidate and refuses the take with an actionable notification
        # when the machine has none). Disabling it would hide the whole second
        # source behind a setting — while a click that explains what is missing
        # is the discoverable path, and the only one for a user who wants a
        # single recording without giving up a global hotkey for it.
        self._act_system = QAction(menu)
        self._act_system.triggered.connect(
            lambda: self._post_from_menu("toggle", SOURCE_SYSTEM)
        )
        menu.addAction(self._act_system)

        self._act_cancel = QAction(menu_text("cancel", _CANCEL_LABEL), menu)
        self._act_cancel.triggered.connect(lambda: self._post_from_menu("cancel"))
        menu.addAction(self._act_cancel)

        self._act_copy = QAction(menu_text("copy", "Copy last transcript"), menu)
        self._act_copy.triggered.connect(lambda: self._post_from_menu("copy_last"))
        menu.addAction(self._act_copy)

        # The words as recognized, when the assistant rewrote the newest
        # transcript — the rewrite is what was inserted and stored. Shown only
        # then, like "Cancel recording" only while there is a take.
        self._act_original = QAction(menu_text("original", _ORIGINAL_LABEL), menu)
        self._act_original.setToolTip(_ORIGINAL_TOOLTIP)
        self._act_original.triggered.connect(lambda: self._post_from_menu("copy_original"))
        menu.addAction(self._act_original)

        # …and the ones before it. Reaching the second-newest transcript meant
        # opening Settings and walking the sidebar to History — four steps for
        # a dictation that is two minutes old.
        self._recent_menu = QMenu(menu_text("recent", "Recent transcripts"), menu)
        self._recent_menu.setToolTipsVisible(True)
        # Filled when it opens, not when it is built: the recording worker
        # appends to the history while this menu sits idle, so a list built at
        # startup would be stale within one dictation.
        self._recent_menu.aboutToShow.connect(self._fill_recent_menu)
        act_recent = menu.addMenu(self._recent_menu)
        act_recent.setToolTip("Copy any of the last few transcripts back to the clipboard.")
        # QMenu ignores its actions' tooltips unless asked — without this the
        # hints above would exist but never render on any platform.
        menu.setToolTipsVisible(True)
        menu.addSeparator()

        # The dictation language, without the walk through Settings → Engine.
        # It is the one recognition setting that changes between two takes: a
        # fixed language transcribes more accurately than "Auto-detect", so
        # anyone who dictates in two languages either pays that accuracy for
        # the convenience of leaving it on auto, or opens the settings window
        # several times a day. Tray-only, like "Open config
        # folder" — the floating icon's menu is deliberately the short
        # one and carries what a running take needs, not what configures it.
        self._language_menu = QMenu(menu_text("language", _LANGUAGE_TITLE), menu)
        self._language_menu.setToolTipsVisible(True)
        # One long-lived group rather than one per fill: menu.clear() deletes
        # the actions it owns and a destroyed QAction leaves its group by
        # itself, so nothing accumulates across openings.
        self._language_group = QActionGroup(self._language_menu)
        self._language_group.setExclusive(True)
        # Filled when it opens, for the reason the recent-transcripts menu is:
        # the same setting lives on the Engine page, and a tick rendered once
        # at startup would point at the language the app no longer uses.
        self._language_menu.aboutToShow.connect(self._fill_language_menu)
        act_language = menu.addMenu(self._language_menu)
        act_language.setToolTip(
            "Switch the language the recording is transcribed in — the same "
            "setting as Settings → Engine → Spoken language, one click away. Naming "
            "the language instead of leaving it on “Auto-detect” makes the "
            "recognition more accurate."
        )
        # The entry names the language in use on its own line, so checking it
        # before a dictation costs a glance instead of opening the submenu and
        # hunting a tick among thirty-five entries. Re-read every time the
        # tray menu opens, for the reason the submenu itself is: the Engine
        # page writes the same key.
        menu.aboutToShow.connect(self._sync_language_title)
        self._sync_language_title()

        # The microphone, for the same reason as the language above: it is the
        # other setting that changes between two takes — the headset goes on
        # for a call and comes off after it, a laptop moves to the docking
        # station — and each switch was a walk to Settings → Audio. Same list
        # and spelling as that page's Input device box.
        self._mic_menu = QMenu(menu_text("microphone", _MIC_TITLE), menu)
        self._mic_menu.setToolTipsVisible(True)
        self._mic_group = QActionGroup(self._mic_menu)
        self._mic_group.setExclusive(True)
        # Filled when it opens, never at startup or with the main menu: the
        # list comes from PortAudio, which can stall for a moment, and only
        # somebody who points at this entry wants to wait for it.
        self._mic_menu.aboutToShow.connect(self._fill_mic_menu)
        act_mic = menu.addMenu(self._mic_menu)
        act_mic.setToolTip(
            "Switch the input device the next recording uses — the same setting "
            "as Settings → Audio → Input device, one click away."
        )
        # Named on its own line like the language above, and re-read on every
        # opening for the same reason — but from what is already known, never
        # from PortAudio: the submenu's own list is the one thing this menu
        # may wait for, and only once somebody points at it.
        menu.aboutToShow.connect(self._sync_mic_title)
        self._sync_mic_title()

        # The assistant's microphone profile, for the third setting that
        # changes between two takes: cleanup wanted for a mail, not for a
        # command line or a code comment. Only the microphone profile — the
        # system-audio one sends recorded meetings to the endpoint, and its
        # switch stays on the Assistant page, next to the line naming where
        # they would go.
        self._act_assistant = QAction(menu_text("assistant", _ASSISTANT_LABEL), menu)
        self._act_assistant.setCheckable(True)
        self._act_assistant.setToolTip(
            "Send microphone dictations through the assistant before they are "
            "inserted — the same switch as Settings → Assistant → Microphone "
            "dictation. System audio keeps its own switch there."
        )
        self._act_assistant.triggered.connect(lambda: self._post_from_menu("toggle_assistant"))
        menu.addAction(self._act_assistant)

        self._act_pause = QAction(menu_text("pause", "Pause hotkey"), menu)
        self._act_pause.setCheckable(True)
        self._act_pause.triggered.connect(lambda: self._post_from_menu("toggle_hotkey_pause"))
        menu.addAction(self._act_pause)

        self._act_overlay = QAction(menu_text("overlay", "Show floating icon"), menu)
        self._act_overlay.setCheckable(True)
        self._act_overlay.setChecked(bool(app.cfg["overlay"]["enabled"]))
        self._act_overlay.setToolTip("Show or hide the always-on-top floating recording icon.")
        self._act_overlay.triggered.connect(lambda: self._post_from_menu("toggle_overlay"))
        menu.addAction(self._act_overlay)
        menu.addSeparator()

        act_settings = QAction(menu_text("settings", "Settings…"), menu)
        act_settings.setToolTip("Open the Settings window.")
        act_settings.triggered.connect(lambda: app.post("settings"))
        menu.addAction(act_settings)

        self._act_updates = QAction(menu)
        _apply_updates_entry(self._act_updates, self._available_update)
        self._act_updates.triggered.connect(lambda: app.post("updates"))
        menu.addAction(self._act_updates)

        act_help = QAction(menu_text("help", "Help / Troubleshooting"), menu)
        act_help.setToolTip("Open the in-app help and troubleshooting guide.")
        act_help.triggered.connect(lambda: app.post("help"))
        menu.addAction(act_help)

        # What is needed once in a blue moon, off the first level.
        more = QMenu(menu_text("more", "More"), menu)
        more.setToolTipsVisible(True)
        self._more_menu = more
        menu.addMenu(more)

        # The same action the floating icon offers on its own right-click menu —
        # but that one is only reachable while the icon can be found and hit.
        # An icon dragged until a sliver is left on screen, buried behind
        # another window, or parked on a monitor that has since been
        # rearranged is exactly the case this entry exists for, and the tray is
        # then the only surface still in reach. Disabled while the icon is off.
        self._act_reset = QAction(menu_text("reset", _RESET_OVERLAY_LABEL), more)
        self._act_reset.triggered.connect(lambda: self._post_from_menu("reset_overlay_position"))
        more.addAction(self._act_reset)

        # Twin of the floating icon's entry, like the reset above: the icon may
        # be switched off, and the memory is just as occupied then.
        act_unload = QAction(menu_text("unload", "Unload model"), more)
        act_unload.setToolTip(UNLOAD_MODEL_TOOLTIP)
        act_unload.triggered.connect(lambda: self._post_from_menu("unload_model"))
        more.addAction(act_unload)
        self._act_unload = act_unload

        act_config = QAction(menu_text("config", "Open config folder"), more)
        act_config.setToolTip("Open the folder containing config.json, history.json, and log files.")
        act_config.triggered.connect(lambda: app.post("open_config"))
        more.addAction(act_config)

        # "See the log file." is how a dozen of this app's notifications end,
        # and until now none of them said where that file is: the only route
        # was "Open config folder" above plus knowing the file name. The entry
        # that the sentence sends people looking for now exists.
        act_log = QAction(menu_text("log", "Open log file"), more)
        act_log.setToolTip(
            "Open listen-to-me.log — the file every “see the log file” message "
            "means. It lives in the config folder above."
        )
        act_log.triggered.connect(lambda: app.post("open_log"))
        more.addAction(act_log)

        act_project = QAction(menu_text("project", "Project page"), more)
        act_project.setToolTip("Open the GitHub project page in your browser.")
        act_project.triggered.connect(self._open_project_page)
        more.addAction(act_project)
        menu.addSeparator()

        act_quit = QAction(menu_text("quit", "Quit"), menu)
        act_quit.setToolTip(f"Exit {APP_NAME}.")
        act_quit.triggered.connect(lambda: app.post("quit_request"))
        menu.addAction(act_quit)

        menu.aboutToShow.connect(self._sync_menu_state)
        self._sync_menu_state()

        self._icon.setContextMenu(menu)
        # Left click / double click the tray icon: open the main window.
        self._icon.activated.connect(self._on_activated)
        # A notification that names a place ("Settings → Audio", "see the log
        # file") opens it when clicked, instead of being a dead end.
        self._icon.messageClicked.connect(self._on_message_clicked)
        # Refresh tray icon contrast when the OS switches Light/Dark mode,
        # even if the Settings window has never been opened.
        self._theme_slot = None
        try:
            qapp = QApplication.instance()
            if qapp is not None:
                self._theme_slot = lambda _scheme: self.refresh_theme()
                qapp.styleHints().colorSchemeChanged.connect(self._theme_slot)
        except Exception:
            self._theme_slot = None
            log.debug("could not watch OS colorSchemeChanged for tray", exc_info=True)
        self._icon.show()
        if not QSystemTrayIcon.isSystemTrayAvailable():
            log.warning(
                "no system tray available yet — retrying for %d s",
                _RETRY_MS * _RETRY_LIMIT // 1000,
            )
            self._retries = 0
            self._retry_timer = QTimer()
            self._retry_timer.timeout.connect(self._retry_show)
            self._retry_timer.start(_RETRY_MS)

    def _post_from_menu(self, *event) -> None:
        """Post the event of a menu entry that opens no window, with the window
        the user works in back in front: the click on the icon left the taskbar
        there, where the text of a "Stop recording (insert text)" got lost, or
        of a take that the hotkey starts right after a change of the language
        (#534). Now and not once the event is handled — Windows allows it for
        the click only."""
        foreground.give_back()
        self.app.post(*event)

    def _fill_recent_menu(self) -> None:
        """(Re-)build the "Recent transcripts" submenu from the history file.

        Runs on the Qt main thread every time the submenu opens. A history that
        cannot be read is named as such instead of showing an empty list: an
        app that offers nothing looks the same as one that stored nothing,
        which is the one thing this must not do.
        """
        menu = self._recent_menu
        if menu is None:
            return
        fill_recent_menu(menu, self.app, log, "tray", self._post_from_menu)

    def _fill_language_menu(self) -> None:
        """(Re-)build the "Dictation language" submenu from the current config.

        Runs on the Qt main thread every time the submenu opens, so the tick
        follows a language picked on the Engine page just as readily as one
        picked here — the two surfaces write the same key and must never
        disagree about which language is live.

        A config that cannot be read says so rather than offering a list of
        languages none of which is ticked: an app that shows no current value
        looks exactly like one set to the first entry, which is the mistake
        the recent-transcripts menu avoids the same way.
        """
        menu = self._language_menu
        if menu is None:
            return
        menu.clear()
        try:
            backend = running_config(self.app)["backend"]
            current = str(self.app.cfg["language"])
            parakeet_language = self._parakeet_language() if backend == "parakeet" else None
        except Exception:
            log.exception("could not read the configured dictation language")
            failed = menu.addAction("Could not read the settings")
            failed.setEnabled(False)
            return
        if backend == "parakeet":
            if parakeet_language:
                text = _LANGUAGE_PARAKEET_SINGLE_NOTE.format(
                    language=language_label(parakeet_language)
                )
            else:
                text = _LANGUAGE_PARAKEET_NOTE
            note = menu.addAction(text)
            note.setEnabled(False)
            tip = "Parakeet ignores the dictation language setting. "
            if self.app.cfg["backend"] == "parakeet":
                tip += "Switch the backend in Settings → Engine to pick a fixed language."
            else:
                tip += "It is the fallback engine, running until the main one can be used again."
            note.setToolTip(tip)
            return
        for code, _name in LANGUAGES:
            # language_label, not the bare name: the Engine page's combo lists
            # exactly these strings, and two surfaces for one setting that
            # spell the same language differently read as two settings.
            action = menu.addAction(language_label(code))
            action.setCheckable(True)
            action.setChecked(code == current)
            if self._language_group is not None:
                self._language_group.addAction(action)
            # App validates the code against this same list and does the
            # saving: the tray never writes the config itself, exactly like
            # every other entry in this menu.
            action.triggered.connect(
                lambda _checked=False, chosen=code: self._post_from_menu("set_language", chosen)
            )

    def _fill_mic_menu(self) -> None:
        """(Re-)build the "Microphone" submenu from the device list and the
        config, every time it opens.

        The entries are `input_device_choices`' — the labels of the Audio
        page's Input device box, index prefix included: PortAudio lists one
        microphone once per host API on Windows, and the index is the only
        thing that tells two equal names apart. A list that could not be read
        shows its inline error entry, disabled, rather than an empty menu, and
        a config that cannot be read says so instead of ticking nothing.
        """
        menu = self._mic_menu
        if menu is None:
            return
        menu.clear()
        try:
            pick = device_picks.stored(self.app.cfg, SOURCE_MIC)
        except Exception:
            log.exception("could not read the configured input device")
            failed = menu.addAction("Could not read the settings")
            failed.setEnabled(False)
            return
        # The wait cursor the Audio page and the setup wizard show for the same
        # PortAudio enumeration: it runs on the Qt main thread, and without it
        # the open tray menu just freezes until the submenu appears.
        with busy_cursor():
            values, _current = input_device_choices(pick.index)
        selected = listed_microphone(pick, values)
        # The enumeration just refreshed the names the entry's own line reads.
        self._sync_mic_title()
        for label in values:
            # "&&": a device named "Line In & Mic" would otherwise lose its "&"
            # to Qt as a mnemonic marker.
            action = menu.addAction(label.replace("&", "&&"))
            index = input_device_from_label(label)
            if index is None and label != SYSTEM_DEFAULT_DEVICE:
                action.setEnabled(False)  # the "could not read the list" entry
                continue
            action.setCheckable(True)
            action.setChecked(label == selected)
            if self._mic_group is not None:
                self._mic_group.addAction(action)
            # App validates and saves, as for every other entry of this menu.
            action.triggered.connect(
                lambda _checked=False, chosen=index: self._post_from_menu(
                    "set_input_device", chosen
                )
            )
        if selected is None:
            # Picked, not listed: the tick stays on it, and there is nothing
            # to choose — picking it is what is still in force.
            absent = menu.addAction(absent_microphone_label(pick).replace("&", "&&"))
            absent.setCheckable(True)
            absent.setChecked(True)
            absent.setEnabled(False)

    def _parakeet_language(self) -> str | None:
        """The one language the running Parakeet model knows — None for the
        multilingual one, which detects the language itself."""
        from .parakeet_models import parakeet_model

        return parakeet_model(running_config(self.app)["parakeet_model"]).language

    def _sync_language_title(self) -> None:
        """Name the language in use on the "Dictation language" entry itself.

        Runs every time the tray menu opens. Dictating in the wrong language
        returns garbage, and until now the only way to check which one was
        live was to open the submenu and find the tick among thirty-five
        entries. `language_label` for the spelling the submenu and the Engine
        page use; for Parakeet, which ignores the setting, the Home page's
        "Auto-detect" (or the one language a single-language Parakeet model
        knows) rather than a language that does not apply. A config
        that cannot be read leaves the bare title — naming a language the app
        may not be using would be worse than naming none.
        """
        menu = self._language_menu
        if menu is None:
            return
        try:
            if running_config(self.app)["backend"] == "parakeet":
                current = language_label(self._parakeet_language() or "auto")
            else:
                current = language_label(str(self.app.cfg["language"]))
        except Exception:
            log.debug("could not read the dictation language for the tray menu", exc_info=True)
            menu.setTitle(menu_text("language", _LANGUAGE_TITLE))
            return
        # A hand-edited, unlisted code comes back verbatim from language_label:
        # menu_text doubles its "&" as it does a device name's below.
        menu.setTitle(menu_text("language", f"{_LANGUAGE_TITLE}: {current}"))

    def _sync_mic_title(self) -> None:
        """Name the input device in use on the "Microphone" entry itself.

        Runs every time the tray menu opens, so a device picked on the Audio
        page or in the setup wizard shows up just as readily as one picked
        here. Never enumerates: `microphone_in_use` answers from the config
        and the names the last enumeration left behind, because a PortAudio
        query on the Qt main thread can hang the opening menu. The system
        default needs no lookup and is always named; a stored microphone no
        enumeration has listed yet — or a config that cannot be read — leaves
        the bare title, since naming a microphone the next take may not use
        would be worse than naming none.
        """
        menu = self._mic_menu
        if menu is None:
            return
        try:
            name = microphone_in_use(self.app.cfg)
        except Exception:
            log.debug("could not read the input device for the tray menu", exc_info=True)
            name = None
        if not name:
            menu.setTitle(menu_text("microphone", _MIC_TITLE))
            return
        menu.setTitle(menu_text("microphone", f"{_MIC_TITLE}: {name}"))

    def _open_project_page(self) -> None:
        # The settings footer reports a failed browser launch — the tray entry
        # must not stay a silent no-op either (no handler registered, or
        # BROWSER pointing nowhere).
        if not webbrowser.open(REPO_URL):
            self.app.notify(f"Could not open the browser — visit {REPO_URL}", force=True)

    def _retry_show(self) -> None:
        """Re-add the icon once the notification area exists.

        At logon the app (started by the OS autostart) can beat the shell to
        it: the icon is dropped, `show()` above was a no-op and the app runs
        with no visible sign at all — the classic "it's not there after a
        reboot". Qt reports isVisible() == True either way, so the tray
        availability is what we poll, and hide()/show() forces a fresh
        registration instead of a no-op.
        """
        self._retries += 1
        if QSystemTrayIcon.isSystemTrayAvailable():
            self._stop_retry()
            try:
                self._icon.hide()
                self._icon.show()
                self.set_state(self.app.state)
                # Inside the try: logged after a *successful* re-add only — a
                # success line next to the failure above would mislead exactly
                # the "icon isn't there after reboot" diagnosis.
                log.info("system tray became available — icon re-added")
            except Exception:
                log.debug("re-adding the tray icon failed", exc_info=True)
            return
        if self._retries >= _RETRY_LIMIT:
            self._stop_retry()
            log.warning("still no system tray — falling back to a window")
            try:
                if not self.app.cfg["overlay"]["enabled"]:
                    # Without tray icon and without the floating icon there is
                    # nothing left to see: open the main window so the app is
                    # reachable at all.
                    self.app.post("settings")
            except Exception:
                log.debug("tray fallback failed", exc_info=True)

    def _stop_retry(self) -> None:
        if self._retry_timer is not None:
            self._retry_timer.stop()
            self._retry_timer = None

    def _on_activated(self, reason) -> None:
        """Left-click or double-click the icon: open the main window.

        Both reasons, not one of them — Windows delivers a double-click as
        Trigger followed by DoubleClick, and someone who "clicks the icon"
        means the same thing either way. `_open_settings` raises an already
        open window instead of building a second one, so the duplicate event
        costs nothing.

        This used to toggle a recording. Starting one is what the hotkey is
        for: it fires from whatever field the text should land in, whereas
        reaching for the tray has already moved the focus away from it. A stray
        click that silently starts a take is the worse of the two failure
        modes, so the click opens the window and the menu's "Start recording"
        stays the explicit route.

        The floating icon (`overlay.py`) deliberately keeps the toggle on its
        left click, and that is not an inconsistency to iron out: it is built
        not to accept focus, so clicking it leaves the caret in the field the
        transcript is meant for. The tray icon has no such guarantee — the
        shell's notification area takes the activation.
        """
        if reason in (
            QSystemTrayIcon.ActivationReason.Trigger,
            QSystemTrayIcon.ActivationReason.DoubleClick,
        ):
            self.app.post("settings")

    def set_available_update(self, tag: str | None) -> None:
        """Show or clear an available-update badge on the Updates menu entry."""
        clean = str(tag).strip() if tag else ""
        self._available_update = clean or None
        if self._act_updates is not None:
            _apply_updates_entry(self._act_updates, self._available_update)

    def refresh_theme(self) -> None:
        """Re-apply the tray icon for the active OS light/dark theme."""
        if self._icon is None:
            return
        state = getattr(self.app, "state", "idle")
        self._icon.setIcon(_state_icon(state, self._source()))

    def _sync_menu_state(self, state: str | None = None) -> None:
        """Keep the entries in step with the app — the ones the floating icon's
        menu has too through `sync_shared_entries`."""
        opening = state is None
        if opening:
            state = getattr(self.app, "state", "idle")
        sync_shared_entries(self, state, opening=opening)
        if self._act_assistant is not None:
            # Re-read on every opening: the Assistant page writes the same key.
            # Read the way the worker reads it, so a hand-edited "false"
            # never shows a tick.
            try:
                assistant_on = assistant_profile(self.app.cfg["assistant"], SOURCE_MIC)["enabled"]
            except Exception:
                assistant_on = False
            self._act_assistant.setChecked(assistant_on)
        overlay_on = bool(self.app.cfg["overlay"]["enabled"])
        if self._act_overlay is not None:
            self._act_overlay.setChecked(overlay_on)
        if self._act_reset is not None:
            self._act_reset.setEnabled(overlay_on)
            self._act_reset.setToolTip(
                _RESET_OVERLAY_TOOLTIP if overlay_on else _RESET_OVERLAY_DISABLED_TOOLTIP
            )

    def set_state(self, state: str) -> None:
        if self._icon is None:
            return
        # Rebuilt on every state change rather than cached, so a hotkey changed
        # in the settings shows up here as soon as apply_settings() calls in.
        paused = self._paused()
        # …and with the source of the running take, so the status names the
        # combination that really stops it (see state_label).
        source = self._source()
        label = state_label(state, self.app.cfg, paused=paused, source=source)
        self._icon.setIcon(_state_icon(state, source))
        # A download outlives the state change that started it (the model is
        # fetched during "processing"), so it keeps the line it is on.
        self._icon.setToolTip(f"{APP_NAME} — {self._progress or label}")
        self._show_status(self._progress or label)
        self._sync_menu_state(state)

    def _show_status(self, text: str) -> None:
        """Put `text` on the menu's status line. No entry, so no access key:
        an "&" in it (a hotkey, a model name) must not become one."""
        self._act_state.setText(text.replace("&", "&&"))

    def _paused(self) -> bool:
        """Whether the app currently has its global hotkey suspended. getattr:
        the self-test's App stub predates the flag and only knows the state."""
        return bool(getattr(self.app, "hotkey_paused", False))

    def _source(self) -> str:
        """Which source the app's running take records from. getattr for the
        same reason as `_paused`: the self-test's App stub predates the second
        source, and a menu label must never be what breaks against it."""
        return getattr(self.app, "recording_source", SOURCE_MIC)

    def set_elapsed(self, seconds) -> None:
        """Put the running take's clock — or, while it is transcribed, how long
        that has taken — into the status line and the tooltip.

        Separate from `set_state` because this runs once a second: set_state
        also rebuilds the tray icon and every menu label, none of which the
        clock changes. Reads the state back from the app so a tick that arrives
        just after a recording ended renders the new state's wording instead of
        a frozen counter.
        """
        if self._icon is None or self._act_state is None:
            return
        label = state_label(
            self.app.state,
            self.app.cfg,
            elapsed=seconds,
            paused=self._paused(),
            source=self._source(),
        )
        self._icon.setToolTip(f"{APP_NAME} — {self._progress or label}")
        self._show_status(self._progress or label)

    def set_progress(self, text: str | None) -> None:
        """Show a running download in the tooltip and the status line, or drop
        it and go back to the state wording (#110).

        The floating icon can be switched off, and the tray is then the only
        place a multi-minute model download is visible at all.

        Only the two lines that change are touched — this fires a couple of
        times a second for minutes, and set_state() re-renders the tray icon
        through Pillow and rebuilds every menu label on each call. The end of
        the download goes through set_state once, to restore all of it.
        """
        self._progress = text or None
        if self._icon is None:
            return
        if self._progress is None:
            self.set_state(self.app.state)
            return
        self._icon.setToolTip(f"{APP_NAME} — {self._progress}")
        if self._act_state is not None:
            self._show_status(self._progress)

    def notify(self, message: str, force: bool = False) -> None:
        """Show a desktop notification. `force` bypasses the user setting (errors)."""
        if self._icon is None:
            return
        if not force and not self.app.cfg["notifications"]:
            return
        try:
            self._icon.showMessage(APP_NAME, message)
            self._last_message = message
        except Exception:
            log.debug("notification failed", exc_info=True)

    def _on_message_clicked(self) -> None:
        """A click on the notification: App opens the place it names, if any."""
        if self._last_message:
            self.app.post("notification_clicked", self._last_message)

    def stop(self) -> None:
        self._stop_retry()
        slot = getattr(self, "_theme_slot", None)
        if slot is not None:
            self._theme_slot = None
            try:
                qapp = QApplication.instance()
                if qapp is not None:
                    qapp.styleHints().colorSchemeChanged.disconnect(slot)
            except Exception:
                log.debug("error disconnecting tray theme watcher", exc_info=True)
        if self._icon is not None:
            try:
                self._icon.hide()
            except Exception:
                log.debug("error hiding tray icon", exc_info=True)
