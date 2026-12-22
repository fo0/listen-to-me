"""TEMPORARY (#534): the tray menu gives the front back (W1), where it cannot."""
import json, subprocess, time

import pyperclip

import winaudio as A
import winkeys as K
from lane_dictation import brief, promote, ps, said, tray_choose, tray_entry, tray_open, tray_take
from rig import case, speech


def tray_app(r, **cfg):
    r.start(**cfg); time.sleep(2); promote(r); time.sleep(3)


def flyout():
    """Opens the flyout behind the arrow; the middle of our icon in it."""
    arrow = K.uia("Show Hidden Icons|hidden icons", "^Shell_TrayWnd$"); found = []
    if arrow:
        K.click(*arrow[0][:2]); time.sleep(1); found = K.uia("^Listen To Me", "^(TopLevelWindowForOverflowXamlIsland|NotifyIconOverflowWindow)$")
    if not found:
        raise RuntimeError(f"no icon in the flyout; arrow {arrow}, named: {K.uia('.', '^(TopLevelWindowForOverflowXamlIsland|NotifyIconOverflowWindow)$')[:12]}")
    print("   flyout:", arrow[0], found[0]); return found[0][:2]


@case("E9 tray icon in the overflow flyout: Start and Stop from its menu", repeat=1)
def e9(r):
    ps("Get-ChildItem 'HKCU:\\Control Panel\\NotifyIconSettings' -EA SilentlyContinue | % { Set-ItemProperty $_.PSPath IsPromoted 0 -Type DWord }"); time.sleep(1); r.start(); time.sleep(3)
    try:
        return tray_take(r, at=flyout)
    finally:
        r.shot("e9")


def lost(r, m, clip):
    return {"message names what is in front": any("the taskbar has the focus" in x.lower() or "the desktop has the focus" in x.lower() for x in m), "text on the clipboard": said(clip, "fox"), "in the history": len(r.hist()) == 1}


@case("E10 the window is closed while recording, then Stop in the tray menu", repeat=1)
def e10(r):
    out = []; ok = True
    for how in ("closed before the menu", "closed while the menu is open"):
        tray_app(r); r.field(); r.clear(); r.mark(); pyperclip.copy("OLD CLIP"); K.tap("f9"); st = r.wait("app.state", "recording", 5, .1); A.play(speech("fox"))
        down = K.minimize_all(but=(K.find("FIELD", r.fieldproc.pid),))
        if how == "closed before the menu":
            r.fieldproc.kill(); time.sleep(1); f0 = K.fronts(3); tray_open(r)
        else:
            f0 = K.fronts(2); tray_open(r); r.fieldproc.kill(); time.sleep(.5)
        tray_entry(r, "Stop"); f1 = K.fronts(8); r.wait_idle(); m, clip = r.msgs(), pyperclip.paste(); r.shot("e10-" + how.split()[1]); good = {"started": st, **lost(r, m, clip)}; ok &= all(good.values()); r.fieldproc = None
        out.append((how, good, "minimized first", down, "in front before the menu", f0, "after Stop", f1, m, clip, [x[-90:] for x in r.log().splitlines() if "in front" in x or "inserted" in x])); r.stop()
    return ok, brief(out)


@case("E11 a hotkey take right after another entry of the tray menu (language)", repeat=1)
def e11(r):
    tray_app(r); r.field(); r.clear(); r.mark(); pyperclip.copy("OLD CLIP"); tray_open(r); tray_entry(r, "Dictation language"); time.sleep(.8); r.shot("e11-menu"); tray_entry(r, "Auto", "app.tray._language_menu"); time.sleep(.3); f0 = K.fronts(3)
    lang = r.c("app.cfg['language']"); K.tap("f9"); st = r.wait("app.state", "recording", 5, .1); A.play(speech("fox")); time.sleep(.3); K.tap("f9"); r.wait_idle(); f1 = K.fronts(1); m, clip, t = r.msgs(), pyperclip.paste(), r.text()
    good = lost(r, m, clip); fine = st and lang == "auto" and (all(good.values()) or said(t, "fox") and clip == "OLD CLIP")
    r.clear(); K.click(200, 150); time.sleep(.4); y = r.take("meeting"); return fine and said(y["text"], "meeting"), brief([lang, "in front", f0, f1, "field", t, good, m, clip, "after a click into FIELD", y])


