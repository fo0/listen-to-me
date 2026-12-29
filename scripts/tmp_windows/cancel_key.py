"""TEMPORARY (#571): the cancel hotkey on real Windows.

The real app from source: its windows, its key hooks, its settings. The keys
come from SendInput; MARK takes the "injected" flag off them, since they stand
for the user's keyboard, and LOST hides one from the listeners, the way the
lock screen does. Only the microphone and the speech model are stand-ins."""
import ctypes
import json
import os
import queue
import subprocess
import sys
import tempfile
import threading
import time
import traceback
from ctypes import wintypes
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
OUT = ROOT / "out"
OUT.mkdir(exist_ok=True)
MARK, LOST = 0x4C544D01, 0x4C544D02
u32 = ctypes.WinDLL("user32", use_last_error=True)

if sys.argv[1:] == ["pad"]:  # the other program: a text field with a German keyboard
    import tkinter as tk

    u32.LoadKeyboardLayoutW("00000407", 1)
    r = tk.Tk()
    r.title("LTM pad")
    r.geometry("420x220+5+5")
    r.attributes("-topmost", True)
    t = tk.Text(r, font=("Segoe UI", 12))
    t.pack(fill="both", expand=True)
    t.focus_force()

    def dump():
        (OUT / "pad.txt").write_text(t.get("1.0", "end-1c"), encoding="utf-8")
        r.after(60, dump)

    dump()
    r.mainloop()
    sys.exit()

VK = {"ctrl": 0xA2, "rctrl": 0xA3, "alt": 0xA4, "altgr": 0xA5, "shift": 0xA0, "win": 0x5B, "space": 0x20, "enter": 0x0D, "esc": 0x1B,
      **{f"f{i}": 0x6F + i for i in range(1, 13)}}
EXTENDED = {0xA3, 0xA5, 0x5B}


class KI(ctypes.Structure):
    _fields_ = [("vk", wintypes.WORD), ("scan", wintypes.WORD), ("flags", wintypes.DWORD), ("time", wintypes.DWORD), ("extra", ctypes.c_size_t)]


class MI(ctypes.Structure):
    _fields_ = [("dx", wintypes.LONG), ("dy", wintypes.LONG), ("data", wintypes.DWORD), ("flags", wintypes.DWORD), ("time", wintypes.DWORD), ("extra", ctypes.c_size_t)]


class UN(ctypes.Union):
    _fields_ = [("ki", KI), ("mi", MI)]


class IN(ctypes.Structure):
    _fields_ = [("type", wintypes.DWORD), ("u", UN)]


def key(name, down, mark=MARK):
    vk = VK.get(name) or ord(name.upper())
    i = IN(1)
    i.u.ki = KI(vk, u32.MapVirtualKeyW(vk, 0), (1 if vk in EXTENDED else 0) | (0 if down else 2), 0, mark)
    u32.SendInput(1, ctypes.byref(i), ctypes.sizeof(IN))


def press(combo):
    for name in combo.split("+"):
        key(name, True)
        time.sleep(0.02)


def release(combo):
    for name in reversed(combo.split("+")):
        key(name, False)
        time.sleep(0.02)


def tap(combo):
    press(combo)
    time.sleep(0.05)
    release(combo)


def click(x, y):
    u32.SetCursorPos(int(x), int(y))
    time.sleep(0.08)
    for flag in (2, 4):
        i = IN(0)
        i.u.mi = MI(0, 0, 0, flag, 0, MARK)
        u32.SendInput(1, ctypes.byref(i), ctypes.sizeof(IN))
        time.sleep(0.05)
    time.sleep(0.3)


def front():
    b = ctypes.create_unicode_buffer(200)
    u32.GetWindowTextW(u32.GetForegroundWindow(), b, 200)
    return b.value


def screen(w, h):
    """The runner starts with 1024x768, smaller than the settings window needs."""
    import struct

    mode = ctypes.create_string_buffer(220)
    struct.pack_into("<H", mode, 68, 220)
    if u32.EnumDisplaySettingsW(None, -1, mode):
        struct.pack_into("<I", mode, 72, 0x180000)
        struct.pack_into("<II", mode, 172, w, h)
        u32.ChangeDisplaySettingsW(mode, 0)
    return [u32.GetSystemMetrics(i) for i in (0, 1)]


def layout():
    """The keyboard of the window in front, 0x407 is German."""
    u32.GetKeyboardLayout.restype = ctypes.c_size_t
    return hex(u32.GetKeyboardLayout(u32.GetWindowThreadProcessId(u32.GetForegroundWindow(), None)) & 0xFFFF)


