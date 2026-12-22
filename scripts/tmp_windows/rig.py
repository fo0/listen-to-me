"""TEMPORARY (#534): start, drive and watch the app on the Windows runner."""
import json, os, shutil, socket, subprocess, sys, threading, time, traceback
from pathlib import Path

import winaudio as A
import winkeys as K

HERE = Path(__file__).parent.resolve()
ROOT = HERE.parent.parent
OUT = Path(os.environ.get("LTM_OUT", ROOT / "out")).resolve()
SPEECH = {
    "fox": "The quick brown fox jumps over the lazy dog.",
    "meeting": "The meeting starts at nine tomorrow morning.",
    "report": "Please send me the report before Friday.",
    "weather": "The weather in London is cold and rainy today.",
    "long": "This is a longer recording. It has several sentences in a row. The first train leaves at seven. The second one leaves at eight. After that we go home and cook dinner.",
}
BASE_CFG = {"language": "en", "device": "cpu", "compute_type": "int8", "model": "tiny", "cpu_threads": 2, "start_in_tray": True,
            "update_check_on_start": False, "auto_update": False, "hotkey": "<f9>", "beep": False}


def speech(name):
    return A.say(SPEECH[name], OUT / "speech" / f"{name}.wav")


class Rig:
    def __init__(self, name, src=None, exe=None, port=53111, env=None):
        self.src = Path(src) if src else ROOT / "src"
        self.exe, self.port, self.env_extra = exe, port, env or {}
        self.dir = OUT / name.replace("M14", "Jürgen Müßig & Co M14"); self.dir.mkdir(parents=True, exist_ok=True)
        self.proc = self.fieldproc = None
        self.logpos = 0; self.t0 = 0.0

    # -- files
    @property
    def confdir(self):
        return self.dir / "appdata" / "ListenToMe"

    @property
    def takes(self):
        return self.dir / "local" / "ListenToMe" / "failed-takes"

    @property
    def logfile(self):
        return self.confdir / "listen-to-me.log"

    def write_cfg(self, **over):
        self.confdir.mkdir(parents=True, exist_ok=True)
        (self.confdir / "config.json").write_text(json.dumps({**BASE_CFG, **over}, indent=1), encoding="utf-8")

    def read_cfg(self):
        return json.loads((self.confdir / "config.json").read_text(encoding="utf-8"))

    def hist(self):
        p = self.confdir / "history.json"
        try:
            return [e["text"] for e in json.loads(p.read_text(encoding="utf-8"))] if p.exists() else []
        except PermissionError:
            return ["(locked)"]

    def wipe(self):
        for d in ("appdata", "local"):
            shutil.rmtree(self.dir / d, ignore_errors=True)
        self.logpos = 0

    # -- app
    def environ(self):
        e = {**os.environ, "APPDATA": str(self.dir / "appdata"), "LOCALAPPDATA": str(self.dir / "local"), "HF_HOME": str(OUT / "hf"),
             "LTM_DBG_PORT": str(self.port), "LTM_SRC": str(self.src), "PYTHONIOENCODING": "utf-8", "PYTHONUNBUFFERED": "1",
             "PATH": str(ROOT / "portaudio" / "out" / "bin") + os.pathsep + os.environ["PATH"], "HF_HUB_DISABLE_SYMLINKS_WARNING": "1", **self.env_extra}
        (self.dir / "appdata").mkdir(exist_ok=True); (self.dir / "local").mkdir(exist_ok=True)
        return e

    def spawn(self, *args):
        cmd = [str(self.exe)] if self.exe else [sys.executable, str(HERE / "launcher.py")]
        out = open(self.dir / "app.out", "a", encoding="utf-8")
        return subprocess.Popen([*cmd, *args], env=self.environ(), stdout=out, stderr=subprocess.STDOUT, cwd=str(self.dir))

    def start(self, wait=60, **cfg):
        """Fresh config, app up and answering."""
        self.stop()
        if cfg.pop("fresh", True):
            self.wipe()
        if cfg.pop("write", True):
            self.write_cfg(**cfg)
        self.logpos = self.logfile.stat().st_size if self.logfile.exists() else 0
        self.proc = self.spawn()
        end = time.time() + wait
        while time.time() < end:
            if self.state() == "idle":
                time.sleep(.6); self.mark(); return self
            if self.proc.poll() is not None:
                raise RuntimeError(f"app exited with {self.proc.returncode}: {self.tail_out()}")
            time.sleep(.3)
        raise RuntimeError("app did not come up: " + self.tail_out())

    def tail_out(self, n=1500):
        p = self.dir / "app.out"
        return p.read_text(encoding="utf-8", errors="replace")[-n:] if p.exists() else ""

    def c(self, code, timeout=30):
        try:
            with socket.create_connection(("127.0.0.1", self.port), timeout=3) as s:
                s.settimeout(timeout); s.sendall(code.encode()); s.shutdown(socket.SHUT_WR)
                buf = b""
                while chunk := s.recv(65536):
                    buf += chunk
                return buf.decode("utf-8", "replace").strip()
        except OSError as exc:
            return f"NOCTL {exc!r}"

    def state(self):
        return self.c("app.state")

    def wait(self, code, want="True", timeout=60, poll=.2):
        end = time.time() + timeout; got = ""
        while time.time() < end:
            got = self.c(code)
            if got == want:
                return True
            time.sleep(poll)
        print(f"   wait({code!r}) ended with {got[:300]!r}", flush=True)
        return False

    def wait_idle(self, timeout=90):
        ok = self.wait("app.state", "idle", timeout); time.sleep(.5); return ok

    def alive(self):
        return self.proc is not None and self.proc.poll() is None

    def gone(self, timeout=15):
        try:
            self.proc.wait(timeout); return True
        except subprocess.TimeoutExpired:
            return False

    def stacks(self):
        """Where a hung app stands (py-spy)."""
        r = subprocess.run(["py-spy", "dump", "--pid", str(self.proc.pid)], capture_output=True, text=True, errors="replace")
        return (r.stdout + r.stderr)[-6000:]

    def stop(self):
        if self.alive():
            self.c("later(app._quit)", timeout=4)
            if not self.gone(12):
                print("   (app had to be killed)", flush=True)
                subprocess.run(["taskkill", "/F", "/T", "/PID", str(self.proc.pid)], capture_output=True); self.gone(5)
        self.proc = None

    # -- what happened
    def mark(self):
        self.t0 = time.time(); self.logpos = self.logfile.stat().st_size if self.logfile.exists() else 0

    def msgs(self):
        got = self.c(f"print(json.dumps([m for t, m in MSGS if t >= {self.t0}]))")
        try:
            return [m for m in json.loads(got) if not m.startswith("Loading Whisper model")]
        except ValueError:
            return [got]

    def log(self):
        if not self.logfile.exists():
            return ""
        with open(self.logfile, "rb") as f:
            if self.logfile.stat().st_size < self.logpos:
                self.logpos = 0
            f.seek(self.logpos); return f.read().decode("utf-8", "replace").replace("\r\n", "\n")

    # -- the foreign window
    def field(self):
        if self.fieldproc is None or self.fieldproc.poll() is not None:
            self.fieldproc = subprocess.Popen([sys.executable, str(HERE / "field.py"), str(self.dir / "field.txt"), "FIELD"])
            for _ in range(40):
                if K.find("FIELD", self.fieldproc.pid):
                    break
                time.sleep(.2)
        ok = K.focus(K.find("FIELD", self.fieldproc.pid) or "FIELD")
        if not ok:
            print("   (FIELD did not come to the front:", K.foreground(), ")", flush=True)
        return ok

    def clear(self):
        flag = self.dir / "field.txt.clear"; flag.write_text("x")
        for _ in range(40):
            if not flag.exists():
                break
            time.sleep(.05)

    def text(self):
        p = self.dir / "field.txt"
        return p.read_text(encoding="utf-8") if p.exists() else ""

    def take(self, wav="fox", hk="f9", cable="CABLE Input", hold=False, focus=True, clear=True, stop=True, pause=.35):
        """One dictation as a user does it; what it left behind."""
        path = speech(wav)
        if clear:
            self.field(); self.clear()
        if focus:
            self.field()
        self.mark()
        h = Hold(hk) if hold else K.tap(hk)
        started = self.wait("app.state", "recording", 6, .1)
        if started:
            A.play(path, cable); time.sleep(pause)
        if not stop:
            return h
        t = time.time()
        if hold:
            h.release()
        else:
            K.tap(hk) if started else None
        idle = self.wait_idle()
        return {"started": started, "idle": idle, "text": self.text(), "msgs": self.msgs(), "took": round(time.time() - t, 1), "hist": self.hist()[-1:]}

    def shot(self, name):
        try:
            from PIL import ImageGrab
            ImageGrab.grab(all_screens=True).save(self.dir / f"{name}.png")
        except Exception as exc:
            print("   no screenshot:", exc)

    def click(self, widget, button="left"):
        got = self.c(f"print(json.dumps(rect({widget})))")
        x, y = json.loads(got); K.click(x, y, button); return x, y

    def close(self):
        self.stop()
        if self.fieldproc is not None:
            self.fieldproc.terminate(); self.fieldproc = None


