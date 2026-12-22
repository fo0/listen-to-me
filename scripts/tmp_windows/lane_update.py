"""TEMPORARY (#534): the real exe swap with two test builds and a local
release server (f). LTM_V1 / LTM_V2: the two executables."""
import hashlib, http.server, json, os, shutil, socketserver, subprocess, threading, time
from pathlib import Path

import winaudio as A
import winkeys as K
from lane_dictation import brief, said, settings
from rig import OUT, Hold, case, speech

V1, V2 = os.environ.get("LTM_V1", ""), os.environ.get("LTM_V2", "")
TAG1, TAG2 = "2026.12.22.901", "2026.12.22.902"
SRV = {"rate": 40e6, "port": 0, "hits": []}


def sha(p):
    h = hashlib.sha256()
    with open(p, "rb") as f:
        while b := f.read(1 << 20):
            h.update(b)
    return h.hexdigest()


class H(http.server.BaseHTTPRequestHandler):
    def log_message(self, f, *a):
        SRV["hits"].append(f % a)

    def do_GET(self):
        size = os.path.getsize(V2)
        if "/releases" in self.path:
            base = f"http://127.0.0.1:{SRV['port']}"
            rel = [{"tag_name": "v" + t, "name": "v" + t, "body": "- a change", "published_at": "2026-12-22T00:00:00Z", "html_url": "https://github.com/fo0/listen-to-me/releases/tag/v" + t, "prerelease": False,
                    "assets": [{"name": "ListenToMe-win64.exe", "browser_download_url": base + "/dl.exe", "size": size, "digest": "sha256:" + SRV["sha"]}]} for t in (TAG2, TAG1)]
            b = json.dumps(rel).encode(); self.send_response(200); self.send_header("Content-Length", str(len(b))); self.end_headers(); self.wfile.write(b); return
        self.send_response(200); self.send_header("Content-Length", str(size)); self.end_headers()
        try:
            with open(V2, "rb") as f:
                while b := f.read(1 << 20):
                    self.wfile.write(b); time.sleep(len(b) / SRV["rate"])
        except OSError:
            pass


class S(socketserver.ThreadingMixIn, http.server.HTTPServer):
    daemon_threads = True


def server():
    if not SRV["port"]:
        SRV["sha"] = sha(V2); s = S(("127.0.0.1", 0), H); SRV["port"] = s.server_address[1]; threading.Thread(target=s.serve_forever, daemon=True).start()
    return f"http://127.0.0.1:{SRV['port']}"


def install(r, folder, **cfg):
    d = OUT / "upd" / folder; shutil.rmtree(d, ignore_errors=True); d.mkdir(parents=True); r.exe = d / "ListenToMe.exe"; shutil.copy(V1, r.exe)
    r.env_extra = {"LTM_UPD": server(), "LTM_QUIET": "5"}; r.start(wait=180, **cfg); return d


def begin(r):
    """Settings, Updates, Check, Download & install, Yes."""
    out = []; r.c("app._open_updates()"); r.wait("win() is not None and win().isVisible()", timeout=20); time.sleep(1); r.c("ask(win().update_check_button)")
    r.wait("win()._releases_newer_count", "1", 20); out.append(r.c("win().update_status.text()")); r.c("later(win()._install_selected_update)"); r.wait("dlg() is not None", timeout=8); out.append(r.c("dlg()")); r.c("press('Yes')"); time.sleep(.5); return out


def arrived(r, d, timeout=150):
    """The new build answers: version, file and leftovers."""
    end = time.time() + timeout; v = ""
    while time.time() < end:
        v = r.c("print(__import__('listen_to_me').__version__, os.getpid(), sys.executable)")
        if v.startswith(TAG2):
            break
        time.sleep(1)
    time.sleep(1); return v, sha(d / "ListenToMe.exe") == SRV["sha"], sorted(p.name for p in d.iterdir()), r.c("print(json.dumps([m for t, m in MSGS]))"), r.c("print(win() is not None and win().isVisible())")


def end(r):
    r.c("later(app._quit)", timeout=5); time.sleep(4); subprocess.run(["taskkill", "/F", "/IM", "ListenToMe.exe"], capture_output=True); time.sleep(1); r.proc = None


