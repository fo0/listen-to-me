"""TEMPORARY (#534): dictation end to end (b) and where the text goes (e)."""
import ctypes, json, subprocess, sys, time
from ctypes import wintypes

import pyperclip

import winaudio as A
import winkeys as K
from rig import Hold, case, speech


def brief(x):
    return json.dumps(x, ensure_ascii=False)


def said(x, *words):
    return all(w in x.lower() for w in words)


@case("A1 toggle, Ctrl+Alt+Space, paste")
def a1(r):
    r.start(hotkey="<ctrl>+<alt>+<space>", wait=90); pyperclip.copy("OLD CLIP")
    x = r.take("fox", "ctrl+alt+space"); clip = pyperclip.paste()
    return said(x["text"], "fox", "lazy") and x["hist"] == [x["text"]] and clip == "OLD CLIP", brief(x) + f" clip={clip!r}"


@case("A2 hold, Ctrl+Alt+Space, paste")
def a2(r):
    r.start(hotkey="<ctrl>+<alt>+<space>", hotkey_mode="hold")
    x = r.take("fox", "ctrl+alt+space", hold=True)
    return said(x["text"], "fox") and len(r.hist()) == 1, brief(x) + brief(r.hist())


@case("A3 hold, F9, two takes")
def a3(r):
    r.start(hotkey_mode="hold")
    x, y = r.take("fox", "f9", hold=True), r.take("meeting", "f9", hold=True)
    return said(x["text"], "fox") and said(y["text"], "meeting") and len(r.hist()) == 2, brief([x, y])


@case("A4 toggle, F9, the same sentence three times (B12)")
def a4(r):
    r.start()
    xs = [r.take("meeting") for _ in range(3)]
    takes = len(list(r.takes.glob("*.wav")))
    return all(said(x["text"], "meeting") for x in xs) and len(r.hist()) == 3 and takes == 3, brief(xs) + f" hist={len(r.hist())} wavs={takes}"


HARD = "Füchse äöü ÄÖÜ ß max@firma.de [neu] {x} € \\ | ~ ^ ` ´ é ñ „so“ – 😀 #1 & 50 % y z"


def typed(r, layout_note=""):
    r.start(injection_mode="type", replacements=f"fox => {HARD}")
    x = r.take("fox"); got = x["text"]
    lay = r.c("import ctypes; print(hex(ctypes.windll.user32.GetKeyboardLayout(0) & 0xffffffff))")
    want = r.hist()[0] if r.hist() else ""
    return bool(want) and HARD in want and got == want, f"{layout_note} app layout {lay} hist={want!r} field={got!r} msgs={x['msgs']}"


@case("A5 type mode, umlauts and @ [ ] , US layout")
def a5(r):
    return typed(r)


def ps(code):
    q = subprocess.run(["powershell", "-NoProfile", "-Command", code], capture_output=True, text=True)
    return (q.stdout + q.stderr).strip()


@case("A6 type mode, umlauts and @ [ ] , German layout")
def a6(r):
    try:
        note = ps("Set-WinUserLanguageList -LanguageList de-DE -Force; Set-WinDefaultInputMethodOverride -InputTip '0407:00000407'; (Get-WinUserLanguageList).InputMethodTips")
        ctypes.windll.user32.SystemParametersInfoW(0x5A, 0, ctypes.byref(ctypes.c_void_p(0x04070407)), 2)
        K.u32.LoadKeyboardLayoutW.restype = ctypes.c_void_p
        h = K.u32.LoadKeyboardLayoutW("00000407", 1)
        K.u32.PostMessageW(0xFFFF, 0x50, 0, ctypes.c_void_p(h))
        time.sleep(1)
        ok, why = typed(r, f"tips {note!r}")
        fl = K.u32.GetKeyboardLayout(K.u32.GetWindowThreadProcessId(K.u32.GetForegroundWindow(), None)) & 0xffffffff
        return ok, why + f" field layout {fl:#x}"
    finally:
        ps("Set-WinUserLanguageList -LanguageList en-US -Force; Set-WinDefaultInputMethodOverride -InputTip '0409:00000409'")
        K.u32.LoadKeyboardLayoutW("00000409", 1)
        K.u32.PostMessageW(0xFFFF, 0x50, 0, ctypes.c_void_p(0x04090409)); time.sleep(.5)


