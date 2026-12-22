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


def exact(r, text, before=None):
    """`text` typed by the app; compared character by character."""
    r.start(injection_mode="type", replacements=f"fox => {text}"); text = f"The quick brown {text} jumps over the lazy dog."; extra = before(r) if before else None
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


@case("A16 live typing with Caps Lock on, and on a German layout")
def a16(r):
    out = []
    try:
        for how in ("caps", "german"):
            if how == "german":
                swap_layout("de-DE", "0407:00000407", "00000407")
            r.start(live_typing=True, injection_mode="type"); r.field()
            if how == "caps":
                K.key("caps", True); K.key("caps", False); time.sleep(.2)
            on = K.u32.GetKeyState(0x14) & 1; x = r.take("long", pause=.6); out.append((x["text"].strip() == r.hist()[0].strip() and said(x["text"], "train", "dinner") and x["text"] != x["text"].upper(), how, on, x["text"], x["msgs"]))
            if how == "caps":
                K.key("caps", True); K.key("caps", False)
        return all(o[0] for o in out), brief(out)
    finally:
        back()


@case("A17 type mode into a console window: PowerShell's Read-Host")
def a17(r):
    text = "Größe „Äpfel“ € ^ ` ' @ [ ] { } \\ ñ – 5"; out = []
    r.start(injection_mode="type", replacements=f"fox => {text}")
    for name, cmd, flags in (("conhost", ["conhost.exe", "powershell"], 0), ("default terminal", ["powershell"], 0x10)):
        file = r.dir / f"console-{name[:3]}.txt"; file.unlink(missing_ok=True); title = "LTMCON" + name[:3]
        c = subprocess.Popen([*cmd, "-NoProfile", "-Command", f"$host.UI.RawUI.WindowTitle = '{title}'; $x = Read-Host; [IO.File]::WriteAllText('{file}', $x)"], creationflags=flags, cwd=str(r.dir)); time.sleep(4)
        try:
            h = K.find(title); ok = K.focus(h) if h else False; x = r.take("fox", focus=False, clear=False); r.shot("console-" + name[:3]); front = K.fronts(1); K.tap("enter"); time.sleep(1.5)
            got = file.read_text(encoding="utf-8") if file.exists() else None; out.append((got == r.hist()[0] and text in got, name, bool(h), ok, front, got, r.hist()[0], x["msgs"]))
        finally:
            subprocess.run(["taskkill", "/F", "/T", "/PID", str(c.pid)], capture_output=True)
    return all(o[0] for o in out), brief(out)


@case("A14 another program holds the clipboard open during the insertion")
def a14(r):
    r.start(); r.field(); r.clear(); r.mark(); K.tap("f9"); r.wait("app.state", "recording", 5, .1); A.play(speech("fox")); out = []
    holder = subprocess.Popen([sys.executable, "-c", "import ctypes, time, tkinter; w = tkinter.Tk(); w.withdraw(); w.update(); u = ctypes.windll.user32; u.OpenClipboard.argtypes = [ctypes.c_void_p]; print(u.OpenClipboard(w.winfo_id()), flush=True); time.sleep(40); u.CloseClipboard()"], stdout=subprocess.PIPE, text=True)
    held = holder.stdout.readline().strip(); time.sleep(.3); mine = K.u32.OpenClipboard(None)
    if mine:
        K.u32.CloseClipboard()
    was = K.fronts(1); K.focus(K.find("FIELD", r.fieldproc.pid)); time.sleep(.3); out += ["in front with the holder running", was, "then", K.fronts(1)]
    K.tap("f9"); r.wait_idle(); time.sleep(1); out += ["after", K.fronts(1), f"held {held}, free for others: {mine}, still held: {holder.poll() is None}", r.text(), r.msgs(), [x[-160:] for x in r.log().splitlines() if "lipboard" in x or "inserted" in x]]; holder.kill(); holder.wait()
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


def tray_open(r, shot="tray", at=None):
    """Right click on the tray icon with the mouse. The icon moves: Windows
    adds a microphone while one is in use."""
    if at is None:
        g = json.loads(r.c("g = app.tray._icon.geometry(); print(json.dumps([g.x(), g.y(), g.width(), g.height()]))")); at = (g[0] + g[2] / 2, g[1] + g[3] / 2)
    K.click(*at, "right"); time.sleep(.8); r.shot(shot); return r.c("app.tray._menu.isVisible()")


def tray_entry(r, word, menu="app.tray._menu"):
    """A click on an entry of the open menu, with the mouse."""
    got = r.c(f"m = {menu}; a = next(a for a in m.actions() if {word!r} in a.text() and a.isVisible()); g = m.actionGeometry(a).center(); p = m.mapToGlobal(g); print(json.dumps([p.x(), p.y()]))")
    K.click(*json.loads(got))


def tray_choose(r, word, shot="tray", at=None):
    vis = tray_open(r, shot, at); tray_entry(r, word); return vis == "True"


def tray_take(r, click_field=False, at=None):
    """Start and Stop in the tray menu; the text, the clipboard, who is in front."""
    r.field(); r.clear(); r.mark(); pyperclip.copy("OLD CLIP")
    v1 = tray_choose(r, "Start recording", "tray-start", at and at()); f0 = K.fronts(2, .1); st = r.wait("app.state", "recording", 5, .1)
    if click_field:
        K.click(200, 150); time.sleep(.4)
    f1 = K.fronts(2, .1); A.play(speech("fox")); time.sleep(.3)
    v2 = tray_choose(r, "Stop", "tray-stop", at and at()); f2 = K.fronts(12); r.wait_idle(); t, m, clip = r.text(), r.msgs(), pyperclip.paste(); r.shot("tray-after")
    good = {"menu": v1 and v2, "started": st, "text in FIELD": said(t, "fox") and t == r.hist()[-1], "no message": not m, "FIELD in front after Start": f0[-1][1] == "FIELD", "after Stop": f2[-1][1] == "FIELD", "clipboard restored": clip == "OLD CLIP"}
    return all(good.values()), brief([good, f0, f1, f2, t, m, clip])


@case("E6 tray icon: right click, Start and Stop from its menu")
def e6(r):
    r.start(); time.sleep(2); promote(r); time.sleep(3); return tray_take(r)


@case("E8 tray icon menu: Start, click into the field, speak, Stop from the menu")
def e8(r):
    r.start(); time.sleep(2); promote(r); time.sleep(3); return tray_take(r, True)


@case("E7 dictation into a field of the app itself")
def e7(r):
    r.start(); r.field(); r.clear(); settings(r); r.c("win()._show_page('Text')") ; time.sleep(.3)
    r.c("e = win().replacements_edit; i = [i for i in range(win().stack.count()) if win().stack.widget(i).isAncestorOf(e)][0]; win().stack.setCurrentIndex(i); e.setFocus()"); time.sleep(.3)
    r.mark(); K.tap("f9"); st = r.wait("app.state", "recording", 5, .1); A.play(speech("fox")); time.sleep(.3); K.tap("f9"); r.wait_idle()
    got = r.c("win().replacements_edit.toPlainText()")
    return st and said(got, "fox"), brief([st, got, r.msgs(), r.c("Q.focusWidget()")])
