"""The self-test's check for `key_hints.py`, wired up in `selftest.py`."""

from __future__ import annotations

import tempfile
from pathlib import Path
from types import SimpleNamespace


def controls_name_the_optional_keys() -> None:
    """The cancel hotkey stands on every control that discards a running take,
    the re-insert hotkey on "Copy last transcript", each only while the app
    listens for it, and the wording without one is the old one."""
    from . import settings_ui
    from .overlay import Overlay
    from .selftest import _ensure_qapp, _StubApp
    from .tray import _COPY_TOOLTIP, Tray

    app = _ensure_qapp()
    with tempfile.TemporaryDirectory() as tmp:
        stub = _StubApp(Path(tmp))
        stub.recording_source, stub.available_update = "mic", None
        tray, overlay = Tray(stub), Overlay(stub)
        tray.start()
        window = settings_ui.SettingsWindow(stub)

        def said(state: str) -> tuple[list[str], list[str], str]:
            """What cancels, what copies, and the status on the floating icon."""
            stub.state = state
            for surface in (tray, overlay, window.home):
                surface.set_state(state)
            tray._menu.aboutToShow.emit()
            overlay._sync_menu_state()
            cancels = [tray._act_cancel, overlay._act_cancel, window.home.cancel_button]
            copies = [tray._act_copy, overlay._act_copy]
            return (
                [control.toolTip() for control in cancels],
                [control.toolTip() for control in copies],
                overlay.win.toolTip().split("\n")[0],
            )

        try:
            plain = "Discard the running recording — nothing is inserted."
            # No listener at all, and one that waits for nothing: the key is
            # off, paused, refused or meant for another take.
            for listener in (None, SimpleNamespace(combo="")):
                if listener is not None:
                    stub.cancel_key = stub.insert_last = listener
                cancels, copies, status = said("recording")
                assert cancels == [plain] * 3, cancels
                assert copies == [_COPY_TOOLTIP] * 2, copies
                assert status == "Recording… click again to stop", status

            stub.cancel_key = SimpleNamespace(combo="<esc>")
            stub.insert_last = SimpleNamespace(combo="<ctrl>+<alt>+i")
            cancels, copies, status = said("recording")
            assert cancels == [f"{plain} In any other app, Esc does the same."] * 3, cancels
            assert copies == [_COPY_TOOLTIP] * 2, "the re-insert hotkey is refused during a take"
            assert status == "Recording… click again to stop · Esc discards it", status
            overlay.set_elapsed(72)
            tip = overlay.win.toolTip()
            assert tip.startswith("Recording 1:12… click again to stop · Esc discards it\n"), tip
            assert overlay.win.accessibleDescription() == tip

            # The app disarms the key with the take, and "Don't insert this
            # transcript" is not what it did.
            stub.cancel_key.combo = ""
            cancels, _copies, status = said("processing")
            assert not any("Esc" in text for text in cancels) and "Esc" not in status
            _cancels, copies, _status = said("idle")
            assert copies == [f"{_COPY_TOOLTIP} Ctrl+Alt+I inserts it at the cursor again."] * 2
            # Nothing to copy is nothing to insert either.
            stub.history.clear()
            _cancels, copies, _status = said("idle")
            assert not any("Ctrl+Alt+I" in text for text in copies), copies
        finally:
            window.deleteLater()
            overlay.destroy()
            tray.stop()
            app.processEvents()
