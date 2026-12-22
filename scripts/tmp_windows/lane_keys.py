"""TEMPORARY (#534): overlapping hotkeys, held keys, push-to-mute (d)."""
import json, time

import winaudio as A
import winkeys as K
from lane_dictation import brief, said, settings
from rig import Hold, case, speech

MIC, SYS = "<ctrl>+<alt>+<space>", "<ctrl>+<alt>+<shift>+<space>"
VKS = {"ctrl": (0xA2, 0xA3, 0x11), "shift": (0xA0, 0xA1, 0x10), "alt": (0xA4, 0xA5, 0x12)}


class Watch:
    """Every key event of the desktop, who sent it included."""

    def __enter__(self):
        from pynput import keyboard
        self.ev = []
        def f(msg, d):
            self.ev.append((time.time(), "dn" if msg in (0x100, 0x104) else "up", d.vkCode, "user" if d.dwExtraInfo == K.MARK else "app"))
            return True
        self.l = keyboard.Listener(win32_event_filter=f); self.l.start(); self.l.wait(); time.sleep(.1); return self

    def __exit__(self, *a):
        self.l.stop()

    def app(self, since=0):
        return [(round(t - since, 3), d, hex(v)) for t, d, v, who in self.ev if who == "app"]


def events(r):
    return json.loads(r.c("print(json.dumps(app._ev)); app._ev.clear()"))


def finish(r):
    r.c("app.post('cancel')"); r.wait("app.state", "idle", 60, .1); time.sleep(.25)


def overlap(r, mode, small, large, rounds=5):
    keys = lambda c: c.replace("<", "").replace(">", "")
    r.start(hotkey=small, hotkey_mode=mode, system_audio={"hotkey": large, "hotkey_mode": mode}); r.field(); r.c("spy()"); bad, trace = [], []
    for i in range(rounds):
        for combo, want in ((large, "system"), (small, "mic")):
            r.mark()
            if mode == "hold":
                h = Hold(keys(combo)); time.sleep(1.0)
            else:
                K.tap(keys(combo)); time.sleep(.6)
            got = r.c("print(app.state, app.recording_source)")
            if mode == "hold":
                h.release()
            else:
                K.tap(keys(combo))
            time.sleep(.6); after = r.state(); finish(r); ev = events(r); m = r.msgs()
            trace.append((want, got, after, ev))
            if got != f"recording {want}" or after == "recording" or any("already" in x for x in m):
                bad.append((i, want, got, after, ev, m))
    return not bad and not K.stuck(), f"bad={brief(bad)} stuck={K.stuck()} last={brief(trace[-2:])}"


@case("D1 toggle: Ctrl+Alt+Space and Ctrl+Alt+Shift+Space (B3)")
def d1(r):
    return overlap(r, "toggle", MIC, SYS)


@case("D2 hold: Ctrl+Alt+Space and Ctrl+Alt+Shift+Space (B3)")
def d2(r):
    return overlap(r, "hold", MIC, SYS)


@case("D3 toggle: F9 and Ctrl+F9 (B3)")
def d3(r):
    return overlap(r, "toggle", "<f9>", "<ctrl>+<f9>")


@case("D4 hold: F9 and Ctrl+F9 (B3)")
def d4(r):
    return overlap(r, "hold", "<f9>", "<ctrl>+<f9>")


@case("D5 Apply while a hold hotkey is down ends the take on release (B24)")
def d5(r):
    r.start(hotkey_mode="hold"); settings(r); r.c("win()._show_page('General')"); time.sleep(.3); r.c("spy()"); out = []
    for combo in ("f9",):
        r.mark(); h = Hold(combo); r.wait("app.state", "recording", 5, .1)
        r.c("win().chk_append_space.toggle()"); r.click("win().apply_button"); time.sleep(.6)
        mid = r.state(); h.release(); time.sleep(.6); aft = r.state(); out.append((mid, aft, r.log()[-600:])); r.wait_idle()
    # ... and the hotkey itself changed while it is held
    r.mark(); h = Hold("f9"); r.wait("app.state", "recording", 5, .1); r.c("win().hotkey_edit.setText('<f8>')"); r.click("win().apply_button"); time.sleep(.6)
    mid2 = r.state(); h.release(); time.sleep(.8); aft2 = r.state(); r.wait_idle(); time.sleep(.3)
    h = Hold("f8"); time.sleep(.8); new = r.state(); h.release(); time.sleep(.5); newaft = r.state(); r.wait_idle()
    h = Hold("f9"); time.sleep(.6); old = r.state(); h.release(); finish(r)
    out += [mid2, aft2, new, newaft, old]
    return mid == mid2 == new == "recording" and aft != "recording" and aft2 != "recording" and newaft != "recording" and old == "idle", brief(out)


