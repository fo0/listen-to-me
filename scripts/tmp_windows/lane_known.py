"""TEMPORARY (#534): BACKLOG 107, 108, 110 and 103 after their fixes."""
import json, shutil, time
from pathlib import Path

import psutil
import pyperclip

import winaudio as A
import winkeys as K
from lane_dictation import back, brief, said, settings, swap_layout
from lane_keys import events
from rig import OUT, Hold, case, speech
from slowproxy import Slow

SPACE = "<ctrl>+<alt>+<space>"


def finish(r):
    r.c("app.post('cancel')"); r.wait("app.state", "idle", 60, .1); time.sleep(.3)


def home(r, widget):
    settings(r); r.c("win()._show_page('Home')"); time.sleep(.3); r.c(f"win().home.{widget}.setFocus()"); time.sleep(.2); events(r); r.mark(); return r.c("type(Q.focusWidget()).__name__")


@case("H1 a hotkey with Space operates no control of the app's own window (BACKLOG 107)", repeat=1)
def h1(r):
    out, good = [], {}
    r.start(hotkey=SPACE); r.c("spy()")
    for widget in ("record_button", "card_model"):
        w = home(r, widget); K.tap("ctrl+alt+space"); time.sleep(1); st, ev, page = r.state(), events(r), r.c("win().stack.currentWidget() is win().stack.widget(win()._page_index['Home'])"); out.append((widget, w, st, ev, "still Home " + page)); good[widget] = st == "recording" and [e[0] for e in ev] == ["hotkey_press", "toggle"] and page == "True"; finish(r)
    home(r, "record_button"); K.tap("space"); time.sleep(.8); a, e1 = r.state(), events(r); r.c("win().home.record_button.setFocus()"); K.tap("space"); time.sleep(.8); b, e2 = r.state(), events(r); out.append(("Space alone on Start, again on Stop", a, e1, b, e2)); good["Space alone, Start"] = a == "recording" and b != "recording"; finish(r); r.wait_idle()
    home(r, "card_model"); K.tap("space"); time.sleep(.6); page = r.c("win().stack.currentWidget() is win().stack.widget(win()._page_index['Engine'])"); out.append(("Space alone on the card opens Engine", page)); good["Space alone, card"] = page == "True"
    return all(good.values()), brief([good, out])


@case("H1b the hotkey with the focus on Cancel and Don't insert (BACKLOG 107)", repeat=1)
def h1b(r):
    out, good = [], {}
    for keys in ("ctrl+alt+space", "space"):
        r.start(hotkey=SPACE, model="base", cpu_threads=1, beam_size=10); r.c("spy()"); r.field(); r.take("fox", "ctrl+alt+space"); n = len(r.hist())
        r.field(); r.clear(); pyperclip.copy("OLD"); K.tap("ctrl+alt+space"); r.wait("app.state", "recording", 5, .1); A.play(speech("long")); home(r, "cancel_button"); K.tap("ctrl+alt+space"); time.sleep(.25); a = r.state(); label = r.c("win().home.cancel_button.text()"); r.c("win().home.cancel_button.setFocus()"); f = r.c("Q.focusWidget().text()"); K.tap(keys); time.sleep(.3); b = r.state(); r.wait_idle(); ev, m, clip = events(r), r.msgs(), pyperclip.paste()
        out.append((keys, a, label, f, b, ev, m, clip[:60], len(r.hist()) - n)); cancelled = any(e[0] == "cancel" for e in ev)
        if keys == "space":
            good["Space alone presses Don't insert"] = a == "processing" and cancelled
        else:
            good["hotkey does not"] = a == "processing" and b == "processing" and not cancelled and said(clip, "train", "dinner") and len(r.hist()) == n + 1
    return all(good.values()), brief([good, out])