@case("F1 download ends in a running take: take kept, then the real swap and the new build starts (B1)", repeat=1)
def f1(r):
    d = install(r, "Müller & Söhne 100% (x)"); out = []
    try:
        SRV["rate"] = 60e6; out += begin(r); r.field(); r.clear(); K.tap("f9"); st = r.wait("app.state", "recording", 6, .1)
        ready = r.wait("win()._ready_update is not None", timeout=60); time.sleep(3); out.append((st, ready, r.state(), r.c("win().update_status.text()"), r.c("win()._update_download_label")))
        A.play(speech("fox")); r.field(); t = time.time(); K.tap("f9"); g = r.gone(60); out.append(("old gone", g, round(time.time() - t, 1), r.text(), r.hist())); t = time.time(); a = arrived(r, d); out.append(("new after", round(time.time() - t, 1), a)); r.shot("f1")
        r.field(); r.clear(); K.tap("f9"); s2 = r.wait("app.state", "recording", 8, .1); A.play(speech("meeting")); time.sleep(.3); K.tap("f9"); r.wait("app.state", "idle", 60); time.sleep(.8); out.append(("take on the new build", s2, r.text()))
        log = [x for x in r.logfile.read_text(encoding="utf-8", errors="replace").splitlines() if "swap" in x or "started (" in x or "stale" in x]; out.append(log)
        return st and ready and said(out[3][3], "fox") and g and a[0].startswith(TAG2) and a[1] and a[2] == ["ListenToMe.exe"] and said(r.text(), "meeting"), brief(out)
    finally:
        end(r)


@case("F2 cancelled while the finished update waits for the take", repeat=1)
def f2(r):
    d = install(r, "plain"); out = []
    try:
        SRV["rate"] = 200e6; out += begin(r); r.field(); r.clear(); K.tap("f9"); r.wait("app.state", "recording", 6, .1); ready = r.wait("win()._ready_update is not None", timeout=60); time.sleep(1); s = r.c("win().update_status.text()")
        r.c("ask(win().update_cancel_button)"); time.sleep(1); out.append((ready, s, r.c("win().update_status.text()"), sorted(p.name for p in d.iterdir()), r.state()))
        A.play(speech("fox")); r.field(); K.tap("f9"); r.wait_idle(); time.sleep(4); alive = r.alive(); out.append((alive, r.text(), r.c("win()._update_wait_timer.isActive()")))
        ok = ready and alive and said(r.text(), "fox") and out[2][3] == ["ListenToMe.exe"]
        out += begin(r); g = r.gone(60); a = arrived(r, d); out.append(("installed after all", g, a)); return ok and g and a[1], brief(out)
    finally:
        end(r)


@case("F3 the finished update waits for a model download started in Settings", repeat=1)
def f3(r):
    d = install(r, "model"); out = []
    try:
        SRV["rate"] = 400e6; r.c("app._open_settings()"); r.wait("win() is not None and win().isVisible()"); r.c("win()._show_page('Engine')"); out.append(r.c("pick(win().model_combo, 'medium')")); r.c("later(win()._download_model)"); time.sleep(1.5); out.append((r.c("dlg()"), r.c("print(win()._diag_busy, win()._diag_kind)"), r.c("win().diag_status.text()")))
        r.c("app._open_updates()"); r.c("ask(win().update_check_button)"); r.wait("win()._releases_newer_count", "1", 20); r.c("later(win()._install_selected_update)"); r.wait("dlg() is not None", timeout=8); out.append(r.c("dlg()")); r.c("press('Yes')"); time.sleep(.8); out.append(r.c("dlg()"))
        if "unsaved" in out[-1].lower():
            r.c("press('Discard')")
        w = r.wait("'as soon as' in win().update_status.text()", timeout=60); out.append((w, r.c("win().update_status.text()"), r.c("win()._diag_busy"))); t = time.time(); g = r.gone(400); a = arrived(r, d); out.append((round(time.time() - t), g, a))
        return w and g and a[0].startswith(TAG2) and a[1], brief(out)
    finally:
        end(r)


