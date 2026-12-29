"""TEMPORARY (#577): the pictures of the README, recorded on a real Windows desktop.

    promo.py app <scale> [film] [styles]   the real app, the editor it writes into, the scene
    promo.py back <x> <y> <w> <h> [keys]   a calm background, a window behind everything else
    promo.py grab <x> <y> <w> <h> <s> <folder>   what is on that part of the screen for <s> seconds

Only the microphone is a stand-in: it hears voice.ogg. The hotkey is really
pressed, and the keys in the scene light up with it. The speech model, the live
text and the way into the editor are the app's own. Lengths of the scene are in
units of the scaling, the screen's are pixels."""
import ctypes
import faulthandler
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

faulthandler.enable()
WIN = sys.platform == "win32"
HERE = Path(__file__).resolve()
ROOT = HERE.parents[2]
OUT = ROOT / "out"
FPS = 20
WIDE, HIGH, LEFT, TOP = 720, 392, 100, 40  # the scene on the screen
EDITOR = (40, 28, 640, 212)
KEYS, KEY_HIGH, LOW = (("Ctrl", 50), ("Alt", 44), ("Space", 74)), 36, 316  # beside the icon, LOW is the middle of both
KEYS_AT, ICON_AT = 114, 466  # the left edge of the first key, the middle of the icon
EDGE = 24  # what the background reaches beyond the scene


def to_front(handle):
    """Bring a window to the front on Windows, even from the background."""
    u = ctypes.WinDLL("user32")
    for _ in range(10):
        u.keybd_event(0x87, 0, 0, 0)  # F24: whoever sent a key may bring a window to the front
        u.keybd_event(0x87, 0, 2, 0)
        u.SetForegroundWindow(ctypes.c_void_p(handle))
        time.sleep(0.2)
        if u.GetForegroundWindow() == handle:
            return True
    return False