def swap_layout(langs, tip, klid, everywhere=True):
    note = ps(f"Set-WinUserLanguageList -LanguageList {langs} -Force; Set-WinDefaultInputMethodOverride -InputTip '{tip}'; (Get-WinUserLanguageList).InputMethodTips -join ' '")
    K.u32.LoadKeyboardLayoutW.restype = ctypes.c_void_p; h = K.u32.LoadKeyboardLayoutW(klid, 1)
    if everywhere:
        K.u32.PostMessageW(0xFFFF, 0x50, 0, ctypes.c_void_p(h))
    time.sleep(1); return note.splitlines()[-1:]


def back():
    swap_layout("en-US", "0409:00000409", "00000409")


def lay(h):
    return hex((K.u32.GetKeyboardLayout(K.u32.GetWindowThreadProcessId(h, None)) or 0) & 0xffffffff)


FIX = "import pynput.keyboard._win32 as w; w.VkKeyScan = lambda c: 0x100"  # every character as KEYEVENTF_UNICODE


def exact(r, text, before=None, fix=False):
    """`text` typed by the app; compared character by character."""
    r.start(injection_mode="type", replacements=f"fox => {text}"); text = f"The quick brown {text} jumps over the lazy dog."; extra = before(r) if before else None
    if fix:
        r.c(FIX)
    x = r.take("fox"); got = x["text"]
    return got == text, brief({"want": text, "got": got, "app layout": r.c("import ctypes; print(hex(ctypes.windll.user32.GetKeyboardLayout(0) & 0xffffffff))"), "field layout": lay(K.foreground()[0]), "note": extra, "msgs": x["msgs"]})


@case("A10 type mode, US-International layout: apostrophes and quotes")
def a10(r):
    try:
        note = swap_layout("en-US", "0409:00020409", "00020409"); ok, why = exact(r, "The dogs' owner said 'em all, dell'amico, 'a' and \"and\" ~ ^ done."); return ok, why + str(note)
    finally:
        back()


@case("A11 type mode with Caps Lock on")
def a11(r):
    def caps(r):
        r.field(); K.key("caps", True); K.key("caps", False); time.sleep(.2); return K.u32.GetKeyState(0x14) & 1
    try:
        return exact(r, "Please call me at 9, thank you.", caps)
    finally:
        if K.u32.GetKeyState(0x14) & 1 or r.c("import ctypes; print(ctypes.windll.user32.GetKeyState(0x14) & 1)") == "1":
            K.key("caps", True); K.key("caps", False)


@case("A12 type mode, layout switched with Win+Space after the app started")
def a12(r):
    def switch(r):
        r.field(); K.key("win", True); time.sleep(.1); K.tap("space"); time.sleep(.4); K.key("win", False); time.sleep(1); return lay(K.foreground()[0])
    try:
        note = swap_layout("en-US,de-DE", "0409:00000409", "00000409"); ok, why = exact(r, "Don't worry; it's [fine] / see you - John's.", switch); return ok, why + str(note)
    finally:
        back()


@case("A13 German layout: plain German text, type mode and live typing")
def a13(r):
    try:
        swap_layout("de-DE", "0407:00000407", "00000407"); ok, why = exact(r, "Größe: 5 °C, z. B. „Äpfel“ & Öl – 50 % für max@firma.de; y/z [1] {2} 'so' \"x\" #1 + 2 = 3?!")
        x = None
        r.start(injection_mode="type", live_typing=True); x = r.take("long", pause=.6); same = x["text"].strip() == r.hist()[0].strip()
        return ok and same, why + brief(x)
    finally:
        back()