@case("H1c AltGr characters, Ctrl+Alt+Space in a field, the key picker (BACKLOG 107)", repeat=1)
def h1c(r):
    out, good = [], {}
    try:
        swap_layout("de-DE", "0407:00000407", "00000407")
        for hk in (SPACE, "<ctrl>+<alt>+e"):
            r.start(hotkey=hk); r.c("spy()"); settings(r)
            for e in ("initial_prompt_edit", "replacements_try_edit", "settings_search_edit"):
                r.c(f"win().{e}.setFocus()" if "search" in e else f"go(win().{e})"); time.sleep(.3); f = r.c(f"Q.focusWidget() is win().{e}"); r.c(f"win().{e}.clear()")
                for k in ("altgr+e", "altgr+q", "x", "space", "altgr+7"):
                    K.tap(k); time.sleep(.15)
                read = f"win().{e}.toPlainText()" if "prompt" in e else f"win().{e}.text()"; t = r.c(f"print(repr({read}))"); ev = events(r); finish(r); good[f"{hk} {e}"] = t == "'€@x {'"; out.append((hk, e, f, t, ev))
        r.start(hotkey=SPACE); r.c("spy()"); settings(r); r.c("go(win().replacements_try_edit)"); r.c("win().replacements_try_edit.setText('ab')"); time.sleep(.3); K.tap("ctrl+alt+space"); time.sleep(.6); t, st = r.c("print(repr(win().replacements_try_edit.text()))"), r.state(); finish(r); good["Ctrl+Alt+Space in a field: a take, no blank"] = t == "'ab'" and st == "recording"; out.append((t, st))
        r.c("win()._show_page('General'); win().hotkey_edit.setText('<f8>')"); events(r); r.c("later(win()._pick_hotkey)"); time.sleep(1); d = r.c("dlg()"); K.tap("ctrl+alt+space"); time.sleep(.8); t, d2, st = r.c("win().hotkey_edit.text()"), r.c("dlg()"), r.state(); good["key picker takes Ctrl+Alt+Space"] = "Set hotkey" in d and t == SPACE and not d2 and st == "idle"; out.append((d, t, d2, st, events(r)))
        return all(good.values()), brief([good, out])
    finally:
        back()


@case("H2 hold mode ends with the first key that comes up (BACKLOG 108)", repeat=1)
def h2(r):
    out, good = [], {}
    r.start(hotkey=SPACE, hotkey_mode="hold"); r.c("spy()")
    for first in ("ctrl", "alt", "space"):
        r.field(); r.clear(); events(r); r.mark(); h = Hold("ctrl+alt+space"); st = r.wait("app.state", "recording", 5, .1); A.play(speech("fox")); t = time.time()
        if first == "space":
            h.stop.set(); h.t.join()
        K.key(first, False); r.wait("app.state != 'recording'", timeout=8, poll=.05); took = round(time.time() - t, 2); h.stop.set(); h.t.join()
        for k in ("space", "alt", "ctrl"):
            K.key(k, False)
        time.sleep(.6); mid = r.state()
        r.wait_idle(); time.sleep(.5); ev = events(r); good[first] = st and took < 1.5 and [e[0] for e in ev] == ["hotkey_press", "hotkey_release"] and len(r.hist()) == len(out) + 1; out.append((first + " first", took, mid, ev, r.text().strip()[-50:], r.msgs(), len(r.hist())))
    r.field(); events(r); r.mark(); K.tap("ctrl+alt+space", held=.06); time.sleep(1.5); st, ev = r.state(), events(r); good["quick tap"] = st == "idle" and len(ev) == 2; out.append(("tap", st, ev, r.msgs()))
    x = r.take("meeting", "ctrl+alt+space", hold=True); good["a normal take after it"] = said(x["text"], "meeting"); out.append((x["text"], x["msgs"]))
    return all(good.values()), brief([good, out])


@case("H2b hold mode, Ctrl+Space: Ctrl up first, Space down until the text is pasted (BACKLOG 108)", repeat=1)
def h2b(r):
    out, good = [], {}
    for mode in ("paste", "type"):
        r.start(hotkey="<ctrl>+<space>", hotkey_mode="hold", injection_mode=mode); r.c("spy()"); r.field(); r.clear(); r.mark(); h = Hold("ctrl+space"); st = r.wait("app.state", "recording", 5, .1); A.play(speech("fox")); K.key("ctrl", False); end = time.time() + 25
        while time.time() < end and "lazy" not in r.text():
            time.sleep(.1)
        time.sleep(1.5); mid = r.state(); h.stop.set(); h.t.join(); K.key("space", False); r.wait_idle(); n = r.log().count("recording started"); ev = events(r); good[mode] = st and n == 1 and mid == "idle" and "lazy" in r.text(); out.append((mode, n, mid, ev, " ".join(r.text().split()), r.msgs(), len(r.hist())))
    return all(good.values()), brief([good, out])


