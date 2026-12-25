"""One app to mute while recording — a row of the Integrations page.

Split out of `settings_ui`; `SettingsWindow` stacks one per configured app and
owns their removal and the validation at Save.
"""

from __future__ import annotations

import logging

from PySide6.QtCore import QPointF, QRectF, QSize, Qt
from PySide6.QtGui import QColor, QKeyEvent, QPainter, QPen
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QFormLayout,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QSizePolicy,
    QStyle,
    QStyleOptionButton,
    QStylePainter,
    QVBoxLayout,
    QWidget,
)

from . import theme
from .choices import mute_preset_note
from .collapsible import Expandable, paint_chevron
from .hotkey_edit import HotkeyEdit
from .hotkeys import Hotkeys
from .keymap import readable_keys
from .qtutil import (
    elastic_combo,
    guard_wheel,
    keep_return_in_field,
    quiet_button,
    set_status_feedback,
)

# The settings window's logger, as before the split — the log file prints
# logger names.
log = logging.getLogger("listen_to_me.settings_ui")


# What a cut-off text on the line keeps at least, in average characters.
_MIN_CHARS = 12


def _least_width(widget: QWidget) -> QSize:
    """The page does not scroll sideways, so no text on the line may insist on
    its full width."""
    hint = widget.sizeHint()
    return QSize(
        min(hint.width(), _MIN_CHARS * widget.fontMetrics().averageCharWidth()), hint.height()
    )


