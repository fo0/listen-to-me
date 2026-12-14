"""In-app updater driven by GitHub Releases.

Checks the repo's releases — the recent release history with changelogs, and
which of them are newer than the running build (so the user can pick which to
jump to) — and, on a frozen Windows build, downloads the new executable and
swaps it in on restart.

No Qt here: the settings page drives this from a worker thread and marshals the
results back to the UI.

Every request in this module honours the app-wide ``cfg["insecure_ssl"]``
switch (ADR-0006): with it off — the default — GitHub's certificate is verified
as usual and a failure surfaces as :class:`UpdateTrustError`; with it on, the
update path is unauthenticated like every other connection the app makes. The
host allowlist (:func:`_require_trusted_url`) and the size/digest check
(:func:`verify_download`) apply either way.
"""

from __future__ import annotations

import logging
import os
import re
import subprocess
import sys
import tempfile
import time
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from . import RELEASES_URL, REPO_URL, __version__, netutil

# Re-exported, not redefined: the release list and the download status render
# byte counts with it, and so does the icon's download display (progress.py) —
# one formatting rule, one home. Callers may keep using updater.format_size.
from .progress import format_size  # noqa: F401

log = logging.getLogger(__name__)

_API_URL = "https://api.github.com/repos/{owner_repo}/releases"
_DOWNLOAD_CHUNK = 256 * 1024
# Fallback for a request that names no timeout of its own (see _get).
_DEFAULT_TIMEOUT = 30.0
# Byte cap for a download whose asset size the API did not report (see
# download_cap). The exe is ~200 MB; a transfer several times that is not a
# release of this app, whatever the server says.
_MAX_DOWNLOAD_BYTES = 1024 ** 3
# Releases asked for per check — the API's largest page. One page is read, so
# a full one means older releases may exist that the check did not fetch.
RELEASES_PER_PAGE = 100
# Headroom over the reported asset size before a transfer is cut off — a proxy
# that re-encodes the body must not fail a download the size check would have
# caught anyway (verify_download compares the exact size afterwards).
_DOWNLOAD_SLACK = 0.05


def _owner_repo() -> str:
    """'owner/name' parsed from REPO_URL (e.g. fo0/listen-to-me)."""
    return REPO_URL.rstrip("/").split("github.com/", 1)[-1]


def parse_version(text: str) -> tuple[int, ...]:
    """Turn a tag/version string into a comparable tuple of ints.

    Handles 'v2026.07.19.11', '2026.07.19.11' and the dev '0.0.0.dev0' by just
    picking out the integer groups. Returns (0,) when there are none.
    """
    nums = re.findall(r"\d+", text or "")
    return tuple(int(n) for n in nums) if nums else (0,)


def current_version() -> tuple[int, ...]:
    return parse_version(__version__)


def is_newer(tag: str, current: str | None = None) -> bool:
    """True when `tag` parses to a strictly newer version than `current`
    (defaulting to the running build's ``__version__``)."""
    cur = current_version() if current is None else parse_version(current)
    return parse_version(tag) > cur


def is_frozen() -> bool:
    """True in a PyInstaller build (where sys.executable is our own binary)."""
    return bool(getattr(sys, "frozen", False))


def can_self_update() -> bool:
    """Whether we can replace our own binary. Only the frozen Windows single-file
    build supports the swap; elsewhere the UI offers the release page instead."""
    return is_frozen() and sys.platform == "win32"


@dataclass
class Release:
    tag: str
    name: str
    body: str
    published_at: str
    html_url: str
    prerelease: bool
    asset_url: str | None
    asset_name: str | None
    asset_size: int | None = None
    asset_digest: str | None = None  # e.g. "sha256:<hex>" from the releases API

    @property
    def version(self) -> tuple[int, ...]:
        return parse_version(self.tag)

    @property
    def date(self) -> str:
        return (self.published_at or "")[:10]

    @property
    def title(self) -> str:
        return self.name or self.tag


def _pick_asset(assets: list[dict]) -> dict:
    """Prefer the Windows .exe asset; fall back to the first asset."""
    for asset in assets:
        if (asset.get("name") or "").lower().endswith(".exe"):
            return asset
    return assets[0] if assets else {}


class UpdateTrustError(Exception):
    """A TLS failure stopped a request on the update path.

    With ``cfg["insecure_ssl"]`` off that is a certificate GitHub's chain could
    not be verified against, and the error names the switch as the escape hatch
    for an intercepting corporate proxy (ADR-0006). With the switch on there is
    no certificate check left to fail, so it reports a TLS failure of a
    different kind. Either way it carries a ready-to-show explanation, so the
    UI can say why instead of failing silently.
    """