@case("A15 A6, A10 and A11 again with every character sent as Unicode input (is that the fix?)", repeat=1)
def a15(r):
    out = []
    def caps(r):
        r.field(); K.key("caps", True); K.key("caps", False); time.sleep(.2); return K.u32.GetKeyState(0x14) & 1
    try:
        swap_layout("de-DE", "0407:00000407", "00000407"); out.append(exact(r, "Größe ^ ` ´ é @ [ ] { } € \\\\ | ~ 'so' „x“ 😀", fix=True))
        swap_layout("en-US", "0409:00020409", "00020409"); out.append(exact(r, "The dogs' owner said 'em all, dell'amico, 'a' and \"and\" ~ ^ done.", fix=True))
        back(); out.append(exact(r, "Please call me at 9, thank you.", caps, fix=True))
        return all(ok for ok, _ in out), brief(out)
    finally:
        if K.u32.GetKeyState(0x14) & 1 or r.c("import ctypes; print(ctypes.windll.user32.GetKeyState(0x14) & 1)") == "1":
            K.key("caps", True); K.key("caps", False)
        back()


@case("A14 another program holds the clipboard open during the insertion")
def a14(r):
    r.start(); r.field(); r.clear(); r.mark(); K.tap("f9"); r.wait("app.state", "recording", 5, .1); A.play(speech("fox")); out = []
    holder = subprocess.Popen([sys.executable, "-c", "import ctypes, time, tkinter; w = tkinter.Tk(); w.withdraw(); w.update(); u = ctypes.windll.user32; u.OpenClipboard.argtypes = [ctypes.c_void_p]; print(u.OpenClipboard(w.winfo_id()), flush=True); time.sleep(9); u.CloseClipboard()"], stdout=subprocess.PIPE, text=True)
    held = holder.stdout.readline().strip(); time.sleep(.3); mine = K.u32.OpenClipboard(None)
    if mine:
        K.u32.CloseClipboard()
    was = K.fronts(1); K.focus(K.find("FIELD", r.fieldproc.pid)); time.sleep(.3); out += ["in front with the holder running", was, "then", K.fronts(1)]
    K.tap("f9"); r.wait_idle(); time.sleep(1); out += ["after", K.fronts(1), f"held {held}, free for others: {mine}, still held: {holder.poll() is None}", r.text(), r.msgs(), [x[-160:] for x in r.log().splitlines() if "lipboard" in x or "inserted" in x]]; holder.wait(20)
    y = r.take("meeting"); return bool(out[-3] or out[-2]) and said(y["text"], "meeting"), brief([out, y])


def edit_text(top):
    out = []
    PROC = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    K.u32.SendMessageW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, ctypes.c_void_p]
    def cb(h, _):
        b = ctypes.create_unicode_buffer(80); K.u32.GetClassNameW(h, b, 80)
        if b.value in ("Edit", "RichEditD2DPT") or "Edit" in b.value:
            n = ctypes.create_unicode_buffer(4000); K.u32.SendMessageW(h, 0xD, 4000, n); out.append((b.value, n.value))
        return True
    K.u32.EnumChildWindows(top, PROC(cb), 0); return out


@case("A7 Notepad, paste and type")
def a7(r):
    res = []
    for mode in ("paste", "type"):
        r.start(injection_mode=mode)
        n = subprocess.Popen(["notepad.exe"]); time.sleep(3)
        try:
            h = K.find("*Untitled - Notepad") or K.find("Untitled - Notepad") or K.u32.GetForegroundWindow()
            K.focus(h); x = r.take("fox", focus=False, clear=False); res.append((mode, edit_text(h), x["msgs"]))
            r.shot("notepad-" + mode)
        finally:
            subprocess.run(["taskkill", "/F", "/IM", "notepad.exe"], capture_output=True)
    return all(any(said(t, "fox") for _c, t in e) for _m, e, _x in res), brief(res)


@case("A8 live typing, F9 toggle")
def a8(r):
    r.start(live_typing=True, injection_mode="type")
    x = r.take("long", pause=.6)
    return said(x["text"], "train", "dinner") and x["text"].strip() == r.hist()[0].strip(), brief(x)


