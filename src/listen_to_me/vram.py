"""Graphics memory (VRAM) usage of the NVIDIA card, read through NVML.

NVML is the library `nvidia-smi` itself talks to; every NVIDIA driver installs
it. Loaded with ctypes, so this costs no dependency — and no process spawn per
reading, which matters for a check that runs every few seconds (#524).

Qt-free and import-light: nothing here touches the library until the first
`read()`. Only the first graphics card is read — the one CTranslate2 and ONNX
Runtime put a model on by default.
"""

from __future__ import annotations

import ctypes
import logging
import os
import sys
import threading
from dataclasses import dataclass

log = logging.getLogger(__name__)

_SUCCESS = 0


class Unavailable(Exception):
    """The VRAM usage cannot be read; the message says why, worded for the
    user (it ends up in a notification and on the Engine page)."""


@dataclass(frozen=True)
class Reading:
    """Bytes in use and bytes in total on the card, all processes included —
    the numbers Task Manager and `nvidia-smi` show."""

    used: int
    total: int

    @property
    def percent(self) -> float:
        return 100.0 * self.used / self.total


class _Memory(ctypes.Structure):
    _fields_ = [
        ("total", ctypes.c_ulonglong),
        ("free", ctypes.c_ulonglong),
        ("used", ctypes.c_ulonglong),
    ]


def library_candidates(platform: str | None = None, environ=None) -> list[str]:
    """Where NVML lives. Full paths on Windows — a bare `nvml.dll` would be
    resolved through the DLL search order, and a library found first in some
    other directory is not the driver's."""
    platform = sys.platform if platform is None else platform
    environ = os.environ if environ is None else environ
    if platform == "win32":
        root = environ.get("SystemRoot") or r"C:\Windows"
        programs = environ.get("ProgramW6432") or environ.get("ProgramFiles") or r"C:\Program Files"
        return [
            os.path.join(root, "System32", "nvml.dll"),
            os.path.join(programs, "NVIDIA Corporation", "NVSMI", "nvml.dll"),
        ]
    return ["libnvidia-ml.so.1", "libnvidia-ml.so"]


def _load_library():
    for name in library_candidates():
        try:
            return ctypes.CDLL(name)
        except OSError:
            continue
    raise Unavailable("no NVIDIA graphics driver was found")


class NvmlReader:
    """Reads the first card's memory usage. `load` returns the NVML library
    object — the self-test passes a fake one."""

    def __init__(self, load=_load_library):
        self._load = load
        self._lock = threading.Lock()
        self._lib = None
        self._handle = None

    def _open(self) -> None:
        lib = self._load()
        code = lib.nvmlInit_v2()
        if code != _SUCCESS:
            raise Unavailable(f"the NVIDIA driver did not start (NVML error {code})")
        handle = ctypes.c_void_p()
        code = lib.nvmlDeviceGetHandleByIndex_v2(ctypes.c_uint(0), ctypes.byref(handle))
        if code != _SUCCESS:
            lib.nvmlShutdown()
            raise Unavailable(f"no NVIDIA graphics card was found (NVML error {code})")
        self._lib, self._handle = lib, handle

    def read(self) -> Reading:
        """The current usage; raises `Unavailable` when it cannot be read. A
        failed reading drops the driver session, so the next one starts over —
        a driver update or a card that was reset is picked up by itself."""
        with self._lock:
            try:
                if self._lib is None:
                    self._open()
                memory = _Memory()
                code = self._lib.nvmlDeviceGetMemoryInfo(self._handle, ctypes.byref(memory))
            except (AttributeError, OSError) as exc:
                # A driver too old to export these calls, or one that faults.
                self._close_locked()
                raise Unavailable(f"the NVIDIA driver cannot be asked ({exc})") from exc
            if code != _SUCCESS:
                self._close_locked()
                raise Unavailable(f"the graphics memory could not be read (NVML error {code})")
            if memory.total <= 0:
                raise Unavailable("the graphics card reports no memory")
            return Reading(used=int(memory.used), total=int(memory.total))

    def _close_locked(self) -> None:
        lib, self._lib, self._handle = self._lib, None, None
        if lib is not None:
            try:
                lib.nvmlShutdown()
            except Exception:
                log.debug("NVML shutdown failed", exc_info=True)

    def close(self) -> None:
        with self._lock:
            self._close_locked()


_reader = NvmlReader()


def read() -> Reading:
    """The first NVIDIA card's VRAM usage, through the process-wide reader."""
    return _reader.read()
