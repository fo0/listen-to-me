"""First-run onboarding wizard: the essential choices on the very first launch.

Shown once when no config file exists yet (Config.first_run). It collects only
the settings a new user must get right and writes them into the config on
Finish; everything else keeps its default and stays editable in the settings
window later. The pages, in order:

1. Recording hotkey.
2. Spoken language.
3. Transcription engine — "Recommended for this PC" (preselected: the setup
   `autoconfig` picks for this machine's hardware probe and the language from
   page 2) or "Choose manually" (backend, device, Intel device, Whisper model,
   Parakeet model). Its own module: `onboarding_engine`.
4. Microphone — the input device, with the same three-second level test as
   Settings → Audio (`mic_test_widget`).
5. Startup behaviour.
"""

from __future__ import annotations

import logging

from PySide6.QtGui import QGuiApplication
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QMessageBox,
    QPushButton,
    QVBoxLayout,
    QWidget,
    QWizard,
    QWizardPage,
)

from . import APP_NAME, device_picks
from .choices import (
    LANGUAGES,
    SOURCE_MIC,
    fill_microphone_combo,
    input_device_choices,
    input_device_from_label,
    language_from_label,
    language_label,
    microphone_in_combo,
    testable_microphone,
)
from .cloud_providers import is_cloud
from .hotkey_edit import HotkeyEdit
from .hotkeys import Hotkeys
from .keymap import readable_keys
from .mic_test_widget import APP_BUSY_TEXT, MicTestWidget, app_busy
from .onboarding_engine import (
    PAGE_MARGIN,
    EnginePage,
    field_label,
    hint_label,
    hint_with_info,
    page_body,
    page_height,
)
from .qtutil import busy_cursor, elastic_combo, elastic_label, flash_button, guard_wheel
from .widgets import HotkeyCaptureDialog, InfoButton

log = logging.getLogger(__name__)

_WIDTH = 620


def _invalid_hotkey_reason(hotkey: str) -> str:
    """The hotkey page's refusal, worded as the settings window words it."""
    return f"“{hotkey}” is not a valid combination — click “Change…” and press the keys."


def _next_steps(hotkey: str) -> str:
    """The last page's line on what to do once the wizard is done."""
    keys = readable_keys(str(hotkey).strip()) or "the hotkey"
    return f"Then press {keys} in any app and speak. The app waits in the tray."


def _form(page: QWizardPage) -> QFormLayout:
    """A form at the top of `page`; the room below it stays out of its rows."""
    layout = QVBoxLayout(page_body(page))
    layout.setContentsMargins(0, 0, 0, 0)
    fields = QWidget()
    form = QFormLayout(fields)
    form.setContentsMargins(0, 0, 0, 0)
    layout.addWidget(fields)
    layout.addStretch(1)
    return form


class _Page(QWizardPage):
    """A wizard page with an optional validate hook run on Next/Finish."""

    def __init__(self, title: str, subtitle: str, validate=None):
        super().__init__()
        self.setTitle(title)
        self.setSubTitle(subtitle)
        self._validate = validate

    def validatePage(self) -> bool:
        return self._validate() if self._validate is not None else True