@case("A9 a modifier held through the insertion")
def a9(r):
    r.start(); r.field(); r.clear(); r.mark(); K.tap("f9"); r.wait("app.state", "recording", 5, .1); A.play(speech("fox"))
    K.down("ctrl"); K.tap("f9"); r.wait_idle(); K.up("ctrl"); time.sleep(.3)
    clip = pyperclip.paste(); m = r.msgs()
    return r.text() == "" and said(clip, "fox") and any("modifier" in x.lower() for x in m), brief([r.text(), clip, m])


# ------------------------------------------------------------------ focus


def settings(r):
    r.c("app._open_settings()"); r.wait("win() is not None and win().isVisible()", timeout=15); time.sleep(.6)
    h = int(r.c("int(win().winId())")); ok = K.focus(h); time.sleep(.3)
    r.c("win().move(max(44, Q.primaryScreen().size().width() - win().width() - 60), 20)"); time.sleep(.3)
    return h if ok else 0


@case("E1 Home button starts and stops, own window in front (B5)")
def e1(r):
    r.start(); r.field(); r.clear(); h = settings(r); r.mark(); pyperclip.copy("OLD")
    r.click("win().home.record_button"); st = r.wait("app.state", "recording", 5, .1); A.play(speech("fox")); time.sleep(.3)
    r.click("win().home.record_button"); r.wait_idle(); clip = pyperclip.paste(); m = r.msgs(); r.shot("e1")
    return st and h and r.text() == "" and said(clip, "fox") and any("has the focus" in x for x in m), brief([bool(h), st, r.text(), clip, m, r.hist()])


@case("E2 started with the Home button, foreign window clicked, F9 stops")
def e2(r):
    r.start(); r.field(); r.clear(); settings(r); r.mark()
    r.click("win().home.record_button"); st = r.wait("app.state", "recording", 5, .1); A.play(speech("fox"))
    K.click(25, 120); time.sleep(.3); fg = K.foreground()[1]; K.tap("f9"); r.wait_idle(); m = r.msgs()
    return st and said(r.text(), "fox") and not m, brief([st, fg, r.text(), m, r.c("app.own_window_focused")])


@case("E3 Settings open behind, foreign window in front")
def e3(r):
    r.start(); r.field(); settings(r); x = r.take("fox")
    return said(x["text"], "fox") and not x["msgs"], brief(x)


@case("E4 floating icon clicked with the mouse, foreign window keeps the focus")
def e4(r):
    r.start(); r.field(); r.clear(); r.mark(); r.click("app.overlay.win"); st = r.wait("app.state", "recording", 5, .1)
    fg = K.foreground()[1]; A.play(speech("fox")); time.sleep(.3); r.click("app.overlay.win"); r.wait_idle(); r.shot("e4")
    return st and fg == "FIELD" and said(r.text(), "fox") and not r.msgs(), brief([st, fg, r.text(), r.msgs()])


@case("E5 icon menu: right click, Start, later Stop")
def e5(r):
    r.start(); res = []
    r.field(); r.clear(); r.mark(); r.click("app.overlay.win", "right"); time.sleep(.6); r.shot("e5-menu")
    acts = r.c("print(json.dumps([a.text() for a in app.overlay._menu.actions()]))")
    def choose(word):
        got = r.c(f"m = app.overlay._menu; a = next(a for a in m.actions() if {word!r} in a.text() and a.isVisible()); g = m.actionGeometry(a).center(); p = m.mapToGlobal(g); print(json.dumps([p.x(), p.y()]))")
        K.click(*json.loads(got))
    choose("Start recording"); st = r.wait("app.state", "recording", 5, .1); fg1 = K.foreground()[1]; A.play(speech("fox")); time.sleep(.3)
    r.click("app.overlay.win", "right"); time.sleep(.6); choose("Stop"); r.wait_idle(); fg2 = K.foreground()[1]
    return st and said(r.text(), "fox"), brief([acts, st, fg1, fg2, r.text(), r.msgs()])


def promote(r):
    """Put our tray icon next to the clock, as a user who dragged it there."""
    return ps("Get-ChildItem 'HKCU:\\Control Panel\\NotifyIconSettings' -EA SilentlyContinue | % { Set-ItemProperty $_.PSPath IsPromoted 1 -Type DWord; (Get-ItemProperty $_.PSPath).ExecutablePath }")


