"""The check that a directory is this user's alone, for the theme's files and the
kept recordings. Qt-free and stdlib-only."""

from __future__ import annotations

import os
from pathlib import Path


def keep_private(path: Path, refusal: str) -> None:
    """Close the existing directory `path` to everybody else. An `OSError` that
    ends in `refusal` when it is not this user's: ``mkdir(exist_ok=True)``
    accepts a directory — or a symlink to one — another account created first.

    POSIX only: Windows carries the restriction in the profile's ACL, which
    ``os.chmod`` cannot express."""
    if os.name != "posix":
        return
    if path.is_symlink():  # before stat/chmod, which both follow symlinks
        raise OSError(f"{path} is a symlink — {refusal}")
    owner = os.stat(path).st_uid
    if owner != os.getuid():
        raise OSError(f"{path} is owned by uid {owner}, not {os.getuid()}")
    os.chmod(path, 0o700)
