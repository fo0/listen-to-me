"""TEMPORARY (#534): keyboard, mouse and windows for the Windows check.

Every key carries MARK in dwExtraInfo. Windows flags whatever SendInput sends
as injected, and pynput's GlobalHotKeys ignores such keys; the test launcher
(launcher.py) takes the flag off keys with this mark — they stand for the
user's keyboard — and leaves it on every key the app itself sends."""
import ctypes, time
from ctypes import wintypes

MARK, LOST = 0x4C544D01, 0x4C544D02
u32 = ctypes.WinDLL("user32", use_last_error=True)
k32 = ctypes.WinDLL("kernel32", use_last_error=True)
VK = {"ctrl": 0xA2, "rctrl": 0xA3, "alt": 0xA4, "altgr": 0xA5, "shift": 0xA0, "rshift": 0xA1, "win": 0x5B, "space": 0x20, "enter": 0x0D, "esc": 0x1B,
      "tab": 0x09, "caps": 0x14, "back": 0x08, "del": 0x2E, "end": 0x23, "home": 0x24, **{f"f{i}": 0x6F + i for i in range(1, 25)}}
EXT = {0xA3, 0xA5, 0x5B, 0x2E, 0x23, 0x24}


class KI(ctypes.Structure):
    _fields_ = [("vk", wintypes.WORD), ("scan", wintypes.WORD), ("flags", wintypes.DWORD), ("time", wintypes.DWORD), ("extra", ctypes.c_size_t)]


class MI(ctypes.Structure):
    _fields_ = [("dx", wintypes.LONG), ("dy", wintypes.LONG), ("data", wintypes.DWORD), ("flags", wintypes.DWORD), ("time", wintypes.DWORD), ("extra", ctypes.c_size_t)]


class UN(ctypes.Union):
    _fields_ = [("ki", KI), ("mi", MI)]


class IN(ctypes.Structure):
    _fields_ = [("type", wintypes.DWORD), ("u", UN)]


def _send(*items):
    arr = (IN * len(items))(*items)
    return u32.SendInput(len(items), arr, ctypes.sizeof(IN))


def vk(name):
    name = name.lower()
    return VK[name] if name in VK else ord(name.upper())


def key(name, down, mark=MARK):
    v = vk(name)
    flags = (1 if v in EXT else 0) | (0 if down else 2)
    i = IN(1); i.u.ki = KI(v, u32.MapVirtualKeyW(v, 0), flags, 0, mark)
    return _send(i)


def down(combo, gap=.02):
    for n in combo.split("+"):
        key(n, True); time.sleep(gap)


def up(combo, gap=.02):
    for n in reversed(combo.split("+")):
        key(n, False); time.sleep(gap)


def tap(combo, held=.08):
    down(combo); time.sleep(held); up(combo)


def hold_repeat(combo, seconds, last_only=True):
    """Hold a combination the way a keyboard does: the last key repeats."""
    down(combo); end = time.time() + seconds; time.sleep(.5)
    while time.time() < end:
        key(combo.split("+")[-1], True); time.sleep(.033)


def type_text(text):
    for ch in text:
        for f in (4, 6):
            i = IN(1); i.u.ki = KI(0, ord(ch), f, 0, MARK); _send(i)
        time.sleep(.01)


def is_down(name):
    return bool(u32.GetAsyncKeyState(vk(name)) & 0x8000)


def stuck():
    """Every key Windows reports as down now."""
    return [hex(v) for v in range(8, 0xFF) if u32.GetAsyncKeyState(v) & 0x8000]


def title(h):
    b = ctypes.create_unicode_buffer(300); u32.GetWindowTextW(h, b, 300); return b.value


def pid_of(h):
    p = wintypes.DWORD(); u32.GetWindowThreadProcessId(h, ctypes.byref(p)); return p.value


def foreground():
    h = u32.GetForegroundWindow(); return h, title(h), pid_of(h)


def windows(visible=True):
    out = []
    PROC = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    def cb(h, _):
        if (not visible or u32.IsWindowVisible(h)) and title(h):
            out.append((h, title(h), pid_of(h)))
        return True
    u32.EnumWindows(PROC(cb), 0); return out


def find(name, pid=None, visible=True):
    for h, t, p in windows(visible):
        if (t == name or (name.endswith("*") and t.startswith(name[:-1]))) and pid in (None, p):
            return h


def focus(name, pid=None):
    """Bring a window to the front as a click of the user would."""
    h = name if isinstance(name, int) else find(name, pid)
    if not h:
        return False
    for _ in range(5):
        u32.ShowWindow(h, 9 if u32.IsIconic(h) else 5)
        fg = u32.GetForegroundWindow()
        me, other = k32.GetCurrentThreadId(), u32.GetWindowThreadProcessId(fg, None)
        u32.AttachThreadInput(me, other, True)
        u32.BringWindowToTop(h); u32.SetForegroundWindow(h)
        u32.AttachThreadInput(me, other, False)
        time.sleep(.15)
        if u32.GetForegroundWindow() == h:
            return True
        i = IN(1); i.u.ki = KI(0x87, 0, 0, 0, MARK); j = IN(1); j.u.ki = KI(0x87, 0, 2, 0, MARK); _send(i, j)  # F24 lets SetForegroundWindow through
    return u32.GetForegroundWindow() == h


