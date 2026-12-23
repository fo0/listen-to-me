"""The list of audio devices, and when it may be read again.

PortAudio enumerates in `Pa_Initialize` and never again, so every
`sd.query_devices()` answers with the machine as it was when `sounddevice` was
imported: a headset plugged in later does not appear, one that is gone stays
listed. :func:`rescan` is the one place that terminates and initializes it
again — in the library already loaded, so which binary answers (`portaudio`)
does not change. That ends every open stream under its owner, so everything
that talks to PortAudio says so here: :func:`in_use` while it asks something or
opens a stream, :func:`hold` for a stream that stays open.

Which device of the new list a stored one stands for is `device_picks`'s
question. Qt-free and stdlib-only at import time, like `portaudio`.
"""

from __future__ import annotations

import contextlib
import logging
import threading
from typing import NamedTuple

from . import winmm
from .portaudio import device_hostapi

log = logging.getLogger(__name__)

# What keeps a re-scan off everything that talks to PortAudio (:func:`rescan`):
# how many threads are asking it something or opening a stream right now, and
# the streams opened since. Both guarded by the lock, which a running re-scan
# holds — so whoever comes meanwhile waits for the new list.
_use_lock = threading.Lock()
_users = 0
_streams: list = []

# What WinMM listed when PortAudio last did (`inputs_changed`); None = it could
# not be told. Noted ahead of the scan, so that a device arriving in between
# costs a re-scan too many instead of one too few.
_scanned_inputs: tuple[str, ...] | None = None
_scan_noted = False


class InputDevice(NamedTuple):
    """A device PortAudio can record from, as it lists it."""

    index: int
    name: str
    hostapi: str = ""


class Scan(NamedTuple):
    """The input devices before and after a re-scan."""

    before: list[InputDevice]
    after: list[InputDevice]


@contextlib.contextmanager
def in_use():
    """Keep PortAudio initialized while the body asks it something or opens a
    stream; also usable as a decorator (`@in_use()`). A stream that outlives
    the body goes through :func:`hold`."""
    global _users
    with _use_lock:
        if not _scan_noted:  # the first use imports sounddevice, which scans
            _note_scan()
        _users += 1
    try:
        yield
    finally:
        with _use_lock:
            _users -= 1


def hold(stream) -> None:
    """Keep PortAudio initialized until `stream` is closed. The stream itself
    is asked, so no owner has to report that it closed one."""
    with _use_lock:
        _streams[:] = [held for held in _streams if not getattr(held, "closed", False)]
        _streams.append(stream)


def _note_scan() -> None:
    global _scanned_inputs, _scan_noted
    _scanned_inputs, _scan_noted = winmm.recording_devices(), True


def inputs_changed() -> bool | None:
    """Whether Windows lists other recording devices than it did when PortAudio
    last scanned them. Cheap — PortAudio is not asked. None = cannot be told:
    not on Windows, no scan yet, or WinMM did not answer."""
    now = winmm.recording_devices()
    if now is None or _scanned_inputs is None:
        return None
    return now != _scanned_inputs


@in_use()
def list_inputs() -> list[InputDevice]:
    """The input devices of the last scan, [] when PortAudio cannot be asked."""
    try:
        import sounddevice as sd
    except Exception:
        log.debug("could not load PortAudio to list the audio devices", exc_info=True)
        return []
    return _inputs(sd)


def _inputs(sd) -> list[InputDevice]:
    try:
        apis = [str(api.get("name", "")) for api in sd.query_hostapis()]
        devices = list(sd.query_devices())
    except Exception:
        log.debug("could not list the audio devices", exc_info=True)
        return []
    found = []
    for index, device in enumerate(devices):
        if device.get("max_input_channels", 0) > 0:
            api = device_hostapi(device)
            known = api is not None and 0 <= api < len(apis)
            name = str(device.get("name", f"Device {index}"))
            found.append(InputDevice(index, name, apis[api] if known else ""))
    return found


def rescan() -> Scan | None:
    """Make PortAudio list the devices again: the input devices before and
    after. **None means nothing was re-scanned**, because this process has a
    stream open.

    Terminating PortAudio closes every stream under its owner — a take, a kept
    recording being played, a microphone test — and the next call on it
    crashes. So the check is made here, where every opened stream is known
    (:func:`in_use`, :func:`hold`), not by the callers.

    Costs what the first enumeration of a session does, hundreds of
    milliseconds, so it never runs before every take (#222): only when somebody
    asks for it, or when a take cannot use the device it was meant for.

    Every index handed out before is void afterwards. Which device a stored one
    stands for now is `device_picks.follow`'s to say; callers go through
    `device_picks.rescan`. A PortAudio that does not come back up lists nothing,
    and the next call tries again.
    """
    with _use_lock:
        _streams[:] = [held for held in _streams if not getattr(held, "closed", False)]
        if _users or _streams:
            log.info("the audio devices were not re-scanned — an audio stream is open")
            return None
        try:
            import sounddevice as sd
        except Exception:
            log.exception("could not load PortAudio to list the audio devices")
            return Scan([], [])
        before = _inputs(sd)
        _note_scan()
        try:
            # Counted by PortAudio: only the last one ends it, and only an
            # initialize from zero enumerates.
            while sd._initialized:
                sd._terminate()
            sd._initialize()
        except Exception:
            log.exception("could not re-initialize PortAudio")
        after = _inputs(sd)
        log.info("re-scanned the input devices: %d before, %d now", len(before), len(after))
        return Scan(before, after)