def lost_up(name):
    i = K.IN(1); v = K.vk(name); i.u.ki = K.KI(v, K.u32.MapVirtualKeyW(v, 0), 2, 0, K.LOST); K._send(i)


@case("D6 a release that no listener sees (Win+L, elevated window)", base=False)
def d6(r):
    out = []
    # Shift of the larger hotkey lost: the smaller one must work again.
    r.start(hotkey=MIC, system_audio={"hotkey": SYS}); r.field(); r.c("spy()")
    K.key("shift", True); time.sleep(.1); lost_up("shift"); time.sleep(1.4)
    K.tap("ctrl+alt+space"); time.sleep(.6); a = r.c("print(app.state, app.recording_source)"); K.tap("ctrl+alt+space"); time.sleep(.4); finish(r); out.append(a)
    # Hold mode, release lost, Apply afterwards: registers, does not wait forever.
    r.start(hotkey_mode="hold"); settings(r); r.mark(); K.key("f9", True); r.wait("app.state", "recording", 5, .1); lost_up("f9"); time.sleep(1.5)
    out.append(("still", r.state())); r.click("win().home.record_button"); r.wait_idle()
    r.c("win().hotkey_edit.setText('<f8>')"); r.click("win().apply_button"); time.sleep(1.5); out.append(r.log()[-500:])
    h = Hold("f8"); time.sleep(.8); b = r.state(); h.release(); time.sleep(.5); c = r.state(); r.wait_idle(); out += [b, c]
    return a == "recording mic" and b == "recording" and c != "recording", brief(out)


def mute(*targets):
    return {"integrations": {"mute_while_recording": True, "targets": [{"name": n, "enabled": True, "mode": m, "hotkey": k} for n, m, k in targets]}}


@case("D7 push-to-mute with modifiers is let go at once (B30)")
def d7(r):
    res, ok = [], True
    for mode, target in (("toggle", "<ctrl>+<shift>+<f8>"), ("hold", "<ctrl>+<shift>+<f8>"), ("toggle", "<alt>+<f7>"), ("toggle", "<f7>")):
        r.start(hotkey_mode=mode, **mute(("P2M", "hold", target)))
        with Watch() as w:
            h = r.take("fox", stop=False, hold=mode == "hold")
            names = [x.strip("<>") for x in target.split("+")]
            during = [K.is_down(n) for n in names]
            t = time.time(); h.release() if mode == "hold" else K.tap("f9")
            for _ in range(300):
                if not any(K.is_down(n) for n in names): break
                time.sleep(.01)
            released = round(time.time() - t, 2)
            r.wait("app.state", "idle", 60, .05); took = round(time.time() - t, 2); time.sleep(.5)
            line = [mode, target, during, released, took, r.text(), r.msgs(), K.stuck(), w.app(t)]
        good = all(during) and released < .7 and said(r.text(), "fox") and not K.stuck(); ok &= good; res.append((good, line))
    return ok, brief(res)


@case("D8 Quit in the middle of a muted take leaves no key down")
def d8(r):
    out = []
    for target in ("<ctrl>+<shift>+<f8>", "<alt>+<shift>+m"):
        r.start(**mute(("P2M", "hold", target))); r.field(); K.tap("f9"); r.wait("app.state", "recording", 5, .1); time.sleep(.6)
        before = K.stuck(); r.c("later(app._quit)", timeout=4); gone = r.gone(15); time.sleep(.3); out.append((target, before, gone, K.stuck()))
    return all(b and g and not s for _t, b, g, s in out), brief(out)