def back(x, y, w, h, keys):
    """The background, over whatever else is open. Soft lights on dark blue."""
    import numpy as np
    from PySide6.QtCore import QRectF, Qt, QTimer
    from PySide6.QtGui import QColor, QFont, QImage, QPainter, QPen, QPixmap
    from PySide6.QtWidgets import QApplication, QLabel, QWidget

    app = QApplication([])
    screen = app.primaryScreen()
    ratio = screen.devicePixelRatio()
    edge = round(EDGE * ratio)
    wide, high = w + 2 * edge, h + 2 * edge
    u = (np.arange(wide)[None, :] - edge) / w
    v = (np.arange(high)[:, None] - edge) / h
    lean = np.clip(0.55 * u + 0.45 * v, 0, 1)[..., None]
    picture = (1 - lean) * np.array([19, 23, 54.0]) + lean * np.array([9, 11, 27.0])
    for cx, cy, reach, colour, strength in (
        (0.10, 0.02, 0.62, (92, 66, 226), 0.46),
        (0.98, 0.20, 0.55, (10, 150, 165), 0.36),
        (0.62, 1.12, 0.60, (190, 46, 132), 0.38),
        (0.02, 1.00, 0.45, (36, 92, 214), 0.26),
    ):
        far = np.sqrt((u - cx) ** 2 + ((v - cy) * h / w) ** 2) / reach
        light = (strength * np.exp(-2.6 * far**2))[..., None]
        picture = picture * (1 - light) + light * np.array(colour, "float64")
    rng = np.random.default_rng(7)
    picture = np.clip(picture + rng.random(picture.shape[:2])[..., None] - 0.5, 0, 255).round().astype("uint8")
    picture = np.ascontiguousarray(picture)
    image = QImage(picture.data, wide, high, 3 * wide, QImage.Format.Format_RGB888).copy()
    image.setDevicePixelRatio(ratio)
    label = QLabel(None, Qt.WindowType.FramelessWindowHint | Qt.WindowType.Tool)
    label.setPixmap(QPixmap.fromImage(image))
    label.setGeometry(round((x - edge) / ratio), round((y - edge) / ratio), round(wide / ratio), round(high / ratio))

    class Keys(QWidget):
        """The keys of the hotkey, bright while they are down."""

        def __init__(self):
            super().__init__(label)
            self.down, self.lit = set(), {name: 0.0 for name, _ in KEYS}
            self.setGeometry(EDGE + KEYS_AT - 14, EDGE + LOW - KEY_HIGH // 2 - 14, sum(k[1] + 8 for k in KEYS) + 20, KEY_HIGH + 30)
            clock = QTimer(self)
            clock.timeout.connect(self.step)
            clock.start(16)

        def step(self):
            before = dict(self.lit)
            for name in self.lit:
                self.lit[name] = min(1.0, self.lit[name] + 0.34) if name in self.down else max(0.0, self.lit[name] - 0.09)
            if before != self.lit:
                self.update()

        def paintEvent(self, _):
            q = QPainter(self)
            q.setRenderHint(QPainter.RenderHint.Antialiasing)
            font = QFont("Segoe UI" if WIN else "Inter")
            font.setPixelSize(14)
            font.setWeight(QFont.Weight.DemiBold)
            q.setFont(font)
            at = 14.0
            for name, wide in KEYS:
                on = self.lit[name]
                cap = QRectF(at, 14 + 2 * on, wide, KEY_HIGH)
                for ring in range(6, 0, -1):
                    q.setPen(Qt.PenStyle.NoPen)
                    q.setBrush(QColor(150, 170, 255, round(26 * on * (1 - ring / 8))))
                    q.drawRoundedRect(cap.adjusted(-2 * ring, -2 * ring, 2 * ring, 2 * ring), 8 + 2 * ring, 8 + 2 * ring)
                q.setBrush(QColor(0, 0, 0, 90))
                q.drawRoundedRect(QRectF(at, 17, wide, KEY_HIGH), 8, 8)
                mix = lambda a, b: QColor(*(round(u + (v - u) * on) for u, v in zip(a, b)))
                q.setBrush(mix((46, 50, 92), (246, 248, 255)))
                q.setPen(QPen(mix((118, 126, 178), (255, 255, 255)), 1))
                q.drawRoundedRect(cap.adjusted(0.5, 0.5, -0.5, -0.5), 8, 8)
                q.setPen(mix((224, 229, 250), (24, 28, 58)))
                q.drawText(cap, Qt.AlignmentFlag.AlignCenter, name)
                at += wide + 8

    if keys:
        caps = Keys()

        def listen():
            for line in sys.stdin:  # "down Ctrl", "up Ctrl"
                what, name = line.split()
                (caps.down.add if what == "down" else caps.down.discard)(name)

        threading.Thread(target=listen, daemon=True).start()
    label.show()
    app.processEvents()
    in_front = to_front(int(label.winId())) if WIN else True
    print("BACK", wide, high, ratio, in_front, flush=True)
    app.exec()


def grab(x, y, w, h, seconds, folder):
    """Pictures of the screen at an even pace, and when each was taken."""
    from concurrent.futures import ThreadPoolExecutor

    from PIL import ImageGrab

    if WIN:
        ctypes.WinDLL("user32").SetProcessDpiAwarenessContext(ctypes.c_void_p(-4))
    more = {"all_screens": True} if WIN else {}
    ImageGrab.grab(bbox=(x, y, x + w, y + h), **more)
    frames, begin = [], time.perf_counter()
    wall = time.time() - begin
    print("GRAB", flush=True)
    while (now := time.perf_counter()) < begin + seconds:
        frames.append((wall + now, ImageGrab.grab(bbox=(x, y, x + w, y + h), **more).convert("RGB")))
        time.sleep(max(0.0, begin + len(frames) / FPS - time.perf_counter()))
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    kept, last, times = [], None, []
    for at, picture in frames:
        raw = picture.tobytes()
        if raw != last:
            kept.append(picture)
            last = raw
        times.append((at, len(kept) - 1))
    with ThreadPoolExecutor(4) as pool:
        list(pool.map(lambda job: job[1].save(folder / f"{job[0]:04}.png", compress_level=3), enumerate(kept)))
    (folder / "times.json").write_text(json.dumps(times))
    print(f"GRABBED {len(frames)} in {frames[-1][0] - frames[0][0]:.1f} s, {len(kept)} differ, {frames[0][1].size}", flush=True)


if sys.argv[1] == "back":
    back(*map(int, sys.argv[2:6]), keys=sys.argv[6:] == ["keys"])
    sys.exit()
if sys.argv[1] == "grab":
    grab(*map(int, sys.argv[2:6]), float(sys.argv[6]), sys.argv[7])
    sys.exit()

# ------------------------------------------------------------------- the app

SCALE = float(sys.argv[2])
PARTS = sys.argv[3:] or ["film", "styles"]
OUT.mkdir(exist_ok=True)
if not WIN:
    os.environ["QT_SCALE_FACTOR"] = str(SCALE)
home = Path(tempfile.mkdtemp())
os.environ.setdefault("HF_HOME", str(Path.home() / ".cache" / "huggingface"))
if WIN:
    os.environ.update(APPDATA=str(home / "roaming"), LOCALAPPDATA=str(home / "local"))
    CONFIG = home / "roaming" / "ListenToMe" / "config.json"
    u32 = ctypes.WinDLL("user32", use_last_error=True)
    u32.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4))
