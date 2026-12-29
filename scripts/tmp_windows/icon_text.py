"""TEMPORARY (#581): the switch for the text in the wide icon and its speed on a real desktop.

The real app from source with its own windows. Only the microphone (synthetic
speech), the speech model and the place the text goes to are stand-ins. Usage:
icon_text.py <scale> [part ...] with SCREEN=<width>x<height>; on Windows the
scaling is the real one."""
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
SCALE = sys.argv[1] if len(sys.argv) > 1 else "1"
WIN = sys.platform == "win32"
SCREEN = os.environ.get("SCREEN") or "1920x1080"
if not (WIN and subprocess.run([sys.executable, str(Path(__file__).with_name("set_screen.py")), *SCREEN.split("x"), SCALE]).returncode == 0):
    os.environ["QT_SCALE_FACTOR"] = SCALE
    print("scaled by Qt alone", flush=True)
ROOT = Path(__file__).resolve().parents[2]
OUT = ROOT / "out"
OUT.mkdir(exist_ok=True)
START = {"style": "modern", "shape": "card"} if SCALE != "1" else {"style": "classic", "shape": "line"}

home = Path(tempfile.mkdtemp())
os.environ.update(APPDATA=str(home / "roaming"), LOCALAPPDATA=str(home / "local"))
if WIN:
    CONFIG = home / "roaming" / "ListenToMe" / "config.json"
    u32 = ctypes.WinDLL("user32", use_last_error=True)
else:
    os.environ.update(HOME=str(home), XDG_CONFIG_HOME=str(home / ".config"))
    CONFIG = home / ".config" / "listen-to-me" / "config.json"
