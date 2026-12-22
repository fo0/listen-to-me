"""TEMPORARY (#534): microphones and loopback devices that come and go (c)."""
import json, time

import winaudio as A
import winkeys as K
from lane_dictation import brief, said, settings
from rig import Hold, case, speech

CABLE, HIFI = "CABLE Output", "Hi-Fi Cable Output"
IDS = {}


def plug(which, on, settle=1.5):
    if not IDS:
        IDS["cable"], IDS["hifi"] = A.pnp("VB-Audio Virtual Cable")[0], A.pnp("Hi-Fi")[0]
    code = A.pnp_set(IDS[which], on); time.sleep(settle); return code


def ready(cable=True, hifi=True, default=CABLE):
    """Both cables as asked, `default` the default microphone."""
    plug("cable", True, .2); plug("hifi", True, 1.5)
    A.set_default_by("CABLE Input", "render"); print("   default mic:", A.set_default_by(default))
    if not cable:
        plug("cable", False)
    if not hifi:
        plug("hifi", False)
    time.sleep(.5)


def pick_mic(r, name):
    settings(r); r.c("win()._show_page('Audio')"); time.sleep(.8)
    got = r.c(f"pick(win().input_combo, {name!r})"); r.c("win().apply_button.click()"); time.sleep(.5)
    r.c("later(win().close)"); time.sleep(.5)
    return got, r.c("print(json.dumps([app.cfg['input_device'], app.cfg['input_device_name']]))")


def device_line(r):
    return [x.split(": ", 1)[-1] for x in r.log().splitlines() if "recording started" in x or "re-scanned" in x or "not re-scanned" in x or "instead" in x or "refused" in x]


@case("C1 microphone picked by name; unplug, dictate, replug, dictate (B2)")
def c1(r):
    ready(); r.start(); p = pick_mic(r, HIFI); out = [p]
    a = r.take("fox", cable="Hi-Fi Cable Input"); out.append(("picked", a, device_line(r)))
    plug("hifi", False)
    b = r.take("meeting", cable="CABLE Input"); out.append(("unplugged", b, device_line(r)))
    b2 = r.take("fox", cable="CABLE Input"); out.append(("unplugged, second", b2, device_line(r)))
    plug("hifi", True); A.set_default_by(CABLE)
    c = r.take("report", cable="Hi-Fi Cable Input"); out.append(("replugged", c, device_line(r)))
    cfg = [r.read_cfg()["input_device"], r.read_cfg().get("input_device_name")]
    ok = said(a["text"], "fox") and said(b["text"], "meeting") and len(b["msgs"]) == 1 and said(b2["text"], "fox") and not b2["msgs"] and said(c["text"], "report")
    return ok, brief(out) + brief(cfg)


@case("C2 the device ahead of the picked one is unplugged (MME numbers shift)")
def c2(r):
    ready(default=HIFI); r.start(); p = pick_mic(r, CABLE); out = [p]
    a = r.take("fox", cable="CABLE Input"); out.append((a, device_line(r)))
    plug("hifi", False)
    b = r.take("meeting", cable="CABLE Input"); out.append(("ahead gone", b, device_line(r)))
    plug("hifi", True); A.set_default_by(HIFI); time.sleep(1)
    c = r.take("report", cable="CABLE Input"); out.append(("ahead back", c, device_line(r)))
    return said(a["text"], "fox") and said(b["text"], "meeting") and said(c["text"], "report") and not (b["msgs"] or c["msgs"]), brief(out)


@case("C3 System default follows the default microphone of Windows")
def c3(r):
    ready(); r.start(); out = []
    a = r.take("fox", cable="CABLE Input"); out.append((a, device_line(r)))
    out.append(A.set_default_by(HIFI)); time.sleep(1)
    b = r.take("meeting", cable="Hi-Fi Cable Input"); out.append(("switched", b, device_line(r)))
    out.append(A.set_default_by(CABLE)); time.sleep(1)
    c = r.take("report", cable="CABLE Input"); out.append(("back", c, device_line(r)))
    return said(a["text"], "fox") and said(b["text"], "meeting") and said(c["text"], "report"), brief(out)


@case("C4 System default, a new headset appears and becomes the default")
def c4(r):
    ready(hifi=False); r.start(); out = []
    a = r.take("fox", cable="CABLE Input"); out.append((a, device_line(r)))
    plug("hifi", True); out.append(A.set_default_by(HIFI)); time.sleep(1)
    b = r.take("meeting", cable="Hi-Fi Cable Input"); out.append(("new default", b, device_line(r)))
    plug("hifi", False)
    c = r.take("report", cable="CABLE Input"); out.append(("gone again", c, device_line(r)))
    return said(a["text"], "fox") and said(b["text"], "meeting") and said(c["text"], "report"), brief(out)