@case("F4 automatic update: check, download, swap when idle, notice", repeat=1)
def f4(r):
    SRV["rate"] = 200e6; d = install(r, "auto", auto_update=True); out = []
    try:
        g = r.gone(120); a = arrived(r, d); time.sleep(6); m = r.c("print(json.dumps([m for t, m in MSGS]))"); out += [g, a, m, (r.confdir / "auto-update.json").read_text()]
        return g and a[0].startswith(TAG2) and a[1] and a[4] == "False" and "pdated" in m, brief(out)
    finally:
        end(r)


@case("F5 the exe stays locked: the swap gives up after a minute and starts the old build", repeat=0)
def f5(r):
    from lane_start import Lock
    d = install(r, "locked"); out = []; SRV["rate"] = 400e6; lock = Lock(d / "ListenToMe.exe", 1)
    try:
        out += begin(r); g = r.gone(60); t = time.time(); v = ""
        while time.time() - t < 150 and not v.startswith("2026"):
            v = r.c("print(__import__('listen_to_me').__version__)"); time.sleep(1)
        out += [g, v, round(time.time() - t), sorted(p.name for p in d.iterdir()), r.c("print(json.dumps([m for t, m in MSGS]))")]; return g and v == TAG1, brief(out)
    finally:
        lock.release(); end(r)


@case("F6 Quit from the tray menu of the frozen app: process and _MEI folder gone", repeat=1)
def f6(r):
    import tempfile
    d = install(r, "quit"); mei = r.c("sys._MEIPASS"); r.take("fox"); t = time.time(); r.c("tray('Quit')", timeout=5); g = r.gone(20); took = round(time.time() - t, 1); left = Path(mei).exists(); end(r)
    return g and not left, brief([mei, g, took, "left behind" if left else "removed"])


@case("F7 the exe: Quit while a dictation's model downloads, _MEI folder, next start (BACKLOG 103)", repeat=1)
def f7(r):
    from lane_known import quit_in_download
    install(r, "quit-dictation"); r.stop()
    try:
        return quit_in_download(r, "dictation", exe=True)
    finally:
        end(r)


@case("F8 the exe: Quit while a model download started in Settings runs (BACKLOG 103)", repeat=1)
def f8(r):
    from lane_known import quit_in_download
    install(r, "quit-settings"); r.stop()
    try:
        return quit_in_download(r, "settings", exe=True)
    finally:
        end(r)


@case("F9 the real swap while a dictation's model still downloads (BACKLOG 103)", repeat=1)
def f9(r):
    from lane_known import partials
    from slowproxy import Slow
    out = []; hf = OUT / "hf-swap"; shutil.rmtree(hf, ignore_errors=True); px = Slow(); d = install(r, "swap in download"); r.stop(); r.env_extra = {**r.env_extra, **px.env(hf)}
    try:
        SRV["rate"] = 200e6; r.start(wait=180, model="large-v3"); r.field(); K.tap("f9"); st = r.wait("app.state", "recording", 6, .1); time.sleep(5); r.c("app.post('cancel')"); r.wait("app.state", "idle", 10); part = partials(hf); out += [st, part]
        out += begin(r); t = time.time(); g = r.gone(120); out.append(("old gone after", g, round(time.time() - t, 1), partials(hf))); t = time.time(); a = arrived(r, d, 90); out.append(("new after", round(time.time() - t, 1), a, partials(hf), px.bytes >> 20)); r.shot("f9")
        return st and bool(part) and g and a[0].startswith(TAG2) and a[1] and a[2] == ["ListenToMe.exe"] and sum(partials(hf).values()) < 2500, brief(out)
    finally:
        end(r); px.close(); shutil.rmtree(hf, ignore_errors=True)


@case("F10 the exe: autostart in a profile without the Run key, no message (W5)", repeat=1)
def f10(r):
    import winreg
    from lane_start import RUN, run_entries
    d = install(r, "autostart"); r.stop(); run_entries(); winreg.DeleteKey(winreg.HKEY_CURRENT_USER, RUN)
    try:
        r.start(wait=180, autostart=True); time.sleep(1); got = run_entries(); m = json.loads(r.c("print(json.dumps([m for t, m in MSGS]))")); return str(d) in str(got).replace("\\\\", "\\") and not m, brief([got, m])
    finally:
        r.c("from listen_to_me import autostart; autostart.disable()"); end(r)
