"""Which listed device a stored pick stands for — the microphone and the
system-audio device alike.

A pick is a **device, not an index**. PortAudio hands indices out by position,
so one device unplugged or plugged in makes every index behind it name another
one; what the user picked is stored by its name as well, and the index only
says which of several equal names it was. One rule everywhere — a take, the
dropdowns, the tray menu, a re-scan (`device_scan.rescan`):

* the device at the stored index while it carries the stored name, else the
  device of that name wherever it is listed (:func:`lookup`);
* across a re-scan, where both lists are known, the host API and the number of
  equal names count too (:func:`find`): one of two equal devices gone means the
  pick is gone, because nothing tells which of them is left. Only then: of what
  was unplugged while the app was closed nothing is known, and the one left
  passes for the pick;
* an index alone — a config from before names were stored — counts as far as it
  did then, and is given its name as soon as a list resolves it.

A pick nothing stands for is **missing**, never replaced by what has its index
now. It stays stored and is found again when it is back.

For system audio one thing is stricter (ADR-0009): a device whose name does not
say loopback may be a microphone in the room, so where it cannot be told apart
from another one it is not used until it is picked again.

Qt-free; PortAudio is reached through `device_scan` only.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass, replace

from . import device_scan
from .choices import SOURCE_MIC, SOURCE_SYSTEM
from .device_scan import InputDevice, Scan
from .system_audio import is_loopback_name


@dataclass(frozen=True, eq=False)
class Identity:
    """What a device is recognized by in another list. Compared as an object on
    purpose: a device that goes missing twice has two disappearances to report."""

    name: str  # "" = never listed: nothing can be recognized as it
    hostapi: str = ""  # "" = not known, only the name was stored
    nth: int = 0  # which of the `count` devices that share both
    count: int = 1  # 0 = several, and which of them it is cannot be told


@dataclass(frozen=True)
class Pick:
    """A device as it was picked; no index = none was ("System default",
    "Automatic"). `missing` is set while the last scan did not list it."""

    index: int | None = None
    name: str = ""
    missing: Identity | None = None


# What the config cannot hold: the picks a re-scan found missing, by source.
# Qt main thread only.
_missing: dict[str, Pick] = {}


def listed_inputs(profiles: Sequence[dict]) -> list[InputDevice]:
    """`audio.input_device_profiles`' answer as the rule below reads it."""
    return [
        InputDevice(profile["index"], str(profile.get("name") or ""), profile.get("hostapi", ""))
        for profile in profiles
    ]


def find(identity: Identity, devices: Sequence[InputDevice]) -> InputDevice | None:
    """The device `identity` describes: the same one of equally many under its
    own host API, else under the first that lists as many — the same hardware
    is listed once per host API on Windows, and one of them may drop it."""
    if not identity.name:
        return None
    named = [device for device in devices if device.name == identity.name]
    for hostapi in dict.fromkeys([identity.hostapi, *(device.hostapi for device in named)]):
        twins = [device for device in named if device.hostapi == hostapi]
        if twins and len(twins) >= identity.count:
            return twins[identity.nth]
    return None


def lookup(pick: Pick, devices: Sequence[InputDevice], source: str) -> InputDevice | None:
    """The device of the current list that `pick` stands for; None when it is
    missing, or not to be used unasked."""
    if pick.missing is not None:
        return None
    at_index = next((device for device in devices if device.index == pick.index), None)
    if not pick.name:
        return at_index if at_index is not None and _trusted(at_index.name, source) else None
    if at_index is not None and at_index.name == pick.name:
        return at_index
    if not _trusted(pick.name, source) and _twins(pick.name, devices) > 1:
        return None
    return find(Identity(pick.name), devices)


def follow(pick: Pick, scan: Scan, source: str) -> Pick:
    """`pick` as it reads after a re-scan: under its new index, or missing."""
    if pick.index is None:
        return pick
    identity = pick.missing or _identity(pick, scan.before, source)
    if not identity.name and not scan.after:
        return pick  # no list to go by yet
    if pick.name and not _trusted(pick.name, source):
        twins = _twins(pick.name, scan.after, identity.hostapi)
        if twins and twins != identity.count:
            # Which of the equal devices was picked can no longer be told.
            # Without its name the pick is one that has to be confirmed.
            at = next(device for device in scan.after if device.name == pick.name)
            return Pick(at.index)
    found = find(identity, scan.after)
    known = identity.name if pick.name or _trusted(identity.name, source) else ""
    if found is None:
        return replace(pick, name=known, missing=identity)
    return Pick(found.index, known)