def tray_choose(r, word, shot="tray"):
    """Right click on the tray icon, then an entry of its menu, with the mouse.
    The icon moves: Windows adds a microphone while one is in use."""
    g = json.loads(r.c("g = app.tray._icon.geometry(); print(json.dumps([g.x(), g.y(), g.width(), g.height()]))"))
    K.click(g[0] + g[2] / 2, g[1] + g[3] / 2, "right"); time.sleep(.8); r.shot(shot)
    got = r.c(f"m = app.tray._menu; a = next(a for a in m.actions() if {word!r} in a.text() and a.isVisible()); g = m.actionGeometry(a).center(); p = m.mapToGlobal(g); print(json.dumps([m.isVisible(), p.x(), p.y()]))")
    vis, ax, ay = json.loads(got); K.click(ax, ay); return vis


@case("E6 tray icon: right click, Start and Stop from its menu")
def e6(r):
    r.start(); time.sleep(2); note = promote(r); time.sleep(3)
    r.field(); r.clear(); r.mark()
    geo = json.loads(r.c("g = app.tray._icon.geometry(); print(json.dumps([g.x(), g.y(), g.width(), g.height()]))")); r.shot("e6-tray")
    if geo[2] <= 0:
        return None, f"tray icon has no place on screen: {geo} {note}"
    choose = lambda word: tray_choose(r, word, "e6-" + word.replace(" ", "-"))
    v1 = choose("Start recording"); st = r.wait("app.state", "recording", 5, .1); fg1 = K.fronts(); A.play(speech("fox")); time.sleep(.3)
    v2 = choose("Stop"); fg2 = K.fronts(20); r.wait_idle(); m = r.msgs()
    ok = st and (said(r.text(), "fox") or (r.text() == "" and any("clipboard" in x for x in m)))
    return ok, brief([geo, v1, v2, st, fg1, fg2, r.text(), m, r.hist(), "clip " + pyperclip.paste()])


@case("E8 tray icon menu: Start, click into the field, speak, Stop from the menu")
def e8(r):
    r.start(); time.sleep(2); promote(r); time.sleep(3); r.field(); r.clear(); r.mark(); h = K.find("FIELD", r.fieldproc.pid)
    v1 = tray_choose(r, "Start recording", "e8-start"); st = r.wait("app.state", "recording", 5, .1); K.click(200, 150); time.sleep(.5); fg1 = K.fronts(3); A.play(speech("fox")); time.sleep(.3)
    v2 = tray_choose(r, "Stop", "e8-stop"); fg2 = K.fronts(20); r.wait_idle(); r.shot("e8-after"); m = r.msgs(); t = r.text()
    y = None
    v3 = tray_choose(r, "Start recording", "e8-start2"); r.wait("app.state", "recording", 5, .1); K.click(200, 150); time.sleep(.5); A.play(speech("meeting")); time.sleep(.3); K.tap("f9"); r.wait_idle(); y = r.text()
    ok = st and (said(t, "fox") or any("clipboard" in x for x in m))
    return ok, brief(["in front after the click", fg1, "after Stop", fg2, "field", t, m, r.hist(), "Start in the menu, click, F9:", y, [v1, v2, v3], [x[-120:] for x in r.log().splitlines() if "inserted" in x]])


@case("E7 dictation into a field of the app itself")
def e7(r):
    r.start(); r.field(); r.clear(); settings(r); r.c("win()._show_page('Text')") ; time.sleep(.3)
    r.c("e = win().replacements_edit; i = [i for i in range(win().stack.count()) if win().stack.widget(i).isAncestorOf(e)][0]; win().stack.setCurrentIndex(i); e.setFocus()"); time.sleep(.3)
    r.mark(); K.tap("f9"); st = r.wait("app.state", "recording", 5, .1); A.play(speech("fox")); time.sleep(.3); K.tap("f9"); r.wait_idle()
    got = r.c("win().replacements_edit.toPlainText()")
    return st and said(got, "fox"), brief([st, got, r.msgs(), r.c("Q.focusWidget()")])