@case("C5 no microphone at all, then one appears")
def c5(r):
    ready(); r.start(); out = []
    plug("hifi", False); plug("cable", False)
    r.field(); r.clear(); r.mark(); K.tap("f9"); time.sleep(3); out.append((r.state(), r.msgs(), device_line(r)))
    r.c("app.post('cancel')"); time.sleep(.5)
    plug("cable", True); A.set_default_by(CABLE)
    b = r.take("meeting", cable="CABLE Input"); out.append((b, device_line(r)))
    return bool(out[0][1]) and out[0][0] == "idle" and said(b["text"], "meeting"), brief(out)


@case("C6 Refresh in Settings lists a new device and keeps the pick (B2)")
def c6(r):
    ready(hifi=False); r.start(); settings(r); r.c("win()._show_page('Audio')"); time.sleep(1); out = []
    out.append(r.c(f"pick(win().input_combo, {CABLE!r})"))
    plug("hifi", True); A.set_default_by(CABLE)
    r.click("win()._devices_refresh_button"); time.sleep(1.2)
    out += [r.c("win()._devices_refresh_button.text()"), r.c("print(json.dumps(combo(win().input_combo)))"), r.c("print(json.dumps(combo(win().sys_device_combo)))")]
    cur, items = json.loads(out[2]); r.shot("c6")
    listed = any("Hi-Fi Cable Output" in x for x in items)
    plug("hifi", False); r.click("win()._devices_refresh_button"); time.sleep(1.2)
    cur2, items2 = json.loads(r.c("print(json.dumps(combo(win().input_combo)))"))
    return CABLE in cur and listed and CABLE in cur2 and not any("Hi-Fi" in x for x in items2), brief(out + [cur2, items2])


@case("C7 Refresh in the wizard keeps the pick (B32)")
def c7(r):
    ready(hifi=False); r.start(write=False); r.wait("wiz() is not None", timeout=15); time.sleep(.5); out = []
    for _ in range(3):
        r.c("later(wiz().next)"); time.sleep(.6)
    out.append(r.c("wiz().currentPage().title()")); out.append(r.c(f"pick(wiz().input_combo, {CABLE!r})"))
    plug("hifi", True); A.set_default_by(HIFI)
    r.click("wiz()._devices_refresh_button"); time.sleep(1.2)
    out += [r.c("wiz()._devices_refresh_button.text()"), r.c("print(json.dumps(combo(wiz().input_combo)))")]
    cur, items = json.loads(out[3]); r.shot("c7")
    r.c("later(wiz().next)"); time.sleep(.5); r.c("later(wiz().accept)"); time.sleep(2)
    cfg = r.read_cfg(); out.append([cfg["input_device"], cfg["input_device_name"]])
    return CABLE in cur and any("Hi-Fi" in x for x in items) and CABLE in cfg["input_device_name"], brief(out)


@case("C8 microphone test and transcription test after unplug and replug")
def c8(r):
    ready(); r.start(); pick_mic(r, HIFI); settings(r); r.c("win()._show_page('Audio')"); time.sleep(.8); out = []
    def mic(cable):
        r.c("win().mic_test_button.click()"); time.sleep(.3); st = r.c("win().mic_test.is_running() if callable(win().mic_test.is_running) else win().mic_test.is_running")
        A.play(speech("fox"), cable); time.sleep(2.5); return st, r.c("win().mic_status.text()"), r.c("dlg()")
    def tx(cable):
        r.c("win()._show_page('Engine'); later(win().tx_test_button.click)"); time.sleep(.8)
        A.play(speech("fox"), cable); r.wait("win()._diag_busy", "False", 60); return r.c("win().diag_status.text()"), r.c("dlg()")
    out.append(("mic", mic("Hi-Fi Cable Input"))); out.append(("tx", tx("Hi-Fi Cable Input")))
    plug("hifi", False)
    out.append(("mic, unplugged", mic("CABLE Input"))); out.append(("combo", r.c("win().input_combo.currentText()"))); out.append(("tx, unplugged", tx("CABLE Input")))
    plug("hifi", True); A.set_default_by(CABLE)
    r.c("win()._show_page('Audio')"); out.append(("mic, back", mic("Hi-Fi Cable Input"))); out.append(("combo", r.c("win().input_combo.currentText()"))); out.append(("tx, back", tx("Hi-Fi Cable Input")))
    r.c("later(win().close)"); time.sleep(.5)
    b = r.take("meeting", cable="Hi-Fi Cable Input"); out.append(b)
    ok = said(out[1][1][0], "fox") and said(out[7][1][0], "fox") and said(b["text"], "meeting")
    return ok, brief(out)