else:
    os.environ.update(HOME=str(home), XDG_CONFIG_HOME=str(home / ".config"))
    CONFIG = home / ".config" / "listen-to-me" / "config.json"
CONFIG.parent.mkdir(parents=True)
CONFIG.write_text(json.dumps({
    "start_in_tray": True, "beep": False, "auto_update": False, "update_check_on_start": False,
    "history_enabled": False, "recording_retention_days": 1, "notifications": False,
    "model": os.environ.get("MODEL", "base"), "language": "en", "device": "cpu", "cpu_threads": int(os.environ.get("THREADS", "2")),
    "append_space": False,
    "overlay": {"style": os.environ.get("STYLE", "fancy"), "shape": os.environ.get("SHAPE", "card"),
                "size": "large", "live_preview": True, "show_preview": False},
}), encoding="utf-8")
sys.path.insert(0, os.environ.get("LTM_SRC") or str(ROOT / "src"))

if WIN:
    from ctypes import wintypes

    from pynput.keyboard import _win32 as pk

    MARK = 0x4C544D01  # on the keys pressed here: they stand for the user's keyboard

    class KI(ctypes.Structure):
        _fields_ = [("vk", wintypes.WORD), ("scan", wintypes.WORD), ("flags", wintypes.DWORD),
                    ("time", wintypes.DWORD), ("extra", ctypes.c_size_t), ("room", wintypes.DWORD * 2)]

    class IN(ctypes.Structure):
        _fields_ = [("type", ctypes.c_size_t), ("ki", KI)]

    convert = pk.Listener._convert

    def users_keys(self, code, msg, lpdata):
        got = convert(self, code, msg, lpdata)
        if got is not None and ctypes.cast(lpdata, self._LPKBDLLHOOKSTRUCT).contents.dwExtraInfo == MARK:
            return got[0] & ~self._INJECTED_FLAG, got[1]
        return got

    pk.Listener._convert = users_keys

import numpy as np  # noqa: E402

import listen_to_me.app as A  # noqa: E402

RATE = 16000


def heard(path):
    import av

    with av.open(str(path)) as box:
        to = av.AudioResampler(format="s16", layout="mono", rate=RATE)
        parts = [part.to_ndarray() for frame in box.decode(audio=0) for part in to.resample(frame)]
    return np.concatenate(parts, axis=1)[0].astype("float32") / 32768


_voice = heard(HERE.with_name("voice.ogg"))
_calm = np.random.default_rng(1).normal(scale=0.0004, size=RATE * 60).astype("float32")
SPEECH = _calm.copy()
BEFORE = 0.0  # the silence ahead of the first word is in the recording
SPEECH[int(BEFORE * RATE):][:len(_voice)] += 0.8 * _voice
SPOKEN = BEFORE + len(_voice) / RATE


class Voice(A.Recorder):
    """A microphone that hears the recorded sentence from the start of the take."""

    _since = 0.0

    def start(self, **_kw):
        self._stream, self._since = object(), time.monotonic()

    seconds = property(lambda self: time.monotonic() - self._since)

    def stop(self, ended=None):
        self._stream = None
        if ended is not None:
            ended()
        return SPEECH[:int(self.seconds * RATE)].copy()

    def snapshot(self, max_frames=None, start_frame=None):
        so_far = SPEECH[max(0, start_frame or 0):int(self.seconds * RATE)]
        return so_far[-max_frames:].copy() if max_frames else so_far.copy()


A.Recorder = Voice
A.resolve_input_device = lambda *a, **k: (None, None)
A._devices_outdated = lambda *a, **k: False
TODO, RESULTS, EVENTS = queue.Queue(), [], []
poll, set_state = A.App._poll, A.App._set_state