@case("D9 Slack's Ctrl+Shift+Space next to a Ctrl+Space hotkey (B4)")
def d9(r):
    out, ok = [], True
    for mode in ("toggle", "hold"):
        r.start(hotkey="<ctrl>+<space>", hotkey_mode=mode, **mute(("Slack", "toggle", "<ctrl>+<shift>+<space>"))); r.field(); r.c("spy()"); r.mark()
        with Watch() as w:
            h = r.take("fox", "ctrl+space", stop=False, hold=mode == "hold")
            mid = r.state(); h.release() if mode == "hold" else K.tap("ctrl+space"); r.wait_idle(); time.sleep(2); ev = events(r)
        n = sum(1 for e in ev if e[0] == "hotkey_press"); want = 2 if mode == "toggle" else 1
        good = mid == "recording" and n == want and r.state() == "idle" and said(r.text(), "fox"); ok &= good; out.append((good, mode, ev, r.text(), r.msgs(), w.app()[:12]))
    return ok, brief(out)


@case("D10 Discord's Ctrl+Shift+M is tapped as real keys, once at each end")
def d10(r):
    r.start(**mute(("Discord", "toggle", "<ctrl>+<shift>+m"), ("Teams", "toggle", "<ctrl>+<shift>+m")))
    with Watch() as w:
        x = r.take("fox"); ev = w.app()
    ms = [e for e in ev if e[2] == "0x4d" and e[1] == "dn"]
    return len(ms) == 2 and said(x["text"], "fox") and not K.stuck(), brief([x, ev])


@case("D11 push-to-mute during a take of the system-audio hotkey")
def d11(r):
    r.start(system_audio={"hotkey": "<ctrl>+<f9>", "hotkey_mode": "toggle"}, **mute(("P2M", "hold", "<ctrl>+<shift>+<f8>"))); r.field(); r.c("spy()"); out = []
    for i in range(3):
        r.mark(); K.tap("f9"); time.sleep(1.0); a = r.c("print(app.state, app.recording_source)"); K.tap("f9"); time.sleep(.6); b = r.state(); finish(r)
        K.tap("ctrl+f9"); time.sleep(1.0); c = r.c("print(app.state, app.recording_source)"); K.tap("ctrl+f9"); time.sleep(.6); d = r.state(); finish(r); out.append((a, b, c, d, events(r), r.msgs()))
    ok = all(a == "recording mic" and b != "recording" and c == "recording system" and d != "recording" for a, b, c, d, *_ in out)
    return ok and not K.stuck(), brief(out) + str(K.stuck())


@case("D12 modifier-only hotkey Ctrl+Alt does not fire on Ctrl+Alt+X")
def d12(r):
    r.start(hotkey="<ctrl>+<alt>"); r.field(); r.c("spy()"); K.tap("ctrl+alt+k"); time.sleep(.5); a = r.state(); K.tap("ctrl+alt"); time.sleep(.5); b = r.state(); K.tap("ctrl+alt"); time.sleep(.5); c = r.state(); finish(r)
    return (a, b) == ("idle", "recording") and c != "recording", brief([a, b, c, events(r)])


@case("D13 pause: the hotkey sleeps, a take from the icon still ends (B25)")
def d13(r):
    r.start(); r.field(); r.c("app.post('toggle_hotkey_pause')"); time.sleep(.5); K.tap("f9"); time.sleep(.5); a = r.state(); r.click("app.overlay.win"); r.wait("app.state", "recording", 5); tip = r.c("app.overlay.win.toolTip()"); K.tap("f9"); time.sleep(.4); b = r.state(); time.sleep(.4); r.click("app.overlay.win"); time.sleep(.4); c = r.state(); r.wait_idle()
    r.c("app.post('toggle_hotkey_pause')"); time.sleep(.6); K.tap("f9"); time.sleep(.6); d = r.state(); finish(r)
    return a == "idle" and b == "recording" and c != "recording" and d == "recording" and "f9" not in tip.lower(), brief([a, b, c, d, tip])