@case("C9 devices change while a kept recording plays")
def c9(r):
    ready(); r.start(); pick_mic(r, HIFI); a = r.take("long", cable="Hi-Fi Cable Input"); out = [a["text"]]
    wav = str(next(r.takes.glob("*.wav")))
    out.append(r.c(f"print(app.player.play({wav!r}))")); time.sleep(1); out.append(("playing", r.c("app.player.playing")))
    plug("hifi", False)
    b = r.take("fox", cable="CABLE Input"); out.append((b, device_line(r)))
    if not b["started"]:
        b = r.take("fox", cable="CABLE Input"); out.append(("again", b, device_line(r)))
    return said(b["text"], "fox"), brief(out)


@case("C10 a take is refused while another stream is open, and works after it", base=False)
def c10(r):
    ready(); r.start(); pick_mic(r, HIFI); r.take("fox", cable="Hi-Fi Cable Input"); out = []
    out.append(r.c("import sounddevice as sd\ntry:\n    from listen_to_me import device_scan\n    app._s = sd.InputStream(channels=1, samplerate=44100, callback=lambda *a: None); app._s.start(); device_scan.hold(app._s); print('open')\nexcept ImportError: print('no device_scan (base)')"))
    plug("hifi", False); r.field(); r.clear(); r.mark(); K.tap("f9"); time.sleep(2.5)
    out.append((r.state(), r.msgs(), device_line(r))); refused = out[-1][0] == "idle" and any("have just changed" in m for m in out[-1][1])
    r.c("app.post('cancel')"); r.c("app._s.stop(); app._s.close()"); time.sleep(1)
    b = r.take("meeting", cable="CABLE Input"); out.append((b, device_line(r)))
    return refused and said(b["text"], "meeting"), brief(out)


SYS = {"system_audio": {"hotkey": "<f10>"}}


@case("C11 system audio, automatic loopback device")
def c11(r):
    ready(); r.start(**SYS); out = []
    pref = r.c("from listen_to_me import system_audio as S; print(json.dumps([c['name'] for c in S.loopback_candidates()]))"); out.append(pref)
    first = json.loads(pref)[0]; cable = "Hi-Fi Cable Input" if "Hi-Fi" in first else "CABLE Input"
    x = r.take("report", "f10", cable=cable); out.append((x, device_line(r), r.c("app.recording_source")))
    y = r.take("fox", "f9", cable="CABLE Input"); out.append(y)
    return "[Loopback]" in first and said(x["text"], "report") and said(y["text"], "fox"), brief(out)


@case("C12 system audio device picked, unplugged, replugged (B27)")
def c12(r):
    ready(); r.start(**SYS); settings(r); r.c("win()._show_page('Audio')"); time.sleep(.8); out = []
    out.append(r.c("print(json.dumps(combo(win().sys_device_combo)))"))
    out.append(r.c("pick(win().sys_device_combo, 'Hi-Fi Cable Input')")); r.c("win().apply_button.click()"); time.sleep(.5); out.append(r.read_cfg()["system_audio"].get("device_name"))
    r.c("later(win().close)"); time.sleep(.5)
    a = r.take("report", "f10", cable="Hi-Fi Cable Input"); out.append((a, device_line(r)))
    plug("hifi", False)
    b = r.take("fox", "f10", cable="CABLE Input"); out.append(("unplugged", b, device_line(r)))
    plug("hifi", True); A.set_default_by(CABLE); A.set_default_by("CABLE Input", "render")
    c = r.take("meeting", "f10", cable="Hi-Fi Cable Input"); out.append(("replugged", c, device_line(r)))
    return said(a["text"], "report") and said(b["text"], "fox") and len(b["msgs"]) >= 1 and said(c["text"], "meeting"), brief(out)