class Hold:
    """A held combination: the last key repeats until release()."""

    def __init__(self, combo):
        self.combo = combo; self.stop = threading.Event(); K.down(combo)
        self.t = threading.Thread(target=self._run, daemon=True); self.t.start()

    def _run(self):
        last = self.combo.split("+")[-1]
        if self.stop.wait(.5):
            return
        while not self.stop.wait(.033):
            K.key(last, True)

    def release(self, first=None):
        self.stop.set(); self.t.join()
        names = self.combo.split("+")[::-1]
        if first:
            names.remove(first); names.insert(0, first)
        for n in names:
            K.key(n, False); time.sleep(.02)


def summary(line):
    """A line of the job summary; the log and the artifact have it as well."""
    if os.environ.get("GITHUB_STEP_SUMMARY"):
        with open(os.environ["GITHUB_STEP_SUMMARY"], "a", encoding="utf-8") as f:
            f.write(line + "\n")


# ------------------------------------------------------------------ cases
CASES = []


def case(name, base=True, repeat=2):
    def deco(fn):
        CASES.append((name, fn, base, repeat)); return fn
    return deco


def run(lane, src_label, make):
    """Every case on its own: one PASS/FAIL line each, a failure is repeated."""
    only = os.environ.get("LTM_ONLY", "").split()
    results = []
    for name, fn, base, repeat in list(CASES):  # a case may import another lane
        if only and name.split()[0] not in only:
            continue
        if src_label == "base" and not base:
            continue
        for attempt in range(1, repeat + 2):
            t = time.time(); r = None
            print(f"\n--- [{src_label}] {name} (run {attempt})", flush=True)
            try:
                r = make(name.split()[0] + "-" + src_label)
                ok, why = fn(r)
            except Exception:
                ok, why = None, traceback.format_exc()[-1500:]
            word = {True: "PASS", False: "FAIL", None: "ERROR"}[ok]
            print(f"### {word} | {src_label} | {name} | run {attempt} | {time.time() - t:.0f}s | {str(why)[:1800]}", flush=True)
            results.append([word, src_label, name, attempt, str(why)])
            (OUT / f"results-{lane}-{src_label}.json").write_text(json.dumps(results, indent=1), encoding="utf-8")
            summary(f"- {word} | {src_label} | {name} | run {attempt}")
            if r is not None:
                if ok is not True:
                    r.shot(f"fail-{attempt}")
                    print("   log:\n" + "\n".join("     " + x for x in r.log().splitlines()[-45:]), flush=True)
                    if r.alive() and r.state().startswith(("TIMEOUT", "NOCTL")):
                        print("   stacks:\n" + r.stacks(), flush=True)
                try:
                    r.close()
                except Exception:
                    traceback.print_exc()
            left = K.stuck()
            if left:
                print("   keys still down after the case:", left, flush=True)
                for v in left:
                    i = K.IN(1); i.u.ki = K.KI(int(v, 16), 0, 2, 0, K.MARK); K._send(i)
            if ok is True:
                break
    print("\n==== SUMMARY", lane, src_label)
    for word, _s, name, attempt, why in results:
        print(f"{word:5} {name} (run {attempt}): {why.splitlines()[-1][:300] if why else ''}")