@case("E12 tray menu: Record system audio, Stop; and Cancel recording gives the front back", repeat=1)
def e12(r):
    tray_app(r); r.field(); r.clear(); r.mark(); pyperclip.copy("OLD CLIP"); tray_choose(r, "Record system audio"); st = r.wait("app.state", "recording", 5, .1); f0 = K.fronts(2); A.play(speech("report")); time.sleep(.3)
    entries = r.c("[a.text() for a in app.tray._menu.actions() if a.isVisible() and a.isEnabled()][:6]"); tray_choose(r, "Stop"); f1 = K.fronts(6); r.wait_idle(); t, m, clip = r.text(), r.msgs(), pyperclip.paste()
    K.tap("f9"); r.wait("app.state", "recording", 5, .1); time.sleep(.6); tray_choose(r, "Cancel"); f2 = K.fronts(4); r.wait_idle()
    good = [st, said(t, "report"), not m, clip == "OLD CLIP", f0[-1][1] == f1[-1][1] == f2[-1][1] == "FIELD", len(r.hist()) == 1]; return all(good), brief([good, entries, f0, f1, f2, t, m])


@case("E13 the taskbar or the desktop in front, hotkey take: message and clipboard", repeat=1)
def e13(r):
    out = []; ok = True; r.start()
    for what, name in (("desktop", "the desktop has the focus"), ("taskbar", "the taskbar has the focus")):
        r.field(); r.clear(); r.mark(); pyperclip.copy("OLD CLIP"); (K.minimize_all(), time.sleep(.6), K.click(1500, 800)) if what == "desktop" else K.click(4, 1070); time.sleep(.6); f0 = K.fronts(2)
        K.tap("f9"); r.wait("app.state", "recording", 5, .1); A.play(speech("fox")); time.sleep(.3); K.tap("f9"); r.wait_idle(); m, clip = r.msgs(), pyperclip.paste(); lines = r.log().splitlines(); at = [next((x[11:23] for x in lines if w in x), None) for w in (" transcribed ", "transcript not inserted")]; good = any(name in x.lower() for x in m) and said(clip, "fox") and r.text() == ""; ok &= good; out.append((good, what, f0, m, clip, r.text(), "transcribed and refused at", at))
    return ok, brief(out)


FLYOUTS = {"Quick Settings": "win+a", "notifications": "win+n", "Start": "win", "Search": "win+s", "Task View": "win+tab"}


def shown(r, how):
    """Opens a part of the shell over the user's window; who is in front then."""
    if how == "volume":
        icon = [e for e in K.uia("Speakers|Volume|Headphones|Sound", "^Shell_TrayWnd$")]
        if not icon:
            return [["no volume icon", ""]]
        K.click(*icon[0][:2])
    else:
        K.tap(FLYOUTS[how])
    time.sleep(1.5); return K.fronts(2)


def tray_choose_again(r, word):
    for n in range(3):  # the first click may only close what is open
        if tray_open(r, "flyout-menu") == "True":
            tray_entry(r, word); return n + 1
    return 0


@case("E14 Quick Settings, notifications, Start, Search, Task View open, then the tray menu", repeat=1)
def e14(r):
    out, good, there = [], {}, 0; tray_app(r)
    for how in [*FLYOUTS, "volume"]:
        r.field(); r.clear(); r.mark(); pyperclip.copy("OLD CLIP"); f0 = shown(r, how); r.shot("e14-" + how.replace(" ", "-")); n1 = tray_choose_again(r, "Start recording"); st = r.wait("app.state", "recording", 5, .1); time.sleep(.3); f1 = K.fronts(2, .1); A.play(speech("fox")); time.sleep(.3)
        f2 = shown(r, how); n2 = tray_choose_again(r, "Stop"); f3 = K.fronts(8); r.wait_idle(); t, m, clip = r.text(), r.msgs(), pyperclip.paste(); over = f0[-1][1] != "FIELD"; there += over
        good[how] = st and said(t, "fox") and not [x for x in m if "No sound" not in x] and clip == "OLD CLIP" and f1[-1][1] == f3[-1][1] == "FIELD"; out.append((how, "in front" if over else "NOT in front", f0, n1, f1, f2, n2, f3, t, m)); K.tap("esc"); time.sleep(.5)
    return all(good.values()) and there >= 3, brief([good, out])