class OnboardingWizard(QWizard):
    """Modal first-run setup. On accept the chosen values are written into
    ``cfg.data`` — saving and applying is the caller's job (App), so the wizard
    stays constructible with a bare Config in the headless self-test.

    ``app`` is optional and used only to pause the live global hotkey while the
    key picker is open or the microphone test records (see
    _pause_app_hotkeys), and to refuse that test while a take runs; without
    it the wizard works exactly as before, just unable to pause anything.

    ``probe`` stands in for `diagnostics.hardware_status` on the engine page
    (onboarding_engine) — the self-test passes one, so it never probes real
    hardware on a thread it cannot join."""

    def __init__(self, cfg, parent=None, app=None, probe=None):
        super().__init__(parent)
        self.cfg = cfg
        self._app = app
        self._hotkeys_paused_for_mic = False
        # Set once the user has moved on from the first page; see reject().
        self._past_start = False
        self._force_close = False  # set by force_close(); see there
        self._screen_clamped = False
        self.setWindowTitle(f"{APP_NAME} setup")
        self.setWizardStyle(QWizard.WizardStyle.ClassicStyle)
        self.setOption(QWizard.WizardOption.NoBackButtonOnStartPage, True)
        # Without its banner; the plain title left over goes in
        # _take_over_frame.
        self.setOption(QWizard.WizardOption.IgnoreSubTitles, True)
        self._build_buttons()

        self.addPage(self._build_hotkey_page())
        self.addPage(self._build_speech_page())
        # Built after the language combo it reads; its probe starts here, so
        # it has usually answered by the time the user arrives on the page.
        self.engine_page = EnginePage(cfg, self._selected_language, probe=probe)
        self.addPage(self.engine_page)
        self._audio_page = self._build_audio_page()
        self.addPage(self._audio_page)
        self.addPage(self._build_startup_page())
        page_ids = self.pageIds()
        for number, page_id in enumerate(page_ids, start=1):
            self.page(page_id).head.set_step(number, len(page_ids))
        self.resize(_WIDTH, 420)  # until shown, see _fit_to_pages
        # Leaving the Microphone page (or closing the wizard, see done) stops
        # a running level test — it holds the microphone.
        self.currentIdChanged.connect(self._on_page_changed)

        # A stray wheel tick must not silently change a choice (same guard as
        # the settings window): combos react to the wheel only once focused.
        guard_wheel(*self.findChildren(QComboBox))

    def _build_buttons(self) -> None:
        """Cancel apart on the left, the way on at the right: Next, and Finish
        in its place on the last page, is the one accent button. QWizard makes
        the same one the default, so Enter goes forward."""
        kind = QWizard.WizardButton
        for button, text in (
            (kind.BackButton, "&Back"),
            (kind.NextButton, "&Next"),
            (kind.FinishButton, "&Finish"),
        ):
            self.setButtonText(button, text)
            if button != kind.BackButton:
                forward = self.button(button)
                forward.setProperty("accent", True)
                # QWizard hands its buttons out styled already.
                forward.style().unpolish(forward)
                forward.style().polish(forward)
        self.setButtonLayout(
            [
                kind.CancelButton,
                kind.Stretch,
                kind.BackButton,
                kind.NextButton,
                kind.FinishButton,
            ]
        )

    def showEvent(self, event) -> None:  # noqa: N802 (Qt naming)
        # Before QDialog places the window, which goes by its size.
        if not self._screen_clamped:
            self._screen_clamped = True
            self._fit_to_pages(self._take_over_frame())
            self._clamp_to_screen()
        super().showEvent(event)

    def _take_over_frame(self) -> int:
        """Take QWizard's own title and rule out of the window and line its
        buttons up with the pages; returns the height of the button row.

        Each page draws its head itself (onboarding_engine.PageHead), and Qt
        has no option to go without its own. Both stay in Qt's layout, without
        height: it would show a hidden one again on the next page."""
        frame = self.currentPage().parentWidget()
        inner = frame.parentWidget()
        for child in inner.children():
            rule = type(child) is QWidget and child.maximumHeight() <= 2
            if rule or isinstance(child, QLabel):
                child.setFixedHeight(0)
        frame.setContentsMargins(0, 0, 0, 0)
        grid = inner.layout()
        grid.setContentsMargins(0, 0, 0, 0)
        grid.setVerticalSpacing(0)
        for row in range(grid.rowCount()):
            grid.setRowMinimumHeight(row, 0)
        for index in range(grid.count()):
            buttons = grid.itemAt(index).layout()
            if buttons is not None:
                buttons.setContentsMargins(PAGE_MARGIN, 14, PAGE_MARGIN, PAGE_MARGIN - 4)
                return buttons.totalSizeHint().height()
        return 0

    def _fit_to_pages(self, buttons: int) -> None:
        """One height for all pages, so nothing moves while paging: the tallest
        one with air for the lines that can still appear on it (a refused
        hotkey, the engine's reason, the microphone verdict), or the engine
        page with its manual fields open. More than that scrolls."""
        for child in self.findChildren(QWidget):
            child.ensurePolished()  # or the pages not shown yet count in the wrong font
        air = 4 * self.fontMetrics().lineSpacing()
        pages = [page_height(self.page(page_id), _WIDTH) + air for page_id in self.pageIds()]
        manual = self.engine_page.manual_height(_WIDTH) + PAGE_MARGIN // 2
        self.resize(_WIDTH, buttons + max(*pages, manual))

    def _clamp_to_screen(self) -> None:
        """Keep the wizard inside the available height of the screen it opens on."""
        screen = self.screen() or QGuiApplication.primaryScreen()
        if screen is None:
            return
        # Less the title bar, as high as QDialog takes it to be.
        max_h = screen.availableGeometry().height() - 40
        if max_h <= 0:
            return
        if self.minimumHeight() > max_h:
            self.setMinimumSize(self.minimumWidth(), max_h)
        if self.height() > max_h:
            log.info("onboarding wizard height clamped to the available %dpx", max_h)
            self.resize(self.width(), max_h)

    # -------------------------------------------------------------- pages

    def _build_hotkey_page(self) -> QWizardPage:
        page = _Page(
            f"Welcome to {APP_NAME}",
            "Press the hotkey, speak, press it again — the text lands at the cursor.",
            validate=self._validate_hotkey,
        )
        form = _form(page)
        row = QWidget()
        rh = QHBoxLayout(row)
        rh.setContentsMargins(0, 0, 0, 0)
        self.hotkey_edit = HotkeyEdit(self.cfg["hotkey"])
        self.hotkey_edit.setToolTip(
            "Type it like “Ctrl + Alt + Space”, or click “Change…” and press the keys."
        )
        # The form row's label buddies the containing widget, not this field.
        self.hotkey_edit.setAccessibleName("Recording hotkey")
        rh.addWidget(self.hotkey_edit, 1)
        pick = QPushButton("Change…")
        pick.setToolTip("Records the next key combination you press — no typing needed.")
        pick.clicked.connect(self._pick_hotkey)
        rh.addWidget(pick)
        form.addRow(field_label("Recording hotkey:"), row)
        self._hotkey_error = hint_label("")
        elastic_label(self._hotkey_error)  # it quotes whatever was typed
        # Styled as an error, not as one more grey hint — it sits directly
        # above the explanatory hint below and is the reason Next refused.
        self._hotkey_error.setProperty("role", "error")
        form.addRow("", self._hotkey_error)
        form.setRowVisible(self._hotkey_error, False)
        self._hotkey_form = form
        # Once Next has refused, the reason follows the field: it went on
        # naming the old value after the user had typed a working one, until
        # Next was pressed again — an error for a combination no longer there.
        self.hotkey_edit.textChanged.connect(self._recheck_hotkey_error)
        form.addRow(
            "",
            hint_with_info(
                "Pick a combination that no other application uses.",
                "The default toggle mode records between two presses. Hold mode "
                "(push-to-talk) can be enabled later in Settings → General.",
                accessible_name="About recording hotkey",
            ),
        )
        return page

    def _build_speech_page(self) -> QWizardPage:
        page = _Page(
            "Spoken language",
            "The language you dictate in."
            if is_cloud(self.cfg["backend"])
            else "The language you dictate in — speech is recognized locally, no cloud.",
        )
        form = _form(page)
        self.language_combo = QComboBox()
        self.language_combo.addItems([language_label(code) for code, _ in LANGUAGES])
        self.language_combo.setCurrentText(language_label(self.cfg["language"]))
        self.language_combo.setToolTip(
            "The language you dictate in. Fixing it improves accuracy and speed over auto-detect."
        )
        elastic_combo(self.language_combo)
        label = field_label("Spoken language:")
        label.setBuddy(self.language_combo)
        form.addRow(label, self.language_combo)
        hint = hint_label("The next page picks the speech engine and model for this language.")
        elastic_label(hint)
        form.addRow("", hint)
        return page

    def _build_audio_page(self) -> QWizardPage:
        page = _Page(
            "Microphone",
            "The input device recordings are captured from.",
        )
        form = _form(page)
        row = QWidget()
        rh = QHBoxLayout(row)
        rh.setContentsMargins(0, 0, 0, 0)
        self.input_combo = QComboBox()
        self.input_combo.setToolTip(
            "“System default” follows the OS sound settings — usually the right choice."
        )
        # The form row's label buddies the containing widget, not this combo.
        self.input_combo.setAccessibleName("Input device")
        # Device names come from the OS and can be arbitrarily long.
        elastic_combo(self.input_combo)
        rh.addWidget(self.input_combo, 1)
        refresh = QPushButton("Refresh")
        refresh.setToolTip("Re-scan the audio devices, e.g. after plugging in a headset.")
        # Not _load_devices directly: the usual outcome of a rescan is the very
        # same list, so the button looked dead in exactly the normal case —
        # the same trap the settings window's Refresh already avoids.
        self._devices_refresh_button = refresh
        refresh.clicked.connect(self._rescan_devices)
        rh.addWidget(refresh)
        form.addRow(field_label("Input device:"), row)
        # In the field column, as the instruction for the button below it.
        hint = hint_label("Speak for three seconds — the bar should move.")
        elastic_label(hint)
        form.addRow("", hint)
        # The same test as Settings → Audio, on the device selected above.
        self.mic_test = MicTestWidget(
            lambda: microphone_in_combo(self.input_combo).index,
            can_start=self._mic_test_refusal,
        )
        self.mic_test.started.connect(self._on_mic_test_started)
        self.mic_test.finished.connect(self._on_mic_test_finished)
        self.mic_test.add_to_form(form)
        self._load_devices()
        return page

    def _build_startup_page(self) -> QWizardPage:
        page = _Page(
            "Startup",
            "How the app starts. Finish saves your choices.",
        )
        layout = QVBoxLayout(page_body(page))
        layout.setContentsMargins(0, 0, 0, 0)
        self.chk_autostart = QCheckBox("Start with the system (run in background)")
        self.chk_autostart.setChecked(bool(self.cfg["autostart"]))
        self.chk_autostart.setToolTip(
            "Launch the app automatically when you log in, so the hotkey is always available."
        )
        layout.addWidget(self.chk_autostart)
        self.chk_start_in_tray = QCheckBox("Start minimized to the system tray")
        self.chk_start_in_tray.setChecked(bool(self.cfg["start_in_tray"]))
        self.chk_start_in_tray.setToolTip(
            "When enabled the app starts silently into the tray with no window. "
            "When disabled the settings window opens on launch."
        )
        layout.addWidget(self.chk_start_in_tray)
        next_row = hint_with_info(
            _next_steps(self.cfg["hotkey"]),
            f"Click the tray icon to open {APP_NAME} again; right-click for Settings, Help, "
            "and Quit. Every choice made here — and all other options — can be changed later "
            "in Settings at any time.",
            accessible_name=f"About {APP_NAME} in the system tray",
        )
        self._next_steps_label = next_row.findChild(QLabel)
        layout.addSpacing(6)
        layout.addWidget(next_row)
        layout.addStretch(1)
        return page

    # ------------------------------------------------------------ handlers

    def _selected_language(self) -> str:
        return language_from_label(self.language_combo.currentText())

    def _pause_app_hotkeys(self) -> bool:
        """Stop the app's live global hotkeys; False without an app.

        App registers the hotkey before it shows this wizard, so pressing the
        currently active combination while the key picker is open would start
        a real recording behind the modal wizard — on the user's very first
        launch — and pressing it during the microphone test would open a
        second input stream on the device under test. Nothing is applied until
        Finish, so the way back is simply `App._register_hotkey`, which
        registers both listeners again (same pattern as settings_ui).

        Both listeners (#191): a first launch inherits a config with no
        system-audio hotkey, but this wizard is also the path back after a
        deleted config file, and that combination would then be just as live
        as the microphone's. The lines mirror `SettingsWindow._stop_app_hotkeys`
        on purpose — an import from the settings window would not carry its
        weight for them.
        """
        app = self._app
        if app is None:  # bare-Config construction (headless self-test)
            return False
        try:
            app.hotkeys.stop()
            listener = getattr(app, "system_hotkeys", None)
            if listener is not None:
                listener.stop()
        except Exception:
            log.debug("could not pause the global hotkeys", exc_info=True)
        return True

    def _capture_hotkey(self) -> str | None:
        """Open the key picker with the app's live global hotkeys paused (see
        _pause_app_hotkeys)."""
        if not self._pause_app_hotkeys():
            return HotkeyCaptureDialog.ask(self)
        try:
            return HotkeyCaptureDialog.ask(self)
        finally:
            self._app._register_hotkey()

    def _set_hotkey_error(self, reason: str) -> None:
        self._hotkey_error.setText(reason)
        self._hotkey_form.setRowVisible(self._hotkey_error, bool(reason))
        self.hotkey_edit.setAccessibleDescription(reason)

    def _pick_hotkey(self) -> None:
        combo = self._capture_hotkey()
        if combo:
            self.hotkey_edit.set_combo(combo)
            # Cleared together with the label: a stale reason on the field
            # would still be read out after the picker replaced the value.
            self._set_hotkey_error("")

    def _validate_hotkey(self) -> bool:
        """Refuse Next on an unusable combination, and point at the field.

        Refusing while leaving everything where it is makes the error label the
        only sign that anything happened — a label a screen reader never reads,
        because focus is still on the Next button the user just pressed. So the
        reason is carried on the offending field as well and the caret is put
        there, exactly as the settings window's _validate does for the very
        same value.
        """
        if Hotkeys.validate(self.hotkey_edit.combo().strip()):
            self._set_hotkey_error("")
            return True
        reason = _invalid_hotkey_reason(self.hotkey_edit.text().strip())
        self._set_hotkey_error(reason)
        self.hotkey_edit.setFocus()
        return False

    def _recheck_hotkey_error(self) -> None:
        """Keep a shown refusal in step with the field while it is edited.

        Only while one is shown: before the first Next the field stays quiet,
        so typing a combination by hand is not interrupted at every keystroke.
        Fixed, the reason goes (label and field description together); still
        broken, it names what the field holds now. A parser that cannot be
        imported leaves the line as it is — Next checks again anyway.
        """
        if not self._hotkey_error.text():
            return
        hotkey = self.hotkey_edit.combo().strip()
        try:
            valid = Hotkeys.validate(hotkey)
        except Exception:
            log.debug("could not re-check the hotkey %r while editing", hotkey, exc_info=True)
            return
        reason = "" if valid else _invalid_hotkey_reason(self.hotkey_edit.text().strip())
        self._set_hotkey_error(reason)

    def _mic_test_refusal(self) -> str | None:
        """The microphone test's can_start: not while a take runs (the
        hotkey still records behind the wizard)."""
        if app_busy(self._app):
            return APP_BUSY_TEXT
        return (
            device_picks.rescan_if_changed(self.cfg, self.devices_rescanned)
            or testable_microphone(microphone_in_combo(self.input_combo))[1]
        )

    def _on_mic_test_started(self) -> None:
        self._hotkeys_paused_for_mic = self._pause_app_hotkeys()

    def _on_mic_test_finished(self, _outcome: str) -> None:
        if self._hotkeys_paused_for_mic:
            self._hotkeys_paused_for_mic = False
            try:
                self._app._register_hotkey()
            except Exception:
                log.debug("could not restore the global hotkeys", exc_info=True)

    def _on_page_changed(self, page_id: int) -> None:
        if page_id not in (-1, self.startId()):  # -1: restart() resetting
            self._past_start = True
        # The last page names the hotkey picked on the first.
        self._next_steps_label.setText(_next_steps(self.hotkey_edit.combo()))
        InfoButton.fit_text(self._next_steps_label)
        if self.currentPage() is not self._audio_page:
            self.mic_test.cancel()

    def _load_devices(self, scan=None) -> None:
        # Refresh keeps the microphone picked here, as Settings → Audio does:
        # refilled from the config, Finish would store "System default".
        pick = device_picks.stored(self.cfg, SOURCE_MIC)
        if self.input_combo.count():
            shown = microphone_in_combo(self.input_combo)
            pick = shown if scan is None else device_picks.follow(shown, scan, SOURCE_MIC)
        labels, _current = input_device_choices(pick.index)
        fill_microphone_combo(self.input_combo, pick, labels)

    def _rescan_devices(self) -> None:
        """Re-scan on the Refresh button and confirm on it that it happened.

        Plugging a headset in is the reason to press this on the very first
        launch, and the list usually comes back identical — with no
        confirmation the button reads as doing nothing at all. Counted by the
        "<index>: <name>" shape rather than by row count: the list also carries
        "System default" and, when enumeration failed, an inline error entry,
        and neither is a microphone that was found.
        """
        # PortAudio enumerates on the Qt main thread and can stall for hundreds
        # of ms — the same wait cursor as the settings window's Refresh.
        with busy_cursor():
            scan = device_picks.rescan(self.cfg)
            if scan is not None:
                self._load_devices(scan)
        if scan is None:  # a take or a test is running (device_scan.rescan)
            flash_button(self._devices_refresh_button, "Audio in use", "Refresh")
            return
        found = sum(
            1
            for row in range(self.input_combo.count())
            if input_device_from_label(self.input_combo.itemText(row)) is not None
            and self.input_combo.itemData(row) is None  # picked, and not found
        )
        flash_button(
            self._devices_refresh_button,
            f"{found} found ✓" if found else "None found",
            "Refresh",
        )

    def devices_rescanned(self, scan) -> None:
        """Refill the list after a `device_scan.Scan` of App's; the microphone
        picked here stays the one picked."""
        self._load_devices(scan)

    # -------------------------------------------------------------- accept

    def _apply(self) -> None:
        """Write the chosen values into the config dict. Separate from accept()
        so the headless self-test can exercise the mapping without triggering
        page validation (Hotkeys.validate imports pynput — absent on the light
        CI runner)."""
        cfg = self.cfg.data
        cfg["hotkey"] = self.hotkey_edit.combo().strip()
        # The recommendation's keys or the manual fields; the language after
        # them, because it is the speech page's alone, whatever they hold.
        cfg.update(self.engine_page.values())
        cfg["language"] = self._selected_language()
        device_picks.store(self.cfg, SOURCE_MIC, microphone_in_combo(self.input_combo))
        cfg["autostart"] = self.chk_autostart.isChecked()
        cfg["start_in_tray"] = self.chk_start_in_tray.isChecked()
        log.info(
            "onboarding completed (%s engine: backend %s, model %s, parakeet model %s)",
            "recommended" if self.engine_page.is_recommended() else "manual",
            cfg["backend"],
            cfg["model"],
            cfg["parakeet_model"],
        )

    def accept(self) -> None:
        self._apply()
        super().accept()

    def reject(self) -> None:
        """Cancel / Esc / the close button. Once the user has gone past the
        first page or changed the hotkey on it, a stray Esc used to drop every
        choice made so far without a word — Finish is the only way they are
        kept — so ask first. Untouched, the wizard still closes at once."""
        changed_hotkey = self.hotkey_edit.combo().strip() != str(self.cfg["hotkey"]).strip()
        ask = not self._force_close and (self._past_start or changed_hotkey)
        if ask and not self._confirm_leave():
            return
        super().reject()

    def force_close(self) -> None:
        """Close without asking and without keeping any choice — for App._quit,
        like `SettingsWindow.force_close`. A question or the key picker open on
        top is dismissed first: it runs an event loop of its own inside the
        wizard's, which would otherwise wait for an answer."""
        self._force_close = True
        for dialog in self.findChildren(QDialog):
            dialog.reject()
        self.reject()

    def _confirm_leave(self) -> bool:
        """Ask whether to leave the setup; "Keep setting up" is the default
        and what Esc on the question picks, so a double Esc never leaves."""
        box = QMessageBox(self)
        box.setWindowTitle(APP_NAME)
        box.setIcon(QMessageBox.Icon.Question)
        box.setText("Leave the setup?")
        box.setInformativeText("Your choices here are not saved. Settings can change them later.")
        leave = box.addButton("Leave setup", QMessageBox.ButtonRole.DestructiveRole)
        stay = box.addButton("Keep setting up", QMessageBox.ButtonRole.RejectRole)
        box.setDefaultButton(stay)
        box.setEscapeButton(stay)
        box.exec()
        return box.clickedButton() is leave

    def done(self, result: int) -> None:
        # Every way the wizard closes — Finish, Cancel, Esc, the close button:
        # a level test still recording must let go of the microphone and
        # hand the hotkey back.
        self.mic_test.cancel()
        super().done(result)
