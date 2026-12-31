"""Which window is in front, and handing the front back to the one the user
worked in.

Three things in front take no transcript: one of the app's own windows, unless a
text field in it has the focus (`App.own_window_focused`), and on Windows the
taskbar or the desktop and any window with a menu open. A paste there goes
nowhere, and nobody is told — which is what became of every take stopped from
the tray menu (#534): the click on the icon puts the taskbar in front, and
Windows leaves it there when the menu closes. So the app notes which window is
in front ten times a second (`App._poll`), every entry of the menu that opens no
window gives that one the front back, and where that fails `textless_front` says
who has it, for the caller to use the clipboard instead.

By the time the menu opens it is too late to look: the click that opens it has
already moved the front. Qt-free, stdlib only. Off Windows nothing is asked:
no window manager there hands the focus to its panel for a menu.
"""

from __future__ import annotations

import ctypes
import functools
import logging
import sys
import time

from . import APP_NAME

log = logging.getLogger(__name__)

# Window classes of the taskbar — of the first and of any further monitor — and
# of the flyout behind its arrow with the icons that do not fit (Windows 10, 11).
_TASKBAR = frozenset(
    {
        "Shell_TrayWnd",
        "Shell_SecondaryTrayWnd",
        "NotifyIconOverflowWindow",
        "TopLevelWindowForOverflowXamlIsland",
    }
)
# …and of the desktop: which of the two is in front depends on the wallpaper.
_DESKTOP = frozenset({"Progman", "WorkerW"})
# …and of what the shell lays over the user's window for a moment. The names of
# the switcher and of Quick Settings as NVDA has them (its app modules `explorer`
# and `shellexperiencehost`).
_OVERLAYS = frozenset(
    {
        # Start, Search, the flyouts of volume, clock and notifications. An app
        # of this kind is in front as an ApplicationFrameWindow.
        "Windows.UI.Core.CoreWindow",
        "ControlCenterWindow",  # Quick Settings, Windows 11
        # Alt+Tab and Task View, and what is in front while they come and go.
        "XamlExplorerHostIslandWindow",
        "MultitaskingViewFrame",
        "ForegroundStaging",
    }
)

_DWMWA_CLOAKED = 14
# GUITHREADINFO.flags of a thread with a menu open: in menu mode, in that of a
# system menu, with a pop-up menu. Letting go of Ctrl first after a take with
# Ctrl+Alt+Space opens the system menu, as Alt+Space does.
_MENU_OPEN = 0x04 | 0x08 | 0x10

# How long a finished transcript waits for the taskbar to leave the front: it is
# there from the click on a window's button until that window is up.
PASSING_S = 0.3
_PASSING_POLL_S = 0.03

# The window the user worked in and its process, or None. The process because
# Windows gives the number of a closed window to a new one.
# Qt main thread only.
_worked_in: tuple[int, int] | None = None

_failure_logged = False


class _Rect(ctypes.Structure):
    """RECT (windef.h)."""

    _fields_ = [(side, ctypes.c_int32) for side in ("left", "top", "right", "bottom")]


class _GuiThreadInfo(ctypes.Structure):
    """GUITHREADINFO (winuser.h)."""

    _fields_ = [
        ("cbSize", ctypes.c_uint32),
        ("flags", ctypes.c_uint32),
        ("hwndActive", ctypes.c_void_p),
        ("hwndFocus", ctypes.c_void_p),
        ("hwndCapture", ctypes.c_void_p),
        ("hwndMenuOwner", ctypes.c_void_p),
        ("hwndMoveSize", ctypes.c_void_p),
        ("hwndCaret", ctypes.c_void_p),
        ("rcCaret", _Rect),
    ]


class NoTextFrontError(RuntimeError):
    """Raised right before a paste that would go nowhere: the taskbar, the
    desktop or an open menu has the front. Typing instead would go there too."""


@functools.lru_cache(maxsize=1)
def _user32():
    user32 = ctypes.WinDLL("user32")
    hwnd, dword, flag = ctypes.c_void_p, ctypes.c_uint32, ctypes.c_int
    for name, restype, *argtypes in (
        ("GetForegroundWindow", hwnd),
        ("SetForegroundWindow", flag, hwnd),
        ("IsWindowVisible", flag, hwnd),
        ("IsIconic", flag, hwnd),
        ("GetClassNameW", flag, hwnd, ctypes.c_wchar_p, flag),
        ("GetWindowThreadProcessId", dword, hwnd, ctypes.c_void_p),
        ("GetGUIThreadInfo", flag, dword, ctypes.c_void_p),
    ):
        function = getattr(user32, name)
        function.restype, function.argtypes = restype, argtypes
    return user32


@functools.lru_cache(maxsize=1)
def _dwmapi():
    dwmapi = ctypes.WinDLL("dwmapi")
    function = dwmapi.DwmGetWindowAttribute
    function.restype = ctypes.c_int32
    function.argtypes = [ctypes.c_void_p, ctypes.c_uint32, ctypes.c_void_p, ctypes.c_uint32]
    return dwmapi


