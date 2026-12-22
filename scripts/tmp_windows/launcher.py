"""TEMPORARY (#534): the real app plus a debug socket and, for keys that carry
winkeys.MARK, no "injected" flag. Nothing else of the app is changed.

Code sent to 127.0.0.1:$LTM_DBG_PORT runs on the Qt main thread. A frozen test
build (update lane) also points the updater at $LTM_UPD, a local server."""
import ctypes, contextlib, io, os, queue, socket, sys, threading, time, traceback
from pathlib import Path

if os.environ.get("LTM_SRC") and not getattr(sys, "frozen", False):
    sys.path.insert(0, os.environ["LTM_SRC"])

import listen_to_me  # noqa: E402

BUNDLE = Path(getattr(sys, "_MEIPASS", "."))
if (BUNDLE / "fakever.txt").exists():
    listen_to_me.__version__ = (BUNDLE / "fakever.txt").read_text().strip()

MARK, LOST = 0x4C544D01, 0x4C544D02  # winkeys.py: the user's keys; one the listeners never see

from pynput.keyboard import _win32 as _pk  # noqa: E402

_convert = _pk.Listener._convert


def convert(self, code, msg, lpdata):
    res = _convert(self, code, msg, lpdata)
    extra = ctypes.cast(lpdata, self._LPKBDLLHOOKSTRUCT).contents.dwExtraInfo
    if extra == LOST:
        return None
    if res is not None and extra == MARK:
        return res[0] & ~self._INJECTED_FLAG, res[1]
    return res


_pk.Listener._convert = convert

import listen_to_me.app as A  # noqa: E402

MSGS = []
_notify = A.App.notify


def notify(self, message, force=False):
    MSGS.append((time.time(), str(message)))
    return _notify(self, message, force=force)


A.App.notify = notify

if os.environ.get("LTM_UPD"):
    import listen_to_me.updater as U
    base = os.environ["LTM_UPD"]
    U._API_URL = base + "/repos/{owner_repo}/releases"
    _trusted = U._require_trusted_url
    U._require_trusted_url = lambda url: None if (url or "").startswith(base) else _trusted(url)
    if os.environ.get("LTM_QUIET"):
        import listen_to_me.autoupdate_rules as R
        R.IDLE_QUIET_S = float(os.environ["LTM_QUIET"])

PRELUDE = '''
import time, json, os, sys
W = QtWidgets; B = W.QPushButton
def win(): return app._settings_window
def wiz(): return next((w for w in Q.topLevelWidgets() if type(w).__name__ == "OnboardingWizard" and w.isVisible()), None)
def later(f): QtCore.QTimer.singleShot(0, f)
def ask(b): app._keep = b; later(lambda: b.click())
def btn(w, text): return next(b for b in w.findChildren(B) if b.text().replace("&", "").startswith(text) and not b.isHidden())
def dlg():
    m = Q.activeModalWidget()
    if m is None: return None
    t = m.text() + " / " + m.informativeText() if isinstance(m, W.QMessageBox) else m.windowTitle()
    return type(m).__name__ + ": " + t + " " + str([b.text() for b in m.findChildren(B) if b.isVisible()])
def press(text):
    m = Q.activeModalWidget(); b = next(b for b in m.findChildren(B) if text.lower() in b.text().replace("&", "").lower()); app._keep = (m, b); later(lambda: b.click()); return b.text()
def rect(w):
    p = w.mapToGlobal(QtCore.QPoint(0, 0)); s = w.devicePixelRatioF()
    return [round((p.x() + w.width() / 2) * s), round((p.y() + w.height() / 2) * s)]
def tray(text):
    app.tray._menu.aboutToShow.emit()
    a = next(a for a in app.tray._menu.actions() if text.lower() in a.text().lower()); later(a.trigger); return a.text(), a.isEnabled()
def go(e):
    k = next(i for i in range(win().stack.count()) if win().stack.widget(i).isAncestorOf(e)); win().stack.setCurrentIndex(k); e.setFocus()
def combo(c): return [c.currentText(), [c.itemText(i) for i in range(c.count())]]
def pick(c, text):
    k = next(i for i in range(c.count()) if text in c.itemText(i)); c.setCurrentIndex(k); c.activated.emit(k); return c.currentText()
def front_spy():
    from listen_to_me import foreground as F
    if not hasattr(app, "_fs"):
        app._fs = []; o = F._shell_in_front
        def look():
            v = o(); app._fs.append((round(time.time() % 1000, 2), v)); return v
        F._shell_in_front = look
    app._fs.clear()
class KeyLog(QtCore.QObject):
    def eventFilter(self, o, e):
        if e.type() in (QtCore.QEvent.Type.KeyPress, QtCore.QEvent.Type.KeyRelease, QtCore.QEvent.Type.ShortcutOverride):
            self.got.append((e.type().name, e.key(), e.isAutoRepeat(), e.timestamp(), e.nativeScanCode(), e.modifiers().value))
        return False
def keylog():
    if not hasattr(app, "_kl"): app._kl = KeyLog()
    app._kl.got = []; win().windowHandle().installEventFilter(app._kl)
def spy():
    if not hasattr(app, "_ev"):
        app._ev = []; h = app._handle
        def handle(k, p=None):
            if k in ("toggle", "hotkey_press", "hotkey_release", "cancel"): app._ev.append((k, str(p), app.state))
            return h(k, p)
        app._handle = handle
    app._ev.clear()
'''

JOBS, NS = queue.Queue(), {}
_hooked = A.App._sync_autostart


def hook(self, *a, **k):
    A.App._sync_autostart = _hooked
    from PySide6 import QtCore, QtGui, QtWidgets
    NS.update(app=self, A=A, QtWidgets=QtWidgets, QtCore=QtCore, QtGui=QtGui, Q=QtWidgets.QApplication, MSGS=MSGS)
    exec(PRELUDE, NS)
    self._dbg = QtCore.QTimer(); self._dbg.timeout.connect(pump); self._dbg.start(25)
    threading.Thread(target=serve, daemon=True).start()
    return _hooked(self, *a, **k)


def pump():
    while not JOBS.empty():
        code, done = JOBS.get(); out = io.StringIO()
        try:
            with contextlib.redirect_stdout(out):
                try:
                    r = eval(compile(code, "ctl", "eval"), NS)
                    if r is not None:
                        print(r)
                except SyntaxError:
                    exec(compile(code, "ctl", "exec"), NS)
        except BaseException:
            out.write("ERR " + traceback.format_exc())
        done.append(out.getvalue()); done[0].set()


def serve():
    s = socket.socket(); s.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
    for _ in range(100):
        try:
            s.bind(("127.0.0.1", int(os.environ.get("LTM_DBG_PORT", "53111")))); break
        except OSError:
            time.sleep(.2)
    s.listen(8)
    while True:
        c, _a = s.accept(); threading.Thread(target=answer, args=(c,), daemon=True).start()


def answer(c):
    with c:
        f = c.makefile("rb"); code = f.read().decode()
        ev = threading.Event(); d = [ev]; JOBS.put((code, d)); ok = ev.wait(25)
        with contextlib.suppress(OSError):
            c.sendall((d[1] if ok else "TIMEOUT main thread blocked").encode())


A.App._sync_autostart = hook
if __name__ == "__main__":
    # sys.exit, like __main__.py: whatever keeps the process there keeps it here.
    sys.exit(A.main())