def drain(self):
    while not TODO.empty():
        fn, done = TODO.get()
        try:
            done.put((True, fn()))
        except Exception as exc:
            traceback.print_exc()
            done.put((False, exc))
    poll(self)


def noted(self, state, *args, **kw):
    EVENTS.append((time.time(), state))
    return set_state(self, state, *args, **kw)


A.App._poll, A.App._set_state = drain, noted
app = A.App()


def ui(fn):
    """The result of `fn`, run on the Qt main thread."""
    done = queue.Queue()
    TODO.put((fn, done))
    good, got = done.get(timeout=30)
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


def px(value):
    return round(value * SCALE)


def shot(name):
    from PIL import ImageGrab

    ImageGrab.grab(**({"all_screens": True} if WIN else {})).convert("RGB").save(OUT / f"{name}.png")


def start(*args):
    env = dict(os.environ, HOME=os.environ.get("REAL_HOME", str(home))) if not WIN else None
    process = subprocess.Popen([sys.executable, str(HERE), *map(str, args)], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True, env=env)
    print(" ", process.stdout.readline().strip(), flush=True)
    return process


def key(name, down):
    """Really press or let go of a key, and tell the scene."""
    if WIN:
        vk = {"Ctrl": 0xA2, "Alt": 0xA4, "Space": 0x20}[name]
        one = IN(1, KI(vk, u32.MapVirtualKeyW(vk, 0), 0 if down else 2, 0, MARK))
        assert u32.SendInput(1, ctypes.byref(one), 40) == 1, ctypes.get_last_error()
    else:
        subprocess.run(["xdotool", "keydown" if down else "keyup", {"Ctrl": "ctrl", "Alt": "alt", "Space": "space"}[name]], check=True)
    SCENE.stdin.write(f"{'down' if down else 'up'} {name}\n")
    SCENE.stdin.flush()


def press_hotkey():
    """Ctrl+Alt+Space, the way a hand does it."""
    for name, _ in KEYS:
        key(name, True)
        time.sleep(0.05)
    EVENTS.append((time.time(), "key"))
    time.sleep(0.4)
    for name, _ in reversed(KEYS):
        key(name, False)
        time.sleep(0.03)


def record(high, seconds, name):
    return start("grab", px(LEFT), px(TOP), px(WIDE), px(high), seconds, OUT / name)


def recorded(process):
    print(" ", process.stdout.read().strip(), flush=True)
    check("the pictures were taken", process.wait(120) == 0)


# ------------------------------------------------------------------ the editor

QUESTION = "How does it work?"


class Notepad:
    """Windows' own editor, with letters that can be read in a small picture."""

    def __init__(self):
        import winreg

        with winreg.CreateKey(winreg.HKEY_CURRENT_USER, r"Software\Microsoft\Notepad") as key:
            winreg.SetValueEx(key, "lfFaceName", 0, winreg.REG_SZ, "Segoe UI")
            for name, value in (("iPointSize", 170), ("lfWeight", 400), ("lfCharSet", 1), ("lfQuality", 5),
                                ("lfItalic", 0), ("lfPitchAndFamily", 34), ("fWrap", 1), ("StatusBar", 0)):
                winreg.SetValueEx(key, name, 0, winreg.REG_DWORD, value)
        self.process = subprocess.Popen(["notepad.exe"])
        check("the editor is there", wait(lambda: self.find(), 15))
        time.sleep(1.0)
        self.window = self.find()
        self.field = self.child()
        self.place()
        self.write(QUESTION + "\r\n")

    def find(self):
        return u32.FindWindowW("Notepad", None)

    def child(self):
        found = []
        kind = ctypes.WINFUNCTYPE(ctypes.c_bool, ctypes.c_void_p, ctypes.c_void_p)

        def one(handle, _):
            name = ctypes.create_unicode_buffer(80)
            u32.GetClassNameW(ctypes.c_void_p(handle), name, 80)
            found.append((name.value, handle))
            return True

        u32.EnumChildWindows(ctypes.c_void_p(self.window), kind(one), None)
        print("   in the editor:", [n for n, _ in found], flush=True)
        return next(h for n, h in found if n == "Edit" or n.startswith("RichEdit"))

    def place(self):
        x, y, w, h = (px(v) for v in EDITOR)
        x, y = x + px(LEFT), y + px(TOP)
        window, outer, frame = ctypes.c_void_p(self.window), (ctypes.c_long * 4)(), (ctypes.c_long * 4)()
        u32.SetWindowPos(window, None, x, y, w, h, 0x4)
        time.sleep(0.5)
        u32.GetWindowRect(window, ctypes.byref(outer))
        ctypes.WinDLL("dwmapi").DwmGetWindowAttribute(window, 9, ctypes.byref(frame), 16)
        a, b, c, d = (frame[i] - outer[i] for i in range(4))  # the invisible border
        u32.SetWindowPos(window, None, x - a, y - b, w + a - c, h + b - d, 0x4)
        time.sleep(0.5)
        ctypes.WinDLL("dwmapi").DwmGetWindowAttribute(window, 9, ctypes.byref(frame), 16)
        check("the editor stands in its place", [frame[0], frame[1], frame[2] - frame[0], frame[3] - frame[1]] == [x, y, w, h], list(frame))

    def write(self, text):
        field = ctypes.c_void_p(self.field)
        u32.SendMessageW(field, 0x0C, None, ctypes.c_wchar_p(text))
        u32.SendMessageW(field, 0xB1, len(text), len(text))

    def text(self):
        size = 4000
        said = ctypes.create_unicode_buffer(size)
        u32.SendMessageW(ctypes.c_void_p(self.field), 0x0D, size, said)
        return said.value

    def front(self):
        return to_front(self.window)

    def close(self):
        self.process.kill()