class _AppCheck(QCheckBox):
    """The check box that carries an app's name.

    Painted here for two things the style cannot do: a long name is cut to the
    room there is instead of widening the page, and `idle` — ticked, but the
    page's master switch is off — looks secondary without looking disabled: a
    muted tick in the outline of an empty box, both as visible as a control
    that works has to be."""

    # In the style's own 16 px box, see theme._MARK_PATHS.
    _TICK = ((3.8, 8.4), (6.8, 11.4), (12.2, 5.2))

    def __init__(self, parent: QWidget):
        super().__init__(parent)
        self._app = ""
        self._idle = False
        # Its own policy (Minimum) would insist on the whole name.
        self.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Fixed)

    def set_app(self, name: str) -> None:
        self._app = name
        self.setText(name.replace("&", "&&"))  # a name is no mnemonic

    def set_idle(self, on: bool) -> None:
        self._idle = on
        self.update()

    def minimumSizeHint(self) -> QSize:  # noqa: N802 (Qt naming)
        return _least_width(self)

    def shown_name(self) -> str:
        """The name as painted, cut to the room it has."""
        option = QStyleOptionButton()
        self.initStyleOption(option)
        room = self.style().subElementRect(
            QStyle.SubElement.SE_CheckBoxContents, option, self
        ).width()
        # + 1: the size hint is rounded down to whole pixels.
        return self.fontMetrics().elidedText(self._app, Qt.TextElideMode.ElideRight, room + 1)

    def paintEvent(self, _event) -> None:  # noqa: N802 (Qt naming)
        painter = QStylePainter(self)
        option = QStyleOptionButton()
        self.initStyleOption(option)
        rect = self.style().subElementRect(QStyle.SubElement.SE_CheckBoxContents, option, self)
        option.text = ""
        idle = self._idle and self.isChecked()
        if idle and not option.state & QStyle.StateFlag.State_MouseOver:
            option.state &= ~QStyle.StateFlag.State_On
            option.state |= QStyle.StateFlag.State_Off
            painter.drawControl(QStyle.ControlElement.CE_CheckBox, option)
            self._paint_tick(painter, option)
        else:
            painter.drawControl(QStyle.ControlElement.CE_CheckBox, option)
        painter.setPen(QColor(theme.tokens()["muted" if self._idle else "text"]))
        align = Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter
        painter.drawText(rect, align | Qt.TextFlag.TextDontClip, self.shown_name())

    def _paint_tick(self, painter: QPainter, option: QStyleOptionButton) -> None:
        box = self.style().subElementRect(QStyle.SubElement.SE_CheckBoxIndicator, option, self)
        corner = QRectF(box).center() - QPointF(8, 8)
        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(QPen(QColor(theme.tokens()["muted"]), 2.0, Qt.PenStyle.SolidLine,
                            Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
        painter.drawPolyline([corner + QPointF(*point) for point in self._TICK])
        painter.restore()


class _Summary(QLabel):
    """One line of plain text, cut to the room there is: a hand-edited
    config.json can hold a keybind of any length."""

    def __init__(self, parent: QWidget):
        super().__init__(parent)
        self.setProperty("role", "hint")
        self.setTextFormat(Qt.TextFormat.PlainText)

    def minimumSizeHint(self) -> QSize:  # noqa: N802 (Qt naming)
        return _least_width(self)

    def paintEvent(self, _event) -> None:  # noqa: N802 (Qt naming)
        painter = QStylePainter(self)
        painter.setPen(self.palette().color(self.foregroundRole()))
        shown = self.fontMetrics().elidedText(
            self.text(), Qt.TextElideMode.ElideRight, self.width() + 1
        )
        align = Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter
        painter.drawText(self.rect(), align | Qt.TextFlag.TextDontClip, shown)


class _EditButton(QPushButton):
    """"Edit" with a chevron; "Done" on the same spot, at the same width, while
    the details are open."""

    _LABELS = ("Edit", "Done")
    _CHEVRON_ROOM = 14

    def __init__(self, parent: QWidget):
        super().__init__(self._LABELS[0], parent)
        self._open = False
        self.setProperty("quiet", True)  # like qtutil.quiet_button
        self.setAutoDefault(False)

    def show_open(self, on: bool) -> None:
        self._open = on
        self.setText(self._LABELS[on])
        self.setToolTip(
            "Close the details."
            if on else "Change this app's name, mode and mute keybind."
        )
        self.update()

    def sizeHint(self) -> QSize:  # noqa: N802 (Qt naming)
        # Measured the way QPushButton does, or the widths differ by a pixel.
        def width(label: str) -> int:
            return self.fontMetrics().size(Qt.TextFlag.TextShowMnemonic, label).width()

        hint = super().sizeHint()
        spare = max(map(width, self._LABELS)) - width(self.text())
        return QSize(hint.width() + spare + self._CHEVRON_ROOM, hint.height())

    def keyPressEvent(self, event: QKeyEvent) -> None:  # noqa: N802 (Qt naming)
        # Enter would otherwise press the dialog's default button, Save.
        if event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            event.accept()
            if not event.isAutoRepeat():
                self.click()
            return
        super().keyPressEvent(event)

    def paintEvent(self, _event) -> None:  # noqa: N802 (Qt naming)
        painter = QStylePainter(self)
        option = QStyleOptionButton()
        self.initStyleOption(option)
        painter.drawControl(QStyle.ControlElement.CE_PushButtonBevel, option)
        at = QPointF(self.width() - self._CHEVRON_ROOM - 0.5, self.height() / 2)
        option.rect.adjust(0, 0, -self._CHEVRON_ROOM, 0)
        painter.drawControl(QStyle.ControlElement.CE_PushButtonLabel, option)
        color = QColor(theme.tokens()["muted"])
        paint_chevron(painter, at, color, opened=self._open, size=3.5, width=1.5)


class MuteTargetRow(QFrame, Expandable):
    """One configurable app to mute while recording (Integrations page).

    One line: a check box with the app's name, what it is sent, Edit, Remove.
    Name, mode and keybind open below it (`content`). ``values()`` returns the
    config dict; removal is delegated to the owning page via ``on_remove``.
    """

    def __init__(self, data: dict, capture_hotkey, on_remove):
        super().__init__()
        self.setProperty("card", "row")
        self._capture_hotkey = capture_hotkey
        self._on_remove = on_remove
        self._active = True

        outer = QVBoxLayout(self)
        outer.setContentsMargins(12, 3, 6, 3)
        outer.setSpacing(0)

        # Created in Tab order: the line first, then the details below it.
        header = QHBoxLayout()
        header.setSpacing(4)
        self.chk_enabled = _AppCheck(self)
        self.chk_enabled.setChecked(bool(data.get("enabled")))
        self.chk_enabled.setToolTip("Send this app its mute keybind while recording.")
        # What the app is sent, or what is missing. Beside the name as a column
        # of its own: the same shares in every row, whatever the name's length.
        self.summary_label = _Summary(self)
        left = Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter
        header.addWidget(self.chk_enabled, 2, left)
        header.addWidget(self.summary_label, 3, left)
        self.edit_button = _EditButton(self)
        self.edit_button.clicked.connect(lambda: self.set_expanded(not self.is_expanded()))
        header.addWidget(self.edit_button)
        # "…" because it asks first whenever the row holds anything to lose —
        # see SettingsWindow._remove_target_row. The keybind in particular is
        # usually looked up in the other app's own settings, so re-adding a
        # row removed by a mis-click is not free.
        self.remove_button = quiet_button("Remove…")
        self.remove_button.setProperty("destructive", True)
        self.remove_button.setToolTip("Delete this app from the list.")
        self.remove_button.setAutoDefault(False)
        self.remove_button.clicked.connect(lambda: self._on_remove(self))
        header.addWidget(self.remove_button)
        outer.addLayout(header)

        self.content = QWidget(self)
        details = QVBoxLayout(self.content)
        details.setContentsMargins(0, 8, 6, 8)
        details.setSpacing(6)
        form = QFormLayout()
        form.setLabelAlignment(Qt.AlignmentFlag.AlignRight)
        form.setHorizontalSpacing(12)
        form.setVerticalSpacing(6)

        self.name_edit = QLineEdit(str(data.get("name", "")))
        self.name_edit.setPlaceholderText("App name (e.g. Discord)")
        self.name_edit.setToolTip("A label for this app — shown here only.")
        self.name_edit.setAccessibleName("App name")
        form.addRow("Name:", self.name_edit)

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
        details.addLayout(form)

        # The third hotkey field in this window; it carries its reason inline
        # while it is being typed, like both recording hotkeys (the wizard's
        # rule), instead of leaving it to the modal at Save.
        #
        # Shown under exactly the condition `_validate` refuses on: the row is
        # enabled and its keybind is non-empty but unparseable. An EMPTY field
        # is "not configured yet", never an error — "Other app…" adds an
        # enabled row with no keybind on purpose, and a red line on a row the
        # user has just created is a complaint about their next keystroke; the
        # line above names it as a warning. A disabled row may stay
        # half-configured, so it says nothing either.
        # The clash with the two recording hotkeys stays at Save: it is a
        # property of values this row does not own.
        #
        # Added AFTER the form is installed on `content`: `setRowVisible(True)`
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
        self.hotkey_edit.textChanged.connect(self._refresh_state)
        self.mode_combo.currentIndexChanged.connect(self._refresh_state)
        # Ticking the app is the moment a keybind nobody validated starts to
        # matter, so it re-asks then too.
        self.chk_enabled.toggled.connect(self._refresh_state)

        # The Integrations page stacks one of these rows per configured app, so
        # "Edit", "Mode", "Mute keybind", "Change…" and "Remove" are each
        # announced identically once per app with nothing to tell them apart —
        # and Remove is the destructive one. The app's name is the only thing
        # that distinguishes the rows, so the accessible names follow it; it is
        # editable, hence the refresh on every change. Same reasoning as the
        # per-row names on the History page and the Home page's cards.
        self.name_edit.textChanged.connect(self._sync_accessible_names)

        # What the key combination alone can't tell you: most of these apps
        # only listen for their mute keybind while they have focus, which would
        # make this target a silent no-op. Looked up by name live, so typing or
        # renaming an app updates or hides the hint immediately.
        self._preset_note = QLabel("")
        self._preset_note.setProperty("role", "hint")  # muted styling, see theme.py
        self._preset_note.setWordWrap(True)
        details.addWidget(self._preset_note)
        self.name_edit.textChanged.connect(self._sync_preset_note)
        self._sync_preset_note()
        for edit in (self.name_edit, self.hotkey_edit):
            keep_return_in_field(edit, self._finish)
        outer.addWidget(self.content)
        self.content.hide()
        self.edit_button.show_open(False)
        self._sync_accessible_names()
        self._refresh_state()

    def is_expanded(self) -> bool:
        return not self.content.isHidden()

    def set_expanded(self, on: bool) -> None:
        on = bool(on)
        if on == self.is_expanded():
            return
        if not on:
            # Before hiding: Qt would pass the focus on to whatever comes next.
            focus = self.window().focusWidget()
            if focus is not None and self.content.isAncestorOf(focus):
                self.edit_button.setFocus(Qt.FocusReason.OtherFocusReason)
        self.content.setVisible(on)
        self.edit_button.show_open(on)
        self._sync_accessible_names()

    def tab_stops(self) -> list[QWidget]:
        """The row's controls in Tab order: the line, then the details."""
        return [
            self.chk_enabled, self.edit_button, self.remove_button,
            self.name_edit, self.mode_combo, self.hotkey_edit, self.change_button,
        ]

    def first_empty_field(self) -> QWidget | None:
        """The first field this app still needs, None once it is complete."""
        if not self.name_edit.text().strip():
            return self.name_edit
        return None if self.hotkey_edit.combo().strip() else self.hotkey_edit

    def _finish(self) -> None:
        """Enter in a field: on to what is still missing, else Done. Not Save,
        which would close the window over a half-entered app."""
        self.hotkey_edit.editingFinished.emit()  # Enter ends here: the key names
        missing = self.first_empty_field()
        if missing is not None:
            missing.setFocus(Qt.FocusReason.OtherFocusReason)
        elif self._hotkey_error.text():
            self.hotkey_edit.setFocus(Qt.FocusReason.OtherFocusReason)
        else:
            self.set_expanded(False)

    def set_active(self, on: bool) -> None:
        """Follow the page's master switch: while it is off nothing is sent to
        any app, so the line looks secondary. It stays editable."""
        self._active = bool(on)
        self._refresh_state()

    def _sync_preset_note(self, *_args) -> None:
        note = mute_preset_note(self.name_edit.text())
        self._preset_note.setText(note)
        self._preset_note.setVisible(bool(note))
        self._sync_keybind_description()

    def _sync_keybind_description(self) -> None:
        """What a screen reader says on the keybind field: why it is refused,
        else the app's note below it — that Teams, say, reacts only while its
        own window has focus is what decides whether the keybind does anything.
        The tooltip stays part of it: Qt reads it only without a description."""
        reason, note = self._hotkey_error.text(), self._preset_note.text()
        self.hotkey_edit.setAccessibleDescription(
            reason or (f"{note} {self.hotkey_edit.toolTip()}" if note else "")
        )

    def _sync_accessible_names(self, *_args) -> None:
        """Name this row and its repeated controls after the app they act on.

        Falls back to a neutral wording while the name field is still empty
        (a freshly added row) rather than announcing nothing at all.
        """
        name = self.name_edit.text().strip() or "this app"
        self.chk_enabled.set_app(self.name_edit.text().strip() or "Unnamed app")
        self.setAccessibleName(f"Mute target: {name}")
        self.chk_enabled.setAccessibleName(f"Mute {name} while recording")
        opened = self.is_expanded()
        self.edit_button.setAccessibleName(f"{'Done editing' if opened else 'Edit'} {name}")
        self.edit_button.setAccessibleDescription("Expanded" if opened else "Collapsed")
        self.mode_combo.setAccessibleName(f"Mute mode for {name}")
        self.hotkey_edit.setAccessibleName(f"Mute keybind for {name}")
        self.change_button.setAccessibleName(f"Change the mute keybind for {name}")
        self.remove_button.setAccessibleName(f"Remove {name} from the list")

    def _refresh_state(self, *_args) -> None:
        """Bring the line's summary and the inline reason under the keybind in
        step with the fields.

        The modal in `SettingsWindow._validate` stays: a label is never
        announced to a screen reader whose focus is on the Save button that
        refused — which is also why the reason rides on the field itself, the
        same contract the two recording hotkeys follow.
        """
        keys = self.hotkey_edit.combo().strip()
        enabled = self.chk_enabled.isChecked()
        reason = ""
        if keys and enabled:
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
        self._sync_keybind_description()
        self._form.setRowVisible(self._hotkey_error, bool(reason))

        if reason:
            summary = "Invalid keybind"
        elif keys:
            toggle = self.mode_combo.currentData() == "toggle"
            summary = f"{readable_keys(keys)} · {'toggle' if toggle else 'push-to-mute'}"
        else:
            summary = "No keybind yet"
        set_status_feedback(
            self.summary_label, summary, error=bool(reason), warning=enabled and not keys
        )
        # The summary is a label next to the check box, which is what has the
        # focus when a screen reader gets to this app.
        idle = enabled and not self._active
        self.chk_enabled.setAccessibleDescription(
            f"{summary}. No effect while muting is switched off." if idle else summary
        )
        self.chk_enabled.set_idle(not self._active)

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
