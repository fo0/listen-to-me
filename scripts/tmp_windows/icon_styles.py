"""TEMPORARY (#573): the styles of the floating icon on a real Windows desktop.

The real app from source with its own windows. Only the microphone (synthetic
speech) and the speech model are stand-ins. Usage: icon_styles.py <scale>
[part ...] with SCREEN=<width>x<height>; on Windows the scaling is the real one."""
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
from pathlib import Path

SCALE = sys.argv[1] if len(sys.argv) > 1 else "1"
WIN = sys.platform == "win32"
SCREEN = os.environ.get("SCREEN") or "1920x1080"
if not (WIN and subprocess.run([sys.executable, str(Path(__file__).with_name("set_screen.py")), *SCREEN.split("x"), SCALE]).returncode == 0):
    os.environ["QT_SCALE_FACTOR"] = SCALE
    print("scaled by Qt alone", flush=True)
ROOT = Path(__file__).resolve().parents[2]
OUT = ROOT / "out"
OUT.mkdir(exist_ok=True)
START_STYLE = "fancy" if SCALE != "1" else "standard"

home = Path(tempfile.mkdtemp())
os.environ.update(APPDATA=str(home / "roaming"), LOCALAPPDATA=str(home / "local"))
if WIN:
    CONFIG = home / "roaming" / "ListenToMe" / "config.json"
    u32 = ctypes.WinDLL("user32", use_last_error=True)
else:
    os.environ.update(HOME=str(home), XDG_CONFIG_HOME=str(home / ".config"))
    CONFIG = home / ".config" / "listen-to-me" / "config.json"
CONFIG.parent.mkdir(parents=True)
if "wizard" not in sys.argv:  # which opens where no file exists yet
    CONFIG.write_text(json.dumps({
        "start_in_tray": True, "beep": False, "auto_update": False, "update_check_on_start": False,
        "history_enabled": False, "recording_retention_days": 1, "overlay": {"style": START_STYLE},
    }), encoding="utf-8")
sys.path.insert(0, os.environ.get("LTM_SRC") or str(ROOT / "src"))

import numpy as np  # noqa: E402

import listen_to_me.app as A  # noqa: E402
from listen_to_me.voice_mic_widget import VoiceMicWidget  # noqa: E402

RATE = 16000
_t = np.arange(RATE * 12) / RATE
_env = np.clip(np.sin(2 * np.pi * 0.31 * _t) + 0.75, 0, 1) * (0.35 + 0.65 * np.abs(np.sin(np.pi * 4.3 * _t)))
_rng = np.random.default_rng(1)
SPEECH = (_env * (0.16 * np.sin(2 * np.pi * 170 * _t) + 0.10 * np.sin(2 * np.pi * 900 * _t)
                  + 0.05 * _rng.normal(size=len(_t)))).astype("float32")


class Talking(A.Recorder):
    """A microphone somebody speaks into."""

    _since = 0.0

    def start(self, **_kw):
        self._stream, self._since = object(), time.monotonic()

    seconds = property(lambda self: time.monotonic() - self._since)

    def stop(self, ended=None):
        self._stream = None
        if ended is not None:
            ended()
        return SPEECH[:RATE]

    def snapshot(self, max_frames=None, **_kw):
        end = int((time.monotonic() - self._since) * RATE) % (len(SPEECH) - 4000) + 4000
        return SPEECH[end - (max_frames or 4000):end]


class Slow:
    """A speech model that needs a while."""

    backend, loaded, used = "faster-whisper", True, None

    def __init__(self, cfg):
        self.cfg = cfg

    def ensure_loaded(self, **_kw):
        pass

    def transcribe(self, *_a, **_kw):
        time.sleep(1.5)
        return ""

    def unload(self):
        return "unloaded"

    def settings(self):
        return None


A.Recorder, A.create_transcriber = Talking, Slow
A.resolve_input_device = lambda *a, **k: (None, None)
A._devices_outdated = lambda *a, **k: False
TODO, RESULTS, COST = queue.Queue(), [], {}
poll, tick, paint = A.App._poll, VoiceMicWidget._on_tick, VoiceMicWidget.paintEvent


