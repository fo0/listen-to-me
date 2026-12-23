"""Automatic updates (#508, ADR-0014): background checks, a silent download and
the swap once the app is idle.

Runs only while ``cfg["auto_update"]`` is on **and** this build can replace its
own exe (``updater.can_self_update()``: the frozen Windows build). Everywhere
else nothing here does anything and the startup check of ``app.py`` behaves as
it always did. The decisions — schedule, idle rule, which release, loop guard —
live in :mod:`autoupdate_rules`; this module only carries them out.

Threading: :meth:`AutoUpdater.tick` and :meth:`AutoUpdater.handle` run on the
Qt main thread (``App._poll`` / ``App._handle``). The check and the download
run on daemon threads and report back through ``App.post("auto_update", …)``,
like every other worker in the app.

The download shows on neither the floating icon nor the tray: that display
belongs to the model downloads (and the manual install), and an automatic
update the user did not start must not take it over or hide one of theirs. It
is logged instead, and a failure is reported like the manual install's errors.
"""

from __future__ import annotations

import logging
import threading
import time

from . import __version__
from . import autoupdate_rules as rules

log = logging.getLogger(__name__)

# How often the main-thread tick looks at the schedule and the idle state.
_TICK_S = 1.0
# The restart notice waits this long after start, so the tray icon is up
# (started from autostart, it can beat the shell's notification area).
_NOTICE_DELAY_S = 5.0
# Event kind posted by the workers; App._handle routes it to handle().
EVENT = "auto_update"


def _discard(path) -> None:
    try:
        path.unlink(missing_ok=True)
    except OSError:
        log.warning("could not remove the automatic update download %s", path)


def checks_enabled(cfg) -> bool:
    """Whether automatic updates run on this build with these settings. Not
    while config.json could not be read: "on" is only the default then, and
    the file may hold the user's "off"."""
    from . import updater

    try:
        wanted = bool(cfg["auto_update"]) and not cfg.load_failed
    except Exception:
        wanted = False
    return wanted and updater.can_self_update()


def tick_auto_update(app) -> None:
    """``App._poll``'s beat; getattr because self-test stubs borrow ``_poll``."""
    updater = getattr(app, "auto_updater", None)
    if updater is not None:
        updater.tick()