class Pad:
    """In its place on Linux, to try the script out."""

    CODE = """
import sys
from PySide6.QtGui import QFont, QTextCursor
from PySide6.QtWidgets import QApplication, QPlainTextEdit
app = QApplication([])
pad = QPlainTextEdit(); pad.setFont(QFont("Inter", 17)); pad.setWindowTitle("Untitled - Notepad")
pad.setPlainText(sys.argv[5] + chr(10)); pad.moveCursor(QTextCursor.MoveOperation.End)
pad.textChanged.connect(lambda: open(sys.argv[6], "w").write(pad.toPlainText()))
pad.setGeometry(*map(int, sys.argv[1:5])); pad.setStyleSheet("QPlainTextEdit { background: white; color: black }")
pad.show(); app.exec()
"""

    def __init__(self):
        x, y, w, h = EDITOR
        self.file = home / "pad.txt"
        self.process = subprocess.Popen([sys.executable, "-c", self.CODE, str(x + LEFT), str(y + TOP + 24), str(w), str(h - 24), QUESTION, str(self.file)])
        time.sleep(2)

    def text(self):
        return self.file.read_text() if self.file.exists() else ""

    def front(self):
        return subprocess.run(["xdotool", "search", "--name", "Untitled - Notepad", "windowactivate", "--sync"]).returncode == 0

    def close(self):
        self.process.kill()


# ------------------------------------------------------------------ the scenes


def away():
    if WIN:
        u32.SetCursorPos(*(int(v) - 3 for v in SCREEN))
    else:
        subprocess.run(["xdotool", "mousemove", "1910", "900"])


