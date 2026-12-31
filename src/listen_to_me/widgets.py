"""Reusable Qt widgets: hotkey capture dialog and keyboard-accessible info buttons.

The Qt-key → pynput-token mapping lives in keymap.py (QtCore only, so it stays
testable headless). Tooltips are native via QWidget.setToolTip elsewhere.
"""

from __future__ import annotations

import logging

from PySide6.QtCore import QEvent, QPoint, QSize, Qt
from PySide6.QtGui import QKeyEvent
from PySide6.QtWidgets import (
    QDialog,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QToolButton,
    QToolTip,
    QVBoxLayout,
    QWidget,
)

from . import glyphs, theme
from .hotkeys import Hotkeys
from .injector import held_keys
from .keymap import MOD_ORDER, MODIFIER_KEY_TOKENS, allowed_standalone, key_token, pretty_keys

log = logging.getLogger(__name__)

_OK_ENABLED_TOOLTIP = "Apply the captured modifier-only combination (or press Enter)."
_OK_DISABLED_TOOLTIP = (
    "Hold at least two modifiers (e.g. Ctrl + Alt) to confirm with OK, "
    "or press a modifier plus a key / F-key to apply immediately."
)
_CANCEL_TOOLTIP = "Close without changing the hotkey (Esc)."

# The hotkey dialog's one line of instruction, by moment. While modifiers are
# held, Enter is one more key of the combination.
_HOW_TO_START = "Hold Ctrl, Alt, Shift or Win and press a key. Esc cancels."
_HOW_TO_GO_ON = "Press a key, or let go and press Enter to use just these."
_HOW_TO_CONFIRM = "Press Enter or click OK to use just these. Esc cancels."
_WAITING = "Press the keys…"
_UNSUPPORTED = "Unsupported key — try another"
_NEEDS_MODIFIER = "Add a modifier — Ctrl / Alt / Shift / Win — or use an F-key"
_NEEDS_TWO = "Hold at least two modifiers — e.g. Ctrl + Alt"
ALT_GR = "AltGr, the right Alt key, sets off no hotkey — use the left Alt"
_VK_RMENU = 0xA5  # winuser.h: the right Alt key, whatever the layout calls it


def _alt_gr_down(key: int) -> bool:
    """Whether `key`, a modifier just pressed, is AltGr. pynput has a name of its
    own for it, so a hotkey picked with it as Alt never fired. Windows sends a
    Ctrl along, and Qt may call it a plain Alt there: the keyboard is asked."""
    if key == int(Qt.Key.Key_AltGr):
        return True
    return key == int(Qt.Key.Key_Alt) and bool(held_keys({_VK_RMENU}))


