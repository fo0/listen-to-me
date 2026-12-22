"""TEMPORARY (#534): the exe as released, no launcher, no patch. In hold mode
its listener takes synthesized keys too, so SendInput can drive it."""
import json, subprocess, sys, time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
sys.stdout.reconfigure(encoding="utf-8", errors="replace")
import psutil  # noqa: E402
import winaudio as A, winkeys as K, rig  # noqa: E402
from lane_dictation import promote  # noqa: E402
from lane_known import partials  # noqa: E402
from lane_misc import user_start  # noqa: E402
from slowproxy import Slow  # noqa: E402

print(A.set_default_by("CABLE Output"), A.set_default_by("CABLE Input", "render"), A.defaults())
r = rig.Rig("exe", exe=Path(sys.argv[1]).resolve())


def wait_log(text, timeout):
    end = time.time() + timeout
    while time.time() < end:
        if text in r.log():
            return True
        time.sleep(.3)
    return False


def take(hk, wav, cable, timeout):
    r.field(); r.clear(); n = len(r.hist()); r.logpos = r.logfile.stat().st_size; h = rig.Hold(hk); time.sleep(1.2); A.play(rig.speech(wav), cable); time.sleep(.4); h.release(); t = time.time()
    while time.time() - t < timeout and len(r.hist()) == n:
        time.sleep(.3)
    time.sleep(1.2); return r.text(), r.hist()[-1:], round(time.time() - t, 1)


def show(name, ok, why):
    print(f"### {'PASS' if ok else 'FAIL'} | exe | {name} | {why}", flush=True)
    rig.summary(f"- {'PASS' if ok else 'FAIL'} | exe | {name}")


r.write_cfg(hotkey_mode="hold", system_audio={"hotkey": "<f11>", "hotkey_mode": "hold"}); t = time.time(); r.proc = r.spawn(); up = wait_log("started (hotkey", 120); show("X1 starts", up, f"{time.time() - t:.1f} s")
a = take("f9", "fox", "CABLE Input", 180); show("X2 microphone take, model downloaded by the exe", "fox" in a[0].lower(), a)
first = [x for x in r.log().splitlines() if "PortAudio" in x or "loopback" in x.lower()]
b = take("f9", "meeting", "CABLE Input", 60); show("X3 second take", "meeting" in b[0].lower(), b)
c = take("f11", "report", "Hi-Fi Cable Input", 60); line = [x for x in r.log().splitlines() if "auto-selected" in x]
if "report" not in c[0].lower():
    c = take("f11", "report", "CABLE Input", 60)
show("X4 system audio through the bundled DLL", "report" in c[0].lower() and "[Loopback]" in str(line), (c, line))
i = A.pnp("VB-Audio Virtual Cable")[0]; print(A.pnp_set(i, False)); time.sleep(1.5); d = take("f9", "fox", "Hi-Fi Cable Input", 60); show("X5 default microphone unplugged", "fox" in d[0].lower(), (d, [x for x in r.log().splitlines() if "re-scan" in x])); print(A.pnp_set(i, True)); time.sleep(1.5); A.set_default_by("CABLE Output")
e = take("f9", "meeting", "CABLE Input", 60); show("X6 and back", "meeting" in e[0].lower(), e)


def pids():
    return [q.pid for q in psutil.process_iter(["name"]) if q.info["name"] == "ListenToMe.exe"]


def second(label):
    """The user starts the exe again with a maximized window in front."""
    h = K.find("FIELD", r.fieldproc.pid); K.maximize(h); K.focus(h); time.sleep(.6); n = len(pids()); user_start(r, r.exe); t = time.time()
    while time.time() - t < 40 and not (K.foreground()[1] == "Listen To Me" and len(pids()) == n and time.time() - t > 4):
        time.sleep(.3)
    time.sleep(1); f = K.foreground(); w = K.find("Listen To Me"); seen = [(round(time.time() - t, 1), bool(K.u32.IsIconic(f[0])), f[0] == w)]
    while K.u32.IsIconic(w) and time.time() - t < 15:
        time.sleep(.2)
    seen.append((round(time.time() - t, 1), bool(K.u32.IsIconic(f[0])))); print("   iconic:", seen); out = {"front": f[1], "program": K.image(f[2]), "on top": K.image(K.pid_at(960, 540)), "minimized": bool(w and K.u32.IsIconic(w)), "maximized": bool(w and K.u32.IsZoomed(w)), "after s": round(time.time() - t, 1), "processes": (n, len(pids()))}
    r.shot("x7-" + label.replace(" ", "-")); K.maximize(h, False); return w, out


def in_front(o):
    return o["front"] == "Listen To Me" and o["program"] == "ListenToMe.exe" and not o["minimized"] and o["processes"][0] == o["processes"][1]


try:
    r.field(); w, o = second("no window open"); show("X7 the user starts the exe again, no window open: in front with the keyboard", in_front(o), o)
    w, o = second("window behind"); show("X7b window behind", in_front(o), o)
    K.u32.ShowWindow(w, 6); time.sleep(.6); w, o = second("window minimized"); show("X7c window minimized", in_front(o) and not o["maximized"], o)
    K.u32.ShowWindow(w, 3); time.sleep(.6); K.u32.ShowWindow(w, 6); time.sleep(.6); w, o = second("maximized then minimized"); show("X7d maximized, then minimized: back maximized", in_front(o) and o["maximized"], o)
    K.u32.PostMessageW(w, 0x10, 0, 0); time.sleep(1)
