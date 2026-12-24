"""One app to mute while recording — a row of the Integrations page.

Split out of `settings_ui`; `SettingsWindow` stacks one per configured app and
owns their removal and the validation at Save.
"""

from __future__ import annotations

import logging

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QFormLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from .choices import mute_preset_note
from .hotkey_edit import HotkeyEdit
from .hotkeys import Hotkeys
from .qtutil import elastic_combo, guard_wheel

# The settings window's logger, as before the split — the log file prints
# logger names.
log = logging.getLogger("listen_to_me.settings_ui")


class MuteTargetRow(QGroupBox):
    """One configurable app to mute while recording (Integrations page).

    Holds an enabled toggle, a display name, the mute keybind (with the shared
    key picker) and the mode. ``values()`` returns the config dict; removal is
    delegated to the owning page via ``on_remove``.
    """

    def __init__(self, data: dict, capture_hotkey, on_remove):
        super().__init__()
        self.setProperty("compact", True)
        self._capture_hotkey = capture_hotkey
        self._on_remove = on_remove

        outer = QVBoxLayout(self)
        outer.setContentsMargins(10, 8, 10, 10)
        outer.setSpacing(6)

        header = QHBoxLayout()
        header.setSpacing(8)
        self.chk_enabled = QCheckBox("Enabled")
        self.chk_enabled.setChecked(bool(data.get("enabled")))
        self.chk_enabled.setToolTip("Send this app its mute keybind while recording.")
        header.addWidget(self.chk_enabled)
        self.name_edit = QLineEdit(str(data.get("name", "")))
        self.name_edit.setPlaceholderText("App name (e.g. Discord)")
        self.name_edit.setToolTip("A label for this app — shown here only.")
        # No form-row label to borrow a name from (the row is a free layout),
        # so a screen reader would announce a bare "edit" here. Placeholder
        # text is not an accessible name.
        self.name_edit.setAccessibleName("App name")
        header.addWidget(self.name_edit, 1)
        # "…" because it asks first whenever the row holds anything to lose —
        # see SettingsWindow._remove_target_row. The keybind in particular is
        # usually looked up in the other app's own settings, so re-adding a
        # row removed by a mis-click is not free.
        self.remove_button = QPushButton("Remove…")
        self.remove_button.setProperty("destructive", True)
        self.remove_button.setToolTip("Delete this app from the list.")
        self.remove_button.setAutoDefault(False)
        self.remove_button.clicked.connect(lambda: self._on_remove(self))
        header.addWidget(self.remove_button)
        outer.addLayout(header)

        form = QFormLayout()
        form.setLabelAlignment(Qt.AlignmentFlag.AlignRight)
        form.setHorizontalSpacing(12)
        form.setVerticalSpacing(6)

        self.mode_combo = QComboBox()
        self.mode_combo.addItem("Push-to-mute — hold the key while recording", "hold")
        self.mode_combo.addItem("Toggle mute — tap once at start and once at stop", "toggle")
        self.mode_combo.setCurrentIndex(1 if data.get("mode") == "toggle" else 0)
        self.mode_combo.setToolTip(
            "Match this to the kind of keybind the app uses:\n"
            "• Push-to-mute (recommended): the key is held down for the whole "
            "recording — stateless, it can never get stuck muted.\n"
            "• Toggle mute: the key is tapped to mute at start and again to "
            "unmute at stop."
        )
        elastic_combo(self.mode_combo)
        guard_wheel(self.mode_combo)  # rows are created after the window's sweep
        form.addRow("Mode:", self.mode_combo)

        key_row = QWidget()
        kh = QHBoxLayout(key_row)
        kh.setContentsMargins(0, 0, 0, 0)
        self.hotkey_edit = HotkeyEdit(data.get("hotkey", ""))
        self.hotkey_edit.setClearButtonEnabled(True)
        self.hotkey_edit.setPlaceholderText("e.g. Ctrl + Shift + M")
        # The form row's label buddies the containing widget, not this field —
        # it is named per app in _sync_accessible_names, like every other
        # control this row repeats.
        self.hotkey_edit.setToolTip(
            "The exact combination this app has bound to mute / push-to-mute. "
            "Set the SAME combination in the app's own keybind settings. "
            "Type it like “Ctrl + Shift + M”, or click “Change…” and press the keys."
        )
        kh.addWidget(self.hotkey_edit, 1)
        self.change_button = QPushButton("Change…")
        self.change_button.setToolTip("Press the key combination to use — no typing needed.")
        self.change_button.setAutoDefault(False)
        self.change_button.clicked.connect(self._change_hotkey)
        kh.addWidget(self.change_button)
        form.addRow("Mute keybind:", key_row)
        outer.addLayout(form)

        # The third hotkey field in this window, and the only one whose reason
        # surfaced nowhere but the modal at Save. Both recording hotkeys carry
        # an inline reason while they are being typed (the wizard's rule); here
        # a combination that does not parse was kept without a word until Save
        # refused it — by which time the page has usually been left, and the
        # box has to name which of a dozen stacked rows it means.
        #
        # Shown under exactly the condition `_validate` refuses on: the row is
        # enabled and its keybind is non-empty but unparseable. An EMPTY field
        # is "not configured yet", never an error — "Other app…" adds an
        # enabled row with no keybind on purpose, and a red line on a row the
        # user has just created is a complaint about their next keystroke. A
        # disabled row may stay half-configured, so it says nothing either.
        # The clash with the two recording hotkeys stays at Save: it is a
        # property of values this row does not own.
        #
        # Added AFTER the form is installed on this row: `setRowVisible(True)`
        # calls setVisible() on the row's widgets, and a QLabel a layout has
        # not reparented yet is parentless — showing it would open a stray
        # top-level window instead of a line under the field. Every other form
        # in this window comes out of `_card()`, which parents it on creation,
        # so this is the one place the order matters.
        self._hotkey_error = QLabel("")
        self._hotkey_error.setProperty("role", "error")  # danger colour, see theme.py
        self._hotkey_error.setWordWrap(True)
        form.addRow("", self._hotkey_error)
        self._form = form
        self.hotkey_edit.textChanged.connect(self._refresh_hotkey_error)
        # Ticking "Enabled" is the moment a keybind nobody validated starts to
        # matter, so it re-asks then too.
        self.chk_enabled.toggled.connect(self._refresh_hotkey_error)
        self._refresh_hotkey_error()

        # The Integrations page stacks one of these rows per configured app, so
        # "Enabled", "Mode", "Mute keybind", "Change…" and "Remove" are each
        # announced identically once per app with nothing to tell them apart —
        # and Remove is the destructive one. The visible name field is the only
        # thing that distinguishes the rows, so the accessible names follow it;
        # it is editable, hence the refresh on every change. Same reasoning as
        # the per-row names on the History page and the Home page's cards.
        self.name_edit.textChanged.connect(self._sync_accessible_names)
        self._sync_accessible_names()

        # What the key combination alone can't tell you: most of these apps
        # only listen for their mute keybind while they have focus, which would
        # make this target a silent no-op. Looked up by name live, so typing or
        # renaming an app updates or hides the hint immediately.
        self._preset_note = QLabel("")
        self._preset_note.setProperty("role", "hint")  # muted styling, see theme.py
        self._preset_note.setWordWrap(True)
        outer.addWidget(self._preset_note)
        self.name_edit.textChanged.connect(self._sync_preset_note)
        self._sync_preset_note()

    def _sync_preset_note(self, *_args) -> None:
        note = mute_preset_note(self.name_edit.text())
        self._preset_note.setText(note)
        self._preset_note.setVisible(bool(note))

    def _sync_accessible_names(self, *_args) -> None:
        """Name this row and its repeated controls after the app they act on.

        Falls back to a neutral wording while the name field is still empty
        (a freshly added row) rather than announcing nothing at all.
        """
        name = self.name_edit.text().strip() or "this app"
        self.setAccessibleName(f"Mute target: {name}")
        self.chk_enabled.setAccessibleName(f"Mute {name} while recording")
        self.mode_combo.setAccessibleName(f"Mute mode for {name}")
        self.hotkey_edit.setAccessibleName(f"Mute keybind for {name}")
        self.change_button.setAccessibleName(f"Change the mute keybind for {name}")
        self.remove_button.setAccessibleName(f"Remove {name} from the list")

    def _refresh_hotkey_error(self, *_args) -> None:
        """Show or clear the inline reason under this row's mute keybind.

        The modal in `SettingsWindow._validate` stays: a label is never
        announced to a screen reader whose focus is on the Save button that
        refused — which is also why the reason rides on the field itself, the
        same contract the two recording hotkeys follow.
        """
        keys = self.hotkey_edit.combo().strip()
        reason = ""
        if keys and self.chk_enabled.isChecked():
            try:
                valid = Hotkeys.validate(keys)
            except Exception:
                # Parsing needs pynput, which a headless run cannot import.
                # Calling a combination broken because we could not look is
                # worse than staying quiet, and Save checks it again anyway.
                log.debug("could not check the mute keybind %r while editing", keys, exc_info=True)
                valid = True
            if not valid:
                reason = (
                    f"“{self.hotkey_edit.text().strip()}” is not a valid combination — "
                    "click “Change…” and press the keys."
                )
        self._hotkey_error.setText(reason)
        self.hotkey_edit.setAccessibleDescription(reason)
        self._form.setRowVisible(self._hotkey_error, bool(reason))

    def _change_hotkey(self) -> None:
        combo = self._capture_hotkey()
        if combo:
            self.hotkey_edit.set_combo(combo)

    def values(self) -> dict:
        return {
            "name": self.name_edit.text().strip() or "App",
            "enabled": self.chk_enabled.isChecked(),
            "mode": self.mode_combo.currentData() or "hold",
            "hotkey": self.hotkey_edit.combo().strip(),
        }