def drain(self):
    while not TODO.empty():
        fn, done = TODO.get()
        try:
            done.put((True, fn()))
        except Exception as exc:
            traceback.print_exc()
            done.put((False, exc))
    poll(self)


def timed(which, real):
    def run(self, *args):
        a = time.perf_counter()
        real(self, *args)
        COST.setdefault(which, []).append(time.perf_counter() - a)
    return run


A.App._poll = drain
VoiceMicWidget._on_tick, VoiceMicWidget.paintEvent = timed("tick", tick), timed("paint", paint)
app = A.App()


def ui(fn):
    """The result of `fn`, run on the Qt main thread."""
    done = queue.Queue()
    TODO.put((fn, done))
    good, got = done.get(timeout=20)
    if not good:
        raise got
    return got


def wait(good, timeout=4.0):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        if good():
            return True
        time.sleep(0.02)
    return bool(good())


def check(name, good, detail=""):
    RESULTS.append(bool(good))
    print("PASS" if good else "FAIL", name, detail, flush=True)


def grab(box=None):
    from PIL import ImageGrab

    return ImageGrab.grab(bbox=box, all_screens=True) if WIN else ImageGrab.grab(bbox=box)


def rect(widget, pad=0):
    """The widget on the screen, in pixels."""
    from PySide6.QtCore import QPoint

    p, s = widget.mapToGlobal(QPoint(0, 0)), widget.devicePixelRatioF()
    return [round(v) for v in ((p.x() - pad) * s, (p.y() - pad) * s, (p.x() + widget.width() + pad) * s, (p.y() + widget.height() + pad) * s)]


def pointer(x, y, click=False):
    if WIN:
        u32.SetCursorPos(int(x), int(y))
        time.sleep(0.1)
        if click:
            u32.mouse_event(2, 0, 0, 0, 0)
            time.sleep(0.05)
            u32.mouse_event(4, 0, 0, 0, 0)
    else:
        import subprocess

        subprocess.run(["xdotool", "mousemove", str(int(x)), str(int(y))] + (["click", "1"] if click else []))
    time.sleep(0.25)


def ground():
    """A dark and a white field to put the icon on."""
    from PySide6.QtCore import Qt
    from PySide6.QtWidgets import QWidget

    fields = []
    for x, colour in ((0, "#17181c"), (360, "#ffffff")):
        w = QWidget(None, Qt.WindowType.FramelessWindowHint | Qt.WindowType.Tool)
        w.setStyleSheet(f"background: {colour}")
        w.setGeometry(x, 0, 360, 260)
        w.show()
        fields.append(w)
    return fields


