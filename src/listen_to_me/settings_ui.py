"""Main window (PySide6/Qt): a branded sidebar with a Home entry hub and the
settings pages as grouped cards."""

from __future__ import annotations

import logging
import sys
import threading
import time
import webbrowser
from pathlib import Path

from PySide6.QtCore import QEvent, QObject, QPoint, QSize, QStandardPaths, Qt, QTimer, Signal
from PySide6.QtGui import (
    QKeySequence,
    QShortcut,
    QTextCursor,
    QTextDocument,
)
from PySide6.QtWidgets import (
    QAbstractButton,
    QAbstractSpinBox,
    QApplication,
    QButtonGroup,
    QCheckBox,
    QComboBox,
    QDialog,
    QDoubleSpinBox,
    QFileDialog,
    QFormLayout,
    QFrame,
    QGroupBox,
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMenu,
    QPlainTextEdit,
    QProgressBar,
    QPushButton,
    QRadioButton,
    QScrollArea,
    QSlider,
    QSpinBox,
    QStackedWidget,
    QTextBrowser,
    QVBoxLayout,
    QWidget,
)

from . import APP_NAME, RELEASES_URL, REPO_URL, __version__, device_picks, sounds
from .assistant import config_problem as assistant_config_problem
from .assistant import profile as assistant_profile
from .autoconfig import (
    TARGETS,
    Recommendation,
    TargetUnavailable,
    changes,
    normalize_focus,
    normalize_target,
    recommend,
    unavailable_reason,
)
from .autoconfig_hardware import hardware_from_status
from .autoconfig_text import (
    FIELD_LABELS,
    already_set_up_text,
    confirm_message,
    model_downloaded,
    shown_value,
    unavailable_text,
)
from . import cloud_providers, grouped_combo
from .cancel_key import mute_keybind_problem
from .cancel_key_row import CancelKeyRow, InsertLastRow
from .choices import (
    AUTOCONFIG_FOCUSES,
    AUTOCONFIG_TARGETS,
    CLIPBOARD_COPY_MODES,
    COMPUTE_TYPES,
    CUSTOM_MODEL_LABEL,
    DEVICES,
    GERMAN_TURBO_CT2,
    LANGUAGES,
    MODEL_CHOICES,
    MUTE_PRESETS,
    OPENVINO_DEVICES,
    OPENVINO_PRECISIONS,
    PARAKEET_MODELS,
    PARAKEET_QUANTIZATIONS,
    SOURCE_MIC,
    SOURCE_SYSTEM,
    STOP_CUE_TIMES,
    SYSTEM_DEFAULT_DEVICE,
    backend_from_label,
    backend_label,
    choice_label,
    choice_labels,
    choice_value,
    clipboard_copy_from_label,
    clipboard_copy_label,
    clipboard_copy_mode,
    fill_microphone_combo,
    input_device_choices,
    input_device_from_label,
    language_from_label,
    language_label,
    microphone_in_combo,
    model_from_label,
    model_label,
    models_for_backend,
    openvino_alternative,
    openvino_supports_model,
    stop_cue_time,
    testable_microphone,
)
from .collapsible import Collapsible, reveal
from .cloud_connections import CloudConnections
from .cloud_engine_fields import CloudEngineFields
from .cpuinfo import MAX_CPU_THREADS, resolve_cpu_threads
from .config import (
    DEFAULT_ASSISTANT_PROMPT,
    DEFAULT_FILLER_PHRASES,
    DEFAULT_SYSTEM_AUDIO_PROMPT,
    DEFAULTS,
    beep_cue,
    default_model_dir,
    expand_model_dir,
    open_path,
)
from .device_picks import Pick
from .diagnostics import DiagnosticsEngine, model_cache_status
from .duration_spin import DurationSpinBox
from .failed_takes_text import (
    MAX_RETENTION_DAYS,
    MIN_RETENTION_DAYS,
    clamp_retention_days,
)
from .fillers import describe_filler_phrases
from .glyphs import glyph_icon
from .home_page import HomePage
from .history import entry_timestamp, friendly_time, next_midnight
from .hotkey_edit import HotkeyEdit
from .hotkeys import Hotkeys
from .icon_shape_row import IconShapeRow
from .icon_style_row import IconStyleRow
from .icon_text_row import IconTextRow
from .integrations import modifier_hold_target, own_hotkey_fired
from .keymap import readable_keys
from .mic_test_widget import APP_BUSY_TEXT, CANCELLED, MicTestWidget, StatusLabel, app_busy
from .mute_target_row import MuteTargetRow
# The transcript-bubble anchor's vocabulary lives with the placement that
# reads it, so the dropdown can never offer a value overlay.py cannot place
# (#196). Importable up here for the same reason `system_audio` is: overlay.py
# reaches nothing heavy at import time — `audio` keeps numpy behind
# TYPE_CHECKING, and Qt is already loaded by this module.
from .overlay import ANCHOR_ICON, ICON_SIZES, PREVIEW_ANCHORS, icon_size, preview_anchor
from .plain_box import PlainMessageBox as QMessageBox
from .prompt_window import (
    _CHARS_PER_TOKEN_ESTIMATE,
    PROMPT_TOKEN_BUDGET,
    estimate_prompt_tokens,
    prompt_exceeds_window,
)
from .qtutil import (
    busy_cursor,
    cap_page,
    clear_on_escape,
    copy_to_clipboard,
    copy_with_feedback,
    elastic_combo,
    elastic_label,
    fit_page,
    flash_button,
    guard_wheel,
    keep_return_in_field,
    level_form_labels,
    let_shrink,
    match_widths,
    pin_width,
    quiet_button,
    set_status_error,
    set_status_feedback,
    tab_after,
    text_rows_height,
)
# Qt-free and PortAudio-free at import time (`audio` is imported inside their
# bodies), so both may live up here — the enumeration itself still happens on
# the first visit to the Audio page, see _load_system_devices.
from .screen_fit import fit_height
from .system_audio import (
    device_label,
    loopback_candidates,
    output_list_phrase,
    outputs_without_loopback,
    system_audio_help,
)
from .engine_fallback import FallbackConfig, describe_transcriber, running_config
from .engine_fallback_card import EngineFallbackCard
from .timing import Laps
from .update_switches import AutoUpdateSwitches
from .widgets import HotkeyCaptureDialog, InfoButton, make_label_with_info, with_beta_badge

log = logging.getLogger(__name__)

# Sidebar glyph per page title (glyphs.py).
_NAV_GLYPHS = {
    "Home": "home",
    "General": "sliders",
    "Engine": "wave",
    "Audio": "mic",
    "Overlay": "layers",
    "Integrations": "link",
    "Assistant": "spark",
    "History": "clock",
    "Updates": "download",
    "Help": "help",
}

# The two states of a collapsed History row's toggle. Constants because the
# button's own label is what tells `_toggle_history_row` which way to go —
# comparing against a literal typed twice is how those two drift apart.
_HISTORY_MORE_LABEL = "Show more"
_HISTORY_LESS_LABEL = "Show less"


class _UpdateSignals(QObject):
    """Marshals results from updater worker threads back to the Qt main thread."""

    # list[updater.Release], every one fetched, newest first; and whether that
    # is the whole history (see updater.fetch_release_history)
    checked = Signal(list, bool)
    check_failed = Signal(str)
    progress = Signal(int, int)  # bytes done, total (0 = unknown)
    verifying = Signal()
    downloaded = Signal(str)  # path to the downloaded exe
    download_failed = Signal(str)
    download_cancelled = Signal()


class _AssistantSignals(QObject):
    """Marshals the assistant connection test's outcome from its worker thread
    back to the Qt main thread.

    The leading int is the test generation the worker was started with, the
    same guard `_DiagSignals` uses: a worker detached by Cancel (or superseded
    by a newer run) no longer matches and its handler drops the payload, so a
    late answer can't overwrite the status line the user is now reading.
    """

    tested = Signal(int, str)  # generation, what the endpoint returned
    test_failed = Signal(int, str)  # generation, described error


class _DiagSignals(QObject):
    """Marshals diagnostics results (model download, transcription test,
    hotkey test, hardware probe) from worker threads back to the Qt main
    thread; the microphone test brings its own (mic_test_widget). The leading
    int is the diagnostic generation the worker was started with — a handler
    ignores the payload when it no longer matches, so a worker detached by
    Cancel (or superseded by a newer run) can't touch the UI."""

    model_status = Signal(int, str)
    model_progress = Signal(int, int, int)  # generation, bytes done, bytes total
    model_done = Signal(int, str)
    model_failed = Signal(int, str)
    tx_status = Signal(int, str)
    tx_level = Signal(int, float)
    tx_done = Signal(int, str)  # recognized text ("" = nothing understood)
    tx_failed = Signal(int, str)
    hotkey_detected = Signal()
    hw_done = Signal(int, object)  # diagnostics.hardware_status() dict


# How long the hotkey test waits for the combination before giving up.
_HOTKEY_TEST_TIMEOUT_MS = 10_000
# How long the tested combination stays off the window's controls once the test
# is over: the listener may report it before Qt delivers its keys.
_HOTKEY_TEST_LINGER_MS = 1000

# Status line under the Engine page's model/transcription test buttons while
# nothing runs — restored whenever a "please wait" note is cleared.
_DIAG_STATUS_IDLE = "Uses the values currently entered — no Save needed."
# Settings → Engine → Detected hardware: how to get what the line says is missing.
_CUDA_SETUP_TIP = (
    "An NVIDIA graphics card needs its driver and CUDA 12 (cuBLAS) — Help says how to set it up."
)
_OPENVINO_SETUP_TIP = (
    "From source: pip install openvino-genai. The portable Windows build includes it."
)
_DIAG_CANCEL_TIP = "Stop the running model download / transcription test."
_A_CANCEL_TIP = (
    "Stop waiting for the endpoint's answer and hand the button back. "
    "The request itself cannot be recalled once sent — it is left to "
    "run out on its own and its answer is discarded."
)
# Shown on the page that is NOT running the diagnostic: its test buttons are
# disabled meanwhile, and a greyed-out button with no reason reads as broken.
_DIAG_BUSY_NOTE = "Another test is still running — it has to finish first."
# How long the diagnostic start buttons stay disabled after a Cancel, so a
# restart can't race the worker that was just detached (see _cancel_diagnostic).
_DIAG_COOLDOWN_MS = 400

# Updates page: the check button's idle and running labels. Equal character
# counts prove nothing in a proportional font ("Checking…" is 3 px wider), so
# the button is pinned to the wider of the two — see _pin_width.
_CHECK_LABEL = "Check now"
_CHECKING_LABEL = "Checking…"
# Why the install button is greyed out. A disabled control with no explanation
# reads as broken — the same reason the export and test buttons carry one.
_INSTALL_DISABLED_TIP = "Pick a release from the list above first — run “Check now” if it is empty."
# The release history also lists the running build and older ones, for their
# changelogs only: nothing but a newer release is ever installed.
_INSTALL_RUNNING_TIP = "This is the version you are running."
_INSTALL_OLDER_TIP = (
    "This release is older than the one you are running — downgrades are not offered."
)
# While a check or a download runs. The list stays usable during a download (to
# read changelogs), but the download already running is the one that installs.
_INSTALL_CHECKING_TIP = "Checking for updates — pick a release once the list is in."
_INSTALL_BUSY_TIP = "A download is running — cancel it to pick a different release."
# Appended to the running build's row in the release history.
_RELEASE_INSTALLED_MARK = "   (installed)"

# Footer: shown while the window holds something neither Apply nor Save wrote.
_UNSAVED_NOTE = "Unsaved changes"

# History page: the folder the last successful "Export…" wrote to, for the rest
# of this run — the next export's save dialog opens there (history.
# export_start_path). Module level, not on the window: the settings window is
# rebuilt on every open (App._open_settings), and the folder walked to on one
# visit should still be where the next one starts. Not persisted: a new config
# key for a dialog's starting folder is more than this is worth.
_last_export_dir: str | None = None
# The same for "Transcribe a file…": where recordings lie is another folder.
_last_audio_dir: str | None = None

# Assistant page: the connection-test button's idle and running labels. Pinned
# to the wider of the two for the same reason as the update check button.
_A_TEST_LABEL = "Test connection"
_A_TESTING_LABEL = "Testing…"
# The API key's reveal toggle, both labels — the button is pinned to the
# wider one so it does not move under the cursor when it flips.
_A_KEY_SHOW_LABEL = "Show"
_A_KEY_HIDE_LABEL = "Hide"
# One constant because the flash restores this label after "Reset ✓" — spelled
# out in two places, the two would drift apart. Carries the "…" for the same
# reason the other destructive buttons do: it asks first, whenever the prompt
# is not already the default one. Shared by both assistant profiles.
_A_PROMPT_RESET_LABEL = "Reset to default…"
# Engine page: the filler phrase list's reset button. Same contract as the
# prompt reset above — the "…" promises the question an edited list gets.
_FILLER_RESET_LABEL = "Reset to defaults…"
# What the test sends. Deliberately shaped like raw dictation (no punctuation,
# a filler word), so the reply shows not just that the endpoint answers but
# whether the prompt and model actually clean text up.
_A_TEST_SAMPLE = "so um this is a test of the assistant does it work"
# How much of the reply the status line shows. Long enough to recognize the
# sample sentence coming back, short enough not to reflow the page.
_A_TEST_PREVIEW_CHARS = 160


# Audio page: the system-audio device entry that means "auto-pick the best
# loopback candidate" (config `system_audio.device` = null). Deliberately
# without a ":" so input_device_from_label parses it back to None, exactly as
# it does for SYSTEM_DEFAULT_DEVICE — but named differently, because auto here
# never falls back to the system default input (that is a microphone; see
# system_audio.resolve_loopback_device). "or nothing" is the half a bare
# "Automatic" hid — auto-pick refuses the take when the loopback group is
# empty, which is the state the reporter of #195 was in — and it is kept that
# short on purpose: measured against the closed combo at the default window
# width (393 px), a fuller wording elides exactly where the news is. The
# sentence in full is in the tooltip and, when it applies, in the card's hint.
_SYSTEM_AUDIO_AUTO = "Automatic — the best loopback device, or nothing"

# The group headings of the system-audio dropdown (#195). A flat list under a
# card headed "System audio" is what the maintainer opened looking for their
# outputs and found their microphones in; these say which half of the list is
# which. Inserted as non-selectable, disabled rows (see `grouped_combo.add_unselectable`)
# and deliberately free of any ":" — so even a Qt path that somehow made one
# current has input_device_from_label parse it back to None rather than into a
# device index.
_SYS_GROUP_LOOPBACK = "Loopback devices — these record what the computer plays"
_SYS_GROUP_OTHER = "Other input devices — microphones, not what the computer plays"
_SYS_GROUP_ABSENT = "Selected earlier — not available right now"
# The heading over a pick whose index is listed, but as a device that does not
# say loopback — known by the index alone, or one of several of the same name:
# it may be a microphone, so it takes a pick of its own to record from it.
_SYS_GROUP_UNCONFIRMED = "Selected earlier — not used until you pick it again above"
# Shown under the first heading when the scan found nothing: the honest answer
# to "where are my outputs?", in the list itself. Without it the group would
# be empty and the microphones below it would read as the answer.
_SYS_NO_LOOPBACK_ROW = "None found — nothing here can record the computer's output"
# What the feature does: the (i) beside its hotkey. The line under the card is
# left to what is wrong on this machine (_refresh_system_audio_hint).
_SYSTEM_AUDIO_NOTE = (
    "Records what the computer plays — a call, a meeting, a video — through a loopback "
    "input device instead of the microphone, transcribes it and inserts the text at the "
    "cursor. An empty hotkey switches this source off — you can still start a "
    "system-audio recording from the tray menu."
)
# Without a loopback device: with the hotkey set as a warning, else as a hint.
_SYS_REFUSED = "No loopback device found — a recording would be refused."

# The config sections _collect returns as nested dicts. Named once so the flat
# copy loop in _apply_values and the merge below can never disagree about which
# key is a section — a new section added to one and not the other would be
# written flat and then overwritten by the merge.
_NESTED_SECTIONS = (
    "overlay", "system_audio", "assistant", "integrations", "vram_fallback", "cloud",
)

# The choice lists (models, languages, backends, …) live in choices.py, shared
# with the first-run onboarding wizard.

# The destructive button on the General page — spelled out, and with the "…"
# that promises a confirmation step before anything happens. The same rule
# names every other button here that asks first (Clear history…, Delete…,
# Remove…, Install selected…); a bare label means the click acts at once.
_FACTORY_RESET_LABEL = "Reset to factory settings…"

# Every preset label the model dropdown can hold. The list is re-filtered per
# backend, so "is this row the custom-model entry?" can no longer be answered
# by its index (see SettingsWindow._is_custom_entry).
_PRESET_LABELS = frozenset(model_label(model) for model, _ in MODEL_CHOICES)

# Cap how many transcript rows the History page renders at once. The store keeps
# up to `history_max`; rendering every one as widgets would be slow for large
# histories, so only the most recent are shown (with a note about the rest).
_HISTORY_RENDER_LIMIT = 300

# A failed row's Retry button, and what it reads while that take is being
# transcribed again (#363) — both labels are compared in the self-test.
_RETRY_LABEL = "Retry"
_RETRYING_LABEL = "Retrying…"
# The same button on a row whose recording has a transcript (#506): it is no
# failure being retried, but a second transcription that replaces the first.
_RETRANSCRIBE_LABEL = "Transcribe again"
_RETRANSCRIBING_LABEL = "Transcribing…"
_RETRY_LABELS = (_RETRY_LABEL, _RETRYING_LABEL)
_RETRANSCRIBE_LABELS = (_RETRANSCRIBE_LABEL, _RETRANSCRIBING_LABEL)
# A kept recording's Play button, and what it reads while that one plays.
_PLAY_LABEL = "Play"
_STOP_PLAY_LABEL = "Stop"
# The largest number a Qt spin box can be handed, whatever its range.
_SPIN_LIMIT = 2**31 - 1


def _days_suffix(days: int) -> str:
    """A day-count spin box's suffix: " day" for one, " days" otherwise."""
    return " day" if days == 1 else " days"


class _HistoryList(QWidget):
    """What the History page scrolls: the rows, one below the other."""

    def sizeHint(self) -> QSize:  # noqa: N802 (Qt naming)
        """Without the height at that width, which nothing here uses. Qt would
        lay every transcript out again to tell it, whenever a new row changes
        the width: 300 of them hold the app up for half a second (#543)."""
        return self.layout().sizeHint()


class _HistoryRow(QFrame):
    """One entry of the History list: when it was recorded and the actions on
    the first line (`header`), the text below it (`lines`)."""

    def __init__(self, entry: dict):
        super().__init__()
        self.setProperty("card", "row")
        self.lines = QVBoxLayout(self)
        self.lines.setContentsMargins(12, 6, 6, 8)
        self.lines.setSpacing(2)
        self.header = QHBoxLayout()
        self.header.setSpacing(2)
        self.lines.addLayout(self.header)
        self._when = entry.get("time")
        # Neither helper raises: a corrupt timestamp in history.json costs the
        # stamp, never the page.
        self.stamp = entry_timestamp(entry)
        self._stamp_label = QLabel()
        self._stamp_label.setProperty("role", "hint")
        self._stamp_label.setToolTip(self.stamp)
        self.show_day()
        self.header.addWidget(self._stamp_label)

    def show_day(self) -> None:
        """Say anew whether this was today."""
        self._stamp_label.setText(friendly_time(self._when))


def _history_key(entry: dict) -> str:
    """What names a History row across re-renders: its kept recording's id —
    the same before and after a retry gives the recording a transcript —
    else the transcript's time and text."""
    take = entry if entry.get("recording_only") else entry.get("recording")
    if isinstance(take, dict) and take.get("id"):
        return f"take:{take['id']}"
    return f"text:{entry.get('time')}\n{entry.get('text')}"


def _tab_controls(row: QWidget) -> list[QWidget]:
    """A History row's controls that Tab reaches, top to bottom."""
    tab = Qt.FocusPolicy.TabFocus
    return [w for w in row.findChildren(QWidget) if w.focusPolicy() & tab]


class SettingsWindow(QDialog):
    def __init__(self, app):
        super().__init__(None)
        self.app = app
        self.cfg = app.cfg
        # No " — Settings" suffix: with the Home hub this is the app's main
        # window, not just a preferences dialog.
        self.setWindowTitle(APP_NAME)
        # …and a main window must be minimizable/maximizable. A QDialog gets
        # only a close button by default, so the app's primary window couldn't
        # be sent to the taskbar or enlarged (its pages scroll, so extra height
        # is genuinely useful).
        self.setWindowFlag(Qt.WindowType.WindowMinimizeButtonHint, True)
        self.setWindowFlag(Qt.WindowType.WindowMaximizeButtonHint, True)
        self.resize(980, 720)
        self.setMinimumSize(840, 600)
        # Both are desktop-monitor sizes; showEvent brings them down to what
        # the screen actually offers (screen_fit.fit_height).
        self._screen_clamped = False
        # …unless this window was open before in this session: then it comes
        # back where the user left it — the size they dragged it to, the spot
        # they moved it to, maximized if it was. Every close destroys the
        # window (App._open_settings builds a new one), so without this each
        # open snapped back to 980×720 in the middle of the screen. Qt moves a
        # restored geometry back onto a screen that still exists, so a monitor
        # unplugged in between cannot strand the window; and a size the user
        # chose is theirs, so the first-show clamp is skipped for it. Session
        # only on purpose (see done()).
        remembered = getattr(app, "settings_geometry", None)
        if remembered is not None:
            self.setMinimumHeight(0)  # on a low screen it was left below the 600
            try:
                self._screen_clamped = bool(self.restoreGeometry(remembered))
            except Exception:
                log.debug("could not restore the settings window geometry", exc_info=True)
            self.setMinimumHeight(min(600, self.height()))
        # Whether input_combo holds the enumerated devices or only the
        # placeholder (see _load_devices / _selected_input_device).
        self._devices_loaded = False
        # The same pair for the system-audio dropdown. Its own flag, not the
        # one above: the two Refresh buttons re-scan one list each, and a flag
        # set by the other one would let _selected_system_pick answer from a
        # combo that still holds nothing but the "Automatic" placeholder — and
        # Save would then drop the configured loopback device.
        self._sys_devices_loaded = False
        # How many loopback candidates the last scan found (None = not scanned
        # yet). Drives the System audio hint, which is the only place a machine
        # with no loopback device at all learns why the feature cannot work.
        self._sys_candidates: int | None = None
        self._sys_groups_text = ""  # that dropdown's two groups, for a screen reader
        # The dropdown row of a stored device that is not to be used (-1 = none) —
        # the one selectable device row no take would record from.
        self._sys_absent_row = -1
        # The names of the output devices that scan found no loopback device
        # for — what the hint spells out, because those outputs are what the
        # user opened this card to pick (#195). Empty until the Audio page is
        # first visited: enumerating them goes through PortAudio too.
        self._sys_missing_outputs: list[str] = []

        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)

        body = QHBoxLayout()
        body.setContentsMargins(0, 0, 0, 0)
        body.setSpacing(0)
        outer.addLayout(body, 1)

        # Leading "search" QActions on search/find QLineEdits so theme switches
        # can recolor them alongside the sidebar/footer glyphs.
        self._search_actions: list = []

        body.addWidget(self._build_sidebar())

        self.stack = QStackedWidget()
        # Keep the detail pane comfortably wide so fields aren't cramped and the
        # user doesn't have to drag the window wider.
        self.stack.setMinimumWidth(600)
        body.addWidget(self.stack, 1)

        # Updater state, wired before the Updates page is built below.
        self._usig = _UpdateSignals()
        self._usig.checked.connect(self._on_update_check_done)
        self._usig.check_failed.connect(self._on_update_check_failed)
        self._usig.progress.connect(self._on_update_progress)
        self._usig.verifying.connect(self._on_update_verifying)
        self._usig.downloaded.connect(self._on_update_downloaded)
        self._usig.download_failed.connect(self._on_update_download_failed)
        self._usig.download_cancelled.connect(self._on_update_download_cancelled)
        # The release history: every release the last check fetched (newest
        # first), how many of them are newer than this build — always the
        # leading ones — the running build's row (None: a dev build, or not in
        # the list), how many rows the list shows (see _list_releases) and
        # whether the fetch reached the oldest release.
        self._releases: list = []
        self._releases_complete = True
        self._releases_newer_count = 0
        self._release_installed_row: int | None = None
        self._releases_listed = 0
        self._prev_releases_snapshot: tuple | None = None
        self._update_busy = False
        self._update_downloading = False
        self._updates_auto_checked = False
        self._recording_update_check = False
        self._update_download_label = ""  # version named in the progress lines

        # Assistant connection test, wired before the Assistant page is built
        # below. Kept out of the diagnostics machinery on purpose: it borrows
        # neither the microphone nor the model, so it needs no cancel event and
        # no hotkey pause. It does carry a generation, because Cancel here can
        # only detach the waiting worker, never interrupt the HTTP request it
        # is blocked in — see _cancel_assistant_test.
        self._asig = _AssistantSignals()
        self._asig.tested.connect(self._on_assistant_tested)
        self._asig.test_failed.connect(self._on_assistant_test_failed)
        self._assistant_busy = False
        self._assistant_gen = 0
        # Which profile the running (or last) test belongs to, so the two
        # result slots can name it. Seeded with the combo's first entry, which
        # is also its default selection.
        self._assistant_test_name = "Microphone dictation"

        # Diagnostics state (Download model / Test transcription on the Engine
        # page, Test microphone on the Audio page, Test hotkey on General),
        # wired before the pages are built below.
        self._diag = DiagnosticsEngine()
        self._dsig = _DiagSignals()
        self._dsig.model_status.connect(self._on_diag_status)
        self._dsig.model_progress.connect(self._on_model_progress)
        self._dsig.model_done.connect(self._on_model_done)
        self._dsig.model_failed.connect(self._on_model_failed)
        self._dsig.tx_status.connect(self._on_diag_status)
        self._dsig.tx_level.connect(self._on_tx_level)
        self._dsig.tx_done.connect(self._on_tx_done)
        self._dsig.tx_failed.connect(self._on_tx_failed)
        self._dsig.hotkey_detected.connect(self._on_hotkey_detected)
        self._dsig.hw_done.connect(self._on_hw_done)
        self._diag_busy = False
        # Set by _offer_model_download; read by _save, which must not close
        # the window on a download it just started.
        self._offered_download = False
        self._diag_kind: str | None = None  # "model" | "tx" | "mic" while busy
        # Bumped when a diagnostic starts AND when one is cancelled, so signals
        # from a detached worker are recognized as stale and ignored.
        self._diag_gen = 0
        self._diag_cancel_event: threading.Event | None = None
        self._hotkey_paused = False  # app listener paused for a mic-owning test
        self._capturing = False  # the modal hotkey picker owns the listener
        # Hardware/model status probe (Engine page status card).
        self._hw_gen = 0
        self._hw_busy = False
        # (pressed button, where Qt moved the focus) while a probe disables it.
        self._hw_refocus: tuple[QWidget, QWidget | None] | None = None
        self._status_probed = False  # first probe runs when the page is opened
        # The last probe result of this window (None before the first), which
        # "Auto-configure for this PC" reuses — the hardware does not change
        # while the window is open — and whether that button waits for the
        # probe running now (see _auto_configure).
        self._hw_last: dict | None = None
        self._autoconfig_pending = False
        # The preset the OpenVINO model filter swapped out (see
        # _reload_model_combo), so leaving that backend puts it back.
        self._model_swapped_from: str | None = None
        self._update_cancel_event: threading.Event | None = None
        # A finished manual download, waiting for the take or test that still
        # runs (see _install_ready_update). A timer rather than App's state
        # changes: the tests of this window are no App state.
        self._ready_update: Path | None = None
        self._update_wait_timer = QTimer(self)
        self._update_wait_timer.setInterval(250)
        self._update_wait_timer.timeout.connect(self._install_ready_update)
        # Model named when a download started — the label its progress reports
        # carry, so a combo changed mid-download doesn't relabel them.
        self._model_download_label = ""
        # The values the last model download / transcription test ran with:
        # the diagnostics engine loads its own transcriber from them, and the
        # "Running on" line needs the same values to tell "auto" apart from an
        # explicit choice (see _refresh_runtime_status).
        self._diag_last_snapshot: dict | None = None
        self._hotkey_test: Hotkeys | None = None
        # The combination it listens for, which need not be saved: App keeps
        # its keys away from the controls here (hotkey_guard.HotkeyGuard).
        self.tested_hotkey = ""
        # Bumped on every test start so a stale timeout timer from an earlier
        # (already finished) test can't cancel a later one.
        self._hotkey_test_gen = 0
        # (button, where Qt moved the focus) while a test runs — see _test_hotkey.
        self._hotkey_test_refocus: tuple[QWidget, QWidget | None] | None = None

        # Set by force_close(): skip the unsaved-changes prompt when the app
        # itself closes the window (shutdown, updater restart).
        self._force_close = False

        # Debounces the History page's search field (see
        # _on_history_filter_changed). Created before the pages are built, so
        # the field's textChanged handler can never reach a missing timer.
        self._history_filter_timer = QTimer(self)
        self._history_filter_timer.setSingleShot(True)
        self._history_filter_timer.setInterval(200)
        self._history_filter_timer.timeout.connect(self._refresh_history)
        # The same for the footer's "Unsaved changes" (see _watch_edits).
        self._unsaved_timer = QTimer(self)
        self._unsaved_timer.setSingleShot(True)
        self._unsaved_timer.setInterval(200)
        self._unsaved_timer.timeout.connect(self._refresh_unsaved_note)
        # A row's "Today" is only true until midnight, see _update_history_days.
        # Very coarse is within a second; the default type may be 5 % off.
        self._history_midnight_timer = QTimer(self)
        self._history_midnight_timer.setSingleShot(True)
        self._history_midnight_timer.setTimerType(Qt.TimerType.VeryCoarseTimer)
        self._history_midnight_timer.timeout.connect(self._update_history_days)

        # The sidebar groups the pages into sections: the Home hub (no header),
        # the settings proper, and the "around the app" pages
        # (History/Updates/Help). Section headers are non-selectable rows, so a
        # sidebar row is NOT a stack index — every nav item carries its stack
        # index in UserRole instead.
        from .theme import ACCENT, tokens

        colors = tokens()
        self._page_index: dict[str, int] = {}  # page title -> stack index
        self._nav_row: dict[str, int] = {}  # page title -> sidebar row
        sections = [
            ("", [
                ("Home", self._build_home),
            ]),
            ("Settings", [
                ("General", self._build_general),
                ("Engine", self._build_engine),
                ("Audio", self._build_audio),
                ("Overlay", self._build_overlay),
                ("Integrations", self._build_integrations),
                ("Assistant", self._build_assistant),
            ]),
            ("More", [
                ("History", self._build_history),
                ("Updates", self._build_updates),
                ("Help", self._build_help),
            ]),
        ]
        self.nav.setIconSize(QSize(18, 18))
        for section, pages in sections:
            if section:
                header = QListWidgetItem(section.upper())
                header.setFlags(Qt.ItemFlag.NoItemFlags)  # not selectable/enabled
                font = header.font()
                font.setPointSizeF(max(font.pointSizeF() - 1.5, 6.0))
                font.setBold(True)
                header.setFont(font)
                self.nav.addItem(header)
            for title, builder in pages:
                index = self.stack.addWidget(builder(title))
                item = QListWidgetItem(title)
                item.setData(Qt.ItemDataRole.UserRole, index)
                glyph = _NAV_GLYPHS.get(title)
                if glyph:
                    # Selected rows recolour their glyph to the accent (the
                    # tinted row keeps the muted glyph unreadable otherwise) —
                    # to accent_text, the same shade the row's label takes, so
                    # icon and label are not two different indigos side by side.
                    item.setIcon(glyph_icon(glyph, colors["muted"], colors["accent_text"], size=18))
                self.nav.addItem(item)
                self._page_index[title] = index
                self._nav_row[title] = self.nav.count() - 1

        self._home_index = self._page_index["Home"]
        self._history_index = self._page_index["History"]
        self._engine_index = self._page_index["Engine"]
        self._audio_index = self._page_index["Audio"]
        self._updates_index = self._page_index["Updates"]
        self._help_index = self._page_index["Help"]
        self.nav.currentRowChanged.connect(self._on_page_changed)
        self.nav.setCurrentRow(self._nav_row["Home"])
        from .settings_search import SettingsSearch

        self.settings_search = SettingsSearch(
            self.settings_search_edit, self._search_pages, self._go_to_setting
        )
        # The window still opens with the sidebar focused, as it did before the
        # search field above it became the first stop in the focus chain.
        self.nav.setFocus()

        # Re-check the "Selected model" status line when an input it depends on
        # changes — debounced so typing in the model-folder field probes once,
        # not per keystroke. Connected after every page is built.
        self._status_timer = QTimer(self)
        self._status_timer.setSingleShot(True)
        self._status_timer.setInterval(600)
        self._status_timer.timeout.connect(self._maybe_refresh_status)
        # Cool-down after a Cancel (see _cancel_diagnostic). A child QTimer, so
        # it dies with the window instead of firing into a deleted one.
        self._diag_cooldown_timer = QTimer(self)
        self._diag_cooldown_timer.setSingleShot(True)
        self._diag_cooldown_timer.setInterval(_DIAG_COOLDOWN_MS)
        self._diag_cooldown_timer.timeout.connect(self._end_diag_cooldown)
        # (start button, where Qt moved the focus) while a cool-down holds it.
        self._cooldown_refocus: tuple[QWidget, QWidget | None] | None = None
        # currentTextChanged (not currentIndexChanged): the custom-model dialog
        # can rename the selected custom item in place without an index change.
        self.model_combo.currentTextChanged.connect(self._on_status_inputs_changed)
        self.backend_combo.currentIndexChanged.connect(self._on_status_inputs_changed)
        self.ov_precision_combo.currentIndexChanged.connect(self._on_status_inputs_changed)
        self.pk_quant_combo.currentIndexChanged.connect(self._on_status_inputs_changed)
        self.pk_model_combo.currentIndexChanged.connect(self._on_status_inputs_changed)
        self.model_dir_edit.textChanged.connect(self._on_status_inputs_changed)
        # The auto-configure line describes the fields as the button left
        # them ("already set up", "filled in"), so an edit by hand retires it.
        # _apply_recommendation writes its line after its own edits.
        # So does another target: the line answered the one before.
        for combo in (
            self.backend_combo, self.model_combo, self.language_combo,
            self.device_combo, self.compute_combo, self.ov_device_combo,
            self.ov_precision_combo, self.pk_model_combo, self.pk_quant_combo,
            self.autoconfig_target_combo, self.autoconfig_focus_combo,
        ):
            combo.currentIndexChanged.connect(self._clear_autoconfig_status)

        # Footer with the version and the action buttons.
        footer = QHBoxLayout()
        footer.setContentsMargins(14, 10, 14, 12)
        # Every gap below is spelled out: the style's own default is 0 here, and
        # Close, Apply and Save touched.
        footer.setSpacing(0)
        self.version_label = QLabel(f"{APP_NAME} {__version__}")
        self.version_label.setProperty("role", "hint")
        # Selectable (mouse only, so the footer's Tab chain is unchanged): the
        # version is the first thing a bug report asks for, and a plain label
        # left it to be typed off the screen. The label's own context menu
        # then offers Copy / Select All.
        self.version_label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        footer.addWidget(self.version_label)
        # A released version string is a good deal longer than the dev one, and
        # without this the two link buttons sit flush against it.
        footer.addSpacing(8)
        # Next to the version: the link to the GitHub project page — the same
        # target as the tray's "Project page" entry, but reachable from the
        # window the user is already in. A QPushButton, not a QLabel carrying
        # an <a href>: a link label gives no hover, focus or keyboard
        # affordance, and this row shows on every page. Named "GitHub" rather
        # than hiding behind the version, so where it leads needs no hover.
        self.repo_button = QPushButton("GitHub")
        self.repo_button.setProperty("link", True)
        self.repo_button.setIcon(glyph_icon("link", colors["muted"], active_color=ACCENT, size=16))
        self.repo_button.setIconSize(QSize(16, 16))
        self.repo_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.repo_button.setToolTip(f"Open the project page on GitHub — {REPO_URL}")
        self.repo_button.setAccessibleName("Open the project page on GitHub")
        # No mnemonic and no auto-default: Enter belongs to Save, and this is
        # the one footer control that reaches outside the app.
        self.repo_button.setAutoDefault(False)
        self.repo_button.clicked.connect(self._open_repo)
        footer.addWidget(self.repo_button)
        # And next to it the releases page. Same reasoning as the version label
        # standing right here: someone reading which version they run is one
        # question away from "is there a newer one, and what changed?" — the
        # Updates page answers that in-app, this is the way out for when it
        # can't (no self-update on this build, an update that won't download,
        # an older release worth a look).
        self.releases_button = QPushButton("Releases")
        self.releases_button.setProperty("link", True)
        self.releases_button.setIcon(
            glyph_icon("download", colors["muted"], active_color=ACCENT, size=16)
        )
        self.releases_button.setIconSize(QSize(16, 16))
        self.releases_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.releases_button.setToolTip(f"Open the releases page on GitHub — {RELEASES_URL}")
        self.releases_button.setAccessibleName("Open the releases page on GitHub")
        self.releases_button.setAutoDefault(False)
        self.releases_button.clicked.connect(self._open_releases)
        footer.addWidget(self.releases_button)
        footer.addSpacing(10)
        self.footer_status = QLabel("")
        self.footer_status.setProperty("role", "hint")
        elastic_label(self.footer_status, min_chars=12)
        # elastic_label anchors to the top, for form rows; this one is a line
        # among buttons.
        self.footer_status.setAlignment(
            Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter
        )
        footer.addWidget(self.footer_status, 1)
        # "Close", not "Cancel": this is the app's main window, and the app
        # keeps running in the tray afterwards — "Cancel" reads like undoing
        # something. Unsaved edits are still confirmed (see reject()).
        # "&" mnemonics: the footer is the one control row visible on every
        # page, so it's the highest-value place for a keyboard user to jump
        # straight to Close/Apply/Save with Alt+key instead of Tab-cycling
        # through the whole page first. No other label in this window uses a
        # mnemonic, so C/A/S can't collide with one.
        close = QPushButton("&Close")
        close.setToolTip(
            "Close this window — the app keeps running in the tray. "
            "Unsaved changes ask for confirmation first."
        )
        close.setAutoDefault(False)
        close.clicked.connect(self.reject)
        footer.addSpacing(8)
        footer.addWidget(close)
        # Ctrl+S (Cmd+S on macOS) is the key every editor binds to "save", and
        # until now it did nothing here — after changing one value deep in a
        # page, saving meant reaching for the footer. It applies rather than
        # saves: Save also closes the window, and a save keystroke that makes
        # the window vanish is not what that key does anywhere else. Window-
        # wide, so it works from whichever field has the focus; a modal box on
        # top (the unsaved-changes prompt) blocks it like any other input.
        self.apply_shortcut = QShortcut(QKeySequence(QKeySequence.StandardKey.Save), self)
        self.apply_shortcut.activated.connect(self._apply)
        # Ctrl+Tab / Ctrl+Shift+Tab and Ctrl+PgDown / Ctrl+PgUp step through the
        # sidebar's pages, as they step through the tabs of any tabbed dialog —
        # the eight pages were reachable from the keyboard only by tabbing back
        # into the sidebar first. Window-wide like Ctrl+S, so they work from
        # whichever field has the focus.
        self.page_shortcuts = []
        for keys, step in (
            (QKeySequence.StandardKey.NextChild, 1),
            (QKeySequence.StandardKey.PreviousChild, -1),
            ("Ctrl+PgDown", 1),
            ("Ctrl+PgUp", -1),
        ):
            shortcut = QShortcut(QKeySequence(keys), self)
            shortcut.activated.connect(lambda step=step: self._step_page(step))
            self.page_shortcuts.append(shortcut)
        # Named on the sidebar, as Ctrl+S is on Apply: a key nothing on screen
        # mentions is one only readers of the user guide ever find.
        next_keys, prev_keys = (
            shortcut.key().toString(QKeySequence.SequenceFormat.NativeText)
            for shortcut in self.page_shortcuts[:2]
        )
        if next_keys and prev_keys:
            pages_hint = (
                f"Press {next_keys} or {prev_keys} to go to the next or previous "
                "page from any field."
            )
            self.nav.setToolTip(pages_hint)
            self.nav.setAccessibleDescription(pages_hint)
        # Ctrl+F (Cmd+F on macOS) puts the caret in "Find a setting" from any
        # field: the field sits above the sidebar, and from inside a page it
        # was reachable only by mouse or by tabbing back past every control.
        # History and Help keep the key for their own find fields, so
        # `_on_page_changed` switches this one off there — two live shortcuts
        # on one key make Qt fire neither.
        self.find_setting_shortcut = QShortcut(QKeySequence(QKeySequence.StandardKey.Find), self)
        self.find_setting_shortcut.activated.connect(self._focus_settings_search)
        self._sync_find_setting_shortcut()
        find_keys = self.find_setting_shortcut.key().toString(QKeySequence.SequenceFormat.NativeText)
        if find_keys:
            self.settings_search_edit.setToolTip(
                self.settings_search_edit.toolTip()
                + f" Shortcut: {find_keys} (on History and Help it searches that page)."
            )
        apply_keys = self.apply_shortcut.key().toString(QKeySequence.SequenceFormat.NativeText)
        apply_btn = QPushButton("&Apply")
        apply_btn.setToolTip(
            "Save and apply all settings now — the window stays open."
            + (f" Shortcut: {apply_keys}." if apply_keys else "")
        )
        apply_btn.setAutoDefault(False)
        apply_btn.clicked.connect(self._apply)
        footer.addSpacing(8)
        footer.addWidget(apply_btn)
        self.apply_button = apply_btn
        save = QPushButton("&Save")
        save.setProperty("accent", True)
        save.setToolTip("Save all settings, apply them immediately and close — no restart needed.")
        # Make Enter (e.g. from a text field) trigger Save, not the first
        # auto-default button (Cancel), which would silently discard changes.
        save.setDefault(True)
        save.clicked.connect(self._save)
        footer.addSpacing(8)
        footer.addWidget(save)
        outer.addLayout(footer)

        # Fades transient footer notices (e.g. "Settings applied ✓") after 3 s;
        # errors and warnings stay sticky.
        self._footer_status_timer = QTimer(self)
        self._footer_status_timer.setSingleShot(True)
        self._footer_status_timer.setInterval(3000)
        self._footer_status_timer.timeout.connect(self._clear_footer_status)

        # Wheel-scrolling a page must never edit a value it happens to pass
        # over: every combo/spin box only reacts to the wheel once focused.
        # Rows added later (MuteTargetRow) guard their own widgets.
        guard_wheel(
            *self.findChildren(QComboBox),
            *self.findChildren(QAbstractSpinBox),
            *self.findChildren(QSlider),
        )
        # Tab leaves a text box like any other field, instead of getting stuck
        # there typing tab characters into the rules or the prompt.
        for box in self.findChildren(QPlainTextEdit):
            box.setTabChangesFocus(True)

        # A live OS light/dark switch re-applies the palette and the QSS
        # (theme.py), but every pixmap painted in code keeps the colours it was
        # built with — repaint those instead of leaving them wrong until the
        # window is reopened. Qt drops the connection when this window is
        # destroyed, so it can't outlive it.
        try:
            from PySide6.QtWidgets import QApplication

            QApplication.instance().styleHints().colorSchemeChanged.connect(
                self._on_color_scheme_changed
            )
        except Exception:
            log.debug("colorSchemeChanged signal unavailable", exc_info=True)

        # Pre-populate Updates badge / view from startup check cache when present.
        cached_releases = getattr(app, "available_releases", None)
        available_update = getattr(app, "available_update", None)
        checked_at = str(getattr(app, "update_checked_at", "") or "")
        if cached_releases or available_update is not None:
            self.set_available_update(
                available_update,
                releases=list(cached_releases) if cached_releases else None,
                checked_at=checked_at,
            )

        # Baseline for the unsaved-changes guard — taken after every page is
        # built, so "dirty" means the user actually changed something.
        self._saved_snapshot = self._collect()
        self._watch_edits(self.stack)
        level_form_labels(self.stack)

    # ------------------------------------------------------ page helpers

    def _add_search_icon(self, edit: QLineEdit) -> None:
        """Attach a leading search glyph to `edit` and track it for theme updates."""
        from .theme import tokens

        action = edit.addAction(
            glyph_icon("search", tokens()["muted"], size=16),
            QLineEdit.ActionPosition.LeadingPosition,
        )
        self._search_actions.append(action)

    def _refresh_brand_logo(self) -> None:
        """Render the sidebar brand logo with contrast suited to the active theme."""
        from .icons import mic_image
        from .qtutil import pil_to_pixmap
        from .theme import is_dark

        pixmap = pil_to_pixmap(mic_image("app", 64, light_bg=not is_dark()))
        pixmap.setDevicePixelRatio(2)  # 32 logical px, crisp on hidpi
        self._brand_logo.setPixmap(pixmap)

    def _clear_footer_status(self) -> None:
        """Clear transient footer feedback while leaving errors/warnings sticky."""
        if self.footer_status.property("role") not in ("error", "warning"):
            set_status_feedback(self.footer_status, "")
            self._refresh_unsaved_note()

    def _watch_edits(self, root: QWidget) -> None:
        """Have every editor inside `root` re-check the footer's note. By kind,
        not by name: an option added later needs no line here."""
        for kind, signals in (
            (QLineEdit, ("textChanged",)),
            (QPlainTextEdit, ("textChanged",)),
            # Both: the custom model's row is renamed without an index change.
            (QComboBox, ("currentIndexChanged", "currentTextChanged")),
            (QAbstractButton, ("toggled",)),
            (QSpinBox, ("valueChanged",)),
            (QDoubleSpinBox, ("valueChanged",)),
            (QSlider, ("valueChanged",)),
        ):
            for widget in root.findChildren(kind):
                for signal in signals:
                    getattr(widget, signal).connect(self._on_edited)

    def _on_edited(self, *_args) -> None:
        self._unsaved_timer.start()

    def _refresh_unsaved_note(self) -> None:
        """Say in the footer whether something waits for Apply or Save. A
        confirmation or an error on that line has priority — the confirmation's
        own end comes back here."""
        if self.footer_status.text() in ("", _UNSAVED_NOTE):
            set_status_feedback(self.footer_status, _UNSAVED_NOTE if self._is_dirty() else "")

    def set_available_update(
        self,
        release,
        releases: list | None = None,
        checked_at: str = "",
    ) -> None:
        """Update the sidebar Updates badge, Home alert bar, and cached Updates view."""
        row = self._nav_row.get("Updates")
        if row is not None:
            item = self.nav.item(row)
            if item is not None:
                if release is not None:
                    tag = getattr(release, "tag", "") or getattr(release, "title", "") or str(release)
                    item.setText("Updates  •")
                    item.setToolTip(f"Update available: {tag}")
                else:
                    item.setText("Updates")
                    item.setToolTip("")
        home = getattr(self, "home", None) or getattr(self, "home_page", None)
        if home is not None and hasattr(home, "set_available_update"):
            try:
                home.set_available_update(release, checked_at)
            except Exception:
                log.debug("could not update Home page available-update banner", exc_info=True)
        if (
            releases is not None
            and not self._update_busy
            and not self._recording_update_check
        ):
            self._updates_auto_checked = True
            self._apply_release_list(
                list(releases),
                complete=bool(getattr(self.app, "update_history_complete", True)),
                checked_at=checked_at,
                notify_app=False,
            )

    def _build_sidebar(self) -> QWidget:
        """The branded sidebar: app logo + name on top, the nav list below.
        Creates self.nav; the caller fills it with sections and pages."""
        sidebar = QWidget()
        sidebar.setObjectName("sidebar")
        sv = QVBoxLayout(sidebar)
        sv.setContentsMargins(0, 0, 0, 0)
        sv.setSpacing(0)

        brand = QWidget()
        bh = QHBoxLayout(brand)
        bh.setContentsMargins(16, 16, 12, 10)
        bh.setSpacing(10)
        self._brand_logo = QLabel()
        self._refresh_brand_logo()
        bh.addWidget(self._brand_logo)
        names = QVBoxLayout()
        names.setSpacing(0)
        brand_name = QLabel(APP_NAME)
        brand_name.setObjectName("brandName")
        names.addWidget(brand_name)
        brand_tag = QLabel("Voice typing")
        brand_tag.setObjectName("brandTag")
        names.addWidget(brand_tag)
        bh.addLayout(names)
        bh.addStretch(1)
        sv.addWidget(brand)

        # "Find a setting" (settings_search.py), wired once the pages exist.
        search_row = QWidget()
        sr = QHBoxLayout(search_row)
        sr.setContentsMargins(12, 0, 12, 6)
        self.settings_search_edit = QLineEdit()
        self.settings_search_edit.setPlaceholderText("Find a setting…")
        self.settings_search_edit.setClearButtonEnabled(True)
        self.settings_search_edit.setAccessibleName("Find a setting")
        self.settings_search_edit.setToolTip("Type part of an option's name, then pick it or press Enter.")
        self._add_search_icon(self.settings_search_edit)
        sr.addWidget(self.settings_search_edit)
        sv.addWidget(search_row)

        self.nav = QListWidget()
        self.nav.setObjectName("nav")
        self.nav.setAccessibleName("Settings sections")
        sv.addWidget(self.nav, 1)
        return sidebar

    def _build_home(self, title: str) -> QWidget:
        self.home = HomePage(self)
        return self.home

    def sync_language(self) -> None:
        """Re-select the Language combo from the config (called by
        App._set_language on the Qt main thread).

        The tray's "Dictation language" submenu writes the same key this
        window edits. Without this, the combo would still show the language
        the window was opened with and pressing Save would write it back over
        the one just chosen — a setting that quietly reverts is worse than one
        that cannot be changed from two places at all. The saved snapshot
        follows: nobody edited anything here, and closing the window must not
        ask about unsaved changes.
        """
        self._select_combo(self.language_combo, language_label(self.cfg["language"]))
        self._saved_snapshot["language"] = self._selected_language()
        self._on_edited()  # an unsaved pick may equal the config now
        # The Home hub prints the language on a stat card; it is the surface
        # the user is most likely looking at when the tray menu closes.
        self.home.refresh()

    def sync_input_device(self) -> None:
        """Re-select the Input device box from the config (called by
        App._set_input_device on the Qt main thread).

        The tray's "Microphone" submenu writes the key this window edits — the
        same trap `sync_language` closes. Before the Audio page was opened the
        box holds only its placeholder and `_selected_input_device` answers
        from the config, so there is nothing to re-select. The saved snapshot
        follows either way: nobody edited anything here, and closing the
        window must not ask about unsaved changes.
        """
        if self._devices_loaded:
            # Listed anew: it may be chosen from a newer list than this box shows.
            pick = device_picks.stored(self.cfg, SOURCE_MIC)
            fill_microphone_combo(self.input_combo, pick, input_device_choices(pick.index)[0])
        self._saved_snapshot.update(self._microphone_values())
        self._on_edited()
        # The Home hub names the microphone on a stat card.
        self.home.refresh()

    def sync_assistant(self) -> None:
        """Re-tick the microphone profile's switch from the config (called by
        App._toggle_assistant on the Qt main thread) — the trap
        `sync_language` closes, for the tray's "Assistant post-processing".
        The saved snapshot follows, so closing the window asks about nothing.
        """
        on = assistant_profile(self.cfg["assistant"], SOURCE_MIC)["enabled"]
        self.chk_a_enabled.setChecked(on)
        self._saved_snapshot["assistant"]["enabled"] = self.chk_a_enabled.isChecked()
        self._on_edited()
        # The Home hub lists "Assistant: On" among the active features.
        self.home.refresh()

    def sync_overlay(self) -> None:
        """Re-tick "Show floating microphone icon" from the config (called by
        App._sync_overlay_switch on the Qt main thread) — the trap
        `sync_language` closes, for the tray's "Show floating icon" and the
        icon's own "Hide floating icon": this window's Save writes the box as
        it stands, so without this it put back the icon the user had just
        hidden (#489). The saved snapshot follows, so closing the window asks
        about nothing.
        """
        self.chk_o_enabled.setChecked(bool(self.cfg["overlay"]["enabled"]))
        self._saved_snapshot["overlay"]["enabled"] = self.chk_o_enabled.isChecked()
        self._on_edited()
        # "Reset position" follows the applied setting: there is an icon to
        # move back again, or there no longer is one.
        self._refresh_overlay_reset_button()

    def set_app_state(self, state: str) -> None:
        """Mirror the app state into the Home hero (called by App._set_state
        on the Qt main thread)."""
        try:
            self.home.set_state(state)
            # A failed row's Retry is only offered from idle, Play not while
            # recording; this flips the buttons on screen without rebuilding
            # every row on each take.
            self._sync_retry_buttons()
            self._sync_play_buttons()
            if state == "idle":
                # …and it loaded the model if this was the first take, so the
                # Engine page's "Running on" line has an answer now. Cheap
                # (a property read), so only the on-screen case bothers.
                if self.isVisible() and self.stack.currentIndex() == self._engine_index:
                    self._refresh_runtime_status()
                # Home names it as well: a take whose device failed moved the
                # engine to the CPU.
                self.home.refresh_engine()
                # A finished dictation may have added a transcript (and a
                # failed one a row to retry).
                self.history_changed()
        except Exception:
            log.debug("could not update the Home state", exc_info=True)

    def unload_diagnostics_model(self) -> str:
        """App's "Unload model": free the model "Download / load model" or
        "Test transcription" loaded. A running one of those is "busy" without
        touching it — between its load and its decode no lock is held, and an
        unload there would make the test load the model a second time."""
        if self._diag_busy and self._diag_kind in ("model", "tx"):
            return "busy"
        return self._diag.unload()

    def test_copy_on_card(self) -> bool:
        """Whether the model a test loaded takes memory of the graphics card
        the VRAM fallback watches: one on the CPU or an Intel device does not.
        One that is still loading has no runtime yet and may."""
        runtime = self._runtime_of(self._diag)
        if runtime is None:
            return self._diag_busy and self._diag_kind in ("model", "tx")
        return runtime[0].lower() == "cuda"

    def model_unloaded(self) -> None:
        """A model was unloaded: the Engine page's "Running on" line named it."""
        self._refresh_runtime_status()

    def engine_switched(self) -> None:
        """The VRAM fallback swapped the engine (called by
        App._show_running_engine on the Qt main thread): Home, "Running on"
        and the fallback card's status line name the running one."""
        self.home.refresh_engine()
        self._refresh_runtime_status()
        self.fallback_card.refresh_status()

    def history_changed(self) -> None:
        """The stored transcripts or failed takes changed: re-render the
        History page if it is on screen right now, otherwise mark it stale so
        its next visit re-renders instead of showing the old list. Called on
        the Qt main thread (by `set_app_state`, and by App once a take's
        recording is kept, or for a retry it refused before any state change).

        Nobody asked for this re-render, and every take causes two: only the
        rows that changed are built, the others stay as they are — expanded,
        focused, with their selected text — and where they are."""
        if self.isVisible() and self.stack.currentIndex() == self._history_index:
            focused = self.focusWidget()
            key, slot = self._history_focus()
            view = self._history_view()
            self._refresh_history(keep=True)
            self._restore_history_view(*view)
            if self.focusWidget() is not focused:
                self._restore_history_focus(key, slot)
        else:
            self._history_rendered = False

    def set_app_elapsed(self, seconds) -> None:
        """Put the running take's clock into the Home hero (called by
        App._tick_recording_clock on the Qt main thread, once a second).

        Separate from `set_app_state` for the same reason the tray keeps the
        two apart: this fires every second and only one label changes, while a
        state change rebuilds the hero and re-renders the History page.
        """
        try:
            self.home.set_elapsed(seconds)
        except Exception:
            log.debug("could not update the Home recording clock", exc_info=True)

    @staticmethod
    def _page(title: str) -> tuple[QWidget, QVBoxLayout]:
        """A scrollable page without a redundant title heading (the active
        sidebar item already names the page); returns (page, content layout)."""
        page = QWidget()
        wrap = QVBoxLayout(page)
        wrap.setContentsMargins(0, 0, 0, 0)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        # The scroll area takes Tab focus (so the page scrolls by keyboard) and
        # is the first stop after the sidebar; unnamed, a screen reader
        # announces a bare pane there. The page title names it.
        scroll.setAccessibleName(title)
        wrap.addWidget(scroll)

        inner = QWidget()
        layout = QVBoxLayout(inner)
        layout.setContentsMargins(20, 14, 20, 16)
        layout.setSpacing(12)
        scroll.setWidget(inner)
        fit_page(scroll)
        return page, layout

    @staticmethod
    def _still_page() -> tuple[QWidget, QVBoxLayout]:
        """A page that does not scroll as a whole, for one that is mostly a list
        or a document with a scroll bar of its own; as wide as `_page`."""
        page, body = QWidget(), QWidget()
        wrap = QHBoxLayout(page)
        wrap.setContentsMargins(0, 0, 0, 0)
        wrap.addWidget(body)
        cap_page(body)
        layout = QVBoxLayout(body)
        layout.setContentsMargins(20, 14, 20, 16)
        layout.setSpacing(10)
        return page, layout

    @staticmethod
    def _with_info(widget: QWidget, tooltip: str, *, accessible_name: str = "More information") -> QWidget:
        """Place a compact keyboard-focusable InfoButton beside `widget`."""
        row = QWidget()
        hl = QHBoxLayout(row)
        hl.setContentsMargins(0, 0, 0, 0)
        hl.setSpacing(6)
        widget.setParent(row)  # before the button: Tab follows this order
        info = InfoButton(tooltip, accessible_name=accessible_name, parent=row)
        if isinstance(widget, QLabel) and widget.wordWrap():
            info.follow_text(hl, widget)
            return row
        hl.addWidget(widget, 0, Qt.AlignmentFlag.AlignVCenter)
        hl.addWidget(info, 0, Qt.AlignmentFlag.AlignVCenter)
        hl.addStretch(1)
        return row

    @staticmethod
    def _card(title: str) -> tuple[QGroupBox, QFormLayout]:
        box = QGroupBox(title)
        form = QFormLayout(box)
        form.setLabelAlignment(Qt.AlignmentFlag.AlignRight)
        form.setRowWrapPolicy(QFormLayout.RowWrapPolicy.DontWrapRows)
        form.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.ExpandingFieldsGrow)
        form.setHorizontalSpacing(12)
        form.setVerticalSpacing(8)
        return box, form

    @staticmethod
    def _section(title: str) -> tuple[Collapsible, QFormLayout]:
        """A folding section inside a card, its options laid out as the card's."""
        section = Collapsible(title)
        form = QFormLayout(section.content)
        form.setContentsMargins(0, 0, 0, 0)
        form.setLabelAlignment(Qt.AlignmentFlag.AlignRight)
        form.setRowWrapPolicy(QFormLayout.RowWrapPolicy.DontWrapRows)
        form.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.ExpandingFieldsGrow)
        form.setHorizontalSpacing(12)
        form.setVerticalSpacing(8)
        return section, form

    @staticmethod
    def _pin_width(button: QPushButton, *labels: str) -> None:
        """Stop `button` from resizing when its label is swapped at runtime —
        see qtutil.pin_width, which the row actions share."""
        pin_width(button, *labels)

    @staticmethod
    def _hint(text: str, *, elastic: bool = False, selectable: bool = False) -> QLabel:
        """A muted, wrapping note. Pass `elastic=True` for every hint whose
        text is composed at runtime from a path, a URL or an exception — those
        carry unbreakable words that would otherwise widen the whole page.

        Pass `selectable=True` wherever that runtime text can be a failure: an
        error the user cannot select is an error they cannot paste into a
        search or a bug report, which is exactly why `_status_value` and the
        diagnostics status line are selectable.
        """
        label = QLabel(text)
        label.setProperty("role", "hint")
        label.setWordWrap(True)
        if elastic:
            elastic_label(label)
        if selectable:
            label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        return label

    @staticmethod
    def _status_value(text: str) -> QLabel:
        """A wrapping, keyboard- and mouse-selectable value label for the status
        card — device names and error messages can be long, and selectable text
        lets the user copy an error into a search. Always elastic: every value on
        the card comes from a probe and can be a path or a driver error."""
        label = QLabel(text)
        label.setTextFormat(Qt.TextFormat.PlainText)
        label.setTextInteractionFlags(
            Qt.TextInteractionFlag.TextSelectableByMouse
            | Qt.TextInteractionFlag.TextSelectableByKeyboard
        )
        label.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        elastic_label(label)
        return label

    @staticmethod
    def _select_combo(combo: QComboBox, value: str) -> None:
        """Show `value` in a (non-editable) combo even if it isn't a preset, so a
        hand-edited/unlisted config value is preserved instead of resetting to
        item 0 (setCurrentText is a no-op for a missing item on a fixed combo)."""
        if value and combo.findText(value) < 0:
            combo.addItem(value)
        combo.setCurrentText(value)

    def _sync_auto_stop_enabled(self, *_args) -> None:
        """Audio → "Stop after silence" only applies to a toggle hotkey."""
        self.auto_stop_spin.setEnabled(not self.rb_hold.isChecked())

    @staticmethod
    def _to_int(value, default: int) -> int:
        """A stored number for a spin box. The box keeps it to its own range but
        takes no more than 32 bits: one larger number in a hand-edited
        config.json, and the settings window did not open."""
        try:
            return min(max(int(float(value)), -_SPIN_LIMIT), _SPIN_LIMIT)
        except (TypeError, ValueError, OverflowError):
            return default

    @staticmethod
    def _to_float(value, default: float) -> float:
        try:
            return float(value)
        except (TypeError, ValueError, OverflowError):
            return default

    # -------------------------------------------------------------- pages

    def _build_general(self, title: str) -> QWidget:
        page, layout = self._page(title)

        rec, form = self._card("Recording")
        hotkey_row = QWidget()
        hk = QHBoxLayout(hotkey_row)
        hk.setContentsMargins(0, 0, 0, 0)
        self.hotkey_edit = HotkeyEdit(self.cfg["hotkey"])
        self.hotkey_edit.setToolTip(
            "The key combination that starts/stops recording from any application. "
            "Type it like “Ctrl + Alt + Space”, or click “Change…” and press the keys."
        )
        self.hotkey_edit.setAccessibleName("Global hotkey")
        hk.addWidget(self.hotkey_edit, 1)
        pick = QPushButton("Change…")
        pick.setAccessibleName("Change dictation hotkey")
        pick.setToolTip("Records the next key combination you press — no typing needed.")
        pick.clicked.connect(self._pick_hotkey)
        hk.addWidget(pick)
        self.hotkey_test_button = QPushButton("Test hotkey")
        self.hotkey_test_button.setAutoDefault(False)
        self.hotkey_test_button.setToolTip(
            "Listen for the combination on the left for 10 seconds and confirm it "
            "arrives — recording stays paused during the test, nothing is transcribed."
        )
        self.hotkey_test_button.clicked.connect(self._test_hotkey)
        hk.addWidget(self.hotkey_test_button)
        form.addRow(
            make_label_with_info(
                "Global hotkey:",
                "Starts and stops microphone dictation from any application. "
                "A second hotkey for recording system audio (calls, meetings, videos) "
                "lives under Audio → System audio (empty = off).",
                buddy=self.hotkey_edit,
            ),
            hotkey_row,
        )
        # An error style, not one more grey note: the wizard already validates
        # this same value inline, while here it only surfaced as a modal at Save.
        self._hotkey_error = self._hint("")
        self._hotkey_error.setProperty("role", "error")
        form.addRow("", self._hotkey_error)
        self._general_form = form
        self.hotkey_edit.textChanged.connect(self._refresh_hotkey_error)
        self._refresh_hotkey_error()
        self.hotkey_test_status = StatusLabel()
        self.hotkey_test_status.add_to_form(form)

        modes = QWidget()
        mv = QVBoxLayout(modes)
        mv.setContentsMargins(0, 0, 0, 0)
        mv.setSpacing(2)
        self.rb_toggle = QRadioButton("Toggle — press once to start, press again to stop")
        self.rb_toggle.setToolTip("One press starts the recording, the next press stops it and inserts the text.")
        self.rb_hold = QRadioButton("Hold (push-to-talk) — record while keys are held")
        self.rb_hold.setToolTip("Recording runs while the full combination is held and stops the moment you release it.")
        mode_group = QButtonGroup(self)
        mode_group.addButton(self.rb_toggle)
        mode_group.addButton(self.rb_hold)
        (self.rb_hold if self.cfg["hotkey_mode"] == "hold" else self.rb_toggle).setChecked(True)
        mv.addWidget(self.rb_toggle)
        mv.addWidget(self.rb_hold)
        form.addRow("Hotkey mode:", modes)
        self.cancel_row = CancelKeyRow(self.cfg["cancel_hotkey"], self._capture_hotkey)
        self.cancel_row.add_to_form(form)
        self.cancel_row.watch("microphone", self.hotkey_edit)
        self.cancel_hotkey_edit = self.cancel_row.edit
        self.insert_last_row = InsertLastRow(self.cfg["insert_last_hotkey"], self._capture_hotkey)
        self.insert_last_row.add_to_form(form)
        self.insert_last_row.watch("microphone", self.hotkey_edit)
        self.insert_last_row.watch("cancel", self.cancel_hotkey_edit)

        insert = QWidget()
        iv = QVBoxLayout(insert)
        iv.setContentsMargins(0, 0, 0, 0)
        iv.setSpacing(2)
        self.rb_paste = QRadioButton("Paste via clipboard (recommended)")
        self.rb_paste.setToolTip("Copies the text to the clipboard and sends Ctrl+V. Fast and reliable in almost every app.")
        self.rb_type = QRadioButton("Simulate typing")
        self.rb_type.setToolTip("Types the text key by key. Works where pasting is blocked, but slower.")
        insert_group = QButtonGroup(self)
        insert_group.addButton(self.rb_paste)
        insert_group.addButton(self.rb_type)
        (self.rb_type if self.cfg["injection_mode"] == "type" else self.rb_paste).setChecked(True)
        iv.addWidget(self.rb_paste)
        iv.addWidget(self.rb_type)
        iv.addSpacing(8)  # how it is inserted above, what is inserted below
        self.chk_append_space = self._checkbox(
            "Add a space after each transcript",
            self.cfg["append_space"],
            "End every inserted transcript with one space, so the next dictation into the "
            "same field does not stick to the end of this one. Leave it off for "
            "single-line fields such as a search box or a file name, which would keep "
            "the space. The history and any copy on the clipboard stay without it — "
            "except the copy “always” keeps after a paste, which is what was pasted.",
        )
        iv.addWidget(self.chk_append_space)
        self.chk_drop_period = self._checkbox(
            "Leave out the final period",
            self.cfg["drop_final_period"],
            "Insert a transcript without the period it ends with — for chat messages, "
            "search boxes and short notes, where a dictated “See you at noon.” should "
            "arrive as “See you at noon”. An ellipsis, “?” and “!” stay. The history "
            "and any copy on the clipboard keep the period — except the copy “always” "
            "keeps after a paste, which is what was pasted.",
        )
        iv.addWidget(self.chk_drop_period)
        live_typing_tip = (
            "Start typing stable parts of the transcript at the cursor while the recording "
            "is still running, instead of inserting everything at the end. Types plain text "
            "only — never Enter/Tab and never a Ctrl/Alt/Win combination (typing pauses while "
            "such a key is held). Already-typed words are final: they are never corrected, and "
            "the assistant post-processing is skipped. Words typed live use the faster preview "
            "decoding, so their accuracy can be slightly lower. faster-whisper backend only; "
            "with a hold (push-to-talk) hotkey it needs a modifier-free key such as F9, and so "
            "does the keybind of an app set to push-to-mute."
        )
        self.chk_live_typing = self._checkbox(
            "Type while you speak (live)",
            self.cfg["live_typing"],
            live_typing_tip,
        )
        iv.addWidget(
            with_beta_badge(
                self.chk_live_typing, info_tooltip=live_typing_tip, info_name="About live typing"
            )
        )
        # Why the box is greyed out (backend) or why live typing would stay
        # off with the hotkey entered (hold mode + a modifier / typable key):
        # App skips the feature for such a take with nothing but a log line,
        # so this is where the user learns about it before dictating. Text
        # and visibility are owned by _update_live_typing_hint.
        self._live_typing_hint = self._hint("")
        self._live_typing_hint.setVisible(False)
        iv.addWidget(self._live_typing_hint)
        self.chk_live_typing.toggled.connect(self._update_live_typing_hint)
        self.rb_hold.toggled.connect(self._update_live_typing_hint)
        self.hotkey_edit.textChanged.connect(self._update_live_typing_hint)
        form.addRow("Insert text by:", insert)
        layout.addWidget(rec)

        behavior = QGroupBox("Behavior")
        bv = QVBoxLayout(behavior)
        bv.setSpacing(4)
        clipboard_row = QWidget()
        cr = QHBoxLayout(clipboard_row)
        cr.setContentsMargins(0, 0, 0, 0)
        cr.setSpacing(12)  # as between label and field on the other cards
        clipboard_label = QLabel("Copy the transcript to the clipboard:")
        cr.addWidget(clipboard_label)
        self.clipboard_combo = QComboBox()
        self.clipboard_combo.addItems([label for _, label in CLIPBOARD_COPY_MODES])
        # Normalized, not raw: a hand-edited value must show the mode that will
        # actually run, otherwise the dropdown promises something else.
        self.clipboard_combo.setCurrentText(
            clipboard_copy_label(clipboard_copy_mode(self.cfg["clipboard_copy"]))
        )
        self.clipboard_combo.setToolTip(
            "Where a finished transcript ends up besides the cursor. “Only when inserting "
            "fails” copies it exactly when the app could not paste or type it into the "
            "focused window — press Ctrl+V yourself instead of fetching it from "
            "Settings → History. “Always” keeps every transcript on the clipboard, "
            "which is the setting for dictating with no text field focused. "
            "A notification confirms every transcript that stays on the clipboard."
        )
        elastic_combo(self.clipboard_combo)
        let_shrink(self.clipboard_combo)
        # The visible label sits beside the combo in a plain row, so make the
        # relation explicit — otherwise the dropdown is announced unnamed.
        clipboard_label.setBuddy(self.clipboard_combo)
        cr.addWidget(self.clipboard_combo, 1)
        bv.addWidget(clipboard_row)
        self.chk_restore = self._checkbox(
            "Restore previous clipboard content after pasting",
            self.cfg["restore_clipboard"],
            "After inserting the transcript, put whatever was on the clipboard before back again.",
        )
        self._clipboard_hint = self._hint("")
        self.chk_notifications = self._checkbox(
            "Show desktop notifications",
            self.cfg["notifications"],
            "Tray notifications for status messages (downloads, errors, limits …). Errors always show.",
        )
        self.chk_beep = self._checkbox(
            "Beep on start/stop of a recording",
            self.cfg["beep"],
            "A short sound when a recording starts (rising) and stops (falling), and a low "
            "double tone when a take put nothing at the cursor (no speech, too short, failed). "
            "Windows only.",
        )
        bv.addWidget(self.chk_restore)
        bv.addWidget(self._clipboard_hint)
        for chk in (self.chk_notifications, self.chk_beep):
            bv.addWidget(chk)
        bv.addWidget(self._build_beep_row())
        bv.addWidget(self._build_stop_cue_row())
        if sys.platform != "win32":
            # sounds.play goes through winsound and returns early on every
            # other platform, so here the row would set a no-op. Grey it out
            # and say why; the stored values are kept for a config that moves.
            self.chk_beep.setEnabled(False)
            bv.addWidget(self._hint(
                "Not available on this system — the start/stop sound uses the Windows "
                "sound API, so these options only have an effect on Windows."
            ))
        self.chk_beep.toggled.connect(self._sync_beep_controls)
        self._sync_beep_controls()
        # Wired after both widgets exist; the initial call sets the hint/state.
        self.clipboard_combo.currentIndexChanged.connect(self._on_clipboard_mode_changed)
        self._on_clipboard_mode_changed()
        layout.addWidget(behavior)

        startup = QGroupBox("Startup")
        sv = QVBoxLayout(startup)
        sv.setSpacing(4)
        self.chk_autostart = self._checkbox(
            "Start with the system (run in background)",
            self.cfg["autostart"],
            "Launch the app automatically when you log in, so the hotkey is always available.",
        )
        self.chk_start_in_tray = self._checkbox(
            "Start minimized to the system tray",
            self.cfg["start_in_tray"],
            "When enabled the app starts silently into the tray with no window. "
            "When disabled (default) this settings window opens on launch.",
        )
        for chk in (self.chk_autostart, self.chk_start_in_tray):
            sv.addWidget(chk)
        # What the OS *actually* has on file. Without it, a registration that
        # never took looks exactly like a working one — until the next reboot
        # starts nothing.
        self.autostart_status = self._hint("", elastic=True)
        sv.addWidget(self.autostart_status)
        self.chk_autostart.toggled.connect(lambda _checked: self._refresh_autostart_status())
        self._refresh_autostart_status()
        layout.addWidget(startup)

        network = QGroupBox("Network")
        nv = QVBoxLayout(network)
        nv.setSpacing(4)
        ssl_tip = (
            "Skip TLS certificate verification for every connection: model downloads, cloud "
            "engines, the assistant and updates. Only enable behind a corporate proxy that "
            "intercepts HTTPS with its own (self-signed) certificate — connections are "
            "then encrypted but no longer authenticated. Updates are included, and an "
            "update replaces the program file, so only enable this in a network you trust."
        )
        self.chk_insecure_ssl = self._checkbox(
            "Ignore SSL certificate errors (corporate proxy) — insecure",
            self.cfg["insecure_ssl"],
            ssl_tip,
        )
        nv.addWidget(
            self._with_info(
                self.chk_insecure_ssl,
                ssl_tip,
                accessible_name="About ignoring SSL certificate errors",
            )
        )
        ssl_warn = self._hint("", elastic=True)
        set_status_feedback(
            ssl_warn,
            "⚠ Disables TLS certificate verification for all connections, including updates.",
            warning=True,
        )
        ssl_warn.setVisible(self.chk_insecure_ssl.isChecked())
        self.chk_insecure_ssl.toggled.connect(ssl_warn.setVisible)
        nv.addWidget(ssl_warn)
        layout.addWidget(network)

        reset = QGroupBox("Reset")
        rv = QVBoxLayout(reset)
        rv.setSpacing(4)
        self.factory_reset_button = QPushButton(_FACTORY_RESET_LABEL)
        self.factory_reset_button.setAutoDefault(False)
        # The theme's danger styling — the only button here that throws
        # something away, so it must not look like Save or Refresh.
        self.factory_reset_button.setProperty("destructive", True)
        self.factory_reset_button.setToolTip(
            "Put every setting back to the value it shipped with and start the setup "
            "wizard from the first launch again. The newest "
            f"{DEFAULTS['history_max']} transcripts of your history and the already "
            "downloaded speech models are kept."
        )
        self.factory_reset_button.clicked.connect(self._factory_reset)
        reset_row = QWidget()
        rh = QHBoxLayout(reset_row)
        rh.setContentsMargins(0, 0, 0, 0)
        rh.addWidget(self.factory_reset_button)
        rh.addStretch(1)
        rv.addWidget(reset_row)
        rv.addWidget(self._hint(
            "Restores all default settings and reopens the setup wizard. History and downloaded models stay."
        ))
        layout.addWidget(reset)

        layout.addStretch(1)
        return page

    def _build_engine(self, title: str) -> QWidget:
        page, layout = self._page(title)

        engine, form = self._card("Backend and model")
        self.backend_combo = QComboBox()
        grouped_combo.fill_backends(self.backend_combo)
        self._select_combo(self.backend_combo, backend_label(self.cfg["backend"]))
        backend_tip = (
            "The transcription engine. faster-whisper accelerates on NVIDIA GPUs via "
            "CUDA 12 (cuBLAS only — falls back to CPU automatically if missing); "
            "OpenVINO accelerates on Intel GPUs and NPUs with pre-converted "
            "OpenVINO/whisper-…-ov models (needs openvino-genai from source); "
            "Parakeet runs NVIDIA Parakeet TDT (25 languages, auto-detected) via "
            "ONNX Runtime (needs onnx-asr from source). The portable Windows build "
            "ships all optional packages already. A cloud engine sends each recording "
            "to the provider and needs an API key."
        )
        self.backend_combo.setToolTip(backend_tip)
        elastic_combo(self.backend_combo)
        form.addRow(
            make_label_with_info("Backend:", backend_tip, buddy=self.backend_combo),
            self.backend_combo,
        )

        # Read-only on purpose: when this combo was editable (for custom model
        # ids), accidental typing was saved verbatim as the model id and only
        # failed at model load. Custom CTranslate2 ids now go through the
        # explicit "Custom model id…" sentinel entry (_on_model_activated).
        self.model_combo = QComboBox()
        # Listed for the *saved* backend here; _on_backend_changed — wired at
        # the end of this page, and on every later switch — re-lists it
        # through _reload_model_combo.
        self._fill_model_combo(self.cfg["backend"], self.cfg["model"])
        self._model_index = self.model_combo.currentIndex()
        self.model_combo.activated.connect(self._on_model_activated)
        self.model_combo.setToolTip(
            "The speech-recognition model. Bigger = more accurate but slower and larger. "
            "“Custom model id…” accepts any CTranslate2 model id from Hugging Face."
        )
        # Long preset labels / custom model ids must not dictate the page's
        # minimum width — that clips every card at the right edge (see qtutil).
        elastic_combo(self.model_combo)
        form.addRow("Model:", self.model_combo)

        self.pk_model_combo = QComboBox()
        self.pk_model_combo.addItems(choice_labels(PARAKEET_MODELS))
        pk_model = choice_label(PARAKEET_MODELS, self.cfg["parakeet_model"])
        self._select_combo(self.pk_model_combo, pk_model)
        self.pk_model_combo.setToolTip(
            "Which Parakeet model to run. parakeet-tdt-0.6b-v3 is NVIDIA's "
            "multilingual original (25 languages, detected automatically); "
            "parakeet-primeline-de is primeline's German fine-tune of it — "
            "noticeably more accurate for German, but it understands German "
            "only, at the same size and speed. fluid-speech-pro is FluidVoice's "
            "fine-tune — more accurate in all 25 languages, slightly larger, and "
            "about half as fast on a CPU. Changing this downloads the other model."
        )
        elastic_combo(self.pk_model_combo)  # long items widen the page
        form.addRow("Parakeet model:", self.pk_model_combo)

        # The hosted engines (ADR-0015): one set of connections for the window,
        # which the fallback card below edits as well.
        self.cloud = CloudConnections(self.cfg, self)
        self.cloud_fields = CloudEngineFields(form, self.cloud, self.cfg)
        self.cloud_fields.add_rows()
        # The engine on this PC selected last, for the way back and the fallback.
        self._local_backend = "faster-whisper"

        self.language_combo = QComboBox()
        self.language_combo.addItems([language_label(code) for code, _ in LANGUAGES])
        self._select_combo(self.language_combo, language_label(self.cfg["language"]))
        self.language_combo.setToolTip(
            "The language you dictate in. Fixing it improves accuracy and speed over auto-detect."
        )
        elastic_combo(self.language_combo)
        form.addRow("Spoken language:", self.language_combo)
        # Text swapped by _on_backend_changed: greying the language out without
        # saying why would just look broken.
        self._speech_hint = self._hint("")
        form.addRow(self._speech_hint)
        self.cloud_fields.add_destination()

        # What auto-configure and the defaults already answer, folded away. Only
        # the rows of the selected backend show (_on_backend_changed).
        self.engine_advanced, advanced = self._section("Advanced")
        self.device_combo = QComboBox()
        self.device_combo.addItems(DEVICES)
        self._select_combo(self.device_combo, self.cfg["device"])
        self.device_combo.setToolTip(
            "Where the model runs. auto picks an NVIDIA GPU (CUDA) when available, otherwise the CPU."
        )
        advanced.addRow("Device:", self.device_combo)

        self.compute_combo = QComboBox()
        self.compute_combo.addItems(COMPUTE_TYPES)
        self._select_combo(self.compute_combo, self.cfg["compute_type"])
        self.compute_combo.setToolTip(
            "faster-whisper's numeric precision (the CTranslate2 compute type). "
            "auto = int8 on the CPU (2–4× faster than float32, same accuracy in "
            "practice) and float16 on a GPU. int8 is fastest on CPU; float16 and "
            "int8_float16 need a GPU and count as auto on the CPU; float32 is the "
            "slow reference."
        )
        # One "Precision:" label for all three backend-specific rows below —
        # only one of them is ever visible, and each tooltip says what its
        # backend means by it.
        advanced.addRow("Precision:", self.compute_combo)

        self.beam_spin = QSpinBox()
        self.beam_spin.setRange(1, 10)
        self.beam_spin.setValue(self._to_int(self.cfg["beam_size"] or 5, 5))
        self.beam_spin.setToolTip(
            "How many decoding hypotheses faster-whisper explores. 5 (default) is "
            "the accuracy sweet spot; 1 (greedy) is roughly 1.5–2× faster with "
            "slightly lower accuracy."
        )
        advanced.addRow("Beam size:", self.beam_spin)

        self.cpu_threads_spin = QSpinBox()
        self.cpu_threads_spin.setRange(0, MAX_CPU_THREADS)
        # 0 reads as what it does, with the number it resolves to here — a
        # bare "0 threads" looks like a broken value.
        self.cpu_threads_spin.setSpecialValueText(f"Automatic ({resolve_cpu_threads(0)})")
        self.cpu_threads_spin.setValue(
            min(MAX_CPU_THREADS, max(0, self._to_int(self.cfg["cpu_threads"], 0)))
        )
        self.cpu_threads_spin.setToolTip(
            "How many CPU threads faster-whisper transcribes with when it runs "
            "on the CPU. 0 = automatic: uses the performance cores, at least 4 "
            "and at most 8 — hyper-threads and the slower efficiency cores of a "
            "hybrid CPU add little. Ignored on an NVIDIA GPU."
        )
        advanced.addRow("CPU threads:", self.cpu_threads_spin)

        self.ov_device_combo = QComboBox()
        self.ov_device_combo.addItems(OPENVINO_DEVICES)
        self._select_combo(self.ov_device_combo, self.cfg["openvino_device"])
        self.ov_device_combo.setToolTip(
            "Which Intel device runs the model. auto prefers the GPU, then the NPU "
            "(Core Ultra “AI Boost”), then the CPU. GPU/NPU need a current Intel driver."
        )
        advanced.addRow("Intel device:", self.ov_device_combo)

        self.ov_precision_combo = QComboBox()
        self.ov_precision_combo.addItems(choice_labels(OPENVINO_PRECISIONS))
        ov_precision = choice_label(OPENVINO_PRECISIONS, self.cfg["openvino_precision"])
        self._select_combo(self.ov_precision_combo, ov_precision)
        self.ov_precision_combo.setToolTip(
            "OpenVINO model precision — which pre-converted variant of the model to "
            "download: int8 is small and fast (recommended), fp16 the most accurate, "
            "int4 the smallest. Changing this downloads the model again in the new "
            "precision."
        )
        elastic_combo(self.ov_precision_combo)  # long items widen the page
        advanced.addRow("Precision:", self.ov_precision_combo)

        self.pk_quant_combo = QComboBox()
        self.pk_quant_combo.addItems(choice_labels(PARAKEET_QUANTIZATIONS))
        pk_quant = choice_label(PARAKEET_QUANTIZATIONS, self.cfg["parakeet_quantization"])
        self._select_combo(self.pk_quant_combo, pk_quant)
        self.pk_quant_combo.setToolTip(
            "Parakeet precision — which ONNX variant of the model to download: int8 "
            "is small and fast on the CPU (recommended), fp32 the most accurate — "
            "best with a GPU. Changing this downloads the model again."
        )
        elastic_combo(self.pk_quant_combo)
        advanced.addRow("Precision:", self.pk_quant_combo)

        self.chk_vad = self._checkbox(
            "Filter silence with VAD (recommended)",
            self.cfg["vad_filter"],
            "Voice activity detection removes silent stretches — faster and avoids hallucinated "
            "text in silence. faster-whisper backend only.",
        )
        advanced.addRow("", self.chk_vad)
        form.addRow(self.engine_advanced)
        self._engine_form, self._engine_advanced_form = form, advanced
        match_widths(self.beam_spin, self.cpu_threads_spin)
        # The section's options in the column of the ones above it.
        column = form.labelForField(self.language_combo).sizeHint().width()
        for field in (
            self.device_combo, self.compute_combo, self.beam_spin, self.cpu_threads_spin,
            self.ov_device_combo, self.ov_precision_combo, self.pk_quant_combo,
        ):
            label = advanced.labelForField(field)
            label.setMinimumWidth(column)
            label.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        for signal in (
            self.device_combo.currentIndexChanged,
            self.compute_combo.currentIndexChanged,
            self.beam_spin.valueChanged,
            self.cpu_threads_spin.valueChanged,
            self.ov_device_combo.currentIndexChanged,
            self.ov_precision_combo.currentIndexChanged,
            self.pk_quant_combo.currentIndexChanged,
            self.chk_vad.toggled,
        ):
            signal.connect(self._refresh_advanced_summary)
        layout.addWidget(engine)

        # The second engine for the time the main one cannot be used (#524,
        # #567): the card owns its widgets and answers the whole config section.
        self.fallback_card = EngineFallbackCard(self, self.cfg)
        layout.addWidget(self.fallback_card.box)

        status, sform = self._card("Detected hardware")
        self.hw_cuda_label = self._status_value("Not checked yet.")
        # Beside the refresh button, which is taller than one line of text.
        self.hw_cuda_label.setAlignment(
            Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter
        )
        status_row = QWidget()
        sh = QHBoxLayout(status_row)
        sh.setContentsMargins(0, 0, 0, 0)
        sh.addWidget(self.hw_cuda_label, 1)
        self.hw_refresh_button = QPushButton("Refresh status")
        self.hw_refresh_button.setAutoDefault(False)
        self.hw_refresh_button.setToolTip(
            "Probe again — e.g. after installing a GPU driver, openvino-genai "
            "or downloading a model."
        )
        self.hw_refresh_button.clicked.connect(self._refresh_hw_status)
        sh.addWidget(self.hw_refresh_button)
        cuda_label = QLabel("NVIDIA GPU (CUDA):")
        cuda_label.setBuddy(self.hw_cuda_label)
        sform.addRow(cuda_label, status_row)
        self.hw_ov_label = self._status_value("Not checked yet.")
        sform.addRow("Intel (OpenVINO):", self.hw_ov_label)
        # "Focus:" — accuracy against speed, read by the next recommendation
        # like the target below; it changes no engine field either.
        self.autoconfig_focus_combo = QComboBox()
        for value, label in AUTOCONFIG_FOCUSES:
            self.autoconfig_focus_combo.addItem(label, value)
        self.autoconfig_focus_combo.setCurrentIndex(
            self.autoconfig_focus_combo.findData(normalize_focus(self.cfg["autoconfig_focus"]))
        )
        self.autoconfig_focus_combo.setToolTip(
            "How Auto-configure weighs accuracy against speed. Balanced picks the most "
            "accurate setup that still keeps up with dictation and the live features; "
            "Quality takes a slower, more accurate model where there is one; Speed a "
            "lighter one where that makes dictation quicker. Choosing one changes no "
            "engine setting — press Auto-configure for this PC."
        )
        elastic_combo(self.autoconfig_focus_combo)
        focus_label = QLabel("Focus:")
        focus_label.setBuddy(self.autoconfig_focus_combo)
        sform.addRow(focus_label, self.autoconfig_focus_combo)
        # "Optimize for:" and the button it steers, on one row. Choosing a
        # target changes no engine field; the next recommendation reads it.
        target_row = QWidget()
        th = QHBoxLayout(target_row)
        th.setContentsMargins(0, 0, 0, 0)
        self.autoconfig_target_combo = QComboBox()
        for value, label in AUTOCONFIG_TARGETS:
            self.autoconfig_target_combo.addItem(label, value)
        # Normalized: a hand-edited value shows the target it will act as.
        self.autoconfig_target_combo.setCurrentIndex(
            self.autoconfig_target_combo.findData(normalize_target(self.cfg["autoconfig_target"]))
        )
        self.autoconfig_target_combo.setToolTip(
            "Which part of this PC Auto-configure tunes the engine for. Auto picks the "
            "most accurate setup that runs well; CPU, GPU or NPU keeps the engine on that "
            "device. Choosing one changes no engine setting — press Auto-configure for this PC."
        )
        # The "Optimize for:" buddy label sits outside this row widget, and Qt
        # only names a control from a buddy under the same parent: without this
        # the combo reaches a screen reader on Windows with no name at all.
        self.autoconfig_target_combo.setAccessibleName("Optimize for")
        elastic_combo(self.autoconfig_target_combo, min_chars=14)
        let_shrink(self.autoconfig_target_combo)
        th.addWidget(self.autoconfig_target_combo, 1)
        self.autoconfig_button = QPushButton("Auto-configure for this PC")
        self.autoconfig_button.setAutoDefault(False)
        self.autoconfig_button.setToolTip(
            "Pick the most accurate engine setup that still runs well on this PC — on "
            "the device chosen under Optimize for — for the spoken language selected "
            "above. Shows what would change and asks first — nothing is saved until "
            "you press Apply or Save."
        )
        self.autoconfig_button.clicked.connect(self._auto_configure)
        th.addWidget(self.autoconfig_button)
        target_label = QLabel("Optimize for:")
        target_label.setBuddy(self.autoconfig_target_combo)
        sform.addRow(target_label, target_row)
        # Which targets are greyed out, from the last probe; the row is hidden
        # while every target is available (or nothing probed).
        self.autoconfig_target_hint = self._hint("", elastic=True)
        sform.addRow("", self.autoconfig_target_hint)
        sform.setRowVisible(self.autoconfig_target_hint, False)
        # What the button found or filled in. Composed from the recommendation
        # at runtime, hence elastic, and selectable for the "Could not set"
        # failure; its row is hidden while it is empty.
        self.autoconfig_status = self._hint("", elastic=True, selectable=True)
        sform.addRow("", self.autoconfig_status)
        sform.setRowVisible(self.autoconfig_status, False)
        self._hw_form = sform
        layout.addWidget(status)

        model_card, mform = self._card("Model status and test")
        self.hw_model_label = self._status_value("Not checked yet.")
        mform.addRow("Selected model:", self.hw_model_label)
        # What the loaded model really runs with — the pair "auto" resolved
        # to. Read from the transcriber on the main thread, never probed.
        self.hw_runtime_label = self._status_value("")
        mform.addRow("Running on:", self.hw_runtime_label)
        dir_row = QWidget()
        dh = QHBoxLayout(dir_row)
        dh.setContentsMargins(0, 0, 0, 0)
        # str(): model_dir defaults to None, so _coerce passes any hand-edited
        # value through unlaundered — a non-string here would fail the whole
        # window construction, and Settings would silently never open again.
        self.model_dir_edit = QLineEdit(str(self.cfg["model_dir"] or ""))
        # Empty is the deliberate default (= the Hugging Face cache). Show the
        # resolved cache path as a greyed-out placeholder so the empty field
        # reads as "using this" instead of looking unset — without persisting
        # it, which would break the "Use default" button and cache relocation.
        self.model_dir_edit.setPlaceholderText(str(default_model_dir()))
        self.model_dir_edit.setToolTip(
            "Where speech models are downloaded to and loaded from. Empty = the "
            "Hugging Face cache, whose path is shown greyed out in the field. Type a "
            "full path; ~ stands for your home folder."
        )
        # Its label sits outside the row widget: no buddy Qt names it from.
        self.model_dir_edit.setAccessibleName("Model folder")
        dh.addWidget(self.model_dir_edit, 1)
        browse = QPushButton("Browse…")
        browse.setToolTip("Pick the folder models are downloaded to and loaded from.")
        browse.setAutoDefault(False)
        browse.clicked.connect(self._browse_model_dir)
        default_btn = QPushButton("Use default")
        default_btn.setToolTip(
            "Clear the field and go back to the Hugging Face cache (the greyed-out path)."
        )
        default_btn.setAutoDefault(False)
        default_btn.clicked.connect(lambda: self.model_dir_edit.setText(""))
        open_btn = QPushButton("Open folder")
        open_btn.setToolTip(
            "Open this folder in the file manager — e.g. to check its size or "
            "delete a model you no longer need. It is created if missing."
        )
        open_btn.setAutoDefault(False)
        open_btn.clicked.connect(self._open_model_dir)
        for b in (browse, default_btn, open_btn):
            dh.addWidget(b)
        dir_label = QLabel("Model folder:")
        dir_label.setBuddy(self.model_dir_edit)
        mform.addRow(dir_label, dir_row)
        self._model_form, self._model_dir_row = mform, dir_row
        tools = QWidget()
        tv = QVBoxLayout(tools)
        tv.setContentsMargins(0, 0, 0, 0)
        tv.setSpacing(8)
        tools_row = QHBoxLayout()
        self.model_download_button = QPushButton("Download / load model")
        self.model_download_button.setAutoDefault(False)
        self.model_download_button.setToolTip(
            "Fetch the selected model now (first use downloads, later runs load "
            "from disk) instead of waiting for your first recording. Uses the "
            "values above — no Save needed."
        )
        self.model_download_button.clicked.connect(self._download_model)
        tools_row.addWidget(self.model_download_button)
        self.tx_test_button = QPushButton("Test transcription (5 s)")
        self.tx_test_button.setAutoDefault(False)
        self.tx_test_button.setToolTip(
            "End-to-end check: record five seconds from the microphone (Audio "
            "page) and transcribe them with the settings above. The result is "
            "shown below only — nothing is inserted or saved to the history."
        )
        self.tx_test_button.clicked.connect(self._test_transcription)
        tools_row.addWidget(self.tx_test_button)
        self.diag_cancel_button = QPushButton("Cancel")
        self.diag_cancel_button.setAutoDefault(False)
        # On screen only while there is something to stop (_set_diag_busy).
        self.diag_cancel_button.setEnabled(False)
        self.diag_cancel_button.setVisible(False)
        self.diag_cancel_button.setToolTip(_DIAG_CANCEL_TIP)
        self.diag_cancel_button.clicked.connect(self._cancel_diagnostic)
        tools_row.addWidget(self.diag_cancel_button)
        tools_row.addStretch(1)
        tv.addLayout(tools_row)
        self.diag_progress = QProgressBar()
        self.diag_progress.setTextVisible(False)
        self.diag_progress.setVisible(False)
        self.diag_progress.setToolTip(
            "Progress of the active model download or transcription test."
        )
        # Standalone bars have no form-row label to borrow a name from, so a
        # screen reader would announce a bare "progress bar" with no idea what
        # is running. (The Audio page's level bar sits in a labelled row.)
        self.diag_progress.setAccessibleName("Model download and transcription test progress")
        tv.addWidget(self.diag_progress)
        self.diag_status = self._hint(_DIAG_STATUS_IDLE, elastic=True)
        self.diag_status.setTextFormat(Qt.TextFormat.PlainText)  # a transcript, a server's error
        self.diag_status.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        tv.addWidget(self.diag_status)
        mform.addRow(tools)
        layout.addWidget(model_card)

        # Deliberately its own card, not a second field in the prompt box
        # below: that one is greyed out for the Parakeet backend (it has no
        # initial prompt), while these rules run after every backend.
        replacements = QGroupBox("Text replacements")
        rv = QVBoxLayout(replacements)
        self.replacements_edit = QPlainTextEdit(self.cfg["replacements"])
        self.replacements_edit.setToolTip(
            "One rule per line: what was heard, “=>”, what should be written "
            "(e.g. “cuber netes => Kubernetes”). Upper/lower case is ignored "
            "and whole words are matched; the replacement is inserted exactly "
            "as written, with a new line for each <newline>. Lines starting with # are "
            "comments."
        )
        self.replacements_edit.setAccessibleName("Text replacements")
        self.replacements_edit.setPlaceholderText(
            "cuber netes => Kubernetes\nposgres => PostgreSQL\nnew paragraph => <newline><newline>"
        )
        self.replacements_edit.setFixedHeight(text_rows_height(self.replacements_edit, 4))
        rv.addWidget(self.replacements_edit)
        # A mistyped rule (“->” instead of “=>”, an empty left-hand side) was
        # skipped into the log file and nowhere else: the field looked exactly
        # like one whose rules all work, and the next dictation that came out
        # uncorrected was the first hint. This line says how many rules are in
        # force and names the lines that were thrown away, while they are being
        # typed. `elastic` because it is composed at runtime.
        self.replacements_status = self._hint("", elastic=True)
        rv.addWidget(self.replacements_status)
        self.replacements_edit.textChanged.connect(self._refresh_replacements_status)
        self._refresh_replacements_status()
        # The status says which rules were accepted, not what they do: whether
        # a rule also rewrites a longer word, or catches the word at the start
        # of a sentence, was only found out by dictating. This field runs the
        # rules as they stand in the field above — unsaved ones included,
        # which is the point of trying them — over a sentence typed here.
        self.replacements_try_edit = QLineEdit()
        self.replacements_try_edit.setPlaceholderText("Try the rules on a sentence…")
        self.replacements_try_edit.setAccessibleName("Try the text replacements")
        self.replacements_try_edit.setToolTip(
            "Type a sentence the way a transcript comes out to see what the rules "
            "above make of it — as they stand in the field, before you save "
            "them. Only the rules run here, not the assistant."
        )
        self.replacements_try_edit.setClearButtonEnabled(True)
        # A scratch field like the History search: Enter must not reach Save,
        # and Esc empties it before it may close the window.
        keep_return_in_field(self.replacements_try_edit)
        clear_on_escape(self.replacements_try_edit)
        rv.addWidget(self.replacements_try_edit)
        # Selectable so the corrected sentence can be copied out; plain text
        # because it is the user's own sentence, which Qt's AutoText guess
        # would otherwise render as markup the moment it looks like a tag.
        self.replacements_try_result = self._hint("", elastic=True, selectable=True)
        self.replacements_try_result.setTextFormat(Qt.TextFormat.PlainText)
        rv.addWidget(self.replacements_try_result)
        self.replacements_edit.textChanged.connect(self._refresh_replacements_try)
        self.replacements_try_edit.textChanged.connect(self._refresh_replacements_try)
        self._refresh_replacements_try()
        rv.addWidget(
            self._with_info(
                self._hint("Applied in order after Assistant; skipped during live typing."),
                "One rule per line: heard => written. Case-insensitive on whole words; "
                "an empty right-hand side deletes the word. “<newline>” starts a new line, so "
                "“new paragraph => <newline><newline>” lets you dictate one; with “Simulate "
                "typing” it stays a space. Lines starting with # are comments.",
                accessible_name="About text replacements",
            )
        )
        layout.addWidget(replacements)

        prompt = QGroupBox("Initial prompt (domain vocabulary hint)")
        pv = QVBoxLayout(prompt)
        self.initial_prompt_edit = QPlainTextEdit(self.cfg["initial_prompt"])
        self.initial_prompt_edit.setToolTip(
            "Names, acronyms and spellings Whisper should prefer (e.g. “Kubernetes, PostgreSQL, Jira”). "
            "It biases recognition — it is NOT an instruction prompt."
        )
        self.initial_prompt_edit.setAccessibleName("Initial prompt (domain vocabulary hint)")
        self.initial_prompt_edit.setFixedHeight(text_rows_height(self.initial_prompt_edit, 4))
        pv.addWidget(self.initial_prompt_edit)
        # A prompt longer than Whisper's window loses its start without a
        # word anywhere (#293): only its last ~223 tokens are read. This line
        # says so while it is typed; `elastic` because it is composed here.
        self.initial_prompt_window_hint = self._hint("", elastic=True)
        pv.addWidget(self.initial_prompt_window_hint)
        self.initial_prompt_edit.textChanged.connect(self._refresh_prompt_window_hint)
        self._refresh_prompt_window_hint()
        pv.addWidget(
            self._with_info(
                self._hint("Vocabulary bias only — use Assistant for rewriting or cleanup."),
                "Names, acronyms and spellings Whisper should prefer (e.g. “Kubernetes, "
                "PostgreSQL, Jira”). Only roughly the last 223 tokens are read; put the "
                "most important terms last.",
                accessible_name="About initial prompt",
            )
        )
        layout.addWidget(prompt)

        # Its own card for the same reason the replacements above are one:
        # these rules run on the finished transcript of every backend, while
        # the prompt card above is faster-whisper's alone.
        fillers = QGroupBox("Silent takes (invented phrases)")
        sv = QVBoxLayout(fillers)
        self.chk_filler = self._checkbox(
            "Drop a transcript that is nothing but an invented silence phrase",
            self.cfg["filler_filter"],
            "A take with no speech does not come back empty: Whisper was trained on "
            "subtitles, so near-silence decodes to the phrase that ends a clip — "
            "“Vielen Dank.”, “Thank you.”, a subtitle credit — and that sentence is "
            "then inserted at your cursor. With this on, such a transcript is thrown "
            "away instead — but a listed phrase only counts when BOTH halves are true: "
            "it is the WHOLE transcript, and the recording itself carried no usable "
            "signal (silent, or too quiet to recognize anything — the same verdict the "
            "microphone test on the Audio page reports). A take you really spoke into "
            "is never filtered, however it reads: dictating nothing but “Vielen "
            "Dank.” keeps it, and so does “Vielen Dank für die Datei”, which the "
            "phrase only occurs inside.",
        )
        sv.addWidget(
            self._with_info(
                self.chk_filler,
                "A listed phrase only counts when it is the whole transcript AND the recording "
                "carried no usable speech signal. Real speech is never filtered. Transcripts with "
                "no letters or digits (“...”, “♪♪”) are always dropped. Skipped while live typing is on.",
                accessible_name="About silent-take filtering",
            )
        )
        self.filler_section = Collapsible("Phrases")
        pl = QVBoxLayout(self.filler_section.content)
        pl.setContentsMargins(0, 0, 0, 0)
        self.filler_edit = QPlainTextEdit(self.cfg["filler_phrases"])
        self.filler_edit.setToolTip(
            "One phrase per line — the base form is enough. Matching ignores upper/lower "
            "case and the punctuation and whitespace around the phrase, so “Vielen Dank”, "
            "“vielen dank!” and “„Vielen Dank!“” all count as one. Brackets do "
            "count: “[Musik]” catches the annotation the model writes for a passage of "
            "music, while somebody dictating the word “Musik” is kept — so each bracketing "
            "style needs its own line. Lines starting with # are comments."
        )
        self.filler_edit.setAccessibleName("Phrases invented for silent takes")
        self.filler_edit.setPlaceholderText("Vielen Dank\nThank you\n[Musik]")
        self.filler_edit.setFixedHeight(text_rows_height(self.filler_edit, 6))
        pl.addWidget(self.filler_edit)
        # Same job as the replacements status line: a phrase list is skipped
        # line by line with nothing but a log warning, and a field full of
        # rejected lines looks exactly like one whose phrases all work.
        self.filler_status = self._hint("", elastic=True)
        pl.addWidget(self.filler_status)
        reset_row = QWidget()
        rh = QHBoxLayout(reset_row)
        rh.setContentsMargins(0, 0, 0, 0)
        rh.addStretch(1)
        self.filler_reset_button = QPushButton(_FILLER_RESET_LABEL)
        self.filler_reset_button.setAutoDefault(False)
        self.filler_reset_button.setToolTip(
            "Put the shipped phrase list back. Asks first if you have edited it — "
            "the replacement cannot be undone."
        )
        self.filler_reset_button.clicked.connect(self._reset_filler_phrases)
        rh.addWidget(self.filler_reset_button)
        pl.addWidget(reset_row)
        self.filler_edit.textChanged.connect(self._refresh_filler_status)
        self._refresh_filler_status()
        # Wired here, and called once, so the field and the button are already
        # greyed out when the page is first shown rather than after the first
        # toggle.
        self.chk_filler.toggled.connect(self._refresh_filler_enabled)
        self._refresh_filler_enabled()
        sv.addWidget(self.filler_section)
        layout.addWidget(fillers)

        # Wired last: _on_backend_changed also greys out the model/language
        # rows, the initial prompt above and the live-typing option on the
        # General page, so every widget it touches must already exist when it
        # first runs.
        self.backend_combo.currentIndexChanged.connect(self._on_backend_changed)
        for combo in (self.device_combo, self.ov_device_combo):
            combo.currentIndexChanged.connect(self._show_hw_verdicts)
        self._on_backend_changed()
        self._refresh_runtime_status()

        layout.addStretch(1)
        return page

    def _refresh_replacements_status(self) -> None:
        """Re-render the line under the Text replacements field.

        Runs on every keystroke: `describe_replacements` walks the lines the
        field holds and compiles nothing, and the list is capped at a few
        hundred rules — cheap enough that a debounce timer would only add a way
        for the status to be stale. Imported inside the method rather than at
        module level because `app` imports this module.

        The same sentence goes on the field's accessible description: a hint
        that is a sibling label is not announced together with the widget it
        describes, and this one is the only feedback there is about which of
        the typed rules actually took.
        """
        from .replacements import describe_replacements

        status = describe_replacements(self.replacements_edit.toPlainText())
        self.replacements_status.setText(status)
        # Hidden rather than left empty, so the card does not keep a blank
        # line's worth of space for a field nobody has written in yet.
        self.replacements_status.setVisible(bool(status))
        self.replacements_edit.setAccessibleDescription(status)

    def _refresh_prompt_window_hint(self) -> None:
        """Re-render the line under the Initial prompt field: shown only
        while the prompt is longer than Whisper reads, hidden otherwise so a
        normal prompt leaves no gap. Per keystroke, like the replacements
        status — the estimate is a length, nothing is tokenised — and on the
        field's accessible description for the same reason."""
        text = self.initial_prompt_edit.toPlainText()
        hint = ""
        if prompt_exceeds_window(text):
            characters = round(PROMPT_TOKEN_BUDGET * _CHARS_PER_TOKEN_ESTIMATE, -1)
            hint = (
                f"Whisper only reads roughly the last {PROMPT_TOKEN_BUDGET} tokens of "
                f"the prompt (about {characters:.0f} characters) — this one is about "
                f"{estimate_prompt_tokens(text)} tokens, so only its end is used. Keep "
                "it short, with the most important terms last."
            )
        self.initial_prompt_window_hint.setText(hint)
        self.initial_prompt_window_hint.setVisible(bool(hint))
        self.initial_prompt_edit.setAccessibleDescription(hint)

    def _refresh_replacements_try(self) -> None:
        """Re-render the result under the Text replacements "Try" field.

        Wired to both fields — a changed rule changes the answer as much as a
        changed sentence — and run on every keystroke for the reasons
        `_refresh_replacements_status` gives: the rules are capped, the sample
        is one line. Same visibility and accessibility contract as that status
        line, so an empty field leaves no blank line behind.
        """
        from .replacements import preview_replacements

        result = preview_replacements(
            self.replacements_try_edit.text(), self.replacements_edit.toPlainText()
        )
        self.replacements_try_result.setText(result)
        self.replacements_try_result.setVisible(bool(result))
        self.replacements_try_edit.setAccessibleDescription(result)

    def _refresh_filler_status(self) -> None:
        """Re-render the line under the silence phrase field.

        The replacements contract, for the same reasons (see
        `_refresh_replacements_status`): `describe_filler_phrases` only walks
        the lines and compiles nothing, so it runs per keystroke rather than
        behind a debounce that could go stale; the sentence it returns is
        finished prose and goes on the field verbatim; and it is repeated as
        the field's accessible description, because a sibling label is not
        announced with the widget it belongs to and this is the only feedback
        about which of the typed phrases actually took.
        """
        status = describe_filler_phrases(self.filler_edit.toPlainText())
        self.filler_status.setText(status)
        # Hidden rather than left empty, so an untouched field keeps its
        # placeholder instead of a blank line's worth of space.
        self.filler_status.setVisible(bool(status))
        self.filler_edit.setAccessibleDescription(status)
        self._refresh_filler_summary()

    def _refresh_filler_summary(self) -> None:
        """What the folded "Phrases" section says: its status, a rejected line
        first — cut off at the end, it would go unnoticed."""
        status = self.filler_status.text().rstrip(".")
        active, _, ignored = status.partition(" · ")
        if not self.chk_filler.isChecked():
            status = "not used while the switch is off"
        elif ignored:
            status = f"⚠ {ignored} · {active}"
        elif not status:
            status = "none"  # the switch is on and does nothing
        self.filler_section.set_summary(status)

    def _refresh_filler_enabled(self) -> None:
        """Grey out the phrase list while the filter is off — the field, its
        reset button and the count under it have no effect then, and a count of
        active phrases next to a switched-off filter reads as a promise the app
        does not keep."""
        on = self.chk_filler.isChecked()
        self.filler_edit.setEnabled(on)
        self.filler_reset_button.setEnabled(on)
        self.filler_status.setEnabled(on)
        self._refresh_filler_summary()

    def _reset_filler_phrases(self) -> None:
        """Put the shipped phrase list back, and confirm on the button.

        Same contract as the assistant prompt reset (`_reset_prompt`): the list
        is free text the user may have curated, `setPlainText` drops the undo
        history with it, and the button sits right under the box it overwrites.
        An unedited list has nothing to lose, so that click acts at once and
        only flashes.
        """
        if self.filler_edit.toPlainText().strip() != DEFAULT_FILLER_PHRASES.strip():
            confirm = QMessageBox.question(
                self,
                APP_NAME,
                "Replace your edited phrase list with the built-in default?\n\n"
                "What you wrote is not kept anywhere else and this cannot be "
                "undone.",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No,
            )
            if confirm != QMessageBox.StandardButton.Yes:
                return
        self.filler_edit.setPlainText(DEFAULT_FILLER_PHRASES)
        self._flash_button(self.filler_reset_button, "Reset ✓", _FILLER_RESET_LABEL)

    def _build_audio(self, title: str) -> QWidget:
        page, layout = self._page(title)

        card, form = self._card("Microphone")
        device_row = QWidget()
        dh = QHBoxLayout(device_row)
        dh.setContentsMargins(0, 0, 0, 0)
        self.input_combo = QComboBox()
        self.input_combo.setToolTip(
            "The microphone used for recording. “System default” follows the OS sound settings."
        )
        self.input_combo.setAccessibleName("Input device")
        # Device names come from the OS and can be arbitrarily long.
        elastic_combo(self.input_combo)
        let_shrink(self.input_combo)
        dh.addWidget(self.input_combo, 1)
        refresh = QPushButton("Refresh")
        refresh.setAutoDefault(False)
        refresh.setAccessibleName("Refresh microphones")
        refresh.setToolTip("Re-scan the audio devices, e.g. after plugging in a headset.")
        # Not _load_devices directly: a re-scan that finds the same devices
        # changes nothing on screen, so the button looked dead exactly in the
        # normal case. _rescan_devices confirms on the button itself.
        self._devices_refresh_button = refresh
        refresh.clicked.connect(self._rescan_devices)
        dh.addWidget(refresh)
        form.addRow("Input device:", device_row)
        # Not enumerated here: input_device_choices() goes through PortAudio,
        # which the Home page already documents as able to stall for hundreds
        # of ms, and this runs while the window is still being constructed —
        # before anything is on screen. The real list is loaded the first time
        # the Audio page is opened (see _on_page_changed); until then the
        # dropdown shows the placeholder and _selected_input_device() answers
        # from the config, so saving without ever visiting this page writes
        # back the device that is stored.
        self.input_combo.addItem(SYSTEM_DEFAULT_DEVICE)

        self.max_seconds_spin = DurationSpinBox()
        self.max_seconds_spin.setRange(10, 3600)
        self.max_seconds_spin.setValue(self._to_int(self.cfg["max_seconds"], 300))
        self.max_seconds_spin.setToolTip(
            "Safety cap for a single recording — it stops automatically when the limit is reached."
        )
        self.max_seconds_spin.setAccessibleName("Microphone max recording length")
        form.addRow("Max recording length:", self.max_seconds_spin)

        self.auto_stop_spin = QSpinBox()
        self.auto_stop_spin.setRange(0, 30)
        self.auto_stop_spin.setSpecialValueText("Off")
        self.auto_stop_spin.setSuffix(" s")
        self.auto_stop_spin.setValue(
            min(30, max(0, self._to_int(self.cfg["auto_stop_silence"], 0)))
        )
        self.auto_stop_spin.setToolTip(
            "Toggle mode only: the recording stops by itself and the text is inserted "
            "once the microphone has been quiet for this many seconds after you spoke. "
            "Off keeps recording until you press the hotkey again."
        )
        self.auto_stop_spin.setAccessibleName("Stop after silence")
        form.addRow("Stop after silence:", self.auto_stop_spin)
        # Greyed out under a hold hotkey, where releasing the key is the stop
        # (app.auto_stop_seconds ignores the value there). The General page is
        # built first, so its mode buttons exist by now.
        self.rb_hold.toggled.connect(self._sync_auto_stop_enabled)
        self._sync_auto_stop_enabled()

        # The same widget as the first-run wizard's Microphone page. It owns
        # its worker, signals, generation and cancel event; this window folds
        # it into its one-diagnostic-at-a-time rule through can_start and the
        # started/finished signals, and runs the cool-down after a Cancel over
        # all three start buttons itself (hence cooldown_ms=0). `_diag` is
        # read when the worker runs, as before: a Cancel replaces the engine.
        self.mic_test = MicTestWidget(
            self._selected_input_device,
            run=lambda device, on_level, is_cancelled: self._diag.mic_test(
                device, seconds=3.0, on_level=on_level, is_cancelled=is_cancelled
            ),
            can_start=self._mic_test_refusal,
            cooldown_ms=0,
        )
        self.mic_test.started.connect(self._on_mic_test_started)
        self.mic_test.finished.connect(self._on_mic_test_finished)
        # The parts by their old names: the diagnostics rule and the
        # self-test address them directly.
        self.mic_test_button = self.mic_test.button
        self.mic_cancel_button = self.mic_test.cancel_button
        self.mic_level_bar = self.mic_test.level_bar
        self.mic_status = self.mic_test.status
        self.mic_test.add_to_form(form)
        layout.addWidget(card)

        # Everything the second recording source needs, in one card: its
        # hotkey, its mode, its device and its length cap. Split across the
        # General and Audio pages the way the microphone's are, "is it even on?"
        # would have no single place to be answered — and the answer is the
        # hotkey field right here (empty = off).
        sys_card, sys_form = self._card("System audio")
        self._sys_form = sys_form
        sys_hotkey_row = QWidget()
        shk = QHBoxLayout(sys_hotkey_row)
        shk.setContentsMargins(0, 0, 0, 0)
        self.sys_hotkey_edit = HotkeyEdit(self.cfg["system_audio"]["hotkey"])
        self.sys_hotkey_edit.setToolTip(
            "The key combination that starts/stops recording what the computer plays. "
            "Leave it EMPTY to switch this source off — nothing is registered then. "
            "Type it like “Ctrl + Alt + Shift + Space”, or click “Change…” and press the "
            "keys. It must differ from the microphone hotkey on the "
            "General page; when one of the two contains the other, the larger one wins. "
            "Press its extra key first: a combination that is already complete fires at once."
        )
        self.sys_hotkey_edit.setAccessibleName("System audio hotkey")
        # Empty is this feature's off switch and its shipped default, so the
        # field a first-time reader meets is a blank box under the label
        # "System audio hotkey:" — which reads as something left unfilled, not
        # as a source that is deliberately off. The tooltip has said so all
        # along, but a tooltip has to be hovered to be found, and nobody hovers
        # a field to learn that its emptiness means something. A placeholder
        # shows exactly while the field is empty, which is exactly when that
        # sentence is the answer.
        self.sys_hotkey_edit.setPlaceholderText("Empty — system audio recording is off")
        # And the way back: switching the source off again meant selecting the
        # combination and deleting it, an affordance nothing on screen offered.
        # The inline clear button appears only while there is text — so it is
        # absent in the off state and reads as "turn this off" in the on one.
        # Same control the two search fields in this window already use.
        self.sys_hotkey_edit.setClearButtonEnabled(True)
        shk.addWidget(self.sys_hotkey_edit, 1)
        sys_pick = QPushButton("Change…")
        sys_pick.setAutoDefault(False)
        sys_pick.setAccessibleName("Change system audio hotkey")
        sys_pick.setToolTip("Records the next key combination you press — no typing needed.")
        sys_pick.clicked.connect(self._pick_system_hotkey)
        shk.addWidget(sys_pick)
        sys_form.addRow(
            make_label_with_info(
                "System audio hotkey:",
                _SYSTEM_AUDIO_NOTE,
                buddy=self.sys_hotkey_edit,
            ),
            sys_hotkey_row,
        )
        # The same inline error style the microphone hotkey carries — plus the
        # clash with that hotkey, which _validate refuses at Save and app.py
        # refuses to register: one chord cannot drive two listeners.
        self._sys_hotkey_error = self._hint("")
        self._sys_hotkey_error.setProperty("role", "error")
        sys_form.addRow("", self._sys_hotkey_error)
        self.sys_hotkey_edit.textChanged.connect(self._refresh_system_hotkey_error)
        # Also on the microphone field: the clash is a property of the pair, so
        # editing either side can clear or cause it.
        self.hotkey_edit.textChanged.connect(self._refresh_system_hotkey_error)
        self.cancel_row.watch("system audio", self.sys_hotkey_edit)
        self.insert_last_row.watch("system audio", self.sys_hotkey_edit)
        self._refresh_system_hotkey_error()

        sys_modes = QWidget()
        smv = QVBoxLayout(sys_modes)
        smv.setContentsMargins(0, 0, 0, 0)
        smv.setSpacing(2)
        self.rb_sys_toggle = QRadioButton("Toggle — press once to start, press again to stop")
        self.rb_sys_toggle.setToolTip(
            "One press starts recording the computer's playback, the next press stops it "
            "and inserts the transcript. The mode for a meeting you record for minutes."
        )
        # Not labelled "push-to-talk" like the microphone's: nobody talks here,
        # the keys are held while the machine plays.
        self.rb_sys_hold = QRadioButton("Hold — record while keys are held")
        self.rb_sys_hold.setToolTip(
            "Recording runs while the full combination is held and stops the moment you "
            "release it — for grabbing a single sentence out of a video."
        )
        sys_mode_group = QButtonGroup(self)
        sys_mode_group.addButton(self.rb_sys_toggle)
        sys_mode_group.addButton(self.rb_sys_hold)
        (
            self.rb_sys_hold
            if self.cfg["system_audio"]["hotkey_mode"] == "hold"
            else self.rb_sys_toggle
        ).setChecked(True)
        smv.addWidget(self.rb_sys_toggle)
        smv.addWidget(self.rb_sys_hold)
        sys_form.addRow("Hotkey mode:", sys_modes)

        sys_device_row = QWidget()
        sdh = QHBoxLayout(sys_device_row)
        sdh.setContentsMargins(0, 0, 0, 0)
        self.sys_device_combo = QComboBox()
        self.sys_device_combo.setToolTip(
            "The loopback/monitor INPUT device that carries what the computer plays — not "
            "the speakers themselves: PortAudio can only record from inputs, so an output "
            "device is never in this list. The devices that look like a loopback capture "
            "come first, each labelled with the output it records and the part of its name "
            "that identified it; the remaining input devices — microphones — follow under "
            "their own heading, in case yours is named differently. “Automatic” is the "
            "default: it picks the best of the first group — on Windows the one of the "
            "output Windows plays through — and refuses the take when that "
            "group is empty rather than recording the room."
        )
        self.sys_device_combo.setAccessibleName("System audio device")
        # The hint says what a take would do, and that depends on the pick.
        self.sys_device_combo.activated.connect(self._refresh_system_audio_hint)
        elastic_combo(self.sys_device_combo)
        let_shrink(self.sys_device_combo)
        sdh.addWidget(self.sys_device_combo, 1)
        sys_refresh = QPushButton("Refresh")
        sys_refresh.setAutoDefault(False)
        sys_refresh.setAccessibleName("Refresh output devices")
        # The order the work happens in, and the platform instruction comes
        # from system_audio_help() — the one wording, in one place, that the
        # hint and the refused-take notification also carry.
        sys_refresh.setToolTip(
            "Re-scan for loopback devices. If the list has none, get one first: "
            + system_audio_help()
            + " Then press this — the new device appears without a restart."
        )
        self._sys_refresh_button = sys_refresh
        sys_refresh.clicked.connect(self._rescan_system_devices)
        sdh.addWidget(sys_refresh)
        sys_form.addRow("Device:", sys_device_row)
        # Not enumerated here, for the reason the microphone list above spells
        # out: PortAudio can stall for hundreds of ms and nothing is on screen
        # yet. Until the Audio page is first opened the dropdown holds only
        # this placeholder and _selected_system_pick() answers from the
        # config, so saving without ever visiting this page writes back the
        # device that is stored instead of "Automatic".
        self.sys_device_combo.addItem(_SYSTEM_AUDIO_AUTO)

        self.sys_max_seconds_spin = DurationSpinBox()
        self.sys_max_seconds_spin.setRange(10, 3600)
        self.sys_max_seconds_spin.setValue(
            self._to_int(self.cfg["system_audio"]["max_seconds"], 900)
        )
        self.sys_max_seconds_spin.setToolTip(
            "Safety cap for one system-audio recording — it stops automatically when the "
            "limit is reached. The default is higher than the microphone's because a "
            "recorded meeting is not a dictation; the whole take is held in memory and "
            "transcribed in one go, so a very long cap costs RAM and a long wait at the end."
        )
        self.sys_max_seconds_spin.setAccessibleName("System audio max recording length")
        sys_form.addRow("Max recording length:", self.sys_max_seconds_spin)
        match_widths(self.max_seconds_spin, self.auto_stop_spin, self.sys_max_seconds_spin)
        self.chk_sys_insert = self._checkbox(
            "Insert the transcript at the cursor",
            self.cfg["system_audio"]["insert_at_cursor"],
            "Off: the transcript of a system-audio recording is copied to the clipboard "
            "instead, for you to paste where it belongs — a recorded meeting is "
            "transcribed minutes later, when the cursor may be in another window. "
            "History keeps it either way.",
        )
        sys_form.addRow("", self.chk_sys_insert)

        # Visible, not a tooltip: on a machine with no loopback device these
        # lines are the only thing between the user and a feature that looks
        # broken — every take would be refused with nothing recorded. Text and
        # visibility are owned by _refresh_system_audio_hint.
        self._sys_audio_warning = StatusLabel()
        self._sys_audio_warning.add_to_form(sys_form)
        self._sys_audio_hint = StatusLabel()
        self._sys_audio_hint.add_to_form(sys_form)
        # An empty hotkey is the off switch, and that decides the tone.
        self.sys_hotkey_edit.textChanged.connect(self._refresh_system_audio_hint)
        layout.addWidget(sys_card)

        layout.addStretch(1)
        return page

    def _build_overlay(self, title: str) -> QWidget:
        page, layout = self._page(title)
        ocfg = self.cfg["overlay"]

        def add_card(name: str) -> QFormLayout:
            box, form = self._card(name)
            # Left, unlike the other pages: most rows here are check boxes over
            # the full width, and the labels start where those do.
            form.setLabelAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
            layout.addWidget(box)
            return form

        form = add_card("Floating icon")
        icon_tip = (
            "A small icon that shows the recording state, and in a wide shape the text as "
            "well. Click it to start or stop, drag it to move it (the position is saved), "
            "right-click it for a menu."
        )
        self.chk_o_enabled = self._checkbox(
            "Show floating microphone icon", ocfg["enabled"], icon_tip
        )
        form.addRow(
            self._with_info(
                self.chk_o_enabled, icon_tip, accessible_name="About the floating icon"
            )
        )
        self.chk_o_on_top = self._checkbox(
            "Keep the icon above all other windows",
            ocfg.get("always_on_top", True),
            "Keeps the icon on top and re-applies that every few seconds — Windows silently takes "
            "the always-on-top state away (explorer restarts, fullscreen apps), which makes the "
            "icon look like it vanished when it is only buried. Turn off to let windows cover it.",
        )
        form.addRow(self.chk_o_on_top)
        self.chk_o_fade = self._checkbox(
            "Fade the icon while idle",
            ocfg.get("fade_when_idle", False),
            "Draws the icon see-through while nothing is happening, so it no longer covers "
            "what is underneath. It turns solid while you record, while a transcript is "
            "being made or shown in it and whenever the pointer is on it.",
        )
        form.addRow(self.chk_o_fade)
        size_row = QWidget()
        sr = QHBoxLayout(size_row)
        sr.setContentsMargins(0, 0, 0, 0)
        sr.setSpacing(8)
        self.icon_size_combo = QComboBox()
        # Its label is not beside it in the row it shares with the button: on
        # Windows a screen reader would get no name from there.
        self.icon_size_combo.setAccessibleName("Icon size")
        for value, label in ICON_SIZES:
            self.icon_size_combo.addItem(label, value)
        # Selected by the size it resolves to, so a hand-edited value shows the
        # size the icon is really drawn at (see overlay.icon_size).
        drawn = icon_size(ocfg.get("size"))
        self.icon_size_combo.setCurrentIndex(
            next(
                (i for i, (value, _label) in enumerate(ICON_SIZES) if icon_size(value) == drawn),
                0,
            )
        )
        self.icon_size_combo.setToolTip(
            "How big the floating icon is drawn. Small leaves more of the screen free, "
            "Large is easier to see and to hit. It stays where you parked it."
        )
        sr.addWidget(self.icon_size_combo)
        sr.addStretch(1)
        self.overlay_reset_button = QPushButton("Reset position")
        self.overlay_reset_button.setAutoDefault(False)
        self.overlay_reset_button.clicked.connect(self._reset_overlay_position)
        self._refresh_overlay_reset_button()
        sr.addWidget(self.overlay_reset_button)
        sr.addWidget(
            InfoButton(
                "The floating icon remembers which monitor you dragged it to across restarts. "
                "Use this if it landed off-screen or on a disconnected monitor. "
                "Applies immediately — no Save needed.",
                accessible_name="About resetting icon position",
                parent=size_row,
            )
        )
        self.icon_shape_row = IconShapeRow(ocfg.get("shape"))
        self.icon_shape_row.add_to_form(form)
        self.icon_text_row = IconTextRow(ocfg, self.icon_shape_row)
        self.icon_text_row.add_to_form(form)
        self.icon_style_row = IconStyleRow(
            ocfg.get("style"), self.icon_size_combo, self.icon_shape_row, self.icon_text_row
        )
        self.icon_style_row.add_to_form(form)
        size_label = QLabel("Icon size:")
        size_label.setBuddy(self.icon_size_combo)
        form.addRow(size_label, size_row)

        form = add_card("Transcript bubble")
        # Neither of the two check boxes says *where* the text appears: "Show
        # the transcript at" owns that, and with it set to the mouse pointer a
        # label promising "next to the icon" describes the wrong place — the
        # more so as the row that overrules it sits directly underneath.
        self.chk_o_preview = self._checkbox(
            "Show the transcribed text after each recording",
            ocfg["show_preview"],
            "After a recording, the text pops up in a small bubble for the display time — "
            "“Show the transcript at” below decides where. With “The floating icon” there, "
            "a wide icon that shows the transcript has the text itself and no bubble opens.",
        )
        form.addRow(self.chk_o_preview)
        self.preview_seconds_spin = QSpinBox()
        self.preview_seconds_spin.setRange(2, 60)
        self.preview_seconds_spin.setSuffix(" s")
        self.preview_seconds_spin.setValue(self._to_int(ocfg["preview_seconds"], 6))
        self.preview_seconds_spin.setToolTip(
            "How long the finished transcript stays visible. In a wide icon, a long one "
            "stays until it has run through."
        )
        form.addRow("Display time:", self.preview_seconds_spin)
        live_preview_tip = (
            "The recognized text while you speak, in the same bubble or in a wide icon: its "
            "most recent sentences. An engine on this PC transcribes in parallel for it, "
            "which works best on a fast machine or with a smaller model. A cloud engine is "
            "sent the recording while you speak, also one you cancel."
        )
        self.chk_o_live = self._checkbox(
            "Live transcript preview while recording",
            ocfg["live_preview"],
            live_preview_tip,
        )
        form.addRow(
            with_beta_badge(
                self.chk_o_live,
                info_tooltip=live_preview_tip,
                info_name="About the live transcript preview",
            )
        )
        self._live_preview_hint = self._hint("")
        form.addRow(self._live_preview_hint)
        self.cloud.mirror_live_text(self.chk_o_live)  # one setting, also on the Engine page
        self.cloud.costs_changed.connect(self._update_live_preview_hint)
        self.cloud_fields.model_combo.currentIndexChanged.connect(self._update_live_preview_hint)
        self._update_live_preview_hint()
        anchor_tip = (
            "Where both transcript previews above are drawn. “The floating icon” keeps "
            "them inside a wide icon that shows the transcript, and beside any other. “The "
            "mouse pointer” follows your pointer across monitors, works even with the floating "
            "icon switched off, lets clicks pass straight through, and obeys “Keep the icon "
            "above all other windows”."
        )
        self.preview_anchor_combo = QComboBox()
        for value, label in PREVIEW_ANCHORS:
            self.preview_anchor_combo.addItem(label, value)
        # Normalized, not raw: a hand-edited value must show the place the
        # bubble will actually appear in (see overlay.preview_anchor).
        self.preview_anchor_combo.setCurrentIndex(
            self.preview_anchor_combo.findData(preview_anchor(ocfg.get("preview_anchor")))
        )
        self.preview_anchor_combo.setToolTip(anchor_tip)
        form.addRow(
            make_label_with_info(
                "Show the transcript at:", anchor_tip, buddy=self.preview_anchor_combo
            ),
            self.preview_anchor_combo,
        )
        self.icon_style_row.show_as_set(
            self.hotkey_edit, self.chk_o_live, self.chk_o_preview, self.preview_seconds_spin
        )

        layout.addStretch(1)
        return page

    def _build_integrations(self, title: str) -> QWidget:
        page, layout = self._page(title)
        icfg = self.cfg["integrations"] if isinstance(self.cfg.data.get("integrations"), dict) else {}

        mute_tip = (
            "Master switch. While you dictate, each ticked app below is sent its "
            "mute keybind so your dictation isn't transmitted into a voice call — "
            "then restored when recording stops. The SAME global keybind must be set "
            "both here and in the target app; for custom entries prefer a modifier "
            "chord or F-key."
        )
        self.chk_mute_enabled = self._checkbox(
            "Mute other apps while recording",
            icfg.get("mute_while_recording", False),
            mute_tip,
        )
        master = self._with_info(
            self.chk_mute_enabled,
            mute_tip,
            accessible_name="About muting other apps",
        )
        self._mute_info = master.findChild(InfoButton)
        layout.addWidget(master)
        self._mute_hint = self._hint("")
        layout.addWidget(self._mute_hint)

        box = QGroupBox("Apps to mute")
        bv = QVBoxLayout(box)
        bv.setSpacing(8)
        self._targets_layout = QVBoxLayout()
        self._targets_layout.setSpacing(8)
        bv.addLayout(self._targets_layout)

        self._target_rows: list[MuteTargetRow] = []
        for target in icfg.get("targets") or []:
            if isinstance(target, dict):
                self._add_target_row(target)
        self.chk_mute_enabled.toggled.connect(self._sync_mute_master)
        self._sync_mute_master()

        add_row = QHBoxLayout()
        add_btn = QPushButton("Add app")
        add_btn.setToolTip(
            "Add an app to mute while recording. The presets come with that "
            "app's documented mute keybind already filled in."
        )
        add_btn.setAutoDefault(False)
        # A menu rather than a blank row: an existing config keeps its own
        # target list on upgrade (a stored list replaces the defaults), so this
        # is the only way the presets reach anyone who is not a fresh install.
        add_menu = QMenu(add_btn)
        preset_actions = []
        for preset in MUTE_PRESETS:
            keys = readable_keys(preset["hotkey"]) or "no default key"
            label = f"{preset['name']} ({keys})"
            action = add_menu.addAction(label)
            preset_actions.append((action, preset["name"], label))
            action.triggered.connect(
                lambda _checked=False, p=preset: self._add_app({
                    "name": p["name"],
                    "enabled": True,
                    "mode": p["mode"],
                    "hotkey": p["hotkey"],
                })
            )
        add_menu.addSeparator()
        custom = add_menu.addAction("Other app…")
        custom.triggered.connect(
            lambda: self._add_app({"name": "", "enabled": True, "mode": "hold", "hotkey": ""})
        )

        def mark_added() -> None:
            # The same app twice is never wanted. Asked on opening: a rename counts.
            listed = {row.name_edit.text().strip().casefold() for row in self._target_rows}
            for action, name, label in preset_actions:
                added = name.casefold() in listed
                action.setEnabled(not added)
                action.setText(f"{label} — added" if added else label)

        add_menu.aboutToShow.connect(mark_added)
        add_btn.setMenu(add_menu)
        self._add_app_button = add_btn
        add_row.addWidget(add_btn)
        add_row.addStretch(1)
        bv.addLayout(add_row)
        layout.addWidget(box)

        layout.addStretch(1)
        return page

    def _add_target_row(self, data: dict) -> MuteTargetRow:
        row = MuteTargetRow(data, self._capture_hotkey, self._remove_target_row)
        self._target_rows.append(row)
        self._targets_layout.addWidget(row)
        row.chk_enabled.toggled.connect(self._sync_mute_master)
        self._watch_edits(row)
        level_form_labels(row)
        self._on_edited()
        return row

    def _add_app(self, data: dict) -> None:
        """"Add app": the new row, in view. It opens only when the app still
        needs something, with the caret in the first field to fill in."""
        previous = self._target_rows[-1].change_button if self._target_rows else self._mute_info
        row = self._add_target_row(data)
        # Qt appends the new row behind the footer's Save. Not tab_after: it
        # would lose its way in the list the mode dropdown keeps for its popup.
        for stop in row.tab_stops():
            QWidget.setTabOrder(previous, stop)
            previous = stop
        self._sync_mute_master()
        field = row.first_empty_field()
        row.set_expanded(field is not None)
        # Shown and laid out on the next event-loop turn otherwise, but the
        # scroll position is worked out from the geometry now.
        row.show()
        QApplication.sendPostedEvents(None, QEvent.Type.LayoutRequest)
        scroll = self.stack.widget(self._page_index["Integrations"]).findChild(QScrollArea)
        if scroll is not None:
            scroll.ensureWidgetVisible(row)
        if field is not None:
            field.setFocus(Qt.FocusReason.OtherFocusReason)

    def _sync_mute_master(self, *_args) -> None:
        """Show what the master switch means for the list: while it is off a
        ticked app does nothing, so the rows step back and the help line says
        so. The list stays editable either way."""
        on = self.chk_mute_enabled.isChecked()
        for row in self._target_rows:
            row.set_active(on)
        ticked = any(row.chk_enabled.isChecked() for row in self._target_rows)
        self._mute_hint.setText(
            "Switched off — the ticked apps are not muted."
            if ticked and not on
            else "Set the same global mute keybind here and in each ticked app below."
        )

    def _remove_target_row(self, row: MuteTargetRow) -> None:
        """Take one app off the mute list, asking first when it holds anything.

        The three other destructive buttons in this window (Clear history…,
        Delete…, Reset to factory settings…) all confirm before acting; this
        one dropped a fully configured app on a single click. The mute keybind
        it carries is normally looked up in that app's own settings, so a
        mis-click cost noticeably more than it looked like, and nothing here
        offers an undo — the row is gone, and Save writes the shortened list.

        A row that is still blank (added from "Other app…" and never filled
        in) has nothing to lose and goes at once: a confirmation there would
        be friction guarding an empty box. That is also why the question names
        the app and its keybind rather than asking about "this entry".
        """
        name = row.name_edit.text().strip()
        keys = row.hotkey_edit.combo().strip()
        if name or keys:
            described = name or "the unnamed app"
            detail = f" ({readable_keys(keys)})" if keys else ""
            confirm = QMessageBox.question(
                self,
                APP_NAME,
                f"Remove {described}{detail} from the apps to mute while recording?",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No,
            )
            if confirm != QMessageBox.StandardButton.Yes:
                return
        if row in self._target_rows:
            place = self._target_rows.index(row)
            self._target_rows.remove(row)
            focused = self.window().focusWidget()
            if focused is not None and row.isAncestorOf(focused):
                # Gone with the row, the focus would be nowhere (WCAG 2.4.3).
                after = self._target_rows[place:place + 1] or self._target_rows[-1:]
                heir = after[0].chk_enabled if after else self._add_app_button
                heir.setFocus(Qt.FocusReason.OtherFocusReason)
        self._targets_layout.removeWidget(row)
        row.deleteLater()
        self._sync_mute_master()
        self._on_edited()

    def _build_assistant(self, title: str) -> QWidget:
        page, layout = self._page(title)
        acfg = self.cfg["assistant"]

        # No master switch of its own up here: there are two profiles below,
        # one per recording source, and each carries its own. A third checkbox
        # over both would be one more state to reason about ("on, but is the
        # microphone one on?") for a feature that is already opt-in twice.
        layout.addWidget(
            self._with_info(
                self._hint("Optional LLM cleanup via any OpenAI-compatible endpoint, e.g. Ollama."),
                "Sends finished transcripts to an OpenAI-compatible /chat/completions API "
                "(Ollama, LM Studio, llama.cpp, OpenWebUI, or a hosted service). "
                "One shared connection drives two independent profiles below: "
                "Microphone dictation and System audio.",
                accessible_name="About Assistant post-processing",
            )
        )

        conn, form = self._card("Connection")
        self.a_url_edit = QLineEdit(acfg["base_url"])
        self.a_url_edit.setToolTip("Base URL of the OpenAI-compatible API, e.g. http://localhost:11434/v1 for Ollama.")
        # A cleared field showed nothing about the shape it expects, and the
        # shape is only checked at Save / Test connection; the tooltip's
        # example needs a hover first. Empty fields only — a saved value is
        # never covered.
        self.a_url_edit.setPlaceholderText("e.g. http://localhost:11434/v1")
        form.addRow("API base URL:", self.a_url_edit)
        self.a_model_edit = QLineEdit(acfg["model"])
        self.a_model_edit.setToolTip("Model name as the endpoint knows it, e.g. llama3.2, qwen2.5:14b or gpt-4o-mini.")
        self.a_model_edit.setPlaceholderText("e.g. llama3.2")
        form.addRow("Model:", self.a_model_edit)
        key_row = QWidget()
        kh = QHBoxLayout(key_row)
        kh.setContentsMargins(0, 0, 0, 0)
        kh.setSpacing(8)
        self.a_key_edit = QLineEdit(acfg["api_key"])
        self.a_key_edit.setEchoMode(QLineEdit.EchoMode.Password)
        self.a_key_edit.setToolTip("Only needed for hosted services. Local Ollama/LM Studio usually run without a key.")
        # The form row's label buddies the row widget, not this field.
        self.a_key_edit.setAccessibleName("API key")
        kh.addWidget(self.a_key_edit, 1)
        # A pasted key could only be checked by pasting it again: a stray
        # space or a key from the wrong account looks exactly like the right
        # one behind the dots, and the first sign was a 401 from the test.
        # Masked again whenever the page is left (see _on_page_changed) — this
        # window gets screenshotted for bug reports.
        self.a_key_show_button = QPushButton(_A_KEY_SHOW_LABEL)
        self.a_key_show_button.setCheckable(True)
        self.a_key_show_button.setAutoDefault(False)
        self._pin_width(self.a_key_show_button, _A_KEY_SHOW_LABEL, _A_KEY_HIDE_LABEL)
        self.a_key_show_button.toggled.connect(self._set_api_key_shown)
        kh.addWidget(self.a_key_show_button)
        form.addRow("API key (optional):", key_row)
        self._set_api_key_shown(False)
        advanced, advanced_form = self._section("Advanced")
        self.a_temp_spin = QDoubleSpinBox()
        self.a_temp_spin.setRange(0.0, 2.0)
        self.a_temp_spin.setSingleStep(0.1)
        self.a_temp_spin.setDecimals(2)
        self.a_temp_spin.setValue(self._to_float(acfg["temperature"], 0.2))
        self.a_temp_spin.setToolTip("Keep low (0.0–0.3) for faithful cleanup; higher values rewrite more freely.")
        self.a_timeout_spin = QSpinBox()
        self.a_timeout_spin.setRange(5, 600)
        self.a_timeout_spin.setSingleStep(10)
        self.a_timeout_spin.setSuffix(" s")
        self.a_timeout_spin.setValue(self._to_int(acfg.get("timeout"), 120))
        self.a_timeout_spin.setToolTip(
            "How long to wait for the endpoint's answer before giving up. The "
            "wait happens after you stop speaking, with the transcript held "
            "back — so a hung endpoint delays every dictation by this much "
            "before the raw text is inserted instead. Raise it for a slow local "
            "model, lower it to fail fast."
        )
        for text, spin in (
            ("Temperature:", self.a_temp_spin),
            ("Request timeout:", self.a_timeout_spin),
        ):
            advanced_form.addRow(text, spin)
            # As wide as the label column of the card's own form, so that the
            # fields stay below one another.
            label = advanced_form.labelForField(spin)
            label.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            label.setMinimumWidth(form.labelForField(key_row).sizeHint().width())

        match_widths(self.a_temp_spin, self.a_timeout_spin)

        def summarize(*_args) -> None:
            advanced.set_summary(
                f"Temperature {self.a_temp_spin.text()} · timeout {self.a_timeout_spin.text()}"
            )

        self.a_temp_spin.valueChanged.connect(summarize)
        self.a_timeout_spin.valueChanged.connect(summarize)
        summarize()
        form.addRow(advanced)

        test_row = QWidget()
        th = QHBoxLayout(test_row)
        th.setContentsMargins(0, 0, 0, 0)
        th.setSpacing(8)
        # Which profile the sample sentence goes through. The button used to
        # test the microphone one unconditionally, so the system-audio profile's
        # model override — the one value the two do not share — was never
        # exercised: a green tick for a model the meeting path would not use,
        # and an override the endpoint does not have failing for the first time
        # after a 15-minute recording.
        self.a_test_source_combo = QComboBox()
        self.a_test_source_combo.addItem("Microphone dictation", SOURCE_MIC)
        self.a_test_source_combo.addItem("System audio", SOURCE_SYSTEM)
        self.a_test_source_combo.setAccessibleName("Profile to test")
        let_shrink(self.a_test_source_combo)  # Cancel joins the row during a test
        self.a_test_source_combo.setToolTip(
            "Which profile the sample sentence goes through. The connection is "
            "shared between the two, the model override and the system prompt "
            "are not — so a green test of one says nothing about the other."
        )
        th.addWidget(self.a_test_source_combo)
        self.a_test_button = QPushButton(_A_TEST_LABEL)
        self.a_test_button.setAutoDefault(False)
        self._pin_width(self.a_test_button, _A_TEST_LABEL, _A_TESTING_LABEL)
        self.a_test_button.setToolTip(
            "Send one short sample sentence to the endpoint above and show what "
            "comes back. Uses the values currently entered — no Save needed — "
            "with the selected profile's model and system prompt, so the reply "
            "shows what that profile would make of a recording. Nothing is "
            "recorded, inserted or written to the history."
        )
        self.a_test_button.clicked.connect(self._test_assistant)
        th.addWidget(self.a_test_button)
        # Every other test and download in this window can be called off; this
        # one held the page for the configured request timeout, which goes up
        # to 600 s. On screen only while a test runs, as in the microphone test.
        self.a_test_cancel_button = QPushButton("Cancel")
        self.a_test_cancel_button.setAutoDefault(False)
        self.a_test_cancel_button.setToolTip(_A_CANCEL_TIP)
        self.a_test_cancel_button.clicked.connect(self._cancel_assistant_test)
        th.addWidget(self.a_test_cancel_button)
        self._show_assistant_cancel(False)
        th.addStretch(1)
        form.addRow("", test_row)
        # Empty while idle: that the test uses unsaved values is in the button's
        # tooltip.
        self.a_test_status = StatusLabel()
        self.a_test_status.add_to_form(form)
        layout.addWidget(conn)

        # One card per recording source. The switch lives in the card whose
        # prompt it turns on — the old page put the microphone's switch at the
        # top, where it now would read as a master over both.
        mic = QGroupBox("Microphone dictation")
        mv = QVBoxLayout(mic)
        self.chk_a_enabled = self._checkbox(
            "Post-process dictated transcripts with the assistant",
            acfg["enabled"],
            "Send the raw transcript of a MICROPHONE recording through the language "
            "model above for cleanup before it is inserted. Off leaves the transcript "
            "exactly as the speech model produced it.",
        )
        mv.addWidget(self.chk_a_enabled)
        self.a_prompt_edit, self.a_prompt_reset_button, instructions = self._add_prompt_editor(
            mv,
            acfg["system_prompt"],
            DEFAULT_ASSISTANT_PROMPT,
            "Assistant system prompt",
            "Instructions for the assistant. The transcript is sent as the user message; "
            "whatever the model returns is inserted instead of the raw transcript.",
        )
        self.a_prompt_reset_button.setAccessibleName("Reset microphone prompt to default")
        layout.addWidget(mic)
        # Only a card with its prompt open takes the height the window has left.
        instructions.toggled.connect(lambda on: layout.setStretchFactor(mic, int(on)))

        sacfg = acfg["system_audio"]
        sys_box = QGroupBox("System audio")
        sysv = QVBoxLayout(sys_box)
        self.chk_a_sys_enabled = self._checkbox(
            "Post-process system-audio transcripts with the assistant",
            sacfg["enabled"],
            "Send the transcript of a SYSTEM AUDIO recording (the second hotkey, "
            "Audio page) through the language model for cleanup before it is inserted. "
            "Independent of the microphone switch above — the connection is shared, "
            "the prompt is not.",
        )
        sysv.addWidget(
            self._with_info(
                self.chk_a_sys_enabled,
                "Applies to transcripts recorded via the system-audio hotkey, never microphone "
                "dictation. Replace the default cleanup prompt under “Instructions” with "
                "whatever output format you want (minutes, action items, summary, translation).",
                accessible_name="About system audio assistant profile",
            )
        )
        # Where the recording ends up, in the card that switches it on. The
        # endpoint itself is configured two cards above, so ticking the box
        # above can start sending recorded meetings to a host set months ago
        # for dictation cleanup — and a system-audio recording is a recording of
        # other people. Resolved from the field rather than from the saved
        # config, so it follows editing before any Save.
        self._a_destination_hint = self._hint("", elastic=True)
        # Plain text, never Qt's AutoText guess: the host comes out of a text
        # field, and a value with a "<" in it would otherwise be rendered as
        # markup (the same reasoning as the History page's transcript rows).
        self._a_destination_hint.setTextFormat(Qt.TextFormat.PlainText)
        sysv.addWidget(self._a_destination_hint)
        self.a_url_edit.textChanged.connect(self._refresh_assistant_destination)
        self.chk_a_sys_enabled.toggled.connect(self._refresh_assistant_destination)
        self._refresh_assistant_destination()
        model_row = QWidget()
        mrh = QHBoxLayout(model_row)
        mrh.setContentsMargins(0, 0, 0, 0)
        mrh.setSpacing(12)  # as between label and field on the other cards
        model_label_widget = QLabel("Model override:")
        mrh.addWidget(model_label_widget)
        self.a_sys_model_edit = QLineEdit(str(sacfg["model"] or ""))
        self.a_sys_model_edit.setPlaceholderText("empty = the model from Connection above")
        self.a_sys_model_edit.setToolTip(
            "Optional: a different model for this profile only, as the endpoint knows it "
            "(e.g. a larger one for minutes of a meeting). Leave it EMPTY to use the "
            "model from the Connection card above — one endpoint usually serves one model."
        )
        self.a_sys_model_edit.setAccessibleName("System audio model override")
        model_label_widget.setBuddy(self.a_sys_model_edit)
        mrh.addWidget(self.a_sys_model_edit, 1)
        sysv.addWidget(model_row)
        (
            self.a_sys_prompt_edit,
            self.a_sys_prompt_reset_button,
            sys_instructions,
        ) = self._add_prompt_editor(
            sysv,
            sacfg["system_prompt"],
            DEFAULT_SYSTEM_AUDIO_PROMPT,
            "System audio system prompt",
            "Instructions for this profile. The transcript of the recorded playback is "
            "sent as the user message; whatever the model returns is inserted instead "
            "of the raw transcript.",
        )
        self.a_sys_prompt_reset_button.setAccessibleName("Reset system audio prompt to default")
        layout.addWidget(sys_box)
        sys_instructions.toggled.connect(lambda on: layout.setStretchFactor(sys_box, int(on)))

        layout.addStretch(0)
        return page

    def _add_prompt_editor(
        self,
        layout: QVBoxLayout,
        text: str,
        default: str,
        name: str,
        tip: str,
    ) -> tuple[QPlainTextEdit, QPushButton, Collapsible]:
        """A folded "Instructions" section: a system-prompt box with its "Reset
        to default…" button below, and whether the prompt was changed as summary.

        Both assistant profiles get the identical set, and the reset carries a
        confirmation step that was a deliberate fix (see `_reset_prompt`) — one
        builder keeps that behaviour from being half-copied into the second
        card. Returns (edit, button, section) so the caller can name them.
        """
        section = Collapsible("Instructions")
        content = QVBoxLayout(section.content)
        content.setContentsMargins(0, 0, 0, 0)
        content.setSpacing(6)
        edit = QPlainTextEdit(text)
        edit.setToolTip(tip)
        edit.setAccessibleName(name)
        # The whole default prompt: at the window's default width two or three
        # of its lines wrap, and the box's padding takes most of another one.
        edit.setMinimumHeight(text_rows_height(edit, default.count("\n") + 5))
        content.addWidget(edit)
        reset = QPushButton(_A_PROMPT_RESET_LABEL)
        reset.setAutoDefault(False)
        reset.setToolTip(
            "Replace the prompt above with the built-in default for this profile. "
            "Asks first if you have edited it — the replacement cannot be undone."
        )
        # A lambda, not the bound method: `clicked` would hand its `checked`
        # argument to the first parameter, and this way the three arguments are
        # visible at the call site.
        reset.clicked.connect(lambda: self._reset_prompt(edit, default, reset))
        content.addWidget(reset, 0, Qt.AlignmentFlag.AlignRight)

        def summarize() -> None:
            # An empty box counts as the default: that is what runs then.
            current = edit.toPlainText().strip()
            section.set_summary("Default" if current in ("", default.strip()) else "Customized")

        edit.textChanged.connect(summarize)
        summarize()
        layout.addWidget(section)
        return edit, reset, section

    def _set_api_key_shown(self, shown: bool) -> None:
        """Show the API key in clear text or mask it again, and keep the
        toggle's label, check state, tooltip and accessible name in step.

        Called by the toggle itself and by every page change, so the key never
        stays readable on a page nobody is looking at.
        """
        button = self.a_key_show_button
        if button.isChecked() != shown:
            button.blockSignals(True)
            button.setChecked(shown)
            button.blockSignals(False)
        self.a_key_edit.setEchoMode(
            QLineEdit.EchoMode.Normal if shown else QLineEdit.EchoMode.Password
        )
        button.setText(_A_KEY_HIDE_LABEL if shown else _A_KEY_SHOW_LABEL)
        button.setAccessibleName("Hide the API key" if shown else "Show the API key")
        button.setToolTip(
            "Mask the key again."
            if shown
            else "Show the key in clear text to check what was pasted — it is "
            "masked again when you leave this page."
        )

    def _refresh_assistant_destination(self, *_args) -> None:
        """Re-render the System audio card's "sent to …" line.

        Runs on every keystroke in the base-URL field and on the profile's own
        switch, because the sentence is about what is on screen: whoever ticks
        that box has to be able to read where the recording goes without
        saving first.

        Never hidden and never greyed out while the profile is off — off is
        exactly the state the decision gets made in, and a disclosure that
        appears only after the tick is one the tick could not use. The tense
        carries the state instead ("Switched on, this sends …"). The sentence
        also goes on the checkbox's accessible description: a sibling label is
        not announced with the widget it belongs to, and this one belongs to
        that switch.
        """
        text = self._endpoint_destination(
            self.a_url_edit.text(), enabled=self.chk_a_sys_enabled.isChecked()
        )
        self._a_destination_hint.setText(text)
        self.chk_a_sys_enabled.setAccessibleDescription(text)

    @staticmethod
    def _endpoint_destination(url: str, *, enabled: bool) -> str:
        """Where a system-audio transcript would go, as the finished sentence
        the System audio card shows.

        The defaults are safe — `assistant.system_audio.enabled` ships off —
        but the consequence of switching it on is invisible at the switch: the
        endpoint is named on the Connection card above, so a base URL entered
        months ago for dictation cleanup quietly becomes the destination for a
        recording of other people. This is that disclosure, in the card where
        the tick happens.

        Only the host is ever rendered, never the URL and never the key: a base
        URL may carry credentials in its userinfo, and this label sits in a
        window people screenshot.

        The loopback test is `assistant._warn_if_key_travels_in_clear`'s, down
        to the `localhost` suffix rule and the IP literal — the same question
        decides there whether the API key leaves this machine and here whether
        the recording does, and two differently-wrong copies of it would be
        worse than one. Static so the wording is testable without a window, and
        it never raises: a URL that cannot be read gets a neutral sentence,
        never a claim about where the audio goes.
        """
        import ipaddress
        from urllib.parse import urlparse

        text = str(url or "").strip()
        parsed, host = None, ""
        if text:
            try:
                parsed = urlparse(text)
                host = (parsed.hostname or "").lower()
            except ValueError:
                # An unclosed IPv6 literal or a non-numeric port: urlsplit and
                # .hostname raise, and this must not be what breaks the page.
                parsed, host = None, ""
        if not text:
            return (
                "No API base URL is set on the Connection card above, so there is "
                "nowhere for a transcript to go yet."
            )
        if not host:
            return (
                "The API base URL on the Connection card above names no host, so this "
                "cannot say where a transcript would go — check it before switching "
                "this on."
            )
        loopback = host == "localhost" or host.endswith(".localhost")
        if not loopback:
            try:
                loopback = ipaddress.ip_address(host).is_loopback
            except ValueError:
                loopback = False  # a hostname, not a literal address
        lead = (
            "The transcript of every recording is sent to"
            if enabled
            else "Switched on, this sends the transcript of every recording to"
        )
        if loopback:
            return f"{lead} “{host}” — it stays on this computer."
        note = (
            f"{lead} “{host}”, which is not this computer — a recording of other "
            "people then leaves this machine."
        )
        if parsed is not None and parsed.scheme.lower() == "http":
            # The wire the API key travels on as well; assistant logs that once
            # (_warn_if_key_travels_in_clear), and a log file is not where the
            # person ticking this box is looking.
            note += " The connection is plain http, so it travels unencrypted."
        return note

    def _sync_recording_controls(self, *_args) -> None:
        """"Keep recordings for" follows the history checkbox: with the
        history off no recording is kept at all."""
        self.recording_days_spin.setEnabled(self.chk_history_enabled.isChecked())

    def _sync_history_summary(self, *_args) -> None:
        """What the folded "History settings" say: the values in the fields,
        saved or not."""
        if not self.chk_history_enabled.isChecked():
            self.history_settings.set_summary("Off")
            return
        count, days = self.history_max_spin.value(), self.history_days_spin.value()
        recordings = self.recording_days_spin.value()
        parts = ["On", f"{count} transcripts"]
        if days:
            parts.append(f"deleted after {days}{_days_suffix(days)}")
        parts.append(f"recordings {recordings}{_days_suffix(recordings)}")
        self.history_settings.set_summary(" · ".join(parts))

    def _build_history(self, title: str) -> QWidget:
        page, layout = self._still_page()

        # Folded: set once, while the transcripts are what the page is opened for.
        top = QFrame()
        top.setProperty("card", "row")
        top_layout = QVBoxLayout(top)
        top_layout.setContentsMargins(8, 4, 8, 4)
        self.history_settings = Collapsible("History settings")
        top_layout.addWidget(self.history_settings)
        form = QFormLayout(self.history_settings.content)
        form.setContentsMargins(18, 2, 4, 8)
        form.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.ExpandingFieldsGrow)
        form.setLabelAlignment(Qt.AlignmentFlag.AlignRight)
        form.setHorizontalSpacing(12)
        form.setVerticalSpacing(8)
        self.chk_history_enabled = self._checkbox(
            "Keep a history of transcribed text",
            self.cfg["history_enabled"],
            "Store the transcribed text locally so you can copy it again here, and the "
            "audio of each take for the days set below, so it can be played and "
            "transcribed again. Turn off to stop storing new transcripts and recordings; "
            "existing ones stay until cleared or, for recordings, until they expire.",
        )
        form.addRow("", self.chk_history_enabled)
        self.history_max_spin = QSpinBox()
        self.history_max_spin.setRange(10, 5000)
        self.history_max_spin.setSingleStep(10)
        self.history_max_spin.setValue(self._to_int(self.cfg["history_max"], 200))
        self.history_max_spin.setToolTip(
            "How many of the most recent transcripts to keep. Older ones are deleted: a "
            "lower number takes effect when you apply it, and then with every new transcript."
        )
        form.addRow("Transcripts to keep:", self.history_max_spin)
        self.history_days_spin = QSpinBox()
        self.history_days_spin.setRange(0, 3650)
        self.history_days_spin.setSpecialValueText("Never")
        self.history_days_spin.setValue(self._to_int(self.cfg["history_days"], 0))
        self.history_days_spin.setToolTip(
            "Delete transcripts automatically once they are this many days old — for "
            "dictations that should not stay on this computer. “Never” keeps them until "
            "“Transcripts to keep” drops the oldest. Takes effect when you apply it, and "
            "then hourly while the app runs."
        )
        form.addRow("Delete transcripts after:", self.history_days_spin)
        self.recording_days_spin = QSpinBox()
        self.recording_days_spin.setRange(MIN_RETENTION_DAYS, MAX_RETENTION_DAYS)
        self.recording_days_spin.setValue(
            clamp_retention_days(self.cfg["recording_retention_days"])
        )
        self.recording_days_spin.setToolTip(
            "The audio of each take is kept so it can be played and transcribed again "
            "here, then deleted automatically. Only while the history is on."
        )
        form.addRow("Keep recordings for:", self.recording_days_spin)
        self.chk_auto_retry = self._checkbox(
            "Retry a failed transcription once automatically",
            self.cfg["transcription_auto_retry"],
            "When a transcription fails, unload the model and try once more before "
            "reporting it as failed.",
        )
        form.addRow("", self.chk_auto_retry)
        self.chk_history_enabled.toggled.connect(self._sync_recording_controls)
        self._sync_recording_controls()
        stored = self._hint("Stored on this computer only.")
        stored.setWordWrap(False)  # its size hint reserves a second line
        form.addRow("", stored)
        spins = (self.history_max_spin, self.history_days_spin, self.recording_days_spin)
        for spin in spins[1:]:
            spin.setSuffix(_days_suffix(2))  # the longer one, for the width
        match_widths(*spins)
        for spin in spins[1:]:
            spin.valueChanged.connect(
                lambda days, spin=spin: spin.setSuffix(_days_suffix(days))
            )
            spin.setSuffix(_days_suffix(spin.value()))
        for spin in spins:
            spin.valueChanged.connect(self._sync_history_summary)
        self.chk_history_enabled.toggled.connect(self._sync_history_summary)
        self._sync_history_summary()
        layout.addWidget(top)

        # Find a transcript. Up to `history_max` (5000) entries are kept and 300
        # are rendered — scrolling for the one dictation you remember a few words
        # from is the only way to get at it otherwise.
        find_row = QWidget()
        fh = QHBoxLayout(find_row)
        fh.setContentsMargins(0, 0, 0, 0)
        fh.setSpacing(8)
        self.history_filter_edit = QLineEdit()
        self.history_filter_edit.setPlaceholderText("Search transcripts or a date…  (Ctrl+F)")
        self.history_filter_edit.setClearButtonEnabled(True)
        self._add_search_icon(self.history_filter_edit)
        # No form-row label to borrow a name from — see the progress bars.
        self.history_filter_edit.setAccessibleName("Search transcripts")
        self.history_filter_edit.setToolTip(
            "Show only transcripts containing these words (in any order, "
            "upper/lower case ignored). A term made of digits, “-” and “:” "
            "also matches the date and time of each row, so “2026-09-05” finds that "
            "day's dictations, as do “today” and “yesterday”. Words in \"quotes\" are found as one "
            "phrase, and a “-” in front of a word or phrase leaves out the "
            "transcripts that contain it. Ctrl+F puts the caret here from "
            "anywhere on this page. Esc (or the clear button) empties the field "
            "to show all of them again."
        )
        self.history_filter_edit.textChanged.connect(self._on_history_filter_changed)
        # The list filters as you type, so Enter has nothing left to do here —
        # except reach the dialog's default button, which is Save: pressing it
        # after a search term saved every setting and closed the main window.
        keep_return_in_field(self.history_filter_edit)
        # Escape had the same problem one key over: the search-box gesture for
        # "clear the term" reached the dialog's reject() and closed the main
        # window, page and search with it (or raised the unsaved-changes
        # prompt). Now the first press clears, and only a press on an empty
        # field still reaches reject().
        clear_on_escape(self.history_filter_edit)
        fh.addWidget(self.history_filter_edit, 1)
        self.history_count_label = self._hint("")
        self.history_count_label.setWordWrap(False)  # three lines would push the list down
        fh.addWidget(self.history_count_label)
        layout.addWidget(find_row)

        # Scrollable list of past transcripts, rendered lazily on first view.
        self._history_scroll = QScrollArea()
        self._history_scroll.setObjectName("historyList")
        self._history_scroll.setWidgetResizable(True)
        self._history_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        # Two rows: more would squeeze the open settings above in the smallest window.
        self._history_scroll.setMinimumHeight(120)
        # A Tab stop of its own, like the page around it (see _page).
        self._history_scroll.setAccessibleName("Transcripts")
        self._history_inner = _HistoryList()
        self._history_layout = QVBoxLayout(self._history_inner)
        self._history_layout.setContentsMargins(0, 2, 0, 2)
        self._history_layout.setSpacing(6)
        self._history_layout.addStretch(1)
        self._history_scroll.setWidget(self._history_inner)
        self._history_rendered = False
        self._history_day: tuple = ()  # the day the list was made for
        self._history_query = ""  # and the search
        self._history_page = page
        page.installEventFilter(self)  # shown, hidden, activated
        # (Retry or Transcribe again button, Delete… button, take id, row
        # name, retranscribe?) per rendered row with a kept recording, so a
        # state change can flip them (_sync_retry_buttons).
        self._retry_buttons: list[tuple[QPushButton, QPushButton, str, str, bool]] = []
        # (Play button, take id, row name, tooltip detail) per rendered row
        # with a kept recording, and the take playing right now
        # (_toggle_playback).
        self._play_buttons: list[tuple[QPushButton, str, str, str]] = []
        self._playing_take: str | None = None
        # The kept take the app is transcribing right now, as of the last
        # render (_refresh_history) — its row says "Transcribing…".
        self._transcribing_take: str | None = None
        # The rendered rows, top to bottom, each with what it shows: its entry
        # and whether that is the take being transcribed.
        self._history_shown: list[tuple[_HistoryRow, tuple[dict, bool]]] = []
        # Whether listing the kept recordings has failed and been logged — the
        # page re-renders on every keystroke in the search field.
        self._failed_takes_logged = False
        layout.addWidget(self._history_scroll, 1)

        bottom = QHBoxLayout()
        refresh = QPushButton("Refresh")
        refresh.setToolTip("Reload the list — useful if you recorded something while this window was open.")
        # Not _refresh_history directly: a reload that finds nothing new
        # re-renders the very same rows, so the button looked dead in exactly
        # the normal case — the trap both Audio-page Refresh buttons avoid.
        self._history_refresh_button = refresh
        refresh.clicked.connect(self._reload_history)
        bottom.addWidget(refresh)
        # Exports exactly what the list shows, so the search field doubles as
        # the filter for the export.
        self.history_export_button = QPushButton("Export…")
        self.history_export_button.clicked.connect(self._export_history)
        bottom.addWidget(self.history_export_button)
        # The same set, one keystroke away instead of through a file: a
        # searched-down handful of transcripts usually wants to land in a mail
        # or a note, and until now that meant Export… → pick a folder → name a
        # file → open it → copy from there, or the per-row Copy button once per
        # transcript.
        self.history_copy_all_button = QPushButton("Copy all")
        self.history_copy_all_button.clicked.connect(self._copy_all_history)
        bottom.addWidget(self.history_copy_all_button)
        # Disabled until the first render says there is something to write —
        # the page builds before the list is rendered (it is lazy). Set after
        # both buttons exist, because it labels and enables them together.
        self._set_history_export([], "")
        self.history_file_button = QPushButton("Transcribe a file…")
        self.history_file_button.clicked.connect(self._transcribe_file)
        bottom.addWidget(self.history_file_button)
        bottom.addStretch(1)
        # Enabled state is set by _refresh_history, which always runs before this
        # page can be reached (lazy first render): clicking it on an empty
        # history used to do nothing at all, which reads as a broken button.
        self.history_clear_button = QPushButton("Clear history…")
        self.history_clear_button.setProperty("destructive", True)
        self.history_clear_button.setToolTip("Permanently delete every stored transcript.")
        self.history_clear_button.clicked.connect(self._clear_history)
        bottom.addWidget(self.history_clear_button)
        layout.addLayout(bottom)
        # Where the last export went. "Exported ✓" on the button is gone after
        # a second and never named the file — and the file is the whole point
        # of an export. Hidden until an export succeeds; selectable, so the
        # path can be pasted into Explorer or a mail.
        self.history_export_status = self._hint("", elastic=True, selectable=True)
        self.history_export_status.setTextFormat(Qt.TextFormat.PlainText)
        self.history_export_status.hide()
        layout.addWidget(self.history_export_status)

        # Ctrl+F, the key everyone reaches for when they want to find
        # something. The Help page has had it since its find field existed and
        # already assumes this page owns the same key; without it the search
        # field could only be reached by mouse, and it sits above a scroll area
        # a long history has already scrolled past. Owned by this page, and Qt
        # offers a key only while its owner is visible: it works from anywhere
        # in the window — switching pages leaves the focus in the sidebar —
        # while History is shown, and never competes with Help's own search.
        find_shortcut = QShortcut(QKeySequence(QKeySequence.StandardKey.Find), page)
        find_shortcut.activated.connect(self._focus_history_filter)
        # F5 reloads the list, as it does in every browser and file manager —
        # the page does not follow the history file while it is open, and a
        # dictation made in the meantime was otherwise one trip to the bottom
        # of a long list away. Owned by the page like Ctrl+F, and named on the
        # button it presses.
        self.history_refresh_shortcut = QShortcut(
            QKeySequence(QKeySequence.StandardKey.Refresh), page
        )
        self.history_refresh_shortcut.activated.connect(self._reload_history)
        refresh_keys = self.history_refresh_shortcut.key().toString(
            QKeySequence.SequenceFormat.NativeText
        )
        if refresh_keys:
            refresh.setToolTip(f"{refresh.toolTip()} Shortcut: {refresh_keys}.")

        return page

    def _reload_history(self) -> None:
        """Re-render the History list from the file and confirm it on the
        Refresh button (see `_rescan_devices` for why the button says so). No
        tick over a file that could not be read — the page names the failure,
        and "Read failed" follows the Copy buttons' "Copy failed"."""
        readable = self._refresh_history()
        self._flash_button(
            self._history_refresh_button, "Reloaded ✓" if readable else "Read failed", "Refresh"
        )

    def _update_history_days(self) -> None:
        """Say anew which rows are from today, and come back at the next
        midnight while the page is on screen.

        Same way as `HomePage._update_stamps`, for the same reasons: only the
        labels change, and showing the page or activating the window asks as
        well, because the timer stands still while the computer sleeps. A list
        filtered by "today" is a different one the next day."""
        for row, _shown in self._history_shown:
            row.show_day()
        # Not asked of the rows: a search that found none has none to ask.
        stale = self._history_day != time.localtime(time.time())[:3]
        if stale and self.history_filter_edit.text().strip():
            self.history_changed()
        if not self._history_page.isVisible():
            return
        now = time.time()
        wait = max(0.0, next_midnight(now) - now)
        self._history_midnight_timer.start(int(wait * 1000) + 1000)

    def eventFilter(self, obj, event) -> bool:  # noqa: N802 (Qt naming)
        if obj is self._history_page:
            if event.type() in (QEvent.Type.Show, QEvent.Type.WindowActivate):
                self._update_history_days()
            elif event.type() == QEvent.Type.Hide:
                self._history_midnight_timer.stop()
        return super().eventFilter(obj, event)

    def _focus_history_filter(self) -> None:
        """Put the caret in the search field and select what is in it, so
        Ctrl+F twice in a row replaces the old term instead of appending to
        it — the Help page's find field behaves the same way."""
        self.history_filter_edit.setFocus()
        self.history_filter_edit.selectAll()

    def _build_help(self, title: str) -> QWidget:
        from . import help_content

        page, layout = self._still_page()

        # Find in page + compact topic jump toolbar pinned above the document.
        find_row = QWidget()
        fh = QHBoxLayout(find_row)
        fh.setContentsMargins(0, 0, 0, 0)
        fh.setSpacing(8)
        self.help_find_edit = QLineEdit()
        self.help_find_edit.setPlaceholderText("Find in help…  (Ctrl+F)")
        self.help_find_edit.setClearButtonEnabled(True)
        self._add_search_icon(self.help_find_edit)
        # No form-row label to borrow a name from — same as the History search.
        self.help_find_edit.setAccessibleName("Find in help")
        self.help_find_edit.setToolTip(
            "Jump to the next place these words appear. Enter finds the next "
            "match, Previous and Next (F3 / Shift+F3) step through them, and the "
            "search wraps around at the end of the page; the line beside the "
            "buttons says which match is selected and how many there are. Esc "
            "clears the field."
        )
        # Typing restarts from the top, so the first match is reached while
        # still typing; Enter and Previous / Next step on from wherever that landed.
        self.help_find_edit.textChanged.connect(self._on_help_find_changed)
        # Not returnPressed: QLineEdit ignores the key after emitting it, so
        # Enter stepped to the next match *and* fell through to Save, closing
        # the window the tooltip had just promised a search in.
        keep_return_in_field(self.help_find_edit, self._find_in_help)
        # …and Esc clears the term (dropping its highlight) instead of closing
        # the window — see the History search, which has the same guard.
        clear_on_escape(self.help_find_edit)
        fh.addWidget(self.help_find_edit, 2)
        # Tooltips are not set here: _set_help_find_enabled owns them, because
        # what these buttons say depends on whether there is a term to step
        # through (it runs at the end of this method and on every keystroke).
        self.help_find_prev = QPushButton("Previous")
        self.help_find_prev.setAutoDefault(False)
        self.help_find_prev.clicked.connect(lambda: self._find_in_help(backwards=True))
        fh.addWidget(self.help_find_prev)
        self.help_find_next = QPushButton("Next")
        self.help_find_next.setAutoDefault(False)
        self.help_find_next.clicked.connect(lambda: self._find_in_help())
        fh.addWidget(self.help_find_next)
        # Hidden while empty so help_find_edit keeps full horizontal width.
        self.help_find_status = self._hint("", elastic=True)
        self.help_find_status.setVisible(False)
        fh.addWidget(self.help_find_status)
        self.help_topic_combo = QComboBox()
        self.help_topic_combo.addItem("Jump to topic…", "")
        for topic_id, topic_label in help_content.help_topic_choices():
            self.help_topic_combo.addItem(topic_label, topic_id)
        elastic_combo(self.help_topic_combo, min_chars=16)
        self.help_topic_combo.setToolTip("Jump directly to a help topic")
        self.help_topic_combo.setAccessibleName("Jump to help topic")
        self.help_topic_combo.activated.connect(self._on_help_topic_selected)
        fh.addWidget(self.help_topic_combo, 1)
        layout.addWidget(find_row)

        browser = QTextBrowser()
        browser.setOpenExternalLinks(True)  # http(s) links → default browser
        browser.setAccessibleName("Help and troubleshooting")
        self._help_browser = browser
        self._render_help()
        layout.addWidget(browser, 1)

        # Ctrl+F is owned by this page, like the History page's: it works from
        # anywhere in the window, the sidebar included, but only while Help is
        # shown, so the two searches never compete for the key.
        find_shortcut = QShortcut(QKeySequence(QKeySequence.StandardKey.Find), page)
        find_shortcut.activated.connect(self._focus_help_find)
        # F3 / Shift+F3 — the keys that step through matches in every editor
        # and browser. Enter in the find field already steps, but only while
        # the caret is still in it: reading a hit means clicking into the
        # document or scrolling it, and from there the only way on was the
        # mouse, back up to "Next". Owned by the page like Ctrl+F above.
        for standard, backwards in (
            (QKeySequence.StandardKey.FindNext, False),
            (QKeySequence.StandardKey.FindPrevious, True),
        ):
            step = QShortcut(QKeySequence(standard), page)
            step.activated.connect(
                lambda back=backwards: self._step_help_find(backwards=back)
            )
        self._set_help_find_enabled("")
        return page

    def _focus_help_find(self) -> None:
        """Put the caret in the find field and select what is in it, so Ctrl+F
        twice in a row replaces the old term instead of appending to it."""
        self.help_find_edit.setFocus()
        self.help_find_edit.selectAll()

    def _step_help_find(self, *, backwards: bool) -> None:
        """F3 / Shift+F3: go to the next (or previous) match.

        With no term entered yet the caret goes into the find field instead of
        the key doing nothing at all. A keystroke that silently does nothing is
        indistinguishable from one the window never received — the same reason
        the step buttons are disabled with a tooltip rather than left looking
        clickable — and the field is where the term has to be typed anyway.
        """
        if not self.help_find_edit.text().strip():
            self._focus_help_find()
            return
        self._find_in_help(backwards=backwards)

    def _set_help_find_enabled(self, text: str) -> None:
        """Enable the step buttons only while there is a term to step through,
        and say why when there isn't.

        Same contract as the history export and the overlay position reset: a
        greyed-out button whose tooltip still describes what it would do reads
        as broken rather than as waiting for something.
        """
        has_term = bool(text)
        for button, which in ((self.help_find_prev, "previous"), (self.help_find_next, "next")):
            button.setEnabled(has_term)
            button.setToolTip(
                f"Go to the {which} match."
                if has_term
                else "Type what you are looking for in the field on the left first — "
                "there is nothing to step through yet."
            )

    def _on_help_find_changed(self, text: str) -> None:
        """Search from the top of the document on every keystroke.

        Find-as-you-type: restarting at the top means the term always resolves
        to the *first* match rather than to whatever follows the previous
        cursor, so a search never appears to fail just because the reader had
        scrolled past the only occurrence.
        """
        self._set_help_find_enabled(text.strip())
        self._set_help_find_status("")
        if not text.strip():
            # Drop the highlight of the term that was just deleted.
            cursor = self._help_browser.textCursor()
            cursor.clearSelection()
            self._help_browser.setTextCursor(cursor)
            return
        self._find_in_help(from_start=True)

    def _find_in_help(self, *, backwards: bool = False, from_start: bool = False) -> None:
        """Move to the next (or previous) occurrence of the find term.

        Wraps around rather than stopping at the end: the document is one long
        page of topics, and a reader who started in the middle of it would
        otherwise be told "not found" about a word that is plainly there. Only
        a term that is missing from the whole document says so.
        """
        term = self.help_find_edit.text().strip()
        if not term:
            self._set_help_find_status("")
            return
        flags = QTextDocument.FindFlag.FindBackward if backwards else QTextDocument.FindFlag(0)
        if from_start:
            self._move_help_cursor(to_end=backwards)
        if self._help_browser.find(term, flags):
            self._set_help_find_status(self._help_match_text(term))
            return
        # Nothing left in this direction — try again from the other end.
        self._move_help_cursor(to_end=backwards)
        if self._help_browser.find(term, flags):
            self._set_help_find_status(f"Wrapped around — {self._help_match_text(term).lower()}")
            return
        self._set_help_find_status("Not found")

    def _help_match_text(self, term: str) -> str:
        """Where the selected match sits among all of them: "Match 2 of 5".

        A hit on its own said nothing about how many more there were — a reader
        had to keep pressing Next until "Wrapped around" to learn that a term
        occurs once, or forty times. Counted with the document's own find and
        the browser's default flags, so it is exactly the set Next and Previous
        step through (case ignored, same overlaps). Falls back to the bare
        total should the selection ever not be one of them.
        """
        document = self._help_browser.document()
        current = self._help_browser.textCursor().selectionStart()
        cursor = QTextCursor(document)
        total = position = 0
        while True:
            cursor = document.find(term, cursor)
            if cursor.isNull():
                break
            total += 1
            if cursor.selectionStart() == current:
                position = total
        if position:
            return f"Match {position} of {total}"
        return f"{total} match{'es' if total != 1 else ''}"

    def _set_help_find_status(self, text: str) -> None:
        """Show the find outcome beside the field and voice it on the field.

        Focus stays in the find field while the user types and presses Enter,
        and a sibling label is never read out — "Not found" would reach no
        screen reader. The field's accessible description is the channel the
        window already uses for a field's status (see the replacements box).
        """
        self.help_find_status.setText(text)
        self.help_find_status.setVisible(bool(text))
        self.help_find_edit.setAccessibleDescription(text)

    def _on_help_topic_selected(self, index: int) -> None:
        topic_id = self.help_topic_combo.itemData(index)
        if topic_id:
            self._help_browser.scrollToAnchor(str(topic_id))

    def _jump_to_help_topic(self, topic_id: str) -> None:
        """Scroll the Help document to `topic_id` and sync the topic dropdown."""
        self._help_browser.scrollToAnchor(topic_id)
        combo = getattr(self, "help_topic_combo", None)
        if combo is not None:
            row = combo.findData(topic_id)
            if row >= 0:
                blocked = combo.blockSignals(True)
                try:
                    combo.setCurrentIndex(row)
                finally:
                    combo.blockSignals(blocked)

    def _move_help_cursor(self, *, to_end: bool) -> None:
        """Park the browser's cursor at one end of the document, selection
        cleared, so the next find() starts from there."""
        cursor = self._help_browser.textCursor()
        cursor.movePosition(
            QTextCursor.MoveOperation.End if to_end else QTextCursor.MoveOperation.Start
        )
        self._help_browser.setTextCursor(cursor)

    def _render_help(self) -> None:
        """(Re-)render the Help page. The document's default style sheet is
        baked into the rendered HTML, so a theme change needs both set again."""
        from . import help_content

        self._help_browser.document().setDefaultStyleSheet(self._help_stylesheet())
        self._help_browser.setHtml(help_content.help_html())
        # setHtml replaces the document, so any match highlighted in the old
        # one is gone — a stale "Not found"/"Wrapped around" beside an empty
        # selection would describe a search that no longer exists.
        if getattr(self, "help_find_status", None) is not None:
            self._set_help_find_status("")

    def _on_color_scheme_changed(self, *_args) -> None:
        """The OS switched between light and dark: repaint everything this
        window drew in code with the old palette. theme.py has already swapped
        the application palette and style sheet by the time this runs."""
        from .theme import ACCENT, tokens

        colors = tokens()
        try:
            self._refresh_brand_logo()
            for title, row in self._nav_row.items():
                glyph = _NAV_GLYPHS.get(title)
                item = self.nav.item(row)
                if glyph and item is not None:
                    item.setIcon(
                        glyph_icon(glyph, colors["muted"], colors["accent_text"], size=18)
                    )
            for action in self._search_actions:
                action.setIcon(glyph_icon("search", colors["muted"], size=16))
            home = getattr(self, "home", None) or getattr(self, "home_page", None)
            if home is not None:
                if hasattr(home, "recolor_icons"):
                    home.recolor_icons()
                elif hasattr(home, "restyle_icons"):
                    home.restyle_icons(colors["muted"], ACCENT)
            tray = getattr(self.app, "tray", None)
            if tray is not None and hasattr(tray, "refresh_theme"):
                tray.refresh_theme()
            for info_btn in self.findChildren(InfoButton):
                info_btn.recolor()
            self.repo_button.setIcon(
                glyph_icon("link", colors["muted"], active_color=ACCENT, size=16)
            )
            self.releases_button.setIcon(
                glyph_icon("download", colors["muted"], active_color=ACCENT, size=16)
            )
            self._render_help()
        except Exception:
            log.debug("could not restyle the theme-dependent visuals", exc_info=True)

    @staticmethod
    def _help_stylesheet() -> str:
        """Theme-aware stylesheet for the Help browser: accent links, category
        headings and badges, clean dividers and readable inline code."""
        from .theme import is_dark, tokens

        t = tokens()
        code_bg = "#2b2e37" if is_dark() else "#e8ebf2"
        # accent_text, not ACCENT: a link is a label, and the brand accent sits
        # at 4.28:1 (light) / 3.76:1 (dark) on the browser's background.
        return (
            f"body {{ color: {t['text']}; }}"
            f"a {{ color: {t['accent_text']}; text-decoration: none; }}"
            f"h2 {{ color: {t['accent_text']}; margin-top: 14px; margin-bottom: 6px; }}"
            f"h3 {{ margin-top: 12px; margin-bottom: 4px; }}"
            f"h3 small {{ background-color: {t['accent_soft']}; color: {t['accent_text']}; "
            f"font-weight: 600; padding: 1px 4px; }}"
            f"p {{ margin-top: 4px; margin-bottom: 8px; }}"
            f"ul {{ margin-top: 4px; margin-bottom: 8px; }}"
            f"li {{ margin-bottom: 3px; }}"
            f"hr {{ border: none; border-top: 1px solid {t['border']}; margin: 12px 0; }}"
            f"code {{ background-color: {code_bg}; padding: 1px 3px; }}"
        )

    def show_help_page(self, topic_id: str | None = None) -> None:
        """Open the Help / Troubleshooting page, optionally jumping to `topic_id`."""
        self._show_page("Help")
        if topic_id:
            self._jump_to_help_topic(topic_id)

    def show_page(self, title: str) -> None:
        """Open the page `title` — the one a clicked notification named."""
        self._show_page(title)

    # ------------------------------------------------------ small helpers

    def _refresh_autostart_status(self) -> None:
        """Mirror the real OS autostart state below the checkbox — including
        the two states that are invisible in the config: an entry Windows has
        switched off, and one pointing at a program file that moved.

        The line itself names only the program file (a full path has nothing to
        wrap at and would widen the page); the command the OS really has on file
        goes into the tooltip, where its length costs nothing."""
        from . import autostart

        healthy, text = autostart.describe(self.chk_autostart.isChecked())
        self.autostart_status.setText(text)
        set_status_error(self.autostart_status, not healthy)
        self.autostart_status.setVisible(bool(text))
        # A sibling label is not announced with the checkbox it describes, and
        # this one carries what the checkbox alone cannot show: an entry
        # Windows switched off, or one pointing at a program file that moved.
        self.chk_autostart.setAccessibleDescription(text)
        try:
            stored = autostart.stored_command()
        except Exception:
            stored = None
        self.autostart_status.setToolTip(
            f"Registered command:\n{stored}" if stored else ""
        )

    def _checkbox(self, text: str, checked: bool, tip: str) -> QCheckBox:
        chk = QCheckBox(text)
        chk.setChecked(bool(checked))
        chk.setToolTip(tip)
        return chk

    def _on_page_changed(self, row: int) -> None:
        item = self.nav.item(row)
        index = item.data(Qt.ItemDataRole.UserRole) if item is not None else None
        if index is None:
            return  # a section header, not a page
        self.stack.setCurrentIndex(index)
        self._sync_find_setting_shortcut()
        # A revealed API key does not outlive the visit to its page.
        self._set_api_key_shown(False)
        self.cloud_fields.mask_key()
        self.fallback_card.cloud_fields.mask_key()
        self._update_live_typing_hint()  # the muted apps may have changed since
        # Home always re-reads config + history — cheap, and it may have gone
        # stale while the user edited other pages or dictated.
        if index == self._home_index:
            self.home.refresh()
        # Build the transcript rows only when the History page is first shown.
        if index == self._history_index and not self._history_rendered:
            self._refresh_history()
        # Enumerate the microphones the first time the Audio page is shown —
        # PortAudio can stall, and at construction time nothing is on screen
        # yet to explain the wait.
        if index == self._audio_index and not self._devices_loaded:
            # The stall happens on the Qt main thread, and the page above has
            # already been switched — without a wait cursor the user sits in
            # front of a frozen window showing an empty dropdown, which reads
            # as a hung app at the exact moment it is working.
            with busy_cursor():
                self._load_devices()
                # One PortAudio enumeration is what stalls, and both dropdowns
                # on this page need one, so the system-audio list is filled in
                # the same visit rather than on a second trigger.
                self._load_system_devices()
            # The deferred load can land on a different value than the config
            # holds: a device that moved, or one the config knows by its index
            # alone. Nobody edited anything, so the snapshot has to follow, or
            # merely opening the Audio page and closing the window would ask
            # about unsaved changes.
            self._saved_snapshot.update(self._microphone_values())
            self._saved_snapshot["system_audio"].update(self._system_device_values())
        if index == self._engine_index:
            # Every visit: a recording since the last look may have loaded the
            # model, and this is a property read, not a probe.
            self._refresh_runtime_status()
            # Probe the hardware/model status the first time the Engine page
            # is opened (not at construction: the probe imports heavy libraries).
            if not self._status_probed:
                self._status_probed = True
                self._refresh_hw_status()
        # Check for updates the first time the Updates page is opened (or render
        # cached startup releases immediately without a redundant fetch).
        if index == self._updates_index and not self._updates_auto_checked:
            self._updates_auto_checked = True
            cached = getattr(self.app, "available_releases", None)
            if cached:
                checked_at = str(getattr(self.app, "update_checked_at", "") or "")
                self._apply_release_list(
                    list(cached),
                    complete=bool(getattr(self.app, "update_history_complete", True)),
                    checked_at=checked_at,
                    notify_app=False,
                )
            else:
                self._check_updates()

    def _sync_find_setting_shortcut(self) -> None:
        """Ctrl+F finds a setting on every page but History and Help, whose
        own Ctrl+F opens their find field. getattr: the sidebar selects its
        first page before the footer creates the shortcut."""
        shortcut = getattr(self, "find_setting_shortcut", None)
        if shortcut is not None:
            own_find = (self._history_index, self._help_index)
            shortcut.setEnabled(self.stack.currentIndex() not in own_find)

    def _focus_settings_search(self) -> None:
        """Ctrl+F: caret in "Find a setting", its text selected — the same
        replace-on-repeat behaviour as the History and Help find fields."""
        self.settings_search_edit.setFocus(Qt.FocusReason.ShortcutFocusReason)
        self.settings_search_edit.selectAll()

    def _show_page(self, title: str) -> None:
        """Switch the sidebar (and with it the stack) to the page `title`."""
        self.nav.setCurrentRow(self._nav_row[title])

    def _step_page(self, step: int) -> None:
        """Move `step` pages down (or up) the sidebar, skipping the section
        headers and wrapping around at either end. The focus goes to the
        sidebar, as a tab dialog's goes to its tab bar: the field that held it
        is on the page that was just hidden."""
        rows = [
            row for row in range(self.nav.count())
            if self.nav.item(row).flags() & Qt.ItemFlag.ItemIsSelectable
        ]
        if not rows:
            return
        current = self.nav.currentRow()
        position = rows.index(current) if current in rows else 0
        self.nav.setCurrentRow(rows[(position + step) % len(rows)])
        self.nav.setFocus(Qt.FocusReason.ShortcutFocusReason)

    def _search_pages(self) -> list:
        """What "Find a setting" indexes: every page but Home, in sidebar order."""
        pages = self._page_index.items()
        return [(title, self.stack.widget(i)) for title, i in pages if title != "Home"]

    def _go_to_setting(self, title: str, widget: QWidget) -> None:
        """Open page `title` with `widget` scrolled into view and focused — a
        pick in "Find a setting" lands on the option, not on top of its page.
        Folded sections around it open; one that is itself the target opens
        too and takes the focus on its header."""
        self._show_page(title)
        if isinstance(widget, Collapsible):
            widget = widget.header
        reveal(widget)
        # What just opened is laid out on the next event-loop turn, and the
        # scroll position is worked out from the geometry now.
        QApplication.sendPostedEvents(None, QEvent.Type.LayoutRequest)
        scroll = self.stack.widget(self._page_index[title]).findChild(QScrollArea)
        if scroll is not None:
            scroll.ensureWidgetVisible(widget)
        # A card or a row container takes no focus itself: its first field does.
        fields = [widget] + widget.findChildren(QWidget)
        no_focus = Qt.FocusPolicy.NoFocus
        focusable = [
            w for w in fields
            if w.focusPolicy() != no_focus and w.isEnabled() and w.isVisibleTo(widget)
        ]
        (focusable[0] if focusable else widget).setFocus(Qt.FocusReason.OtherFocusReason)

    def _stop_app_hotkeys(self) -> None:
        """Stop *both* of the app's global listeners (#191).

        Three paths in this window take the hotkey away from the app so that
        keys pressed at a dialog cannot start a real recording: the key picker,
        the hotkey test and a diagnostic that records. Stopping the microphone
        listener alone left the system-audio combination live, and pressing it
        then started a take nobody asked for behind a modal dialog.

        A method here rather than a shared one on App: `App._stop_hotkeys` does
        exactly this, but it is app-private and a UI module reaching into it
        would invert the dependency between the two. Nothing is needed for the
        way back — `App._register_hotkey` registers both listeners, which is
        what every caller below already calls.

        getattr like everywhere else the second source is read: the headless
        self-test drives this window against an App stub that predates it.
        """
        self.app.hotkeys.stop()
        for name in ("system_hotkeys", "insert_last"):
            listener = getattr(self.app, name, None)
            if listener is not None:
                listener.stop()

    @property
    def hotkeys_borrowed(self) -> bool:
        """Whether one of the three paths above has the app's listeners stopped
        right now. `App._register_hotkey` leaves them alone meanwhile, whoever
        asks; each path clears its flag before it registers them again."""
        return self._hotkey_paused or self._capturing or self._hotkey_test is not None

    def _capture_hotkey(
        self, dialog: type[HotkeyCaptureDialog] = HotkeyCaptureDialog
    ) -> str | None:
        """Open the key picker with the live global hotkeys paused, otherwise
        pressing keys to pick a combo would trigger a real recording behind the
        dialog. Nothing is applied until Save, so the old hotkey is restored."""
        if self._app_busy():
            # Same guard as the tests: stopping the app's listener
            # mid-recording would lose a hold-mode release, leaving the
            # recording running until the max-length cap. force: with
            # notifications off this click must not be a silent no-op.
            self.app.notify("Finish the current recording first, then pick the hotkey.", force=True)
            return None
        if self._hotkey_test is not None:
            # A running hotkey test would swallow the picker's key presses.
            self._finish_hotkey_test("")
        self._stop_app_hotkeys()
        # Ownership flag for _set_hotkey_paused: a recording diagnostic that
        # finishes while the modal picker is open must not re-register the
        # live listener mid-capture — the finally below restores it instead.
        self._capturing = True
        try:
            return dialog.ask(self)
        finally:
            self._capturing = False
            if not self._hotkey_paused:
                # Still paused = a recording diagnostic owns the listener and
                # re-registers it when it ends (same rule as the hotkey test) —
                # reviving the hotkey here would take the mic away from it.
                self.app._register_hotkey()

    def _pick_hotkey(self) -> None:
        combo = self._capture_hotkey()
        if combo:
            self.hotkey_edit.set_combo(combo)

    def _pick_system_hotkey(self) -> None:
        """The key picker for the system-audio hotkey.

        A sibling of `_pick_hotkey` rather than a shared slot with a target
        widget: `_capture_hotkey` pauses the live listener and hands ownership
        back in its `finally`, and threading a second field through that state
        would put two callers on one flag for no gain — this is two lines.
        """
        combo = self._capture_hotkey()
        if combo:
            self.sys_hotkey_edit.set_combo(combo)

    def _refresh_system_hotkey_error(self) -> None:
        """Show or clear the inline reason under the system-audio hotkey.

        Two rules, both of which Save repeats as a modal (a label is never
        announced to a screen reader whose focus is on the button that
        refused):

        * an EMPTY field is valid and means the feature is off — never an
          error, or the default config would open with a red line under it;
        * a combination the microphone already uses cannot work. pynput
          registers one listener per chord, `app.py` refuses the duplicate,
          and without this the user would find out at Save at the earliest.
        """
        hotkey = self.sys_hotkey_edit.combo().strip()
        reason = ""
        if hotkey:
            try:
                if not Hotkeys.validate(hotkey):
                    reason = (
                        f"“{self.sys_hotkey_edit.text().strip()}” is not a valid "
                        "combination — click “Change…” "
                        "and press the keys."
                    )
                elif Hotkeys.equal(hotkey, self.hotkey_edit.combo().strip()):
                    reason = (
                        "Same combination as the microphone hotkey — one chord "
                        "cannot start two recordings."
                    )
            except Exception:
                # Parsing needs pynput, which a headless run cannot import.
                # Calling a combination broken because we could not look is
                # worse than staying quiet, and Save checks it again anyway.
                log.debug("could not check the system-audio hotkey %r", hotkey, exc_info=True)
        self._sys_hotkey_error.setText(reason)
        self.sys_hotkey_edit.setAccessibleDescription(reason)
        self._sys_form.setRowVisible(self._sys_hotkey_error, bool(reason))

    def _refresh_system_audio_hint(self, *_args) -> None:
        """The two lines under the System audio card: nothing while every
        output has its loopback device, else what is missing and how to get it.

        The warning is for the state that needs one — a take would be refused
        and the source is in use, i.e. its hotkey is set. With the source off
        the hint states the same fact. A listed device picked by hand is
        recorded from whatever its name says, so nothing is refused then.

        Naming the outputs is the half #195 was reported for: the dropdown can
        only ever offer input devices, so a user looking for "Speakers
        (Realtek)" needs to read that it cannot be recorded directly, and what
        to do about it — in that order, because that is the order they act in.
        `system_audio_help` stays the single source of the platform
        instruction; the notification that refuses a take carries it too.

        Bounded on purpose (`output_list_phrase`): fifteen outputs must not
        turn this into a paragraph.
        """
        none_found = self._sys_candidates == 0
        picked = none_found and bool(
            self._selected_system_pick().name
            and self.sys_device_combo.currentIndex() != self._sys_absent_row
        )
        warning, parts = "", []
        if picked:
            parts.append(
                "No loopback device found — the device above is recorded, whatever it captures."
            )
        else:
            if none_found:
                if self.sys_hotkey_edit.text().strip():
                    warning = f"⚠ {_SYS_REFUSED}"
                else:
                    parts.append(_SYS_REFUSED)
            if self._sys_missing_outputs:
                named = output_list_phrase(self._sys_missing_outputs)
                parts.append(f"Not recordable directly: {named}.")
            if none_found or self._sys_missing_outputs:
                parts.append(system_audio_help())
            if none_found:
                parts.append("Then press “Refresh”.")
        set_status_feedback(self._sys_audio_warning, warning, warning=bool(warning))
        set_status_feedback(self._sys_audio_hint, " ".join(parts))
        # Both lines are labels below the card, out of a screen reader's reach:
        # that a recording would be refused is said on the dropdown as well.
        said = (self._sys_groups_text, warning.removeprefix("⚠ "), *parts)
        self.sys_device_combo.setAccessibleDescription(" ".join(filter(None, said)))

    def _refresh_hotkey_error(self) -> None:
        """Show or clear the inline reason under the hotkey field. The modal in
        _validate stays — a label is never announced to a screen reader whose
        focus is on the Save button that refused, which is also why the reason
        rides on the field itself (the wizard's _validate_hotkey rule)."""
        hotkey = self.hotkey_edit.combo().strip()
        try:
            valid = Hotkeys.validate(hotkey)
        except Exception:
            # Parsing needs pynput, which a headless run cannot import. Calling
            # a combination broken because we could not look is worse than
            # staying quiet, and Save checks it again anyway.
            log.debug("could not check the hotkey %r while editing", hotkey, exc_info=True)
            valid = True
        reason = "" if valid else (
            f"“{self.hotkey_edit.text().strip()}” is not a valid combination — "
            "click “Change…” and press the keys."
        )
        self._hotkey_error.setText(reason)
        self.hotkey_edit.setAccessibleDescription(reason)
        self._general_form.setRowVisible(self._hotkey_error, bool(reason))

    def _browse_model_dir(self) -> None:
        initial = self._model_folder() or str(default_model_dir())
        chosen = QFileDialog.getExistingDirectory(self, "Choose model download folder", initial)
        if chosen:
            self.model_dir_edit.setText(chosen)

    def _model_folder(self) -> str | None:
        """The model folder field's path, None while it is empty (= the
        Hugging Face cache)."""
        return expand_model_dir(self.model_dir_edit.text().strip()) or None

    @staticmethod
    def _create_model_folder(folder: str) -> None:
        """Create the typed model folder; OSError when it cannot be used. A
        relative path is refused, not resolved: it would name another folder
        on every start from another directory, the login one included."""
        path = Path(folder)
        if not path.is_absolute():
            raise OSError("It is not a full path.")
        path.mkdir(parents=True, exist_ok=True)

    def _model_folder_refused(self) -> bool:
        """True, with the reason in the diagnostics status, when the typed
        model folder is one Save refuses: a download must not fill it first."""
        folder = self._model_folder()
        try:
            if folder:
                self._create_model_folder(folder)
        except OSError as exc:
            self._set_diag_status(f"The model folder {folder} cannot be used: {exc}", error=True)
            return True
        return False

    def _open_model_dir(self) -> None:
        typed = self._model_folder()
        path = typed or default_model_dir()
        try:
            if typed:
                self._create_model_folder(typed)
            else:
                path.mkdir(parents=True, exist_ok=True)
        except OSError as exc:
            # A hand-typed path can be invalid (no such drive) or unwritable —
            # a slot that raises leaves a button that looks alive and does
            # nothing.
            log.exception("could not create the model folder %s", path)
            self.app.notify(f"Could not open the model folder: {exc}", force=True)
            return
        # open_path only logs a failed launch (no file manager / xdg-open);
        # the button would otherwise look alive and do nothing.
        if not open_path(path):
            self.app.notify(f"Could not open the model folder — it is {path}.", force=True)

    def _load_devices(self, scan=None) -> None:
        # Refresh keeps an unsaved on-screen choice: repopulating from the
        # saved config would silently revert the device the user just picked.
        # `scan` says where the device of that choice is now.
        pick = device_picks.stored(self.cfg, SOURCE_MIC)
        if self._microphone_edited():
            pick = self._selected_microphone()
            if scan is not None:
                pick = device_picks.follow(pick, scan, SOURCE_MIC)
        self._devices_loaded = True
        fill_microphone_combo(self.input_combo, pick, input_device_choices(pick.index)[0])

    def _microphone_edited(self) -> bool:
        """Whether the Input device box holds an unsaved choice. Before the
        Audio page was opened the config answers for it."""
        shown = self._microphone_values()
        return any(self._saved_snapshot[key] != value for key, value in shown.items())

    def _system_device_edited(self) -> bool:
        """The same for the System audio device box."""
        shown, saved = self._system_device_values(), self._saved_snapshot["system_audio"]
        return any(saved[key] != value for key, value in shown.items())

    def _rescan(self, button: QPushButton) -> bool:
        """Re-scan the audio devices for the Refresh `button`. False — and said
        on the button — when an open stream (a take, the microphone test, a
        recording being played) rules that out: the lists are then the old
        ones, and a count would claim they had been checked."""
        # Same PortAudio stall as the first visit to this page, and the button
        # cannot even flash its confirmation until it is over.
        with busy_cursor():
            scan = device_picks.rescan(self.cfg)
            if scan is not None:
                self.devices_rescanned(scan)
        if scan is None:
            self._flash_button(button, "Audio in use", "Refresh")
        return scan is not None

    def devices_rescanned(self, scan) -> None:
        """Refill both device lists after a `device_scan.Scan`, this page's or
        App's own: what is selected on screen stays selected. The saved
        snapshot follows the config, which moved the same way — nobody edited
        anything, and closing the window must not ask.
        """
        saved = self._saved_snapshot
        mic_edited = self._devices_loaded and self._microphone_edited()
        system_edited = self._devices_loaded and self._system_device_edited()
        if self._devices_loaded:
            self._load_devices(scan)
            self._load_system_devices(scan)
        in_config = {
            source: device_picks.stored(self.cfg, source) if edited else None
            for source, edited in ((SOURCE_MIC, mic_edited), (SOURCE_SYSTEM, system_edited))
        }
        saved.update(self._microphone_values(in_config[SOURCE_MIC]))
        saved["system_audio"].update(self._system_device_values(in_config[SOURCE_SYSTEM]))
        self._on_edited()
        # The Home hub names the microphone on a stat card.
        self.home.refresh()

    def _rescan_devices(self) -> None:
        """Re-scan on the Refresh button and confirm that it happened.

        Re-plugging a headset is the reason to press this, and the usual
        outcome is the very same list — with no confirmation the button reads
        as doing nothing at all. The count says what the scan actually found.
        """
        if not self._rescan(self._devices_refresh_button):
            return
        # Counted by the "<index>: <name>" shape, not by row count: the list
        # also carries "System default" and, when enumeration failed, an
        # inline error entry — neither is a microphone that was found.
        found = sum(
            1
            for row in range(self.input_combo.count())
            if input_device_from_label(self.input_combo.itemText(row)) is not None
            and self.input_combo.itemData(row) is None  # picked, and not found
        )
        self._flash_button(
            self._devices_refresh_button,
            f"{found} found ✓" if found else "None found",
            "Refresh",
        )

    def _load_system_devices(self, scan=None) -> None:
        """Fill the system-audio dropdown, in two visible groups under an
        "Automatic" entry: the loopback candidates, then every other input
        device.

        Two groups rather than one concatenated list, because the card is
        headed "System audio" and a flat list of microphones under it is what
        #195 was reported for — the first group answers the question the card
        asks, the second is visibly something else. When the first group is
        empty its heading stays, with a "none found" row under it: that is the
        honest answer to "where are my outputs?" *in the list*, and the hint
        below then names the outputs that exist and the fix.

        Each candidate is labelled with the output it records where its name
        says so, plus the *name fragment* that identified it, never its score —
        that number is a sum of weights, not a percentage, and "170" tells the
        user nothing while “monitor of” tells them exactly why the device is
        offered (`device_label`).

        Like `_load_devices` this keeps an unsaved on-screen choice across a
        refresh, and it keeps a configured device that is not currently there
        as its own entry instead of silently falling back to "Automatic":
        PortAudio indices are positional, so unplugging one interface
        re-indexes the rest, and a Save afterwards would drop the choice.
        """
        # Read before the flag flips: the config on the first load (type-checked
        # there, so a hand-edited device *name* cannot become a dropdown row),
        # the dropdown on a refresh while it holds an unsaved choice —
        # repopulating from the saved config would silently revert the device
        # the user just picked.
        pick = device_picks.stored(self.cfg, SOURCE_SYSTEM)
        if self._sys_devices_loaded and self._system_device_edited():
            pick = self._selected_system_pick()
            if scan is not None:
                pick = device_picks.follow(pick, scan, SOURCE_SYSTEM)
        self._sys_devices_loaded = True
        try:
            from .audio import input_device_profiles, list_output_devices

            profiles = input_device_profiles()
            # The outputs are what the user came here to pick and the one thing
            # this list can never offer, so the hint has to be able to name
            # them. Same visit, same PortAudio stall — never the constructor.
            outputs = [name for _index, name in list_output_devices()]
        except Exception:
            # Both calls swallow a PortAudio failure themselves; this catches
            # the import (a missing sounddevice) so the page still renders with
            # the "Automatic" entry alone.
            log.exception("could not enumerate the devices for system audio")
            profiles, outputs = [], []
        candidates = loopback_candidates(profiles)
        self._sys_candidates = len(candidates)
        self._sys_missing_outputs = outputs_without_loopback(outputs, candidates)
        combo = self.sys_device_combo
        combo.clear()
        self._sys_absent_row = -1
        combo.addItem(_SYSTEM_AUDIO_AUTO)
        grouped_combo.add_group(self.sys_device_combo, _SYS_GROUP_LOOPBACK)
        # Each row carries its device as a pick of it, whose name the label may
        # not show (a candidate is labelled with its output): Save stores it.
        for candidate in candidates:
            combo.addItem(device_label(candidate), Pick(candidate["index"], candidate["name"]))
        if not candidates:
            grouped_combo.add_unselectable(
                self.sys_device_combo,
                _SYS_NO_LOOPBACK_ROW, f"Not available. {_SYS_NO_LOOPBACK_ROW}"
            )
        ranked = {candidate["index"] for candidate in candidates}
        rest = [profile for profile in profiles if profile["index"] not in ranked]
        if rest:
            grouped_combo.add_group(self.sys_device_combo, _SYS_GROUP_OTHER)
            for profile in rest:
                combo.addItem(device_label(profile), Pick(profile["index"], profile["name"]))
        current = _SYSTEM_AUDIO_AUTO
        if pick.index is not None:
            # The rule the take goes by, not the bare index: selecting whatever
            # sits at the index now would show a pick no take records from, and
            # the next Save would confirm a microphone nobody picked.
            listed = device_picks.listed_inputs(profiles)
            chosen = device_picks.lookup(pick, listed, SOURCE_SYSTEM)
            for row in range(combo.count()):
                text = combo.itemText(row)
                if chosen and text and input_device_from_label(text) == chosen.index:
                    current = text
                    break
            else:
                # Keeps the pick, so Save writes back the device the user chose
                # rather than "Automatic" — under a heading of its own, because
                # it is neither a loopback device nor an input device that a
                # take would record from right now.
                unclear = [
                    device.name
                    for device in listed
                    if (device.name == pick.name if pick.name else device.index == pick.index)
                ]
                if unclear and pick.missing is None:
                    grouped_combo.add_group(self.sys_device_combo, _SYS_GROUP_UNCONFIRMED)
                    current = f"{pick.index}: {unclear[0]} (pick it again above to confirm it)"
                else:
                    grouped_combo.add_group(self.sys_device_combo, _SYS_GROUP_ABSENT)
                    current = f"{pick.index}: (not available right now)"
                combo.addItem(current, pick)
                self._sys_absent_row = combo.count() - 1
        # Only ever "Automatic" or a row carrying an index prefix:
        # setCurrentText does NOT check selectability, so handing it a heading
        # would make one the current choice.
        combo.setCurrentText(current)
        # The grouping without the visual: a screen reader gets the two counts
        # in one sentence instead of having to walk the whole list to find out
        # whether the first group has anything in it.
        self._sys_groups_text = (
            f"{len(candidates)} loopback device(s) that record what the computer "
            f"plays, then {len(rest)} other input device(s)."
        )
        self._refresh_system_audio_hint()

    def _rescan_system_devices(self) -> None:
        """Re-scan on the System audio Refresh button and confirm on it.

        Same reasoning as `_rescan_devices`: the usual outcome is the very same
        list, so without a confirmation the button reads as dead. The count is
        of loopback *candidates*, because that is what the press is for —
        enabling "Stereo Mix" or installing a virtual cable is exactly the
        moment this button gets pressed.
        """
        if not self._rescan(self._sys_refresh_button):
            return
        found = self._sys_candidates or 0
        self._flash_button(
            self._sys_refresh_button,
            f"{found} loopback ✓" if found else "None found",
            "Refresh",
        )

    def _refresh_overlay_reset_button(self) -> None:
        """Enable "Reset position" only while there is an icon to move, and say
        why when there isn't — a greyed-out button with no reason reads as
        broken (same contract as the history export and update install buttons).

        Driven by the *applied* config, not by the checkbox above it: an
        unsaved tick has not created the icon yet, so the button would promise
        to move something that does not exist.
        """
        enabled = bool(self.cfg["overlay"]["enabled"])
        self.overlay_reset_button.setEnabled(enabled)
        self.overlay_reset_button.setToolTip(
            "Move the floating icon back to the bottom right of the main screen. "
            "Applies immediately — no Save needed."
            if enabled
            else "The floating icon is switched off — turn it on above and "
            "apply, then there is a position to reset."
        )

    def _reset_overlay_position(self) -> None:
        # App owns the overlay (and the Qt main thread it lives on), so this
        # goes through the event queue like every other overlay action.
        self.app.post("reset_overlay_position")
        self._flash_button(self.overlay_reset_button, "Moved ✓", "Reset position")

    def _factory_reset(self) -> None:
        """Confirm, then hand the reset to App: every setting back to its
        default and the first-run wizard again.

        App owns the work, not this window: the values shown here go stale the
        moment the config is replaced, and applying the defaults means
        re-registering the hotkey and re-syncing the OS autostart entry, which
        only App can do. So the window closes itself and posts the event —
        force_close because an "unsaved changes" prompt about edits the user
        just asked to throw away is pure noise.
        """
        if self._app_busy():
            # Same guard the microphone tests run: the reset re-registers the
            # hotkey and swaps the transcriber, and the wizard then takes the
            # key picker — doing that to a running take loses the dictation.
            QMessageBox.information(
                self,
                APP_NAME,
                "A recording is still running. Let it finish, then reset.",
            )
            return
        confirm = QMessageBox.question(
            self,
            APP_NAME,
            "Reset every setting to the factory defaults?\n\n"
            "Hotkey, model, backend, microphone, floating icon, assistant and "
            "the app integrations all go back to the values the app shipped "
            "with, autostart is switched off, and the setup wizard from the "
            "first launch opens again.\n\n"
            f"The newest {DEFAULTS['history_max']} transcripts of your history (the "
            "default for “Transcripts to keep”) and the speech models already "
            "downloaded are kept. Unsaved changes in this window are discarded, "
            "and the reset itself cannot be undone.",
            QMessageBox.StandardButton.Reset | QMessageBox.StandardButton.Cancel,
            QMessageBox.StandardButton.Cancel,
        )
        if confirm != QMessageBox.StandardButton.Reset:
            return
        log.info("factory reset requested from the settings window")
        self.app.post("factory_reset")
        self.force_close()

    def _reset_prompt(
        self,
        edit: QPlainTextEdit | None = None,
        default: str | None = None,
        button: QPushButton | None = None,
    ) -> None:
        """Put a profile's built-in prompt back, and say on the button that it
        happened.

        Parameterized over the field, its default and its button because the
        Assistant page has two profiles (microphone / system audio) with the
        same reset. Called with no arguments it resets the microphone profile —
        the one it was written for.

        The prompt box is long enough that the swap can happen entirely off
        screen, and a prompt that already *is* the default changes nothing at
        all — in both cases the click was visually indistinguishable from one
        that never registered. Same confirmation-where-you-clicked contract as
        the device rescan, the overlay reset and the history export.

        An edited prompt is asked about first. It is free text the user wrote —
        the one field on this page with no second copy anywhere — and
        `setPlainText` drops the edit history with it, so Ctrl+Z does not bring
        it back either. The button sits directly below the box, which makes it
        an easy mis-click.

        A prompt that already matches the default has nothing to lose, so that
        click still acts at once and only flashes: the question would be
        guarding an identity.
        """
        edit = edit or self.a_prompt_edit
        default = DEFAULT_ASSISTANT_PROMPT if default is None else default
        button = button or self.a_prompt_reset_button
        current = edit.toPlainText()
        if current.strip() != default.strip():
            confirm = QMessageBox.question(
                self,
                APP_NAME,
                "Replace your edited system prompt with the built-in default?\n\n"
                "What you wrote is not kept anywhere else and this cannot be "
                "undone.",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No,
            )
            if confirm != QMessageBox.StandardButton.Yes:
                return
        edit.setPlainText(default)
        self._flash_button(button, "Reset ✓", _A_PROMPT_RESET_LABEL)

    # ---------------------------------------------------- assistant test

    def _assistant_values(self, source: str = SOURCE_MIC) -> dict:
        """The assistant config for one recording source, exactly as entered
        right now, in the shape `refine()` reads.

        Resolved through `assistant.profile`, the same function the recording
        path uses, so the test sends what that source really would: the shared
        connection from the Connection card plus *that* profile's own model
        override and system prompt. Building the microphone shape by hand here
        is what made the button test the wrong profile — the override the user
        points their meetings at was never in the request.

        Both switches are set unconditionally: the checkboxes say whether
        recordings go through the assistant, not whether the fields below may
        be tried, and being able to verify an endpoint *before* switching it on
        is the point. `profile()` reads them, so an off profile would otherwise
        come back disabled.
        """
        section = {
            "enabled": True,
            "base_url": self.a_url_edit.text().strip(),
            "model": self.a_model_edit.text().strip(),
            "api_key": self.a_key_edit.text().strip(),
            "temperature": float(self.a_temp_spin.value()),
            "system_prompt": (
                self.a_prompt_edit.toPlainText().strip() or DEFAULT_ASSISTANT_PROMPT
            ),
            "timeout": int(self.a_timeout_spin.value()),
            "system_audio": {
                "enabled": True,
                "model": self.a_sys_model_edit.text().strip(),
                "system_prompt": (
                    self.a_sys_prompt_edit.toPlainText().strip()
                    or DEFAULT_SYSTEM_AUDIO_PROMPT
                ),
            },
        }
        return assistant_profile(section, source)

    def _test_assistant(self) -> None:
        """Send one sample sentence through the assistant as configured here.

        The assistant is the last configurable part of the app with no way to
        try it: the hotkey, the microphone, the model and the updater each have
        a button on their own page, but a wrong base URL, an unknown model name
        or a stopped Ollama only surfaces *after* a dictation — on a worker
        thread, as a forced notification attached to a transcript the user is
        already waiting for. `_validate` catches the statically wrong values at
        Save; only a real request catches the rest.

        Runs off the main thread and reports through `_asig`: it is a network
        call with the configured timeout behind it, and blocking here would
        freeze the window (never touch Qt from the worker).
        """
        if self._assistant_busy:
            return
        from . import assistant, netutil
        from .app import _endpoint_host

        source = self.a_test_source_combo.currentData() or SOURCE_MIC
        # Kept for the two result slots: they run after the combo may have been
        # changed again, and a tick that does not say which profile it belongs
        # to is the ambiguity this button had in the first place.
        self._assistant_test_name = self.a_test_source_combo.currentText()
        values = self._assistant_values(source)
        problem = assistant_config_problem(values)
        if problem is not None:
            # Answerable without the network: say it instantly and put the
            # caret in the offending field, exactly as Save does.
            field, reason = problem
            self._set_assistant_test_status(
                f"Cannot test “{self._assistant_test_name}” — {reason}.", error=True
            )
            if field == "base_url":
                widget = self.a_url_edit
            elif field == "api_key":
                widget = self.a_key_edit
            else:
                # An empty per-profile override means "use the shared model",
                # so the box to fill in is then the shared one — the same rule
                # `_validate` follows for the identical answer.
                widget = self.a_model_edit
                if source == SOURCE_SYSTEM and self.a_sys_model_edit.text().strip():
                    widget = self.a_sys_model_edit
            widget.setFocus()
            return
        self._assistant_busy = True
        self._assistant_gen += 1
        gen = self._assistant_gen
        # Cancel takes the keyboard focus before the button it sat on is
        # disabled, as in the microphone test: Qt would move it on to an
        # unrelated control.
        refocus = self.window().focusWidget() is self.a_test_button
        self._show_assistant_cancel(True)
        if refocus:
            self.a_test_cancel_button.setFocus(Qt.FocusReason.OtherFocusReason)
        self.a_test_button.setEnabled(False)
        self.a_test_button.setText(_A_TESTING_LABEL)
        # Frozen with the button, like every other busy control in this window.
        # The running test is unaffected either way — the source was read above
        # — but a combo left live invites changing it mid-wait and then reading
        # the answer as the other profile's.
        self.a_test_source_combo.setEnabled(False)
        timeout = values["timeout"]
        secrets = assistant.secrets(values)
        endpoint = _endpoint_host(values["base_url"])
        # Name the wait: a cold local model can take a while to answer, and a
        # button that just sits there reads as a hang rather than as patience.
        self._set_assistant_test_status(
            f"Sending a sample sentence to {endpoint} as "
            f"“{self._assistant_test_name}” — waiting up to {timeout:.0f} s…"
        )

        def work():
            try:
                self._asig.tested.emit(gen, assistant.refine(_A_TEST_SAMPLE, values))
            except Exception as exc:  # surfaced in the UI, never raised at the user
                self._asig.test_failed.emit(gen, netutil.describe_error(exc, secrets))

        threading.Thread(target=work, name="assistant-test", daemon=True).start()

    def _cancel_assistant_test(self) -> None:
        """Stop waiting for the endpoint and give the button back.

        Detach, not abort: the worker is blocked in a single blocking HTTP call
        with the configured timeout behind it and there is no handle to
        interrupt it with. Bumping the generation makes its eventual answer
        arrive against a stale number, so the handler drops it; the daemon
        thread then runs out on its own. Nothing was recorded or inserted, so
        there is no state to unwind — only the wait.

        Worth having because that wait is the user's, not the app's: the
        request timeout goes up to 600 s and exists precisely for slow local
        models, so "Testing…" against a wrong URL or a stopped Ollama could sit
        there for ten minutes with the page frozen on it. Every other test and
        download in this window already offered a way out.
        """
        if not self._assistant_busy:
            return
        self._assistant_gen += 1
        self._end_assistant_test()
        self._set_assistant_test_status("Test cancelled.")

    def _on_assistant_tested(self, gen: int, reply: str) -> None:
        if gen != self._assistant_gen:
            return  # detached by Cancel or superseded — see _cancel_assistant_test
        self._end_assistant_test()
        # What came back, not just "OK": an endpoint can answer perfectly while
        # the model or the prompt turns the sentence into a translation, a
        # commentary or an empty pleasantry — and that is precisely what would
        # then be inserted instead of the dictation.
        preview = " ".join(reply.split())
        if len(preview) > _A_TEST_PREVIEW_CHARS:
            preview = preview[:_A_TEST_PREVIEW_CHARS].rstrip() + "…"
        self._set_assistant_test_status(
            f"“{self._assistant_test_name}” works ✓ — the endpoint returned: “{preview}”",
            success=True,
        )

    def _on_assistant_test_failed(self, gen: int, message: str) -> None:
        if gen != self._assistant_gen:
            return  # detached by Cancel or superseded — see _cancel_assistant_test
        self._end_assistant_test()
        self._set_assistant_test_status(
            f"“{self._assistant_test_name}” failed: {message}", error=True
        )

    def _set_assistant_test_status(
        self, text: str, *, error: bool = False, success: bool = False
    ) -> None:
        """Show the assistant test's status and voice it where the focus is:
        on Cancel while the request runs, on Test connection otherwise (both
        hand the focus over, see _test_assistant) — the label below them is
        never read out, as in the microphone test."""
        set_status_feedback(self.a_test_status, text, error=error, success=success)
        self.a_test_button.setAccessibleDescription(text)
        self.a_test_cancel_button.setAccessibleDescription(text if self._assistant_busy else "")

    def _end_assistant_test(self) -> None:
        """Hand the button back to the user (all three outcomes)."""
        self._assistant_busy = False
        refocus = self.window().focusWidget() is self.a_test_cancel_button
        self.a_test_button.setEnabled(True)
        self.a_test_button.setText(_A_TEST_LABEL)
        if refocus:
            self.a_test_button.setFocus(Qt.FocusReason.OtherFocusReason)
        self._show_assistant_cancel(False)
        self.a_test_source_combo.setEnabled(True)

    def _show_assistant_cancel(self, shown: bool) -> None:
        """Cancel is on screen only while a connection test runs. Whoever hides
        it moves the keyboard focus off it first (see _end_assistant_test)."""
        self.a_test_cancel_button.setEnabled(shown)
        self.a_test_cancel_button.setVisible(shown)

    # --------------------------------------------------------- diagnostics

    def _app_busy(self) -> bool:
        """Whether the app is recording or transcribing right now — the guard
        every test that borrows the microphone or the hotkey listener runs.
        Drains App's event queue first; why: `mic_test_widget.app_busy`."""
        return app_busy(self.app)

    def _diag_snapshot(self) -> dict:
        """The UI values the transcribers read, as a plain dict — so the
        diagnostics test exactly what is entered right now, saved or not."""
        hosted = {}
        if cloud_providers.is_cloud(self._selected_backend()):
            hosted = {
                "cloud_model": self.cloud_fields.model(),
                "cloud": self.cloud.values(),
                "vram_fallback": self.fallback_card.values(),  # how long to wait
            }
        return {
            "backend": self._selected_backend(),
            "model": self._selected_model(),
            "device": self.device_combo.currentText(),
            "compute_type": self.compute_combo.currentText(),
            "beam_size": int(self.beam_spin.value()),
            "cpu_threads": int(self.cpu_threads_spin.value()),
            "model_dir": self._model_folder(),
            "language": self._selected_language(),
            "initial_prompt": self.initial_prompt_edit.toPlainText().strip(),
            "vad_filter": self.chk_vad.isChecked(),
            "openvino_device": self.ov_device_combo.currentText(),
            "openvino_precision": choice_value(OPENVINO_PRECISIONS, self.ov_precision_combo.currentText()),
            "parakeet_quantization": choice_value(PARAKEET_QUANTIZATIONS, self.pk_quant_combo.currentText()),
            "parakeet_model": choice_value(PARAKEET_MODELS, self.pk_model_combo.currentText()),
            **hosted,
        }

    def _set_hotkey_paused(self, paused: bool) -> None:
        """Pause/resume the app's global hotkey listener around a diagnostic
        that records. Pressing the hotkey mid-test would open a second
        PortAudio input stream on the same device (both keep working in shared
        mode, but the statuses interleave) — the hotkey test pauses it for the
        same reason."""
        if paused == self._hotkey_paused:
            return
        self._hotkey_paused = paused
        if self._hotkey_test is not None:
            # The hotkey test already borrowed the listener and re-registers it
            # itself when it ends — handing out a second one would double it.
            return
        if self._capturing:
            # Same rule for the modal key picker: it stopped the listener and
            # restores it when it closes — re-registering here would let the
            # candidate combos the user is pressing start real recordings.
            return
        try:
            if paused:
                self._stop_app_hotkeys()
            else:
                self.app._register_hotkey()
        except Exception:
            log.debug("could not toggle the global hotkey for a diagnostic", exc_info=True)

    def _set_diag_busy(self, busy: bool, kind: str | None = None) -> None:
        # One diagnostic at a time: they share the recorder/model, and two
        # concurrent tests would interleave their status output anyway.
        ended = self._diag_kind
        self._diag_busy = busy
        self._diag_kind = kind if busy else None
        if not busy:
            # Every way a diagnostic ends — done, failed, cancelled — passes
            # through here, so the icon's download display is dropped in one
            # place instead of in six handlers that would drift apart.
            self._report_progress(None, 0, 0)
        # Keyboard focus follows the run, as in the microphone test: Cancel is
        # shown before the start button it takes the focus from is disabled,
        # and that button is enabled again before Cancel gives the focus back —
        # Qt alone moves it on past whichever of the two is unavailable.
        starts = {"model": self.model_download_button, "tx": self.tx_test_button}
        focused = self.window().focusWidget()
        cancel_active = busy and kind in starts
        if cancel_active:
            self.diag_cancel_button.setVisible(True)
            self.diag_cancel_button.setEnabled(True)
            if focused is starts[kind]:
                self.diag_cancel_button.setFocus(Qt.FocusReason.OtherFocusReason)
        for button in (self.model_download_button, self.tx_test_button, self.mic_test_button):
            button.setEnabled(not busy)
        if not busy and ended in starts and focused is self.diag_cancel_button:
            starts[ended].setFocus(Qt.FocusReason.OtherFocusReason)
        # Only the Cancel button next to the running diagnostic is on screen.
        self.diag_cancel_button.setEnabled(cancel_active)
        self.diag_cancel_button.setVisible(cancel_active)
        self.mic_cancel_button.setEnabled(busy and kind == "mic")
        # Only the tests that record own the microphone; a model download can
        # run for minutes and must not take dictation away for that long.
        self._set_hotkey_paused(busy and kind in ("tx", "mic"))
        # The diagnostics share the recorder and the model, so starting one
        # disables the buttons on the *other* page too. Switching there and
        # finding them greyed out with an empty status line reads as broken —
        # say what is going on. The caller writes the running test's own status
        # after this, so only the idle page keeps the note.
        self._note_diag_wait(self.mic_status, busy and kind != "mic", "")
        self._note_diag_wait(self.diag_status, busy and kind == "mic", _DIAG_STATUS_IDLE)

    @staticmethod
    def _note_diag_wait(label: QLabel, waiting: bool, idle_text: str) -> None:
        """Show/clear the "another test is running" note without clobbering a
        result message: the text the note replaced is stashed on the label and
        put back when the note clears, so a mic result survives a model
        download on the other page."""
        if waiting:
            if label.text() != _DIAG_BUSY_NOTE:
                label.setProperty("_pre_note_text", label.text())
                # The note is no failure: stash a result's role with its text
                # and put both back together.
                label.setProperty("_pre_note_role", label.property("role") or "hint")
                set_status_feedback(label, _DIAG_BUSY_NOTE)
        elif label.text() == _DIAG_BUSY_NOTE:
            stashed = label.property("_pre_note_text")
            restored = isinstance(stashed, str) and bool(stashed)
            role = (label.property("_pre_note_role") or "hint") if restored else "hint"
            set_status_feedback(
                label,
                stashed if restored else idle_text,
                error=role == "error",
                warning=role == "warning",
                success=role == "success",
            )

    def _begin_diag(self, kind: str) -> tuple[int, threading.Event]:
        """Mark a diagnostic as started; returns its (generation, cancel event).
        The worker captures both: results are delivered with the generation (so
        stale ones are dropped) and the event is its cooperative stop flag."""
        self._diag_gen += 1
        cancel = threading.Event()
        self._diag_cancel_event = cancel
        self._set_diag_busy(True, kind)
        return self._diag_gen, cancel

    def _cancel_diagnostic(self) -> None:
        """Stop the running diagnostic (Cancel buttons + the dialog-close path).

        Recording loops poll the cancel event and stop within ~100 ms. A model
        download can't be interrupted mid-request, so its worker is detached
        instead: the generation bump makes every signal it still emits stale,
        and the engine is replaced so the next diagnostic never shares a
        transcriber with it (the old worker finishes on the old engine
        harmlessly — see the done() comment)."""
        if not self._diag_busy:
            return
        kind = self._diag_kind
        self._diag_gen += 1
        if self._diag_cancel_event is not None:
            self._diag_cancel_event.set()
        self._diag = DiagnosticsEngine()
        self._set_diag_busy(False)
        if kind == "mic":
            # After _set_diag_busy: the widget's finished signal then finds
            # no microphone diagnostic left to settle (_on_mic_test_finished).
            # A no-op when its own Cancel button brought us here.
            self.mic_test.cancel()
        self._begin_diag_cooldown()
        if kind == "mic":
            return
        self.diag_progress.setVisible(False)
        if kind == "model":
            self._set_diag_status(
                "Cancelled. A download that already started may finish in the "
                "background — anything already fetched is reused next time."
            )
        else:
            self._set_diag_status("Transcription test cancelled.")

    def _begin_diag_cooldown(self) -> None:
        """Keep the start buttons disabled for a moment after a Cancel.

        The cancelled worker is detached, not stopped: a recording loop needs
        up to a poll tick to release its input stream (restarting instantly
        would briefly open a second one on the same device), and a model
        download keeps running, so an immediate retry would start a second
        snapshot_download of the same repo in parallel.

        A Cancel hands the focus back to its start button, which this then
        disables, so Qt moves it on; the end of the cool-down returns it."""
        starts = (self.model_download_button, self.tx_test_button, self.mic_test_button)
        focused = self.window().focusWidget()
        for button in starts:
            button.setEnabled(False)
        self._cooldown_refocus = (
            (focused, self.window().focusWidget()) if focused in starts else None
        )
        self._diag_cooldown_timer.start()

    def _end_diag_cooldown(self) -> None:
        refocus, self._cooldown_refocus = self._cooldown_refocus, None
        if self._diag_busy:
            return  # a new diagnostic owns the buttons now
        for button in (self.model_download_button, self.tx_test_button, self.mic_test_button):
            button.setEnabled(True)
        # Only while the focus still sits where Qt put it: a user who moved on
        # during the cool-down keeps their place.
        if refocus is not None and self.window().focusWidget() is refocus[1]:
            refocus[0].setFocus(Qt.FocusReason.OtherFocusReason)

    def _set_diag_status(
        self, text: str, *, error: bool = False, success: bool = False
    ) -> None:
        """Show a model check / transcription test status and voice it on
        the buttons the focus moves between (start, Cancel while it runs, see
        _set_diag_busy) — the line below them is never read out, as in the
        microphone test. Not for the byte-progress ticks, which fire several
        times a second and would flood a screen reader."""
        set_status_feedback(self.diag_status, text, error=error, success=success)
        self.model_download_button.setAccessibleDescription(text)
        self.tx_test_button.setAccessibleDescription(text)
        running = self._diag_busy and self._diag_kind in ("model", "tx")
        self.diag_cancel_button.setAccessibleDescription(text if running else "")

    def _on_diag_status(self, gen: int, message: str) -> None:
        if gen != self._diag_gen:
            return
        self._set_diag_status(message)

    def _download_model(self) -> None:
        if self._diag_busy or self._model_folder_refused():
            return
        snapshot = self._diag_snapshot()
        gen, _cancel = self._begin_diag("model")
        self._diag_last_snapshot = snapshot
        self._model_download_label = str(snapshot["model"])
        self.diag_progress.setRange(0, 100)
        self.diag_progress.setValue(0)
        self.diag_progress.setVisible(True)
        self._set_diag_status(f"Preparing model '{snapshot['model']}'…")

        def work():
            try:
                message = self._diag.prepare_model(
                    snapshot,
                    notify=lambda text, force=False: self._dsig.model_status.emit(gen, str(text)),
                    # Worker thread: the byte counter runs on a thread of its
                    # own again, so it goes through the signal like every other
                    # diagnostic message rather than touching a widget.
                    # label=None is the watcher's "download over" call — the
                    # done/failed handlers own that moment, and forwarding it
                    # would blink the bar back to 0 right before them.
                    progress=lambda label, fraction, done=0, total=0: (
                        None if label is None else self._dsig.model_progress.emit(gen, done, total)
                    ),
                )
                self._dsig.model_done.emit(gen, message)
            except Exception as exc:  # surfaced in the UI
                log.exception("model download/load failed")
                # The Whisper download from Hugging Face is the case netutil
                # names first: a proxy that intercepts HTTPS, an unreachable
                # host or a timeout arrived here as the whole requests
                # transport chain ("HTTPSConnectionPool(host=…): Max retries
                # exceeded …") and went straight into a one-line status label.
                # describe_error passes anything it does not recognise through
                # unchanged, so a local load failure still reads as it did.
                from . import netutil

                self._dsig.model_failed.emit(gen, netutil.describe_error(exc))

        threading.Thread(target=work, name="diag-model", daemon=True).start()

    def _on_model_progress(self, gen: int, done: int, total: int) -> None:
        """Byte progress of a running model download: into this page's bar and
        onward to the floating icon, so a multi-minute first download is
        visible with the settings window minimized too (#110).

        `total` 0 means the size could not be determined — the bar goes back to
        indeterminate rather than showing a percentage of an unknown whole.
        """
        if gen != self._diag_gen:
            return
        from .progress import format_size

        if total > 0:
            self.diag_progress.setRange(0, 100)
            self.diag_progress.setValue(int(done * 100 / total))
            self.diag_status.setText(
                f"Downloading model — {format_size(done)} of {format_size(total)}"
            )
        else:
            self.diag_progress.setRange(0, 0)  # indeterminate
            # format_size returns "" below a byte — before the first block has
            # landed there is nothing to name but the download itself.
            downloaded = format_size(done)
            self.diag_status.setText(
                f"Downloading model — {downloaded} so far" if downloaded
                else "Downloading model…"
            )
        # The label is the one captured when the download started, not a fresh
        # snapshot: this fires several times a second, and the combo may have
        # been changed meanwhile — the bytes still belong to the old model.
        self._report_progress(f"Downloading model {self._model_download_label}", done, total)

    def _on_model_done(self, gen: int, message: str) -> None:
        if gen != self._diag_gen:
            return
        self._set_diag_busy(False)
        self.diag_progress.setVisible(False)
        self._set_diag_status(message, success=True)
        self._after_model_diagnostic()

    def _on_model_failed(self, gen: int, message: str) -> None:
        if gen != self._diag_gen:
            return
        self._set_diag_busy(False)
        self.diag_progress.setVisible(False)
        self._set_diag_status(f"Model download/load failed: {message}", error=True)
        self._after_model_diagnostic()

    def _after_model_diagnostic(self) -> None:
        """Bookkeeping shared by every end of a model download or transcription
        test, success or failure: the model may just have landed on disk (the
        status card's model line flips), and the diagnostics engine may just
        have loaded it (the "Running on" line has its answer). While the VRAM
        fallback runs that copy goes again at once: it sits in the memory the
        switch is there to free (#534)."""
        if isinstance(running_config(self.app), FallbackConfig):
            try:
                self.unload_diagnostics_model()
            except Exception:
                log.exception("could not unload the test's model")
        if self._status_probed:
            self._status_timer.start()
        self._refresh_runtime_status()

    def _test_transcription(self) -> None:
        if self._diag_busy:
            return
        if self._app_busy():
            self._set_diag_status("Finish the current recording first, then run the test.")
            return
        if self._model_folder_refused():
            return
        device, reason = self._testable_microphone()
        if reason is not None:
            self._set_diag_status(reason, error=True)
            return
        from . import netutil

        snapshot = self._diag_snapshot()
        gen, cancel = self._begin_diag("tx")
        self._diag_last_snapshot = snapshot
        self._model_download_label = str(snapshot["model"])
        self.diag_progress.setRange(0, 0)  # indeterminate while the model loads
        self.diag_progress.setVisible(True)
        self._set_diag_status("Preparing model…")

        def work():
            try:
                text = self._diag.transcription_test(
                    snapshot,
                    device,
                    seconds=5.0,
                    on_status=lambda message: self._dsig.tx_status.emit(gen, str(message)),
                    on_level=lambda level: self._dsig.tx_level.emit(gen, float(level)),
                    # label=None is the watcher's "download over" call — the
                    # done/failed handlers own that moment, and forwarding it
                    # would blink the bar back to 0 right before them.
                    progress=lambda label, fraction, done=0, total=0: (
                        None if label is None else self._dsig.model_progress.emit(gen, done, total)
                    ),
                    is_cancelled=cancel.is_set,
                )
                self._dsig.tx_done.emit(gen, text)
            except Exception as exc:  # surfaced in the UI
                log.exception("transcription test failed")
                self._dsig.tx_failed.emit(gen, netutil.redact(str(exc)))

        threading.Thread(target=work, name="diag-transcribe", daemon=True).start()

    def _on_tx_level(self, gen: int, level: float) -> None:
        if gen != self._diag_gen:
            return
        # First level tick = recording started: switch the bar from the
        # indeterminate "loading model" state to a live input level meter.
        if self.diag_progress.maximum() == 0:
            self.diag_progress.setRange(0, 100)
        self.diag_progress.setValue(int(level * 100))

    def _on_tx_done(self, gen: int, text: str) -> None:
        if gen != self._diag_gen:
            return
        self._set_diag_busy(False)
        self.diag_progress.setVisible(False)
        if text:
            self._set_diag_status(f"Transcription works ✓ — result: “{text}”", success=True)
        else:
            self._set_diag_status(
                "No speech detected in the test recording — try the microphone "
                "test on the Audio page.",
                error=True,
            )
        self._after_model_diagnostic()

    def _on_tx_failed(self, gen: int, message: str) -> None:
        if gen != self._diag_gen:
            return
        self._set_diag_busy(False)
        self.diag_progress.setVisible(False)
        self._set_diag_status(f"Transcription test failed: {message}", error=True)
        self._after_model_diagnostic()

    def _mic_test_refusal(self) -> str | None:
        """The microphone test's can_start: None lets it start."""
        if self._diag_busy:
            return ""  # another test owns the recorder; its button says so
        if self._app_busy():
            return APP_BUSY_TEXT
        return self._testable_microphone()[1]

    def _on_mic_test_started(self) -> None:
        # The widget runs its own worker and cancel event; this is the busy
        # state, the hotkey pause and the notes of the other diagnostics.
        self._begin_diag("mic")

    def _on_mic_test_finished(self, outcome: str) -> None:
        if self._diag_kind != "mic":
            return  # _cancel_diagnostic has settled it already
        if outcome == CANCELLED:
            # The widget's own Cancel button: the window's half of a cancel
            # (generation, engine, cool-down) follows.
            self._cancel_diagnostic()
        else:
            self._set_diag_busy(False)

    def _test_hotkey(self) -> None:
        if self._hotkey_test is not None:
            return  # already listening
        if self._app_busy():
            # Stopping the app's listener mid-recording would lose a hold-mode
            # release, leaving the recording stuck until stopped via the overlay
            # — including a press still sitting in the queue (see _app_busy).
            self._set_hotkey_test_status("Finish the current recording first, then run the test.")
            return
        combo = self.hotkey_edit.combo().strip()
        if not Hotkeys.validate(combo):
            self._set_hotkey_test_status(
                "Invalid hotkey — fix the combination first.", error=True
            )
            return
        # Pause the app's real listeners so the test press can't start a real
        # recording behind the dialog (same pattern as _capture_hotkey). Both of
        # them: the tested combination is the microphone's, but the system-audio
        # one is just as live while the user is pressing keys at this page.
        self._stop_app_hotkeys()
        test = Hotkeys(lambda: self._dsig.hotkey_detected.emit())
        try:
            test.register(combo, mode="toggle")
        except Exception as exc:
            log.exception("could not register the test hotkey")
            self.app._register_hotkey()
            self._set_hotkey_test_status(f"Could not listen for the hotkey: {exc}", error=True)
            return
        self._hotkey_test, self.tested_hotkey = test, combo
        self._hotkey_test_gen += 1
        generation = self._hotkey_test_gen
        # No Cancel to take the focus: disabling the pressed button lets Qt
        # move it on, so note where and give it back when the test ends.
        focused = self.window().focusWidget()
        self.hotkey_test_button.setEnabled(False)
        if focused is self.hotkey_test_button:
            self._hotkey_test_refocus = (focused, self.window().focusWidget())
        self._set_hotkey_test_status(f"Press {readable_keys(combo)} now…")
        QTimer.singleShot(
            _HOTKEY_TEST_TIMEOUT_MS, lambda: self._hotkey_test_timeout(generation)
        )

    def _on_hotkey_detected(self) -> None:
        if self._hotkey_test is None:
            return
        self._finish_hotkey_test("Hotkey works ✓ — combination detected.", success=True)

    def _hotkey_test_timeout(self, generation: int) -> None:
        if self._hotkey_test is None or generation != self._hotkey_test_gen:
            return
        self._finish_hotkey_test(
            "Nothing detected within 10 s — check the combination, or set it "
            "via “Change…”.",
            error=True,
        )

    def _finish_hotkey_test(
        self, message: str, *, error: bool = False, success: bool = False
    ) -> None:
        """Stop the temporary test listener, give the global hotkey back to
        the app and show `message` (also used as the cancel path on close)."""
        test, self._hotkey_test = self._hotkey_test, None
        if test is not None:
            try:
                test.stop()
            except Exception:
                log.debug("error stopping the test hotkey listener", exc_info=True)
        generation = self._hotkey_test_gen
        QTimer.singleShot(
            _HOTKEY_TEST_LINGER_MS, lambda: self._forget_tested_hotkey(generation)
        )
        if not self._hotkey_paused:
            # Still paused = a recording diagnostic is running and owns the
            # listener; it re-registers when it ends.
            self.app._register_hotkey()
        refocus, self._hotkey_test_refocus = self._hotkey_test_refocus, None
        self.hotkey_test_button.setEnabled(True)
        # Only while the focus still sits where Qt put it (as _end_diag_cooldown).
        if refocus is not None and self.window().focusWidget() is refocus[1]:
            refocus[0].setFocus(Qt.FocusReason.OtherFocusReason)
        self._set_hotkey_test_status(message, error=error, success=success)

    def _forget_tested_hotkey(self, generation: int) -> None:
        if generation == self._hotkey_test_gen:  # no other test since
            self.tested_hotkey = ""

    def _set_hotkey_test_status(
        self, text: str, *, error: bool = False, success: bool = False
    ) -> None:
        """Show the hotkey test's status and voice it on its button, where
        the focus comes back when the test ends (see _finish_hotkey_test) —
        the label below it is never read out."""
        set_status_feedback(
            self.hotkey_test_status,
            text,
            error=error,
            success=success,
            auto_clear_ms=3000 if success else 0,
        )
        self.hotkey_test_button.setAccessibleDescription(text)

    def _cancel_diagnostics(self) -> None:
        """Stop any running diagnostic when the dialog closes: unblock the
        recording loops and give the global hotkey back to the app."""
        self._cancel_diagnostic()
        # Closing the window also aborts a running update download — silently
        # swapping the exe after the user dismissed the dialog would surprise.
        if self._update_cancel_event is not None:
            self._update_cancel_event.set()
            self._report_progress(None, 0, 0)
        # …and drops one that is downloaded and waits for a take to end.
        self._drop_ready_update()
        # Same for a running assistant test: its worker would otherwise come
        # back to a status label on a closed page. Detaching costs nothing —
        # nothing was recorded, inserted or written.
        self._cancel_assistant_test()
        # Drop the cached test transcriber so a test model (potentially GBs of
        # RAM) doesn't stay loaded after the dialog closes — App keeps a
        # reference to the closed window until Settings is opened again. A
        # still-running worker holds its own reference and finishes on the old
        # engine harmlessly; the model is freed when the last reference goes.
        self._diag = DiagnosticsEngine()
        if self._hotkey_test is not None:
            self._finish_hotkey_test("")
        # A probe still running for "Auto-configure" must not open its
        # question over a window that is gone.
        self._autoconfig_pending = False

    # ------------------------------------------------ hardware/model status

    def _refresh_hw_status(self) -> None:
        """Probe CUDA/OpenVINO/model-cache on a worker thread and fill the
        Engine page's status card. Guarded like the other diagnostics: one
        probe at a time, stale results dropped via the generation."""
        if self._hw_busy:
            return
        self._hw_busy = True
        self._hw_gen += 1
        gen = self._hw_gen
        self._set_hw_buttons_enabled(False)
        for label in (self.hw_cuda_label, self.hw_ov_label, self.hw_model_label):
            set_status_feedback(label, "Checking…", default_role="")
        snapshot = self._diag_snapshot()

        def work():
            from . import diagnostics

            # hardware_status never raises — each probe reports its own error.
            result = diagnostics.hardware_status(snapshot)
            # The values the "model" entry is about, which auto-configure
            # compares before it calls a model already downloaded.
            result["snapshot"] = snapshot
            self._dsig.hw_done.emit(gen, result)

        threading.Thread(target=work, name="diag-hw", daemon=True).start()

    def _set_hw_buttons_enabled(self, enabled: bool) -> None:
        """Enable or disable the status card's two buttons around a probe.

        Neither has a Cancel to hand the focus to, so disabling the one just
        pressed lets Qt move the focus on; note where, and the next enable
        returns it — only while it still sits there, so a user who moved on
        meanwhile keeps their place (as _end_diag_cooldown does)."""
        buttons = (self.hw_refresh_button, self.autoconfig_button)
        if not enabled:
            focused = self.window().focusWidget()
            for button in buttons:
                button.setEnabled(False)
            if focused in buttons:
                self._hw_refocus = (focused, self.window().focusWidget())
            return
        refocus, self._hw_refocus = self._hw_refocus, None
        for button in buttons:
            button.setEnabled(True)
        if refocus is not None and self.window().focusWidget() is refocus[1]:
            refocus[0].setFocus(Qt.FocusReason.OtherFocusReason)

    def _on_status_inputs_changed(self, *_args) -> None:
        # Debounced: typing in the model-folder field triggers one probe, not
        # one per keystroke. Nothing happens until the card was first probed.
        if self._status_probed:
            self._status_timer.start()

    def _maybe_refresh_status(self) -> None:
        if self._hw_busy:
            self._status_timer.start()  # retry once the running probe returns
        else:
            self._refresh_hw_status()

    def _on_hw_done(self, gen: int, result: dict) -> None:
        if gen != self._hw_gen:
            return
        self._hw_busy = False
        self._set_hw_buttons_enabled(True)
        self._hw_last = result
        self._show_status(self.hw_model_label, self._format_model_status(result["model"]))
        self._show_hw_verdicts()
        self._refresh_runtime_status()
        self._refresh_autoconfig_targets(result)
        if self._autoconfig_pending:
            self._autoconfig_pending = False
            self._offer_recommendation(result)

    @staticmethod
    def _show_status(label: QLabel, text: str) -> None:
        """Write a probe's line in the style its leading mark stands for; a line
        without one is a plain fact in normal text."""
        set_status_feedback(
            label,
            text,
            success=text.startswith("✓"),
            warning=text.startswith("⚠"),
            error=text.startswith("✗"),
            default_role="",
        )

    def _show_hw_verdicts(self, *_args) -> None:
        """Judge the last probe by the backend and device entered now: a graphics
        card this PC never had is no error until something is set to need it.
        "Checking…" stays while a probe runs, its result comes back here."""
        if self._hw_last is None or self._hw_busy:
            return
        backend = self._selected_backend()
        cuda, openvino = self._hw_last["cuda"], self._hw_last["openvino"]
        self._show_status(
            self.hw_cuda_label,
            self._format_cuda_status(cuda, backend, self.device_combo.currentText()),
        )
        self._show_status(
            self.hw_ov_label,
            self._format_openvino_status(openvino, backend, self.ov_device_combo.currentText()),
        )
        # How to get there, for whoever wants it — not part of the verdict.
        self.hw_cuda_label.setToolTip("" if cuda["available"] else _CUDA_SETUP_TIP)
        self.hw_ov_label.setToolTip("" if openvino["installed"] else _OPENVINO_SETUP_TIP)

    def _refresh_runtime_status(self) -> None:
        """Fill the "Running on" line from what is actually loaded.

        Main thread only, no probe: every transcriber keeps the resolved
        (device, precision) pair of its loaded model, so this is a property
        read. The app's own transcriber comes first — it is what a recording
        uses, and it reports nothing loaded again the moment a saved change
        invalidates its model, which is exactly when a reload is due. Failing
        that, the diagnostics engine's transcriber: "Download / load model"
        and "Test transcription" load their own from the values entered, and
        after pressing one the resolved pair is the answer the user was after
        — labelled as such, because the app still loads its own copy on the
        first recording. While the VRAM fallback runs the line names that
        engine: everything around it is about the main one.
        """
        runtime = self._runtime_of(getattr(self.app, "transcriber", None))
        running = running_config(self.app)
        if cloud_providers.is_cloud(running["backend"]):
            who = cloud_providers.describe(running)
            if isinstance(running, FallbackConfig):
                who = f"fallback engine ({who})"
            self.hw_runtime_label.setText(who)
            return
        if isinstance(running, FallbackConfig):
            text = f"fallback engine ({describe_transcriber(self.app.transcriber)}) — " + (
                "the model loads on the next recording"
                if runtime is None
                else self._format_runtime_status(runtime, self._configured_runtime(running))
            )
        elif runtime is not None:
            text = self._format_runtime_status(runtime, self._configured_runtime(running))
        else:
            # DiagnosticsEngine.runtime mirrors the transcribers' property, so
            # the same reader serves both.
            diag_runtime = self._runtime_of(self._diag)
            snapshot = self._diag_last_snapshot
            if diag_runtime is not None and snapshot is not None:
                text = self._format_runtime_status(
                    diag_runtime, self._configured_runtime(snapshot)
                ) + (
                    " — as loaded by the test below; the app loads its own model on "
                    "the first recording."
                )
            else:
                text = self._format_runtime_status(None, ("", ""))
        self.hw_runtime_label.setText(text)

    @staticmethod
    def _runtime_of(transcriber) -> tuple[str, str] | None:
        """The (device, precision) pair a transcriber reports for its loaded
        model — None for no object, nothing loaded, or an object without the
        property (a self-test stub, an older backend)."""
        if transcriber is None:
            return None
        try:
            runtime = getattr(transcriber, "runtime", None)
        except Exception:
            log.debug("could not read the transcriber runtime", exc_info=True)
            return None
        if not (isinstance(runtime, tuple) and len(runtime) == 2):
            return None
        return str(runtime[0]), str(runtime[1])

    @staticmethod
    def _configured_runtime(cfg) -> tuple[str, str]:
        """The (device, precision) pair the config (or a diagnostics snapshot —
        both index the same keys) asks for, per backend: the values whose
        "auto" the loaded model resolved."""
        backend = str(cfg["backend"])
        if backend == "openvino":
            return str(cfg["openvino_device"]), str(cfg["openvino_precision"])
        if backend == "parakeet":
            return str(cfg["device"]), str(cfg["parakeet_quantization"])
        return str(cfg["device"]), str(cfg["compute_type"])

    @staticmethod
    def _format_runtime_status(
        runtime: tuple[str, str] | None, configured: tuple[str, str]
    ) -> str:
        """"CPU · int8", plus "(auto)" when the config left the choice to the
        app — that is the case the line exists for: what did auto pick?"""
        if runtime is None:
            return "nothing loaded yet — the first recording loads the model"
        device, precision = runtime
        # A CTranslate2 probe that failed hands the choice back to the engine
        # (resolve_runtime returns the config's "auto"/"default" verbatim).
        shown_device = "chosen by the engine" if device.lower() == "auto" else device.upper()
        shown_precision = "engine default" if precision == "default" else precision
        text = f"{shown_device} · {shown_precision}"
        if any(value.lower() == "auto" for value in configured):
            text += " (auto)"
        return text

    @staticmethod
    def _format_cuda_status(
        info: dict, backend: str = "faster-whisper", device: str = "auto"
    ) -> str:
        """The CUDA line, naming the backend the verdict is about: "the
        faster-whisper backend can use it" under a Parakeet setup read as if
        the selected engine could not. A missing card is an error only for the
        setup that asks for one."""
        name = {"openvino": "OpenVINO", "parakeet": "Parakeet"}.get(backend, "faster-whisper")
        if cloud_providers.is_cloud(backend):
            name = cloud_providers.provider_name(backend)
        who = f"the {name} backend"
        if info["error"]:
            return f"✗ could not check: {info['error']}"
        if info["available"]:
            count = info["count"]
            gpus = f"{count} CUDA GPU{'s' if count != 1 else ''}"
            unused = backend == "openvino" or cloud_providers.is_cloud(backend)
            use = "does not use it" if unused else "can use it"
            return f"✓ {gpus} found — {who} {use}."
        if backend == "openvino" or cloud_providers.is_cloud(backend):
            return f"Not found — {who} does not need it."
        if device == "cuda":
            return "✗ Not found, but Device is set to cuda — choose auto or cpu."
        return f"Not found — {who} runs on the CPU."

    @staticmethod
    def _format_openvino_status(
        info: dict, backend: str = "faster-whisper", device: str = "auto"
    ) -> str:
        """The OpenVINO line; what is missing is an error only while the
        OpenVINO backend is the one selected."""
        needed = backend == "openvino"
        if info["error"]:
            return f"✗ could not check: {info['error']}"
        if not info["installed"]:
            if needed:
                return "✗ Not installed — this backend needs openvino-genai."
            return "Not installed — only the OpenVINO backend needs it."
        if not info["devices"]:
            return ("✗ " if needed else "") + (
                "Installed, but it reports no device — check the Intel driver."
            )
        listed = ", ".join(
            f"{d['device']} ({d['name']})" if d["name"] else d["device"] for d in info["devices"]
        )
        # OpenVINO numbers several of a kind: GPU.0, GPU.1.
        kinds = {str(d["device"]).split(".")[0].lower() for d in info["devices"]}
        if needed and device != "auto" and device.lower() not in kinds:
            return f"✗ No {device.upper()} found — devices: {listed}"
        return f"✓ Devices: {listed}"

    @staticmethod
    def _format_model_status(info: dict) -> str:
        if info["error"]:
            return f"⚠ {info['error']}"
        if info["cached"]:
            return f"✓ '{info['target']}' is downloaded."
        return f"'{info['target']}' is not downloaded yet — download it below."

    # ------------------------------------------------ engine auto-configure

    def _auto_configure(self) -> None:
        """"Auto-configure for this PC": recommend the engine setup for this
        machine and the language selected on this page, and fill it in on a
        yes (_offer_recommendation).

        The machine is the status card's probe: its last result of this
        window when there is one and no probe is running, else the probe is
        started — or the running one awaited — and _on_hw_done continues
        here. Never probes on this thread: the probe imports CTranslate2,
        OpenVINO and ONNX Runtime, which would freeze the window.
        """
        if self._hw_last is not None and not self._hw_busy:
            self._offer_recommendation(self._hw_last)
            return
        self._autoconfig_pending = True
        self._set_hw_buttons_enabled(False)
        self._set_autoconfig_status("Checking this PC…")
        self._refresh_hw_status()  # returns at once while a probe is running

    def _offer_recommendation(self, status: dict) -> Recommendation | None:
        """Recommend for `status` (a hardware_status result), the language
        selected in this window — not the saved one — and the target under
        "Optimize for:" and "Focus:", with live typing as ticked here, and
        compare with the values entered here. Nothing to
        change says so on the status line; otherwise `_confirm_autoconfig`
        asks before the fields are filled in. A target this PC has no device
        for says why on the status line and recommends nothing — never a
        setup on another device. Returns the recommendation, None for that."""
        target = self._selected_autoconfig_target()
        try:
            rec = recommend(
                hardware_from_status(status),
                self._selected_language(),
                target,
                self._selected_autoconfig_focus(),
                self.chk_live_typing.isChecked(),
            )
        except TargetUnavailable as exc:
            self._set_autoconfig_status(unavailable_text(target, str(exc)))
            return None
        changed = changes(rec, self._collect())
        if not changed:
            self._set_autoconfig_status(already_set_up_text(rec))
            return rec
        model_dir = self._model_folder()
        text, details = confirm_message(rec, changed, model_downloaded(rec, status, model_dir))
        if not self._confirm_autoconfig(text, details):
            self._set_autoconfig_status("")
            return rec
        self._apply_recommendation(rec)
        return rec

    def _confirm_autoconfig(self, text: str, details: str) -> bool:
        """Ask before a recommendation is filled in. A method of its own so
        the self-test can answer it without a modal dialog."""
        box = QMessageBox(self)
        box.setWindowTitle("Auto-configure for this PC")
        box.setIcon(QMessageBox.Icon.Question)
        box.setText(text)
        box.setInformativeText(details)
        use = box.addButton("Use these settings", QMessageBox.ButtonRole.AcceptRole)
        box.addButton(QMessageBox.StandardButton.Cancel)
        box.setDefaultButton(use)
        box.exec()
        return box.clickedButton() is use

    def _apply_recommendation(self, rec: Recommendation) -> list[str]:
        """Fill `rec` into the Engine fields as a pick by hand would — the
        backend first, whose change re-lists the model dropdown and shows the
        rows the other values live in. Saves nothing: the fields are unsaved
        edits like any other until Apply or Save. The language is never
        among the values. Returns the fields that could not be set, which
        the status line names as well."""
        failed = []
        for key, value in sorted(rec.values.items(), key=lambda item: item[0] != "backend"):
            if not self._set_engine_value(key, value):
                log.warning("auto-configure: the %s field has no entry for %r", key, value)
                failed.append(f"{FIELD_LABELS.get(key, key)} “{shown_value(key, value)}”")
        text = "Recommended settings filled in — press Apply or Save to keep them."
        if failed:
            text += (
                f" Could not set {', '.join(failed)}: the list has no such entry — "
                "pick it by hand."
            )
        self._set_autoconfig_status(text)
        return failed

    def _set_engine_value(self, key: str, value) -> bool:
        """Select `value` in the Engine field for `key`; False when the field
        has no such entry (or there is no field for `key`). Unlike
        _select_combo it never adds a missing entry — a recommendation the
        dropdown does not list is a bug to report, not a value to invent."""
        if key == "model":
            row = self.model_combo.findText(model_label(value))
            if row < 0 or self.model_combo.itemText(row) == CUSTOM_MODEL_LABEL:
                return False
            self.model_combo.setCurrentIndex(row)
            # What _on_model_activated records for a pick by hand: the row a
            # cancelled custom-id dialog returns to, and that a model the
            # OpenVINO filter swapped out is no longer to be restored.
            self._model_index = row
            self._model_swapped_from = None
            # The backend switch just before may have worded a swap ("your
            # previous choice comes back") that the line above cancelled.
            self._show_speech_hint(None)
            return True
        plain = {
            "device": self.device_combo,
            "compute_type": self.compute_combo,
            "openvino_device": self.ov_device_combo,
        }
        noted = {
            "openvino_precision": (self.ov_precision_combo, OPENVINO_PRECISIONS),
            "parakeet_model": (self.pk_model_combo, PARAKEET_MODELS),
            "parakeet_quantization": (self.pk_quant_combo, PARAKEET_QUANTIZATIONS),
        }
        if key == "backend":
            combo, label = self.backend_combo, backend_label(value)
        elif key in noted:
            combo, choices = noted[key]
            label = choice_label(choices, value)
        elif key in plain:
            combo, label = plain[key], str(value)
        else:
            return False
        row = combo.findText(label)
        if row < 0:
            return False
        combo.setCurrentIndex(row)
        return True

    def _selected_autoconfig_target(self) -> str:
        return normalize_target(self.autoconfig_target_combo.currentData())

    def _selected_autoconfig_focus(self) -> str:
        return normalize_focus(self.autoconfig_focus_combo.currentData())

    def _refresh_autoconfig_targets(self, status: dict) -> None:
        """Grey out the targets the probe `status` found no device for, each
        with its reason as the item's tooltip; the line below names them and
        carries the reasons in its tooltip. CPU and Auto are always available.
        A greyed-out target stays selected if it was: switching it to another
        device class is the user's call, and Auto-configure then says why it
        cannot recommend."""
        hardware = hardware_from_status(status)
        model = self.autoconfig_target_combo.model()
        missing, reasons = [], []
        for value in TARGETS:
            row = self.autoconfig_target_combo.findData(value)
            reason = unavailable_reason(hardware, value)
            model.item(row).setEnabled(not reason)
            self.autoconfig_target_combo.setItemData(
                row, reason or None, Qt.ItemDataRole.ToolTipRole
            )
            if reason:
                label = self.autoconfig_target_combo.itemText(row)
                missing.append(label)
                reasons.append(f"{label} is not available: {reason}")
        self.autoconfig_target_hint.setText(
            f"Not available on this PC: {', '.join(missing)}." if missing else ""
        )
        self.autoconfig_target_hint.setToolTip("\n".join(reasons))
        self._hw_form.setRowVisible(self.autoconfig_target_hint, bool(missing))
        self.autoconfig_target_combo.setAccessibleDescription("\n".join(reasons))

    def _clear_autoconfig_status(self, *_args) -> None:
        self._set_autoconfig_status("")

    def _set_autoconfig_status(self, text: str) -> None:
        self.autoconfig_status.setText(text)
        self._hw_form.setRowVisible(self.autoconfig_status, bool(text))
        # Focus stays on the button, and the line below it is never read out:
        # "already set up" or "press Apply or Save" would reach no screen reader.
        self.autoconfig_button.setAccessibleDescription(text)

    def done(self, result: int) -> None:
        # Covers every way the dialog closes: Save, Cancel, Esc and the
        # window's close button.
        self._cancel_diagnostics()
        self._stop_playback()  # a recording played from the History page
        # Remembered on the App for the next open (see __init__). Not written
        # to config.json: desktop coordinates do not survive a reboot that
        # brings a second monitor up late (the floating icon, see
        # agent_docs/memory_archive/2026-12.md), and the app runs all day, so
        # the session is where re-opening happens.
        try:
            self.app.settings_geometry = self.saveGeometry()
        except Exception:
            log.debug("could not remember the settings window geometry", exc_info=True)
        super().done(result)

    # ------------------------------------------------------------- updates

    def _build_updates(self, title: str) -> QWidget:
        page, layout = self._page(title)

        # Prominent top status & action banner: headline, primary action button,
        # co-located progress/cancel, and <= 5 concise release bullets with an
        # expandable full release notes view.
        banner = QFrame()
        banner.setObjectName("updateBanner")
        bv = QVBoxLayout(banner)
        bv.setContentsMargins(14, 12, 14, 12)
        bv.setSpacing(8)

        banner_top = QHBoxLayout()
        banner_top.setSpacing(12)
        banner_text = QVBoxLayout()
        banner_text.setSpacing(2)
        self.update_banner_title = QLabel("Check for updates")
        self.update_banner_title.setTextFormat(Qt.TextFormat.PlainText)
        self.update_banner_title.setStyleSheet("font-size: 11pt; font-weight: 700;")
        elastic_label(self.update_banner_title)
        banner_text.addWidget(self.update_banner_title)
        self.update_status = self._hint("Not checked yet.", elastic=True, selectable=True)
        self.update_status.setTextFormat(Qt.TextFormat.PlainText)
        banner_text.addWidget(self.update_status)
        banner_top.addLayout(banner_text, 1)

        action_col = QVBoxLayout()
        action_col.setSpacing(4)
        action_col.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        self.update_button = QPushButton("Install selected…")
        self.update_button.setProperty("accent", True)
        self.update_button.setAutoDefault(False)
        self._disable_install_button(_INSTALL_DISABLED_TIP)
        self.update_button.clicked.connect(self._install_selected_update)
        action_col.addWidget(self.update_button, 0, Qt.AlignmentFlag.AlignRight)
        self._update_platform_note = self._hint(
            "In-app updates apply to the Windows .exe build.", elastic=True
        )
        self._update_platform_note.setAlignment(Qt.AlignmentFlag.AlignRight)
        self._update_platform_note.setVisible(False)
        action_col.addWidget(self._update_platform_note)
        banner_top.addLayout(action_col)
        bv.addLayout(banner_top)

        # Co-located download progress bar and Cancel button inside the top banner.
        progress_row = QWidget()
        pr = QHBoxLayout(progress_row)
        pr.setContentsMargins(0, 0, 0, 0)
        pr.setSpacing(8)
        self.update_progress = QProgressBar()
        self.update_progress.setTextVisible(False)
        self.update_progress.setAccessibleName("Update download progress")
        self.update_progress.setToolTip("Download progress for the selected application update.")
        self.update_progress.setVisible(False)
        pr.addWidget(self.update_progress, 1)
        self.update_cancel_button = QPushButton("Cancel download")
        self.update_cancel_button.setAutoDefault(False)
        self.update_cancel_button.setVisible(False)
        self.update_cancel_button.setToolTip(
            "Stop the download — nothing is installed, the downloaded file is "
            "deleted."
        )
        self.update_cancel_button.clicked.connect(self._cancel_update_download)
        pr.addWidget(self.update_cancel_button)
        bv.addWidget(progress_row)

        # Concise <= 5 changelog bullets + toggle to expand full release notes.
        self._update_highlights_box = QWidget()
        hv = QVBoxLayout(self._update_highlights_box)
        hv.setContentsMargins(0, 2, 0, 0)
        hv.setSpacing(4)
        self._update_bullets_label = QLabel("")
        self._update_bullets_label.setTextFormat(Qt.TextFormat.RichText)
        self._update_bullets_label.setTextInteractionFlags(
            Qt.TextInteractionFlag.TextSelectableByMouse
        )
        elastic_label(self._update_bullets_label)
        hv.addWidget(self._update_bullets_label)

        notes_row = QHBoxLayout()
        notes_row.setContentsMargins(0, 0, 0, 0)
        self.update_notes_toggle = QPushButton("Show full release notes")
        self.update_notes_toggle.setProperty("link", True)
        self.update_notes_toggle.setAutoDefault(False)
        self.update_notes_toggle.setCursor(Qt.CursorShape.PointingHandCursor)
        self.update_notes_toggle.setToolTip(
            "Expand or collapse the complete GitHub release notes for the selected version."
        )
        self.update_notes_toggle.clicked.connect(self._toggle_update_notes)
        notes_row.addWidget(self.update_notes_toggle)
        notes_row.addStretch(1)
        hv.addLayout(notes_row)

        self.update_changelog = QTextBrowser()
        self.update_changelog.setAccessibleName("Changelog of the selected release")
        self.update_changelog.setToolTip("Full release notes for the selected version.")
        # NOT setOpenExternalLinks(True): that hands every non-local URL to
        # QDesktopServices, i.e. to the OS handler for whatever scheme it
        # carries — and the changelog body is whatever the releases API
        # returned, the same response updater.release_page_url() already
        # refuses to trust blindly. Links are opened by _open_changelog_link
        # instead, which only lets http(s) through.
        self.update_changelog.setOpenExternalLinks(False)
        self.update_changelog.setOpenLinks(False)
        self.update_changelog.anchorClicked.connect(self._open_changelog_link)
        self.update_changelog.setMinimumHeight(text_rows_height(self.update_changelog, 8))
        self.update_changelog.setVisible(False)
        hv.addWidget(self.update_changelog)
        self._update_highlights_box.setVisible(False)
        bv.addWidget(self._update_highlights_box)
        layout.addWidget(banner)

        card, form = self._card("This version")
        ver_row = QWidget()
        vh = QHBoxLayout(ver_row)
        vh.setContentsMargins(0, 0, 0, 0)
        vh.setSpacing(10)
        self.update_current_label = QLabel(__version__)
        # Selectable like the footer's version label, for the same bug report.
        self.update_current_label.setTextInteractionFlags(
            Qt.TextInteractionFlag.TextSelectableByMouse
        )
        vh.addWidget(self.update_current_label)
        vh.addStretch(1)
        self.update_check_button = QPushButton(_CHECK_LABEL)
        self.update_check_button.setAutoDefault(False)
        self._pin_width(self.update_check_button, _CHECK_LABEL, _CHECKING_LABEL)
        self.update_check_button.setToolTip("Fetch the latest releases from GitHub now.")
        self.update_check_button.clicked.connect(self._check_updates)
        vh.addWidget(self.update_check_button)
        form.addRow("Installed:", ver_row)
        self.chk_update_on_start = self._checkbox(
            "Check for updates on startup",
            self.cfg["update_check_on_start"],
            "On launch, quietly check the GitHub releases and notify you if a newer version exists.",
        )
        form.addRow("", self.chk_update_on_start)
        self.chk_auto_update = self._checkbox(
            "Install updates automatically",
            self.cfg["auto_update"],
            "Download, verify and install a new stable release in the background, "
            "then restart quietly in the tray — only while the app is idle.",
        )
        form.addRow("", self.chk_auto_update)
        auto_note = self._hint("", elastic=True)
        form.addRow("", auto_note)
        self._update_switches = AutoUpdateSwitches(
            self.chk_update_on_start,
            self.chk_auto_update,
            auto_note,
            self.cfg["update_check_on_start"],
            ssl_box=self.chk_insecure_ssl,
        )
        self.chk_prereleases = self._checkbox(
            "Include pre-releases",
            self.cfg["include_prereleases"],
            "Also offer pre-release (beta) builds, not just stable releases.",
        )
        form.addRow("", self.chk_prereleases)
        layout.addWidget(card)

        history_box = QGroupBox("Release history")
        hbv = QVBoxLayout(history_box)
        hbv.setSpacing(8)
        self.update_list = QListWidget()
        self.update_list.setObjectName("update_list")
        self.update_list.setAccessibleName("Release history")
        # A floor, not a cap: the list takes whatever the page has left below
        # the cards (stretch 1 further down) and never shrinks to a row or two
        # when the banner above it grows — the page scrolls instead.
        self.update_list.setMinimumHeight(text_rows_height(self.update_list, 10))
        self.update_list.currentRowChanged.connect(self._on_release_selected)
        self.update_list.setToolTip(
            "Releases, newest first: the newer ones you can install, then the version you "
            "are running (marked “installed”) and older ones. Pick one to read its "
            "changelog — you can jump straight to any newer release, skipping the ones "
            "in between."
        )
        hbv.addWidget(self.update_list)
        # In place of the list while nothing is on it: why (_reset_releases).
        self.update_empty_hint = self._hint("Not checked yet.")
        hbv.addWidget(self.update_empty_hint)

        more = QHBoxLayout()
        self.update_more_hint = self._hint("")
        more.addWidget(self.update_more_hint, 1)
        self.update_more_button = QPushButton("Show more")
        self.update_more_button.setAutoDefault(False)
        self.update_more_button.clicked.connect(self._show_more_releases)
        more.addWidget(self.update_more_button)
        hbv.addLayout(more)
        layout.addWidget(history_box, 1)
        layout.addStretch(0)  # the space the box leaves while it has no list
        self._release_box, self._updates_layout = history_box, layout
        self._sync_release_more()
        return page

    def _toggle_update_notes(self) -> None:
        showing = self.update_changelog.isHidden()
        self.update_changelog.setVisible(showing)
        self.update_notes_toggle.setText(
            "Hide full release notes" if showing else "Show full release notes"
        )

    def _set_update_banner_headline(self, text: str, *, error: bool = False) -> None:
        set_status_feedback(self.update_banner_title, text, error=error, default_role="")

    def _render_update_bullets(self, release) -> None:
        """Render up to 5 concise release highlights in the top banner."""
        import html as _html

        from . import changelog

        bullets = changelog.extract_release_bullets(release.body or "", limit=5)
        if bullets:
            items = "".join(f"<li>{_html.escape(item, quote=True)}</li>" for item in bullets)
            self._update_bullets_label.setText(
                f"<ul style='margin:2px 0 2px 16px;padding:0;'>{items}</ul>"
            )
            self._update_bullets_label.setVisible(True)
        else:
            self._update_bullets_label.setText("")
            self._update_bullets_label.setVisible(False)
        self._update_highlights_box.setVisible(True)

    def show_updates_page(self) -> None:
        """Open the Updates page and start a fresh check (used by the tray)."""
        self._show_page("Updates")
        self._updates_auto_checked = True
        self._check_updates()

    def _check_updates(self) -> None:
        if self._update_busy:
            return
        self._update_busy = True
        # Snapshot the existing release history so a failed re-check restores it
        # instead of leaving the page blank.
        if self._releases:
            self._prev_releases_snapshot = (
                list(self._releases),
                self._releases_complete,
                self._releases_newer_count,
                self._release_installed_row,
                self._releases_listed,
                self.update_list.currentRow(),
            )
        else:
            self._prev_releases_snapshot = None
        # Opening the page starts this check automatically, so the buttons are
        # dead for the length of a GitHub round trip exactly when the user
        # reaches for them. The greyed-out styling says "not now"; the label
        # says why, right where they are clicking.
        self.update_check_button.setEnabled(False)
        self.update_check_button.setText(_CHECKING_LABEL)
        self._reset_releases("Waiting for the check to finish.")
        self._disable_install_button(_INSTALL_CHECKING_TIP)
        self.update_changelog.clear()
        self._set_update_banner_headline("Checking for updates…")
        self._set_update_status("Checking for updates…")
        include_pre = self.chk_prereleases.isChecked()

        def work():
            try:
                from . import updater

                # All of them, not only the newer ones: the page is a release
                # history, and the running build's own changelog is in it.
                releases, complete = updater.fetch_release_history(include_prerelease=include_pre)
                self._usig.checked.emit(releases, complete)
            except Exception as exc:  # surfaced in the UI
                from . import netutil

                self._usig.check_failed.emit(netutil.describe_error(exc))

        threading.Thread(target=work, name="update-check", daemon=True).start()

    def _apply_release_list(
        self,
        releases: list,
        *,
        complete: bool = True,
        checked_at: str = "",
        notify_app: bool = True,
    ) -> None:
        """Render `releases` into the Updates view and sync the sidebar badge."""
        from . import updater

        stamp = checked_at or time.strftime("%H:%M")
        self._reset_releases("No releases found.")
        # Newest first (fetch_releases sorts), so the newer ones lead the list.
        self._releases = list(releases)
        self._releases_complete = complete
        newer_list = updater.newer_releases(self._releases)
        newer = len(newer_list)
        self._releases_newer_count = newer
        self._release_installed_row = updater.installed_release_index(self._releases)
        latest_newer = newer_list[0] if newer_list else None
        if newer and latest_newer is not None:
            verdict = f"{newer} newer release{'s' if newer != 1 else ''} available. "
            tag = latest_newer.tag or latest_newer.title
            size = updater.format_size(latest_newer.asset_size)
            headline = f"Update available: {tag}" + (f" ({size})" if size else "")
            self._set_update_banner_headline(headline)
        else:
            verdict = ""  # the headline says it
            self._set_update_banner_headline("Up to date")
        # The verdict stays on the page for as long as the window is open — a
        # window left open since the morning still said "latest version" in
        # the afternoon with nothing to tell it was hours old. Local wall
        # clock, the minute the answer arrived.
        self._set_update_status(f"{verdict}Checked at {stamp}.", with_headline=not verdict)
        # Sync sidebar badge and App cached state.
        row = self._nav_row.get("Updates")
        if row is not None:
            item = self.nav.item(row)
            if item is not None:
                if latest_newer is not None:
                    tag = latest_newer.tag or latest_newer.title
                    item.setText("Updates  •")
                    item.setToolTip(f"Update available: {tag}")
                else:
                    item.setText("Updates")
                    item.setToolTip("")
        if notify_app:
            record = getattr(self.app, "record_update_check", None)
            if callable(record):
                self._recording_update_check = True
                try:
                    record(list(self._releases), stamp, complete=complete)
                except Exception:
                    log.debug("could not record update check on App", exc_info=True)
                finally:
                    self._recording_update_check = False
        # Every check starts over at the default window.
        self._list_releases(updater.release_history_rows(len(self._releases), newer))
        if not self._releases:
            self.update_changelog.clear()
            self._update_highlights_box.setVisible(False)
            self._update_platform_note.setVisible(False)
            self._disable_install_button("You're on the latest version — there is nothing to install.")
            return
        # Row 0 is the latest newer release — or, with nothing newer, the
        # running build (when the list carries it), so its changelog is on
        # screen straight away.
        self.update_list.setCurrentRow(0)

    def _on_update_check_done(self, releases: list, complete: bool = True) -> None:
        self._update_busy = False
        self._prev_releases_snapshot = None
        self._end_update_check()
        self._apply_release_list(
            releases,
            complete=complete,
            checked_at=time.strftime("%H:%M"),
            notify_app=True,
        )

    def _reset_releases(self, reason: str) -> None:
        """Empty the release history — before a check, and before its result.
        `reason` is what the page says in its place while nothing is listed."""
        self.update_empty_hint.setText(reason)
        self._releases = []
        self._releases_complete = True
        self._releases_newer_count = 0
        self._release_installed_row = None
        self._releases_listed = 0
        self.update_list.clear()  # selects row -1: clears the changelog, greys the button
        self._update_highlights_box.setVisible(False)
        self._update_platform_note.setVisible(False)
        self._sync_release_more()

    def _list_releases(self, rows: int) -> None:
        """Grow the release list to its first `rows` releases.

        Appends, never rebuilds: "Show more" must keep the selection — and with
        it the changelog the user is reading.
        """
        from . import updater

        start = self._releases_listed
        for index in range(start, rows):
            release = self._releases[index]
            label = f"{release.tag or release.title}   ·   {release.date}"
            if index < self._releases_newer_count:
                # How big the download is belongs next to the version, not only
                # in the confirmation — it is the deciding factor on a slow
                # line. Only where there is a download: nothing older is offered.
                size = updater.format_size(release.asset_size)
                if size:
                    label += f"   ·   {size}"
            if release.prerelease:
                label += "   (pre-release)"
            if index == self._release_installed_row:
                label += _RELEASE_INSTALLED_MARK
            self.update_list.addItem(label)
        self._releases_listed = max(start, rows)
        if start and rows > start:
            # Below the fold of a capped list: bring the first new row into
            # view, or the click looks like it did nothing.
            self.update_list.scrollToItem(self.update_list.item(start))
        self._sync_release_more()

    def _sync_release_more(self) -> None:
        """Say how much of the release history is listed, and offer the rest.
        With nothing listed, one line says why instead of an empty box."""
        total, listed = len(self._releases), self._releases_listed
        self.update_list.setVisible(listed > 0)
        self.update_empty_hint.setVisible(not listed)
        self._updates_layout.setStretchFactor(self._release_box, 1 if listed else 0)
        # A check reads one page of releases: when GitHub filled it, older ones
        # may exist, and "all" would claim a history this list may not hold.
        fetched = f"{total} release{'s' if total != 1 else ''}"
        if not self._releases_complete:
            fetched = f"the latest {fetched}"
        self.update_more_hint.setVisible(total > 0)
        if listed >= total:
            if not self._releases_complete or total == 1:
                self.update_more_hint.setText(f"Showing {fetched}.")
            else:
                self.update_more_hint.setText(f"Showing all {fetched}.")
            self.update_more_hint.setToolTip(
                "" if self._releases_complete
                else "Older releases are on the GitHub releases page."
            )
            self.update_more_button.hide()
            return
        from . import updater

        step = min(updater.RELEASE_HISTORY_STEP, total - listed)
        self.update_more_hint.setText(f"Showing {listed} of {fetched}.")
        self.update_more_hint.setToolTip("")
        self.update_more_button.show()
        self.update_more_button.setToolTip(
            f"List the next {step} older release{'s' if step != 1 else ''} — from the "
            "last check, without asking GitHub again."
        )

    def _show_more_releases(self) -> None:
        """Append the next older releases from the list the last check fetched."""
        from . import updater

        refocus = self.focusWidget() is self.update_more_button
        self._list_releases(
            updater.release_history_rows(
                len(self._releases),
                self._releases_newer_count,
                self._releases_listed + updater.RELEASE_HISTORY_STEP,
            )
        )
        if refocus and self.update_more_button.isHidden():
            # The last step takes the button away, and Qt moves keyboard focus
            # on to whatever follows it in the Tab chain. The rows just listed
            # are where the user was heading, so focus goes to the list — its
            # current row, the changelog on screen, stays selected.
            self.update_list.setFocus(Qt.FocusReason.OtherFocusReason)

    def _on_update_check_failed(self, message: str) -> None:
        self._update_busy = False
        self._end_update_check()
        # Preserve the previously loaded release list on re-check failure so
        # transient network errors never blank out already-fetched history.
        snapshot, self._prev_releases_snapshot = self._prev_releases_snapshot, None
        if snapshot is not None:
            releases, complete, newer, installed_row, listed, prev_row = snapshot
            self._releases = releases
            self._releases_complete = complete
            self._releases_newer_count = newer
            self._release_installed_row = installed_row
            self._releases_listed = 0
            self.update_list.clear()
            self._list_releases(min(listed, len(releases)))
            if 0 <= prev_row < self.update_list.count():
                self.update_list.setCurrentRow(prev_row)
            elif self.update_list.count():
                self.update_list.setCurrentRow(0)
        else:
            self._reset_releases("The check failed — see above.")
        self._set_update_banner_headline("Update check failed", error=True)
        # Stamped like the verdict: a failure left on screen from a network
        # hiccup hours ago otherwise reads as the current state of the check.
        # The time leads, because the message's own punctuation varies.
        self._set_update_status(
            f"Tried at {time.strftime('%H:%M')}: {message}", error=True, with_headline=True
        )

    def _set_update_status(
        self, text: str, *, error: bool = False, with_headline: bool = False
    ) -> None:
        """Show an update check / download status and voice it on the
        buttons the focus sits on: Check now, and Cancel download while a
        download runs. The line itself is never read out by a screen reader,
        as with _set_diag_status. Not for the byte-progress ticks of
        _on_update_progress: they fire per 256 KB chunk and would flood a
        screen reader, so the description keeps the "Downloading …" line
        that started the transfer until its outcome replaces it — they never
        follow an error, so they need no style reset of their own.

        The headline is set first: a line that would only repeat it is hidden.
        `with_headline` reads both out where the line alone says too little."""
        self._show_update_status(text)
        set_status_error(self.update_status, error)
        if with_headline:
            text = f"{self.update_banner_title.text()}. {text}"
        self.update_check_button.setAccessibleDescription(text)
        downloading = not self.update_cancel_button.isHidden()
        self.update_cancel_button.setAccessibleDescription(text if downloading else "")

    def _show_update_status(self, text: str) -> None:
        self.update_status.setText(text)
        self.update_status.setVisible(text != self.update_banner_title.text())

    def _end_update_check(self) -> None:
        """Hand the check button back to the user (both check outcomes)."""
        self.update_check_button.setEnabled(True)
        self.update_check_button.setText(_CHECK_LABEL)

    def _disable_install_button(self, reason: str) -> None:
        """Grey the install button out and say why, right where it is clicked.

        It starts disabled and is disabled again on every outcome that offers
        nothing to install. Without a reason on the control itself a greyed-out
        accent button just reads as broken — same contract as the History
        page's export button. While no newer release is known it is not there
        at all: no row of the list could enable it.
        """
        self.update_button.setVisible(self._releases_newer_count > 0)
        self.update_button.setEnabled(False)
        self.update_button.setToolTip(reason)

    def _on_release_selected(self, row: int) -> None:
        # Any row shows its changelog — the installed and older ones included.
        if 0 <= row < len(self._releases):
            release = self._releases[row]
            self.update_changelog.setMarkdown(
                release.body or "_No changelog provided._"
            )
            self._render_update_bullets(release)
        else:
            self.update_changelog.clear()
            self._update_highlights_box.setVisible(False)
        self._sync_install_button(row)

    def _sync_install_button(self, row: int) -> None:
        """Point the install button at the release in `row`, or say why not.

        Only a newer release is offered; the running build and older ones are
        in the list for their changelogs.
        """
        self._update_platform_note.setVisible(False)
        if not 0 <= row < len(self._releases):
            self._disable_install_button(_INSTALL_DISABLED_TIP)
            return
        if self._update_busy:
            # Only a download gets here: a running check has emptied the list,
            # so the range check above answers first.
            self._disable_install_button(_INSTALL_BUSY_TIP)
            return
        if row == self._release_installed_row:
            self._disable_install_button(_INSTALL_RUNNING_TIP)
            return
        if row >= self._releases_newer_count:
            self._disable_install_button(_INSTALL_OLDER_TIP)
            return
        release = self._releases[row]
        tag = release.tag or release.title
        from . import updater

        if updater.can_self_update() and release.asset_url:
            self.update_button.setText("Download && install…")
            self.update_button.setAccessibleName(f"Update to {tag}")
            self.update_button.setToolTip(f"Download {tag} and restart to install it.")
        else:
            self.update_button.setText("Open release page")
            self.update_button.setAccessibleName(f"Open release page for {tag}")
            self.update_button.setToolTip("Open this release on GitHub to download it manually.")
            self._update_platform_note.setVisible(True)
        self.update_button.setEnabled(True)
        self.update_button.show()

    def _open_repo(self) -> None:
        """Open the GitHub project page (footer button, bottom left)."""
        self._open_project_url(REPO_URL, "project page")

    def _open_releases(self) -> None:
        """Open the GitHub releases page (footer button, bottom left)."""
        self._open_project_url(RELEASES_URL, "releases page")

    def _launch_browser(self, url: str, what: str) -> bool:
        """Hand `url` to the browser and say on the footer when that failed.

        Every way out of this window ends here, and the failure mode is the
        same for all of them: ``webbrowser.open()`` reports "no browser was
        launched" as a False return rather than by raising (no browser
        registered, a broken BROWSER env) and can still raise on top of that.
        Unreported, a control whose entire result is "a browser opened" is
        indistinguishable from one that never registered the click.

        The footer is the one row visible on every page, which is why one
        place can report for all of them. Callers are responsible for
        validating the URL first — see `_open_changelog_link`.
        """
        opened = False
        try:
            opened = webbrowser.open(url)
        except Exception:
            log.exception("could not open the %s", what)
        if not opened:
            # The URL itself stays in the tooltip; a full URL here would
            # stretch the footer and push the action buttons around.
            set_status_feedback(self.footer_status, "Could not open your browser", error=True)
        return opened

    def _open_project_url(self, url: str, what: str) -> None:
        """Hand one of the project's own URLs to the browser.

        Both are built from the REPO_URL package constant, not from
        network-supplied text, so they need none of the scheme/host checks the
        changelog and release links get.
        """
        self._launch_browser(url, what)

    def _open_changelog_link(self, url) -> None:
        """Open a link the user clicked inside a release changelog.

        Only http(s) is passed on. The changelog is markdown from the releases
        API, so its links are network-supplied text — and an OS URL handler
        takes far more than a web address (``file:``, ``mailto:``, vendor
        schemes). Same reasoning as :func:`updater.release_page_url`, which
        host-checks the release URL out of the very same API response; here the
        scheme is the part worth pinning, since a changelog may legitimately
        link anywhere on the web.
        """
        target = url.toString()
        if url.scheme().lower() not in ("http", "https"):
            log.warning("ignoring a changelog link with an unexpected scheme: %r", target)
            return
        self._launch_browser(target, "changelog link")

    def _ask_about_unsaved(self, text: str, question: str) -> int:
        """Ask what becomes of the unsaved changes: Save, Discard or Cancel."""
        box = QMessageBox(self)
        box.setWindowTitle(APP_NAME)
        box.setIcon(QMessageBox.Icon.Warning)
        box.setText(text)
        box.setInformativeText(question)
        box.setStandardButtons(
            QMessageBox.StandardButton.Save
            | QMessageBox.StandardButton.Discard
            | QMessageBox.StandardButton.Cancel
        )
        box.setDefaultButton(QMessageBox.StandardButton.Save)
        return box.exec()

    def _install_selected_update(self) -> None:
        if self._update_busy:
            # Disabled meanwhile (_sync_install_button). Past that, confirming a
            # version here would be a lie: _start_update_download refuses while
            # busy, and the download already running is the one that installs.
            log.warning("not starting an update while a check or download is running")
            return
        row = self.update_list.currentRow()
        if not 0 <= row < self._releases_newer_count:
            # The button is disabled on every other row (_sync_install_button);
            # a click that got past that anyway must not turn into a downgrade.
            log.warning("not installing release row %d — only newer releases are offered", row)
            return
        release = self._releases[row]
        from . import updater

        if not (updater.can_self_update() and release.asset_url):
            # Via updater, not release.html_url directly: the URL comes from the
            # API response and webbrowser.open() would hand any scheme to the OS.
            # This is the whole of "Install" on a build that cannot self-update,
            # so a browser that never came up must not pass for a started update.
            self._launch_browser(updater.release_page_url(release), "release page")
            return
        size = updater.format_size(release.asset_size)
        # The switch covers updates too (ADR-0006), and this dialog is the last
        # point where the user can still decide against an unauthenticated
        # program file — the checkbox on the General page was a different day.
        # netutil, not self.cfg: it holds the state the download will run with.
        from . import netutil

        insecure = ""
        if not netutil.verify():
            insecure = (
                '\n\n⚠ "Ignore SSL certificate errors" is on, so this download is not '
                "authenticated: whatever intercepts the connection could supply the "
                "program file that replaces this one. Only continue in a network you trust."
            )
        confirm = QMessageBox.question(
            self,
            APP_NAME,
            f"Download {release.tag}{f' ({size})' if size else ''} and restart "
            f"{APP_NAME} to update?\n\n"
            f"{APP_NAME} will close, replace its program file and reopen automatically.\n\n"
            f"The download is not code-signed (Windows SmartScreen may warn).{insecure}",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if confirm != QMessageBox.StandardButton.Yes:
            return
        # Installing restarts the app via force_close(), so ask about unsaved
        # settings changes now rather than silently dropping them on restart.
        if self._is_dirty():
            choice = self._ask_about_unsaved(
                "You have unsaved settings changes.",
                "Save them before updating, or discard them?",
            )
            if choice == QMessageBox.StandardButton.Save:
                if not self._apply_values():
                    return
            elif choice != QMessageBox.StandardButton.Discard:
                return
        self._start_update_download(release)

    def _start_update_download(self, release) -> None:
        if self._update_busy:
            return
        self._update_busy = True
        self._update_downloading = True
        cancel = threading.Event()
        self._update_cancel_event = cancel
        self._disable_install_button(_INSTALL_BUSY_TIP)
        self.update_check_button.setEnabled(False)
        self.update_cancel_button.setVisible(True)
        self.update_cancel_button.setEnabled(True)
        self.update_progress.setRange(0, 100)
        self.update_progress.setValue(0)
        self.update_progress.setVisible(True)
        # Named once here so every progress line can repeat which version is
        # being fetched without re-reading the (selectable) release list.
        self._update_download_label = release.tag or release.title
        self._set_update_banner_headline(f"Downloading {self._update_download_label}…")
        self._set_update_status(f"Downloading {self._update_download_label}…")
        from . import updater

        url = release.asset_url
        dest = updater.download_path_for()

        def work():
            try:
                updater.download_asset(
                    url,
                    dest,
                    progress_cb=lambda done, total: self._usig.progress.emit(done, total),
                    is_cancelled=cancel.is_set,
                    # The releases API named the asset size: anything past it
                    # (plus slack) is not the file we were promised.
                    max_bytes=updater.download_cap(release.asset_size),
                )
                if cancel.is_set():
                    # Cancel raced the last chunk — still counts as cancelled.
                    raise updater.DownloadCancelled()
                # Still on the worker thread: hashing a ~200 MB exe must not
                # block the UI, and a bad file must never reach the swap.
                self._usig.verifying.emit()
                updater.verify_download(dest, release.asset_size, release.asset_digest)
                self._usig.downloaded.emit(str(dest))
            except updater.DownloadCancelled:
                try:  # never leave a partial download next to the exe
                    dest.unlink(missing_ok=True)
                except OSError:
                    log.warning("could not remove cancelled update download %s", dest)
                self._usig.download_cancelled.emit()
            except Exception as exc:  # surfaced in the UI
                try:  # never leave a broken half-download next to the exe
                    dest.unlink(missing_ok=True)
                except OSError:
                    log.warning("could not remove failed update download %s", dest)
                from . import netutil

                self._usig.download_failed.emit(netutil.describe_error(exc))

        threading.Thread(target=work, name="update-download", daemon=True).start()

    def _on_update_verifying(self) -> None:
        if not self._update_downloading:
            return
        self.update_progress.setRange(0, 0)
        self._set_update_banner_headline(f"Verifying {self._update_download_label}…")
        self._set_update_status(f"Verifying {self._update_download_label}…")

    def _cancel_update_download(self) -> None:
        if self._ready_update is not None:
            # No worker left to confirm it: the download is done and waiting.
            self._drop_ready_update()
            self._on_update_download_cancelled()
            return
        if self._update_cancel_event is not None:
            self._update_cancel_event.set()
            self._report_progress(None, 0, 0)
        # Feedback right away; the worker confirms via download_cancelled.
        self.update_cancel_button.setEnabled(False)
        self._set_update_status("Cancelling download…")

    def _on_update_progress(self, done: int, total: int) -> None:
        from . import updater

        if total > 0:
            self.update_progress.setRange(0, 100)
            self.update_progress.setValue(int(done * 100 / total))
            text = (
                f"Downloading {self._update_download_label} — "
                f"{updater.format_size(done)} of {updater.format_size(total)}"
            )
        else:
            self.update_progress.setRange(0, 0)  # indeterminate
            # No Content-Length: the bar can only spin, so the amount already
            # downloaded is the only sign the transfer is still moving.
            text = (
                f"Downloading {self._update_download_label} — "
                f"{updater.format_size(done)} so far"
            )
        # progress_cb fires per 256 KB chunk — several hundred times for the
        # portable build. Relabel only when the text actually changed.
        if text != self.update_status.text():
            self._show_update_status(text)
        # …and onto the floating icon, so a several-hundred-MB update is
        # visible after the settings window has been minimized (#110). Already
        # on the main thread (this is a signal slot), but App.progress only
        # queues, which is exactly what the other progress sources do.
        self._report_progress(f"Downloading update {self._update_download_label}", done, total)

    def _report_progress(self, label: str, done: int, total: int) -> None:
        """Forward a download's byte count to App's icon/tray display. `label`
        None ends it. Never fatal: a stub app in the self-test has no
        progress()."""
        report = getattr(self.app, "progress", None)
        if not callable(report):
            return
        try:
            fraction = (done / total) if (label is not None and total > 0) else None
            report(label, fraction, done, total)
        except Exception:
            log.debug("could not report download progress to the app", exc_info=True)

    def _on_update_downloaded(self, path: str) -> None:
        self._ready_update = Path(path)
        if self._update_cancel_event is not None and self._update_cancel_event.is_set():
            # Cancel arrived between the worker's last check and this handler:
            # never swap the exe after the user said no.
            self._drop_ready_update()
            self._on_update_download_cancelled()
            return
        self._report_progress(None, 0, 0)  # the icon's download display is done
        self.update_progress.setRange(0, 100)
        self.update_progress.setValue(100)
        self._install_ready_update()

    def _install_ready_update(self) -> None:
        """Swap the finished download in and quit — once nothing records.

        The download runs beside dictation, so it can end in the middle of a
        take, and quitting then drops the recording. Until the take is recorded
        *and* transcribed (or a test of this window is over, its model download
        included) the file waits and the page says so. No quiet time on top,
        unlike the automatic update (ADR-0014): this restart was asked for.
        It also waits while a question or picker is open, whose answer the
        quit would take away — "Cancel the update and close?" first of all.

        The check, the swap and the quit are one step on the main thread:
        _app_busy drains the event queue first, so a hotkey press already made
        counts as a take, and a quit left to a later event would let one start
        behind the check.
        """
        busy = self._app_busy()
        if self._ready_update is None:
            return  # cancelled, or the app quit, by an event drained just now
        waits_until = ""
        if busy or (self._diag_busy and self._diag_kind != "model"):
            waits_until = "the recording is transcribed"
        elif self._diag_busy:
            waits_until = "the model is loaded"
        elif QApplication.activeModalWidget() is not None:
            waits_until = "the open dialog is closed"
        if waits_until:
            self._update_wait_timer.start()
            status = (
                f"{self._update_download_label} is downloaded. "
                f"{APP_NAME} restarts as soon as {waits_until}."
            )
            # Asked about before the download, but edited since: the restart
            # closes the window without a question.
            if self._is_dirty():
                status += " Unsaved changes in this window are lost then — Apply keeps them."
            # Every tick comes through here; a repeated line would be read out
            # again and again.
            if self.update_status.text() != status:
                self._set_update_status(status)
                self._set_update_banner_headline(f"Update ready — installs once {waits_until}")
            return
        self._update_wait_timer.stop()
        path, self._ready_update = self._ready_update, None
        from . import updater

        try:
            updater.apply_update_windows(path)
        except Exception as exc:  # surfaced in the UI
            log.exception("could not apply update")
            self._end_update_download(f"Could not apply update: {exc}", error=True)
            return
        # Quit so the detached swapper can replace the (now unlocked) exe.
        self.app._quit()

    def _drop_ready_update(self) -> None:
        """Delete a finished download that will not be installed; a no-op
        without one."""
        self._update_wait_timer.stop()
        path, self._ready_update = self._ready_update, None
        if path is None:
            return
        try:
            path.unlink(missing_ok=True)
        except OSError:
            log.warning("could not remove cancelled update download %s", path)

    def _end_update_download(self, status: str, *, error: bool = False) -> None:
        """Put the page back into its idle state after a download ended badly.

        Every non-restarting outcome routes through here — a failed download, a
        cancelled one, and a download that arrived but could not be swapped in.
        The three used to reset the page on their own and had already drifted:
        the failed-swap path left the progress bar sitting at 100 %, so "Could
        not apply update" was reported underneath a full bar that reads as
        success.
        """
        self._report_progress(None, 0, 0)  # …including the floating icon
        self._update_busy = False
        self._update_downloading = False
        self.update_cancel_button.setVisible(False)
        self.update_progress.setVisible(False)
        self.update_check_button.setEnabled(True)
        # Back to whatever the selected row offers: the list stays usable
        # during a download, and an older row picked meanwhile installs nothing.
        self._sync_install_button(self.update_list.currentRow())
        if error:
            self._set_update_banner_headline("Update failed", error=True)
        elif self._releases_newer_count and self._releases:
            latest = self._releases[0]
            tag = latest.tag or latest.title
            self._set_update_banner_headline(f"Update available: {tag}")
        else:
            self._set_update_banner_headline("Check for updates")
        self._set_update_status(status, error=error)

    def _on_update_download_failed(self, message: str) -> None:
        self._end_update_download(f"Download failed: {message}", error=True)

    def _on_update_download_cancelled(self) -> None:
        self._end_update_download("Download cancelled — nothing was installed.")

    # ---------------------------------------------------------- history UI

    def _clear_history_rows(self, keep: bool = False) -> None:
        # Remove every row widget but keep the trailing stretch — with `keep`
        # only the notes, see `_insert_history_rows`. Detach + hide
        # before deleteLater: the deletion only happens once the event loop
        # runs, and a still-parented row keeps painting until then — visible as
        # ghost rows behind the freshly inserted ones when the list is rebuilt
        # twice in one pass (page change + a finished dictation). Same fix as
        # HomePage._clear_layout.
        kept = [row for row, _shown in self._history_shown] if keep else []
        for index in reversed(range(self._history_layout.count() - 1)):
            widget = self._history_layout.itemAt(index).widget()
            if widget not in kept:
                self._drop_history_widget(widget)
        if not keep:
            self._history_shown = []

    def _drop_history_widget(self, widget: QWidget) -> None:
        """Take a row or a note out of the list, and a row's buttons out of
        the ones that follow the app's state."""
        for buttons in (self._retry_buttons, self._play_buttons):
            buttons[:] = [entry for entry in buttons if not widget.isAncestorOf(entry[0])]
        self._history_layout.removeWidget(widget)
        widget.hide()
        widget.setParent(None)
        widget.deleteLater()

    def _on_history_filter_changed(self, *_args) -> None:
        """Re-render debounced: rebuilding up to 300 transcript rows on every
        keystroke stutters, so wait until the typing pauses briefly.
        (*_args: textChanged passes the new text, which is read from the field.)"""
        self._history_filter_timer.start()

    def _refresh_history(self, keep: bool = False) -> bool:
        """Re-render the list; False when the history file could not be
        read (the page then says so), True otherwise. With `keep` a row that
        would come out the same is not built again: 300 of them block the main
        thread for a second or more, at both ends of a transcription (#534).

        The recordings kept of every take (#363, #506) come from their own
        store. One whose transcript is listed rides on that transcript's row
        (Play, Transcribe again); every other one is a row of its own among
        the transcripts, newest first — so an unreadable history.json still
        lists every recording under its note."""
        from .failed_takes_text import (
            STATUS_FAILED,
            STATUS_PENDING,
            join_recordings,
            known_status,
            merge_newest_first,
        )
        from .history import HistoryUnavailable, filter_entries

        query = self.history_filter_edit.text().strip()
        # A row shows the passage the search found: another search, other rows.
        keep = keep and query == self._history_query
        self._history_query = query
        self._history_rendered = True
        self._history_day = time.localtime(time.time())[:3]
        self._history_filter_timer.stop()  # a pending re-render is this one
        self._clear_history_rows(keep)
        takes = self._recording_entries()
        # The take the app is transcribing right now: the newest "pending"
        # one while it processes a fresh take (a retry reads a settled one).
        newest_pending = next(
            (take["id"] for take in takes if take.get("status") == STATUS_PENDING), None
        )
        processing = getattr(self.app, "state", "idle") == "processing"
        self._transcribing_take = (
            newest_pending
            if processing and not getattr(self.app, "retrying_take", None)
            else None
        )
        try:
            stored = self.app.history.entries()
        except HistoryUnavailable as exc:
            self._render_unreadable_history(exc, recordings=bool(takes))
            self._insert_history_rows(1, takes)
            return False
        stored, unjoined = join_recordings(stored, takes) if takes else (stored, [])
        # Deleting nothing is not a destructive action worth offering.
        self.history_clear_button.setEnabled(bool(stored or takes))
        if takes:
            self.history_clear_button.setToolTip(
                "Permanently delete every stored transcript and every kept recording."
            )
        else:
            self.history_clear_button.setToolTip(
                "Permanently delete every stored transcript."
                if stored
                else "Nothing to delete — no transcripts are stored."
            )
        if not stored and not unjoined:
            self._set_history_export([], query)
            self._set_history_count("")
            # "No transcripts yet" promises the list will fill up — which is a
            # lie once history is switched off. Say which of the two empty
            # states this is, and where to change it.
            self._history_layout.insertWidget(0, self._hint(
                "No transcripts yet — the text of your next dictation shows up here."
                if self.cfg["history_enabled"]
                else "History is off — new transcripts are not stored. Turn on "
                "“Keep a history of transcribed text” in the settings above to collect them."
            ))
            self._insert_history_rows(1, [])
            return True
        listed = merge_newest_first(stored, unjoined) if unjoined else stored
        # A recording without a transcript has no text, so only a date-like
        # term (or an exclusion) can match it — which is what its row shows.
        entries = filter_entries(listed, query)
        # Every match, not just the rendered ones: the render limit is a
        # scrolling concern, an export that silently stopped at 300 of 5000
        # transcripts would be a data-loss trap. Transcripts only — a
        # recording without one has no text to export.
        self._set_history_export([e for e in entries if not e.get("recording_only")], query)
        if query:
            count = f"{len(entries)} of {len(listed)} match"
        else:
            count = f"{len(stored)} transcript{'s' if len(stored) != 1 else ''}"
            # Not the take being transcribed: its transcript is on the way, and
            # naming it for that moment would wrap the label and move the list.
            left = sum(take.get("id") != self._transcribing_take for take in unjoined)
            if left:
                alone = f"{left} recording{'s' if left != 1 else ''} without a transcript"
                count = f"{count} · {alone}" if stored else alone
        self._set_history_count(count)
        if not entries:
            # A filtered-to-empty list must not look like an empty history —
            # name the search term and how to get back to the full list.
            # (The export set was already cleared above with these entries.)
            self._history_layout.insertWidget(0, self._hint(
                f"No transcript matches “{query}”. Clear the search field above "
                "to see all of them again."
            ))
            self._insert_history_rows(1, [])
            return True
        # The cap is a scrolling concern for the transcripts (up to 5000) and
        # the recordings whose transcription went fine or heard no speech (up
        # to MAX_TAKES = 500 of those). A failed or unfinished recording is
        # always rendered: a notification sends the user here to retry it,
        # and a row below the cap could not be reached at all.
        exempt = (STATUS_FAILED, STATUS_PENDING)
        shown, rendered, capped, alone = [], 0, 0, 0
        for entry in entries:
            recording = bool(entry.get("recording_only"))
            if not recording or known_status(entry.get("status")) not in exempt:
                capped += 1
                alone += recording
                if rendered >= _HISTORY_RENDER_LIMIT:
                    continue
                rendered += 1
            shown.append(entry)
        insert_at = 0
        if capped > rendered:
            noun = "transcripts" if not alone else "transcripts and recordings"
            note = self._hint(
                f"Showing the {rendered} most recent of {capped} matching {noun}."
                if query
                else f"Showing the {rendered} most recent of {capped} {noun}."
            )
            self._history_layout.insertWidget(insert_at, note)
            insert_at += 1
        self._insert_history_rows(insert_at, shown)
        return True

    def _insert_history_rows(self, insert_at: int, entries: list[dict]) -> None:
        """Make the list show a row per entry — a transcript's or a
        recording's own — from layout index `insert_at` on. The rows
        `_clear_history_rows` kept stay where their entry is still the same,
        and the others go."""
        shown = [
            (entry, bool(entry.get("recording_only")) and entry["id"] == self._transcribing_take)
            for entry in entries
        ]
        places = {_history_key(entry): place for place, (entry, _busy) in enumerate(shown)}
        kept: dict[int, QWidget] = {}
        last = -1
        for row, was in self._history_shown:
            place = places.get(row.property("historyKey"), -1)
            if place > last and shown[place] == was:
                kept[place], last = row, place
            else:
                self._drop_history_widget(row)
        self._history_shown = []
        before: QWidget = self._history_scroll
        for place, (entry, _busy) in enumerate(shown):
            row = kept.get(place)
            if row is None:
                if entry.get("recording_only"):
                    row = self._recording_row(entry)
                else:
                    row = self._history_row(entry)
                # Which row it is, so a re-render can put the focus back on it.
                row.setProperty("historyKey", _history_key(entry))
                self._history_layout.insertWidget(insert_at + place, row)
                # A new row joins the end of the window's Tab chain, behind Save.
                tab_after(before, row)
            self._history_shown.append((row, shown[place]))
            before = next(reversed(_tab_controls(row)), before)
        self._sync_retry_buttons()  # a kept row's may still read "Retrying…"

    def _recording_entries(self) -> list[dict]:
        """The kept recordings, newest first, each marked "recording_only"
        (until `join_recordings` pairs it with its transcript) — none when the
        store cannot be listed (logged once, not on every keystroke): the
        transcripts must still render."""
        store = getattr(self.app, "failed_takes", None)
        if store is None:
            return []
        try:
            takes = store.entries()
        except Exception:
            if not self._failed_takes_logged:
                log.exception("could not list the kept recordings")
                self._failed_takes_logged = True
            return []
        self._failed_takes_logged = False
        return [{**take, "recording_only": True} for take in takes]

    def _recording_row(self, entry: dict) -> QWidget:
        """A kept recording with no transcript in the history (#363, #506):
        its stamp and what became of it (`row_status`: failed, no speech,
        transcribing, or a transcript that is gone), Play, Retry or Transcribe
        again, Delete…, the error where there is one, and what was recorded
        until when. str() everywhere: the store normalizes its entries, but
        they come from a hand-editable directory."""
        from .failed_takes_text import STATUS_FAILED, STATUS_OK, describe, row_status

        row = _HistoryRow(entry)
        header, rv = row.header, row.lines
        take_id = str(entry.get("id", ""))
        which = f"from {row.stamp}" if row.stamp else "in this row"
        failed = entry.get("status") == STATUS_FAILED
        retranscribe = entry.get("status") == STATUS_OK
        text, role, detail = row_status(
            entry, transcribing=bool(take_id) and take_id == self._transcribing_take
        )
        # Text, not only a colour: the row has no transcript, and this is
        # what says why.
        status = QLabel(text)
        status.setProperty("role", role)
        header.addSpacing(8)
        header.addWidget(status)
        header.addStretch(1)
        header.addWidget(self._play_button(take_id, which, describe(entry)))
        retry_btn = quiet_button(*(_RETRANSCRIBE_LABELS if retranscribe else _RETRY_LABELS))
        retry_btn.setAutoDefault(False)
        retry_btn.clicked.connect(
            lambda _checked=False, t=take_id, b=retry_btn, r=retranscribe: (
                self._retry_failed_take(t, b, r)
            )
        )
        header.addWidget(retry_btn)
        delete_btn = quiet_button("Delete…")
        delete_btn.setProperty("destructive", True)
        # Named per row, like a transcript row's buttons (see _history_row).
        noun = "failed recording" if failed else "recording"
        delete_btn.setAccessibleName(f"Delete the {noun} {which}")
        delete_btn.setToolTip(
            "Permanently delete this recording's audio. It can no longer be played "
            "or transcribed again."
        )
        delete_btn.clicked.connect(
            lambda _checked=False, e=entry, r=row: self._delete_recording(e, r)
        )
        header.addWidget(delete_btn)
        if retranscribe:
            name = f"Transcribe the recording {which} again"
        else:
            name = f"Retry the {noun} {which}"
        self._retry_buttons.append((retry_btn, delete_btn, take_id, name, retranscribe))
        self._label_retry_button(retry_btn, delete_btn, take_id, name, retranscribe)

        if detail:
            # Plain text and elastic: an exception message is arbitrary text,
            # and often carries a path — an unbreakable word that widens the
            # page. Selectable from the keyboard and a Tab stop, like a
            # transcript row's text (see _history_row): the message is what a
            # bug report or a search needs, and a screen reader must reach it
            # by Tab — the row has no other text.
            error = QLabel(detail)
            error.setTextFormat(Qt.TextFormat.PlainText)
            error.setWordWrap(True)
            error.setTextInteractionFlags(
                Qt.TextInteractionFlag.TextSelectableByMouse
                | Qt.TextInteractionFlag.TextSelectableByKeyboard
            )
            error.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
            elastic_label(error)
            rv.addWidget(error)
        rv.addWidget(self._hint(describe(entry), elastic=True))
        return row

    def _label_retry_button(
        self,
        retry_btn: QPushButton,
        delete_btn: QPushButton,
        take_id: str,
        name: str,
        retranscribe: bool = False,
    ) -> None:
        """Set a recording's Retry (or Transcribe again, on one that has a
        transcript) for the app's state: "Retrying…" / "Transcribing…" on the
        take being transcribed again, disabled with the reason while anything
        else records or transcribes (App refuses a retry then), enabled from
        idle. Delete… is off only on the take being transcribed, for the first
        time (its text would arrive all the same, #534) or again."""
        retrying = take_id and getattr(self.app, "retrying_take", None) == take_id
        idle = getattr(self.app, "state", "idle") == "idle"
        transcribing = not idle and bool(take_id) and take_id == self._transcribing_take
        label, busy = _RETRANSCRIBE_LABELS if retranscribe else _RETRY_LABELS
        retry_btn.setAccessibleName(name)
        delete_btn.setEnabled(not (retrying or transcribing))
        if retrying:
            retry_btn.setText(busy)
            retry_btn.setEnabled(False)
            retry_btn.setToolTip("This recording is being transcribed again.")
        elif not idle:
            retry_btn.setText(label)
            retry_btn.setEnabled(False)
            retry_btn.setToolTip(
                "Available once the current recording or transcription is finished."
            )
        else:
            retry_btn.setText(label)
            retry_btn.setEnabled(True)
            if not self.cfg["history_enabled"]:
                goes = (
                    "The history is off, so the transcript goes to the clipboard and the "
                    "recording stays until it expires"
                )
            elif retranscribe:
                goes = "The new transcript replaces the one in the history"
            else:
                goes = "The transcript is added to the history at the time it was recorded"
            retry_btn.setToolTip(
                "Transcribe this recording again with the current engine settings. "
                f"{goes} — nothing is inserted at the cursor."
            )

    def _sync_retry_buttons(self) -> None:
        """Relabel every rendered recording's Retry / Transcribe again and
        Delete… for the app's state, and "Transcribe a file…" below them."""
        idle = getattr(self.app, "state", "idle") == "idle"
        ready = idle and bool(self.cfg["history_enabled"])
        if not ready and self.focusWidget() is self.history_file_button:
            # Qt would pass the focus of the disabled button on to Clear history….
            self.history_filter_edit.setFocus(Qt.FocusReason.OtherFocusReason)
        self.history_file_button.setEnabled(ready)
        if not self.cfg["history_enabled"]:
            tip = "The history is off, and a file's transcript goes nowhere else."
        elif not idle:
            tip = "Available once the current recording or transcription is finished."
        else:
            tip = (
                "Pick an audio or video file of up to an hour, such as a voice memo or a "
                "recorded call. It is transcribed with the engine in use, and the transcript "
                "appears in this list."
            )
        self.history_file_button.setToolTip(tip)
        for retry_btn, delete_btn, take_id, name, retranscribe in list(self._retry_buttons):
            try:
                self._label_retry_button(retry_btn, delete_btn, take_id, name, retranscribe)
            except RuntimeError:
                pass  # a row deleted since the last render

    def _retry_failed_take(
        self, take_id: str, button: QPushButton, retranscribe: bool = False
    ) -> None:
        """Retry / Transcribe again: ask App to transcribe the kept audio
        again. The button says so at once — App only picks the event up on
        its next poll, and a second click in between would queue a second
        retry."""
        row = next((r for r in self._history_rows() if r.isAncestorOf(button)), None)
        if row is not None and self.focusWidget() is button:
            # Qt would pass the focus of the disabled button on to Delete….
            stops = (w for w in _tab_controls(row) if w.isEnabled() and w is not button)
            next(stops, self.history_filter_edit).setFocus(Qt.FocusReason.OtherFocusReason)
        button.setText(_RETRANSCRIBING_LABEL if retranscribe else _RETRYING_LABEL)
        button.setEnabled(False)
        self.app.post("retry_take", take_id)

    # -------------------------------------------------- kept-recording playback

    def _play_button(self, take_id: str, which: str, detail: str) -> QPushButton:
        """A row's Play button for its kept recording — "Stop" while that one
        plays (`_toggle_playback`). `detail` (`failed_takes_text.describe`)
        goes into its tooltip."""
        button = quiet_button(_PLAY_LABEL, _STOP_PLAY_LABEL)
        button.setAutoDefault(False)
        button.clicked.connect(lambda _checked=False, t=take_id: self._toggle_playback(t))
        self._play_buttons.append((button, take_id, which, detail))
        self._label_play_button(button, take_id, which, detail)
        return button

    def _label_play_button(self, button: QPushButton, take_id: str, which: str, detail: str) -> None:
        playing = bool(take_id) and take_id == self._playing_take
        recording = getattr(self.app, "state", "idle") == "recording"
        available = getattr(self.app, "player", None) is not None
        button.setText(_STOP_PLAY_LABEL if playing else _PLAY_LABEL)
        button.setAccessibleName(
            f"Stop playing the recording {which}" if playing else f"Play the recording {which}"
        )
        button.setEnabled(available and (playing or not recording))
        if not available:
            button.setToolTip("Playback is not available.")
        elif playing:
            button.setToolTip("Stop playing this recording.")
        elif recording:
            button.setToolTip("Available once the recording is finished.")
        else:
            button.setToolTip(f"Play this recording on the default output device. {detail}")

    def _sync_play_buttons(self) -> None:
        """Relabel every rendered Play button for what plays and the app's state."""
        for button, take_id, which, detail in list(self._play_buttons):
            try:
                self._label_play_button(button, take_id, which, detail)
            except RuntimeError:
                pass  # a row deleted since the last render

    def _toggle_playback(self, take_id: str) -> None:
        """Play a kept recording, or stop it when it is the one playing.
        Starting one stops another; a recording that is gone is reported by
        the player (`playback.Player`), which never raises here."""
        player = getattr(self.app, "player", None)
        if player is None:
            return
        if take_id == self._playing_take:
            self._stop_playback()
            return
        path = None
        store = getattr(self.app, "failed_takes", None)
        if store is not None:
            try:
                path = store.wav_path(take_id)
            except Exception:
                log.exception("could not look up the kept recording %s", take_id)
        try:
            player.play(path, lambda t=take_id: self._playback_ended(t))
        except Exception:
            log.exception("could not start playing the kept recording %s", take_id)
            return
        self._playing_take = take_id
        self._sync_play_buttons()

    def _playback_ended(self, take_id: str) -> None:
        """The player's end handler (main thread): the row's button reads
        Play again. Ignored for a playback another one replaced."""
        if take_id != self._playing_take:
            return
        self._playing_take = None
        self._sync_play_buttons()

    def _stop_playback(self, take_id: str | None = None) -> None:
        """Stop the recording this window plays — any, or only `take_id`."""
        playing = getattr(self, "_playing_take", None)
        if playing is None or (take_id is not None and take_id != playing):
            return
        player = getattr(self.app, "player", None)
        if player is not None:
            try:
                player.stop()
            except Exception:
                log.exception("could not stop the playback")
        self._playback_ended(playing)

    def _render_unreadable_history(self, problem: Exception, *, recordings: bool = False) -> None:
        """The History page for a history file that could not be read.

        The page used to show "No transcripts yet — the text of your next
        dictation shows up here." for this, which is the opposite of what
        happened: the transcripts are still in the file, and the sentence sent
        the user off to dictate a new one. So this names the file, says the
        stored text is untouched, and points at the one action that helps.

        "Clear history…" stays *enabled* here, against the rule right above it
        that a destructive button is only offered when there is something to
        destroy: it is the only way back to a working history (it writes
        without reading — see `TranscriptHistory.clear`), and the file it
        replaces is one nothing in this app can read anyway. Its tooltip says
        exactly that, so the click is not a surprise.

        Export and "Copy all" are emptied like every other path that has no
        entries — handing out an empty export of a history that exists would
        be the same false answer in a file.

        Logs nothing of its own on purpose: `TranscriptHistory._load` already
        writes the failure with its traceback, and this runs again for every
        keystroke in the search field above — a second line here would double
        a log that is already one entry per re-render.

        `recordings`: the kept recordings are listed below the note (they live
        in their own store, #363, #506), so the note must not claim that
        nothing is listed.
        """
        self._set_history_export([], self.history_filter_edit.text().strip())
        self._set_history_count("")
        self.history_clear_button.setEnabled(True)
        self.history_clear_button.setToolTip(
            "Start a new, empty history. The unreadable file is replaced — copy "
            "anything you still want out of it first."
        )
        # Elastic and selectable: the sentence carries a file path, which is an
        # unbreakable word that would otherwise widen the page — and a path the
        # user cannot select is a path they cannot paste into the file manager.
        listed = (
            "No transcript is listed and none is stored until it can be read again "
            "(the recordings below are kept separately)"
            if recordings
            else "Nothing is listed and nothing is stored until it can be read again"
        )
        self._history_layout.insertWidget(0, self._hint(
            f"The transcript history could not be read ({problem}). {listed} — your "
            "transcripts are still in that file, untouched, so open it in a text "
            "editor if you need them. “Clear history…” below starts a new, empty "
            "one. The log file has the details.",
            elastic=True,
            selectable=True,
        ))

    def _history_row(self, entry: dict) -> QWidget:
        # str(): the store normalizes this, but the value is untrusted input and
        # a non-string would raise inside QLabel — mirrors HomePage._recent_row.
        text = str(entry.get("text", ""))
        row = _HistoryRow(entry)
        header, rv = row.header, row.lines
        header.addStretch(1)
        # Every row repeats the same two labels, so a screen reader reads
        # "Copy button, Delete button" once per transcript with nothing to tell
        # them apart — and Delete is destructive. The timestamp beside them is
        # a sibling label, not a real label relation, so the row has to be
        # named on the buttons themselves (same reasoning as HomePage's cards) —
        # with the full stamp, which stays true when the label's "Today" does not.
        which = f"from {row.stamp}" if row.stamp else "in this row"
        copy_btn = quiet_button("Copy")
        copy_btn.setToolTip("Put the full transcript back on the clipboard.")
        copy_btn.setAccessibleName(f"Copy the transcript {which}")
        copy_btn.clicked.connect(lambda _checked=False, t=text, b=copy_btn: self._copy_history(t, b))
        header.addWidget(copy_btn)
        # The take's recording, while it is kept (#506): play it, or have it
        # transcribed again — the new transcript replaces this one.
        recording = entry.get("recording")
        take_id = str(recording.get("id", "")) if isinstance(recording, dict) else ""
        retranscribe_btn = None
        if take_id:
            from .failed_takes_text import describe

            header.addWidget(self._play_button(take_id, which, describe(recording)))
            retranscribe_btn = quiet_button(*_RETRANSCRIBE_LABELS)
            retranscribe_btn.setAutoDefault(False)
            retranscribe_btn.clicked.connect(
                lambda _checked=False, t=take_id, b=retranscribe_btn: (
                    self._retry_failed_take(t, b, True)
                )
            )
            header.addWidget(retranscribe_btn)
        delete_btn = quiet_button("Delete…")
        delete_btn.setProperty("destructive", True)
        delete_btn.setAccessibleName(f"Delete the transcript {which}")
        delete_btn.setToolTip(
            "Permanently delete this one transcript"
            + (" and its recording" if take_id else "")
            + ". The rest of the history is kept."
        )
        delete_btn.clicked.connect(
            lambda _checked=False, e=entry, r=row: self._delete_history_entry(e, r)
        )
        header.addWidget(delete_btn)
        if retranscribe_btn is not None:
            name = f"Transcribe the recording of the transcript {which} again"
            self._retry_buttons.append((retranscribe_btn, delete_btn, take_id, name, True))
            self._label_retry_button(retranscribe_btn, delete_btn, take_id, name, True)

        from .history import match_preview

        # A recorded meeting is up to fifteen minutes of speech in one row, and
        # rendered in full it buries every dictation under it. Long transcripts
        # therefore start collapsed; Copy, Delete, Export and the search still
        # see the whole text — only the label is shortened, to its opening or to
        # the passage a search found.
        shown, truncated = match_preview(text, self._history_query)
        body = QLabel(shown)
        # Plain text, never Qt's AutoText guess — same reasoning as
        # HomePage._recent_row: a stored transcript whose first line looks like
        # markup would be rendered as HTML, so the History page would show
        # something other than the text Copy/Export hand back.
        body.setTextFormat(Qt.TextFormat.PlainText)
        body.setWordWrap(True)
        # Selectable from the keyboard too, and a Tab stop: the context menu
        # below acts on the selection, so with the mouse flag alone "Add a
        # text replacement" (and copying part of a transcript) was mouse-only,
        # and a screen reader could not reach the transcript text by Tab.
        # Qt gives a keyboard-selectable label only ClickFocus, so the focus
        # policy has to be raised by hand.
        body.setTextInteractionFlags(
            Qt.TextInteractionFlag.TextSelectableByMouse
            | Qt.TextInteractionFlag.TextSelectableByKeyboard
        )
        body.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        # Arrives with the toggle below: expanding a row swaps in the full
        # transcript, which is exactly where a long unbreakable token (a URL, a
        # dictated hash) turns up — and a wrapping label demands its longest
        # word as its minimum width, clipping every card on the page. The Home
        # page's recent rows already carry this guard for the same reason.
        elastic_label(body)
        # Its own context menu: the label's built-in one only copies, and a
        # misheard word spotted here is exactly what a text replacement fixes.
        body.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        body.customContextMenuRequested.connect(
            lambda pos, label=body: self._show_history_text_menu(label, pos)
        )
        rv.addWidget(body)
        if truncated:
            more_row = QHBoxLayout()
            # The label in line with the text: the button's padding and border
            # (theme.py) reach into the row's margin.
            more_row.addSpacing(-9)
            # Not pinned to the wider label: nothing stands beside it.
            more_btn = quiet_button(_HISTORY_MORE_LABEL)
            more_btn.setAutoDefault(False)
            # Named per row for the reason Copy and Delete are: a screen reader
            # otherwise reads "Show more button" once per collapsed transcript
            # with nothing to tell them apart.
            # Name and tooltip are set by the same helper the toggle uses, so
            # the collapsed and the expanded wording can only ever be written
            # once (see _label_history_toggle).
            self._label_history_toggle(more_btn, which, expanded=False)
            more_btn.clicked.connect(
                lambda _checked=False, b=more_btn, label=body, full=text, short=shown, w=which: (
                    self._toggle_history_row(b, label, full, short, w)
                )
            )
            more_row.addWidget(more_btn)
            more_row.addStretch(1)
            rv.addLayout(more_row)
        return row

    def _show_history_text_menu(self, label: QLabel, pos) -> None:
        """Run `_history_text_menu` at `pos` and drop it afterwards — one menu
        per right-click would otherwise pile up until the window closes."""
        menu = self._history_text_menu(label)
        menu.exec(label.mapToGlobal(pos))
        menu.deleteLater()

    def _history_text_menu(self, label: QLabel) -> QMenu:
        """The right-click menu of a History transcript: Copy and Select all,
        as the label's own menu offers them, plus "Add a text replacement" for
        the selected word.

        Whisper mis-hears the same word the same way every time, and this page
        is where that is seen — but turning it into a rule meant remembering
        the spelling, opening the Engine page and typing the line by hand.
        Built separately from showing it so the self-test can read the entries.
        """
        from .replacements import _MAX_RULE_SELECTION, replacement_rule_for

        # Owned by the window, not the row: a finished dictation rebuilds every
        # History row, and a menu parented to a deleted label would go with it
        # while it is still open.
        menu = QMenu(self)
        menu.setToolTipsVisible(True)
        # Qt hands a selection across a line break back with U+2029 in it;
        # the clipboard gets the line break the transcript really has.
        selected = label.selectedText().replace("\u2029", "\n")
        # The shortcuts the label's own menu shows beside these two: on the
        # label they work without the menu, which is what the hint teaches.
        copy = menu.addAction("Copy")
        copy.setShortcut(QKeySequence(QKeySequence.StandardKey.Copy))
        copy.setEnabled(bool(selected))
        copy.triggered.connect(lambda _checked=False, t=selected: copy_to_clipboard(t))
        select_all = menu.addAction("Select all")
        select_all.setShortcut(QKeySequence(QKeySequence.StandardKey.SelectAll))
        select_all.triggered.connect(lambda _checked=False: self._select_all_text(label))
        menu.addSeparator()
        heard = replacement_rule_for(selected)
        if heard is None:
            add = menu.addAction("Add a text replacement…")
            add.setEnabled(False)
            add.setToolTip(
                "Select the word that was misheard first — on one line, at most "
                f"{_MAX_RULE_SELECTION} characters."
            )
            return menu
        shown = heard if len(heard) <= 32 else heard[:32].rstrip() + "…"
        add = menu.addAction(f"Add a text replacement for “{shown}”…".replace("&", "&&"))
        add.setToolTip(
            "Opens Settings → Engine → Text replacements with a new rule for this "
            "word — type how it should be written, then save."
        )
        add.triggered.connect(lambda _checked=False, h=heard: self._add_replacement_rule(h))
        return menu

    @staticmethod
    def _select_all_text(label: QLabel) -> None:
        """Select the whole label — unless the row was rebuilt (and the label
        deleted) while its menu was open, which leaves nothing to select."""
        try:
            label.setSelection(0, len(label.text()))
        except RuntimeError:
            log.debug("History row was rebuilt before Select all ran")

    def _add_replacement_rule(self, heard: str) -> None:
        """Append `heard => heard` to the Text replacements field and open it
        with the right-hand side selected, so typing the correct spelling is
        all that is left.

        The rule starts as a no-op on purpose: a window saved before anything
        was typed must not delete the word from every transcript, which is
        what an empty right-hand side does. The Try field gets the word, so
        its result line answers what the rule makes of it while it is typed.
        Nothing is saved here — the field counts as an unsaved change like any
        other edit.
        """
        edit = self.replacements_edit
        current = edit.toPlainText()
        separator = "" if not current or current.endswith("\n") else "\n"
        cursor = edit.textCursor()
        cursor.movePosition(QTextCursor.MoveOperation.End)
        cursor.insertText(f"{separator}{heard} => {heard}")
        end = cursor.position()
        cursor.setPosition(end - len(heard))
        cursor.setPosition(end, QTextCursor.MoveMode.KeepAnchor)
        self.replacements_try_edit.setText(heard)
        self._go_to_setting("Engine", edit)
        edit.setTextCursor(cursor)
        edit.ensureCursorVisible()

    @staticmethod
    def _label_history_toggle(button: QPushButton, which: str, *, expanded: bool) -> None:
        """Name a History row's Show more / Show less button for its state.

        Qt reads an explicit accessible name *instead of* a button's text
        (QAccessibleButton::text), so a name written once at construction
        survives every toggle: an expanded row kept announcing "Show the full
        transcript from …" on the button that now collapses it, and its
        tooltip kept promising the same. Both have to move with the label,
        and a row still has to be told apart from the one below it — which is
        why the name carries `which` in either direction.
        """
        if expanded:
            button.setAccessibleName(f"Collapse the transcript {which}")
            button.setToolTip(
                "Show this transcript shortened again. Copy and Export always "
                "hand over the whole text, collapsed or not."
            )
            return
        button.setAccessibleName(f"Show the full transcript {which}")
        button.setToolTip(
            "Show this transcript in full. Copy and Export always hand over "
            "the whole text, collapsed or not."
        )

    def _toggle_history_row(
        self, button: QPushButton, label: QLabel, full: str, collapsed: str, which: str
    ) -> None:
        """Expand or re-collapse the one History row this button belongs to.

        The state lives on the button rather than in a set of expanded
        entries: a finished dictation leaves the other rows as they are, and
        where `_refresh_history` rebuilds every row from scratch (every
        keystroke in the search field does that), a
        remembered expansion would have to be matched back onto rows that no
        longer exist — and matching a transcript by index is the mistake
        `TranscriptHistory.remove` exists to avoid.
        """
        expanded = button.text() == _HISTORY_MORE_LABEL
        label.setText(full if expanded else collapsed)
        button.setText(_HISTORY_LESS_LABEL if expanded else _HISTORY_MORE_LABEL)
        self._label_history_toggle(button, which, expanded=expanded)

    def _copy_history(self, text: str, button: QPushButton) -> None:
        # Reports a failed clipboard write on the button — see copy_with_feedback.
        copy_with_feedback(text, button)

    def _set_history_count(self, text: str) -> None:
        """Show how many transcripts the search matches and voice it on the
        search field. The list filters as the user types, focus stays in the
        field, and the count beside it is never read out — so a screen reader
        user could not tell whether a term matched anything."""
        self.history_count_label.setText(text)
        self.history_filter_edit.setAccessibleDescription(text)

    def _set_history_export(self, entries: list[dict], query: str) -> None:
        """Remember what an export would write and label both buttons after it.

        Kept in step with the rendered list from one place, so neither
        "Export…" nor "Copy all" can ever hand out a different set of
        transcripts than the one on screen — including the filtered one, which
        is what makes the search field useful for exporting or copying a single
        project's dictations.
        """
        self._history_export_entries = list(entries)
        self.history_export_button.setEnabled(bool(entries))
        self.history_copy_all_button.setEnabled(bool(entries))
        if not entries:
            self.history_export_button.setToolTip(
                "Nothing to export — no transcript is listed."
            )
            self.history_copy_all_button.setToolTip(
                "Nothing to copy — no transcript is listed."
            )
        elif query:
            plural = "s" if len(entries) != 1 else ""
            self.history_export_button.setToolTip(
                f"Save the {len(entries)} matching transcript{plural} to a text "
                "file. Clear the search field to export all of them."
            )
            self.history_copy_all_button.setToolTip(
                f"Copy the {len(entries)} matching transcript{plural} to the "
                "clipboard as one block, newest first, each with its date. "
                "Clear the search field to copy all of them."
            )
        else:
            plural = "s" if len(entries) != 1 else ""
            self.history_export_button.setToolTip(
                f"Save all {len(entries)} transcript{plural} to a text file, newest first."
            )
            self.history_copy_all_button.setToolTip(
                f"Copy all {len(entries)} transcript{plural} to the clipboard as "
                "one block, newest first, each with its date."
            )

    def _copy_all_history(self) -> None:
        """Put every listed transcript on the clipboard in one block.

        The same set and the same rendering as "Export…" (`format_entries`), so
        the two can never disagree about what "the listed transcripts" means —
        only the destination differs. Reports a failed clipboard write on the
        button itself, like every other Copy in this window.
        """
        entries = list(self._history_export_entries)
        if not entries:
            return
        from .history import format_entries

        text = format_entries(entries)
        if not text:
            # Every listed entry had empty text — possible only for a
            # hand-edited history file, and a silent no-op would read as a
            # broken button.
            QMessageBox.warning(
                self, APP_NAME, "The listed transcripts contain no text to copy."
            )
            return
        if copy_with_feedback(text, self.history_copy_all_button, label="Copy all"):
            log.info("copied %d transcripts to the clipboard", len(entries))

    def _export_history(self) -> None:
        """Write the listed transcripts to a text file the user picks.

        The history is the only copy of what was dictated, and until now it
        could only leave the app one transcript at a time through the Copy
        button. Failures are reported: an unwritable path (a full disk, a
        read-only stick, a folder that vanished) must not look like a
        successful save of everything the user has ever dictated.

        The dialog opens in the previous export's folder, else in Documents —
        never in the process's working directory, which is where a bare file
        name used to put it (see history.export_start_path).
        """
        global _last_export_dir
        entries = list(self._history_export_entries)
        if not entries:
            return
        from .history import export_start_path, format_entries

        suggested = time.strftime("listen-to-me-transcripts-%Y-%m-%d.txt")
        documents = QStandardPaths.writableLocation(
            QStandardPaths.StandardLocation.DocumentsLocation
        )
        start = export_start_path(suggested, _last_export_dir, documents)
        path, _filter = QFileDialog.getSaveFileName(
            self, "Export transcripts", start, "Text files (*.txt);;All files (*)"
        )
        if not path:
            return
        try:
            with open(path, "w", encoding="utf-8") as fh:
                fh.write(format_entries(entries))
        except Exception as exc:
            log.exception("could not export the transcript history to %s", path)
            # A line naming an earlier, successful export must not sit under
            # this failure as if it described it.
            self.history_export_status.hide()
            QMessageBox.warning(
                self, APP_NAME, f"Could not write the file:\n{path}\n\n{exc}"
            )
            return
        log.info("exported %d transcripts to %s", len(entries), path)
        # Only a write that worked moves the starting folder: a folder the file
        # could not be written to is the last place the next export should open.
        _last_export_dir = str(Path(path).parent)
        self._flash_button(self.history_export_button, "Exported ✓", "Export…")
        plural = "s" if len(entries) != 1 else ""
        # str(Path): the dialog hands back forward slashes on Windows too, and
        # a path pasted into Explorer should look like the ones it shows.
        self.history_export_status.setText(
            f"Exported {len(entries)} transcript{plural} to {Path(path)}"
        )
        self.history_export_status.show()

    def _transcribe_file(self) -> None:
        """"Transcribe a file…": have App transcribe a file the user picks,
        like a recording (`audio_file`)."""
        global _last_audio_dir
        from .audio_file import DIALOG_FILTER

        start = _last_audio_dir or QStandardPaths.writableLocation(
            QStandardPaths.StandardLocation.DocumentsLocation
        )
        path, _filter = QFileDialog.getOpenFileName(
            self, "Transcribe a file", start, DIALOG_FILTER
        )
        if path:
            _last_audio_dir = str(Path(path).parent)
            self.app.post("transcribe_file", path)

    @staticmethod
    def _flash_button(button: QPushButton, message: str, label: str) -> None:
        """Confirm a one-shot action on the button itself — see
        qtutil.flash_button, which the first-run wizard shares."""
        flash_button(button, message, label)

    def _delete_history_entry(self, entry: dict, row: QWidget | None = None) -> None:
        """Delete the one transcript this row shows.

        Confirmed, like "Clear history": the store keeps no undo, and the text
        is gone the moment the file is rewritten. The row's own values are
        handed to the store rather than its position — see
        TranscriptHistory.remove for why an index would be the wrong handle.
        A delete that matched nothing (the entry was trimmed away by a
        recording made while this page sat open) must not look like it worked:
        the list is re-rendered either way and says so.

        A transcript whose recording is still kept (#506) loses it too — the
        question says so. Only once the transcript is off the disk, though,
        and in one step with it (`then` of TranscriptHistory.remove): a
        history that cannot be read or written keeps both, which is what the
        message then says (#534).
        """
        from .history import HistoryUnavailable

        text = str(entry.get("text", ""))
        preview = text.replace("\n", " ")
        if len(preview) > 80:
            preview = preview[:80].rstrip() + "…"
        recording = entry.get("recording")
        take_id = recording.get("id") if isinstance(recording, dict) else None
        place = self._history_row_index(row)
        confirm = QMessageBox.question(
            self, APP_NAME,
            f"Delete this transcript?\n\n{preview}\n\n"
            + ("Its recording is deleted as well. " if take_id else "")
            + "The history keeps no other copy, so this cannot be undone.",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if confirm != QMessageBox.StandardButton.Yes:
            return
        removed = False
        unreadable = False
        failed = False
        audio_kept = False

        def remove_recording() -> None:
            nonlocal audio_kept
            try:
                self.app.failed_takes.remove(take_id)
            except Exception:
                log.exception("could not delete the recording of the transcript")
                audio_kept = True

        if take_id:
            self._stop_playback(take_id)
        try:
            removed = self.app.history.remove(
                text, entry.get("time"), then=remove_recording if take_id else None
            )
        except HistoryUnavailable:
            # Nothing was deleted, and saying "no longer in the history" here
            # would report the transcript as gone when the whole file is what
            # could not be read. _refresh_history below puts the page into the
            # state that explains it; this message only has to not lie.
            log.exception("could not delete the transcript")
            unreadable = True
        except Exception:
            # The file could not be rewritten: the row comes straight back on
            # the refresh below, and "no longer in the history" would be false.
            log.exception("could not delete the transcript")
            failed = True
        view = self._history_view()
        self._refresh_history(keep=True)
        self._restore_history_view(*view)
        self._focus_history_row(place)
        if unreadable:
            QMessageBox.warning(
                self, APP_NAME,
                "The transcript history could not be read, so nothing was deleted — "
                "your transcripts are still in the file. See the note on this page.",
            )
        elif failed:
            QMessageBox.warning(
                self, APP_NAME,
                "The history file could not be written, so nothing was deleted. "
                "See the log file.",
            )
        elif not removed:
            QMessageBox.warning(
                self, APP_NAME,
                "That transcript is no longer in the history"
                + (" and its recording is deleted" if take_id and not audio_kept else "")
                + " — the list has been refreshed.",
            )
        if audio_kept:
            QMessageBox.warning(
                self, APP_NAME,
                "The recording of that transcript could not be deleted — its file could "
                "not be removed. See the log file.",
            )

    def _history_rows(self) -> list[QWidget]:
        """The rendered History rows, top to bottom (the notes left out)."""
        layout = self._history_layout
        widgets = (layout.itemAt(i).widget() for i in range(layout.count()))
        return [w for w in widgets if isinstance(w, _HistoryRow)]

    def _history_row_index(self, row: QWidget | None) -> int | None:
        """Where `row` sits among the rendered History rows, or None."""
        rows = self._history_rows()
        return rows.index(row) if row in rows else None

    def _focus_history_row(self, place: int | None) -> None:
        """After a Delete… re-rendered the list, put the focus on the row that
        took the deleted one's place (or the new last one). Qt drops it on
        Refresh above the list once the focused button is gone, and a keyboard
        user would Tab through every row again to get back (WCAG 2.4.3). Only
        after `_restore_history_view`: rows not laid out yet all claim the top
        of the list, and making one visible scrolled there (#534)."""
        if place is None:
            return
        rows = self._history_rows()
        controls = _tab_controls(rows[min(place, len(rows) - 1)]) if rows else []
        target = next((w for w in controls if w.isEnabled()), None)
        if target is None:
            target = self.history_filter_edit  # the list is empty now
        else:
            self._history_scroll.ensureWidgetVisible(target)
        target.setFocus(Qt.FocusReason.OtherFocusReason)

    def _history_focus(self) -> tuple[str | None, int]:
        """The History row holding the keyboard focus, as its key, and which
        of its controls has it — for a re-render no Delete… asked for (a take
        finished, a retry stored its transcript): rows shift with a new take,
        so its place would point at the wrong row."""
        focused = self.focusWidget()
        if focused is None:
            return None, 0
        for row in self._history_rows():
            if row.isAncestorOf(focused):
                controls = _tab_controls(row)
                slot = controls.index(focused) if focused in controls else 0
                return row.property("historyKey"), slot
        return None, 0

    def _restore_history_focus(self, key: str | None, slot: int) -> None:
        """Put the focus back on control `slot` of the row `key` names (its
        first enabled one when that is disabled now), or on the search field
        when the row is gone — not above the list, where Qt drops it once the
        focused control is deleted (WCAG 2.4.3)."""
        if key is None:
            return
        row = next((r for r in self._history_rows() if r.property("historyKey") == key), None)
        controls = _tab_controls(row) if row is not None else []
        target = controls[slot] if slot < len(controls) else None
        if target is None or not target.isEnabled():
            target = next((w for w in controls if w.isEnabled()), None)
        if target is None:
            target = self.history_filter_edit
        target.setFocus(Qt.FocusReason.OtherFocusReason)

    def _history_view(self) -> tuple[int, str | None, int]:
        """What the History list shows: its scroll position, the key of the
        topmost visible row and where that starts in the viewport. No key at
        the very top, where a new take's row is meant to come into view."""
        value = self._history_scroll.verticalScrollBar().value()
        viewport = self._history_scroll.viewport()
        for row in self._history_rows() if value > 0 else ():
            top = row.mapTo(viewport, QPoint(0, 0)).y()
            if top + row.height() > 0:
                return value, row.property("historyKey"), top
        return value, None, 0

    def _restore_history_view(self, value: int, key: str | None, top: int) -> None:
        """Scroll the re-rendered list so the row `key` names is where it was,
        whatever was added above it — or back to `value` without that row: Qt
        scrolls along when the focused control is deleted. What is new in the
        list, the note above the rows included, is laid out here already: Qt
        would do that with the next events, and paint the list in the wrong
        place until then."""
        rows = self._history_rows()
        row = next((r for r in rows if r.property("historyKey") == key), None)
        if value > 0:
            for index in range(self._history_layout.count() - 1):  # not the stretch
                self._history_layout.itemAt(index).widget().show()
            self._history_layout.activate()
            QApplication.sendEvent(self._history_scroll, QEvent(QEvent.Type.LayoutRequest))
        bar = self._history_scroll.verticalScrollBar()
        bar.setValue(value)
        if row is not None:
            now = row.mapTo(self._history_scroll.viewport(), QPoint(0, 0)).y()
            bar.setValue(bar.value() + now - top)

    def _delete_recording(self, entry: dict, row: QWidget | None = None) -> None:
        """Delete one kept recording that has no transcript listed, confirmed
        like a transcript's Delete…: its audio is the only copy of what was
        said. A delete that failed or found nothing is said, never left to
        look like it worked."""
        from .failed_takes_text import delete_prompt

        place = self._history_row_index(row)
        confirm = QMessageBox.question(
            self, APP_NAME,
            delete_prompt(entry),
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if confirm != QMessageBox.StandardButton.Yes:
            return
        removed = failed = False
        self._stop_playback(entry.get("id"))
        try:
            removed = self.app.failed_takes.remove(entry.get("id"))
        except Exception:
            log.exception("could not delete the kept recording")
            failed = True
        view = self._history_view()
        self._refresh_history(keep=True)
        self._restore_history_view(*view)
        self._focus_history_row(place)
        if failed:
            QMessageBox.warning(
                self, APP_NAME,
                "The recording could not be deleted — its file could not be removed. "
                "See the log file.",
            )
        elif not removed:
            QMessageBox.warning(
                self, APP_NAME,
                "That recording is no longer kept — the list has been refreshed.",
            )

    def _clear_history(self) -> None:
        from .history import HistoryUnavailable, clear_prompt

        count: int | None
        try:
            count = len(self.app.history.entries())
        except HistoryUnavailable:
            # The stored entries cannot be counted, so "there is nothing to
            # delete" is not an answer this may give — and clearing is exactly
            # what repairs such a file (see _render_unreadable_history).
            count = None
        recordings = len(self._recording_entries())
        if count == 0 and not recordings:
            return
        # The count is the whole history, read from the file — not the rows on
        # screen, which a search term may have narrowed (clear_prompt says so).
        filtered = bool(self.history_filter_edit.text().strip())
        confirm = QMessageBox.question(
            self, APP_NAME,
            clear_prompt(count, filtered, recordings=recordings),
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if confirm != QMessageBox.StandardButton.Yes:
            return
        cleared = takes_cleared = True
        self._stop_playback()
        store = getattr(self.app, "failed_takes", None)

        def clear_recordings() -> None:
            # Whatever the listing above said: a recording that could not be
            # listed (and so was not counted) still holds audio, and "Clear"
            # promises it is gone.
            nonlocal takes_cleared
            if store is None:
                return
            try:
                store.clear()
            except Exception:
                log.exception("could not delete the kept recordings")
                takes_cleared = False

        # In one step with the transcripts and only once those are gone (`then`
        # of TranscriptHistory.remove): a history that cannot be written keeps
        # the recordings too, and a retry running now does not store its
        # transcript in the history this just emptied. Also when none was
        # stored before the question: a take may have finished meanwhile, and
        # would be left with a transcript but no recording.
        try:
            self.app.history.clear(then=clear_recordings)
        except Exception:
            # Logged by the store. The list keeps every transcript, which
            # without a word reads as a click that never registered. With none
            # stored there is nothing a recording has to be kept for — on a
            # full disk they are what makes room.
            cleared = count == 0
            if cleared:
                clear_recordings()
        self._refresh_history()
        if not cleared:
            QMessageBox.warning(
                self, APP_NAME,
                "The history file could not be written, so nothing was deleted. "
                "See the log file.",
            )
        if not takes_cleared:
            QMessageBox.warning(
                self, APP_NAME,
                "Not every kept recording could be deleted — some of their audio "
                "is still kept. See the log file.",
            )

    # --------------------------------------------------- selection readers

    def _selected_language(self) -> str:
        return language_from_label(self.language_combo.currentText())

    def _selected_backend(self) -> str:
        return backend_from_label(self.backend_combo.currentText())

    def _selected_clipboard_mode(self) -> str:
        return clipboard_copy_from_label(self.clipboard_combo.currentText())

    def _build_beep_row(self) -> QWidget:
        """Sound, preview and volume of the start/stop cue — one row under
        its checkbox. The choices come from `sounds.CHOICES`, so a style added
        or retired there needs no change here."""
        row = QWidget()
        lay = QHBoxLayout(row)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(8)
        sound_label = QLabel("Sound:")
        self.beep_sound_combo = QComboBox()
        for key, label in sounds.CHOICES:
            self.beep_sound_combo.addItem(label, key)
        # Normalized, not raw: a hand-edited or retired style shows the one
        # that will actually play.
        style, volume = beep_cue(self.cfg)
        self.beep_sound_combo.setCurrentIndex(max(0, self.beep_sound_combo.findData(style)))
        self.beep_sound_combo.setToolTip("The sound played when a recording starts and stops.")
        sound_label.setBuddy(self.beep_sound_combo)
        self.beep_play_button = QPushButton("Play")
        self.beep_play_button.setToolTip("Play the selected sound's start and stop cue.")
        self.beep_play_button.setAccessibleName("Play the selected start and stop sound")
        self.beep_play_button.clicked.connect(self._preview_beep)
        self.beep_volume_label = QLabel("Volume:")
        self.beep_volume_slider = QSlider(Qt.Orientation.Horizontal)
        self.beep_volume_slider.setRange(0, 100)
        self.beep_volume_slider.setPageStep(10)
        self.beep_volume_slider.setValue(volume)
        self.beep_volume_slider.setAccessibleName("Start and stop sound volume, in percent")
        self.beep_volume_label.setBuddy(self.beep_volume_slider)
        self.beep_volume_value = QLabel()
        # Room for "100 %" up front, so the slider does not jump as the value grows.
        self.beep_volume_value.setMinimumWidth(
            self.beep_volume_value.fontMetrics().horizontalAdvance("100 %")
        )
        self.beep_volume_slider.valueChanged.connect(
            lambda value: self.beep_volume_value.setText(f"{value} %")
        )
        self.beep_volume_value.setText(f"{volume} %")
        self.beep_sound_combo.currentIndexChanged.connect(self._sync_beep_controls)
        for widget in (
            sound_label, self.beep_sound_combo, self.beep_play_button, self.beep_volume_label
        ):
            lay.addWidget(widget)
        lay.addWidget(self.beep_volume_slider, 1)
        lay.addWidget(self.beep_volume_value)
        return row

    def _build_stop_cue_row(self) -> QWidget:
        """When the stop cue plays (`choices.STOP_CUE_TIMES`)."""
        row = QWidget()
        lay = QHBoxLayout(row)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(8)
        label = QLabel("Stop sound:")
        self.beep_stop_combo = QComboBox()
        for value, text in STOP_CUE_TIMES:
            self.beep_stop_combo.addItem(text, value)
        self.beep_stop_combo.setCurrentIndex(
            self.beep_stop_combo.findData(stop_cue_time(self.cfg["beep_stop_at"]))
        )
        self.beep_stop_combo.setToolTip(
            "Play the stop sound at once when a recording stops, or when it is transcribed."
        )
        label.setBuddy(self.beep_stop_combo)
        lay.addWidget(label)
        lay.addWidget(self.beep_stop_combo)
        lay.addStretch(1)
        return row

    def _sync_beep_controls(self) -> None:
        """The cue row follows its checkbox and, like it, greys out off
        Windows; the volume slider also greys out for the classic beep, which
        winsound.Beep plays at a fixed volume."""
        on = sys.platform == "win32" and self.chk_beep.isChecked()
        classic = self.beep_sound_combo.currentData() == sounds.CLASSIC
        self.beep_sound_combo.setEnabled(on)
        self.beep_play_button.setEnabled(on)
        self.beep_stop_combo.setEnabled(on)
        for part in (self.beep_volume_label, self.beep_volume_slider, self.beep_volume_value):
            part.setEnabled(on and not classic)
        self.beep_volume_slider.setToolTip(
            "The classic beep has a fixed volume."
            if classic
            else "Volume of the start and stop sound."
        )

    def _preview_beep(self) -> None:
        """Play the selected sound as a recording would: the start cue, then
        the stop cue a moment later — on a timer, never a sleep on the UI
        thread. Unsaved values on purpose: this is the way to try them."""
        style = self.beep_sound_combo.currentData()
        volume = int(self.beep_volume_slider.value())
        play = sounds.play
        play(style, "start", volume)
        QTimer.singleShot(800, self, lambda: play(style, "stop", volume))

    def _on_clipboard_mode_changed(self) -> None:
        """“Always” owns the clipboard, so the restore option cannot also apply.

        Putting the previous content back would wipe the transcript that mode
        just promised to keep. The injector ignores the restore in that case —
        a checkbox that stays tickable while nothing acts on it would be the
        silent no-op this project keeps running into, so grey it out and say
        why. The stored value is untouched and returns with another mode.
        """
        always = self._selected_clipboard_mode() == "always"
        self.chk_restore.setEnabled(not always)
        self._clipboard_hint.setText(
            "“Always” keeps the transcript on the clipboard — the previous content "
            "is not restored while that mode is selected."
            if always
            else ""
        )
        # Hidden rather than empty: an always-present blank line would leave a
        # gap in the group for the mode nearly everyone runs.
        self._clipboard_hint.setVisible(always)

    def _on_backend_changed(self) -> None:
        """Show only the Engine rows that apply to the selected backend, and
        re-list the model dropdown for what that backend can run."""
        backend = self._selected_backend()
        fw = backend == "faster-whisper"
        openvino = backend == "openvino"
        parakeet = backend == "parakeet"
        cloud = cloud_providers.is_cloud(backend)
        swapped_out = self._reload_model_combo(backend)
        form, advanced = self._engine_form, self._engine_advanced_form
        # Each backend's own model list, in the same place. Hidden, the Whisper
        # model keeps its value for the way back.
        form.setRowVisible(self.model_combo, not (parakeet or cloud))
        form.setRowVisible(self.pk_model_combo, parakeet)
        self.cloud_fields.show(backend if cloud else "")
        # Nothing of it applies to an engine that does not run here.
        form.setRowVisible(self.engine_advanced, not cloud)
        for row in (self.hw_model_label, self._model_dir_row):
            self._model_form.setRowVisible(row, not cloud)
        self.model_download_button.setVisible(not cloud)
        if not cloud:
            self._local_backend = backend
        self.fallback_card.main_changed(
            backend, {**self._diag_snapshot(), "backend": self._local_backend}
        )
        # Parakeet shares the CUDA/CPU device choice with faster-whisper; the
        # remaining Whisper decode options apply to faster-whisper only.
        advanced.setRowVisible(self.device_combo, fw or parakeet)
        advanced.setRowVisible(self.compute_combo, fw)
        advanced.setRowVisible(self.beam_spin, fw)
        advanced.setRowVisible(self.cpu_threads_spin, fw)
        advanced.setRowVisible(self.chk_vad, fw)  # VAD is faster-whisper only
        advanced.setRowVisible(self.ov_device_combo, openvino)
        advanced.setRowVisible(self.ov_precision_combo, openvino)
        advanced.setRowVisible(self.pk_quant_combo, parakeet)
        # Parakeet runs its own models (the "Parakeet model" row), which either
        # auto-detect the language or know only one, and takes no prompt —
        # none of these are sent to it. Grey them out instead of leaving
        # fields that silently do nothing (the Home page names the language
        # the Parakeet model uses instead). Values are kept.
        self.model_combo.setEnabled(not parakeet)
        self.language_combo.setEnabled(not parakeet)
        self.initial_prompt_edit.setEnabled(not parakeet)
        self.initial_prompt_window_hint.setEnabled(not parakeet)
        self._show_speech_hint(swapped_out)
        self._refresh_advanced_summary()
        self._show_hw_verdicts()
        # Live typing (General page) needs faster-whisper's segment timestamps,
        # so the option is greyed out for the other backends — the hint under
        # it says so. The stored value is kept either way.
        self.chk_live_typing.setEnabled(fw)
        self._update_live_typing_hint()
        self._update_live_preview_hint()

    def _refresh_advanced_summary(self, *_args) -> None:
        """Name the values of the folded "Advanced" rows, those the selected
        backend uses; CPU threads and the VAD filter only off their default."""
        backend = self._selected_backend()
        precision = {
            "openvino": self.ov_precision_combo, "parakeet": self.pk_quant_combo,
        }.get(backend, self.compute_combo)
        device = self.ov_device_combo if backend == "openvino" else self.device_combo
        # The dropdowns note their choices: "int8 (recommended — …)".
        parts = [
            f"Device {device.currentText()}",
            f"precision {precision.currentText().split(' ')[0]}",
        ]
        if backend == "faster-whisper":
            parts.append(f"beam {self.beam_spin.value()}")
            threads = self.cpu_threads_spin.value()
            if threads:
                parts.append(f"{threads} CPU thread{'' if threads == 1 else 's'}")
            if not self.chk_vad.isChecked():
                parts.append("no VAD")
        self.engine_advanced.set_summary(" · ".join(parts))

    def _selected_model(self) -> str:
        label = self.model_combo.currentText()
        if label == CUSTOM_MODEL_LABEL:
            # The sentinel never survives _on_model_activated; if it is ever
            # current anyway (programmatic selection), fall back to the saved
            # model instead of storing the sentinel text as a model id.
            return self.cfg["model"]
        return model_from_label(label)

    def _show_speech_hint(self, swapped_out: str | None) -> None:
        """Word the hint for the selected backend, and say it on both dropdowns
        it explains: a screen reader stays on the one just used and would never
        learn from the label below that the model was switched along."""
        text = self._speech_hint_text(self._selected_backend(), swapped_out)
        self._speech_hint.setText(text)
        self._engine_form.setRowVisible(self._speech_hint, bool(text))
        for combo in (self.backend_combo, self.model_combo):
            combo.setAccessibleDescription(f"{text} {combo.toolTip()}")

    @staticmethod
    def _speech_hint_text(backend: str, swapped_out: str | None) -> str:
        """The hint under the model dropdown: what the selected backend does
        with the model + language above it. Never leaves a narrowed list or a
        replaced selection unexplained — that would just look broken."""
        if cloud_providers.is_cloud(backend):
            return ""  # the rows of a hosted engine say where recordings go
        if backend == "parakeet":
            return (
                "Parakeet handles the language itself; your Whisper model and language are kept."
            )
        if backend == "openvino":
            listed = "Only models with an OpenVINO version are listed."
            if swapped_out is None:
                return listed
            return (
                f"“{swapped_out}” has no OpenVINO version — switched to "
                f"“{openvino_alternative(swapped_out)}”. {listed} Your previous "
                "choice comes back when you leave this backend."
            )
        return (
            "Downloaded on first use. “Custom model id…” takes any CTranslate2 model "
            "from Hugging Face."
        )

    @staticmethod
    def _live_typing_problem(hotkey: str, mode: str) -> str | None:
        """Why live typing could not run with this hotkey and mode (None = it
        can) — the rule of App._live_typing_gate, which otherwise skips the
        feature for the take with nothing but a log line.

        Hold mode needs a key the app neither holds a chord with (a modifier)
        nor presses itself while typing (a character key or Space) — either
        would end the recording mid-sentence; toggle mode only rules out a
        bare typable key. An invalid combination reports nothing: the hotkey
        check owns that error.
        """
        if not Hotkeys.validate(hotkey):
            return None
        try:
            has_modifier, has_typable = Hotkeys.combo_flags(hotkey)
        except Exception:
            log.exception("could not analyze the hotkey combo %r", hotkey)
            return None
        shown = readable_keys(hotkey)
        if mode == "hold":
            if has_modifier:
                return (
                    f"“{shown}” contains a modifier key (Ctrl/Alt/Shift/Win). In hold "
                    "(push-to-talk) mode live typing needs a modifier-free key such as F9."
                )
            if has_typable:
                return (
                    f"“{shown}” contains a key that typing itself presses (a character "
                    "key or Space), which would end a hold-mode recording mid-sentence. "
                    "Use a key such as F9."
                )
        elif has_typable and not has_modifier:
            return (
                f"“{shown}” is a bare character key that live typing itself would press, "
                "stopping the recording mid-sentence. Add a modifier or use a key such as F9."
            )
        return None

    @staticmethod
    def _live_typing_mute_problem(target: dict) -> str:
        """Why live typing could not run next to this mute target, which
        integrations.modifier_hold_target named."""
        return (
            f"muting “{target['name'] or 'an app'}” holds {readable_keys(target['hotkey'])} "
            "down while you speak, and text typed under a held Ctrl/Alt/Shift/Win would turn "
            "into shortcuts. Under Integrations, set that app to “Toggle mute” or give it a key "
            "without a modifier, or turn live typing off."
        )

    def _update_live_preview_hint(self, *_args) -> None:
        """Say under the live preview box what it sends to a cloud engine."""
        if getattr(self, "_live_preview_hint", None) is None:
            return  # Engine is built before Overlay
        text = self.cloud_fields.live_text_hint()
        self._show_box_hint(self.chk_o_live, self._live_preview_hint, text)

    @staticmethod
    def _show_box_hint(box: QCheckBox, hint: QLabel, text: str) -> None:
        """Show `text` in the line under `box`, and voice it with the box: the
        line is never read out. The tooltip goes along, which it replaces."""
        hint.setText(text)
        hint.setVisible(bool(text))
        box.setAccessibleDescription(f"{text} {box.toolTip()}" if text else "")

    def _update_live_typing_hint(self, *_args) -> None:
        """Say under the live-typing box why it is greyed out or would stay
        off, instead of leaving that to the tooltip and a log line.

        Three reasons, one label: the backend (the box is disabled, and a
        greyed-out control with no visible reason reads as broken — same rule
        as the Parakeet note under the model rows), the hotkey (see
        _live_typing_problem) and an app muted with a held modifier (edited on
        the Integrations page, so _on_page_changed calls this as well). Hidden
        when none applies. Slot for several signals whose arguments are not
        needed, hence *_args.
        """
        if getattr(self, "backend_combo", None) is None:
            return  # General is built before Engine; _on_backend_changed calls again
        backend = self._selected_backend()
        text = ""
        if backend != "faster-whisper":
            name = {"openvino": "OpenVINO", "parakeet": "Parakeet"}.get(
                backend, cloud_providers.provider_name(backend)
            )
            text = (
                f"Not available with the {name} backend — live typing needs the "
                "segment timing only faster-whisper provides. Your choice is kept; "
                "pick faster-whisper on the Engine page to use it."
            )
        elif self.chk_live_typing.isChecked():
            mode = "hold" if self.rb_hold.isChecked() else "toggle"
            problem = self._live_typing_problem(self.hotkey_edit.combo().strip(), mode)
            # The Integrations page is built after this ran for the first time.
            if problem is None and getattr(self, "_target_rows", None):
                target = modifier_hold_target({
                    "mute_while_recording": self.chk_mute_enabled.isChecked(),
                    "targets": [row.values() for row in self._target_rows],
                })
                problem = target and self._live_typing_mute_problem(target)
            if problem is not None:
                text = f"Live typing would stay off: {problem} Save refuses this combination."
        self._show_box_hint(self.chk_live_typing, self._live_typing_hint, text)

    def _fill_model_combo(self, backend: str, model: str) -> None:
        """(Re)list the model dropdown for `backend` and select `model`.

        Signals stay blocked while the items are swapped, so no half-built list
        reaches the status card; the closing setCurrentIndex emits once."""
        presets = [preset for preset, _ in models_for_backend(backend)]
        labels = [model_label(preset) for preset in presets]
        if model not in presets:
            # An unlisted id (custom dialog, hand-edited file) or a preset this
            # backend cannot run: keep it selectable verbatim instead of
            # silently resetting the user's model to item 0.
            labels.append(model)
        labels.append(CUSTOM_MODEL_LABEL)
        blocked = self.model_combo.blockSignals(True)
        try:
            self.model_combo.clear()
            self.model_combo.addItems(labels)
        finally:
            self.model_combo.blockSignals(blocked)
        row = self.model_combo.findText(model_label(model) if model in presets else model)
        self.model_combo.setCurrentIndex(max(0, row))

    def _reload_model_combo(self, backend: str) -> str | None:
        """Re-list the model dropdown for `backend`, returning the preset that
        had to be swapped out (None when the selection survived unchanged).

        The OpenVINO backend can only run models the OpenVINO organisation has
        published an IR conversion for. Offering the others anyway produced a
        combination that every screen accepted and that was then refused at the
        first transcription — after the user had already spoken (#112). An
        incompatible preset is swapped for the closest working one and
        remembered, so moving to another backend puts the original choice back.
        """
        model = self._selected_model()
        swapped_out = None
        if backend == "openvino" and not openvino_supports_model(model):
            swapped_out = model
            self._model_swapped_from = model
            model = openvino_alternative(model)
        elif backend != "openvino" and self._model_swapped_from is not None:
            # Restore only while the replacement is still what's selected: a
            # model the user picked themselves outranks the remembered one.
            if model == openvino_alternative(self._model_swapped_from):
                model = self._model_swapped_from
            self._model_swapped_from = None
        self._fill_model_combo(backend, model)
        self._model_index = self.model_combo.currentIndex()
        return swapped_out

    @staticmethod
    def _is_custom_entry(label: str) -> bool:
        """Whether a dropdown entry is the single custom-model row rather than
        a preset or the sentinel. Matched by label, not by index: the list is
        re-filtered per backend, so its length is no fixed offset (#112)."""
        return label != CUSTOM_MODEL_LABEL and label not in _PRESET_LABELS

    def _on_model_activated(self, index: int) -> None:
        """Resolve the "Custom model id…" sentinel via an input dialog.

        The combo itself is read-only — free text used to become the model id
        verbatim — so arbitrary CTranslate2 ids are entered here deliberately.
        Cancel restores the previous selection; the sentinel is never left
        selected."""
        if self.model_combo.itemText(index) != CUSTOM_MODEL_LABEL:
            self._model_index = index
            # An explicit pick outranks the model the OpenVINO filter
            # remembered: leaving the backend must not undo what was just
            # chosen here. Only on a pick that sticks — a cancelled custom
            # dialog below changes nothing and must not drop it either.
            self._model_swapped_from = None
            # The hint may still word a swap ("your previous choice comes
            # back") that the line above just cancelled.
            self._show_speech_hint(None)
            return
        previous = model_from_label(self.model_combo.itemText(self._model_index))
        is_preset = any(previous == model for model, _ in MODEL_CHOICES)
        text, ok = QInputDialog.getText(
            self,
            "Custom model id",
            "CTranslate2 model id on Hugging Face,\n"
            f"e.g. {GERMAN_TURBO_CT2}:",
            text="" if is_preset else previous,
        )
        model = text.strip() if ok else ""
        if not model or model == CUSTOM_MODEL_LABEL:
            self.model_combo.setCurrentIndex(self._model_index)
            return
        if self._selected_backend() == "openvino" and not openvino_supports_model(model):
            # The dropdown filters these presets out for this backend; typing
            # one in here would put the broken combination back through the
            # side door and fail at the first transcription again (#112).
            QMessageBox.warning(
                self,
                "Not available on OpenVINO",
                f"“{model}” has no pre-converted OpenVINO version, so the "
                "OpenVINO backend cannot load it.\n\nUse "
                f"“{openvino_alternative(model)}” instead, or set Backend = "
                "faster-whisper to keep this model.",
            )
            self.model_combo.setCurrentIndex(self._model_index)
            return
        self._model_swapped_from = None
        self._show_speech_hint(None)
        row = self.model_combo.findText(model_label(model))
        if row < 0:
            # Keep a single custom entry, directly above the sentinel.
            sentinel = self.model_combo.count() - 1
            above = sentinel - 1
            if above >= 0 and self._is_custom_entry(self.model_combo.itemText(above)):
                row = above
                self.model_combo.setItemText(row, model)
            else:
                self.model_combo.insertItem(sentinel, model)
                row = sentinel
        self.model_combo.setCurrentIndex(row)
        self._model_index = row

    def _selected_microphone(self) -> Pick:
        """The selected microphone; no index means "System default".

        Reads the dropdown only once it holds the real device list. Before
        that it shows a placeholder, and answering from it would report
        "System default" for a window whose Audio page was never opened —
        Save would then quietly drop the user's microphone.
        """
        if not self._devices_loaded:
            return device_picks.stored(self.cfg, SOURCE_MIC)
        return microphone_in_combo(self.input_combo)

    def _selected_input_device(self) -> int | None:
        return self._selected_microphone().index

    def _testable_microphone(self) -> tuple[int | None, str | None]:
        """`choices.testable_microphone` of the selected one, by a list that is
        not out of date."""
        reason = device_picks.rescan_if_changed(self.cfg, self.devices_rescanned)
        return (None, reason) if reason else testable_microphone(self._selected_microphone())

    def _microphone_values(self, pick: Pick | None = None) -> dict:
        """The config keys of `pick`, left out: of the selected microphone."""
        pick = pick or self._selected_microphone()
        return {"input_device": pick.index, "input_device_name": pick.name}

    def _selected_system_pick(self) -> Pick:
        """The selected system-audio device; no index means "Automatic".

        Same trap as `_selected_microphone`, same answer: before the Audio
        page has been opened the dropdown holds nothing but the "Automatic"
        placeholder, and answering from it would report auto-pick for a window
        whose Audio page was never visited — Save would then drop the loopback
        device the user picked.

        No index does NOT mean "the system default input" here: it means
        auto-pick the best loopback candidate (see
        `system_audio.resolve_loopback_device`, which refuses a take rather
        than recording the room).
        """
        if not self._sys_devices_loaded:
            return device_picks.stored(self.cfg, SOURCE_SYSTEM)
        return self.sys_device_combo.currentData() or Pick()

    def _system_device_values(self, pick: Pick | None = None) -> dict:
        """The keys of `pick` in the config's system_audio section, left out:
        of the selected device."""
        pick = pick or self._selected_system_pick()
        return {"device": pick.index, "device_name": pick.name}

    # -------------------------------------------------------- save / apply

    def _collect(self) -> dict:
        """Every value the dialog edits, as one plain dict.

        Single source for Save/Apply (what gets written to the config) and for
        the unsaved-changes guard (compared against the snapshot taken at
        construction / after the last apply)."""
        return {
            "hotkey": self.hotkey_edit.combo().strip(),
            "hotkey_mode": "hold" if self.rb_hold.isChecked() else "toggle",
            "cancel_hotkey": self.cancel_hotkey_edit.combo().strip(),
            "insert_last_hotkey": self.insert_last_row.edit.combo().strip(),
            "language": self._selected_language(),
            "model": self._selected_model(),
            "model_dir": self._model_folder(),
            "injection_mode": "type" if self.rb_type.isChecked() else "paste",
            "append_space": self.chk_append_space.isChecked(),
            "drop_final_period": self.chk_drop_period.isChecked(),
            "live_typing": self.chk_live_typing.isChecked(),
            "clipboard_copy": self._selected_clipboard_mode(),
            "restore_clipboard": self.chk_restore.isChecked(),
            "notifications": self.chk_notifications.isChecked(),
            "beep": self.chk_beep.isChecked(),
            "beep_sound": self.beep_sound_combo.currentData(),
            "beep_volume": int(self.beep_volume_slider.value()),
            "beep_stop_at": self.beep_stop_combo.currentData(),
            "autostart": self.chk_autostart.isChecked(),
            "start_in_tray": self.chk_start_in_tray.isChecked(),
            "backend": self._selected_backend(),
            "device": self.device_combo.currentText(),
            "compute_type": self.compute_combo.currentText(),
            "beam_size": int(self.beam_spin.value()),
            "cpu_threads": int(self.cpu_threads_spin.value()),
            "openvino_device": self.ov_device_combo.currentText(),
            "openvino_precision": choice_value(OPENVINO_PRECISIONS, self.ov_precision_combo.currentText()),
            "parakeet_quantization": choice_value(PARAKEET_QUANTIZATIONS, self.pk_quant_combo.currentText()),
            "parakeet_model": choice_value(PARAKEET_MODELS, self.pk_model_combo.currentText()),
            "autoconfig_target": self._selected_autoconfig_target(),
            "autoconfig_focus": self._selected_autoconfig_focus(),
            "vad_filter": self.chk_vad.isChecked(),
            "history_enabled": self.chk_history_enabled.isChecked(),
            "history_max": int(self.history_max_spin.value()),
            "history_days": int(self.history_days_spin.value()),
            "recording_retention_days": int(self.recording_days_spin.value()),
            "transcription_auto_retry": self.chk_auto_retry.isChecked(),
            "update_check_on_start": self._update_switches.start_check_value(),
            "auto_update": self.chk_auto_update.isChecked(),
            "include_prereleases": self.chk_prereleases.isChecked(),
            "insecure_ssl": self.chk_insecure_ssl.isChecked(),
            "initial_prompt": self.initial_prompt_edit.toPlainText().strip(),
            "replacements": self.replacements_edit.toPlainText().strip(),
            "filler_filter": self.chk_filler.isChecked(),
            # No fallback to the default list: the checkbox above is the off
            # switch, so an emptied field is stored exactly as it stands. What
            # an empty list does NOT mean is "filter nothing" — with no phrases
            # left, is_filler still drops a transcript that holds no letter or
            # digit at all (“...”, “♪♪”), a case that never depended on the
            # list (see fillers.is_filler).
            "filler_phrases": self.filler_edit.toPlainText().strip(),
            **self._microphone_values(),
            "max_seconds": int(self.max_seconds_spin.value()),
            "auto_stop_silence": int(self.auto_stop_spin.value()),
            "system_audio": {
                "hotkey": self.sys_hotkey_edit.combo().strip(),
                "hotkey_mode": "hold" if self.rb_sys_hold.isChecked() else "toggle",
                **self._system_device_values(),
                "max_seconds": int(self.sys_max_seconds_spin.value()),
                "insert_at_cursor": self.chk_sys_insert.isChecked(),
            },
            "overlay": {
                "enabled": self.chk_o_enabled.isChecked(),
                "always_on_top": self.chk_o_on_top.isChecked(),
                "style": self.icon_style_row.value(),
                "shape": self.icon_shape_row.value(),
                **self.icon_text_row.values(),
                "size": self.icon_size_combo.currentData() or "normal",
                "fade_when_idle": self.chk_o_fade.isChecked(),
                "show_preview": self.chk_o_preview.isChecked(),
                "live_preview": self.chk_o_live.isChecked(),
                "preview_seconds": int(self.preview_seconds_spin.value()),
                # currentData() answers None only for an empty combo, which
                # this one never is — the fallback is the default anchor, not
                # a null the placement would have to interpret.
                "preview_anchor": self.preview_anchor_combo.currentData() or ANCHOR_ICON,
            },
            "assistant": {
                "enabled": self.chk_a_enabled.isChecked(),
                "base_url": self.a_url_edit.text().strip(),
                "model": self.a_model_edit.text().strip(),
                "api_key": self.a_key_edit.text().strip(),
                "temperature": float(self.a_temp_spin.value()),
                "timeout": int(self.a_timeout_spin.value()),
                "system_prompt": (
                    self.a_prompt_edit.toPlainText().strip() or DEFAULT_ASSISTANT_PROMPT
                ),
                # The second profile. Only what differs per source lives here;
                # base_url/api_key/temperature/timeout above are shared (see
                # assistant.profile). An empty model means "use the shared one",
                # so it is stored verbatim — unlike the prompt, which falls back
                # to its default exactly like the microphone one above.
                "system_audio": {
                    "enabled": self.chk_a_sys_enabled.isChecked(),
                    "model": self.a_sys_model_edit.text().strip(),
                    "system_prompt": (
                        self.a_sys_prompt_edit.toPlainText().strip()
                        or DEFAULT_SYSTEM_AUDIO_PROMPT
                    ),
                },
            },
            "integrations": {
                "mute_while_recording": self.chk_mute_enabled.isChecked(),
                "targets": [row.values() for row in self._target_rows],
            },
            "vram_fallback": self.fallback_card.values(),
            "cloud_model": self.cloud_fields.model(),
            "cloud_final_pass": self.cloud.final_pass,
            "cloud": self.cloud.values(),
        }

    def _validate(self, values: dict) -> bool:
        """Check the collected values; on a problem, jump to the offending page
        and field so the error message points at what is on screen."""
        hotkey = values["hotkey"]
        if not Hotkeys.validate(hotkey):
            self._show_page("General")
            QMessageBox.critical(
                self,
                APP_NAME,
                f"Invalid hotkey: {self.hotkey_edit.text().strip()}\n\n"
                "Type it like “Ctrl + Alt + Space”, or click “Change…” and press the keys.",
            )
            self.hotkey_edit.setFocus()
            return False

        # Live typing that App would skip for every take (hold mode with a
        # modifier chord, or a bare character key) used to be accepted here
        # and then failed silently — a log line was the only trace. The hint
        # under the box says so while editing; Save says it once more and
        # refuses, like an invalid hotkey.
        # Only for faster-whisper: on the other backends live typing is inert
        # (the box is greyed out but keeps its value), so refusing would block
        # Save for a setting that cannot even be changed there.
        live_typing = values["live_typing"] and values["backend"] == "faster-whisper"
        if live_typing:
            problem = self._live_typing_problem(hotkey, values["hotkey_mode"])
            if problem is not None:
                self._show_page("General")
                QMessageBox.critical(
                    self,
                    APP_NAME,
                    "Live typing is switched on, but it could not run with this "
                    f"hotkey: {problem}\n\n"
                    "Change the hotkey or the hotkey mode, or turn live typing off — "
                    "otherwise every recording would quietly insert the text at the "
                    "end instead.",
                )
                self.hotkey_edit.setFocus()
                return False

        # A non-empty system-audio hotkey has to parse, exactly like the
        # microphone one — an empty one is valid and means the feature is off,
        # so it must never be reported. Checked here as well as inline under
        # the field: a label is not announced to a screen reader whose focus is
        # on the Save button that refused.
        sys_hotkey = values["system_audio"]["hotkey"]
        if sys_hotkey and not Hotkeys.validate(sys_hotkey):
            self._show_page("Audio")
            QMessageBox.critical(
                self,
                APP_NAME,
                f"Invalid system audio hotkey: {self.sys_hotkey_edit.text().strip()}\n\n"
                "Type it like “Ctrl + Alt + Shift + Space”, or click “Change…” and press the "
                "keys. Leave the field empty to switch system audio off.",
            )
            self.sys_hotkey_edit.setFocus()
            return False
        # Two listeners on one chord cannot work: pynput would deliver the
        # press to both, and app.py refuses to register the duplicate — so
        # without this the second source would simply be missing, with a log
        # line as the only trace.
        if sys_hotkey and Hotkeys.equal(sys_hotkey, hotkey):
            self._show_page("Audio")
            QMessageBox.critical(
                self,
                APP_NAME,
                f"The system audio hotkey ({readable_keys(sys_hotkey)}) is the same "
                f"combination as the microphone hotkey ({readable_keys(hotkey)}).\n\n"
                "Give it a different one — one chord cannot start two recordings, so the "
                "second one would never run.",
            )
            self.sys_hotkey_edit.setFocus()
            return False

        for row in (self.cancel_row, self.insert_last_row):
            reason = row.problem()
            if reason:
                self._show_page("General")
                QMessageBox.critical(
                    self,
                    APP_NAME,
                    f"Invalid {row.NAME.lower()}: {row.edit.text().strip()}\n\n{reason}",
                )
                row.edit.setFocus()
                return False

        # An enabled assistant profile with no usable endpoint is the one
        # setting that cannot report itself: it runs after a recording, on a
        # worker thread, and the user meets the problem as a raw requests error
        # attached to a transcript they already spoke. Catch it here, where the
        # fields are. A disabled profile may stay half-configured, like a
        # disabled mute row — and the two are checked separately because the
        # connection is shared: the microphone profile being off does not make
        # a missing base URL harmless for the system-audio one.
        for source, name, model_widget, prompt_widget in (
            (SOURCE_MIC, "Microphone dictation", self.a_model_edit, self.a_prompt_edit),
            (SOURCE_SYSTEM, "System audio", self.a_sys_model_edit, self.a_sys_prompt_edit),
        ):
            resolved = assistant_profile(values["assistant"], source)
            if not resolved["enabled"]:
                continue
            problem = assistant_config_problem(resolved)
            if problem is not None:
                field, reason = problem
                self._show_page("Assistant")
                QMessageBox.critical(
                    self,
                    APP_NAME,
                    f"Assistant post-processing for “{name}” is switched on, but "
                    f"{reason}.\n\nFill the field in, or turn that profile off — "
                    "otherwise every recording from it would fail on the assistant "
                    "after the fact.",
                )
                # Every key config_problem can name needs a field of its own,
                # or the caret lands on something the message did not talk
                # about: base_url and api_key are the shared ones on the
                # Connection card, system_prompt is this profile's own prompt
                # box (blank there used to be reported nowhere at all —
                # assistant._gate read the profile as disabled and left a log
                # line as the only trace),
                # and the model can come from the profile's own override or
                # from the shared field, where an empty override means the
                # shared one is what has to be filled in.
                if field == "base_url":
                    widget = self.a_url_edit
                elif field == "api_key":
                    widget = self.a_key_edit
                elif field == "system_prompt":
                    widget = prompt_widget
                else:
                    widget = model_widget
                    if not widget.text().strip():
                        widget = self.a_model_edit
                # Opens the "Instructions" section around a prompt box and
                # scrolls to the field.
                self._go_to_setting("Assistant", widget)
                return False

        # A hosted engine without its key or model would fail every take; the
        # one on the fallback card only counts while the card is on.
        for fields in (self.cloud_fields, self.fallback_card.cloud_fields):
            missing = fields.problem()
            if missing is None or not (
                fields is self.cloud_fields or values["vram_fallback"]["enabled"]
            ):
                continue
            widget, reason = missing
            self._go_to_setting("Engine", widget)
            QMessageBox.critical(self, APP_NAME, f"The engine is not complete — {reason}.")
            widget.setFocus()
            return False

        # Only enabled mute targets need a valid keybind; a disabled row may be
        # left half-configured without blocking Save.
        #
        # Zipped with the rows they came from (`targets` is built from
        # `self._target_rows` in order, see _collect): the page can carry a
        # dozen stacked rows, so opening it is not enough to say *which* one
        # the message means. The caret goes into the offending field for the
        # same reason the hotkey and assistant branches above put it there —
        # focus is otherwise still on Save, and a screen reader never reads
        # the row the box just named. _go_to_setting opens the row and scrolls
        # to it before the box, so that both are on screen together.
        blocker = modifier_hold_target(values["integrations"]) if live_typing else None
        for row, target in zip(self._target_rows, values["integrations"]["targets"]):
            if not target["enabled"]:
                continue
            if not Hotkeys.validate(target["hotkey"]):
                self._go_to_setting("Integrations", row.hotkey_edit)
                QMessageBox.critical(
                    self,
                    APP_NAME,
                    f"“{target['name']}” is enabled but its mute keybind "
                    f"“{row.hotkey_edit.text().strip()}” is not a valid combination.\n\n"
                    "Click “Change…” to set it, or turn that app off.",
                )
                row.hotkey_edit.setFocus()
                return False
            if not values["integrations"]["mute_while_recording"]:
                continue  # nothing is sent, so nothing can clash
            # Against both recording hotkeys (#191), and the message names which
            # one it hit: "the recording hotkey" no longer identifies one of
            # them, and a keybind clashing with the system-audio combination
            # starts that take instead of muting the app — the same failure the
            # check has always been about. An empty system-audio hotkey means
            # the second source is off and cannot clash with anything.
            for combo, source_name in (
                (hotkey, "microphone"),
                (sys_hotkey, "system audio"),
                (values["insert_last_hotkey"], "re-insert"),
            ):
                if not combo or not Hotkeys.equal(target["hotkey"], combo):
                    continue
                self._go_to_setting("Integrations", row.hotkey_edit)
                QMessageBox.critical(
                    self,
                    APP_NAME,
                    f"“{target['name']}” uses the same keybind as the {source_name} "
                    f"hotkey ({readable_keys(combo)}).\n\nGive the app a different combination — "
                    "otherwise muting it would also trigger that hotkey.",
                )
                row.hotkey_edit.setFocus()
                return False
            clash = mute_keybind_problem(values["cancel_hotkey"], target["hotkey"], target["mode"])
            if clash:
                self._go_to_setting("Integrations", row.hotkey_edit)
                QMessageBox.critical(
                    self,
                    APP_NAME,
                    f"The keybind of “{target['name']}” ({readable_keys(target['hotkey'])}) "
                    f"{clash}\n\nGive the app a different combination, or change the cancel "
                    "hotkey on the General page.",
                )
                row.hotkey_edit.setFocus()
                return False
            # A keybind that merely contains a hotkey sets it off as well, but
            # not on every platform and in every mode: the run-time guard in
            # integrations.py answers that, so the two cannot disagree.
            fired = own_hotkey_fired(values, target["hotkey"], target["mode"])
            if fired is not None:
                self._go_to_setting("Integrations", row.hotkey_edit)
                QMessageBox.critical(
                    self,
                    APP_NAME,
                    f"The keybind of “{target['name']}” ({readable_keys(target['hotkey'])}) "
                    f"contains the {fired[0]} hotkey ({readable_keys(fired[1])}).\n\n"
                    "Give the app a different combination, or change the hotkey — otherwise "
                    "muting the app would also start/stop your recording.",
                )
                row.hotkey_edit.setFocus()
                return False
            if target is blocker:
                self._go_to_setting("Integrations", row.hotkey_edit)
                QMessageBox.critical(
                    self,
                    APP_NAME,
                    "Live typing is switched on, but it could not run: "
                    f"{self._live_typing_mute_problem(target)}",
                )
                row.hotkey_edit.setFocus()
                return False

        # Last, because it is the only check that writes. An unusable model
        # folder used to fail at "Open folder" or at the first download on a
        # worker thread; creating it catches a typo, a missing drive letter and
        # a read-only parent alike. Empty = the Hugging Face cache, nothing to do.
        if values["model_dir"]:
            try:
                self._create_model_folder(values["model_dir"])
            except OSError as exc:
                self._show_page("Engine")
                QMessageBox.critical(
                    self,
                    APP_NAME,
                    f"This model folder cannot be used:\n{values['model_dir']}\n\n{exc}\n\n"
                    "Pick an existing folder, or empty the field to use the "
                    "Hugging Face cache instead.",
                )
                self.model_dir_edit.setFocus()
                return False

        return True

    @staticmethod
    def _merge_section(target: dict, values: dict) -> None:
        """Write `values` into `target`, merging a nested dict key by key
        instead of replacing it.

        `assistant` holds a sub-section (`system_audio`, the second profile),
        and a plain `target.update(values)` would swap that whole dict for the
        one `_collect` built. That is correct only as long as `_collect`
        returns every one of its keys — the day a per-source key is added to
        `config.DEFAULTS` and not (yet) to this window, an update would delete
        the stored value instead of leaving it alone. Merging cannot rot that
        way.

        A list value (`integrations.targets`) is assigned, not merged: the
        rows on screen are the whole list, and a row the user removed has to
        disappear.
        """
        for key, value in values.items():
            current = target.get(key)
            if isinstance(current, dict) and isinstance(value, dict):
                SettingsWindow._merge_section(current, value)
            else:
                target[key] = value

    def _apply_values(self) -> bool:
        """Validate, write the dialog values to the config and apply them.
        Returns False (dialog stays open, nothing saved) on invalid input."""
        laps = Laps()
        values = self._collect()
        if not self._validate(values):
            return False
        # Finish a running hotkey test first: apply_settings() re-registers the
        # real global listener, and with the test listener still alive a test
        # press would also start a real recording behind the window. (Save had
        # the same overlap only for microseconds before closing; Apply keeps
        # the window open, so end the test explicitly.)
        if self._hotkey_test is not None:
            self._finish_hotkey_test("")
        cfg = self.cfg.data
        for key, value in values.items():
            if key in _NESTED_SECTIONS:
                continue
            cfg[key] = value
        for name in _NESTED_SECTIONS:
            section = cfg.get(name)
            if not isinstance(section, dict):
                # A section a hand-edited config.json replaced with a scalar
                # (config._merge logs that and keeps the defaults in cfg, so
                # this is belt and braces) — merging into it would raise.
                section = cfg[name] = {}
            self._merge_section(section, values[name])
        # With what the values cannot say: whether the device is missing.
        device_picks.store(self.cfg, SOURCE_MIC, self._selected_microphone())
        device_picks.store(self.cfg, SOURCE_SYSTEM, self._selected_system_pick())
        laps.lap("reading the fields")
        saved = self.cfg.save()
        laps.lap("config file")
        if not saved:
            # Disk full / read-only config dir: the values still apply to this
            # session (they are in cfg.data), but silence here would let the
            # user believe they survive a restart.
            QMessageBox.warning(
                self,
                APP_NAME,
                "The settings could not be written to disk — they apply to "
                "this session but will be lost on quit. See the log file for "
                "the reason.",
            )
            laps.skip()
        self.app.apply_settings()
        laps.lap("applying them")
        self._show_stored_prompts()
        previous, self._saved_snapshot = self._saved_snapshot, self._collect()
        self._on_edited()
        # A saved device/precision/model change invalidates the loaded model
        # (or swapped the transcriber), so the "Running on" line changes too.
        self._refresh_runtime_status()
        self._set_autoconfig_status("")  # its "press Apply or Save" is answered
        self.fallback_card.clear_note()  # as is this one
        self._refresh_autostart_status()  # apply_settings just (re)wrote the entry
        # The floating icon was just created or destroyed by apply_settings, so
        # whether there is a position to reset has changed with it.
        self._refresh_overlay_reset_button()
        self.home.refresh()  # hotkey chips / stat cards may show old values
        if self._history_rendered:
            # The empty-list note names the applied on/off state, so it goes
            # stale the moment the history switch is applied. Re-render it now
            # when it's on screen; otherwise let the next visit rebuild it.
            if self.stack.currentIndex() == self._history_index:
                self._refresh_history()
            else:
                self._history_rendered = False
        laps.lap("refreshing the window")
        log.info("settings saved in %s", laps)
        # Last: the question below is modal, and everything above it is the
        # refresh that makes the window agree with what was just saved.
        self._offered_download = self._offer_model_download(previous)
        return True

    def _show_stored_prompts(self) -> None:
        """After a save, put the built-in prompt into a prompt field that was
        saved empty.

        `_collect` stores the default for an empty field — an assistant
        profile cannot run without a prompt — but the field itself stayed
        blank: the window showed "no prompt" while the next take was rewritten
        with one, and nothing on screen said which (#489). What is in force is
        what the field shows.
        """
        for edit, default in (
            (self.a_prompt_edit, DEFAULT_ASSISTANT_PROMPT),
            (self.a_sys_prompt_edit, DEFAULT_SYSTEM_AUDIO_PROMPT),
        ):
            if not edit.toPlainText().strip():
                edit.setPlainText(default)

    def _offer_model_download(self, previous: dict) -> bool:
        """After a saved model/backend/precision change, offer to fetch the
        model now; True when one was started.

        Apply and Save promise the settings take effect immediately, but the
        new model is only loaded at the next recording — so the first dictation
        after the change can block for minutes on a download nobody asked for
        at that moment. model_cache_status is disk-only and never raises, so
        asking is cheap; a diagnostic already running owns the page instead.
        """
        keys = (
            "model",
            "backend",
            "openvino_precision",
            "parakeet_quantization",
            "parakeet_model",
        )
        if self._diag_busy or all(previous.get(k) == self._saved_snapshot.get(k) for k in keys):
            return False
        status = model_cache_status(self._diag_snapshot())
        if status["cached"] or status["error"]:
            return False
        answer = QMessageBox.question(
            self,
            APP_NAME,
            f"'{status['target']}' is not downloaded yet.\n\nDownload it now? "
            "Otherwise the first recording after this fetches it, and waits "
            "until it is done.",
        )
        if answer != QMessageBox.StandardButton.Yes:
            return False
        self._show_page("Engine")
        self._download_model()
        return True

    def _confirm_abort_update_download(self) -> bool:
        """Ask before cancelling an active update download — or a finished
        one that still waits — on window close."""
        if self._force_close or not self._update_downloading:
            return True
        question = (
            "A download is still in progress. Cancel the download and close?"
            if self._ready_update is None
            else "The downloaded update is about to be installed. "
            "Cancel the update and close?"
        )
        confirm = QMessageBox.question(
            self,
            APP_NAME,
            question,
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        return confirm == QMessageBox.StandardButton.Yes

    def _save(self) -> None:
        if not self._apply_values():
            return
        # A download the offer above just started lives on this page: closing
        # now would run _cancel_diagnostics and throw it away. Only that one —
        # a diagnostic that was already running must not block Save.
        if self._offered_download:
            return
        if not self._confirm_abort_update_download():
            return
        began = time.monotonic()
        self.accept()
        log.info("settings window closed in %.0f ms", (time.monotonic() - began) * 1000)

    def _is_dirty(self) -> bool:
        """Whether any setting in the window differs from the saved snapshot."""
        return self._collect() != self._saved_snapshot

    def _apply(self) -> None:
        if self._apply_values():
            set_status_feedback(
                self.footer_status,
                "Settings applied ✓",
                success=True,
            )
            self._footer_status_timer.start()

    def force_close(self) -> None:
        """Close without the unsaved-changes prompt. Used when the app itself
        closes the window (shutdown via tray Exit, updater restart) — a modal
        question there would stall the quit, and in the update flow the exe
        swap waiting for the process to exit, until someone answers it."""
        self._force_close = True
        self.close()

    def showEvent(self, event) -> None:  # noqa: N802 (Qt naming)
        super().showEvent(event)
        # Only on the way in, and only once: the user is free to drag the
        # window bigger than its screen afterwards, and re-clamping on every
        # show would undo that.
        if not self._screen_clamped:
            self._screen_clamped = True
            fit_height(self)

    def reject(self) -> None:
        """Cancel / Esc / the window's close button: confirm before aborting an
        active update download or silently discarding edits."""
        if not self._confirm_abort_update_download():
            return
        if not self._force_close and self._is_dirty():
            choice = self._ask_about_unsaved(
                "You have unsaved changes.",
                "Save them before closing, or discard them?",
            )
            if choice == QMessageBox.StandardButton.Save:
                self._save()  # on invalid input this warns and keeps the dialog open
                return
            if choice != QMessageBox.StandardButton.Discard:
                return  # Cancel / Esc on the prompt: keep editing
        super().reject()