def _trust_error() -> UpdateTrustError:
    """The message shown when a TLS failure stops the update path.

    Two different messages, because with the insecure-SSL switch on there is no
    certificate check left to fail: telling that user their certificate could
    not be verified would read as "the option I enabled did not apply" and send
    them looking for a switch they already flipped.
    """
    if not netutil.verify():
        return UpdateTrustError(
            "the TLS connection to GitHub failed — certificate verification is"
            " already off, so this is not a rejected certificate."
            " Download the release manually from the release page instead."
        )
    return UpdateTrustError(
        "could not verify GitHub's TLS certificate."
        ' Behind a corporate proxy that intercepts HTTPS, "Ignore SSL certificate'
        ' errors" (Settings → General) covers updates too — but an update replaces'
        " the program file, so only enable it in a network you trust."
        " Download the release manually from the release page instead."
    )


def _get(url: str, **kwargs):
    """``requests.get`` for the update path, following the insecure-SSL switch.

    Every network call in this module goes through here. Certificate
    verification is on by default and off while ``cfg["insecure_ssl"]`` is
    enabled — the switch covers every outbound connection the app makes, this
    one included (ADR-0006). Running it unverified is logged every time: this is
    the path that ends in a replaced program file, and a log line is the only
    trace left once the swap has happened.

    A timeout is guaranteed regardless: ``requests`` has no default one, and
    these calls run on daemon threads (the startup check, the Settings download
    worker) where a server that accepts the connection and then never answers
    would hang the thread for the process lifetime with nothing to report.
    Callers still pass their own — this only makes the absence of one
    impossible.
    """
    import requests

    verify = netutil.verify()
    if not verify:
        # The URL is in the line because this covers both requests: the releases
        # API call and the exe download itself.
        log.warning(
            "update request to %s without TLS certificate verification "
            "(insecure_ssl is on) — the response is encrypted in transit but NOT "
            "authenticated",
            url,
        )
    kwargs.setdefault("timeout", _DEFAULT_TIMEOUT)
    try:
        return requests.get(url, verify=verify, **kwargs)
    except requests.exceptions.SSLError as exc:
        log.warning("update aborted — the TLS connection to GitHub failed")
        raise _trust_error() from exc


def fetch_releases(timeout: float = 10.0, include_prerelease: bool = False) -> list[Release]:
    """The published releases, newest first — the latest ``RELEASES_PER_PAGE``
    of them. Raises on network/HTTP errors, and ``UpdateTrustError`` when the
    certificate could not be verified."""
    return fetch_release_history(timeout, include_prerelease)[0]


def fetch_release_history(
    timeout: float = 10.0, include_prerelease: bool = False
) -> tuple[list[Release], bool]:
    """Like :func:`fetch_releases`, plus whether that is the whole history.

    False when the API filled its page: older releases may exist that this
    one request did not fetch, so "all releases" would overclaim. Counted before
    drafts and pre-releases are dropped — filtering shortens the list without
    making it any more complete.
    """
    url = _API_URL.format(owner_repo=_owner_repo())
    resp = _get(
        url,
        timeout=timeout,
        headers={"Accept": "application/vnd.github+json"},
        params={"per_page": RELEASES_PER_PAGE},
    )
    resp.raise_for_status()
    items = resp.json()
    releases: list[Release] = []
    for item in items:
        if item.get("draft"):
            continue
        if item.get("prerelease") and not include_prerelease:
            continue
        asset = _pick_asset(item.get("assets") or [])
        releases.append(
            Release(
                tag=item.get("tag_name", "") or "",
                name=item.get("name", "") or "",
                body=item.get("body", "") or "",
                published_at=item.get("published_at", "") or "",
                html_url=item.get("html_url", "") or "",
                prerelease=bool(item.get("prerelease")),
                asset_url=asset.get("browser_download_url"),
                asset_name=asset.get("name"),
                asset_size=asset.get("size"),
                asset_digest=asset.get("digest"),
            )
        )
    releases.sort(key=lambda r: r.version, reverse=True)
    return releases, len(items) < RELEASES_PER_PAGE


def newer_releases(releases: list[Release], current: tuple[int, ...] | None = None) -> list[Release]:
    """Releases strictly newer than the running build, newest first."""
    cur = current_version() if current is None else current
    return [r for r in releases if r.version > cur]


# Settings → Updates lists the release history in windows of this many rows:
# the first window after a check, and each "Show more" after it.
RELEASE_HISTORY_STEP = 10


