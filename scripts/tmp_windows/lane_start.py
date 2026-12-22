"""TEMPORARY (#534): start, second start, locked files, quit (g)."""
import ctypes, json, os, subprocess, time, uuid, winreg
from ctypes import wintypes

import winaudio as A
import winkeys as K
from lane_dictation import brief, said, settings
from rig import Hold, case, speech


class Lock:
    """A file held open by another program: no sharing at all, or no writing."""

    def __init__(self, path, share=0):
        K.k32.CreateFileW.restype = wintypes.HANDLE
        K.k32.CreateFileW.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD, ctypes.c_void_p, wintypes.DWORD, wintypes.DWORD, wintypes.HANDLE]
        self.h = K.k32.CreateFileW(str(path), 0x80000000, share, None, 3, 0x80, None)
        assert self.h not in (None, ctypes.c_void_p(-1).value), ctypes.get_last_error()

    def release(self):
        K.k32.CloseHandle.argtypes = [wintypes.HANDLE]
        if self.h:
            K.k32.CloseHandle(self.h); self.h = None


RUN = r"Software\Microsoft\Windows\CurrentVersion\Run"


def run_entries():
    out = {}
    with winreg.CreateKeyEx(winreg.HKEY_CURRENT_USER, RUN, 0, winreg.KEY_READ | winreg.KEY_WRITE) as k:
        i = 0
        while True:
            try:
                n, v, _ = winreg.EnumValue(k, i); out[n] = v; i += 1
            except OSError:
                return {n: v for n, v in out.items() if "isten" in n}


def seed(r, n=300, days=(0.5, 2, 3, 5)):
    """History and kept recordings as an older installation has them."""
    import shutil
    wav = next(r.takes.glob("*.wav")); now = time.time()
    h = [{"time": now - 60 * i, "text": f"Seed {i}"} for i in range(n, 0, -1)]
    (r.confdir / "history.json").write_text(json.dumps(h), encoding="utf-8")
    for d in days:
        i = uuid.uuid4().hex; t = now - d * 86400
        (r.takes / f"{i}.json").write_text(json.dumps({"id": i, "time": t, "source": "mic", "seconds": 3.0, "error": "", "status": "ok"}), encoding="utf-8")
        shutil.copy(wav, r.takes / f"{i}.wav")
        for s in ("json", "wav"):
            os.utime(r.takes / f"{i}.{s}", (t, t))


KEEP = dict(autostart=True, history_max=1000, recording_retention_days=7, hotkey="<f7>", language="en", auto_update=False)