def styles():
    from PIL import Image

    from listen_to_me.icon_styles import ICON_STYLES
    from listen_to_me.overlay import icon_size

    check("the saved style is drawn right after the start", app.overlay.win.mic.icon_style == START_STYLE, app.overlay.win.mic.icon_style)
    keep = ui(ground)
    names = [v for v, _ in ICON_STYLES]
    cells = {}
    pointer(900, 600)

    def put(x):
        ui(lambda: app.overlay.win.move(x, 80))
        time.sleep(0.12)

    def picture(style, size, state):
        for ground_name, x in (("dark", 130), ("light", 490)):
            put(x)
            cells[style, size, state, ground_name] = grab(ui(lambda: rect(app.overlay.win, 8)))

    def cost(style, state):
        COST.clear()
        cpu, t = time.process_time(), time.perf_counter()
        time.sleep(1.5)
        span = time.perf_counter() - t
        n = max(1, len(COST.get("paint", [])))
        ms = 1000 * (sum(COST.get("tick", [])) + sum(COST.get("paint", []))) / n
        print(f"   COST {style:9} {state:12} {ms:5.2f} ms per frame, {n / span:3.0f} frames/s, whole app {100 * (time.process_time() - cpu) / span:4.1f} % of a core", flush=True)

    for size in ("normal", "small", "large"):
        for style in names:
            def use():
                app.cfg["overlay"]["style"], app.cfg["overlay"]["size"] = style, size
                app.apply_settings()

            ui(use)
            time.sleep(0.4)
            if size == "normal":
                check(f"{style}: in effect after applying", ui(lambda: (app.overlay.win.mic.icon_style, app.overlay.win.width())) == (style, icon_size(size)))
            picture(style, size, "idle")
            if size == "normal":
                cost(style, "idle")
            app.post("toggle", "mic")
            check(f"{style} {size}: records", wait(lambda: app.state == "recording"), app.state)
            time.sleep(1.0)
            picture(style, size, "recording")
            if size == "normal":
                cost(style, "recording")
            ui(lambda: app.overlay.set_progress(0.42, "Downloading"))
            time.sleep(0.6)
            picture(style, size, "recording + 42 %")
            ui(lambda: app.overlay.set_progress(None, None))
            time.sleep(0.3)
            app.post("toggle", "mic")
            wait(lambda: app.state == "processing")
            time.sleep(0.5)
            picture(style, size, "transcribing")
            wait(lambda: app.state == "idle", 6)
            for state, fraction in (("42 %", 0.42), ("unknown size", None)):
                ui(lambda: app.overlay.set_progress(fraction, "Downloading"))
                time.sleep(0.35)
                picture(style, size, state)
            ui(lambda: app.overlay.set_progress(None, None))
            time.sleep(0.2)
    states = ["idle", "recording", "recording + 42 %", "transcribing", "42 %", "unknown size"]
    for size in ("small", "normal", "large"):
        px = max(im.width for (st, sz, *_), im in cells.items() if sz == size)
        zoom = max(1, round(230 / px))
        sheet = Image.new("RGB", (len(states) * 2 * px * zoom, len(names) * px * zoom), "#808080")
        for r, style in enumerate(names):
            for c, (state, g) in enumerate([(s, g) for s in states for g in ("dark", "light")]):
                im = cells[style, size, state, g]
                sheet.paste(im.resize((im.width * zoom, im.height * zoom), Image.NEAREST), (c * px * zoom, r * px * zoom))
        sheet.save(OUT / f"styles_{size}_{SCALE}.png")
    ui(lambda: [w.close() for w in keep])


def settings():
    """Pick a style in the real Settings window, with the mouse."""
    from PySide6.QtWidgets import QPushButton

    app.post("settings")
    check("Settings opens", wait(lambda: getattr(app, "_settings_window", None) is not None, 10))
    time.sleep(1.2)
    win = app._settings_window
    ui(lambda: win._show_page("Overlay"))
    time.sleep(0.5)
    grab().save(OUT / f"settings_own_place_{SCALE}.png")
    ui(lambda: win.move(40, 0))
    time.sleep(0.8)
    row = win.icon_style_row
    tiles = {tile.style_value: tile for tile in row.tiles}
    first = ui(row.value)

    def middle(w):
        a = ui(lambda: rect(w))
        return (a[0] + a[2]) / 2, (a[1] + a[3]) / 2

    def shot(name):
        grab(ui(lambda: rect(win.window()))).save(OUT / f"settings_{name}_{SCALE}.png")

    pointer(*middle(tiles["classic"]))
    time.sleep(1.0)
    check("the pointer makes that preview record", row.recording is tiles["classic"])
    shot("pointer")
    pointer(*middle(tiles["fancy" if first != "fancy" else "modern"]), click=True)
    want = "fancy" if first != "fancy" else "modern"
    check("a click selects", ui(row.value) == want, ui(row.value))
    check("the real icon waits for Apply", app.overlay.win.mic.icon_style != want)
    apply = next(b for b in win.window().findChildren(QPushButton) if b.text().replace("&", "") == "Apply")
    pointer(*middle(apply), click=True)
    time.sleep(0.8)
    stored = json.loads(CONFIG.read_text(encoding="utf-8")).get("overlay", {}).get("style")
    check("Apply puts it on the real icon and saves it", (app.overlay.win.mic.icon_style, stored) == (want, want), (app.overlay.win.mic.icon_style, stored))
    shot("applied")