def installed_release_index(
    releases: list[Release], current: tuple[int, ...] | None = None
) -> int | None:
    """Where the running build sits in `releases`, or None when it is not there.

    None for a dev build (``0.0.0.dev0`` is no published release) and for a
    version the fetched list does not carry — a pre-release while pre-releases
    are filtered out, or one past the API's first page. Matched by parsed
    version like every other comparison here, so ``v2026.07.19.11`` and
    ``2026.07.19.11`` are the same release.
    """
    cur = current_version() if current is None else current
    for index, release in enumerate(releases):
        if release.version == cur:
            return index
    return None


def release_history_rows(total: int, newer: int, requested: int = RELEASE_HISTORY_STEP) -> int:
    """How many of `total` releases (newest first) the release history lists.

    `requested` rows — the first window, or on "Show more" the rows listed so
    far plus one more step — but never fewer than every newer release plus the
    row after them, which is the installed build whenever the list carries it:
    no update is ever hidden behind "Show more", and the user always sees where
    they stand. Capped at `total`.
    """
    return max(0, min(total, max(requested, newer + 1)))


def _require_trusted_url(url: str) -> None:
    """Defence in depth: only ever download over HTTPS from GitHub hosts.

    With verification on, the URL comes from the TLS-authenticated API of the
    pinned repo and this just guards against a surprising redirect target being
    handed in. While ``cfg["insecure_ssl"]`` is on it is the last structural
    check left — it cannot authenticate anything, but it keeps the transfer on
    HTTPS and on a GitHub host instead of wherever a response points."""
    from urllib.parse import urlparse

    parsed = urlparse(url or "")
    host = (parsed.hostname or "").lower()
    trusted = host == "github.com" or host.endswith(".github.com") or host.endswith(
        ".githubusercontent.com"
    )
    if parsed.scheme != "https" or not trusted:
        raise ValueError(f"refusing to download from an untrusted URL: {url!r}")


def release_page_url(release: Release) -> str:
    """The release's own page, or the releases list when that URL isn't one we
    trust.

    ``html_url`` is whatever the GitHub API response carried, and the UI hands
    it to ``webbrowser.open`` — which passes anything with a scheme on to the
    OS URL handler, so a non-HTTPS or non-GitHub value there would be a launch
    vector rather than a broken link. Same host check the download path uses.

    The fallback is the releases list, not the project page: whoever got here
    clicked "Open release page" to download something, and the list is one
    click from every release rather than a repository root to navigate out of.
    """
    url = getattr(release, "html_url", "") or ""
    try:
        _require_trusted_url(url)
    except ValueError:
        log.warning("ignoring an untrusted release page URL %r — opening %s", url, RELEASES_URL)
        return RELEASES_URL
    return url


class DownloadCancelled(Exception):
    """Raised by download_asset when the caller's is_cancelled turns True —
    distinct from a real failure so the UI can say "cancelled", not "failed"."""


class DownloadTooLarge(ValueError):
    """Raised by download_asset when the transfer would exceed its byte cap —
    before the first chunk when Content-Length says so, else the moment the
    streamed bytes pass it. The partial file is already gone."""


def download_cap(asset_size: int | None) -> int:
    """The byte cap for downloading an asset the releases API reports as
    `asset_size` bytes: the size plus a little slack, or the hard ceiling when
    the API named no usable size. Callers pass it as ``max_bytes``."""
    try:
        size = int(asset_size or 0)
    except (TypeError, ValueError):
        size = 0
    if size <= 0:
        return _MAX_DOWNLOAD_BYTES
    return int(size * (1 + _DOWNLOAD_SLACK))


