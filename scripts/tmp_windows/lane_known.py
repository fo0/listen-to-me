"""TEMPORARY (#534): known, unfixed findings — do they occur on Windows (h)?
PASS = the app behaves, FAIL = the known bug occurs here too."""
import json, shutil, time

import psutil

import winaudio as A
import winkeys as K
from lane_dictation import brief, said, settings
from lane_keys import events
from rig import OUT, Hold, case, speech


@case("H1 BACKLOG 107: hotkey with Space while the Start button has the focus", repeat=1)
def h1(r):
    out = []; r.start(hotkey="<ctrl>+<alt>+<space>"); settings(r); r.c("spy()"); r.c("win().home.record_button.setFocus()"); time.sleep(.2); r.mark()
    K.tap("ctrl+alt+space"); time.sleep(1); out.append((r.state(), events(r), r.msgs())); a = r.state(); finish(r)
    r.field(); r.clear(); r.mark(); K.tap("ctrl+alt+space"); r.wait("app.state", "recording", 5, .1); A.play(speech("fox")); K.focus(int(r.c("int(win().winId())"))); r.c("win().home.cancel_button.setFocus()"); time.sleep(.3); events(r); K.tap("ctrl+alt+space"); r.wait_idle(); out.append((events(r), r.msgs(), r.hist()))
    return a == "recording" and len(r.hist()) == 1, brief(out)


def finish(r):
    r.c("app.post('cancel')"); r.wait("app.state", "idle", 60, .1); time.sleep(.3)


@case("H2 BACKLOG 108: hold mode, the modifier is let go first", repeat=1)
def h2(r):
    r.start(hotkey="<ctrl>+<alt>+<space>", hotkey_mode="hold"); r.field(); h = Hold("ctrl+alt+space"); r.wait("app.state", "recording", 5, .1); time.sleep(1); K.key("ctrl", False); seen = []
    for _ in range(6):
        time.sleep(.4); seen.append(r.state())
    h.stop.set(); h.t.join(); K.key("space", False); K.key("alt", False); time.sleep(.6); aft = r.state(); finish(r)
    return seen[1] != "recording", brief([seen, aft])


@case("H3 BACKLOG 110: the Engine and Assistant pages repaint without end", repeat=1)
def h3(r):
    r.start(); settings(r); p = psutil.Process(r.proc.pid); out = {}
    for page in ("Home", "General", "Engine", "Assistant", "Audio", "Updates"):
        r.c(f"win()._show_page('{page}')"); time.sleep(3); p.cpu_percent(None); time.sleep(5); out[page] = p.cpu_percent(None)
    return max(out["Engine"], out["Assistant"]) < 25, "percent of one core: " + brief(out)


@case("H4 BACKLOG 103: Quit during a model download", repeat=1)
def h4(r):
    hf = OUT / "hf4"; shutil.rmtree(hf, ignore_errors=True); r.env_extra = {"HF_HOME": str(hf)}
    size = lambda: sum(f.stat().st_size for f in hf.rglob("*") if f.is_file()) >> 20
    r.start(model="large-v3"); r.field(); K.tap("f9"); r.wait("app.state", "recording", 6, .1); A.play(speech("fox")); K.tap("f9"); time.sleep(1.5); mb = size()
    first = r.proc; t = time.time(); r.c("later(app._quit)", timeout=4); time.sleep(1.5); alive = first.poll() is None; r.env_extra = {**r.env_extra, "LTM_DBG_PORT": "53112"}; again = r.spawn(); code = None
    try:
        code = again.wait(6)
    except Exception:
        again.kill()
    first.wait(240); took = round(time.time() - t, 1); end = size(); shutil.rmtree(hf, ignore_errors=True)
    return not alive, brief({"MB at quit": mb, "process still there 1.5 s after Quit": alive, "second start (None = runs, 0 = only pinged)": code, "seconds until gone": took, "MB then": end})
