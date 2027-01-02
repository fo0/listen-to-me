"""Home page: the entry hub of the main window.

Shows an actionable contextual alert bar when needed, the live recording state
with a start/stop control and a clickable What's new changelog pill, the
configured hotkeys as key caps — the microphone's, plus the system-audio one
when that second recording source is switched on (#191) — an at-a-glance
summary of the active setup (engine/model, language, microphone), a compact
quick-actions strip and the most recent transcripts. Pure presentation: every
action either posts an event to App (start/stop/cancel) or navigates the owning
window's sidebar — no state of its own beyond the widgets.

Nothing here assumes a take is a microphone take: the hero names the source
that is actually recording and posts the toggle for *that* source, because App
refuses a microphone toggle while system audio is running — a hero that posted
one anyway could not stop the recording it is displaying.
"""

from __future__ import annotations

import html
import logging
import time

from PySide6.QtCore import QEvent, QSize, Qt, QTimer
from PySide6.QtGui import QPainter
from PySide6.QtWidgets import (
    QAbstractButton,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QStyle,
    QStyleOption,
    QVBoxLayout,
    QWidget,
)

from . import __version__, cloud_providers
from .choices import (
    SOURCE_MIC,
    SOURCE_SYSTEM,
    SYSTEM_DEFAULT_DEVICE,
    duration_label,
    language_label,
    microphone_in_use,
    source_label,
)
from .config import DEFAULTS, inserts_system_audio
from .engine_fallback import running_config
from .glyphs import glyph_icon
from .history import entry_timestamp, friendly_time, next_midnight, preview_text
from .key_hints import with_cancel_key
from .keymap import pretty_keys
from .qtutil import (
    COPY_OUTCOMES,
    copy_with_feedback,
    elastic_label,
    fit_page,
    quiet_button,
    tab_after,
    width_for,
)
from .transcriber import _GPU_ONLY_COMPUTE

# From the tray, like the floating icon does: the take clock is rendered on
# three surfaces now and they must never disagree about the same second.
# (tray.py imports nothing from this module — no cycle.)
from .tray import format_duration, never_inserted, transcribing_label
from .whats_new_dialog import WhatsNewDialog, _format_tag, _is_dev_version

log = logging.getLogger(__name__)

# How many of the latest transcripts the Home page shows; the full list lives
# on the History page.
_RECENT_LIMIT = 5
# Hard cap per shown transcript — QLabel has no automatic elide and a huge
# dictation would blow the card up.
_RECENT_CHARS = 160
# How much of a cut transcript its tooltip shows (with its line breaks) —
# enough to read a dictation to the end, short of a meeting that would fill
# the screen; "Open history" and Copy still have all of it.
_RECENT_TOOLTIP_CHARS = 1200
_RECENT_TOOLTIP_LINES = 20

_QUICK_ICON_SIZE = 16

# The page's vertical rhythm: `_BLOCK_GAP` between the blocks of one section,
# `_SECTION_GAP` above each section and `_HEADING_GAP` under its heading. The
# heading's own row adds the same few pixels above and below the text (see
# HomePage._section), so a heading sits clearly closer to what it names.
_BLOCK_GAP = 8
_SECTION_GAP = 10
_HEADING_GAP = 1


def recent_tooltip(raw: str, shown: str) -> str:
    """The tooltip of a Home "Recent transcripts" row, or "" when the row
    already shows the whole transcript.

    The row is cut at `_RECENT_CHARS` and folded onto one line, and until now
    the rest could only be read by copying it somewhere or walking to the
    History page. The tooltip carries the transcript with its line breaks, up
    to the tooltip caps (`history.preview_text`, the History page's own cut).

    Rich text on purpose, escaped: a plain-text tooltip never wraps, so a long
    dictation would be one screen-wide line, and the transcript is untrusted
    input that must never be rendered as markup. ``pre-wrap`` keeps the
    dictated line breaks and still wraps the long lines.
    """
    raw = str(raw or "").strip()
    if not raw or raw == shown.strip():
        return ""
    text, _cut = preview_text(raw, _RECENT_TOOLTIP_CHARS, _RECENT_TOOLTIP_LINES)
    return f'<p style="white-space:pre-wrap">{html.escape(text)}</p>'


_BACKEND_SHORT = {
    "faster-whisper": "faster-whisper",
    "openvino": "OpenVINO",
    "parakeet": "Parakeet",
}

# The hero button's tooltip while it starts a take. Set per state, not once at
# construction: the same button becomes the "Stop" of whichever take is
# running, and "Start a recording now" on a button labelled "Stop & transcribe" is
# not terse, it is wrong.
_START_TOOLTIP = (
    "Start a recording now — same as pressing the global hotkey. "
    "The text is inserted at the cursor of the focused field."
)

# The idle hint while the global hotkey is suspended. "Press the hotkey in any
# app" would be the lie the tray status line refuses to tell — the keys do
# nothing until the pause is lifted. The button right beside this line still
# records, so the sentence names it, and where the switch back is.
_PAUSED_HINT = (
    "The hotkey is paused — Start recording here still works. Switch the "
    "hotkey back on with “Pause hotkey” in the tray or floating-icon menu."
)


def _version_pill_label(version: str) -> str:
    if _is_dev_version(version):
        return "What's new"
    prefix = "" if version.lower().startswith("v") else "v"
    return f"{prefix}{version} · What's new"


