"""TEMPORARY (#534): what the runner can do — desktop, keyboard, audio."""
import ctypes, os, subprocess, sys, threading, time, traceback
from ctypes import wintypes
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
OUT = Path("out"); OUT.mkdir(exist_ok=True)
u32 = ctypes.WinDLL("user32", use_last_error=True)


def case(fn):
    print(f"\n===== {fn.__name__}", flush=True)
    try:
        fn()
    except Exception:
        traceback.print_exc()
    sys.stdout.flush()


def desktop():
    import platform
    print(platform.platform(), sys.version, os.cpu_count(), "cores")
    print("user", os.environ.get("USERNAME"), "session", os.environ.get("SESSIONNAME"))
    sid = wintypes.DWORD()
    ctypes.windll.kernel32.ProcessIdToSessionId(os.getpid(), ctypes.byref(sid))
    print("session id", sid.value, "console", ctypes.windll.kernel32.WTSGetActiveConsoleSessionId())
    print("screen", u32.GetSystemMetrics(0), u32.GetSystemMetrics(1))
    print("admin", ctypes.windll.shell32.IsUserAnAdmin())
    from PIL import ImageGrab
    img = ImageGrab.grab(); img.save(OUT / "desktop.png"); print("screenshot", img.size)
    print("tray", u32.FindWindowW("Shell_TrayWnd", None), "layout", hex(u32.GetKeyboardLayout(0)))
    print(subprocess.run(["tasklist"], capture_output=True, text=True).stdout.count("explorer.exe"), "explorer")


def keys():
    import winkeys as W
    field = subprocess.Popen([sys.executable, str(Path(__file__).parent / "field.py"), str(OUT / "f.txt"), "FIELD"])
    time.sleep(3)
    seen = []
    from pynput import keyboard
    lst = keyboard.Listener(on_press=lambda k, i: seen.append(("dn", str(k), i)), on_release=lambda k, i: seen.append(("up", str(k), i)))
    lst.start(); lst.wait()
    fired = []
    gh = keyboard.GlobalHotKeys({"<ctrl>+<alt>+<space>": lambda: fired.append("gh")}); gh.start(); gh.wait()
    print("focus", W.focus("FIELD"), W.foreground())
    W.type_text("hello"); time.sleep(.5)
    print("field:", (OUT / "f.txt").read_text())
    W.tap("ctrl+alt+space"); time.sleep(.5)
    print("events", seen); print("GlobalHotKeys fired by injected keys:", fired)
    from PIL import ImageGrab
    ImageGrab.grab().save(OUT / "field.png")
    lst.stop(); gh.stop(); field.terminate()
    n = subprocess.Popen(["notepad.exe"]); time.sleep(4)
    print("notepad", W.foreground(), [t for t in W.windows()])
    ImageGrab.grab().save(OUT / "notepad.png")
    n.terminate()


LIST = '''
import sounddevice as sd, ctypes
print("lib", sd._libname, sd.get_portaudio_version()[1])
for i, d in enumerate(sd.query_devices()):
    print(i, repr(d["name"]), sd.query_hostapis(d["hostapi"])["name"], d["max_input_channels"], d["max_output_channels"], d["default_samplerate"])
print("default", sd.default.device, [(a["name"], a["default_input_device"], a["default_output_device"]) for a in sd.query_hostapis()])
'''


def audio():
    here = os.path.abspath("portaudio/out/bin")
    for label, path in (("wheel DLL", os.environ["PATH"]), ("release DLL", here + os.pathsep + os.environ["PATH"])):
        print("--", label)
        r = subprocess.run([sys.executable, "-c", LIST], capture_output=True, text=True, env={**os.environ, "PATH": path})
        print(r.stdout, r.stderr[-1500:])
    sys.path.insert(0, "src")
    from listen_to_me import winmm
    print("winmm", winmm.recording_devices())


def speech():
    import winaudio as A
    A.say("The quick brown fox jumps over the lazy dog.", OUT / "fox.wav")
    print("fox.wav", (OUT / "fox.wav").stat().st_size)
    print("voices", A.voices())
    for e in A.endpoints():
        print("endpoint", e)
    print("defaults", A.defaults())
    code = '''
import sys, time, numpy as np, sounddevice as sd, soundfile
'''
    import numpy as np, sounddevice as sd
    data, rate = A.load(OUT / "fox.wav")
    devs = list(enumerate(sd.query_devices()))
    for out_hint, in_hint in (("CABLE Input", "CABLE Output"), ("Hi-Fi Cable Input", "Hi-Fi Cable Output")):
        outs = [i for i, d in devs if out_hint in d["name"] and d["max_output_channels"] and (("Hi-Fi" in d["name"]) == ("Hi-Fi" in out_hint))]
        ins = [i for i, d in devs if in_hint in d["name"] and d["max_input_channels"] and (("Hi-Fi" in d["name"]) == ("Hi-Fi" in in_hint))]
        print(out_hint, outs, in_hint, ins)
        if not outs or not ins:
            continue
        rec = []
        with sd.InputStream(device=ins[0], channels=1, samplerate=int(devs[ins[0]][1]["default_samplerate"]), callback=lambda b, *a: rec.append(b.copy())):
            time.sleep(.3)
            t = time.time(); A.play(OUT / "fox.wav", out_hint); print("played in", round(time.time() - t, 2))
            time.sleep(.3)
        x = np.concatenate(rec); print("recorded", len(x), "peak", float(abs(x).max()), "rms", float((x ** 2).mean() ** .5))


def unplug():
    import winaudio as A, sounddevice as sd
    from listen_to_me import winmm
    def names():
        sd._terminate(); sd._initialize()
        return [d["name"] for d in sd.query_devices() if d["max_input_channels"]]
    for hint in ("VB-Audio Virtual Cable", "Hi-Fi"):
        ids = A.pnp(hint)
        print(hint, "devices", ids)
        for i in ids:
            t = time.time(); print("disable", A.pnp_set(i, False), round(time.time() - t, 1), "s")
            time.sleep(1.5); print(" winmm", winmm.recording_devices()); print(" pa", names()); print(" defaults", A.defaults())
            t = time.time(); print("enable", A.pnp_set(i, True), round(time.time() - t, 1), "s")
            time.sleep(1.5); print(" winmm", winmm.recording_devices()); print(" pa", names()); print(" defaults", A.defaults())


def default_switch():
    import winaudio as A
    from listen_to_me import winmm
    for e in A.endpoints():
        if e["flow"] == "capture" and e["state"] == 1:
            print("set default", e["name"], A.set_default(e["id"])); time.sleep(.5)
            print(" ", A.defaults(), winmm.recording_devices())


for fn in (desktop, keys, audio, speech, unplug, default_switch):
    case(fn)
