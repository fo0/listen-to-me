"""The self-test's checks for the re-insert hotkey (`insert_last.py`), wired up
in `selftest.py`."""

from __future__ import annotations

import tempfile
from pathlib import Path


def insert_last_key() -> None:
    """One press inserts the newest transcript once, on the release and off the
    main thread, like a fresh one. Not during a take, not while the hotkey is
    paused, and a key that cannot work is named once."""
    import queue
    import threading

    from . import app as app_module
    from . import insert_last
    from .app import App
    from .config import DEFAULTS, Config
    from .history import TranscriptHistory
    from .insert_last import InsertLast, problem
    from .selftest import _fake_pynput, _StubHotkeys

    assert DEFAULTS["insert_last_hotkey"] == "", "a further global key is opted into"

    class _App:
        _handle, _register_hotkey = App._handle, App._register_hotkey
        _copy_last_transcript = App._copy_last_transcript
        hotkey_paused, state = False, "idle"

        def __init__(self, folder: Path, key: str):
            self.cfg = Config(path=folder / "config.json")
            self.cfg["insert_last_hotkey"] = key
            self.history = TranscriptHistory(folder / "history.json")
            self.events, self.messages, self.copied = queue.Queue(), [], []
            self.inserted: list = []
            self.hotkeys, self.go_on = _StubHotkeys(), threading.Event()
            self.go_on.set()
            self.insert_last = InsertLast(self)
            self._register_hotkey()

        def post(self, kind, payload=None):
            self.events.put((kind, payload))

        def notify(self, message, force=False):
            self.messages.append((message, force))

        def _copy_transcript(self, text):
            self.copied.append(text)

        def _insert_transcript(self, text):
            assert self.go_on.wait(5)
            self.inserted.append((text, threading.current_thread() is threading.main_thread()))

        def drain(self, wait=True) -> list:
            while not self.events.empty():
                self._handle(*self.events.get())
            if wait and self.insert_last._worker is not None:
                self.insert_last._worker.join(5)
            inserted, self.inserted = self.inserted, []
            return inserted

    real_pause, insert_last._LET_GO_S = insert_last._LET_GO_S, 0.0
    try:
        with tempfile.TemporaryDirectory() as tmp, _fake_pynput() as send:
            app = _App(Path(tmp), "<ctrl>+<alt>+c")
            press, release = ("+ctrl_l", "+alt_l", "+c", "+c"), ("-c", "-alt_l", "-ctrl_l")
            send(*press, *release)
            send.settle()
            assert app.drain() == [] and app.messages == [
                ("No transcript in the history yet.", True)
            ], app.messages
            app.messages.clear()
            app.history.add("The older one.")
            app.history.add("The newest one.")
            send(*press)
            send.settle()
            assert app.events.empty(), "Ctrl+V would meet the keys still held"
            send(*release)
            send.settle()
            assert app.drain() == [("The newest one.", False)] and app.copied == []
            send("+c", "-c")
            send.settle()
            assert app.events.empty(), "a letter that is only typed"

            # A second press while the first text is still on its way.
            app.go_on.clear()
            for _ in range(2):
                app.post("insert_last")
                assert app.drain(wait=False) == []
            app.go_on.set()
            assert len(app.drain()) == 1, "two pastes at once fight over the clipboard"

            # The newest transcript was not stored: never an older one instead.
            app.last_transcript_unstored = True
            app.post("insert_last")
            assert app.drain() == [] and "not available" in app.messages.pop()[0]
            app.last_transcript_unstored = False
            for app.state in ("recording", "processing"):
                app.post("insert_last")
                assert app.drain() == [] and "recording first" in app.messages.pop()[0]
            app.state = "idle"
            app._handle("copy_last", None)
            assert app.copied == ["The newest one."] and app.drain() == []

            # It comes and goes with the other hotkeys.
            app._settings_window = None
            assert app_module._guarded_hotkeys(app)[4] == "<ctrl>+<alt>+c"
            app.hotkey_paused = True
            app._register_hotkey()
            assert not send.started and app_module._guarded_hotkeys(app)[4] == ""
            app.hotkey_paused = False
            app._register_hotkey()
            app._register_hotkey()
            assert len(send.started) == 1, "an old listener was left behind"
            app_module._stop_hotkeys(app)
            assert not send.started

            # A key that cannot work, from a config edited by hand.
            app.cfg["insert_last_hotkey"] = "<alt>+<space>"
            for _ in range(2):
                app._register_hotkey()
            ((message, force),) = app.messages
            assert force and "microphone hotkey" in message and not send.started, message
            assert app_module.notification_target(message) == ("page", "General")
            app.cfg["insert_last_hotkey"] = "<f8>"
            app._register_hotkey()
            assert len(send.started) == 1 and len(app.messages) == 1

            others = {"microphone": "<ctrl>+<alt>+<space>", "cancel": "<f9>"}
            for combo, reason in (
                ("", ""), ("<f8>", ""), ("<ctrl>+<alt>+v", ""),
                ("c", "while you type"), ("<shift>+c", "while you type"),
                ("<esc>", "while you type"), ("<ctrl>+v", "itself pastes"),
                ("<cmd>+v", "itself pastes"), ("<ctrl>+<alt>", "exactly one key"),
                ("<ctrl>+<f9>", "cancel hotkey"), ("<ctrl>+nonsense", "not a valid"),
            ):
                said = problem(combo, others)
                assert reason in said if reason else not said, (combo, said)
    finally:
        insert_last._LET_GO_S = real_pause