@case("H3 no page of the settings window repaints without end (BACKLOG 110)", repeat=1)
def h3(r):
    r.start(); settings(r); p = psutil.Process(r.proc.pid); out = {}
    for page in json.loads(r.c("print(json.dumps(list(win()._page_index)))")):
        r.c(f"win()._show_page({page!r})"); time.sleep(2.5); p.cpu_percent(None); time.sleep(4); out[page] = p.cpu_percent(None)
    return max(out.values()) < 25, "percent of one core: " + brief(out)


def partials(hf):
    return {f.name[-24:]: f.stat().st_size >> 20 for f in Path(hf).rglob("*.incomplete")}


def ask_quit(r):
    r.c("tray('Quit')", timeout=5); time.sleep(.6); d = r.c("dlg()", timeout=4) if r.alive() else ""
    if "Quit" in d:
        r.c("press('Quit')", timeout=5)
    return d


def quit_in_download(r, how, exe=False):
    """Quit while large-v3 comes in slowly, from a dictation or from Settings;
    then the clipboard, the files, the next start and its download."""
    hf = OUT / f"hf-quit-{how}"; shutil.rmtree(hf, ignore_errors=True); px = Slow(); r.env_extra = {**r.env_extra, **px.env(hf)}; good, out = {}, []
    try:
        r.start(wait=180, model="large-v3" if how == "dictation" else "tiny"); mei = r.c("sys._MEIPASS") if exe else None
        if how == "dictation":
            r.field(); K.tap("f9"); r.wait("app.state", "recording", 6, .1); A.play(speech("fox")); K.tap("f9"); settings(r)
        else:
            settings(r); r.c("win()._show_page('Engine')"); out.append(r.c("pick(win().model_combo, 'large-v3')")); r.c("later(win()._apply)"); r.wait("dlg() is not None", timeout=8); out.append(r.c("dlg()")); r.c("press('Yes')")
        end = time.time() + 60
        while time.time() < end and px.bytes < 60e6:
            time.sleep(.5)
        before = partials(hf); pyperclip.copy("OLD"); r.c("go(win().replacements_try_edit)"); r.c(f"e = win().replacements_try_edit; e.setText('copied in the app, {how}'); e.selectAll()"); K.focus(int(r.c("int(win().winId())"))); K.tap("ctrl+c"); time.sleep(.3)
        st = (r.state(), r.c("win()._diag_busy")); t = time.time(); d = ask_quit(r); g = r.gone(20); took = round(time.time() - t, 1); code = r.proc.returncode if g else None
        good["gone"] = g and took < 6; good["exit code 0"] = code == 0; clip = pyperclip.paste(); good["copied text still there"] = clip == f"copied in the app, {how}"; out.append((st, d, took, code, clip, "partial files, MB", before, partials(hf)))
        if exe:
            time.sleep(1); left = Path(mei).exists(); good["_MEI folder gone"] = not left; out.append(mei)
        t = time.time(); r.start(wait=180, fresh=False, write=False); out.append(("next start answers after", round(time.time() - t, 1))); good["next start works"] = r.state() == "idle"
        r.logpos = 0; K.tap("f9") if r.field() else None; r.wait("app.state", "recording", 6, .1); time.sleep(8); removed = [x.split("removed ")[-1][-80:] for x in r.log().splitlines() if "cut off" in x]; now = partials(hf); good["cut-off files removed"] = bool(removed) and not set(before) & set(now); out.append((removed, now))
        t = time.time(); r.c("app.post('cancel')"); time.sleep(.5); ask_quit(r); good["quit again"] = r.gone(20); out.append(round(time.time() - t, 1))
        return all(good.values()), brief([good, out, f"{px.bytes >> 20} MB came through the proxy"])
    finally:
        px.close(); r.stop(); shutil.rmtree(hf, ignore_errors=True)


@case("H4 Quit while a dictation's model downloads (BACKLOG 103)", repeat=1)
def h4(r):
    return quit_in_download(r, "dictation")


@case("H4b Quit while a model download started in Settings runs (BACKLOG 103)", repeat=1)
def h4b(r):
    return quit_in_download(r, "settings")


@case("H5 a text copied in the app survives a quit without a download, exit code 0", repeat=1)
def h5(r):
    r.start(); r.take("fox"); settings(r); pyperclip.copy("OLD"); r.c("app._open_history()"); r.wait("len(win()._history_rows()) > 0", timeout=15); r.c("ask(btn(win()._history_rows()[0], 'Copy'))"); time.sleep(.4); d = ask_quit(r); g = r.gone(10); clip = pyperclip.paste()
    return g and r.proc.returncode == 0 and said(clip, "fox"), brief([d, g, r.proc.returncode, clip])