def wait(good, timeout=3.0):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        if good():
            return True
        time.sleep(0.02)
    return bool(good())


# ------------------------------------------------------------------- the app

home = Path(tempfile.mkdtemp())
os.environ.update(APPDATA=str(home / "roaming"), LOCALAPPDATA=str(home / "local"))
CONFIG = home / "roaming" / "ListenToMe" / "config.json"
CONFIG.parent.mkdir(parents=True)
(home / "local").mkdir()
# "esc_cancels" is what version 2026.12 stored for "Esc cancels the recording".
CONFIG.write_text(json.dumps({
    "hotkey": "<ctrl>+<alt>+<space>", "start_in_tray": True, "beep": False, "auto_update": False,
    "update_check_on_start": False, "history_enabled": False, "recording_retention_days": 0, "esc_cancels": True,
}), encoding="utf-8")
sys.path.insert(0, os.environ.get("LTM_SRC") or str(ROOT / "src"))

from pynput.keyboard import _win32 as pk  # noqa: E402

convert = pk.Listener._convert


def users_keys(self, code, msg, lpdata):
    got = convert(self, code, msg, lpdata)
    extra = ctypes.cast(lpdata, self._LPKBDLLHOOKSTRUCT).contents.dwExtraInfo
    if extra == LOST:
        return None
    if got is not None and extra == MARK:
        return got[0] & ~self._INJECTED_FLAG, got[1]
    return got


pk.Listener._convert = users_keys

import numpy as np  # noqa: E402

import listen_to_me.app as A  # noqa: E402


class Silent(A.Recorder):
    """A microphone that hears nothing."""

    _since = 0.0

    def start(self, **_kw):
        self._stream, self._since = object(), time.monotonic()

    seconds = property(lambda self: time.monotonic() - self._since)

    def stop(self, ended=None):
        self._stream = None
        if ended is not None:
            ended()
        return np.zeros(16000, dtype="float32")

    def snapshot(self, *_a, **_kw):
        return np.zeros(0, dtype="float32")


class Mute:
    """A speech model that is loaded and understands nothing."""

    backend, loaded, used = "faster-whisper", True, None

    def __init__(self, cfg):
        self.cfg = cfg

    def ensure_loaded(self, **_kw):
        pass

    def transcribe(self, *_a, **_kw):
        return ""

    def unload(self):
        return "unloaded"

    def settings(self):
        return None


A.Recorder, A.create_transcriber = Silent, Mute
A.resolve_input_device = lambda *a, **k: (None, None)
A._devices_outdated = lambda *a, **k: False
SAID, TODO, RESULTS = [], queue.Queue(), []
notify, poll = A.App.notify, A.App._poll


def note(self, message, force=False):
    SAID.append((time.monotonic(), str(message)))
    return notify(self, message, force=force)


def drain(self):
    while not TODO.empty():
        fn, done = TODO.get()
        try:
            done.put((True, fn()))
        except Exception as exc:
            traceback.print_exc()
            done.put((False, exc))
    poll(self)


A.App.notify, A.App._poll = note, drain
app = A.App()


def ui(fn):
    """The result of `fn`, run on the Qt main thread."""
    done = queue.Queue()
    TODO.put((fn, done))
    good, got = done.get(timeout=15)
    if not good:
        raise got
    return got


# ----------------------------------------------------------------- the checks


def check(name, good, detail=""):
    RESULTS.append(bool(good))
    print("PASS" if good else "FAIL", name, detail if detail != "" else "", flush=True)


def shot(name):
    from PIL import ImageGrab

    ImageGrab.grab(all_screens=True).save(OUT / f"{name}.png")


def pad():
    """The other program to the front, the way a user does it."""
    click(200, 150)
    if front() != "LTM pad":
        print("   in front instead of the pad:", repr(front()))


def recording():
    return app.state == "recording"


def take(how="hotkey"):
    wait(lambda: app.state == "idle", 3)
    time.sleep(0.25)
    tap("ctrl+alt+space") if how == "hotkey" else app.post("toggle", "mic")
    good = wait(recording, 4)
    time.sleep(0.3)  # the listener is up
    if not good:
        check("a take starts", False, (app.state, SAID[-2:]))
    return good


def cancels(combo):
    since = time.monotonic()
    tap(combo)
    good = wait(lambda: app.state == "idle", 1.5) and wait(lambda: any(t >= since and "cancelled" in m for t, m in SAID), 1)
    if not good and recording():
        app.post("cancel")
        wait(lambda: app.state == "idle")
    return good