def window():
    """Where the settings window comes up, and whether its bottom row is whole."""
    from PySide6.QtWidgets import QPushButton

    app.post("settings")
    check("Settings opens", wait(lambda: getattr(app, "_settings_window", None) is not None, 10))
    time.sleep(1.5)
    first = app._settings_window
    measured("settings", first, QPushButton, ("Close", "Apply", "Save"))
    ui(lambda: first.done(0))
    app.post("settings")
    check("Settings opens again", wait(lambda: getattr(app, "_settings_window", None) not in (None, first), 10))
    time.sleep(1.5)
    measured("reopened", app._settings_window, QPushButton, ("Close", "Apply", "Save"))


def wizard():
    """The same for the setup wizard of a first start."""
    from PySide6.QtWidgets import QAbstractButton

    check("the wizard opens", wait(lambda: getattr(app, "_wizard", None) is not None, 20))
    time.sleep(1.5)
    measured("wizard", app._wizard, QAbstractButton, None)


def measured(name, win, kind, labels):
    """What Windows says about the window (Qt elsewhere), in pixels."""
    tag = f"{name}_{SCREEN}_{SCALE}" + ("_before" if os.environ.get("LTM_SRC") and WIN else "")

    def look():
        texts = {b: b.text().replace("&", "") for b in win.findChildren(kind) if b.isVisible()}
        row = {t: rect(b) for b, t in texts.items() if t and (labels is None or t in labels)}
        ratio = win.devicePixelRatioF()
        area, frame = win.screen().availableGeometry(), win.frameGeometry()
        flat = lambda r: [round(v * ratio) for v in (r.left(), r.top(), r.right() + 1, r.bottom() + 1)]
        return row, flat(area), flat(frame), int(win.winId()), [win.width(), win.height()], [win.minimumWidth(), win.minimumHeight()], ratio

    row, area, frame, handle, size, least, ratio = ui(look)
    if WIN:
        class Rect(ctypes.Structure):
            _fields_ = [(n, ctypes.c_long) for n in ("left", "top", "right", "bottom")]

        r = Rect()
        u32.SystemParametersInfoW(0x30, 0, ctypes.byref(r), 0)
        area = [r.left, r.top, r.right, r.bottom]
        # What is seen of it: GetWindowRect adds the invisible border to resize it by.
        ctypes.WinDLL("dwmapi").DwmGetWindowAttribute(ctypes.c_void_p(handle), 9, ctypes.byref(r), 16)
        frame = [r.left, r.top, r.right, r.bottom]
    print(f"   {tag}: free area {area}, window {frame}, content {size}, least {least}, ratio {ratio}, buttons {row}", flush=True)
    check(f"{tag}: the window ends above the taskbar", frame[3] <= area[3] and frame[1] >= area[1], f"{area[3] - frame[3]} px to spare")
    lowest = max(box[3] for box in row.values())
    check(f"{tag}: so do its buttons", (labels is None or set(row) == set(labels)) and lowest <= area[3], f"{area[3] - lowest} px to spare")
    grab().save(OUT / f"{tag}.png")


def run():
    try:
        wait(lambda: getattr(app, "overlay", None) is not None, 20)
        time.sleep(1.0)
        for part in (styles, settings, window, wizard):
            if part.__name__ in sys.argv or (len(sys.argv) < 3 and part in (styles, settings)):
                part()
    except Exception:
        traceback.print_exc()
        RESULTS.append(False)
    print("RESULT", sum(RESULTS), "of", len(RESULTS), "passed", flush=True)
    os._exit(0 if RESULTS and all(RESULTS) else 1)


threading.Thread(target=run, daemon=True).start()
app.run()