def film():
    """Somebody dictates into the editor: one take from the key to the text."""
    recorder, mic = app.recorder, app.overlay.win.mic
    # The model is loaded with a take that nobody sees.
    for _ in range(4):
        try:
            app.transcriber.ensure_loaded()
            break
        except Exception as exc:  # the hub may ask for patience
            print("   the model:", str(exc)[:200], flush=True)
            time.sleep(40)
    began = time.monotonic()
    said = app.transcriber.transcribe(SPEECH[:int((SPOKEN + 0.3) * RATE)])
    print(f"   the model needs {time.monotonic() - began:.1f} s for {SPOKEN:.1f} s: {said!r}", flush=True)
    editor = Notepad() if WIN else Pad()
    ui(lambda: app.overlay.win.move(LEFT + ICON_AT - app.overlay.win.width() // 2, TOP + LOW - app.overlay.win.height() // 2))
    away()
    check("the editor is in front", editor.front())
    time.sleep(1.0)
    shot("before")
    EVENTS.clear()
    camera = record(HIGH, SPOKEN + 11, "film")
    time.sleep(2.6)
    press_hotkey()
    check("the take runs", wait(lambda: app.state == "recording"))
    while recorder.seconds < SPOKEN + 1.0:
        time.sleep(0.02)
    live = ui(lambda: mic.caption.live)
    press_hotkey()
    check("it is transcribed", wait(lambda: "processing" in [name for _, name in EVENTS]))
    check("idle again", wait(lambda: app.state == "idle", 20), app.state)
    check("the live text ran along", live.endswith("stays on my computer."), live)
    recorded(camera)
    shot("after")
    text = editor.text()
    check("the text is in the editor", "My words appear right where the cursor is." in text, repr(text))
    (OUT / "film" / "events.json").write_text(json.dumps(sorted(EVENTS)))
    print("   ", [(round(at - EVENTS[0][0], 2), name) for at, name in sorted(EVENTS)], flush=True)
    editor.close()


KEPT = []


def styles():
    """All styles in all shapes side by side, as the previews in Settings play them."""
    from PySide6.QtCore import Qt
    from PySide6.QtWidgets import QGridLayout, QLabel, QWidget

    from listen_to_me.icon_shapes import ICON_SHAPES, icon_box
    from listen_to_me.icon_style_preview import Shown, TakePreview
    from listen_to_me.icon_styles import ICON_STYLES
    from listen_to_me.voice_mic_widget import VoiceMicWidget

    ui(lambda: app.overlay.set_visible(False))
    players = {}

    def build():
        w = QWidget(None, Qt.WindowType.FramelessWindowHint | Qt.WindowType.Tool | Qt.WindowType.WindowStaysOnTopHint)
        w.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        w.setStyleSheet("QLabel { color: #eef1fb; font-size: 15px; font-weight: 600 } QLabel#shape { color: #b9c0dc; font-weight: 400 }")
        grid = QGridLayout(w)
        grid.setContentsMargins(36, 20, 36, 20)
        grid.setHorizontalSpacing(34)
        grid.setVerticalSpacing(10)
        for c, (shape, name) in enumerate(ICON_SHAPES):
            head = QLabel(name)
            head.setObjectName("shape")
            grid.addWidget(head, 0, c + 1, Qt.AlignmentFlag.AlignCenter)
        for r, (style, name) in enumerate(ICON_STYLES):
            grid.addWidget(QLabel(name), r + 1, 0, Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
            for c, (shape, _) in enumerate(ICON_SHAPES):
                icon = VoiceMicWidget(w)
                icon.set_icon_style(style)
                icon.set_icon_shape(shape)
                icon.set_idle_words("Ctrl+Alt+Space")
                icon.setFixedSize(*icon_box(shape, 64))
                grid.addWidget(icon, r + 1, c + 1, Qt.AlignmentFlag.AlignCenter)
                player = TakePreview(w)
                player.shown = lambda: Shown(live=True, transcript=True, seconds=6.0)
                players.setdefault(shape, []).append((player, icon))
        w.setGeometry(LEFT, TOP, WIDE, HIGH)
        w.show()
        return w

    w = ui(build)
    KEPT.append((w, players))
    away()
    time.sleep(1.0)
    camera = record(HIGH, 9, "styles")
    time.sleep(0.5)

    def play(*shapes):
        ui(lambda: [player.play(icon) for shape in shapes for player, icon in players[shape]] and None)

    play("line")  # its words need a moment longer to run in
    time.sleep(0.3)
    play("round", "card")
    recorded(camera)
    shot("styles")
    ui(w.close)


def run():
    global SCREEN, SCENE
    try:
        wait(lambda: getattr(app, "overlay", None) is not None, 30)
        geometry = ui(lambda: app.overlay.win.screen().geometry())
        ratio = ui(lambda: app.overlay.win.devicePixelRatioF())
        SCREEN = geometry.width() * ratio, geometry.height() * ratio
        check("the screen is scaled", ratio == SCALE, (ratio, SCREEN))
        for part, keys in ((film, ["keys"]), (styles, [])):
            if part.__name__ in PARTS:
                SCENE = start("back", px(LEFT), px(TOP), px(WIDE), px(HIGH), *keys)
                time.sleep(1.5)
                part()
                SCENE.kill()
    except Exception:
        traceback.print_exc()
        RESULTS.append(False)
    print("RESULT", sum(RESULTS), "of", len(RESULTS), "passed", flush=True)
    os._exit(0 if RESULTS and all(RESULTS) else 1)


threading.Thread(target=run, daemon=True).start()
app.run()