@case("E15 language, microphone, assistant and pause changed in the tray, a hotkey take after each", repeat=1)
def e15(r):
    out, good = [], {}; tray_app(r, assistant={"enabled": True, "base_url": "http://127.0.0.1:9/v1"})
    def visit(entry, sub=None, word=None):
        tray_open(r); tray_entry(r, entry)
        if sub:
            time.sleep(1.2); tray_entry(r, word, sub)
        time.sleep(.4); return K.fronts(3)
    for what, visits, check in (("assistant off", [("Assistant post",)], "app.cfg['assistant']['enabled']"), ("language", [("Dictation language", "app.tray._language_menu", "Auto")], "app.cfg['language']"), ("microphone", [("Microphone", "app.tray._mic_menu", "CABLE Output")], "app.cfg['input_device']"), ("pause and resume", [("Pause hotkey",), ("hotkey",)], "app.hotkey_paused"), ("overlay", [("floating icon",)], "app.cfg['overlay']['enabled']"), ("unload", [("Unload model",)], "app.state")):
        r.field(); before = r.c(check); f = [visit(*v) for v in visits]; after = r.c(check); x = r.take("fox", focus=False, clear=False); t = r.text(); r.clear(); time.sleep(.2)
        good[what] = all(y[-1][1] == "FIELD" for y in f) and said(t, "lazy"); out.append((what, before, after, f, t, x["msgs"]))
    return all(good.values()), brief([good, out])


@case("E16 the window's taskbar button is clicked just as the transcription ends", repeat=1)
def e16(r):
    from lane_dictation import edit_text
    out = []; tally = {}; r.start(); r.c("front_spy()"); r.take("fox"); pad = subprocess.Popen(["notepad.exe"]); time.sleep(4); h = next(h for h, t, p in K.windows() if "Notepad" in t); r.field(); button = [b for b in K.uia("FIELD|[Pp]ython", "^Shell_TrayWnd$") if b[3] != "Pane"]; print("   button", button)
    try:
        for d in range(12):
            wait = .25 + d * .06; r.field(); r.clear(); K.focus(h); [K.u32.SendMessageW(e, 0xC, 0, None) for e in edits(h)] ; r.mark(); pyperclip.copy("OLD CLIP"); K.tap("f9"); r.wait("app.state", "recording", 5, .1); A.play(speech("fox")); time.sleep(.2); r.c("front_spy()"); K.tap("f9"); time.sleep(wait); t0 = time.time() % 1000; K.press(*button[0][:2]); r.wait_idle(); time.sleep(.4)
            t, m, clip, spied = r.text(), r.msgs(), pyperclip.paste(), r.c("app._fs"); other = str(edit_text(h)); where = "FIELD" if "lazy" in t else "Notepad" if "lazy" in other else "clipboard" if "lazy" in clip else "lost"; tally[where] = tally.get(where, 0) + 1; hit = "taskbar" in spied or "None" in spied; tally["taskbar seen"] = tally.get("taskbar seen", 0) + hit; out.append((round(wait, 2), where, round(t0, 2), spied, m))
        return not tally.get("lost") and not tally.get("clipboard") and tally["taskbar seen"] > 0, brief([tally, out])
    finally:
        pad.kill()


def edits(top):
    import ctypes
    from ctypes import wintypes
    out = []; PROC = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    def cb(h, _):
        if "Edit" in K.cls(h):
            out.append(h)
        return True
    K.u32.SendMessageW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, ctypes.c_void_p]; K.u32.EnumChildWindows(top, PROC(cb), 0); return out