def stays(*combos):
    """Which of these ended the take although they must not."""
    wrong = []
    for combo in combos:
        tap(combo)
        time.sleep(0.45)
        if not recording():
            wrong.append(combo)
            take("event")
    return wrong


def use(combo, mode="toggle"):
    def change():
        app.cfg["cancel_hotkey"], app.cfg["hotkey_mode"] = combo, mode
        app.apply_settings()

    ui(change)


def middle(widget):
    def look():
        from PySide6.QtCore import QPoint

        w = widget()
        p, s = w.mapToGlobal(QPoint(w.width() // 2, w.height() // 2)), w.devicePixelRatioF()
        return p.x() * s, p.y() * s

    return ui(look)


def title(win):
    """A spot on the window's title bar."""
    return ui(lambda: (win.frameGeometry().x() + 200, win.frameGeometry().y() + 12))


def keys():
    check("the old check box became Esc", app.cfg["cancel_hotkey"] == "<esc>" and "esc_cancels" not in app.cfg.data)
    pad()
    take()
    wrong = stays("f8", "shift+esc", "c")
    check("Esc: other keys and Shift+Esc do nothing", not wrong, wrong)
    check("Esc: cancels", cancels("esc"))
    said = len(SAID)
    tap("esc")
    time.sleep(0.4)
    check("Esc: does nothing without a take", app.state == "idle" and len(SAID) == said)

    use("<f8>")
    pad()
    take()
    wrong = stays("esc", "shift+f8", "ctrl+f8")
    check("F8: Esc, Shift+F8 and Ctrl+F8 do nothing", not wrong, wrong)
    check("F8: cancels", cancels("f8"))

    use("<ctrl>+<alt>+c")
    pad()
    take()
    wrong = stays("c", "shift+c", "ctrl+c", "ctrl+alt+shift+c", "altgr+q", "altgr+e")
    text = (OUT / "pad.txt").read_text(encoding="utf-8")
    check("Ctrl+Alt+C: typing it, Ctrl+C, AltGr characters do nothing", not wrong, wrong)
    check("   (the pad got the AltGr characters)", "@" in text and "€" in text, repr(text))
    check("Ctrl+Alt+C: cancels", cancels("ctrl+alt+c"))
    wait(lambda: app.state == "idle")
    time.sleep(0.3)
    press("ctrl+alt")  # held since the take was started: this listener never saw them go down
    tap("space")
    started = wait(recording, 4)
    time.sleep(0.3)
    check("Ctrl+Alt+C: C alone cancels while Ctrl+Alt are still held from the start", started and cancels("c"))
    release("ctrl+alt")


def informative():
    """What Windows itself and the dictation hotkey do, to compare with."""
    use("")
    pad()
    tap("ctrl+alt+esc")
    time.sleep(0.5)
    print("   INFO Ctrl+Alt+Esc without any cancel hotkey: in front was the pad, now", repr(front()), flush=True)
    pad()
    tap("altgr+space")
    print("   INFO AltGr+Space with the dictation hotkey Ctrl+Alt+Space:", "starts" if wait(recording, 1.2) else "does nothing", flush=True)
    if recording():
        app.post("cancel")
        wait(lambda: app.state == "idle")
    use("<ctrl>+<alt>+<f8>")
    pad()
    take()
    tap("altgr+f8")
    print("   INFO AltGr+F8 with the cancel hotkey Ctrl+Alt+F8:", "cancels" if wait(lambda: app.state == "idle", 1) else "does nothing", flush=True)
    check("Ctrl+Alt+F8 cancels", not recording() or cancels("ctrl+alt+f8"))


def lost_release():
    use("<esc>")
    pad()
    take()
    key("ctrl", True)
    time.sleep(0.05)
    key("ctrl", False, LOST)
    time.sleep(1.3)
    check("a Ctrl whose release got lost does not block Esc", cancels("esc"))
    use("<ctrl>+<alt>+c")
    pad()
    take()
    press("shift")
    key("shift", False, LOST)
    time.sleep(1.3)
    check("a Shift whose release got lost does not block Ctrl+Alt+C", cancels("ctrl+alt+c"))


def hold():
    for combo, last in (("<esc>", "esc"), ("<f8>", "f8"), ("<ctrl>+<alt>+c", "c")):
        use(combo, "hold")
        pad()
        time.sleep(0.2)
        press("ctrl+alt+space")
        stop = threading.Event()

        def repeat():
            time.sleep(0.4)
            while not stop.wait(0.033):
                key("space", True)

        t = threading.Thread(target=repeat)
        t.start()
        started = wait(recording, 4)
        time.sleep(0.8)
        good = cancels(last)
        stop.set()
        t.join()
        release("ctrl+alt+space")
        time.sleep(0.6)
        check(f"hold mode: {combo} cancels while Ctrl+Alt+Space are held", started and good)
        check("   letting go starts and inserts nothing", app.state == "idle")
    use("<f8>", "hold")
    pad()
    take("event")
    wrong = stays("ctrl+f8", "ctrl+alt+f8")
    check("hold mode, started by a click: Ctrl+F8 of another program does nothing", not wrong, wrong)
    check("hold mode, started by a click: F8 cancels", cancels("f8"))


def settings():
    from PySide6.QtWidgets import QApplication, QPushButton

    use("", "toggle")
    app.post("settings")
    wait(lambda: getattr(app, "_settings_window", None) is not None, 8)
    time.sleep(1.0)
    win = app._settings_window
    ui(lambda: (win.move(440, 5), win._show_page("General")))
    time.sleep(0.5)
    row = win.cancel_row
    shot("1_general")

    def dialog():
        return ui(QApplication.activeModalWidget)

    def pick(combo):
        click(*middle(lambda: row.button))
        opened = wait(lambda: dialog() is not None)
        if combo == "esc":
            shot("2_picker")
        tap(combo)
        closed = wait(lambda: dialog() is None)
        if not closed:
            ui(lambda: QApplication.activeModalWidget().reject())
        return opened, closed, ui(row.edit.text)

    def apply():
        button = ui(lambda: next(b for b in win.findChildren(QPushButton) if b.text().replace("&", "") == "Apply"))
        click(*middle(lambda: button))
        time.sleep(0.4)
        return json.loads(CONFIG.read_text(encoding="utf-8")).get("cancel_hotkey")

    got = pick("esc")
    check("Settings: the picker takes a real Esc", got == (True, True, "Esc"), got)
    shot("3_esc")
    stored = apply()
    check("Settings: Apply stores it", stored == "<esc>", stored)
    pad()
    take()
    check("Settings: Esc cancels right away", cancels("esc"))
    take()
    click(*title(win))
    check("   (the settings window is in front)", "Listen To Me" in front(), front())
    tap("esc")
    time.sleep(0.8)
    check("Esc in the own window closes that and not the take", recording() and not ui(win.isVisible), (app.state, front()))
    pad()
    check("   and cancels in the other program again", cancels("esc"))
    app.post("settings")
    time.sleep(1.2)
    win = app._settings_window
    ui(lambda: (win.move(440, 5), win._show_page("General")))
    time.sleep(0.4)
    row = win.cancel_row
    for combo in ("f8", "ctrl+alt+c", "altgr+f8", "shift+c", "ctrl+alt+space"):
        got = pick(combo)
        print("   picker:", combo, "gives", got, "stored as", ui(row.edit.combo), "| reason:", ui(row.problem), flush=True)
    shot("4_reason")
    ui(lambda: row.edit.setText("C"))
    time.sleep(0.3)
    shot("5_reason_long")
    ui(lambda: row.edit.setText("AltGr + C"))
    print("   typed: AltGr + C is stored as", ui(row.edit.combo), "| reason:", ui(row.problem), flush=True)
    ui(lambda: row.edit.clear())
    check("Settings: an empty field switches it off", apply() == "")
    ui(win.close)


def drive():
    print("   screen", screen(1920, 1080), flush=True)
    other = subprocess.Popen([sys.executable, __file__, "pad"])
    try:
        check("the app comes up", wait(lambda: app.state == "idle" and getattr(app, "_poll_timer", None) is not None, 30))
        time.sleep(2.5)
        pad()
        print("   screen", [u32.GetSystemMetrics(i) for i in (0, 1)], "in front:", front(), "keyboard:", layout(), flush=True)
        for part in (keys, informative, lost_release, hold, settings):
            try:
                part()
            except Exception:
                check(part.__name__, False, traceback.format_exc())
                shot("error_" + part.__name__)
    finally:
        other.terminate()
        good = all(RESULTS) and len(RESULTS) > 15
        print("RESULT", "PASS" if good else "FAIL", f"{sum(RESULTS)} of {len(RESULTS)}", flush=True)
        os._exit(0 if good else 1)


threading.Thread(target=drive, daemon=True).start()
app.run()
