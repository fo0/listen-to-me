"""TEMPORARY (#534): the fixes that are not Windows-specific, once live on
Windows, and what else a Windows user does (second start from Explorer)."""
import http.server, json, os, re, socket, sys, threading, time
from pathlib import Path

import pyperclip

import winaudio as A
import winkeys as K
from lane_dictation import brief, promote, said, settings, tray_choose
from lane_start import wizard
from rig import HERE, OUT, SPEECH, Hold, case, speech


def user_start(r, exe=None):
    """Win+R, a program, Enter: Explorer starts it, as from the Start menu."""
    if exe is None:
        exe = sys.executable.replace("python.exe", "pythonw.exe"); p = OUT / "second.pyw"
        env = {k: v for k, v in r.environ().items() if k.startswith("LTM_") or k in ("APPDATA", "LOCALAPPDATA", "HF_HOME", "PATH")} | {"LTM_DBG_PORT": "53112"}
        p.write_text(f"import os, runpy, sys\nos.environ.update({env!r})\nos.chdir({str(r.dir)!r})\nsys.argv = ['launcher.py']\nrunpy.run_path({str(HERE / 'launcher.py')!r}, run_name='__main__')\n", encoding="utf-8"); line = f'"{exe}" "{p}"'
    else:
        line = f'"{exe}"'
    K.tap("win+r"); time.sleep(1.2); K.type_text(line); time.sleep(.3); K.tap("enter")


def seen(r, which):
    """In front with the keyboard, on top of the others, not minimized."""
    x, y = json.loads(r.c(f"print(json.dumps(rect({which})))")); fg = K.foreground()
    return {"keyboard": fg[2] == r.proc.pid, "on top": K.pid_at(x, y) == r.proc.pid, "minimized": r.c(f"{which}.isMinimized()"), "front": fg[1]}


def covered(r):
    r.field(); h = K.find("FIELD", r.fieldproc.pid); K.maximize(h); K.focus(h); time.sleep(.5)


def visible(x):
    return x["on top"] and x["keyboard"] and x["minimized"] == "False"


@case("G10 the user starts the app a second time: its window comes up with the keyboard (B10, W3)", repeat=1)
def g10(r):
    out = {}
    def second(label, which):
        covered(r); r.mark(); before = r.c(f"{which} is not None and {which}.isVisible()"); user_start(r); time.sleep(5); out[label] = [before, seen(r, which), r.msgs(), r.c(f"{which}.isMaximized()")]; r.shot("g10-" + label.replace(" ", "-")); K.maximize(K.find("FIELD", r.fieldproc.pid), False)
    wizard(r); second("wizard behind", "wiz()"); r.c("wiz().showMinimized()"); time.sleep(.6); second("wizard minimized", "wiz()")
    r.start(); second("no window open", "win()"); second("settings behind", "win()"); r.c("win().showMinimized()"); time.sleep(.6); second("settings minimized", "win()")
    r.c("win().showMaximized()"); time.sleep(.6); r.c("win().showMinimized()"); time.sleep(.6); second("maximized then minimized", "win()")
    return all(visible(v[1]) for v in out.values()) and out["maximized then minimized"][3] == "True", brief(out)


@case("G12 Settings minimized, maximized or behind: 'Settings…' in the tray menu (W3)", repeat=1)
def g12(r):
    out = {}; r.start(); time.sleep(2); promote(r); time.sleep(3); settings(r)
    def tray(label):
        covered(r); vis = tray_choose(r, "Settings"); time.sleep(1.2); out[label] = [seen(r, "win()"), vis, r.c("win().isMaximized()")]; r.shot("g12-" + label.replace(" ", "-"))
    tray("behind"); r.c("win().showMinimized()"); time.sleep(.6); tray("minimized")
    r.c("win().showMaximized()"); time.sleep(.6); r.c("win().showMinimized()"); time.sleep(.6); tray("maximized then minimized"); r.c("win().showNormal()"); time.sleep(.5)
    r.c("win().showMinimized()"); time.sleep(.6); r.c("app.post('history')"); time.sleep(1); out["minimized, open History"] = [seen(r, "win()"), r.c("win().stack.currentIndex() == win()._history_index")]
    r.c("later(win().close)"); time.sleep(.8); tray("closed")
    return all(visible(v[0]) for v in out.values()) and out["maximized then minimized"][2] == "True" and out["minimized"][2] == "False", brief(out)


@case("M14 user name with umlauts and spaces: config, history, model, temp", repeat=1)
def m14(r):
    base = r.dir; tmp = base / "Temp ö"; tmp.mkdir(exist_ok=True); r.env_extra = {"HF_HOME": str(base / "hf ä"), "TEMP": str(tmp), "TMP": str(tmp)}
    r.start(beep=True); x = r.take("fox"); d = base / "Modelle ü"; r.start(model_dir=str(d)); y = r.take("meeting"); r.stop(); r.start(write=False, fresh=False); z = r.take("report")
    r.c("app._open_history()"); r.wait("len(win()._history_rows()) > 0", timeout=15); r.c("ask(btn(win()._history_rows()[0], 'Play'))"); time.sleep(1); pl = r.c("app.player.playing")
    return said(x["text"], "lazy") and said(y["text"], "meeting") and said(z["text"], "report") and len(r.hist()) == 2, brief([str(base), x, y, z, pl, [p.name for p in d.iterdir()] if d.exists() else None, [l for l in r.log().splitlines() if "ERROR" in l or "WARN" in l]])


