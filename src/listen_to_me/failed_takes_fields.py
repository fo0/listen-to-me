"""The checks `failed_takes.FailedTakes` runs on what it did not write itself:
its directory, a take id, and the fields of a take's json (#363).

The store's directory is hand-editable, and every value from it ends up in a
path or a QLabel — so an id is validated before it becomes a file name, the
directory before anything is read from or written to it, and each field
before it is listed. Split from `failed_takes` to keep that module readable;
Qt-free and stdlib-only like it.
"""

from __future__ import annotations

import math
import os
import re
from pathlib import Path

from . import failed_takes_wav as wav

# fullmatch, never `^…$`: `$` also matches before a trailing newline.
_TAKE_ID = re.compile(r"[0-9a-f]{32}")
_ERROR_CHARS = 500
_CLOCK_SKEW_S = 86400.0


def valid_id(take_id) -> str | None:
    """`take_id` when it is an id this store could have made, else None."""
    return take_id if isinstance(take_id, str) and _TAKE_ID.fullmatch(take_id) else None


def _own_dir(path: Path, *, create: bool) -> bool:
    """Make sure `path` is a directory only this user can reach; False when it
    does not exist and `create` is off.

    Mirrors `theme._own_dir`, which cannot be imported without Qt:
    ``mkdir(exist_ok=True)`` accepts a directory — or a symlink to one —
    another account created first. Checked on every access, not only on
    creation, so a directory swapped for a symlink later is refused as well.
    POSIX only: Windows keeps the restriction in the profile's ACL.
    """
    if create:
        path.mkdir(parents=True, exist_ok=True, mode=0o700)
    elif not path.exists() and not path.is_symlink():
        return False
    if os.name != "posix":
        return True
    if path.is_symlink():  # before stat/chmod, which both follow symlinks
        raise OSError(f"{path} is a symlink — refusing to keep recordings there")
    owner = os.stat(path).st_uid
    if owner != os.getuid():
        raise OSError(f"{path} is owned by uid {owner}, not {os.getuid()}")
    os.chmod(path, 0o700)
    return True


def _clock(value, fallback: float, now: float) -> float:
    """A stored take time as an epoch float. Unusable — or further ahead than
    a clock correction explains — reads as `fallback`: a hand-edited time a
    year ahead would keep the audio a year past its promised retention."""
    try:
        when = float(value)
    except (TypeError, ValueError, OverflowError):
        return fallback
    if not math.isfinite(when) or when <= 0 or when > now + _CLOCK_SKEW_S:
        return fallback
    return when


def _seconds(value) -> float:
    try:
        seconds = float(value)
    except (TypeError, ValueError, OverflowError):
        return 0.0
    return seconds if math.isfinite(seconds) and 0 <= seconds <= wav.MAX_SECONDS else 0.0


def _error_text(value) -> str:
    text = value.strip() if isinstance(value, str) else ("" if value is None else str(value))
    return text if len(text) <= _ERROR_CHARS else text[:_ERROR_CHARS].rstrip() + "…"
