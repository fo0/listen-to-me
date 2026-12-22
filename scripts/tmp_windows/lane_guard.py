"""TEMPORARY (#534): a held hotkey with Space whose modifiers come up first."""
import time

import pyperclip

import winaudio as A
import winkeys as K
from lane_dictation import brief, said, settings
from lane_keys import events
from lane_known import SPACE, finish
from rig import Hold, case, speech

ORDERS = {"Alt up, 3 Space, Space up, Ctrl up": ["-alt", 3, "-space", "-ctrl"], "Alt and Ctrl up, 3 Space, Space up": ["-alt", "-ctrl", 3, "-space"], "Ctrl up, Alt up, 3 Space, Space up": ["-ctrl", "-alt", 3, "-space"]}
MENU = ["-ctrl", 3, "-alt", 3, "-space"]  # Alt+Space for a moment: the system menu of the window in front


def let_go(h, steps):
    h.stop.set(); h.t.join()
    for s in steps:
        for _ in range(s if isinstance(s, int) else 0):
            time.sleep(.033); K.key("space", True)
        if not isinstance(s, int):
            K.key(s[1:], False)


def held(r, focus, steps, while_down=None):
    """A take of the hold hotkey, let go as `steps` say, with the focus given."""
    r.wait_idle(); r.c(focus); time.sleep(.2); events(r); r.mark(); pyperclip.copy("OLD"); r.c("keylog()"); h = Hold("ctrl+alt+space"); st = r.wait("app.state", "recording", 5, .05)
    if while_down:
        r.c(while_down)
    t = time.time(); A.play(speech("fox")); time.sleep(max(0, 1.5 - (time.time() - t))); let_go(h, steps); time.sleep(.15); on = r.c("getattr(Q.focusWidget(), 'text', lambda: type(Q.focusWidget()).__name__)()"); a = r.state(); r.shot("held"); keys = r.c("app._kl.got[:4] + ['...'] + app._kl.got[-14:]"); r.wait_idle(); K.tap("esc") if r.c("Q.activePopupWidget() is not None") == "True" else None
    return st, a, on, events(r), r.msgs(), pyperclip.paste(), keys


def guard_case(r, name, focus, while_down=None):
    out, good = [], {}; r.start(hotkey=SPACE, hotkey_mode="hold", history_enabled=False, model="base", cpu_threads=1, beam_size=5, wait=90); r.c("spy()"); settings(r); r.c("win()._show_page('Home')")
    for order, steps in ORDERS.items():
        r.c("win().settings_search_edit.clear()"); st, a, on, ev, m, clip, keys = held(r, focus, steps, while_down); t = r.c("print(repr(win().settings_search_edit.text()))"); own = name == "search"  # its text goes into the field that has the focus
        good[order] = st and [e[0] for e in ev] == ["hotkey_press", "hotkey_release"] and (t.lower().startswith("'the quick") and "  " not in t if own else said(clip, "lazy") and t == "''"); out.append((order, a, "focus: " + on, [e[0] for e in ev], m, clip, r.c("win().settings_search_edit.text()")))
        if order.startswith("Alt up"):
            print("   window events (type, key, auto-repeat, timestamp, scan code, modifiers):", keys)
    r.c("win().home.record_button.setFocus()"); time.sleep(2.2); events(r); K.tap("space"); time.sleep(.8); ev, st = events(r), r.state(); good["plain Space afterwards presses once"] = [e[0] for e in ev] == ["toggle"] and st == "recording"; out.append((ev, st)); finish(r)
    return all(good.values()), brief([good, out])


@case("H6 hold, a modifier up before Space, focus on Start", repeat=1)
def h6(r):
    return guard_case(r, "start", "win().home.record_button.setFocus()")


@case("H7 hold, a modifier up before Space, focus on Cancel / Don't insert, history off", repeat=1)
def h7(r):
    return guard_case(r, "cancel", "win().home.record_button.setFocus()", "win().home.cancel_button.setFocus()")


@case("H8 hold, a modifier up before Space, focus in Find a setting", repeat=1)
def h8(r):
    return guard_case(r, "search", "win().settings_search_edit.setFocus()")


@case("H9 'Test hotkey' with a combination that is not saved", repeat=1)
def h9(r):
    out, good = [], {}; r.start(); settings(r); r.c("win()._show_page('General')"); r.c("win().hotkey_edit.setText('<ctrl>+<shift>+<space>')")
    opts = "[b.isChecked() for b in (win().rb_paste, win().rb_type, win().rb_hold, win().chk_live_typing, win().chk_append_space)]"
    for how in ("tap", "1 s hold"):
        time.sleep(1.5); before = r.c(opts); r.c("win().hotkey_test_button.setFocus()"); r.c("later(win().hotkey_test_button.click)"); time.sleep(.6); s0, on = r.c("win().hotkey_test_status.text()"), r.c("[type(Q.focusWidget()).__name__, Q.focusWidget().text()]")
        if how == "tap":
            K.tap("ctrl+shift+space")
        else:
            h = Hold("ctrl+shift+space"); time.sleep(1); h.release()
        time.sleep(.3); s1 = r.c("win().hotkey_test_status.text()"); time.sleep(1.5); s2, after = r.c("win().hotkey_test_status.text()"), r.c(opts); good[how] = "Press" in s0 and "works" in s1 and s1 == s2 and before == after; out.append((how, s0, "focus meanwhile", on, s1, s2, before, after, r.c("Q.focusWidget().text()"), r.state()))
    K.tap("space"); time.sleep(.6); s3 = r.c("win().hotkey_test_status.text()"); good["plain Space presses the button"] = "Press" in s3; out.append(s3); return all(good.values()), brief([good, out])


@case("H10 hold, Ctrl up first while Alt and Space stay down a moment: the system menu", repeat=1)
def h10(r):
    out, good = [], {}; r.start(hotkey=SPACE, hotkey_mode="hold"); r.take("fox", "ctrl+alt+space", hold=True)
    for n, steps in (("no repeat in between", ["-ctrl", "-alt", "-space"]), ("one repeat", ["-ctrl", 1, "-alt", "-space"]), ("three repeats", MENU)):
        r.field(); r.clear(); r.mark(); pyperclip.copy("OLD"); h = Hold("ctrl+alt+space"); r.wait("app.state", "recording", 5, .05); A.play(speech("fox")); let_go(h, steps); time.sleep(.2); r.shot("h10-" + n.split()[0]); r.wait_idle(); time.sleep(.5); t, clip = r.text(), pyperclip.paste(); good[n] = said(t, "lazy"); out.append((n, t, r.msgs(), clip, len(r.hist()))); K.tap("esc"); time.sleep(.2); K.tap("esc")
    return all(good.values()), brief([good, out])