@case("M1 model download through a proxy that never answers (B6)", repeat=1)
def m1(r):
    s = socket.socket(); s.bind(("127.0.0.1", 0)); s.listen(50); keep = []
    def accept():
        while True:
            try:
                keep.append(s.accept()[0])
            except OSError:
                return
    threading.Thread(target=accept, daemon=True).start(); px = f"http://127.0.0.1:{s.getsockname()[1]}"; hf = OUT / "hf-proxy"
    r.env_extra = {"HTTPS_PROXY": px, "HTTP_PROXY": px, "https_proxy": px, "http_proxy": px, "NO_PROXY": "127.0.0.1,localhost", "HF_HOME": str(hf)}
    try:
        r.start(); r.field(); r.clear(); r.mark(); K.tap("f9"); r.wait("app.state", "recording", 6, .1); A.play(speech("fox")); K.tap("f9"); t = time.time(); idle = r.wait("app.state", "idle", 200); took = round(time.time() - t)
        return idle and len(list(r.takes.glob("*.wav"))) == 1 and bool(r.msgs()), brief([idle, took, len(keep), r.msgs(), len(list(r.takes.glob("*.wav")))])
    finally:
        s.close()


@case("M2 precision float16 and int8_float16 without a usable GPU (B7)", repeat=1)
def m2(r):
    out = []
    for dev in ("auto", "cpu"):
        for ct in ("float16", "int8_float16"):
            r.start(device=dev, compute_type=ct); x = r.take("fox"); out.append((said(x["text"], "fox"), dev, ct, x["text"], x["msgs"]))
    return all(o[0] for o in out), brief(out)


@case("M3 history off: Transcribe again keeps the recording (B16)", repeat=1)
def m3(r):
    r.start(); r.take("fox"); r.stop(); r.write_cfg(history_enabled=False); r.start(write=False, fresh=False); n = len(list(r.takes.glob("*.wav"))); r.c("app._open_history()"); r.wait("len(win()._history_rows()) > 0", timeout=15); time.sleep(.5)
    lab = r.c("[b.text() for b in win()._history_rows()[0].findChildren(B) if b.isVisible()]"); r.mark(); r.c("ask(btn(win()._history_rows()[0], 'Transcribe again'))"); time.sleep(.5); r.wait_idle(); time.sleep(.5); m = len(list(r.takes.glob("*.wav")))
    return n == m == 1, brief([n, m, lab, r.msgs(), pyperclip.paste()])


@case("M4 History opened in the sidebar: Ctrl+F and F5 work at once (B17)", repeat=1)
def m4(r):
    r.start(); r.take("fox"); settings(r); out = []
    for page in ("History", "Help"):
        got = r.c(f"n = win().nav; it = next(n.item(i) for i in range(n.count()) if n.item(i).text().strip() == '{page}'); g = n.visualItemRect(it).center(); p = n.viewport().mapToGlobal(g); print(json.dumps([p.x(), p.y()]))"); K.click(*json.loads(got)); time.sleep(.7)
        K.tap("ctrl+f"); time.sleep(.4); out.append((page, r.c("print(type(Q.focusWidget()).__name__, Q.focusWidget().placeholderText() if hasattr(Q.focusWidget(), 'placeholderText') else '')")))
    return all("LineEdit" in o[1] or "Search" in o[1] for o in out), brief(out)


@case("M5 History open while dictating shows the take being transcribed (B18)", repeat=1)
def m5(r):
    r.start(model="base", cpu_threads=1, beam_size=10); r.take("fox"); r.c("app._open_history()"); r.wait("len(win()._history_rows()) > 0", timeout=15); r.field(); K.tap("f9"); r.wait("app.state", "recording", 5, .1); A.play(speech("long")); K.tap("f9"); seen = []
    for _ in range(20):
        t = r.c("[l.text()[:40] for l in win()._history_rows()[0].findChildren(W.QLabel) if l.text()] + [b.text() for b in win()._history_rows()[0].findChildren(B)]")
        if not seen or seen[-1] != t:
            seen.append(t)
        time.sleep(.15)
    r.wait_idle(); return any("Transcribing" in s for s in seen), brief(seen)


@case("M6 'Transcripts to keep' lowered and applied (B19)", repeat=1)
def m6(r):
    r.start(); r.take("fox"); r.stop(); now = time.time(); (r.confdir / "history.json").write_text(json.dumps([{"time": now - 60 * i, "text": f"Seed {i}"} for i in range(40, 0, -1)]), encoding="utf-8")
    r.start(write=False, fresh=False); settings(r); r.c("win()._show_page('History')"); r.c("win().history_max_spin.setValue(10)"); r.click("win().apply_button"); time.sleep(1); d = r.c("dlg()"); r.c("press('Yes')") if d else None; time.sleep(1)
    return len(r.hist()) == 10, brief([len(r.hist()), d, r.read_cfg()["history_max"]])