def download_asset(
    url: str,
    dest: Path,
    progress_cb: Callable[[int, int], None] | None = None,
    timeout: float = 30.0,
    is_cancelled: Callable[[], bool] | None = None,
    max_bytes: int | None = None,
) -> Path:
    """Stream a release asset to `dest`. progress_cb(done, total) is called as it
    downloads (total is 0 when the server sends no Content-Length).
    ``is_cancelled`` (optional) is polled between chunks; returning True aborts
    with DownloadCancelled — the caller cleans up the partial file. Raises
    ``UpdateTrustError`` when the certificate could not be verified.

    ``max_bytes`` bounds the transfer (``download_cap(release.asset_size)``;
    None means the hard ceiling): the size is known before a byte moves, so a
    body that announces more, or keeps streaming past it, is cut off with
    ``DownloadTooLarge`` (a ValueError) and the partial file is deleted —
    otherwise a misbehaving server or proxy could fill the disk next to the
    running exe."""
    _require_trusted_url(url)

    dest = Path(dest)
    cap = _MAX_DOWNLOAD_BYTES if max_bytes is None else int(max_bytes)
    try:
        with _get(url, stream=True, timeout=timeout) as resp:
            # requests follows redirects — including cross-host and https→http
            # ones — so re-check the URL the transfer actually came from, not
            # just the one we started at.
            _require_trusted_url(resp.url)
            resp.raise_for_status()
            total = int(resp.headers.get("Content-Length") or 0)
            if total > cap:
                raise DownloadTooLarge(
                    f"refusing to download {total} bytes — more than the {cap} byte "
                    "limit for this release"
                )
            done = 0
            with open(dest, "wb") as fh:
                for chunk in resp.iter_content(chunk_size=_DOWNLOAD_CHUNK):
                    if is_cancelled is not None and is_cancelled():
                        raise DownloadCancelled()
                    if not chunk:
                        continue
                    done += len(chunk)
                    if done > cap:
                        raise DownloadTooLarge(
                            f"download exceeded the {cap} byte limit for this release — "
                            f"stopped after {done} bytes"
                        )
                    fh.write(chunk)
                    if progress_cb is not None:
                        progress_cb(done, total)
    except DownloadTooLarge:
        try:
            dest.unlink(missing_ok=True)
        except OSError:
            log.warning("could not remove the oversized download %s", dest)
        raise
    return dest


def verify_download(
    path: Path, expected_size: int | None = None, expected_digest: str | None = None
) -> None:
    """Check a finished download against the release asset's metadata; raises
    ValueError on a mismatch. A truncated or proxy-mangled download would
    otherwise get swapped in and the app dies on its next start. Size always
    comes with the API response; the "sha256:<hex>" digest exists on newer
    assets (absent or unknown formats are skipped, best effort).

    This proves integrity, not authenticity: the expected digest arrives in the
    same API response as the download URL, so both move together if that
    response is forged. Authenticity comes from the certificate check in
    :func:`_get` — and only while ``cfg["insecure_ssl"]`` is off (ADR-0006)."""
    path = Path(path)
    actual_size = path.stat().st_size
    if expected_size and actual_size != expected_size:
        raise ValueError(f"incomplete download: got {actual_size} of {expected_size} bytes")
    algo, _, want = (expected_digest or "").partition(":")
    if algo.strip().lower() == "sha256" and want:
        import hashlib

        digest = hashlib.sha256()
        with open(path, "rb") as fh:
            for chunk in iter(lambda: fh.read(_DOWNLOAD_CHUNK), b""):
                digest.update(chunk)
        if digest.hexdigest().lower() != want.strip().lower():
            raise ValueError("download failed the sha256 integrity check")


def target_exe() -> Path:
    """Path of the currently running executable (the file to replace)."""
    return Path(sys.executable)


# File-name suffixes of the two download kinds: the manual install on the
# Updates page and the automatic one (autoupdate.py) keep apart, so neither can
# overwrite a file the other is still writing or about to swap in.
MANUAL_SUFFIX = ".update.exe"
AUTO_SUFFIX = ".auto-update.exe"


def download_path_for(target: Path | None = None, suffix: str = MANUAL_SUFFIX) -> Path:
    """Where to download the new exe: next to the target (same volume → atomic
    move) with a distinct name."""
    target = target or target_exe()
    return target.with_name(target.stem + suffix)


_STALE_SCRIPT_MAX_AGE = 24 * 3600  # seconds


def cleanup_stale_update(target: Path | None = None, temp_dir: Path | None = None) -> None:
    """Best-effort removal of leftovers from an earlier update attempt.

    A cancelled/crashed download, or a swap whose retrying move never won,
    leaves ``<exe>.update.exe`` (or the automatic install's
    ``<exe>.auto-update.exe``) next to the target; a killed swapper cmd can
    leave its batch in the temp dir. Called once at startup — a successful
    swap has moved the download away by then, so whatever remains is garbage.
    Recent batches are kept: the one that just relaunched us may still be
    executing its final self-delete line.
    """
    for suffix in (MANUAL_SUFFIX, AUTO_SUFFIX):
        try:
            leftover = download_path_for(target, suffix)
            if leftover.exists():
                leftover.unlink()
                log.info("removed stale update download: %s", leftover)
        except OSError:
            log.warning("could not remove stale update download", exc_info=True)
    base = Path(temp_dir) if temp_dir is not None else Path(tempfile.gettempdir())
    cutoff = time.time() - _STALE_SCRIPT_MAX_AGE
    try:
        for bat in base.glob("listen-to-me-update-*.bat"):
            try:
                if bat.stat().st_mtime < cutoff:
                    bat.unlink()
                    log.info("removed stale update script: %s", bat)
            except OSError:
                pass
    except OSError:
        pass


