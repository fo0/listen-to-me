"""The recording devices Windows lists right now and the output it plays
through, asked of WinMM directly.

PortAudio cannot answer that: its list is as old as its last initialization
(`device_scan.rescan`). And on Windows the difference is dangerous. MME
leads PortAudio's device list there, and opening an MME device hands WinMM the
*position* it had when PortAudio listed it — so once a headset is unplugged,
the device behind it answers to its number, the stream opens without an error,
and a take records the wrong microphone. `device_scan.inputs_changed` compares
the names from here with those of the last scan before that can happen.
The default output is as old in PortAudio, and the user switches it while the
app runs: `system_audio` picks the loopback device by it.

stdlib only, never raises, nothing but None outside Windows.
"""

from __future__ import annotations

import ctypes
import logging
import sys

log = logging.getLogger(__name__)

_failure_logged = False

# MME cuts a device name to this many UTF-16 units; an emoji is two.
NAME_LIMIT = 31

_WAVE_MAPPER = 0xFFFFFFFF
_DRVM_MAPPER_PREFERRED_GET = 0x2015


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


class _WaveOutCaps(ctypes.Structure):
    """WAVEOUTCAPSW (mmeapi.h)."""

    _fields_ = [*_WaveInCaps._fields_, ("dwSupport", ctypes.c_uint32)]


def recording_devices() -> tuple[str, ...] | None:
    """The names of the recording devices in WinMM's order, or None when they
    cannot be told: not on Windows, or the call failed (logged once — it runs
    before every take)."""
    return _answer(_ask)


def default_output() -> str | None:
    """The name of the output Windows plays through by default, cut to
    `NAME_LIMIT`. None when it cannot be told, as above, and when
    there is no output."""
    return _answer(_ask_default_output)


def cut_name(name: str) -> str:
    """`name` as MME has it, to compare one from elsewhere with one from here."""
    return _decoded(name.encode("utf-16-le", "surrogatepass")[: 2 * NAME_LIMIT])


def _answer(ask):
    global _failure_logged
    if sys.platform != "win32":
        return None
    try:
        return ask(ctypes.WinDLL("winmm"))
    except Exception:
        if not _failure_logged:
            _failure_logged = True
            log.warning("could not ask Windows for its audio devices", exc_info=True)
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
        names.append(_name(caps))
    return tuple(names)


def _ask_default_output(winmm) -> str | None:
    message, details = winmm.waveOutMessage, winmm.waveOutGetDevCapsW
    message.argtypes = [ctypes.c_size_t, ctypes.c_uint, ctypes.c_void_p, ctypes.c_void_p]
    message.restype = ctypes.c_uint
    details.argtypes = [ctypes.c_size_t, ctypes.c_void_p, ctypes.c_uint]
    details.restype = ctypes.c_uint
    number, flags = ctypes.c_uint32(_WAVE_MAPPER), ctypes.c_uint32()
    failed = message(
        _WAVE_MAPPER, _DRVM_MAPPER_PREFERRED_GET, ctypes.byref(number), ctypes.byref(flags)
    )
    if failed or number.value == _WAVE_MAPPER:
        return None
    caps = _WaveOutCaps()
    if details(number.value, ctypes.byref(caps), ctypes.sizeof(caps)):
        return None
    return _name(caps) or None


def _name(caps) -> str:
    return _decoded(bytes(caps.szPname))


def _decoded(raw: bytes) -> str:
    # "replace": the cut can fall into the middle of a character.
    return raw.decode("utf-16-le", "replace").split("\0", 1)[0]
