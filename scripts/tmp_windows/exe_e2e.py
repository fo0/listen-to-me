"""TEMPORARY (#534): the exe as released, no launcher, no patch. In hold mode
its listener takes synthesized keys too, so SendInput can drive it."""
import json, subprocess, sys, time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
sys.stdout.reconfigure(encoding="utf-8", errors="replace")
import winaudio as A, winkeys as K, rig  # noqa: E402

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
p = r.spawn(); show("X7 second start ends and shows the first", p.wait(60) == 0 and r.alive(), K.foreground()); time.sleep(2); r.shot("second-start")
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
