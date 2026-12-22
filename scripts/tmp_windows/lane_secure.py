"""TEMPORARY (#534): Windows takes no typing — another desktop has the input."""
import subprocess, time

import pyperclip

import winaudio as A
import winkeys as K
from lane_dictation import brief, said
from rig import case, speech


def words(x):
    return " ".join(x.split())


def refused(r, m, clip, t):
    return {"message": any("Windows took no typing" in x and "clipboard" in x for x in m), "text on the clipboard": said(clip, "lazy"), "field empty": t == ""}


def end_locked(r, lock, unlock):
    """The take ends, then the lock screen comes before the text is inserted."""
    r.field(); r.clear(); r.mark(); pyperclip.copy("OLD CLIP"); K.tap("f9"); st = r.wait("app.state", "recording", 5, .1); A.play(speech("fox")); time.sleep(.2); K.tap("f9"); ok = lock(); d = K.input_desktop(); r.wait_idle(); m, clip = r.msgs(), pyperclip.paste(); log = [x[11:230] for x in r.log().splitlines() if "typ" in x or "insert" in x or "transcribed" in x]; unlock(); time.sleep(.6); return st, ok, d, m, clip, r.text(), log


@case("A18 'Simulate typing' while another desktop has the input, as with a UAC prompt", repeat=1)
def a18(r):
    r.start(injection_mode="type"); r.take("fox"); x = end_locked(r, lambda: K.secure(True), lambda: K.secure(False)); good = refused(r, x[3], x[4], x[5]); r.clear(); y = r.take("meeting"); good["and the next take is typed"] = said(y["text"], "tomorrow") and not y["msgs"]; return all(good.values()), brief([good, x, y])


@case("A19 live typing while another desktop has the input: until the end, and for a moment", repeat=1)
def a19(r):
    out, good = [], {}; r.start(live_typing=True, injection_mode="type"); r.take("fox")
    for how in ("to the end", "for 3 s"):
        r.field(); r.clear(); r.mark(); pyperclip.copy("OLD CLIP"); K.tap("f9"); r.wait("app.state", "recording", 5, .1); p = A.play(speech("long"), wait=False); end = time.time() + 12
        while time.time() < end and not r.text().strip():
            time.sleep(.1)
        first = r.text(); ok = K.secure(True); d = K.input_desktop()
        if how == "for 3 s":
            time.sleep(3); K.secure(False); p.communicate(timeout=60); time.sleep(.5); K.tap("f9"); r.wait_idle()
        else:
            p.communicate(timeout=60); time.sleep(.5); r.c("app.post('toggle')"); r.wait_idle(); K.secure(False)
        time.sleep(.6); t, m, clip, hist = r.text(), r.msgs(), pyperclip.paste(), r.hist()[-1]; rest = "" if clip == "OLD CLIP" else clip
        good[how] = bool(first.strip()) and words(t + " " + rest) == words(hist) and (any("Windows took no typing" in x and "clipboard" in x for x in m) and rest != "" if how == "to the end" else not m and rest == ""); out.append((how, ok, d, "typed before", first, "in the field", t, "clipboard", clip, "history", hist, m, [x[11:200] for x in r.log().splitlines() if "Windows did not" in x or "untyped" in x][:4]))
    return all(good.values()), brief([good, out])


@case("A21 paste mode while another desktop has the input (older than the fixes?)", repeat=1)
def a21(r):
    r.start(); r.take("fox"); x = end_locked(r, lambda: K.secure(True), lambda: K.secure(False)); return said(x[5], "lazy") or said(x[4], "lazy") or bool(x[3]), brief(["in the field" if said(x[5], "lazy") else "on the clipboard" if said(x[4], "lazy") else "only in the history", x])


@case("A20 'Simulate typing' behind the real lock screen", repeat=1)
def a20(r):
    import ctypes
    r.start(injection_mode="type"); r.take("fox"); x = end_locked(r, lambda: (ctypes.windll.user32.LockWorkStation(), time.sleep(.25))[0], lambda: None); good = refused(r, x[3], x[4], x[5]); print("   desktop with the input now:", K.input_desktop()); return all(good.values()), brief([good, x])