def _swap_script(new_exe: Path, target: Path) -> str:
    """The batch that swaps the exe and relaunches. Retries the move until the
    old exe is unlocked (this process has exited); gives up after ~1 minute.

    - chcp 65001: embedded paths are written as UTF-8 and may be non-ASCII
      (e.g. C:\\Users\\Müller\\...); this makes cmd read them correctly.
    - ping (not timeout) for the sleep: timeout aborts without a console handle.
    - %% escaping: % is legal in Windows paths and cmd expands %…% sequences
      even inside double quotes — an unescaped path would mangle the move.
    """
    new_q = str(new_exe).replace("%", "%%")
    target_q = str(target).replace("%", "%%")
    parent_q = str(target.parent).replace("%", "%%")
    return (
        "@echo off\r\n"
        "chcp 65001 >NUL\r\n"
        "setlocal\r\n"
        "set /a n=0\r\n"
        ":retry\r\n"
        f'move /Y "{new_q}" "{target_q}" >NUL 2>&1\r\n'
        "if not errorlevel 1 goto done\r\n"
        "set /a n+=1\r\n"
        "if %n% GEQ 60 goto done\r\n"
        "ping -n 2 127.0.0.1 >NUL\r\n"
        "goto retry\r\n"
        ":done\r\n"
        # /D: give the new instance the exe's folder as cwd, same as a manual
        # start from Explorer (the batch itself runs wherever the old app was).
        f'start "" /D "{parent_q}" "{target_q}"\r\n'
        'del "%~f0"\r\n'
    )


def _swap_env() -> dict[str, str]:
    """Environment for the swapper chain (cmd -> batch -> relaunched exe).

    Since PyInstaller 6.9 the bootloader treats a spawned copy of the frozen
    exe as a *worker subprocess* and lets it reuse this process's unpacked
    _MEI directory — which the dying bootloader deletes on exit. The relaunched
    updated exe then crashes on startup ('Failed to load Python DLL' / missing
    modules) even though the very same file starts fine by hand.
    PYINSTALLER_RESET_ENVIRONMENT=1 is the documented way to force a fresh
    top-level start; stripping _MEIPASS2/_PYI_* covers bootloader generations
    that key off those inherited variables directly.
    """
    env = {k: v for k, v in os.environ.items() if k != "_MEIPASS2" and not k.startswith("_PYI_")}
    env["PYINSTALLER_RESET_ENVIRONMENT"] = "1"
    return env


def _cmd_exe() -> str:
    """Absolute path of the command interpreter that runs the swap batch.

    A bare ``"cmd"`` is resolved through ``PATH``, and ``PATH`` is not a trust
    boundary: a ``cmd.exe`` dropped into any directory that precedes System32
    would be the process started here — on the one code path whose whole job is
    to replace the running program, which makes a search-path hijack the same
    kind of code execution the forced certificate check exists to prevent.
    ``%COMSPEC%`` is where Windows itself keeps the interpreter;
    ``%SystemRoot%\\System32\\cmd.exe`` covers an empty or relative COMSPEC, and
    the bare name stays as the last resort so a stripped environment can still
    update rather than not at all.
    """
    comspec = os.environ.get("COMSPEC") or ""
    if os.path.isabs(comspec):
        return comspec
    system_root = os.environ.get("SystemRoot") or ""
    if os.path.isabs(system_root):
        return str(Path(system_root) / "System32" / "cmd.exe")
    log.warning("neither COMSPEC nor SystemRoot is usable — falling back to PATH for cmd.exe")
    return "cmd"


def apply_update_windows(new_exe: Path, target: Path | None = None) -> None:
    """Swap the running exe with `new_exe` and relaunch it (Windows only). The
    caller MUST quit the app right after, so the detached batch's retrying move
    can succeed once the old exe is unlocked."""
    target = target or target_exe()
    new_exe = Path(new_exe)
    pid = os.getpid()
    bat = Path(tempfile.gettempdir()) / f"listen-to-me-update-{pid}.bat"
    # write_bytes: text mode would translate the \r\n literals to \r\r\n on Windows.
    bat.write_bytes(_swap_script(new_exe, target).encode("utf-8"))
    # CREATE_NO_WINDOW: hidden console (no flashing window, console tools work);
    # the child still outlives this process.
    subprocess.Popen(
        [_cmd_exe(), "/c", str(bat)], creationflags=0x08000000, close_fds=True, env=_swap_env()
    )
    log.info("update swap scheduled: %s -> %s", new_exe, target)
