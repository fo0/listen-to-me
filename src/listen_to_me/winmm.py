"""The recording devices Windows lists right now, asked of WinMM directly.

PortAudio cannot answer that: its list is as old as its last initialization
(`device_scan.rescan`). And on Windows the difference is dangerous. MME
leads PortAudio's device list there, and opening an MME device hands WinMM the
*position* it had when PortAudio listed it — so once a headset is unplugged,
the device behind it answers to its number, the stream opens without an error,
and a take records the wrong microphone. `device_scan.inputs_changed` compares
the names from here with those of the last scan before that can happen.

stdlib only, never raises, nothing but None outside Windows.
"""

from __future__ import annotations

import ctypes
import logging
import sys

log = logging.getLogger(__name__)

_failure_logged = False


class _WaveInCaps(ctypes.Structure):
    """WAVEINCAPSW (mmeapi.h); MAXPNAMELEN is 32."""

    _fields_ = [
        ("wMid", ctypes.c_uint16),
        ("wPid", ctypes.c_uint16),
        ("vDriverVersion", ctypes.c_uint32),
        ("szPname", ctypes.c_uint16 * 32),
        ("dwFormats", ctypes.c_uint32),
        ("wChannels", ctypes.c_uint16),
        ("wReserved1", ctypes.c_uint16),
    ]


def recording_devices() -> tuple[str, ...] | None:
    """The names of the recording devices in WinMM's order, or None when they
    cannot be told: not on Windows, or the call failed (logged once — it runs
    before every take that has a device of its own)."""
    global _failure_logged
    if sys.platform != "win32":
        return None
    try:
        return _ask(ctypes.WinDLL("winmm"))
    except Exception:
        if not _failure_logged:
            _failure_logged = True
            log.warning("could not ask Windows for its recording devices", exc_info=True)
        return None


def _ask(winmm) -> tuple[str, ...]:
    count, details = winmm.waveInGetNumDevs, winmm.waveInGetDevCapsW
    count.argtypes, count.restype = [], ctypes.c_uint
    details.argtypes = [ctypes.c_size_t, ctypes.c_void_p, ctypes.c_uint]
    details.restype = ctypes.c_uint
    names = []
    for number in range(count()):
        caps = _WaveInCaps()
        # A device that goes away in between leaves its name empty, which is
        # a difference like any other.
        details(number, ctypes.byref(caps), ctypes.sizeof(caps))
        raw = bytes(caps.szPname).decode("utf-16-le", "replace")
        names.append(raw.split("\0", 1)[0])
    return tuple(names)