class _StatCard(QAbstractButton):
    """A clickable at-a-glance card that navigates to a settings page.

    It is a real control, not decoration, so it behaves like one: it takes
    keyboard focus (the style sheet rings it, like every button) and Space /
    Enter activate it. Without that the card is reachable by mouse only — a
    keyboard user can neither see nor trigger it, and a screen reader
    announces an unnamed frame. The accessible name carries the card's title
    because the visible heading is a sibling label, not a real label relation.

    It is a button to assistive technology as well, which is why this is a
    QAbstractButton and not the QFrame it looks like: Qt picks a widget's
    accessible interface by its class, and a frame's reports the role
    "Border" with nothing to do but "Set Focus" — a screen reader announces a
    frame and offers no way to press it (WCAG 4.1.2). A button's reports
    "Button" with a "Press" action, and it is Qt's own C++ object, created and
    deleted by Qt's accessibility cache. The other way to the same role, a
    Python QAccessibleWidget handed out by QAccessible.installFactory, was
    measured and left out (#423): PySide holds a reference to every interface
    such a factory returns until the application quits, so each card ever
    built would leak one along with whatever it references, and that the
    object Qt deletes is one Python still owns is safe only by how the
    binding happens to be written.

    Everything the frame got from the style sheet is restated here, so the
    card looks exactly as it did — see the notes in __init__ and paintEvent.
    """

    def __init__(self, title: str, on_click):
        super().__init__()
        self.setProperty("card", "stat")
        # Mouse, keyboard and a screen reader's "Press" all arrive as clicked.
        self.clicked.connect(lambda: on_click())
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        # A button defaults to a fixed height; the card shares its row's
        # height with its neighbours, as the frame did.
        self.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Preferred)
        # The style sheet's 1px border: a QFrame keeps its contents clear of
        # it on its own, a plain widget has to be told.
        self.setContentsMargins(1, 1, 1, 1)
        self.setAccessibleName(f"{title} — open in Settings")
        box = QVBoxLayout(self)
        box.setContentsMargins(14, 12, 14, 12)
        box.setSpacing(4)
        self.head = QLabel(title.upper())
        self.head.setProperty("role", "cardTitle")
        box.addWidget(self.head)
        self.value = QLabel("")
        self.value.setProperty("role", "cardValue")
        self.value.setTextFormat(Qt.TextFormat.PlainText)  # e.g. a server's model name
        self.value.setWordWrap(True)
        box.addWidget(self.value)
        self.detail = QLabel("")
        self.detail.setProperty("role", "hint")
        self.detail.setTextFormat(Qt.TextFormat.PlainText)
        self.detail.setWordWrap(True)
        box.addWidget(self.detail)
        box.addStretch(1)

    def sync_accessible_description(self) -> None:
        """Carry what the card currently shows into what a screen reader reads.

        The accessible name is the fixed title ("Microphone — open in
        Settings"); the value and the detail below it are child labels of the
        card, not a label relation, so a card announced by its name alone
        never names the microphone, the model or the language it exists to
        report — the one piece of information the card carries. Called by
        HomePage._refresh_stats after every value it writes.
        """
        parts = (self.value.text().strip(), self.detail.text().strip())
        self.setAccessibleDescription(" — ".join(part for part in parts if part))

    def paintEvent(self, event) -> None:  # noqa: N802 (Qt naming)
        # QAbstractButton draws nothing itself. This is what Qt's style sheet
        # reference prescribes for a custom widget: let the style paint the
        # background and border the QAbstractButton[card="stat"] rules set.
        option = QStyleOption()
        option.initFrom(self)
        painter = QPainter(self)
        self.style().drawPrimitive(QStyle.PrimitiveElement.PE_Widget, option, painter, self)
        painter.end()

    def keyPressEvent(self, event) -> None:  # noqa: N802 (Qt naming)
        # Accepting the event matters as much as handling it: the owning
        # window is a QDialog, so an unhandled Return would fall through to
        # its default button (Save) instead of opening the settings page.
        if event.key() in (Qt.Key.Key_Space, Qt.Key.Key_Return, Qt.Key.Key_Enter):
            event.accept()
            self.click()
            return
        # Every other key is left to the page, as it was while the card was a
        # frame: the arrow keys scroll the Home page, and QAbstractButton's
        # own handler would turn them into focus moves.
        event.ignore()