def _guarded(fallback):
    """Answer `fallback` off Windows and when a call fails — logged once, for
    `remember` runs all the time."""

    def wrap(function):
        @functools.wraps(function)
        def guarded():
            global _failure_logged
            if sys.platform != "win32":
                return fallback
            try:
                return function(_user32())
            except Exception:
                if not _failure_logged:
                    _failure_logged = True
                    log.warning("could not ask Windows for the window in front", exc_info=True)
                return fallback

        return guarded

    return wrap


def _class_name(user32, window) -> str:
    name = ctypes.create_unicode_buffer(256)
    user32.GetClassNameW(window, name, len(name))
    return name.value


def _process(user32, window) -> int:
    """The process `window` belongs to, 0 when there is no such window."""
    pid = ctypes.c_uint32()
    user32.GetWindowThreadProcessId(window, ctypes.byref(pid))
    return pid.value


def _cloaked(window) -> bool:
    """Whether Windows keeps `window` off the screen although it counts as
    visible: a suspended Store app, or a window on another virtual desktop."""
    value = ctypes.c_uint32()
    failed = _dwmapi().DwmGetWindowAttribute(
        window, _DWMWA_CLOAKED, ctypes.byref(value), ctypes.sizeof(value)
    )
    return not failed and bool(value.value)


@_guarded(None)
def remember(user32) -> None:
    """Note the window in front as the one the user works in. Not to be called
    while a menu of the app is open: that is not where anybody works.

    The taskbar is passed over, it is the way to the tray menu, and so is a
    flyout or Start: they close at the click on the icon. The desktop is
    not: whoever clicked on it has left the window before, and text that turns
    up there would be a surprise."""
    global _worked_in
    window = user32.GetForegroundWindow()
    if not window or not user32.IsWindowVisible(window):
        return
    name = _class_name(user32, window)
    if name in _TASKBAR or name in _OVERLAYS:
        return
    _worked_in = None if name in _DESKTOP else (window, _process(user32, window))


@_guarded(False)
def give_back(user32) -> bool:
    """Put the window the user worked in back in front; whether Windows agreed.

    Only from the click that chose a menu entry: Windows lets a process move
    the front as long as the last input went to it. A window that has been
    closed, minimized or cloaked meanwhile stays as it is."""
    if _worked_in is None:
        return False
    window, process = _worked_in
    if (
        _process(user32, window) != process
        or not user32.IsWindowVisible(window)
        or user32.IsIconic(window)
        or _cloaked(window)
    ):
        log.info("the window in front before the tray menu is gone — the taskbar keeps the focus")
        return False
    if user32.SetForegroundWindow(window):
        return True
    log.info("Windows did not put the window before the tray menu back in front")
    return False


@_guarded("")
def _shell_in_front(user32) -> str | None:
    """The taskbar, the desktop or an open menu as a message names it, "" when
    none has the front, and None when no window has: it is just being handed on."""
    window = user32.GetForegroundWindow()
    if not window:
        return None
    name = _class_name(user32, window)
    info = _GuiThreadInfo(cbSize=ctypes.sizeof(_GuiThreadInfo))
    thread = user32.GetWindowThreadProcessId(window, None)
    known = user32.GetGUIThreadInfo(thread, ctypes.byref(info))
    if name not in _TASKBAR and name not in _DESKTOP:
        return "An open menu" if known and info.flags & _MENU_OPEN else ""
    # A file being renamed on the desktop, or a toolbar with an address field.
    if known and info.hwndFocus and _class_name(user32, info.hwndFocus) == "Edit":
        return ""
    return "The taskbar" if name in _TASKBAR else "The desktop"


def textless_front(app, patience: float = 0.0) -> str:
    """Who has the focus where text inserted now would be lost, as a message
    names it; "" when there is nothing to say against inserting. Any thread —
    but not Qt's with `patience`, the seconds to wait for the taskbar, the
    desktop or a menu to give way. An own window stays, so nothing waits for it.
    getattr for the self-test's stubs."""
    deadline = time.monotonic() + patience
    while True:
        if getattr(app, "own_window_focused", False):
            return APP_NAME
        front = _shell_in_front()
        if front == "" or time.monotonic() >= deadline:
            return front or ""
        time.sleep(_PASSING_POLL_S)


def require_text_front() -> None:
    """The second look, right before the Ctrl+V (`Injector._paste`): the front
    can go to the taskbar while the clipboard settles, and the paste was lost
    without a word. Raises NoTextFrontError when it does not come back within
    PASSING_S. Off Qt's thread only."""
    front = textless_front(None, PASSING_S)
    if front:
        raise NoTextFrontError(f"{front[0].lower()}{front[1:]} has the focus")