def _identity(pick: Pick, devices: Sequence[InputDevice], source: str) -> Identity:
    if pick.name:
        device = lookup(pick, devices, source)
    else:
        device = next((device for device in devices if device.index == pick.index), None)
    if device is None:
        return Identity(pick.name, count=0 if _twins(pick.name, devices) else 1)
    twins = [other for other in devices if other[1:] == device[1:]]
    return Identity(device.name, device.hostapi, twins.index(device), len(twins))


def _trusted(name: str, source: str) -> bool:
    """Whether a device of this name may be used for `source` on the strength
    of an index: any microphone, and what says it is a loopback device."""
    return source != SOURCE_SYSTEM or is_loopback_name(name)


def _twins(name: str, devices: Sequence[InputDevice], hostapi: str = "") -> int:
    """How many devices of this name `hostapi` lists — where it lists none or is
    not known, the host API with the most of them."""
    per_hostapi = Counter(device.hostapi for device in devices if device.name == name)
    return per_hostapi[hostapi] or max(per_hostapi.values(), default=0)


# ----------------------------------------------------------------- config


def _place(cfg, source: str) -> tuple:
    if source == SOURCE_SYSTEM:
        return cfg["system_audio"], "device", "device_name"
    return cfg, "input_device", "input_device_name"


def stored(cfg, source: str) -> Pick:
    """The config's pick for `source`. No pick for a hand-edited value that is
    no index: both keys default to null, so config.py passes anything on."""
    section, index_key, name_key = _place(cfg, source)
    index = section[index_key]
    if isinstance(index, bool) or not isinstance(index, int):
        return Pick()
    pick = Pick(index, section[name_key])
    missing = _missing.get(source)
    # Only as long as it is still the config's pick.
    return missing if missing is not None and replace(missing, missing=None) == pick else pick


def store(cfg, source: str, pick: Pick) -> bool:
    """Make `pick` the config's (not saved to disk); whether that changed it."""
    section, index_key, name_key = _place(cfg, source)
    changed = (section[index_key], section[name_key]) != (pick.index, pick.name)
    section[index_key], section[name_key] = pick.index, pick.name
    if pick.missing is not None:
        _missing[source] = pick
    else:
        _missing.pop(source, None)
    return changed


def remember_name(cfg, source: str, devices: Sequence[InputDevice]) -> bool:
    """Give a pick stored by its index alone the name `devices` lists there,
    and save it; whether there was one to give."""
    pick = stored(cfg, source)
    if pick.index is None or pick.name:
        return False
    device = lookup(pick, devices, source)
    if device is None:
        return False
    store(cfg, source, Pick(device.index, device.name))
    cfg.save()  # logs its own failure
    return True


def rescan(cfg) -> Scan | None:
    """Re-scan the audio devices and keep `cfg`'s picks on theirs. None when
    nothing was re-scanned (`device_scan.rescan`); the scan otherwise, for
    whoever shows a pick of its own (:func:`follow`). Qt main thread."""
    scan = device_scan.rescan()
    if scan is None:
        return None
    changed = [
        store(cfg, source, follow(stored(cfg, source), scan, source))
        for source in (SOURCE_MIC, SOURCE_SYSTEM)
        if stored(cfg, source).index is not None
    ]
    if any(changed):
        cfg.save()  # logs its own failure; this session goes by the new values
    return scan


def rescan_if_changed(cfg, refill) -> str | None:
    """Ahead of a microphone test: :func:`rescan` where Windows lists other
    recording devices than the last scan did, as a take does — by the old list
    the test records the neighbour (`winmm`), and passes. `refill` gets the
    scan, for the list on screen that says which microphone to test. The reason
    not to test when an open stream rules the re-scan out."""
    if not device_scan.inputs_changed():
        return None
    scan = rescan(cfg)
    if scan is None:
        return (
            "The audio devices have changed while one is still in use — stop what is "
            "playing or wait a moment, then run the test again."
        )
    refill(scan)
    return None