class HomePage(QWidget):
    """Built by SettingsWindow as its first page. `window` provides `.app`
    (App or the self-test stub), `.cfg` and `._show_page(title)`; the cards and
    quick actions also use its `._go_to_setting(title, widget)` and the option
    widgets, looked up on click because they are built after this page."""

    def __init__(self, window):
        super().__init__()
        self._window = window
        self._app = window.app
        self.cfg = window.cfg
        self._state = "idle"
        # Seconds of the running take, or None before the first tick of one —
        # see set_elapsed.
        self._elapsed = None
        # Cached available update pushed from App.record_update_check or read
        # from self._app.available_update on refresh.
        self._available_update = getattr(self._app, "available_update", None)
        self._alert_callback = None
        # Debounces the hero record button (monotonic seconds of the last
        # accepted click) — see _toggle.
        self._last_toggle = 0.0
        # (label, stored time) of every listed transcript: "Today" is only true
        # until midnight — see _update_stamps.
        self._stamps: list[tuple[QLabel, object]] = []
        self._midnight_timer = QTimer(self)
        self._midnight_timer.setSingleShot(True)
        # Within a second of midnight; the default type may be 5 % off, which
        # is over an hour on a wait this long.
        self._midnight_timer.setTimerType(Qt.TimerType.VeryCoarseTimer)
        self._midnight_timer.timeout.connect(self._update_stamps)

        from .theme import ACCENT, tokens

        colors = tokens()

        wrap = QVBoxLayout(self)
        wrap.setContentsMargins(0, 0, 0, 0)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        # A Tab stop (keyboard scrolling): named, or a screen reader announces
        # a bare pane as the first stop after the sidebar (as SettingsWindow._page).
        scroll.setAccessibleName("Home")
        wrap.addWidget(scroll)
        inner = QWidget()
        layout = QVBoxLayout(inner)
        layout.setContentsMargins(20, 14, 20, 12)  # as SettingsWindow._page
        layout.setSpacing(_SECTION_GAP)
        scroll.setWidget(inner)
        fit_page(scroll)

        # Contextual alert bar: hidden until an actionable condition holds. --
        self._alert_bar = QFrame()
        self._alert_bar.setObjectName("alertBar")
        self._alert_bar.setVisible(False)
        alert_row = QHBoxLayout(self._alert_bar)
        alert_row.setContentsMargins(0, 0, 0, 0)
        alert_row.setSpacing(10)
        self._alert_label = QLabel("")
        self._alert_label.setTextFormat(Qt.TextFormat.PlainText)
        elastic_label(self._alert_label, min_chars=16)
        self._alert_label.setAlignment(  # level with the button beside it
            Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter
        )
        alert_row.addWidget(self._alert_label, 1)
        self._alert_action = QPushButton("")
        self._alert_action.setAutoDefault(False)
        self._alert_action.setCursor(Qt.CursorShape.PointingHandCursor)
        self._alert_action.clicked.connect(self._on_alert_action)
        alert_row.addWidget(self._alert_action, 0, Qt.AlignmentFlag.AlignVCenter)
        layout.addWidget(self._alert_bar)

        # Hero: live state + What's new pill + hotkey + record control. ------
        hero = QFrame()
        hero.setObjectName("hero")
        hero.setProperty("state", "idle")  # QSS switches the gradient per state
        self._hero = hero
        hero_root = QVBoxLayout(hero)
        hero_root.setContentsMargins(18, 11, 18, 11)
        hero_root.setSpacing(6)

        hero_top = QHBoxLayout()
        hero_top.setSpacing(12)
        self.state_label = QLabel("")
        self.state_label.setObjectName("heroState")
        elastic_label(self.state_label, min_chars=14)
        hero_top.addWidget(self.state_label, 1)

        pill_text = _version_pill_label(__version__)
        self.whats_new_button = QPushButton(pill_text)
        self.whats_new_button.setObjectName("whatsNewPill")
        self.whats_new_button.setAutoDefault(False)
        self.whats_new_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.whats_new_button.setToolTip("See recent changes and full release history")
        self.whats_new_button.setAccessibleName(f"{pill_text} — open release changelog")
        self.whats_new_button.clicked.connect(self._open_whats_new)
        hero_top.addWidget(self.whats_new_button, 0, Qt.AlignmentFlag.AlignTop | Qt.AlignmentFlag.AlignRight)
        hero_root.addLayout(hero_top)

        hv = QHBoxLayout()
        hv.setSpacing(16)
        left = QVBoxLayout()
        left.setSpacing(6)
        self.hint_label = QLabel("")
        self.hint_label.setObjectName("heroHint")
        elastic_label(self.hint_label, min_chars=18)
        left.addWidget(self.hint_label)
        chips_row = QHBoxLayout()
        chips_row.setSpacing(6)
        self._chips_row = chips_row
        chips_wrap = QHBoxLayout()
        chips_wrap.addLayout(chips_row)
        chips_wrap.addStretch(1)
        left.addSpacing(2)
        left.addLayout(chips_wrap)
        # The second recording source's key caps (#191) get their own row: two
        # combinations on one line would read as one long chord. A container
        # widget rather than a bare layout, so hiding it takes its spacing with
        # it — with the system-audio hotkey empty (the default) this hero has to
        # look exactly as it always did.
        self._sys_chips_wrap = QWidget()
        sys_wrap = QHBoxLayout(self._sys_chips_wrap)
        sys_wrap.setContentsMargins(0, 2, 0, 0)
        sys_wrap.setSpacing(6)
        self._sys_chips_row = QHBoxLayout()
        self._sys_chips_row.setSpacing(6)
        sys_wrap.addLayout(self._sys_chips_row)
        sys_wrap.addStretch(1)
        self._sys_chips_wrap.setVisible(False)
        left.addWidget(self._sys_chips_wrap)
        left.addStretch(1)
        hv.addLayout(left, 1)

        buttons = QVBoxLayout()
        buttons.setSpacing(6)
        buttons.addStretch(1)
        # Deliberately one button with two sources: it starts a microphone take
        # and stops whichever take is running. A second button for *starting* a
        # system-audio one would be a third surface to keep in sync — the tray
        # menu carries that entry — while App refuses a second take anyway as
        # long as one runs.
        self.record_button = QPushButton("Start recording")
        self.record_button.setObjectName("recordBtn")
        self.record_button.setAutoDefault(False)
        self.record_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.record_button.setToolTip(_START_TOOLTIP)
        self.record_button.clicked.connect(self._toggle)
        buttons.addWidget(self.record_button)
        self.cancel_button = QPushButton("Cancel")
        self.cancel_button.setObjectName("heroCancel")
        self.cancel_button.setAutoDefault(False)
        self.cancel_button.setVisible(False)
        self.cancel_button.setToolTip("Discard the running recording — nothing is inserted.")
        self.cancel_button.clicked.connect(lambda: self._app.post("cancel"))
        buttons.addWidget(self.cancel_button)
        buttons.addStretch(1)
        hv.addLayout(buttons)
        hero_root.addLayout(hv)
        layout.addWidget(hero)

        icon_size = QSize(_QUICK_ICON_SIZE, _QUICK_ICON_SIZE)
        open_history = QPushButton("Open history")
        # Quiet text on the heading's line: a raised button would make that
        # row twice as tall as the heading it belongs to.
        open_history.setProperty("link", True)
        open_history.setAutoDefault(False)
        open_history.setCursor(Qt.CursorShape.PointingHandCursor)
        open_history.setIconSize(icon_size)
        open_history.setIcon(
            glyph_icon("clock", colors["muted"], active_color=ACCENT, size=_QUICK_ICON_SIZE)
        )
        open_history.setToolTip("Open the full transcript history and the kept recordings.")
        open_history.clicked.connect(lambda: self._go("History"))
        self._open_history_button = open_history  # the rows' Tab anchor
        # Both headings get the height of the row that carries the link.
        heading_height = open_history.sizeHint().height()

        # At a glance: what setup a recording would use right now. -----------
        glance = self._section("At a glance", heading_height)
        layout.addLayout(glance)
        glance_blocks = QVBoxLayout()
        glance_blocks.setSpacing(_BLOCK_GAP)
        glance.addLayout(glance_blocks)
        stats = QHBoxLayout()
        stats.setSpacing(10)
        self.card_model = _StatCard("Engine & model", self._go_to_model)
        self.card_language = _StatCard("Language", lambda: self._go("Engine", "language_combo"))
        self.card_mic = _StatCard("Microphone", lambda: self._go("Audio", "input_combo"))
        for card in (self.card_model, self.card_language, self.card_mic):
            card.setToolTip("Click to change this in Settings.")
            elastic_label(card.head, card.value, card.detail, min_chars=10)
            stats.addWidget(card, 1)
        glance_blocks.addLayout(stats)

        # Active features strip: 1-line muted summary, hidden when none active.
        self._active_features_label = QLabel("")
        self._active_features_label.setProperty("role", "hint")
        elastic_label(self._active_features_label, min_chars=16)
        self._active_features_label.setVisible(False)
        glance_blocks.addWidget(self._active_features_label)

        # Quick strip: compact single-row shortcuts to the options (the window's
        # field in the fourth place) and pages people come back to. ----------
        quick_row = QHBoxLayout()
        quick_row.setSpacing(6)
        quick = [
            ("keyboard", "Hotkey", "General", "hotkey_edit",
             "Pick the global key combination and its mode."),
            ("wave", "Engine", "Engine", "backend_combo",
             "Choose the speech model, backend and device."),
            ("mic", "Mic", "Audio", "mic_test_button",
             "Record 3 seconds and check the microphone input level."),
            ("download", "Updates", "Updates", "",
             "Check for updates, release notes and changelogs."),
            ("help", "Help", "Help", "", "Troubleshooting guides and tips."),
        ]
        # (button, glyph name) of every code-painted icon, so a live OS
        # light/dark switch can repaint them in the new palette (the QSS is
        # re-applied by theme.py, but a pixmap keeps the colours it was built
        # with) — see restyle_icons / recolor_icons.
        self._glyph_buttons: list[tuple[QPushButton, str]] = []
        for glyph, label, page, field, tip in quick:
            button = QPushButton(label)
            button.setProperty("quick", True)
            button.setAutoDefault(False)
            button.setCursor(Qt.CursorShape.PointingHandCursor)
            button.setIconSize(icon_size)
            button.setIcon(
                glyph_icon(glyph, colors["muted"], active_color=ACCENT, size=_QUICK_ICON_SIZE)
            )
            button.setToolTip(tip)
            button.clicked.connect(lambda _checked=False, p=page, f=field: self._go(p, f))
            self._glyph_buttons.append((button, glyph))
            quick_row.addWidget(button, 1)
        glance_blocks.addLayout(quick_row)

        # Recent transcripts. -------------------------------------------------
        self._glyph_buttons.append((open_history, "clock"))
        recent = self._section("Recent transcripts", heading_height, open_history)
        layout.addLayout(recent)

        self._recent_frame = QFrame()
        self._recent_frame.setProperty("card", "stat")
        self._recent_layout = QVBoxLayout(self._recent_frame)
        # As tight as five two-line rows need to fit the window's default height
        # in Segoe UI, whose lines are taller than those of most fonts.
        self._recent_layout.setContentsMargins(12, 6, 12, 6)
        self._recent_layout.setSpacing(4)
        recent.addWidget(self._recent_frame)

        layout.addStretch(1)
        self.refresh()

    # ---------------------------------------------------------------- helpers

    @staticmethod
    def _section(text: str, height: int, action: QWidget | None = None) -> QVBoxLayout:
        """A section's own layout, opened by its heading line: `text`, `height`
        pixels tall and centred, with `action` at the far end."""
        label = QLabel(text.upper())
        label.setProperty("role", "section")
        label.setMinimumHeight(height)
        line = QHBoxLayout()
        line.addWidget(label)
        line.addStretch(1)
        if action is not None:
            line.addWidget(action)
        section = QVBoxLayout()
        section.setSpacing(_HEADING_GAP)
        section.addLayout(line)
        return section

    def restyle_icons(self, color: str, selected_color: str) -> None:
        """Repaint the quick-action icons in the given colours. Called by
        SettingsWindow when the OS light/dark scheme changed — the stylesheet
        follows automatically, code-painted pixmaps do not."""
        for button, glyph in self._glyph_buttons:
            button.setIcon(
                glyph_icon(
                    glyph,
                    color,
                    active_color=selected_color,
                    size=_QUICK_ICON_SIZE,
                )
            )

    def recolor_icons(self) -> None:
        """Repaint all Home glyph icons using the active theme palette."""
        from .theme import ACCENT, tokens

        colors = tokens()
        self.restyle_icons(colors["muted"], ACCENT)

    def _open_whats_new(self) -> None:
        dialog = WhatsNewDialog(self)
        dialog.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose, True)
        dialog.exec()

    def _on_alert_action(self) -> None:
        if callable(self._alert_callback):
            try:
                self._alert_callback()
            except Exception:
                log.exception("alert bar action failed")

    def _go(self, page: str, field: str = "") -> None:
        """Open `page` — on the option in the window's attribute `field`, when
        one is named and the window has it, else at the top."""
        try:
            widget = getattr(self._window, field, None) if field else None
            if widget is not None:
                self._window._go_to_setting(page, widget)
            else:
                self._window._show_page(page)
        except Exception:
            log.exception("could not open page %r", page)

    def _go_to_model(self) -> None:
        """Parakeet has a model list of its own, and the Engine page shows it
        only while that backend is selected (the other one is hidden then)."""
        parakeet = getattr(self._window, "pk_model_combo", None)
        shown = parakeet is not None and not parakeet.isHidden()
        self._go("Engine", "pk_model_combo" if shown else "model_combo")

    def _system_setting(self, key: str, fallback: str) -> str:
        """One string out of `cfg["system_audio"]`, never raising.

        config.json is untrusted on-disk input: a hand-edited one can leave a
        scalar where the section belongs (config._merge keeps the defaults and
        logs it, so this is belt and braces) or a null where a combination
        belongs. Anything that is not a string is the fallback — for `hotkey`
        that means "off", the right answer for a value that is no combination.
        """
        try:
            value = self.cfg["system_audio"][key]
        except Exception:
            log.debug("could not read system_audio.%s for the Home page", key, exc_info=True)
            return fallback
        return value if isinstance(value, str) else fallback

    def _failed_takes_count(self) -> int:
        """How many kept recordings failed to transcribe. Since #506 the
        store keeps every take, so only the "failed" ones count — a take that
        went fine is no "failed recording waiting for retry"."""
        from .failed_takes_text import STATUS_FAILED, known_status

        failed_takes = getattr(self._app, "failed_takes", None)
        if failed_takes is None:
            return 0
        try:
            return sum(
                known_status(take.get("status")) == STATUS_FAILED
                for take in failed_takes.entries()
            )
        except Exception:
            log.debug("could not read failed_takes for Home page", exc_info=True)
            return 0

    def _source(self) -> str:
        """Which source the app's running (or most recent) take records from.
        getattr for the reason tray._source spells out: the self-test's App
        stub predates the second source, and a hero label must never be what
        breaks against it."""
        return getattr(self._app, "recording_source", SOURCE_MIC)

    def _toggle(self) -> None:
        """Post the start/stop toggle, debounced: a double-click emits two
        clicked signals before the 100 ms event poll runs, which would queue
        start + stop back to back and end in "Recording too short".

        Posted for the source of the *running* take, like the tray's two
        entries: App refuses a microphone toggle while system audio is
        recording ("A system audio recording is already running — stop that one
        first."), so a plain toggle would leave this button unable to stop the
        take it is labelled for. With nothing running it starts a microphone
        take — the payload-less toggle every surface posts (app.event_source).
        """
        now = time.monotonic()
        if now - self._last_toggle < 0.4:
            return
        self._last_toggle = now
        if self._state == "recording" and self._source() == SOURCE_SYSTEM:
            self._app.post("toggle", SOURCE_SYSTEM)
            return
        self._app.post("toggle")

    # ---------------------------------------------------------------- refresh

    def set_available_update(self, release, checked_at: str = "") -> None:
        """Update the contextual alert bar with the latest update check result
        without recreating the page. `checked_at` is part of the signature
        every update receiver shares; the alert bar shows no check time."""
        self._available_update = release
        self._refresh_alert_bar()

    def _refresh_alert_bar(self) -> None:
        release = self._available_update
        if release is None:
            release = getattr(self._app, "available_update", None)
        failed_count = self._failed_takes_count()
        paused = bool(getattr(self._app, "hotkey_paused", False))
        load_failed = bool(getattr(self.cfg, "load_failed", False))

        if release is not None:
            tag = _format_tag(getattr(release, "tag", str(release)))
            self._show_alert(
                f"Update available: {tag}",
                "Review && update",
                "Open the Updates page to review release notes and install.",
                lambda: self._go("Updates"),
                accent=True,
            )
        elif failed_count > 0:
            noun = "recording" if failed_count == 1 else "recordings"
            self._show_alert(
                f"{failed_count} failed {noun} saved for retry",
                "Open history",
                "Open History to retry or remove saved failed recordings.",
                lambda: self._go("History"),
                accent=False,
            )
        elif paused:
            self._show_alert(
                "Hotkey is paused",
                "Resume",
                "Resume the global dictation hotkey.",
                lambda: self._app.post("toggle_hotkey_pause"),
                accent=False,
            )
        elif load_failed:
            self._show_alert(
                "Settings fell back to defaults (unreadable config.json)",
                "Open config folder",
                "Open the folder containing config.json.",
                lambda: self._app.post("open_config"),
                accent=False,
            )
        else:
            self._alert_callback = None
            self._alert_bar.setVisible(False)

    def _show_alert(
        self,
        message: str,
        action_text: str,
        tooltip: str,
        callback,
        *,
        accent: bool,
    ) -> None:
        self._alert_label.setText(message)
        self._alert_action.setText(action_text)
        self._alert_action.setToolTip(tooltip)
        # The button's text alone ("Resume", "Open history") says nothing about
        # what it acts on — the message is a sibling label, not a label
        # relation, and "Open history" is also the Recent transcripts button
        # further down. The description carries the alert to a screen reader;
        # Qt reads it instead of the tooltip, so the tooltip rides along.
        self._alert_action.setAccessibleDescription(f"{message}. {tooltip}")
        self._alert_callback = callback
        if bool(self._alert_action.property("accent")) != accent:
            self._alert_action.setProperty("accent", accent)
            style = self._alert_action.style()
            style.unpolish(self._alert_action)
            style.polish(self._alert_action)
        self._alert_bar.setVisible(True)

    def refresh(self) -> None:
        """Re-read config + history into the cards. Called when the page is
        shown, after settings were applied and when a recording finished."""
        self._available_update = getattr(self._app, "available_update", self._available_update)
        self._refresh_alert_bar()
        self._refresh_chips()
        self._refresh_stats()
        self._refresh_active_features()
        self._refresh_recent()
        self.set_state(getattr(self._app, "state", "idle"))

    def refresh_engine(self) -> None:
        """The app switched engines by itself (the VRAM fallback): only the
        parts that name the engine. A full `refresh` would rebuild the recent
        transcripts under a user who did nothing."""
        self._refresh_stats()
        self._refresh_active_features()

    @staticmethod
    def _clear_layout(layout) -> None:
        """Remove and delete every widget in `layout`. Detach + hide first:
        a deleteLater'd widget keeps painting until the event loop deletes
        it, which leaves visible ghosts when the layout is rebuilt twice in
        one event-loop pass (e.g. page change + state change)."""
        while layout.count():
            item = layout.takeAt(0)
            widget = item.widget()
            if widget is not None:
                widget.hide()
                widget.setParent(None)
                widget.deleteLater()

    @staticmethod
    def _source_caption(text: str) -> QLabel:
        """The dimmed label that names which source a key-cap row belongs to.

        `heroHint` is theme.py's only dimmed-on-the-gradient label style, and
        it already follows the red recording state — so the caption cannot end
        up as bright as the caps it explains. This only picks the hook; the
        styling stays in theme.py.
        """
        label = QLabel(text)
        label.setObjectName("heroHint")
        return label

    def _fill_caps(self, row, combo: str, caption: str) -> None:
        """Render `combo` into `row` as key caps, followed by `caption`.

        One renderer for both hotkeys — keymap.pretty_keys stays the single
        source of a cap label, here as on the tray and the floating icon. An
        empty `combo` renders nothing, and an empty `caption` is left out: with
        one row there is nothing to confuse it with, so the hero keeps the bare
        caps it always showed.
        """
        for cap in pretty_keys(combo):
            chip = QLabel(cap)
            chip.setObjectName("keycap")
            row.addWidget(chip)
        if caption:
            row.addWidget(self._source_caption(caption))

    def _refresh_chips(self) -> None:
        self._clear_layout(self._chips_row)
        self._clear_layout(self._sys_chips_row)
        system = self._system_setting("hotkey", "")
        # Captions only once there really are two rows, and taken from
        # `choices.source_label` — the wording every notification about a take
        # is built from — so this page cannot name a source differently than
        # the message about it does.
        mic_caption = source_label(SOURCE_MIC).capitalize() if system else ""
        sys_caption = source_label(SOURCE_SYSTEM).capitalize() if system else ""
        self._fill_caps(self._chips_row, self.cfg["hotkey"], mic_caption)
        self._fill_caps(self._sys_chips_row, system, sys_caption)
        self._sys_chips_wrap.setVisible(bool(system))

    def _engine_str(self, key: str, default: str) -> str:
        """One setting of the running engine, as text. A device that failed
        this session is the CPU, whatever the setting says."""
        if key in ("device", "openvino_device"):
            if getattr(getattr(self._app, "transcriber", None), "_forced_cpu", False):
                return "cpu"
        try:
            val = running_config(self._app)[key]
        except Exception:
            return default
        return str(val).strip() if val is not None else default

    def _format_runtime_detail(self, backend: str) -> str:
        """Concise backend + runtime/device summary without duplicating language."""
        if cloud_providers.is_cloud(backend):
            # The provider is where a recording goes; for a proxy, that is its host.
            name = cloud_providers.provider_name(backend)
            conn = cloud_providers.connection(self.cfg, backend)
            host = cloud_providers.server_name(backend, conn)
            return f"{name} · {host}" if backend == cloud_providers.LITELLM and host else name
        short_backend = _BACKEND_SHORT.get(backend, backend)
        transcriber = getattr(self._app, "transcriber", None)
        runtime = getattr(transcriber, "runtime", None)
        if isinstance(runtime, (tuple, list)) and runtime and runtime[0]:
            dev = str(runtime[0]).upper()
            prec = str(runtime[1]).strip() if len(runtime) >= 2 and runtime[1] else ""
            return f"{short_backend} · {dev} ({prec})" if prec else f"{short_backend} · {dev}"
        if backend == "parakeet":
            dev = self._engine_str("device", "auto")
            quant = self._engine_str("parakeet_quantization", "int8")
            dev_label = "Auto" if dev.lower() == "auto" else dev.upper()
            return f"{short_backend} · {dev_label} ({quant})" if quant else f"{short_backend} · {dev_label}"
        if backend == "openvino":
            dev = self._engine_str("openvino_device", "auto")
            prec = self._engine_str("openvino_precision", "int8")
            dev_label = "Auto" if dev.lower() == "auto" else dev.upper()
            return f"{short_backend} · {dev_label} ({prec})" if prec else f"{short_backend} · {dev_label}"
        dev = self._engine_str("device", "auto")
        ct = self._engine_str("compute_type", "auto")
        dev_label = "Auto" if dev.lower() == "auto" else dev.upper()
        if dev.lower() == "cpu" and ct in _GPU_ONLY_COMPUTE:
            ct = "auto"  # as resolve_runtime: the CPU runs its own choice
        if ct and ct.lower() != "auto":
            return f"{short_backend} · {dev_label} ({ct})"
        return f"{short_backend} · {dev_label}"

    def _refresh_stats(self) -> None:
        # The engine that is running, which is not the one on the Engine page
        # while the VRAM fallback transcribes.
        cfg = running_config(self._app)
        backend = cfg["backend"]
        parakeet = None
        if backend == "parakeet":
            from .parakeet_models import parakeet_model

            parakeet = parakeet_model(cfg["parakeet_model"])
            self.card_model.value.setText(parakeet.title)
            self.card_model.detail.setText(self._format_runtime_detail(backend))
        else:
            model = str(cfg["model"])
            if cloud_providers.is_cloud(backend):
                model = cloud_providers.selected_model(cfg) or "No model"
            self.card_model.value.setText(model.rsplit("/", 1)[-1])
            self.card_model.detail.setText(self._format_runtime_detail(backend))
        if parakeet is not None and parakeet.language:
            # A single-language Parakeet model: that language, whatever the
            # Whisper setting says.
            self.card_language.value.setText(language_label(parakeet.language))
            self.card_language.detail.setText("the only language this model knows")
        elif parakeet is not None:
            # The language setting does not apply to Parakeet — it always
            # auto-detects; showing the configured Whisper language here
            # would be wrong.
            self.card_language.value.setText("Auto-detect")
            self.card_language.detail.setText("Parakeet detects the language itself")
        else:
            self.card_language.value.setText(language_label(self.cfg["language"]))
            self.card_language.detail.setText(
                "fixed for better accuracy" if self.cfg["language"] != "auto" else "detected per recording"
            )
        # Never call PortAudio synchronously on the UI thread: read only the
        # cached/known device name (like tray.py), falling back cleanly.
        device = self.cfg["input_device"]
        known = microphone_in_use(self.cfg)
        if known:
            mic_label = known
        elif isinstance(device, int) and not isinstance(device, bool):
            mic_label = f"Device #{device}"
        else:
            mic_label = SYSTEM_DEFAULT_DEVICE
        self.card_mic.value.setText(mic_label)
        # A hand-edited value that is no length: the default is what counts.
        longest = duration_label(self.cfg["max_seconds"]) or duration_label(DEFAULTS["max_seconds"])
        self.card_mic.detail.setText(f"up to {longest} per recording")
        # One pass at the end rather than after each branch above: every card
        # is written on some path through this method, and a description left
        # behind by the previous refresh would be read out as the current one.
        for card in (self.card_model, self.card_language, self.card_mic):
            card.sync_accessible_description()

    def _refresh_active_features(self) -> None:
        parts: list[str] = []
        sys_hotkey = self._system_setting("hotkey", "")
        if sys_hotkey:
            caps = pretty_keys(sys_hotkey)
            parts.append(f"System audio: {'+'.join(caps) if caps else sys_hotkey}")
        try:
            asst = self.cfg["assistant"]
            asst_on = bool(asst.get("enabled")) if isinstance(asst, dict) else False
            sys_asst = asst.get("system_audio") if isinstance(asst, dict) else None
            if not asst_on and isinstance(sys_asst, dict):
                asst_on = bool(sys_asst.get("enabled"))
            if asst_on:
                parts.append("Assistant: On")
        except Exception:
            pass
        try:
            backend = running_config(self._app)["backend"]
            if bool(self.cfg["live_typing"]) and backend == "faster-whisper":
                parts.append("Live typing: On")
        except Exception:
            pass
        try:
            integ = self.cfg["integrations"]
            if isinstance(integ, dict) and bool(integ.get("mute_while_recording")):
                targets = integ.get("targets")
                if isinstance(targets, list):
                    active_mutes = sum(
                        1
                        for t in targets
                        if isinstance(t, dict)
                        and t.get("enabled")
                        and str(t.get("hotkey") or "").strip()
                    )
                    if active_mutes:
                        parts.append(f"Mute apps: {active_mutes}")
        except Exception:
            pass
        if parts:
            self._active_features_label.setText("Active: " + " · ".join(parts))
            self._active_features_label.setVisible(True)
        else:
            self._active_features_label.setText("")
            self._active_features_label.setVisible(False)

    def _empty_recent_text(self, unreadable: bool) -> str:
        """Which of the empty states this panel is actually in."""
        if unreadable:
            return "Could not read the transcript history."
        try:
            enabled = bool(self.cfg["history_enabled"])
        except Exception:
            # A hand-edited config must not decide this panel's fate: the
            # optimistic wording is the one that is right on a fresh install.
            log.debug("could not read history_enabled for the Home page", exc_info=True)
            enabled = True
        if not enabled:
            return (
                "History is off — new transcripts are not stored. Turn on "
                "“Keep a history of transcribed text” in Settings → History "
                "to collect them."
            )
        failed_count = self._failed_takes_count()
        if failed_count > 0:
            noun, them = ("recording", "it") if failed_count == 1 else ("recordings", "them")
            return (
                f"{failed_count} failed {noun} waiting for retry — open History "
                f"to retry or remove {them}."
            )
        return "No transcripts yet — the text of your next dictation shows up here."

    def _refresh_recent(self) -> None:
        self._clear_layout(self._recent_layout)
        self._stamps = []
        entries = []
        unreadable = False
        try:
            entries = self._app.history.entries()[:_RECENT_LIMIT]
        except Exception:
            log.exception("could not read the transcript history")
            unreadable = True
        if not entries:
            empty = QLabel(self._empty_recent_text(unreadable))
            empty.setProperty("role", "hint")
            elastic_label(empty, min_chars=16)
            self._recent_layout.addWidget(empty)
            return
        for i, entry in enumerate(entries):
            if i:
                divider = QFrame()
                divider.setProperty("role", "divider")
                divider.setFixedHeight(1)
                self._recent_layout.addWidget(divider)
            self._recent_layout.addWidget(self._recent_row(entry))
        # Rebuilt rows join the end of the window's Tab chain, behind Save.
        tab_after(self._open_history_button, self._recent_frame)

    def _update_stamps(self) -> None:
        """Say anew which listed transcripts are from today, and come back at
        the next midnight while the page is on screen.

        The window can stay open for days, so a "Today" set when the row was
        built would be wrong the next morning. The timer covers a window left
        open; it does not run on while the computer sleeps, so showing the page
        and activating its window (showEvent, event) ask as well. Only the
        labels change: rebuilding the rows would take the focus or a text
        selection from someone using them."""
        for label, when in self._stamps:
            label.setText(friendly_time(when))
        if not self.isVisible():
            return
        now = time.time()
        self._midnight_timer.start(int(max(0.0, next_midnight(now) - now) * 1000) + 1000)

    def showEvent(self, event) -> None:  # noqa: N802 (Qt naming)
        super().showEvent(event)
        self._update_stamps()

    def hideEvent(self, event) -> None:  # noqa: N802 (Qt naming)
        super().hideEvent(event)
        self._midnight_timer.stop()

    def event(self, event) -> bool:
        # Qt hands a window's activation down to its visible children.
        if event.type() == QEvent.Type.WindowActivate:
            self._update_stamps()
        return super().event(event)

    def _recent_row(self, entry: dict) -> QWidget:
        row = QWidget()
        rh = QGridLayout(row)
        rh.setContentsMargins(0, 0, 0, 0)
        rh.setHorizontalSpacing(10)
        rh.setColumnStretch(0, 1)
        body = QVBoxLayout()
        body.setSpacing(0)
        # Neither helper raises: a corrupt history.json must never prevent this
        # window from opening (this runs during SettingsWindow construction).
        stamp = entry_timestamp(entry)
        when = entry.get("time")
        stamp_label = QLabel(friendly_time(when))
        stamp_label.setProperty("role", "hint")
        stamp_label.setToolTip(stamp)
        self._stamps.append((stamp_label, when))
        body.addWidget(stamp_label)
        raw = str(entry.get("text", ""))
        # Flattened/truncated for the label only — Copy hands back the raw
        # transcript with its line breaks, exactly like the History page.
        flat = raw.replace("\n", " ")
        shown = flat if len(flat) <= _RECENT_CHARS else flat[:_RECENT_CHARS].rstrip() + "…"
        text_label = QLabel(shown)
        # Plain text, never Qt's AutoText guess — the transcript is untrusted
        # input (history.json is hand-editable, and an assistant response
        # arrives verbatim). A first line that looks like markup would be
        # rendered as HTML instead of shown, so the row would display something
        # other than the text its Copy button hands back.
        text_label.setTextFormat(Qt.TextFormat.PlainText)
        text_label.setTextInteractionFlags(
            Qt.TextInteractionFlag.TextSelectableByMouse
            | Qt.TextInteractionFlag.TextSelectableByKeyboard
        )
        text_label.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        # A wrapping label demands its longest unbreakable word as minimum
        # width — one long URL/token in a transcript would clip every card on
        # the Home page (its scroll area has no horizontal scrollbar).
        elastic_label(text_label)
        tip = recent_tooltip(raw, shown)
        if tip:
            text_label.setToolTip(tip)
            # The tooltip only exists for a pointer: a screen reader announces
            # the label's text — the cut row — and never reads a tooltip, so
            # the rest of the transcript was out of its reach. Same text and
            # caps as the tooltip, as plain text (an accessible description is
            # never rendered as markup).
            full, _cut = preview_text(
                raw.strip(), _RECENT_TOOLTIP_CHARS, _RECENT_TOOLTIP_LINES
            )
            text_label.setAccessibleDescription(full)
        body.addWidget(text_label)
        rh.addLayout(body, 0, 0)
        copy_btn = quiet_button("Copy")
        copy_btn.setAutoDefault(False)
        copy_btn.setToolTip("Put the full transcript back on the clipboard.")
        # One "Copy" per listed transcript: without a per-row name a screen
        # reader announces the same button once per row, and the timestamp
        # above it is a sibling label, not a label relation (see _StatCard).
        # The full stamp, which stays true when the label's "Today" does not.
        copy_btn.setAccessibleName(
            f"Copy the transcript from {stamp}" if stamp else "Copy this transcript"
        )
        copy_btn.clicked.connect(lambda _checked=False, t=raw, b=copy_btn: self._copy(t, b))
        rh.addWidget(copy_btn, 0, 1, Qt.AlignmentFlag.AlignTop | Qt.AlignmentFlag.AlignRight)
        # Room for what it says after a click, or the text would wrap anew.
        rh.setColumnMinimumWidth(1, width_for(copy_btn, "Copy", *COPY_OUTCOMES))
        return row

    def _copy(self, text: str, button: QPushButton) -> None:
        # Reports a failed clipboard write on the button — see copy_with_feedback.
        copy_with_feedback(text, button)

    # ------------------------------------------------------------------ state

    def _recording_state_text(self) -> str:
        """The hero headline of a running take, with its clock once one has
        ticked. Same wording and same `format_duration` as the tray and the
        floating icon, so the three surfaces cannot render one second three
        ways.

        The source is named while system audio is recording, and "speak now"
        drops with it: that take records what the computer plays, so telling
        the user to speak would ask for the one thing that is not being
        recorded."""
        system = self._source() == SOURCE_SYSTEM
        head = f"Recording {source_label(SOURCE_SYSTEM)}" if system else "Recording"
        if self._elapsed is not None:
            head = f"{head} {format_duration(self._elapsed)}"
        return head if system else f"{head} — speak now"

    def set_elapsed(self, seconds) -> None:
        """Count the running take up in the hero headline, once a second."""
        if self._state == "processing":
            self.state_label.setText(transcribing_label(seconds))
            return
        if self._state != "recording":
            return
        self._elapsed = seconds
        self.state_label.setText(self._recording_state_text())

    def _idle_hint(self, mode_hint: str) -> str:
        """The hero's idle line: which hotkey to press, and in which mode."""
        if not self._system_setting("hotkey", ""):
            return f"Press the hotkey in any app. {mode_hint}"
        system_mode = self._system_setting("hotkey_mode", "toggle")
        plays = f"The {source_label(SOURCE_SYSTEM)} hotkey records what the computer plays"
        if system_mode == self.cfg["hotkey_mode"]:
            tail = f"{plays}, the same way."
        elif system_mode == "hold":
            tail = f"{plays} while the keys are held."
        else:
            again = "insert" if inserts_system_audio(self.cfg) else "copy the text"
            tail = f"{plays} — press once to start, again to {again}."
        return f"Press the {source_label(SOURCE_MIC)} hotkey in any app. {mode_hint} {tail}"

    def set_state(self, state: str) -> None:
        """Mirror the app state into the hero card. Called via
        SettingsWindow.set_app_state on every state transition, and by
        App._toggle_hotkey_pause with the unchanged state — the idle line
        names the pause, which is no transition of its own."""
        previous, self._state = self._state, state
        # A new state owns a fresh clock: leaving "recording" drops the
        # counter, entering it starts from the wording without one until the
        # first tick arrives.
        self._elapsed = None
        if self._hero.property("state") != state:
            # Re-polish so the QSS picks up the state-dependent gradient.
            self._hero.setProperty("state", state)
            style = self._hero.style()
            for widget in (self._hero, self.record_button):
                style.unpolish(widget)
                style.polish(widget)
        mode_hint = (
            "Hold the keys while you speak — release to insert."
            if self.cfg["hotkey_mode"] == "hold"
            else "Press once to start, press again to insert."
        )
        source = self._source()
        inserts = source == SOURCE_MIC or inserts_system_audio(self.cfg)
        if state == "recording":
            name = source_label(source)
            self.state_label.setText(self._recording_state_text())
            self.hint_label.setText(
                "Stop to transcribe — the text is inserted into the window in front by "
                "then, unless that is this one."
                if inserts
                else "Stop to transcribe — the text is copied to the clipboard."
            )
            # Which take this stops belongs on the button, not only in the
            # headline: the microphone's label stays what it was, the second
            # source names itself so the parenthesis and the posted event
            # (see _toggle) always agree about what is being stopped.
            self.record_button.setText(
                "Stop && transcribe" if source == SOURCE_MIC else f"Stop && transcribe ({name})"
            )
            # No promise to insert: with the click, this window is in front.
            where = (
                "The text is inserted at the cursor of the window in front by then — if "
                "that is still this window, a notification says where the text is."
                if inserts
                else "The text is copied to the clipboard."
            )
            self.record_button.setToolTip(
                f"Stop the running {name} recording and transcribe it. {where}"
            )
            self.record_button.setEnabled(True)
            self.cancel_button.setText("Cancel")
            self.cancel_button.setToolTip(
                with_cancel_key(
                    self._app, "Discard the running recording — nothing is inserted."
                )
            )
            self.cancel_button.setVisible(True)
        elif state == "processing":
            self.state_label.setText(transcribing_label())
            # A file or a kept recording transcribed again; with the history off
            # the latter's text goes to the clipboard.
            stays = never_inserted(self._app)
            if stays and self.cfg["history_enabled"]:
                hint = "The transcript goes to the history — nothing is inserted at the cursor."
            elif inserts and not stays:
                hint = (
                    "The text is inserted into the window in front in a moment, unless that is "
                    "this one."
                )
            else:
                hint = "The text is copied to the clipboard in a moment."
            self.hint_label.setText(hint)
            self.record_button.setText("Transcribing…")
            self.record_button.setToolTip(_START_TOOLTIP)
            self.record_button.setEnabled(False)
            # As in the two icon menus (tray.cancel_entry): with the history off
            # the text held back is gone, so the button must not promise a page.
            if self.cfg["history_enabled"]:
                self.cancel_button.setText("Don't insert")
                self.cancel_button.setToolTip(
                    "Keep this transcript out of the cursor and save it to History only"
                )
            else:
                self.cancel_button.setText("Discard")
                self.cancel_button.setToolTip(
                    "Do not insert this transcript. The history is off, so it is not kept "
                    "anywhere."
                )
            self.cancel_button.setVisible(not stays)
        else:
            self.state_label.setText("Ready to dictate")
            # getattr for the reason _source gives: the self-test's App stub
            # predates the pause flag.
            paused = bool(getattr(self._app, "hotkey_paused", False))
            self.hint_label.setText(_PAUSED_HINT if paused else self._idle_hint(mode_hint))
            self.record_button.setText("Start recording")
            self.record_button.setToolTip(_START_TOOLTIP)
            self.record_button.setEnabled(True)
            self.cancel_button.setVisible(False)
            if previous in ("recording", "processing") and self.isVisible():
                # A finished recording may have added a transcript. Only on a
                # real transition — refresh() already rebuilt the list, and
                # entries() re-reads the history file each call. Only while
                # actually on screen: a closed window keeps receiving state
                # (App replaces it on the next open) and a background page is
                # refreshed by _on_page_changed when it is shown again.
                self._refresh_recent()
        if self.isVisible():  # for the same reason: it lists the kept recordings
            self._refresh_alert_bar()