def click(x, y, button="left"):
    u32.SetCursorPos(int(x), int(y)); time.sleep(.05)
    d, r = (2, 4) if button == "left" else (8, 16)
    for f in (d, r):
        i = IN(0); i.u.mi = MI(0, 0, 0, f, 0, MARK); _send(i); time.sleep(.04)


def pid_at(x, y):
    """Whose window is on top at this point."""
    u32.WindowFromPoint.argtypes = [wintypes.POINT]; u32.WindowFromPoint.restype = wintypes.HWND
    return pid_of(u32.WindowFromPoint(wintypes.POINT(int(x), int(y))))


def maximize(h, on=True):
    u32.ShowWindow(h, 3 if on else 9)


def cls(h):
    b = ctypes.create_unicode_buffer(200); u32.GetClassNameW(wintypes.HWND(h), b, 200); return b.value


def fronts(n=10, wait=.2):
    """Who is in front over the next moments: class and title, without repeats."""
    import time
    out = []
    for _ in range(n):
        h, t, _p = foreground(); x = [cls(h), t]
        if not out or out[-1] != x:
            out.append(x)
        time.sleep(wait)
    return out


def image(pid):
    """The file name of a process."""
    import psutil
    try:
        return psutil.Process(pid).name()
    except Exception as exc:
        return repr(exc)[:60]


_UIA = r"""
Add-Type -AssemblyName UIAutomationClient, UIAutomationTypes
$any = [Windows.Automation.Condition]::TrueCondition
foreach ($w in [Windows.Automation.AutomationElement]::RootElement.FindAll('Children', $any)) {
  if (-not ($w.Current.ClassName -match '%s' -or $w.Current.ProcessId -in @(%s))) { continue }
  foreach ($e in $w.FindAll('Subtree', $any)) {
    if ($e.Current.Name -match '%s') { $r = $e.Current.BoundingRectangle; [Console]::WriteLine("$([int]$r.X)|$([int]$r.Y)|$([int]$r.Width)|$([int]$r.Height)|$($e.Current.ControlType.ProgrammaticName)|$($e.Current.Name)") }
  }
}
"""


def uia(name, cls="^$", pids=()):
    """[x, y, name, type] (the middle) of what is on the screen in the top
    windows of a class or a process, found by its name."""
    import subprocess
    q = subprocess.run(["powershell", "-NoProfile", "-Command", _UIA % (cls, ",".join(map(str, pids)) or "-1", name)], capture_output=True, text=True, creationflags=0x08000000, timeout=90)
    out = []
    for line in q.stdout.splitlines():
        x, y, w, h, kind, label = line.split("|", 5)
        if int(w) > 0 and int(h) > 0:
            out.append([int(x) + int(w) // 2, int(y) + int(h) // 2, label, kind.split(".")[-1]])
    if q.stderr.strip():
        print("   uia:", q.stderr.strip()[:400])
    return out


def minimize_all(but=()):
    """Every titled window out of the way; the desktop is in front then."""
    done = []
    for h, t, pid in windows():
        if h not in but and cls(h) not in ("Progman", "WorkerW", "Shell_TrayWnd") and not u32.IsIconic(h):
            u32.ShowWindow(h, 6); done.append(t[:40])
    return done


def screen(w, h):
    import struct
    mode = ctypes.create_string_buffer(220); struct.pack_into("<H", mode, 68, 220)
    if u32.EnumDisplaySettingsW(None, -1, mode):
        struct.pack_into("<I", mode, 72, 0x180000); struct.pack_into("<II", mode, 172, w, h); u32.ChangeDisplaySettingsW(mode, 0)
    return [u32.GetSystemMetrics(i) for i in (0, 1)]


def press(x, y, held=.12):
    """A mouse click as slow as a human one."""
    u32.SetCursorPos(int(x), int(y)); time.sleep(.04); i = IN(0); i.u.mi = MI(0, 0, 0, 2, 0, MARK); _send(i); time.sleep(held); i = IN(0); i.u.mi = MI(0, 0, 0, 4, 0, MARK); _send(i)


_DESK = {}


def secure(on):
    """Another input desktop, which is what the lock screen and the UAC prompt
    are: programs of the user's desktop cannot type while it is on."""
    u32.CreateDesktopW.restype = u32.OpenDesktopW.restype = ctypes.c_void_p; u32.SwitchDesktop.argtypes = [ctypes.c_void_p]
    u32.CreateDesktopW.argtypes = [wintypes.LPCWSTR, wintypes.LPCWSTR, ctypes.c_void_p, wintypes.DWORD, wintypes.DWORD, ctypes.c_void_p]; u32.OpenDesktopW.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
    if not _DESK:
        _DESK[True] = u32.CreateDesktopW("LTMsecure", None, None, 0, 0x10000000, None); _DESK[False] = u32.OpenDesktopW("Default", 0, False, 0x10000000)
    return u32.SwitchDesktop(_DESK[on])


def input_desktop():
    """The name of the desktop that has the keyboard, or why it is not told."""
    u32.OpenInputDesktop.restype = ctypes.c_void_p; h = u32.OpenInputDesktop(0, False, 1)
    if not h:
        return f"closed to us (error {ctypes.get_last_error()})"
    b = ctypes.create_unicode_buffer(80); n = wintypes.DWORD(); u32.GetUserObjectInformationW.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD, ctypes.c_void_p]
    u32.GetUserObjectInformationW(h, 2, b, 160, ctypes.byref(n)); return b.value
