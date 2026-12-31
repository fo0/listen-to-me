"""The self-test's check for `cancel_key_row.py`, wired up in `selftest.py`."""

from __future__ import annotations

import tempfile
from pathlib import Path


def cancel_key_row() -> None:
    """Settings → General → "Cancel hotkey": empty is off, a key that cannot
    work says so below the field and at Save, whichever of the hotkeys was
    changed, and the picker takes Esc like any other key and no modifiers
    alone."""
    from PySide6.QtCore import QEvent, Qt
    from PySide6.QtGui import QKeyEvent
    from PySide6.QtWidgets import QApplication

    from . import settings_ui, widgets
    from .cancel_key_row import CancelKeyCaptureDialog
    from .selftest import _ensure_qapp, _fake_pynput, _StubApp

    app = _ensure_qapp()

    class _Box:
        StandardButton = settings_ui.QMessageBox.StandardButton
        shown: list[str] = []

        @classmethod
        def critical(cls, *args):
            cls.shown.append(args[-1])

    def refused(window) -> str:
        """What Save says against the values on screen, "" when it takes them."""
        _Box.shown.clear()
        window._show_page("Home")
        assert window._validate(window._collect()) is not bool(_Box.shown), _Box.shown
        return "".join(_Box.shown)

    def picked(*keys, still_open: str = "") -> str | None:
        """What the picker returns for `keys`, "-" in front of one let go."""
        dialog = CancelKeyCaptureDialog()
        try:
            assert dialog._ok_button.isHidden(), "modifiers alone cannot be confirmed"
            assert "Esc" not in dialog._cancel_button.toolTip()
            for name in keys:
                kind = QEvent.Type.KeyRelease if name[0] == "-" else QEvent.Type.KeyPress
                code = getattr(Qt.Key, f"Key_{name.lstrip('-')}")
                text = name.lower() if len(name) == 1 else ""
                QApplication.sendEvent(
                    dialog, QKeyEvent(kind, code, Qt.KeyboardModifier.NoModifier, text)
                )
                assert "Esc cancels" not in dialog._instruction.text()
            if dialog.result_combo is None:
                assert dialog._display.text() == still_open, (keys, dialog._display.text())
            return dialog.result_combo
        finally:
            dialog.deleteLater()

    real_box, settings_ui.QMessageBox = settings_ui.QMessageBox, _Box
    try:
        with tempfile.TemporaryDirectory() as tmp, _fake_pynput():
            stub = _StubApp(Path(tmp))
            stub.cfg["integrations"]["mute_while_recording"] = True
            stub.cfg["integrations"]["targets"] = [
                {"name": "OBS", "enabled": True, "mode": "hold", "hotkey": "<shift>+<f8>"}
            ]
            window = settings_ui.SettingsWindow(stub)
            row, field = window.cancel_row, window.cancel_hotkey_edit
            try:
                assert field.text() == "" and field.placeholderText() and row.error.isHidden()
                assert window._collect()["cancel_hotkey"] == "" and not refused(window)
                field.set_combo("<esc>")
                assert window._collect()["cancel_hotkey"] == "<esc>" and not refused(window)
                assert row.error.isHidden() and window._is_dirty()

                # Either hotkey can take the key away and give it back.
                for hotkey in (window.hotkey_edit, window.sys_hotkey_edit):
                    before = hotkey.combo()
                    hotkey.set_combo("<ctrl>+<esc>")
                    assert not row.error.isHidden() and "“Esc”" in row.error.text(), hotkey
                    assert field.accessibleDescription() == row.error.text()
                    assert row.error.text() in refused(window)
                    assert window.stack.currentIndex() == window._page_index["General"]
                    assert window.focusWidget() is field
                    hotkey.set_combo(before)
                    assert row.error.isHidden() and not field.accessibleDescription()
                field.setText("<b>")
                assert "“<b>”" in row.error.text() and "<b>" in refused(window), row.error.text()

                # A mute keybind that is the key, or holds it down all the time.
                target = window._target_rows[0].hotkey_edit
                for combo in ("<shift>+<f8>", "<f8>"):
                    field.set_combo(combo)
                    assert "“OBS”" in refused(window) and window.focusWidget() is target, combo
                field.set_combo("<f9>")
                assert not refused(window), _Box.shown

                # "Change…" opens this picker with the hotkeys paused.
                asked, real_ask = [], CancelKeyCaptureDialog.ask

                def ask(_parent):
                    asked.append(stub.hotkeys.running)
                    return combo

                CancelKeyCaptureDialog.ask = ask
                try:
                    # What it takes and cannot work is told below the field.
                    for combo, reason in (("<shift>+a", "“Shift + A” would"), ("<esc>", "")):
                        row.button.click()
                        assert stub.hotkeys.running and field.combo() == combo
                        assert reason in row.error.text(), row.error.text()
                        assert row.error.isHidden() != bool(reason), combo
                finally:
                    CancelKeyCaptureDialog.ask = real_ask
                assert asked == [False, False], asked
            finally:
                window.deleteLater()
                app.processEvents()

            assert picked("Escape") == "<esc>"
            assert picked("Shift", "Control", "Escape") == "<ctrl>+<shift>+<esc>"
            assert picked("F8") == "<f8>"
            assert picked("Shift", "A") == "<shift>+a"
            assert picked("Control", "Alt", "C") == "<ctrl>+<alt>+c"
            alone = CancelKeyCaptureDialog._needs_modifier
            assert "Ctrl" in alone and "Shift" not in alone
            assert picked("C", still_open=alone) is None
            assert picked("Control", "Alt", still_open="Ctrl + Alt + …") is None
            assert picked("AltGr", "Escape", still_open=widgets.ALT_GR) is None
            let_go = "Control", "Alt", "-Alt", "-Control"
            assert picked(*let_go, still_open=widgets._WAITING) is None
            assert picked(*let_go, "Return", still_open=alone) is None
    finally:
        settings_ui.QMessageBox = real_box
