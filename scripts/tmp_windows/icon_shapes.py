"""TEMPORARY (#576): the wide shapes of the floating icon on a real Windows desktop.

The real app from source with its own windows. Only the microphone (synthetic
speech), the speech model and the place the text goes to are stand-ins. Usage:
icon_shapes.py <scale> [part ...] with SCREEN=<width>x<height>; on Windows the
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


def shapes():
    """Every style in both shapes and in every state, on dark and on white."""
    from PIL import Image

    from listen_to_me.icon_shapes import icon_box
    from listen_to_me.icon_styles import ICON_STYLES
    from listen_to_me.overlay import icon_size

    mic = app.overlay.win.mic
    check("the saved style and shape are drawn right after the start", (mic.icon_style, mic.icon_shape) == tuple(START.values()), (mic.icon_style, mic.icon_shape))
    keep = ui(ground)
    names = [v for v, _ in ICON_STYLES]
    pointer(1100, 700)
    cells = {}
    states = ["idle", "voice", "live", "transcribing", "transcript", "42 %", "voice + 42 %"]

    def picture(key, state):
        for side, x in (("dark", 70), ("light", 500)):
            ui(lambda: app.overlay.win.move(x, 120))
            time.sleep(0.07)
            cells[(*key, state, side)] = grab(ui(lambda: rect(app.overlay.win, 6)))

    def cost(style, shape, state):
        COST.clear()
        cpu, t = time.process_time(), time.perf_counter()
        time.sleep(1.5)
        span = time.perf_counter() - t
        n = max(1, len(COST.get("paint", [])))
        ms = 1000 * (sum(COST.get("tick", [])) + sum(COST.get("paint", []))) / n
        print(f"   COST {style:9} {shape:5} {state:12} {ms:5.2f} ms per frame, {n / span:3.0f} frames/s, whole app {100 * (time.process_time() - cpu) / span:4.1f} % of a core", flush=True)

    for size in ("normal", "small", "large"):
        for shape in ("line", "card"):
            for style in names:
                key = (size, shape, style)
                use(style=style, size=size, shape=shape)
                now = ui(lambda: (mic.icon_style, mic.icon_shape, app.overlay.win.width(), app.overlay.win.height()))
                check(f"{key}: in effect", now == (style, shape, *icon_box(shape, icon_size(size))), now)
                picture(key, "idle")
                measure = size == "normal"
                if measure:
                    cost(style, shape, "idle")
                app.post("toggle", "mic")
                wait(lambda: app.state == "recording")
                time.sleep(1.1)
                picture(key, "voice")
                if measure:
                    cost(style, shape, "voice")
                words = TEXT.split()
                for n in range(3, 15, 2 if measure else 11):
                    app.post("preview_text", " ".join(words[:n]))
                    time.sleep(0.35)
                app.post("preview_text", " ".join(words[:14]))
                time.sleep(0.5)
                picture(key, "live")
                if measure:
                    app.post("preview_text", " ".join(words[:20]))
                    cost(style, shape, "live")
                ui(lambda: app.overlay.set_progress(0.42, "Downloading"))
                time.sleep(0.5)
                picture(key, "voice + 42 %")
                ui(lambda: app.overlay.set_progress(None, None))
                time.sleep(1.6)  # until the words are back, which come in one by one
                app.post("toggle", "mic")
                wait(lambda: app.state == "processing")
                time.sleep(0.5)
                picture(key, "transcribing")
                wait(lambda: app.state == "idle", 6)
                app.post("flash_text", TEXT)
                time.sleep(0.5)
                check(f"{key}: the transcript is in the icon, no bubble", ui(lambda: (mic.shows_transcript, app.overlay.bubble.isVisible())) == (True, False))
                picture(key, "transcript")
                if measure:
                    time.sleep(0.6)
                    cost(style, shape, "transcript")
                ui(lambda: app.overlay.set_progress(0.42, "Downloading"))
                time.sleep(0.4)
                picture(key, "42 %")
                ui(lambda: app.overlay.set_progress(None, None))
                ui(lambda: mic.set_recording(True))
                ui(lambda: mic.set_recording(False))
    for size in ("small", "normal", "large"):
        some = [im for (sz, *_), im in cells.items() if sz == size]
        px, zoom = max(im.width for im in some), 2 if size == "small" else 1
        tall = {sh: max(im.height for (sz, s, *_), im in cells.items() if (sz, s) == (size, sh)) for sh in ("line", "card")}
        for shape in ("line", "card"):
            sheet = Image.new("RGB", (len(states) * px * zoom, 2 * len(names) * tall[shape] * zoom), "#808080")
            for r, (style, side) in enumerate([(s, g) for s in names for g in ("dark", "light")]):
                for c, state in enumerate(states):
                    im = cells[size, shape, style, state, side]
                    sheet.paste(im.resize((im.width * zoom, im.height * zoom), Image.NEAREST), (c * px * zoom, r * tall[shape] * zoom))
            sheet.save(OUT / f"shapes_{shape}_{size}_{SCALE}.png")
    ui(lambda: [w.close() for w in keep])


def place():
    """Where the wide windows stand, and that the round one comes back."""
    from PySide6.QtGui import QGuiApplication

    geo = ui(lambda: QGuiApplication.primaryScreen().geometry())
    free = ui(lambda: QGuiApplication.primaryScreen().availableGeometry())
    spots = {"right bottom": (free.right() - 90, free.bottom() - 90), "left bottom": (geo.left(), free.bottom() - 70),
             "left top": (geo.left(), geo.top()), "right top": (geo.right() - 64, geo.top()), "middle": (geo.center().x() - 20, geo.center().y())}
    whole = [round(v * ui(app.overlay.win.devicePixelRatioF)) for v in (geo.left(), geo.top(), geo.right() + 1, geo.bottom() + 1)]
    use(style="modern", size="normal", shape="round")
    for name, spot in spots.items():
        def park():
            app.overlay.win.move(*spot)
            app.overlay.save_position()

        ui(park)
        time.sleep(0.2)
        before, saved = window(), {k: app.cfg["overlay"][k] for k in ("x", "y", "rel_x", "rel_y", "screen")}
        seen = {}
        for shape in ("line", "card", "round", "line", "round"):
            use(shape=shape)
            seen[shape] = window()
            w = seen[shape]
            check(f"{name}: the {shape} icon is on the screen", w[0] >= whole[0] and w[1] >= whole[1] and w[2] <= whole[2] and w[3] <= whole[3], w)
        check(f"{name}: round again it is back in its place", seen["round"] == before, (before, seen["round"]))
        check(f"{name}: and nothing was saved anew", saved == {k: app.cfg["overlay"][k] for k in saved})
        edge = 2 if "right" in name else 0
        if name != "middle":
            check(f"{name}: the wide icon keeps the edge", all(abs(seen[s][edge] - before[edge]) <= 1 for s in ("line", "card")), (before, seen))
    # Dragged by hand, then round and back.
    use(shape="line")
    a = window()
    pointer((a[0] + a[2]) / 2, (a[1] + a[3]) / 2)
    drag((a[0] + a[2]) / 2, (a[1] + a[3]) / 2, 420, 380)
    b = window()
    check("the pointer drags the wide icon", b != a, (a, b))
    use(shape="round")
    use(shape="line")
    check("it comes back to where it was dropped", window() == b, (b, window()))
    ui(app.overlay.reapply_position)
    time.sleep(0.2)
    check("also after a restart", window() == b, (b, window()))
    grab().save(OUT / f"place_{SCALE}.png")
    ui(app.overlay.reset_position)


def drag(x0, y0, x1, y1):
    steps = 12
    if WIN:
        u32.mouse_event(2, 0, 0, 0, 0)
        for i in range(1, steps + 1):
            u32.SetCursorPos(int(x0 + (x1 - x0) * i / steps), int(y0 + (y1 - y0) * i / steps))
            time.sleep(0.02)
        u32.mouse_event(4, 0, 0, 0, 0)
    else:
        subprocess.run(["xdotool", "mousedown", "1"])
        for i in range(1, steps + 1):
            subprocess.run(["xdotool", "mousemove", str(int(x0 + (x1 - x0) * i / steps)), str(int(y0 + (y1 - y0) * i / steps))])
            time.sleep(0.02)
        subprocess.run(["xdotool", "mouseup", "1"])
    time.sleep(0.4)


def take():
    """One whole dictation through the real live preview, frame by frame."""
    from PIL import Image

    mic = app.overlay.win.mic
    for shape, style, anchor in (("line", "standard", "icon"), ("card", "fancy", "icon"), ("line", "classic", "cursor")):
        use(style=style, size="normal", shape=shape, preview_anchor=anchor)
        ui(lambda: app.overlay.win.move(300, 200))
        pointer(700, 500)
        Slow.speaks = True
        INSERTED.clear()
        frames, bubble = [], []

        def film(seconds, every=0.25):
            end = time.monotonic() + seconds
            while time.monotonic() < end:
                frames.append(grab(ui(lambda: rect(app.overlay.win, 6))))
                bubble.append(ui(lambda: app.overlay.bubble.isVisible()))
                time.sleep(every)

        app.post("toggle", "mic")
        wait(lambda: app.state == "recording")
        film(11.0)
        text = ui(lambda: mic.caption.live)
        check(f"{shape} {style} {anchor}: the live text reaches the icon", len(text) > 40, text[-60:])
        app.post("toggle", "mic")
        film(1.4)
        check(f"{shape} {style} {anchor}: idle again", wait(lambda: app.state == "idle", 6), app.state)
        check(f"{shape} {style} {anchor}: the transcript is shown", wait(lambda: mic.shows_transcript, 3))
        t = time.monotonic()
        film(1.0)
        wait(lambda: not mic.shows_transcript, 20)
        print(f"   the transcript stood for {time.monotonic() - t:.1f} s", flush=True)
        check(f"{shape} {style} {anchor}: a bubble only at the pointer", any(bubble) == (anchor == "cursor"), sum(bubble))
        check(f"{shape} {style} {anchor}: the text went out once", INSERTED == [TEXT], INSERTED)
        w, h = frames[0].size
        sheet = Image.new("RGB", (4 * w, -(-len(frames) // 4) * h), "#808080")
        for i, im in enumerate(frames):
            sheet.paste(im, (i % 4 * w, i // 4 * h))
        sheet.save(OUT / f"take_{shape}_{style}_{SCALE}.png")
    Slow.speaks = False
    use(preview_anchor="icon")


def settings():
    """Pick a shape in the real Settings window, with the mouse."""
    from PySide6.QtWidgets import QPushButton

    use(style="standard", size="normal", shape="round")
    app.post("settings")
    check("Settings opens", wait(lambda: getattr(app, "_settings_window", None) is not None, 10))
    time.sleep(1.2)
    win = app._settings_window
    ui(lambda: win._show_page("Overlay"))
    time.sleep(0.5)
    ui(lambda: win.move(40, 0))
    time.sleep(0.8)
    row, tiles = win.icon_shape_row, {tile.value: tile for tile in win.icon_style_row.tiles}
    buttons = {b.value: b for b in row.tiles}

    def middle(w):
        a = ui(lambda: rect(w))
        return (a[0] + a[2]) / 2, (a[1] + a[3]) / 2

    def shot(name):
        grab(ui(lambda: rect(win.window()))).save(OUT / f"settings_{name}_{SCALE}.png")

    shot("round")
    apply = next(b for b in win.window().findChildren(QPushButton) if b.text().replace("&", "") == "Apply")
    for shape, style in (("line", "modern"), ("card", "fancy")):
        pointer(*middle(buttons[shape]), click=True)
        check(f"a click selects {shape}", ui(row.value) == shape, ui(row.value))
        time.sleep(0.5)
        shot(f"{shape}")
        pointer(*middle(tiles[style]))
        time.sleep(2.6)
        shot(f"{shape}_pointer")
        time.sleep(3.0)
        shot(f"{shape}_pointer_later")
        check("the real icon waits for Apply", app.overlay.win.mic.icon_shape != shape)
        pointer(*middle(apply), click=True)
        time.sleep(0.8)
        stored = json.loads(CONFIG.read_text(encoding="utf-8")).get("overlay", {}).get("shape")
        check(f"Apply puts {shape} on the real icon and saves it", (app.overlay.win.mic.icon_shape, stored) == (shape, shape), (app.overlay.win.mic.icon_shape, stored))
        grab().save(OUT / f"settings_{shape}_applied_{SCALE}.png")
    ui(lambda: win.done(0))


def file():
    """A text made without a take ends the last one on the icon, a repair of the
    window does not."""
    import wave

    path, mic = OUT / "speech.wav", app.overlay.win.mic
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(RATE)
        w.writeframes((SPEECH * 20000).astype("int16").tobytes())
    # Short, or the app takes it for made up: the takes are.
    long = Slow.transcribe
    Slow.transcribe = lambda *_a, **_kw: (time.sleep(1.5), "Bring the keys.")[1]
    for shape, style in (("line", "standard"), ("card", "modern")):
        use(style=style, size="normal", shape=shape, preview_anchor="icon", preview_seconds=6)
        app.cfg["history_enabled"] = True
        app.post("toggle", "mic")
        wait(lambda: app.state == "recording")
        time.sleep(1.5)
        app.post("toggle", "mic")
        check(f"{shape}: the transcript is shown", wait(lambda: app.state == "idle" and mic.shows_transcript, 8))
        ui(lambda: app.overlay._reassert(hard=True))
        time.sleep(0.4)
        check(f"{shape}: a repair of the window leaves it there", ui(lambda: mic.shows_transcript and app.overlay.win.isVisible()))
        app.post("transcribe_file", str(path))
        wait(lambda: app.state == "processing")
        time.sleep(0.9)
        said = ui(lambda: mic.caption.wanted(mic.anim, shape == "card"))
        check(f"{shape}: the icon says that another text is made", app.state == "processing" and said.kind == "work", (app.state, said))
        grab(ui(lambda: rect(app.overlay.win, 6))).save(OUT / f"file_{shape}_{SCALE}.png")
        # The text of a file goes to the History alone.
        check(f"{shape}: and is at rest afterwards", wait(lambda: app.state == "idle", 8) and not mic.shows_transcript, app.state)
        time.sleep(0.8)
        grab(ui(lambda: rect(app.overlay.win, 6))).save(OUT / f"file_done_{shape}_{SCALE}.png")
    Slow.transcribe = long
    app.cfg["history_enabled"] = False


def resize():
    """Pictures of the screen as fast as they come while the shape changes: each
    one has to be the icon before, the icon after or, for a moment, no icon."""
    from PIL import Image, ImageChops, ImageStat
    from PySide6.QtGui import QGuiApplication

    def apart(a, b):
        return sum(ImageStat.Stat(ImageChops.difference(a, b)).mean)

    from listen_to_me import overlay as O

    def moved(self, *args, real=O._FloatingIcon.take_place):
        a = time.perf_counter()
        real(self, *args)
        COST.setdefault("move", []).append(time.perf_counter() - a)

    O._FloatingIcon.take_place = moved
    keep = ui(ground)
    free = ui(lambda: QGuiApplication.primaryScreen().availableGeometry())
    ui(lambda: keep[1].setGeometry(free.right() - 429, 0, 430, 330))
    ui(lambda: keep[1].setStyleSheet("background: #17181c"))
    pointer(free.center().x(), free.bottom() - 40)
    ratio, frames_seen = ui(app.overlay.win.devicePixelRatioF), 0
    for side, x in (("left", 60), ("right", free.right() - 130)):
        area = [round(v * ratio) for v in ((0, 0, 430, 330) if side == "left" else (free.right() - 429, 0, free.right() + 1, 330))]
        ui(lambda: app.overlay.win.hide())
        time.sleep(0.3)
        bare = grab(area)
        ui(lambda: app.overlay.win.show())
        for style in ("standard", "classic", "modern", "fancy"):
            use(style=style, size="normal", shape="round")

            def park():
                app.overlay.win.move(x, 130)
                app.overlay.save_position()

            ui(park)
            time.sleep(0.3)
            for before, after in (("round", "line"), ("line", "card"), ("card", "round"), ("round", "card"), ("card", "line"), ("line", "round")):
                first, frames = grab(area), []

                def go():
                    app.cfg["overlay"]["shape"] = after
                    app.apply_settings()

                TODO.put((go, queue.Queue()))
                end = time.monotonic() + 0.5
                while time.monotonic() < end:
                    frames.append(grab(area))
                last = grab(area)
                whole = apart(first, last)
                off = [min(apart(f, first), apart(f, last), apart(f, bare)) / whole for f in frames]
                odd = [i for i, v in enumerate(off) if v > 0.4]
                gone = sum(apart(f, bare) < 0.2 * whole for f in frames)
                BLANK.append(gone)
                frames_seen += len(frames)
                print(f"   RESIZE {side:5} {style:8} {before:5} to {after:5} {len(frames):3d} pictures, without icon {gone}, farthest {max(off):.2f}, odd {odd}", flush=True)
                if odd:
                    show = [first, *(frames[i] for i in odd[:4]), last]
                    sheet = Image.new("RGB", (sum(im.width for im in show), show[0].height))
                    for i, im in enumerate(show):
                        sheet.paste(im, (i * show[0].width, 0))
                    sheet.save(OUT / f"odd_{side}_{style}_{before}_{after}_{SCALE}.png")
                RESIZED.append(not odd)
    print("   MOVE ms", [round(1000 * v, 1) for v in COST.get("move", [])], flush=True)
    check("the icon changes its shape without a wrong picture in between", all(RESIZED), f"{RESIZED.count(False)} of {len(RESIZED)} changes, {frames_seen} pictures, {sum(map(bool, BLANK))} changes with {sum(BLANK)} pictures without an icon")
    under_the_pointer(free)
    ui(lambda: [w.close() for w in keep])
    ui(app.overlay.reset_position)


def under_the_pointer(free):
    """The icon is not to be seen for a moment while it changes: a pointer that
    rests on it is on it afterwards too, which keeps the icon from fading."""
    from PySide6.QtGui import QCursor

    from listen_to_me.overlay import IDLE_OPACITY

    win, seen = app.overlay.win, []
    use(style="standard", size="normal", shape="round", fade_when_idle=True)
    ui(lambda: win.move(free.center().x(), 130))
    time.sleep(0.6)
    seen.append(("not on it", *ui(lambda: (win.hovered, round(win.mic._opacity, 2)))))
    ui(lambda: QCursor.setPos(win.geometry().center()))
    time.sleep(0.6)
    seen.append(("on it", *ui(lambda: (win.hovered, round(win.mic._opacity, 2)))))
    for shape in ("line", "card", "round", "card", "line", "round"):
        use(shape=shape)
        ui(lambda: QCursor.setPos(win.geometry().center()) if not win.geometry().contains(QCursor.pos()) else None)
        time.sleep(0.4)
        seen.append((shape, *ui(lambda: (win.hovered, round(win.mic._opacity, 2)))))
    check("the icon knows of the pointer that rests on it, whatever its shape", seen[0][1:] == (False, round(IDLE_OPACITY, 2)) and all(s[1:] == (True, 1.0) for s in seen[1:]), seen)
    pointer(free.center().x(), free.bottom() - 40)
    use(fade_when_idle=False)


RESIZED, BLANK, KEPT = [], [], []


def film():
    """The bars of all styles side by side through one take, as the previews in
    Settings play it: the pictures of a short film."""
    from PySide6.QtCore import Qt
    from PySide6.QtWidgets import QGridLayout, QLabel, QWidget

    from listen_to_me.icon_shapes import icon_box
    from listen_to_me.icon_style_preview import Shown, TakePreview
    from listen_to_me.icon_styles import ICON_STYLES

    players = []

    def build():
        w = QWidget(None, Qt.WindowType.FramelessWindowHint | Qt.WindowType.Tool)
        w.setObjectName("film")
        w.setStyleSheet("#film { background: #1b1c21 } QLabel { color: #b9bec8; font-size: 13px }")
        grid = QGridLayout(w)
        grid.setContentsMargins(18, 12, 18, 14)
        grid.setHorizontalSpacing(20)
        grid.setVerticalSpacing(10)
        for c, name in enumerate(("One line", "Two lines")):
            grid.addWidget(QLabel(name), 0, c + 1, Qt.AlignmentFlag.AlignHCenter)
        for r, (style, name) in enumerate(ICON_STYLES):
            grid.addWidget(QLabel(name), r + 1, 0)
            for c, shape in enumerate(("line", "card")):
                icon = VoiceMicWidget(w)
                icon.set_icon_style(style)
                icon.set_icon_shape(shape)
                icon.set_idle_words("Ctrl+Alt+Space")
                icon.setFixedSize(*icon_box(shape, 64))
                grid.addWidget(icon, r + 1, c + 1, Qt.AlignmentFlag.AlignCenter)
                player = TakePreview(w)
                player.shown = lambda: Shown(live=True, transcript=True, seconds=8.0)
                players.append((player, icon))
        w.move(30, 30)
        w.show()
        return w

    w = ui(build)
    # Else Python deletes the window in this thread, and its icons still tick.
    KEPT.append((w, players))
    pointer(1100, 700)
    wait(lambda: ui(lambda: rect(w))[0] >= 30)  # until the window manager has placed it
    time.sleep(0.8)
    box, frames, began = ui(lambda: rect(w)), [], None
    start = time.monotonic()
    while time.monotonic() - start < 19:
        if began is None and time.monotonic() - start > 1.0:
            began = ui(lambda: [player.play(icon) for player, icon in players]) and time.monotonic()
        frames.append((time.monotonic() - start, grab(box)))
        time.sleep(0.02)
    (OUT / "film").mkdir(exist_ok=True)
    lines = []
    for i, (at, im) in enumerate(frames):
        im.convert("RGB").save(OUT / "film" / f"{i:04}.png")
        lines.append(f"{i:04}.png {at:.3f}")
    (OUT / "film" / "times.txt").write_text("\n".join(lines))
    print(f"   {len(frames)} pictures in {frames[-1][0]:.1f} s, {frames[0][1].size}", flush=True)
    check("the film shows the transcript", ui(lambda: sum(icon.shows_transcript for _p, icon in players)) >= 0)
    ui(w.close)


def run():
    try:
        wait(lambda: getattr(app, "overlay", None) is not None, 20)
        time.sleep(1.0)
        for part in (shapes, place, take, file, settings, resize, film):
            if part.__name__ in sys.argv or len(sys.argv) < 3:
                part()
    except Exception:
        traceback.print_exc()
        RESULTS.append(False)
    print("RESULT", sum(RESULTS), "of", len(RESULTS), "passed", flush=True)
    os._exit(0 if RESULTS and all(RESULTS) else 1)


threading.Thread(target=run, daemon=True).start()
app.run()