@case("C13 'Other input devices' as system audio (B27)")
def c13(r):
    ready(); r.start(**SYS); settings(r); r.c("win()._show_page('Audio')"); time.sleep(.8); out = []
    rows = json.loads(r.c("print(json.dumps(combo(win().sys_device_combo)))"))[1]; out.append(rows)
    other = [x for x in rows if "Primary Sound Capture" in x or "Sound Mapper" in x]
    out.append(other); out.append(r.c(f"pick(win().sys_device_combo, {other[0]!r})")); r.c("win().apply_button.click()"); time.sleep(.5)
    r.c("later(win().close)"); time.sleep(.4)
    a = r.take("report", "f10", cable="CABLE Input"); out.append((a, device_line(r)))
    return said(a["text"], "report") and not a["msgs"], brief(out)


@case("C14 PortAudio re-init on the Qt main thread, 30 times, then a take", base=False)
def c14(r):
    ready(); r.start(**SYS); r.take("fox"); times = []
    for i in range(30):
        if i % 10 == 5:
            plug("hifi", (i // 10) % 2 == 1, .6)
        t = r.c("t = time.perf_counter(); s = app._rescan_devices(); print(round(time.perf_counter() - t, 3), s)")
        times.append(t)
        if t.startswith(("TIMEOUT", "NOCTL")):
            return False, brief(times)
    plug("hifi", True); A.set_default_by(CABLE)
    a = r.take("meeting"); b = r.take("report", "f10", cable="Hi-Fi Cable Input")
    nums = [float(t.split()[0]) for t in times]
    return said(a["text"], "meeting") and all(t.endswith("True") for t in times), f"min {min(nums)} max {max(nums)} s; " + brief([a, b, device_line(r)])


def pulled(r, pick):
    ready(default=CABLE if pick else HIFI); r.start(); out = [pick and pick_mic(r, HIFI)]
    r.field(); r.clear(); r.mark(); K.tap("f9"); r.wait("app.state", "recording", 5, .1)
    A.play(speech("fox"), "Hi-Fi Cable Input"); out.append(("pnputil while the stream is open", plug("hifi", False, .1), A.pnp_state(IDS["hifi"]), "Windows lists", mme())); seen = []
    for _ in range(12):
        t = time.time(); s = r.c("app.state", timeout=8); seen.append((s, round(time.time() - t, 1))); time.sleep(.4)
    out.append(seen); t = time.time()
    if r.state() == "recording":
        K.tap("f9")
    idle = r.wait_idle(60); out += [("idle after", round(time.time() - t, 1), idle), r.text(), r.msgs(), device_line(r)]
    b = r.take("meeting", cable="CABLE Input"); out.append(b)
    return idle and said(r.hist()[0] if len(r.hist()) == 1 else r.hist()[-1], "meeting") and any(said(h, "fox") for h in r.hist()) and max(x[1] for x in seen) < 3, brief(out)


@case("C18 system audio 'Automatic' records the output that is the Windows default", repeat=1)
def c18(r):
    ready(); out = []; ok = True
    for render, cable, wav in (("CABLE Input", "CABLE Input", "report"), ("Hi-Fi Cable Input", "Hi-Fi Cable Input", "meeting")):
        d = A.set_default_by(render, "render"); r.start(**SYS); x = r.take(wav, "f10", cable=cable); good = said(x["text"], wav); ok &= good
        out.append((good, d, A.defaults()["render"], x["text"], x["msgs"], device_line(r), [l[-140:] for l in r.log().splitlines() if "auto-selected" in l]))
    A.set_default_by("CABLE Input", "render"); return ok, brief(out)


DIAG = "from listen_to_me import winmm, device_scan as d; import sounddevice as sd; print(winmm.recording_devices(), 'changed', d.inputs_changed(), 'scanned', d._scanned_inputs, 'PortAudio', [x.name for x in d.list_inputs() if x.hostapi == 'MME'])"


def mme():
    import ctypes
    w = ctypes.WinDLL("winmm"); out = []
    for i in range(w.waveInGetNumDevs()):
        b = ctypes.create_string_buffer(80); w.waveInGetDevCapsW(ctypes.c_size_t(i), b, 80); out.append(b.raw[8:72].decode("utf-16-le", "replace").split("\0")[0])
    return out


def after_pull(r, pick):
    """Every take after one whose microphone was pulled while it ran."""
    ready(default=CABLE if pick else HIFI); r.start(); out = [pick and pick_mic(r, HIFI)]
    r.field(); r.clear(); r.mark(); K.tap("f9"); r.wait("app.state", "recording", 5, .1); A.play(speech("fox"), "Hi-Fi Cable Input"); plug("hifi", False, 1.5)
    out.append(("pulled, take still open", mme(), r.c(DIAG))); K.tap("f9"); r.wait_idle(); out.append((r.text(), r.msgs())); good = []
    def again(label):
        d = r.c(DIAG); x = r.take("meeting", cable="CABLE Input"); good.append(said(x["text"], "meeting")); out.append((label, good[-1], x["text"], x["msgs"], device_line(r), "Windows", mme(), "app before", d))
    again("1st after"); again("2nd after"); time.sleep(20); again("20 s later")
    settings(r); r.c("win()._show_page('Audio')"); time.sleep(.6); r.mark(); r.c("win()._devices_refresh_button.click()"); time.sleep(1.5); out.append(("Refresh", r.c("win()._devices_refresh_button.text()"), r.c("print(json.dumps(combo(win().input_combo)))"), device_line(r))); r.c("later(win().close)"); time.sleep(.5)
    again("after Refresh"); plug("hifi", True); A.set_default_by(CABLE); again("after plugging it in again")
    r.start(fresh=False, write=False); again("after a restart of the app")
    return all(good[:5]), brief([good, out])


@case("C19 the takes after the picked microphone was pulled during one", repeat=1)
def c19(r):
    return after_pull(r, True)


@case("C20 the takes after the default microphone was pulled during one", repeat=1)
def c20(r):
    return after_pull(r, False)


def gone_during(r, pick, how):
    """The device really ends under the open stream; then the next takes."""
    import subprocess
    ready(default=CABLE if pick else HIFI); r.start(); out = [pick and pick_mic(r, HIFI)]; good = {}
    r.field(); r.clear(); r.mark(); K.tap("f9"); r.wait("app.state", "recording", 5, .1); A.play(speech("fox"), "Hi-Fi Cable Input")
    try:
        if how == "off":
            out.append(("endpoint off", A.show_endpoint(HIFI, False), "Windows lists", mme()))
        else:
            subprocess.run(["powershell", "-NoProfile", "-Command", "Restart-Service Audiosrv -Force"], capture_output=True); out.append(("audio service restarted", "Windows lists", mme()))
        seen = []
        for _ in range(12):
            t = time.time(); st = r.c("app.state", timeout=8); seen.append((st, round(time.time() - t, 1))); time.sleep(.4)
        t = time.time(); ended = r.state() != "recording"
        if not ended:
            K.tap("f9")
        idle = r.wait_idle(60); good["first text"] = idle and said(r.text(), "fox"); good["no freeze"] = max(x[1] for x in seen) < 3
        out += [("ended by itself", ended, "states", sorted(set(seen)), "idle after", round(time.time() - t, 1)), r.text(), r.msgs(), device_line(r)]
        for label in ("1st after", "2nd after"):
            x = r.take("meeting", cable="Hi-Fi Cable Input" if how != "off" else "CABLE Input"); good[label] = said(x["text"], "meeting"); out.append((label, x["text"], x["msgs"], device_line(r)))
    finally:
        A.show_endpoint(HIFI, True); time.sleep(1.5)
    x = r.take("report", cable="Hi-Fi Cable Input" if pick else "CABLE Input") if pick or A.set_default_by(CABLE) else {}
    good["device back"] = said(x["text"], "report"); out.append(("device back", x["text"], x["msgs"], device_line(r)))
    out.append([l[-220:] for l in r.logfile.read_text(encoding="utf-8", errors="replace").splitlines() if "WARN" in l or "ERROR" in l])
    return all(good.values()), brief([good, out])


@case("C21 the picked microphone disappears for good during a take")
def c21(r):
    return gone_during(r, True, "off")


@case("C22 the default microphone disappears for good during a take")
def c22(r):
    return gone_during(r, False, "off")


@case("C23 Windows Audio restarts during a take")
def c23(r):
    return gone_during(r, True, "service")


@case("C15 the picked microphone is pulled in the middle of a take (BACKLOG 97)")
def c15(r):
    return pulled(r, True)


@case("C16 the default microphone is pulled in the middle of a take")
def c16(r):
    return pulled(r, False)


@case("C17 Windows Audio restarts between two takes")
def c17(r):
    import subprocess
    ready(); r.start(); a = r.take("fox")
    subprocess.run(["powershell", "-NoProfile", "-Command", "Restart-Service Audiosrv -Force"], capture_output=True); time.sleep(3)
    b = r.take("meeting"); c = b if said(b["text"], "meeting") else r.take("meeting")
    return said(a["text"], "fox") and said(c["text"], "meeting"), brief([a, b, c, device_line(r)])