class InfoButton(QToolButton):
    """Compact keyboard-accessible `(i)` button that shows a tooltip on click,
    Space, Enter or hover."""

    # Whole button, focus ring included, and the only place that says so: the
    # height of a check box row, so the button makes no row taller.
    SIZE = 24

    def __init__(
        self,
        tooltip: str,
        *,
        accessible_name: str = "More information",
        parent: QWidget | None = None,
    ):
        super().__init__(parent)
        self.setProperty("role", "info")
        self.setFixedSize(self.SIZE, self.SIZE)
        self.setIconSize(QSize(16, 16))
        self.setAutoRaise(True)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setToolTip(tooltip)
        self.setAccessibleName(accessible_name)
        self.setAccessibleDescription(tooltip)
        self.clicked.connect(self._show_tooltip)
        self.recolor()

    def recolor(self) -> None:
        """Refresh the `(i)` icon colour for the active light/dark theme."""
        self.setIcon(glyphs.glyph_icon("info", theme.tokens()["muted"], size=16))

    def follow_text(self, row: QHBoxLayout, label: QLabel) -> None:
        """Add the wrapping `label` and this button behind it to `row`: on one
        line while the text fits, else wrapped at the full width, with the
        button level with the first line.

        A wrapping QLabel's size hint aims at a fixed aspect ratio, so a layout
        that honours it wraps the text at about half the card. The label takes
        all the width there is instead, capped at the length of its text so
        that the button stays right behind it (`fit_text` after a new text)."""
        self.fit_text(label)
        label.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop)
        label.setContentsMargins(0, max(0, (self.SIZE - label.fontMetrics().height()) // 2), 0, 0)
        row.addWidget(label, 1)
        row.addWidget(self, 0, Qt.AlignmentFlag.AlignTop)
        row.addStretch(0)

    @staticmethod
    def fit_text(label: QLabel) -> None:
        """Let `label` be as wide as its text on one line, and no wider."""
        label.setWordWrap(False)
        natural = label.sizeHint().width()
        label.setWordWrap(True)
        label.setMaximumWidth(max(natural, label.minimumWidth()))

    def _show_tooltip(self) -> None:
        text = self.toolTip()
        if text:
            QToolTip.showText(self.mapToGlobal(QPoint(self.width(), 0)), text, self)

    def keyPressEvent(self, event: QKeyEvent) -> None:  # noqa: N802 (Qt naming)
        if event.key() in (
            Qt.Key.Key_Return,
            Qt.Key.Key_Enter,
            Qt.Key.Key_Space,
        ):
            self._show_tooltip()
            event.accept()
            return
        super().keyPressEvent(event)


def make_label_with_info(
    text: str,
    tooltip: str,
    *,
    buddy: QWidget | None = None,
    parent: QWidget | None = None,
) -> QWidget:
    """Return a tight horizontal widget with `QLabel(text)` and an `InfoButton`."""
    container = QWidget(parent)
    row = QHBoxLayout(container)
    row.setContentsMargins(0, 0, 0, 0)
    row.setSpacing(4)
    label = QLabel(text, container)
    if buddy is not None:
        label.setBuddy(buddy)
        if not buddy.accessibleName():
            buddy.setAccessibleName(text.rstrip(":").strip())
    row.addWidget(label)
    row.addWidget(
        InfoButton(
            tooltip,
            accessible_name=f"About {text.rstrip(':')}",
            parent=container,
        ),
        0,
        Qt.AlignmentFlag.AlignVCenter,
    )
    return container


def with_beta_badge(
    widget: QWidget, info_tooltip: str | None = None, *, info_name: str = "More information"
) -> QWidget:
    """Place a subtle BETA pill (and optional InfoButton) beside `widget`.

    Pass `info_name` with the tooltip, as "About <topic>" like every other
    InfoButton: the default name tells a screen reader nothing about which
    option the button explains."""
    row = QWidget()
    hl = QHBoxLayout(row)
    hl.setContentsMargins(0, 0, 0, 0)
    hl.setSpacing(6)
    centre = Qt.AlignmentFlag.AlignVCenter
    hl.addWidget(widget, 0, centre)
    badge = QLabel("BETA")
    badge.setProperty("role", "beta")
    badge.setToolTip("Experimental feature — behavior may change in future releases.")
    hl.addWidget(badge, 0, centre)
    if info_tooltip:
        hl.addWidget(InfoButton(info_tooltip, accessible_name=info_name, parent=row), 0, centre)
    hl.addStretch(1)
    return row


def _not_valid(combo: str) -> str:
    # Key caps, like the line it replaces — not the pynput token.
    return f"{' + '.join(pretty_keys(combo))} is not a valid combination"


class HotkeyCaptureDialog(QDialog):
    """Modal dialog: press the desired combination. A combo ending in a normal
    key is captured on that key press; a modifier-only combo (e.g. Ctrl+Alt) is
    confirmed with the OK button, or with Enter once the modifiers are released.
    Returns a pynput combo string or None."""

    # How a key that types or edits is refused when it is pressed alone.
    _needs_modifier = _NEEDS_MODIFIER

    def __init__(self, parent=None):
        super().__init__(parent)
        self.result_combo: str | None = None
        # Currently physically-held modifier tokens.
        self._held: list[str] = []
        # Snapshot of the held modifiers, kept even after release so a
        # modifier-only combo can be confirmed with OK.
        self._captured: list[str] = []
        # AltGr is down: whatever is pressed with it is refused, too.
        self._alt_gr = False

        self.setWindowTitle("Set hotkey")
        self.setModal(True)
        self.setMinimumWidth(420)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 20, 24, 18)
        layout.setSpacing(10)

        self._instruction = QLabel(_HOW_TO_START)
        self._instruction.setAlignment(Qt.AlignmentFlag.AlignCenter)
        layout.addWidget(self._instruction)

        self._display = QLabel()
        self._display.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._display.setWordWrap(True)
        self._display.setStyleSheet("font-size: 15pt; padding: 8px;")
        layout.addWidget(self._display)

        buttons = QHBoxLayout()
        buttons.addStretch(1)
        self._cancel_button = QPushButton("Cancel")
        self._cancel_button.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self._cancel_button.setToolTip(_CANCEL_TOOLTIP)
        self._cancel_button.clicked.connect(self.reject)
        self._ok_button = QPushButton("OK")
        self._ok_button.setProperty("accent", True)
        self._ok_button.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self._ok_button.clicked.connect(self._confirm)
        self._sync_ok_button(False)
        buttons.addWidget(self._cancel_button)
        buttons.addWidget(self._ok_button)
        layout.addLayout(buttons)
        self._reserve_space()
        self._show_text(_WAITING, "hint")
        self._display.setAccessibleDescription("Waiting for a key combination")

    @classmethod
    def ask(cls, parent=None) -> str | None:
        dialog = cls(parent)
        dialog.exec()
        return dialog.result_combo

    def _reserve_space(self) -> None:
        """Give both lines the room their longest text takes: the dialog must
        not change its size under the user's hands."""
        self._instruction.ensurePolished()
        metrics = self._instruction.fontMetrics()
        margins = self.layout().contentsMargins()
        width = max(
            self.minimumWidth() - margins.left() - margins.right(),
            *map(metrics.horizontalAdvance, (_HOW_TO_START, _HOW_TO_GO_ON, _HOW_TO_CONFIRM)),
        )
        heights = []
        longest = _not_valid("+".join(MOD_ORDER))
        for text in (_UNSUPPORTED, _NEEDS_MODIFIER, _NEEDS_TWO, ALT_GR, longest):
            self._show_text(text, "error")
            self._display.ensurePolished()
            heights.append(self._display.heightForWidth(width))
        self._display.setFixedSize(width, max(heights))

    # ------------------------------------------------------------ events

    def event(self, e: QEvent) -> bool:
        # Intercept every key event (including Tab and app shortcuts) so any
        # combination can be captured instead of triggering focus moves.
        t = e.type()
        if t == QEvent.Type.KeyPress:
            self._on_press(e)
            return True
        if t == QEvent.Type.KeyRelease:
            self._on_release(e)
            return True
        if t == QEvent.Type.ShortcutOverride:
            e.accept()
            return True
        return super().event(e)

    def _on_press(self, e: QKeyEvent) -> None:
        if e.isAutoRepeat():
            return
        key = int(e.key())
        if key == int(Qt.Key.Key_Escape):
            self.reject()
            return
        if self._alt_gr or _alt_gr_down(key):
            self._alt_gr = True
            self._held.clear()
            self._refuse(ALT_GR)
            return
        if key in MODIFIER_KEY_TOKENS:
            token = MODIFIER_KEY_TOKENS[key]
            if token not in self._held:
                self._held.append(token)
            # Snapshot so a modifier-only combo survives the key release.
            self._captured = list(self._held)
            self._update_display()
            return
        if (
            key in (int(Qt.Key.Key_Return), int(Qt.Key.Key_Enter))
            and not self._held
            and len(self._captured) >= 2
        ):
            # The keyboard's way to OK: both buttons are NoFocus (every key is
            # captured), so a modifier-only combo was mouse-only. Enter with a
            # modifier still held stays a capture ("Ctrl+Alt+Enter"), and a bare
            # Enter was always refused, so no combination is lost to this.
            self._confirm()
            return
        token = key_token(key, e.text())
        if token is None:
            self._refuse(_UNSUPPORTED)
            return
        mods = [m for m in MOD_ORDER if m in self._held]
        if not mods and not allowed_standalone(token):
            # A modifier-less printable/editing key would fire on ordinary typing.
            self._refuse(self._needs_modifier)
            return
        self._take("+".join(mods + [token]))

    def _take(self, combo: str) -> None:
        if not Hotkeys.validate(combo):
            self._refuse(_not_valid(combo))
            return
        self.result_combo = combo
        self.accept()

    def _on_release(self, e: QKeyEvent) -> None:
        if e.isAutoRepeat():
            return
        token = MODIFIER_KEY_TOKENS.get(int(e.key()))
        if token == "<alt>":
            self._alt_gr = False
        if token and token in self._held:
            self._held.remove(token)
            if not self._held and len(self._captured) < 2:
                self._captured = []  # one modifier alone is nothing to confirm
            self._update_display()

    def _refuse(self, text: str) -> None:
        """Refuse the key just pressed. The message takes the place of the
        modifiers let go before, so Enter and OK must not take those either."""
        if not self._held:
            self._captured = []
            self._update_display()
        self._set_display(text, refusal=True)

    def _confirm(self) -> None:
        """Apply a modifier-only combo (e.g. Ctrl+Alt) selected via the OK button
        or Enter."""
        mods = [m for m in MOD_ORDER if m in self._captured]
        if len(mods) < 2:
            # A single modifier alone would fire on every ordinary keypress.
            self._set_display(_NEEDS_TWO, refusal=True)
            return
        combo = "+".join(mods)
        if not Hotkeys.validate(combo):
            self._set_display(_not_valid(combo), refusal=True)
            return
        self.result_combo = combo
        self.accept()

    def _set_display(self, text: str, *, refusal: bool = False) -> None:
        """Show `text` in the big display line, styled as an error when it is a
        refusal. A refusal replaces the combination in the same display line, and
        "Unsupported key — try another" set like a captured "Ctrl + Alt + …"
        reads as a result; `QLabel[role="error"]` (theme.py) exists precisely
        so an inline failure cannot be mistaken for the text beside it."""
        self._show_text(text, "error" if refusal else "hint" if text == _WAITING else "")
        # Voiced on both the dialog and the display label: every key is
        # captured, so no control here takes focus, and a screen reader user
        # hears what was captured or why it was refused.
        self.setAccessibleDescription(text)
        self._display.setAccessibleDescription(text)

    def _show_text(self, text: str, role: str) -> None:
        self._display.setText(text)
        if self._display.property("role") != role:
            self._display.setProperty("role", role)
            # A dynamic property only restyles once the style re-polishes.
            self._display.style().unpolish(self._display)
            self._display.style().polish(self._display)

    def _sync_ok_button(self, enabled: bool) -> None:
        self._ok_button.setEnabled(enabled)
        self._ok_button.setToolTip(_OK_ENABLED_TOOLTIP if enabled else _OK_DISABLED_TOOLTIP)

    def _update_display(self) -> None:
        mods = [m for m in MOD_ORDER if m in self._captured]
        # keymap.pretty_keys is the one key-cap renderer — the Home page, tray
        # and floating icon all go through it. Spelling the caps by hand here
        # made this the only surface showing the Windows key as "Cmd" while
        # every other one says "Win".
        pretty = " + ".join(pretty_keys("+".join(mods)))
        if pretty and self._held:
            pretty += " + …"  # still open for a key
        self._set_display(pretty or _WAITING)
        # OK takes a modifier-only combo (>= 2 modifiers).
        confirmable = len(mods) >= 2
        self._sync_ok_button(confirmable)
        going_on = _HOW_TO_GO_ON if self._held else _HOW_TO_CONFIRM
        self._instruction.setText(going_on if confirmable else _HOW_TO_START)