CONFIG.parent.mkdir(parents=True)
CONFIG.write_text(json.dumps({
    "start_in_tray": True, "beep": False, "auto_update": False, "update_check_on_start": False,
    "history_enabled": False, "recording_retention_days": 1, "overlay": {**START, "live_preview": True, "preview_seconds": 3},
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
        return np.resize(SPEECH, int((time.monotonic() - self._since) * RATE))

    def snapshot(self, max_frames=None, **_kw):
        end = int((time.monotonic() - self._since) * RATE) % (len(SPEECH) - 4000) + 4000
        return SPEECH[end - (max_frames or 4000):end]


TEXT = ("Could you send me the notes from this morning? I would like to go through them before lunch, "
        "and then we can talk about the plan for next week with everybody else.")

GERMAN = ("Die Datenschutzgrundverordnung verpflichtet Verantwortliche außerdem, Verarbeitungstätigkeiten nachvollziehbar "
          "aufzuzeichnen, technische Schutzmaßnahmen regelmäßig weiterzuentwickeln und Aufsichtsbehörden unverzüglich über "
          "Sicherheitsverletzungen zu informieren, sobald es sie gibt.")


class Slow:
    """A speech model that needs a while and understands two and a half words per second."""

    backend, loaded, used = "faster-whisper", True, None

    def __init__(self, cfg):
        self.cfg = cfg

    def ensure_loaded(self, **_kw):
        pass

    def transcribe(self, *_a, **_kw):
        time.sleep(1.5)
        return TEXT if Slow.speaks else ""

    speaks = False

    def preview(self, _audio):
        words = TEXT.split()[:int(2.5 * app.recorder.seconds)]
        time.sleep(0.4)
        return " ".join(words) if Slow.speaks else None

    def unload(self):
        return "unloaded"

    def settings(self):
        return None


A.Recorder, A.create_transcriber = Talking, Slow
INSERTED = []
A.App._insert_transcript = lambda self, text: INSERTED.append(text)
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
        COST.setdefault(which + " at", []).append(a)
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


def ground(width=430, height=330):
    """A dark and a white field to put the icon on."""
    from PySide6.QtCore import Qt
    from PySide6.QtWidgets import QWidget

    fields = []
    for x, colour in ((0, "#17181c"), (width, "#ffffff")):
        w = QWidget(None, Qt.WindowType.FramelessWindowHint | Qt.WindowType.Tool)
        w.setStyleSheet(f"background: {colour}")
        w.setGeometry(x, 0, width, height)
        w.show()
        fields.append(w)
    return fields


def use(**overlay):
    def go():
        app.cfg["overlay"].update(overlay)
        app.apply_settings()

    ui(go)
    time.sleep(0.45)


def window():
    """The window of the icon as the system has it, in pixels of the screen."""
    if not WIN:
        return ui(lambda: rect(app.overlay.win))
    r = (ctypes.c_long * 4)()
    u32.GetWindowRect(ctypes.c_void_p(int(ui(lambda: int(app.overlay.win.winId())))), ctypes.byref(r))
    return list(r)


def film(seconds, box, into, every=0.25):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        into.append((ui(lambda: (app.overlay.bubble.isVisible(), app.overlay.bubble.geometry().getRect(), app.overlay.win.geometry().getRect())), grab(box)))
        time.sleep(every)


def sheet(frames, name, columns=4):
    from PIL import Image

    w, h = frames[0][1].size
    page = Image.new("RGB", (columns * w, -(-len(frames) // columns) * h), "#808080")
    for i, (_, im) in enumerate(frames):
        page.paste(im, (i % columns * w, i // columns * h))
    page.save(OUT / f"{name}_{SCALE}.png")


def apart(a, b):
    """Whether two boxes (x, y, width, height) have nothing in common."""
    return a[0] + a[2] <= b[0] or b[0] + b[2] <= a[0] or a[1] + a[3] <= b[1] or b[1] + b[3] <= a[1]


def quiet():
    """A whole dictation with an icon that keeps the text to itself."""
    mic, keep = app.overlay.win.mic, ui(lambda: ground(760, 560))
    ratio = ui(app.overlay.win.devicePixelRatioF)
    for shape, style, anchor in (("card", "fancy", "cursor"), ("line", "standard", "cursor"), ("line", "modern", "icon"), ("card", "classic", "icon")):
        name = f"{shape} {style} {anchor}"
        use(style=style, size="normal", shape=shape, preview_anchor=anchor, icon_transcript=False)
        ui(lambda: app.overlay.win.move(280, 330))
        pointer(200 * ratio, 90 * ratio)
        Slow.speaks = True
        INSERTED.clear()
        frames, box = [], [0, 0, round(700 * ratio), round(520 * ratio)]
        app.post("toggle", "mic")
        wait(lambda: app.state == "recording")
        film(6.0, box, frames, 0.6)
        check(f"{name}: no word of the take in the icon", ui(lambda: (mic.caption.live, mic.caption.wanted(mic.anim, True))) == ("", None))
        said = ui(lambda: app.overlay.bubble.isVisible())
        check(f"{name}: the bubble has them", said)
        app.post("toggle", "mic")
        film(0.9, box, frames, 0.4)
        check(f"{name}: idle again", wait(lambda: app.state == "idle", 6), app.state)
        time.sleep(0.3)
        check(f"{name}: the finished text is in the bubble alone", ui(lambda: (mic.shows_transcript, app.overlay.bubble.isVisible())) == (False, True))
        film(1.0, box, frames, 0.4)
        lies = [(b, w) for (seen, b, w), _im in frames if seen and not apart(b, w)]
        check(f"{name}: the bubble never lies on the icon", anchor == "cursor" or not lies, lies[:2])
        check(f"{name}: the text went out once", INSERTED == [TEXT], len(INSERTED))
        sheet(frames, f"quiet_{shape}_{style}_{anchor}", 4)
        ui(app.overlay._hide_bubble)
    Slow.speaks = False
    use(preview_anchor="icon", icon_transcript=True)
    ui(lambda: [w.close() for w in keep])


def flip():
    """The switch in the middle of a take: the words go from one to the other."""
    mic = app.overlay.win.mic
    use(style="modern", shape="line", preview_anchor="icon", icon_transcript=True)
    Slow.speaks = True
    app.post("toggle", "mic")
    wait(lambda: app.state == "recording")
    wait(lambda: mic.caption.live, 6)
    check("the words are in the icon, no bubble", ui(lambda: (bool(mic.caption.live), app.overlay.bubble.isVisible())) == (True, False))
    use(icon_transcript=False)
    check("switched off in a take, they leave the icon at once", ui(lambda: mic.caption.live) == "")
    check("and come to the bubble", wait(lambda: ui(lambda: app.overlay.bubble.isVisible()), 3))
    use(icon_transcript=True)
    check("switched on again, the bubble goes at once", not ui(lambda: app.overlay.bubble.isVisible()))
    check("and the words come back", wait(lambda: mic.caption.live, 3))
    app.post("toggle", "mic")
    wait(lambda: app.state == "idle", 8)
    Slow.speaks = False


def bubble():
    """The bubble beside a wide icon, in every corner of the screen."""
    from PySide6.QtGui import QGuiApplication

    free = ui(lambda: QGuiApplication.primaryScreen().availableGeometry().getRect())
    x0, y0, x1, y1 = free[0], free[1], free[0] + free[2], free[1] + free[3]
    for size in ("small", "large"):
        for shape in ("line", "card"):
            use(style="standard", size=size, shape=shape, preview_anchor="icon", icon_transcript=False)
            wide, high = ui(lambda: (app.overlay.win.width(), app.overlay.win.height()))
            for spot, (x, y) in {"left top": (x0, y0), "right top": (x1 - wide, y0), "left bottom": (x0, y1 - high), "right bottom": (x1 - wide, y1 - high), "middle": ((x0 + x1 - wide) // 2, (y0 + y1 - high) // 2)}.items():
                for long, text in ((False, "Please check the offer."), (True, TEXT)):
                    ui(lambda: app.overlay.win.move(x, y))
                    app.post("flash_text", text)
                    time.sleep(0.15)
                    b, w, seen = ui(lambda: (app.overlay.bubble.geometry().getRect(), app.overlay.win.geometry().getRect(), app.overlay.bubble.isVisible()))
                    good = seen and apart(b, w) and b[0] >= x0 and b[1] >= y0 and b[0] + b[2] <= x1 and b[1] + b[3] <= y1
                    check(f"{size} {shape} {spot} {'long' if long else 'short'}: beside the icon and on the screen", good, (b, w))
                    if long and size == "large" and shape == "card":
                        grab().save(OUT / f"bubble_{spot.replace(' ', '_')}_{SCALE}.png")
    use(size="normal", icon_transcript=True)
    ui(app.overlay._hide_bubble)
    ui(app.overlay.reset_position)


def pace():
    """How long a finished text runs, how even, and what it costs."""
    from PIL import Image

    mic, keep = app.overlay.win.mic, ui(ground)
    for style in ("standard", "fancy"):
        for shape in ("line", "card"):
            for speed in (100, 50, 300) if style == "standard" else (100,):
                use(style=style, shape=shape, size="normal", preview_anchor="icon", icon_transcript=True, icon_text_speed=speed)
                ui(lambda: app.overlay.win.move(60, 130))
                frames = []
                COST.clear()
                cpu, began = time.process_time(), time.perf_counter()
                app.post("flash_text", TEXT)
                wait(lambda: mic.shows_transcript)
                while mic.shows_transcript and time.perf_counter() - began < 60:
                    if style == "fancy" and len(frames) < 60:
                        frames.append((None, grab(ui(lambda: rect(app.overlay.win, 6)))))
                        time.sleep(0.4)
                    else:
                        time.sleep(0.05)
                span = time.perf_counter() - began
                times = COST.get("paint at", [])
                gaps = sorted(1000 * (b - a) for a, b in zip(times, times[1:]))
                n = max(1, len(times))
                ms = 1000 * (sum(COST.get("tick", [])) + sum(COST.get("paint", []))) / n
                print(f"   PACE {style:9} {shape:5} {speed:3d} % : {span:5.1f} s, {len(times) / span:3.0f} frames/s, gaps ms median {gaps[len(gaps) // 2]:.1f} 99 % {gaps[int(len(gaps) * .99)]:.1f} longest {gaps[-1]:.1f}, {ms:.2f} ms per frame, whole app {100 * (time.process_time() - cpu) / span:.1f} % of a core", flush=True)
                check(f"{style} {shape} {speed} %: ends by itself", span < 45, round(span, 1))
                if frames:
                    sheet(frames, f"pace_{style}_{shape}", 6)
    for shape in ("line", "card"):
        use(style="modern", shape=shape, size="normal", preview_anchor="icon", icon_transcript=True, icon_text_speed=100)
        ui(lambda: app.overlay.win.move(60, 130))
        frames, box, began = [], ui(lambda: rect(app.overlay.win, 6)), time.perf_counter()
        app.post("flash_text", GERMAN)
        wait(lambda: mic.shows_transcript)
        while mic.shows_transcript and time.perf_counter() - began < 60:
            frames.append((None, grab(box)))
            time.sleep(0.5)
        span = time.perf_counter() - began
        check(f"long German words, {shape}: over within about half a minute", 15 < span < 35, round(span, 1))
        sheet(frames, f"german_{shape}", 6)
    use(icon_text_speed=100)
    ui(lambda: [w.close() for w in keep])


def live():
    """A whole take with its text in the icon, spoken faster than it runs there."""
    mic, keep = app.overlay.win.mic, ui(ground)
    for style, shape, speed in (("modern", "line", 100), ("standard", "card", 100), ("fancy", "line", 300)):
        use(style=style, size="normal", shape=shape, preview_anchor="icon", icon_transcript=True, icon_text_speed=speed)
        ui(lambda: app.overlay.win.move(60, 130))
        Slow.speaks = True
        INSERTED.clear()
        COST.clear()
        frames, box, changes, late = [], ui(lambda: rect(app.overlay.win, 6)), [], []
        app.post("toggle", "mic")
        wait(lambda: app.state == "recording")
        began = time.monotonic()

        def look():
            layers = mic._look._words._layers
            flow = layers[-1].flows[-1] if layers and mic.caption.live else None
            if flow is None:
                return None
            seen = [w.text for w in flow._page.words if flow._in_sight(w)]
            return flow._changed, seen, mic.caption.live.split()

        while time.monotonic() - began < 14.0:
            got = ui(look)
            now = time.monotonic() - began
            if got and got[0] and (not changes or got[0] != changes[-1][1]):
                changes.append((round(now, 1), got[0]))
            if got and got[1]:
                late.append((round(now, 1), len(got[2]) - 1 - max((i for i, w in enumerate(got[2]) if w == got[1][-1]), default=-1)))
            if not frames or now - frames[-1][0] >= 0.4:
                frames.append((now, grab(box)))
            time.sleep(0.03)
        app.post("toggle", "mic")
        end = time.monotonic() + 5
        while time.monotonic() < end:
            frames.append((time.monotonic() - began, grab(box)))
            time.sleep(0.4)
        check(f"{style} {shape} {speed} %: a take ends with the finished text in the icon", ui(lambda: mic.shows_transcript), app.state)
        check(f"{style} {shape} {speed} %: the text went out once", INSERTED == [TEXT], len(INSERTED))
        times = COST.get("paint at", [])
        gaps = sorted(1000 * (b - a) for a, b in zip(times, times[1:]))
        print(f"   LIVE {style:9} {shape:5} {speed:3d} % : soft changes at {[at for at, _ in changes]}, words behind the voice {[n for _, n in late][::12]}, gaps ms median {gaps[len(gaps) // 2]:.1f} 99 % {gaps[int(len(gaps) * .99)]:.1f}", flush=True)
        sheet(frames, f"live_{style}_{shape}_{speed}", 6)
        wait(lambda: not mic.shows_transcript, 40)
    Slow.speaks = False
    use(icon_text_speed=100)
    ui(lambda: [w.close() for w in keep])


def late():
    """Two long phrases of a hosted engine right after each other: the first one is
    cut off at once, and the icon is not empty meanwhile."""
    mic, keep = app.overlay.win.mic, ui(ground)
    words = (TEXT + " After that my colleagues collect all comments on these new icons, send a final version out to our "
             "first customers, and decide on Thursday what is still missing before it goes live in January, unless somebody "
             "finds another mistake or two in one of those smaller details.").split()
    for shape in ("line", "card"):
        use(style="modern", size="normal", shape=shape, preview_anchor="icon", icon_transcript=True, icon_text_speed=100)
        ui(lambda: app.overlay.win.move(60, 130))
        box = ui(lambda: rect(app.overlay.win))
        wide, high = box[2] - box[0], box[3] - box[1]
        area = [box[0] + round(0.32 * wide), box[1] + round(0.2 * high), box[2] - round(0.08 * wide), box[3] - round(0.2 * high)]

        def ink(im):
            return sum(im.convert("L").histogram()[170:])

        app.post("toggle", "mic")
        wait(lambda: app.state == "recording")
        time.sleep(0.8)
        ui(lambda: mic.set_live_text(" ".join(words[:30])))
        time.sleep(0.5)
        full, frames, seen = ink(grab(area)), [], []
        ui(lambda: mic.set_live_text(" ".join(words[:58])))
        began = time.perf_counter()
        while time.perf_counter() - began < 2.4:
            im = grab(area)
            seen.append((time.perf_counter() - began, ink(im)))
            if not frames or seen[-1][0] - frames[-1][0] >= 0.1:
                frames.append((seen[-1][0], im))
        longest = since = 0.0
        for at, some in seen:
            since = since if some < 0.3 * full else at
            longest = max(longest, at - since)
        check(f"late phrases, {shape}: never empty for long", longest < 0.6, (round(longest, 2), full, len(seen)))
        sheet(frames, f"late_{shape}", 4)
        app.post("toggle", "mic")
        wait(lambda: app.state == "idle", 8)
        time.sleep(0.3)
    ui(lambda: [w.close() for w in keep])


def drag(x0, y0, x1, y1, leave=0):
    """Press, move, let go; `leave` pixels lower at the end."""
    steps = 14
    way = [(x0 + (x1 - x0) * i / steps, y0 + (y1 + leave - y0) * i / steps) for i in range(1, steps + 1)]
    pointer(x0, y0)
    if WIN:
        u32.mouse_event(2, 0, 0, 0, 0)
        for x, y in way:
            u32.SetCursorPos(int(x), int(y))
            time.sleep(0.03)
        u32.mouse_event(4, 0, 0, 0, 0)
    else:
        subprocess.run(["xdotool", "mousedown", "1"])
        for x, y in way:
            subprocess.run(["xdotool", "mousemove", str(int(x)), str(int(y))])
            time.sleep(0.02)
        subprocess.run(["xdotool", "mouseup", "1"])
    time.sleep(0.3)


def key(name):
    if WIN:
        code = {"Left": 0x25, "Right": 0x27, "space": 0x20}[name]
        extended = 0 if name == "space" else 1
        u32.keybd_event(code, 0, extended, 0)
        time.sleep(0.05)
        u32.keybd_event(code, 0, extended | 2, 0)
    else:
        subprocess.run(["xdotool", "key", name])
    time.sleep(0.25)


def settings():
    """The new row in the real Settings window, by mouse and keyboard."""
    from PySide6.QtWidgets import QPushButton

    use(style="fancy", size="normal", shape="round", preview_anchor="icon", icon_transcript=True, icon_text_speed=100)
    app.post("settings")
    check("Settings opens", wait(lambda: getattr(app, "_settings_window", None) is not None, 10))
    time.sleep(1.2)
    win = app._settings_window
    ui(lambda: win._show_page("Overlay"))
    time.sleep(0.5)
    ui(lambda: win.move(40, 0))
    time.sleep(0.8)
    row, styles, shapes = win.icon_text_row, win.icon_style_row, {b.value: b for b in win.icon_shape_row.tiles}
    icons = {tile.value: tile.icon for tile in styles.tiles}
    playing = styles.preview

    def middle(w):
        a = ui(lambda: rect(w))
        return (a[0] + a[2]) / 2, (a[1] + a[3]) / 2

    def handle(percent):
        """Where the handle of the slider is, on the screen."""
        left, top, right, bottom = ui(lambda: rect(row.slider))
        half = 8 * ui(row.devicePixelRatioF)
        return left + half + (percent - 50) / 250 * (right - left - 2 * half), (top + bottom) / 2

    def shot(name):
        grab(ui(lambda: rect(win.window()))).save(OUT / f"settings_{name}_{SCALE}.png")

    def values():
        return ui(lambda: (row.box.isChecked(), row.slider.value(), row.number.text()))

    def film_row(name, count=6, every=0.7):
        frames = []
        for _ in range(count):
            frames.append((None, grab(ui(lambda: rect(styles)))))
            time.sleep(every)
        sheet(frames, f"settings_{name}", 3)

    apply = next(b for b in win.window().findChildren(QPushButton) if b.text().replace("&", "") == "Apply")
    pointer(*middle(row.box), click=True)
    check("with Round a click on the box does nothing", values() == (True, 100, "1×"), values())
    shot("round")
    pointer(*middle(shapes["card"]), click=True)
    time.sleep(0.4)
    pointer(*middle(row.number))
    check("pointed at, the selected style plays", wait(lambda: playing.icon is icons["fancy"] and playing.icon.shows_transcript, 3))
    shot("card")
    film_row("card_1x")
    began = playing._began
    drag(*handle(100), *handle(300))
    check("the mouse drags the speed to its end", values() == (True, 300, "3×"), values())
    check("the preview runs on at that speed", (playing._began, playing.icon is icons["fancy"], icons["fancy"].caption.speed) == (began, True, 3.0),
          (playing._began - began, icons["fancy"].caption.speed))
    pointer(*middle(win.icon_size_combo))
    check("it comes to rest when the pointer leaves the row", ui(lambda: playing.icon) is None)
    key("Left")
    key("Left")
    check("two steps back by keyboard", values() == (True, 250, "2.5×"), values())
    check("and the preview plays with the keys", ui(lambda: playing.icon is icons["fancy"]))
    pointer(*middle(row.box), click=True)
    check("a click takes the text out", values() == (False, 250, "2.5×") and not ui(row.slider.isEnabled), values())
    time.sleep(1.5)
    check("the preview shows a take without a word", ui(lambda: (playing.icon.anim.mode, playing.icon.caption.live, playing.icon.shows_transcript)) == ("recording", "", False))
    shot("card_off")
    film_row("card_off", 3, 0.5)
    mic = app.overlay.win.mic
    check("the real icon waits for Apply", (mic.icon_shape, mic.tells_text, mic.caption.speed) == ("round", False, 1.0), (mic.icon_shape, mic.tells_text, mic.caption.speed))
    pointer(*middle(apply), click=True)
    time.sleep(0.8)
    stored = json.loads(CONFIG.read_text(encoding="utf-8")).get("overlay", {})
    stored = [stored.get(k) for k in ("shape", "icon_transcript", "icon_text_speed")]
    check("Apply saves the three", stored == ["card", False, 250], stored)
    check("and the real icon has them", (mic.icon_shape, mic.tells_text, mic.caption.speed) == ("card", False, 2.5), (mic.icon_shape, mic.tells_text, mic.caption.speed))
    pointer(*middle(row.box), click=True)
    key("space")
    check("the space key takes the text out", not values()[0], values())
    key("space")
    check("and puts it back in", values()[0], values())
    pointer(*middle(shapes["line"]), click=True)
    time.sleep(0.3)
    pointer(*middle(row.number))
    time.sleep(1.0)
    film_row("line_2.5x")
    pointer(*middle(apply), click=True)
    time.sleep(0.8)
    check("applied: one line with text", (mic.icon_shape, mic.tells_text, mic.caption.speed) == ("line", True, 2.5), (mic.icon_shape, mic.tells_text, mic.caption.speed))
    app.post("flash_text", TEXT)
    check("the finished text runs in the real icon", wait(lambda: mic.shows_transcript, 3))
    time.sleep(1.5)
    grab().save(OUT / f"settings_applied_{SCALE}.png")
    ui(lambda: win.done(0))
    use(icon_text_speed=100)



def run():
    try:
        wait(lambda: getattr(app, "overlay", None) is not None, 20)
        time.sleep(1.0)
        for part in (quiet, flip, bubble, pace, live, late, settings):
            if part.__name__ in sys.argv or len(sys.argv) < 3:
                part()
    except Exception:
        traceback.print_exc()
        RESULTS.append(False)
    print("RESULT", sum(RESULTS), "of", len(RESULTS), "passed", flush=True)
    os._exit(0 if RESULTS and all(RESULTS) else 1)


threading.Thread(target=run, daemon=True).start()
app.run()
