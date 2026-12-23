"""Typing on Windows, every character sent as the character it is.

pynput presses the *key* of a character wherever the keyboard layout has one
without Shift, and Windows then makes a character of that key press again — by
rules that belong to a person typing: Caps Lock turned the whole transcript to
upper case, and a dead key (^ or ` on a German layout, ' on US-International)
merged with the character after it, so `'em all` arrived as `ém all` (#534).
KEYEVENTF_UNICODE hands over the character and leaves nothing to the layout;
pynput itself uses it for every character that needs Shift.

Characters only: a line break or a tab would arrive as a character too and not
as Enter or Tab. Nothing hands one over (`injector.sanitize_typed_text`).
"""

from __future__ import annotations

import ctypes
import logging

log = logging.getLogger(__name__)

_INPUT_KEYBOARD = 1
_KEYEVENTF_KEYUP = 0x0002
_KEYEVENTF_UNICODE = 0x0004


class _KeybdInput(ctypes.Structure):
    """KEYBDINPUT (winuser.h)."""

    _fields_ = [
        ("wVk", ctypes.c_uint16),
        ("wScan", ctypes.c_uint16),
        ("dwFlags", ctypes.c_uint32),
        ("time", ctypes.c_uint32),
        ("dwExtraInfo", ctypes.c_size_t),
    ]


class _MouseInput(ctypes.Structure):
    """MOUSEINPUT — never sent, but the largest member of INPUT's union, and
    SendInput refuses a structure of any other size."""

    _fields_ = [
        ("dx", ctypes.c_int32),
        ("dy", ctypes.c_int32),
        ("mouseData", ctypes.c_uint32),
        ("dwFlags", ctypes.c_uint32),
        ("time", ctypes.c_uint32),
        ("dwExtraInfo", ctypes.c_size_t),
    ]


class _InputUnion(ctypes.Union):
    _fields_ = [("mi", _MouseInput), ("ki", _KeybdInput)]


class _Input(ctypes.Structure):
    """INPUT (winuser.h)."""

    _fields_ = [("type", ctypes.c_uint32), ("value", _InputUnion)]


def _events(character: str) -> list[_Input]:
    """Pressing and releasing `character`. One beyond U+FFFF, an emoji for one,
    is two UTF-16 units, which only make a character when nothing comes between
    their two presses."""
    raw = character.encode("utf-16-le", "surrogatepass")
    units = [int.from_bytes(raw[at : at + 2], "little") for at in range(0, len(raw), 2)]
    return [
        _Input(_INPUT_KEYBOARD, _InputUnion(ki=_KeybdInput(wScan=unit, dwFlags=flags)))
        for flags in (_KEYEVENTF_UNICODE, _KEYEVENTF_UNICODE | _KEYEVENTF_KEYUP)
        for unit in units
    ]


def type_text(text: str) -> int:
    """Type `text` into the focused window. The number of characters Windows
    refused, which it does while the lock screen or a UAC prompt has the
    keyboard."""
    user32 = ctypes.WinDLL("user32", use_last_error=True)
    send = user32.SendInput
    send.argtypes, send.restype = [ctypes.c_uint, ctypes.c_void_p, ctypes.c_int], ctypes.c_uint
    refused = error = 0
    for character in text:
        events = _events(character)
        array = (_Input * len(events))(*events)
        if send(len(events), array, ctypes.sizeof(_Input)) != len(events):
            # Now: the next call replaces it.
            refused, error = refused + 1, ctypes.get_last_error()
    if refused:
        log.warning(
            "Windows did not take %d of %d typed characters (error %d)", refused, len(text), error
        )
    return refused
