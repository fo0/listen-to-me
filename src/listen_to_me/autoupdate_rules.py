"""The rules behind automatic updates (#508, ADR-0014) — pure and Qt-free.

`autoupdate.py` runs the checks, the download and the swap; every decision it
takes is made here, so the self-test can pin each one without a network, a
Windows exe or a running Qt loop:

- **when to check** — :func:`next_check_at`: every ``CHECK_INTERVAL_S`` on the
  wall clock (a laptop that slept through a due check checks on waking instead
  of waiting another full interval), sooner but backing off after a failure;
- **whether the app is idle enough to restart** — :func:`idle_blocker`;
- **which release may be installed without a click** — :func:`auto_candidate`:
  a stable release newer than the running build, with a size and sha256
  digest to verify the download against, and not one an earlier automatic
  attempt already failed to bring in (:func:`blocked_by_attempt`, the loop
  guard);
- **what the next start says about the last attempt** — :func:`restart_notice`.

The attempt record lives in ``auto-update.json`` next to ``config.json`` —
state, not a setting: Settings never shows it, and a factory reset of the
settings must not forget a tag that failed to install.
"""

from __future__ import annotations

import json
import logging
import re
from pathlib import Path

log = logging.getLogger(__name__)

STATE_FILE_NAME = "auto-update.json"
# Background checks: six a day — far below the unauthenticated GitHub API's
# 60 requests an hour, even with a few app restarts in between.
CHECK_INTERVAL_S = 4 * 3600
# First retry after a failed check; doubles per further failure, capped at
# CHECK_INTERVAL_S, so a network that stays down costs one request per
# interval, never a burst.
FAILURE_BACKOFF_S = 15 * 60
# The app must have been idle this long before an update restarts it: a take
# that just ended is often followed by the next one.
IDLE_QUIET_S = 120
DOWNLOAD_RETRY_MAX_S = 24 * 3600  # cap of a failed download's doubling backoff
# A restart marker older than this is not the restart it announced — a later
# start by hand must open the way a start by hand does.
RESTART_MARKER_MAX_AGE_S = 15 * 60

_SHA256 = re.compile(r"^sha256:[0-9a-fA-F]{64}$")


def _version(text) -> tuple[int, ...]:
    from .updater import parse_version

    return parse_version(str(text or ""))


def _backoff(first: float, cap: float, failures: int) -> float:
    """The wait after `failures` failures in a row: `first`, doubled by every
    further one, `cap` at most."""
    return min(cap, first * 2 ** min(failures - 1, 16))


def next_check_at(last_attempt: float, failures: int, now: float) -> float:
    """Wall-clock time of the next background check.

    `last_attempt` is when the previous check started (0: never — due now),
    `failures` how many checks in a row have failed since the last success.
    A clock set back past the last attempt counts from `now` instead, so a
    changed clock can delay a check by one interval at most.
    """
    if last_attempt <= 0:
        return now
    if failures <= 0:
        delay = CHECK_INTERVAL_S
    else:
        delay = _backoff(FAILURE_BACKOFF_S, CHECK_INTERVAL_S, failures)
    due = last_attempt + delay
    return min(due, now + delay)


def idle_blocker(
    state: str,
    *,
    downloading: bool,
    window_open: bool,
    playing: bool,
    quitting: bool,
    idle_for_s: float,
) -> str | None:
    """Why an automatic update may not restart the app right now, or None.

    `state` is ``App.state`` (recording and transcribing — which includes
    typing the text out — are both not "idle"), `downloading` a model or
    manual update download on the icon, `window_open` any window or menu of
    ours the user may be in (Settings, the setup wizard, a message box, the
    tray menu), `playing` a kept recording playing from History, `idle_for_s`
    how long none of that has been true.
    """
    if quitting:
        return "the app is shutting down"
    if state != "idle":
        return f"the app is {state}"
    if downloading:
        return "a download is running"
    if window_open:
        return "a window is open"
    if playing:
        return "a recording is playing"
    if idle_for_s < IDLE_QUIET_S:
        return "the app has not been idle long enough"
    return None