except Exception as exc:
    show("X7 second start", False, repr(exc))


def tray_click(word):
    """The tray icon's menu of the exe, found by name on the screen."""
    icon = max(K.uia("^Listen To Me", "^Shell_TrayWnd$"), key=lambda e: e[0]); K.click(*icon[:2], "right"); time.sleep(1); r.shot("x-menu"); e = [x for x in K.uia("^" + word, pids=pids()) if x[3] == "MenuItem"]; K.click(*e[0][:2]); return icon, e[0]


try:
    promote(r); time.sleep(3); r.field(); r.clear(); r.logpos = r.logfile.stat().st_size; n = len(r.hist()); a1 = tray_click("Start recording"); time.sleep(.5); f1 = K.fronts(2); A.play(rig.speech("fox")); time.sleep(.3); a2 = tray_click("Stop recording"); f2 = K.fronts(8); wait_log("inserted", 30); time.sleep(1); lines = [x[-110:] for x in r.log().splitlines() if "insert" in x]
    show("X9 tray menu of the exe: Start, Stop, the text is in the field", "lazy" in r.text().lower() and len(r.hist()) == n + 1 and f1[-1][1] == f2[-1][1] == "FIELD", (r.text(), f1, f2, lines, a1, a2))
except Exception as exc:
    r.shot("x9-error"); show("X9 tray menu of the exe", False, (repr(exc), K.uia(".", "^Shell_TrayWnd$")[-14:]))
print(r.logfile.read_text(encoding="utf-8", errors="replace")[-6000:]); print(first)
subprocess.run(["taskkill", "/F", "/T", "/PID", str(r.proc.pid)], capture_output=True); r.proc = None; r.close(); time.sleep(2)
r = rig.Rig("exe Jürgen Müßig", exe=r.exe); tmp = r.dir / "Temp ö"; tmp.mkdir(exist_ok=True)
r.env_extra = {"HF_HOME": str(r.dir / "hf ä"), "TEMP": str(tmp), "TMP": str(tmp)}
r.write_cfg(hotkey_mode="hold"); r.proc = r.spawn(); up = wait_log("started (hotkey", 120); f = take("f9", "fox", "CABLE Input", 180)
if "lazy" not in f[0].lower():
    f = (f, take("f9", "fox", "CABLE Input", 60)); f = f[1] if "lazy" in f[1][0].lower() else f
show("X8 user name with umlauts: temp folder, model cache, config", up and "lazy" in str(f[0]).lower(), (f, [x.name for x in tmp.iterdir()]))
print(r.logfile.read_text(encoding="utf-8", errors="replace")[-3000:])
subprocess.run(["taskkill", "/F", "/T", "/PID", str(r.proc.pid)], capture_output=True); r.proc = None; r.close()


# ---- Quit from the tray menu while the model comes in slowly
r = rig.Rig("exe-quit", exe=r.exe); tmp = r.dir / "temp"; tmp.mkdir(exist_ok=True); hf = r.dir / "hf"; px = Slow(); r.env_extra = {**px.env(hf), "TEMP": str(tmp), "TMP": str(tmp)}
try:
    r.write_cfg(hotkey_mode="hold", model="large-v3"); r.proc = r.spawn(); up = wait_log("started (hotkey", 120); r.field(); h = rig.Hold("f9"); time.sleep(1.2); A.play(rig.speech("fox")); h.release(); t = time.time()
    while time.time() - t < 60 and sum(partials(hf).values()) < 40:
        time.sleep(.5)
    before = partials(hf); mei = [x.name for x in tmp.iterdir()]; promote(r); time.sleep(3); q = tray_click("Quit"); time.sleep(1.2); r.shot("x10-question"); b = [x for x in K.uia("^Quit$", pids=pids()) if x[3] == "Button"]; t = time.time()
    if b:
        K.click(*b[0][:2])
    g = r.gone(20); took = round(time.time() - t, 1); time.sleep(1); left = [x.name for x in tmp.iterdir()]
    show("X10 Quit in the tray menu while a dictation's model downloads: process and _MEI folder gone, exit code 0", up and bool(before) and g and took < 6 and r.proc.returncode == 0 and not [x for x in left if x.startswith("_MEI")], (before, "question" if b else "no question", took, r.proc.returncode, mei, left, f"{px.bytes >> 20} MB"))
    r.logpos = r.logfile.stat().st_size; t = time.time(); r.proc = r.spawn(); up = wait_log("started (hotkey", 60); show("X11 a start right afterwards works", up and r.alive(), f"{time.time() - t:.1f} s"); time.sleep(1); promote(r); time.sleep(2); tray_click("Quit"); t = time.time(); show("X12 Quit without a download", r.gone(15) and r.proc.returncode == 0, (round(time.time() - t, 1), r.proc.returncode))
except Exception as exc:
    r.shot("x10-error"); show("X10 Quit in the tray menu during a model download", False, repr(exc))
print(r.logfile.read_text(encoding="utf-8", errors="replace")[-3000:]); px.close()
subprocess.run(["taskkill", "/F", "/IM", "ListenToMe.exe"], capture_output=True); r.proc = None; r.close()
