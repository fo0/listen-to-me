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
        K.tap("f9"); r.wait("app.state", "recording", 5, .1); A.play(speech("fox")); time.sleep(.3); K.tap("f9"); r.wait_idle(); m, clip = r.msgs(), pyperclip.paste(); good = any(name in x.lower() for x in m) and said(clip, "fox") and r.text() == ""; ok &= good; out.append((good, what, f0, m, clip, r.text()))
    return ok, brief(out)