def verifiable(release) -> bool:
    """Whether a download of `release` can be checked before it is swapped in:
    an .exe asset URL, its size and a sha256 digest. A release without them is
    never installed automatically — the manual install stays available."""
    try:
        size = int(getattr(release, "asset_size", 0) or 0)
    except (TypeError, ValueError):
        size = 0
    digest = str(getattr(release, "asset_digest", "") or "")
    # updater._pick_asset falls back to the first asset when a release has no
    # .exe; swapping that in unattended would leave a program file that cannot
    # start, so only an .exe asset is installed without a click.
    name = str(getattr(release, "asset_name", "") or "").lower()
    return (
        bool(getattr(release, "asset_url", None))
        and name.endswith(".exe")
        and size > 0
        and bool(_SHA256.match(digest))
    )


def blocked_by_attempt(tag: str, attempt: dict | None, current: tuple[int, ...]) -> bool:
    """The loop guard: True when an earlier automatic install of `attempt`'s
    tag did not bring the running build up to it, and `tag` is that version or
    an older one. A newer tag may be tried; so may anything once the attempt
    succeeded."""
    tried = str((attempt or {}).get("tag") or "")
    if not tried:
        return False
    tried_version = _version(tried)
    return current < tried_version and _version(tag) <= tried_version


def auto_candidate(releases, current: tuple[int, ...], attempt: dict | None, skipped=()):
    """The release to install without a click, or None.

    The newest stable release strictly newer than `current` — never a
    pre-release (even with pre-releases listed on the Updates page) and never a
    downgrade — and only when it is verifiable, not blocked by the loop guard
    and not in `skipped` (tags whose download failed in this session).
    """
    stable = [r for r in releases or [] if not getattr(r, "prerelease", False)]
    newer = sorted((r for r in stable if r.version > current), key=lambda r: r.version)
    if not newer:
        return None
    release = newer[-1]
    if release.tag in skipped or not verifiable(release):
        return None
    if blocked_by_attempt(release.tag, attempt, current):
        return None
    return release


def failed_downloads(tag: str, attempt: dict | None) -> tuple[int, float]:
    """``(count, at)`` of the passing download failures `attempt` records for
    `tag` (``download_failed``), ``(0, 0.0)`` for none or a broken entry."""
    failed = (attempt or {}).get("download_failed")
    try:
        if isinstance(failed, dict) and failed.get("tag") == tag:
            return max(0, int(failed.get("count") or 0)), float(failed.get("at") or 0)
    except (TypeError, ValueError):
        pass
    return 0, 0.0


def download_retry_at(tag: str, attempt: dict | None, now: float) -> float:
    """When `tag` may be downloaded again — `now` without recorded failures; a
    clock set back delays it by one backoff at most."""
    count, at = failed_downloads(tag, attempt)
    if count <= 0:
        return now
    delay = _backoff(CHECK_INTERVAL_S, DOWNLOAD_RETRY_MAX_S, count)
    return min(at + delay, now + delay)


def restart_notice(
    attempt: dict | None, current: tuple[int, ...], now: float
) -> tuple[str, bool, bool] | None:
    """What a start right after an automatic install says: ``(message, force,
    quiet)`` or None when the last run launched no swap.

    `quiet` (the start was the update's own relaunch, so no window opens) only
    while the marker is fresh. `force` makes a failure visible even with
    notifications off; a success respects that setting.
    """
    if not attempt or not attempt.get("restart_pending"):
        return None
    tag = str(attempt.get("tag") or "")
    try:
        at = float(attempt.get("at") or 0)
    except (TypeError, ValueError):
        at = 0.0
    quiet = 0 <= now - at <= RESTART_MARKER_MAX_AGE_S
    if tag and current >= _version(tag):
        return f"Updated to {tag}.", False, quiet
    return (
        f"The automatic update to {tag or 'a new version'} did not complete — "
        "open Updates to install it.",
        True,
        quiet,
    )


def load_attempt(path: Path) -> dict | None:
    """The attempt record: {} when there is none, None when the file exists
    but cannot be read or parsed. The loop guard is unknown then, so the
    caller installs nothing automatically (announce only) — treating it as
    empty would let a swap that fails every time repeat on every start."""
    try:
        with open(path, encoding="utf-8") as fh:
            data = json.load(fh)
    except FileNotFoundError:
        return {}
    except Exception:
        log.warning("could not read %s — no automatic install", path, exc_info=True)
        return None
    if not isinstance(data, dict):
        log.warning("%s holds no attempt record — no automatic install", path)
        return None
    return data


def save_attempt(path: Path, data: dict) -> bool:
    """Write the attempt record; True when it arrived on disk."""
    from .config import atomic_write_json

    try:
        atomic_write_json(path, data)
    except Exception:
        log.exception("could not write %s", path)
        return False
    return True