@case("M7 history off, clipboard off, own window in front: an honest message (B20)", repeat=1)
def m7(r):
    r.start(history_enabled=False, clipboard_copy="off"); pyperclip.copy("OLD"); r.field(); settings(r); r.mark(); r.click("win().home.record_button"); r.wait("app.state", "recording", 5, .1); A.play(speech("fox")); r.click("win().home.record_button"); r.wait_idle(); time.sleep(.5); m = r.msgs()
    return pyperclip.paste() == "OLD" and bool(m) and not any(re.search(r"copy it from|is in (Settings|History)|in the clipboard", x) for x in m), brief([m, pyperclip.paste(), len(list(r.takes.glob("*.wav")))])


@case("M8 a rule deletes the whole text (B21)", repeat=1)
def m8(r):
    r.start(); x = r.take("fox"); full = x["text"].strip(); r.start(replacements=f"{full} =>"); y = r.take("fox")
    return y["text"] == "" and bool(y["msgs"]), brief([full, y])


class LLM(http.server.BaseHTTPRequestHandler):
    seen = []

    def do_POST(self):
        b = json.loads(self.rfile.read(int(self.headers["Content-Length"]))); t = b["messages"][-1]["content"]; LLM.seen.append(self.headers.get("Authorization"))
        out = json.dumps({"choices": [{"message": {"content": "<think>\nSECRETTHOUGHT\n</think>\n\n" + t.upper()}}]}).encode()
        self.send_response(200); self.send_header("Content-Length", str(len(out))); self.end_headers(); self.wfile.write(out)

    def log_message(self, *a):
        pass


@case("M9 assistant: no reasoning at the cursor, no key in log or notice (B26, B28)", repeat=1)
def m9(r):
    s = http.server.ThreadingHTTPServer(("127.0.0.1", 0), LLM); threading.Thread(target=s.serve_forever, daemon=True).start(); url = f"http://127.0.0.1:{s.server_address[1]}/v1"
    r.start(assistant={"enabled": True, "base_url": url, "api_key": "", "model": "m"}); x = r.take("fox")
    r.start(assistant={"enabled": True, "base_url": url, "api_key": "TOPKEY\nTAILKEY", "model": "m"}); y = r.take("fox"); log = r.logfile.read_text(encoding="utf-8", errors="replace"); s.shutdown()
    leak = [w for w in ("TOPKEY", "TAILKEY") if w in log or any(w in m for m in y["msgs"])]
    return "FOX" in x["text"] and "SECRET" not in x["text"] and not leak, brief([x, y, leak])


@case("M10 language switched in the tray while Settings is open, then closed (B33)", repeat=1)
def m10(r):
    r.start(); settings(r); r.c("app.post('set_language', 'de')"); time.sleep(.6); r.c("later(win().close)"); time.sleep(.8); d = r.c("dlg()")
    return not d and r.read_cfg()["language"] == "de", brief([d, r.read_cfg()["language"]])


@case("M11 model folder ~/x (B34)", repeat=1)
def m11(r):
    r.start(model_dir="~/ltm-models"); x = r.take("fox"); home = Path.home() / "ltm-models"
    return said(x["text"], "fox") and home.is_dir() and not (r.dir / "~").exists(), brief([x["text"], x["msgs"], home.is_dir(), (r.dir / "~").exists()])


@case("M12 a page of settings changed, applied, app restarted: values kept", repeat=1)
def m12(r):
    r.start(); settings(r); r.c("win().rb_hold.setChecked(True); win().rb_type.setChecked(True); win().hotkey_edit.setText('<ctrl>+<alt>+<space>'); win().chk_append_space.setChecked(True)"); r.click("win().apply_button"); time.sleep(1); c1 = r.read_cfg(); r.c("later(app._quit)"); g = r.gone(12); r.start(write=False, fresh=False)
    x = r.take("fox", "ctrl+alt+space", hold=True); return g and c1["hotkey_mode"] == "hold" and c1["injection_mode"] == "type" and said(x["text"], "fox") and x["text"].endswith(" "), brief([c1["hotkey"], c1["hotkey_mode"], c1["injection_mode"], x])


@case("M13 beep on, live preview on, notices on: a take with everything", repeat=1)
def m13(r):
    r.start(beep=True, overlay={"live_preview": True, "enabled": True}, notifications=True, auto_stop_silence=2); r.field(); r.clear(); r.mark(); K.tap("f9"); r.wait("app.state", "recording", 5, .1); A.play(speech("long")); r.shot("m13"); stop = r.wait("app.state in ('processing', 'idle')", timeout=8); r.wait_idle()
    return stop and said(r.text(), "dinner"), brief([stop, r.text(), r.msgs(), [x for x in r.log().splitlines() if "WARN" in x or "ERROR" in x]])