def insert_last_row() -> None:
    """Settings → General → "Re-insert hotkey": saved, refused with the reason
    below the field, and not one that a mute keybind sets off."""
    from . import settings_ui
    from .selftest import _ensure_qapp, _fake_pynput, _StubApp, _StubHotkeys
    from .widgets import HotkeyCaptureDialog

    app = _ensure_qapp()

    class _Box:
        StandardButton = settings_ui.QMessageBox.StandardButton
        shown: list[str] = []

        @classmethod
        def critical(cls, *args):
            cls.shown.append(args[-1])

    def refused(window) -> str:
        _Box.shown.clear()
        window._show_page("Home")
        assert window._validate(window._collect()) is not bool(_Box.shown), _Box.shown
        return "".join(_Box.shown)

    real_box, settings_ui.QMessageBox = settings_ui.QMessageBox, _Box
    real_ask = HotkeyCaptureDialog.ask
    try:
        with tempfile.TemporaryDirectory() as tmp, _fake_pynput():
            stub = _StubApp(Path(tmp))
            stub.insert_last = _StubHotkeys()
            stub.cfg["integrations"]["mute_while_recording"] = True
            stub.cfg["integrations"]["targets"] = [
                {"name": "OBS", "enabled": True, "mode": "toggle", "hotkey": "<shift>+<f8>"}
            ]
            window = settings_ui.SettingsWindow(stub)
            row = window.insert_last_row
            try:
                assert row.edit.text() == "" and row.error.isHidden() and not refused(window)
                row.edit.set_combo("<ctrl>+<alt>+c")
                assert window._collect()["insert_last_hotkey"] == "<ctrl>+<alt>+c"
                assert window._is_dirty() and not refused(window), _Box.shown
                for other in (window.hotkey_edit, window.sys_hotkey_edit, window.cancel_hotkey_edit):
                    before = other.combo()
                    other.set_combo("<ctrl>+c")
                    assert "already part of" in row.error.text(), row.error.text()
                    assert row.error.text() in refused(window)
                    assert "Invalid re-insert hotkey" in _Box.shown[0]
                    assert window.focusWidget() is row.edit
                    other.set_combo(before)
                    assert row.error.isHidden()
                row.edit.set_combo("<shift>+<f8>")
                assert "the re-insert hotkey" in refused(window), _Box.shown

                running: list[bool] = []

                def ask(_parent):
                    running.append(stub.insert_last.running)
                    return "<f9>"

                HotkeyCaptureDialog.ask = ask
                row.button.click()
                assert running == [False], "the key pressed in the picker inserted something"
                assert row.edit.combo() == "<f9>" and not refused(window), _Box.shown
            finally:
                window.deleteLater()
                app.processEvents()
    finally:
        settings_ui.QMessageBox, HotkeyCaptureDialog.ask = real_box, real_ask