def locked_start(r, how):
    run_entries()  # makes the key, which a fresh Windows profile lacks (G11)
    r.start(**KEEP); r.take("fox", "f7"); reg0 = run_entries(); r.stop(); seed(r); cfg0 = (r.confdir / "config.json").read_bytes(); wavs0 = len(list(r.takes.glob("*.wav")))
    lock = None
    if how == "locked":
        lock = Lock(r.confdir / "config.json")
    elif how == "bom":
        (r.confdir / "config.json").write_bytes(cfg0[: len(cfg0) // 2])
    try:
        r.start(write=False, fresh=False); time.sleep(3); msgs = json.loads(r.c("print(json.dumps([m for t, m in MSGS]))"))
        x = r.take("meeting", "ctrl+alt+space"); time.sleep(1); reg1 = run_entries(); hist = len(r.hist()); wavs1 = len(list(r.takes.glob("*.wav")))
        upd = r.c("from listen_to_me import updater, autoupdate; s = updater.can_self_update; updater.can_self_update = lambda: True; print(autoupdate.checks_enabled(app.cfg)); updater.can_self_update = s")
    finally:
        if lock:
            lock.release()
    r.stop(); same = (r.confdir / "config.json").read_bytes() == cfg0
    r.start(write=False, fresh=False); back = r.c("print(app.cfg['hotkey'], app.cfg['history_max'], app.cfg['autostart'])")
    good = reg0 and reg1 == reg0 and hist == 301 and wavs1 == wavs0 + 1 and any("could not be read" in m for m in msgs) and upd == "False" and said(x["text"], "meeting")
    if how == "locked":
        good = good and same and back == "<f7> 1000 True"
    return bool(good), brief(dict(reg0=reg0, reg1=reg1, hist=hist, wavs=(wavs0, wavs1), msgs=msgs, auto_update=upd, take=x["text"], config_same=same, back=back))


@case("G1 config.json held exclusively by another process at start (B11)")
def g1(r):
    return locked_start(r, "locked")


@case("G2 config.json cut in half (B11)")
def g2(r):
    return locked_start(r, "bom")


def delete_first(r):
    r.c("app._open_history()"); r.wait("len(win()._history_rows()) > 0", timeout=15); time.sleep(.5)
    n0 = len(r.hist()); w0 = len(list(r.takes.glob("*.wav")))
    r.c("ask(btn(win()._history_rows()[0], 'Delete'))"); r.wait("dlg() is not None", timeout=5)
    return n0, w0, r.c("dlg()")


@case("G3 history.json locked while an entry is deleted (B14)")
def g3(r):
    out, ok = [], True
    for share, label in ((0, "no sharing"), (1, "readable, not writable")):
        r.start(); r.take("fox"); r.take("meeting"); n0, w0, q = delete_first(r); lock = Lock(r.confdir / "history.json", share)
        try:
            p = r.c("press('Yes')"); time.sleep(1.5); d = r.c("dlg()"); r.shot("g3-" + str(share)); w1 = len(list(r.takes.glob("*.wav")))
        finally:
            lock.release()
        n1 = len(r.hist()); r.c("press('OK')"); time.sleep(.5)
        good = (n1, w1) == (n0, w0) and "othing was deleted" in d.replace("so nothing", "so nothing"); ok &= good; out.append((good, label, q, p, d, (n0, n1), (w0, w1)))
        r.stop()
    return ok, brief(out)


@case("G4 a dictation while history.json is locked (B13)")
def g4(r):
    r.start(); r.take("fox"); lock = Lock(r.confdir / "history.json")
    try:
        x = r.take("meeting"); r.mark(); r.c("app.post('copy_last')"); time.sleep(.8); m = r.msgs()
    finally:
        lock.release()
    return said(x["text"], "meeting") and not any("fox" in y.lower() for y in m), brief([x, m, r.hist()])


def wizard(r, pages=0):
    r.start(write=False); r.wait("wiz() is not None", timeout=15); time.sleep(.6)
    for _ in range(pages):
        r.c("later(wiz().next)"); time.sleep(.5)


@case("G5 Quit in the tray menu while the wizard is open (B9)")
def g5(r):
    out, ok = [], True
    def quit_now(label):
        nonlocal ok
        t = time.time(); r.c("tray('Quit')", timeout=5); time.sleep(1); d = r.c("dlg()", timeout=4) if r.alive() else ""
        g = r.gone(12); again = r.spawn(); time.sleep(4); alive = again.poll() is None; port = r.state() if alive else ""
        subprocess.run(["taskkill", "/F", "/T", "/PID", str(again.pid)], capture_output=True)
        ok &= g and alive; out.append((label, "gone" if g else "STILL THERE", round(time.time() - t, 1), d, "restart " + ("runs " + port if alive else f"exit {again.returncode}")))
        if not g:
            out.append(r.stacks()[-1200:]); subprocess.run(["taskkill", "/F", "/PID", str(r.proc.pid)], capture_output=True); r.gone(5)
    wizard(r); quit_now("page 1")
    wizard(r, 1); quit_now("page 2")
    wizard(r, 3); r.c("wiz().mic_test.button.click()"); time.sleep(.5); quit_now("microphone test running")
    wizard(r, 1); r.c("later(wiz().reject)"); time.sleep(.6); out.append(r.c("dlg()")); quit_now("question open")
    wizard(r); r.c("ask(btn(wiz(), 'Change'))"); time.sleep(.8); out.append(r.c("dlg()")); quit_now("key picker open")
    return ok, brief(out)


@case("G6 Quit while a dialog is open, Qt's own and Windows' own")
def g6(r):
    out, ok = [], True
    steps = {
        "folder dialog": "win()._show_page('Engine'); later(win()._browse_model_dir)",
        "export dialog": "app._open_history(); later(lambda: ask(btn(win(), 'Export')))",
        "clear question": "app._open_history(); later(lambda: ask(btn(win(), 'Clear')))",
        "key picker": "win()._show_page('General'); later(win()._pick_hotkey)",
        "tray menu open": "app.tray._menu.popup(QtCore.QPoint(300, 300))",
    }
    for label, code in steps.items():
        r.start(); r.take("fox"); settings(r); a = r.c(code); time.sleep(1.8); r.shot("g6-" + label.replace(" ", "-")); wins = [w[1] for w in K.windows() if w[2] == r.proc.pid]; d = r.c("dlg()", timeout=5)
        r.mark(); t = time.time(); q = r.c("app.post('quit_request')", timeout=5); g = r.gone(15); ok &= g
        out.append((label, a, wins, d, q, "gone" if g else "STILL THERE", round(time.time() - t, 1), "" if g else r.stacks()[-1500:], "" if g else r.log()[-500:]))
        if not g:
            r.shot("g6-stuck-" + label.replace(" ", "-")); subprocess.run(["taskkill", "/F", "/PID", str(r.proc.pid)], capture_output=True); r.gone(5)
    return ok, brief(out)


@case("G7 second start behind the wizard (B10)")
def g7(r):
    r.start(write=False); r.wait("wiz() is not None", timeout=15); time.sleep(.5); r.field(); r.env_extra = {"LTM_DBG_PORT": "53112"}
    p = r.spawn(); code = p.wait(30); r.env_extra = {}; time.sleep(1.5); fg = K.foreground(); st = r.c("print(win() is None or not win().isVisible(), wiz() is not None)")
    r.c("wiz().hotkey_edit.setText('<f8>'); wiz().language_combo.setCurrentIndex(2)"); lang = r.c("wiz()._selected_language()")
    for _ in range(4):
        r.c("later(wiz().next)"); time.sleep(.5)
    r.c("later(wiz().accept)"); time.sleep(2); w = r.c("print(win() is not None and win().isVisible())"); d = r.c("dlg()")
    r.c("app._open_settings()"); time.sleep(1); dirty = r.c("win()._is_dirty()"); r.c("later(win().close)"); time.sleep(.6); d2 = r.c("dlg()"); c = r.read_cfg()
    return code == 0 and st == "True True" and dirty == "False" and not d2 and c["hotkey"] == "<f8>" and c["language"] == lang, brief(dict(exit=code, front=fg, state=st, settings_after=w, dlg=d, dirty=dirty, dlg2=d2, cfg=[c["hotkey"], c["language"], lang]))


@case("G8 second start of a running app brings it to the front")
def g8(r):
    r.start(); r.field(); r.env_extra = {"LTM_DBG_PORT": "53112"}; p = r.spawn(); code = p.wait(30); r.env_extra = {}; end = time.time() + 10
    while time.time() < end and K.foreground()[2] != r.proc.pid:  # the window is built first, 3 s on this machine
        time.sleep(.2)
    time.sleep(.5); r.shot("g8")
    fg = K.foreground(); vis = r.c("print(win() is not None and win().isVisible())")
    return code == 0 and vis == "True" and r.alive() and fg[2] == r.proc.pid, brief([code, vis, "in front" if fg[2] == r.proc.pid else "NOT in front", fg, r.msgs()])


@case("G9 Quit during a take and during its transcription")
def g9(r):
    out = []; r.start(cpu_threads=1); r.field(); K.tap("f9"); r.wait("app.state", "recording", 5, .1); A.play(speech("fox"))
    r.c("tray('Quit')"); time.sleep(.8); out.append(r.c("dlg()")); r.c("press('Keep')"); time.sleep(.5); out.append(r.state()); r.c("tray('Quit')"); time.sleep(.8); r.c("press('Quit')", timeout=5); g1 = r.gone(12); out.append(g1); r.stop()
    r.start(cpu_threads=1, model="base", beam_size=10); r.take("fox"); r.field(); K.tap("f9"); r.wait("app.state", "recording", 5, .1); A.play(speech("long")); K.tap("f9"); time.sleep(.15); s = r.state(); r.c("tray('Quit')"); time.sleep(.5); d = r.c("dlg()"); r.c("press('Quit')", timeout=5) if d and d != "None" else None; g2 = r.gone(20)
    out += [s, d, g2]; r.stop(); r.start(write=False, fresh=False); r.c("app._open_history()"); time.sleep(1.5); out.append(r.c("[l.text()[:90] for l in win()._history_rows()[0].findChildren(W.QLabel) if l.text()]"))
    return g1 and g2, brief(out)


@case("G11 autostart switched on in a Windows profile without the Run key", repeat=1)
def g11(r):
    before = {}
    with winreg.CreateKeyEx(winreg.HKEY_CURRENT_USER, RUN, 0, winreg.KEY_READ | winreg.KEY_WRITE) as k:
        for i in range(winreg.QueryInfoKey(k)[1]):
            n, v, kind = winreg.EnumValue(k, i); before[n] = (v, kind)
    winreg.DeleteKey(winreg.HKEY_CURRENT_USER, RUN)
    try:
        r.start(autostart=True); time.sleep(1); m = json.loads(r.c("print(json.dumps([m for t, m in MSGS]))")); got = run_entries()
        m = [x for x in m if "bare interpreter" not in x]  # true of this source run, not of the exe (F10)
        return bool(got) and not m, brief([got, m, [x for x in r.logfile.read_text(encoding="utf-8", errors="replace").splitlines() if "utostart" in x or "Error" in x]])
    finally:
        with winreg.CreateKeyEx(winreg.HKEY_CURRENT_USER, RUN, 0, winreg.KEY_READ | winreg.KEY_WRITE) as k:
            for n, (v, kind) in before.items():
                winreg.SetValueEx(k, n, 0, kind, v)