class AutoUpdater:
    """The automatic update cycle of one running app. Main thread only, apart
    from the two worker functions."""

    def __init__(self, app):
        self.app = app
        self._next_tick = 0.0
        self._last_attempt = 0.0  # wall clock of the last check started
        self._failures = 0
        self._checking = False
        self._downloading = False
        self._reverifying = False  # the ready file is hashed again before the swap
        self._candidate = None  # Release waiting for the download to start
        self._ready = None  # (Release, Path): verified, waiting for idle
        self._skipped: set[str] = set()  # tags that failed in this session
        # auto-update.json could not be read: the loop guard is unknown, so
        # this session announces updates and installs none.
        self._guard_unreadable = False
        self._notified_tag = ""  # "Update available" said once per tag
        self._idle_since: float | None = None
        self._notice: tuple[str, bool] | None = None
        self._notice_due = 0.0

    @property
    def _state_path(self):
        return self.app.cfg.path.parent / rules.STATE_FILE_NAME

    # ---------------------------------------------------------------- start

    def start(self) -> bool:
        """Read what the previous run left behind; True when this start is the
        relaunch of an automatic update, which opens no window. Called once
        from ``App.run`` before it decides whether to show Settings."""
        from .updater import current_version

        attempt = rules.load_attempt(self._state_path)
        if attempt is None:
            self._guard_unreadable = True
            return False
        notice = rules.restart_notice(attempt, current_version(), time.time())
        if notice is None:
            return False
        message, force, quiet = notice
        attempt["restart_pending"] = False
        rules.save_attempt(self._state_path, attempt)
        log.info("start after an automatic update attempt: %s", message)
        if force:
            # A failed attempt: its notice already names Updates, so the first
            # check must not announce the same tag a second time.
            self._notified_tag = str(attempt.get("tag") or "")
        self._notice = (message, force)
        self._notice_due = time.monotonic() + _NOTICE_DELAY_S
        return quiet

    # ----------------------------------------------------------------- tick

    def tick(self) -> None:
        """Called from every ``App._poll``; does its work once a second."""
        now_mono = time.monotonic()
        if now_mono < self._next_tick:
            return
        self._next_tick = now_mono + _TICK_S
        if self._notice is not None and now_mono >= self._notice_due:
            message, force = self._notice
            self._notice = None
            self.app.notify(message, force=force)
        if not checks_enabled(self.app.cfg):
            self._candidate = None
            if self._ready is not None:
                _discard(self._ready[1])
                self._ready = None
            return
        now = time.time()
        if not self._checking and now >= rules.next_check_at(
            self._last_attempt, self._failures, now
        ):
            self._start_check(now)
        if self._candidate is not None and not self._downloading and self._ready is None:
            if not getattr(self.app, "_progress_active", False):
                self._start_download(self._candidate)
                self._candidate = None
        if self._ready is not None and not self._reverifying:
            blocker = self._idle_blocker(now_mono)
            if blocker is None:
                self._start_reverify()

    def _window_open(self) -> bool:
        app = self.app
        if getattr(app, "_quit_asking", False) or getattr(app, "_resetting", False):
            return True
        window = getattr(app, "_settings_window", None)
        if window is not None:
            try:
                if window.isVisible():
                    return True
            except RuntimeError:
                pass  # the C++ side is gone: no window
        try:
            from PySide6.QtWidgets import QApplication

            # The setup wizard, a message box, the tray or icon menu.
            return (
                QApplication.activeModalWidget() is not None
                or QApplication.activePopupWidget() is not None
            )
        except Exception:
            log.debug("could not ask Qt for open windows", exc_info=True)
            return True  # unknown is not idle

    def _idle_blocker(self, now_mono: float) -> str | None:
        app = self.app
        player = getattr(app, "player", None)
        facts = dict(
            downloading=bool(getattr(app, "_progress_active", False)),
            window_open=self._window_open(),
            playing=bool(getattr(player, "playing", False)),
            quitting=bool(getattr(app, "_quitting", False)),
        )
        base = rules.idle_blocker(app.state, idle_for_s=float("inf"), **facts)
        if base is not None:
            self._idle_since = None
            return base
        if self._idle_since is None:
            self._idle_since = now_mono
        return rules.idle_blocker(app.state, idle_for_s=now_mono - self._idle_since, **facts)

    # ---------------------------------------------------------------- check

    def _start_check(self, now: float) -> None:
        self._checking = True
        self._last_attempt = now
        include = bool(self.app.cfg["include_prereleases"])
        threading.Thread(
            target=self._check_worker, args=(include,), name="update-auto-check", daemon=True
        ).start()

    def _check_worker(self, include_prerelease: bool) -> None:
        from . import netutil

        # Whether this response was TLS-authenticated: read on both sides of
        # the request, because insecure_ssl switched off while it was in flight
        # must not turn an unauthenticated release list (URL and digest) into
        # an automatic install — _on_checked only sees the setting as it is now.
        authenticated = netutil.verify()
        try:
            from . import updater

            releases, complete = updater.fetch_release_history(
                include_prerelease=include_prerelease
            )
        except Exception as exc:
            log.info("automatic update check failed: %s", netutil.describe_error(exc))
            self.app.post(EVENT, ("check_failed",))
            return
        authenticated = authenticated and netutil.verify()
        self.app.post(
            EVENT, ("checked", releases, time.strftime("%H:%M"), complete, authenticated)
        )

    # ------------------------------------------------------------- download

    def _start_download(self, release) -> None:
        from . import updater

        self._downloading = True
        dest = updater.download_path_for(suffix=updater.AUTO_SUFFIX)
        log.info("automatic update: downloading %s to %s", release.tag, dest)
        threading.Thread(
            target=self._download_worker,
            args=(release, dest),
            name="update-auto-download",
            daemon=True,
        ).start()

    def _download_worker(self, release, dest) -> None:
        from . import netutil, updater

        try:
            updater.download_asset(
                release.asset_url, dest, max_bytes=updater.download_cap(release.asset_size)
            )
            updater.verify_download(dest, release.asset_size, release.asset_digest)
        except Exception as exc:
            _discard(dest)  # never leave a broken half-download next to the exe
            # ValueError: a file that failed its size/digest check or a refused
            # URL — trying the same tag again would fail the same way.
            lasting = isinstance(exc, ValueError)
            self.app.post(EVENT, ("download_failed", release, netutil.describe_error(exc), lasting))
            return
        self.app.post(EVENT, ("downloaded", release, dest))

    def _start_reverify(self) -> None:
        """Hash the waiting download again right before the swap.

        The manual install swaps within moments of its check; this file can
        sit next to the exe for hours waiting for idle, so the check is
        repeated at the moment it would count — on a worker, a ~200 MB hash
        must not block the UI."""
        release, path = self._ready
        self._reverifying = True
        threading.Thread(
            target=self._reverify_worker,
            args=(release, path),
            name="update-auto-reverify",
            daemon=True,
        ).start()

    def _reverify_worker(self, release, path) -> None:
        from . import netutil, updater

        try:
            updater.verify_download(path, release.asset_size, release.asset_digest)
        except Exception as exc:
            self.app.post(EVENT, ("reverify_failed", release, path, netutil.describe_error(exc)))
            return
        self.app.post(EVENT, ("reverified", release, path))

    # ------------------------------------------------------- worker events

    def handle(self, payload) -> None:
        """An ``auto_update`` event from one of the workers (main thread)."""
        kind = payload[0] if isinstance(payload, tuple) and payload else ""
        if kind == "check_failed":
            self._checking = False
            self._failures += 1
        elif kind == "checked":
            self._checking = False
            self._failures = 0
            _, releases, checked_at, complete, authenticated = payload
            self._on_checked(releases, checked_at, bool(complete), authenticated is True)
        elif kind == "download_failed":
            self._downloading = False
            _, release, message, lasting = payload
            log.warning("automatic update to %s failed: %s", release.tag, message)
            self._skipped.add(release.tag)
            if lasting:
                self._record(release.tag, restart_pending=False)
            if lasting or self._note_download_failure(release.tag) <= 1:
                self._notify_failed(release.tag, message)
        elif kind == "downloaded":
            self._downloading = False
            _, release, path = payload
            log.info("automatic update: %s downloaded and verified", release.tag)
            self._ready = (release, path)
        elif kind in ("reverified", "reverify_failed"):
            self._reverifying = False
            release, path = payload[1], payload[2]
            if self._ready is None or self._ready[1] != path:
                _discard(path)  # dropped (switched off) while it was hashed
                return
            if kind == "reverify_failed":
                # The file changed on disk since its first check — not the
                # release's fault, so only this session skips the tag.
                self._ready = None
                _discard(path)
                self._skipped.add(release.tag)
                log.warning("automatic update to %s failed: %s", release.tag, payload[3])
                self._notify_failed(release.tag, payload[3])
            elif self._idle_blocker(time.monotonic()) is None:
                self._apply()
            # Otherwise the app stopped being idle while the file was hashed:
            # it stays ready and is checked again before the next try.

    def _on_checked(
        self, releases, checked_at: str, complete: bool, authenticated: bool = False
    ) -> None:
        from . import netutil
        from .updater import current_version

        self.app.record_update_check(releases, checked_at, complete=complete)
        offered = getattr(self.app, "available_update", None)
        attempt = rules.load_attempt(self._state_path)
        if attempt is None:
            self._guard_unreadable = True
        candidate = rules.auto_candidate(releases, current_version(), attempt, self._skipped)
        now = time.time()
        if candidate is not None and now < rules.download_retry_at(candidate.tag, attempt, now):
            log.info("automatic update of %s skipped: download failed recently", candidate.tag)
            candidate = None
        if candidate is not None and self._guard_unreadable:
            log.info(
                "automatic update of %s skipped: %s could not be read",
                candidate.tag, rules.STATE_FILE_NAME,
            )
            candidate = None
        if candidate is not None and not (authenticated and netutil.verify()):
            # ADR-0006 lets the update path run unauthenticated only on a
            # click past the install dialog's warning — never automatically.
            log.info("automatic update of %s skipped: insecure_ssl is on", candidate.tag)
            candidate = None
        if candidate is not None:
            if not self._downloading and self._ready is None:
                self._candidate = candidate
            if offered is None or offered.tag == candidate.tag:
                return  # installing it is the notice
        if offered is not None and offered.tag != self._notified_tag:
            self._notified_tag = offered.tag
            self.app.notify(
                f"Update available: {offered.tag} — open Updates to review and install."
            )

    # ---------------------------------------------------------------- apply

    def _notify_failed(self, tag: str, reason) -> None:
        """Say that the automatic update to `tag` failed and where to install it
        by hand — shown even with notifications off."""
        self.app.notify(
            f"Automatic update to {tag} failed: {reason} — open Updates to install it.",
            force=True,
        )

    def _record(self, tag: str, *, restart_pending: bool) -> bool:
        return rules.save_attempt(
            self._state_path,
            {
                "tag": tag,
                "from_version": __version__,
                "at": time.time(),
                "restart_pending": restart_pending,
            },
        )

    def _note_download_failure(self, tag: str) -> int:
        """Record a passing download failure of `tag` next to the attempt
        record; how many in a row it has had (1 when the record is unknown)."""
        attempt = rules.load_attempt(self._state_path)
        if attempt is None:
            return 1
        count = rules.failed_downloads(tag, attempt)[0] + 1
        attempt["download_failed"] = {"tag": tag, "count": count, "at": time.time()}
        rules.save_attempt(self._state_path, attempt)
        return count

    def _apply(self) -> None:
        """Swap the verified download in and quit; the swapper relaunches us."""
        from . import netutil, updater

        release, path = self._ready
        self._ready = None
        if not checks_enabled(self.app.cfg) or not netutil.verify():
            # Switched off (or insecure_ssl switched on) while it waited.
            log.info("automatic update of %s dropped: no longer enabled", release.tag)
            _discard(path)
            return
        # The loop guard first: without it on disk, a swap that brings the old
        # build back would try the same tag again on every start.
        if not self._record(release.tag, restart_pending=True):
            self._skipped.add(release.tag)
            _discard(path)
            self.app.notify(
                f"Update available: {release.tag} — it could not be installed "
                "automatically; open Updates to install it.",
                force=True,
            )
            return
        try:
            updater.apply_update_windows(path)
        except Exception as exc:
            log.exception("could not apply the automatic update")
            self._skipped.add(release.tag)
            self._record(release.tag, restart_pending=False)
            self._notify_failed(release.tag, exc)
            return
        log.info("automatic update to %s — restarting", release.tag)
        # Directly, not posted: a hotkey press queued in the meantime would
        # come first and start a take for the quit to drop.
        self.app._quit()
