"""The audio of every finished take, kept on disk for a while (#363, #506).

A take that raised in `App._process` before the model handed back any text — a
model that would not load, a missing CUDA library, a crashed backend — used to
cost the recording. Most of those failures are fixed in Settings within
minutes, but the words were said once, and asking for them again is the one
thing a dictation tool must not do. So the audio is kept here, and Settings →
History lists it with a Retry button (wording: `failed_takes_text`).

Since #506 that holds for every take, not only for the ones that raised — the
names (`failed_takes`, `FailedTakes`, `app.failed_takes`) are older than that.
The recording is written *before* the transcription starts, with the status
"pending", and settled once the take's fate is known: "ok" (a transcript
exists), "empty" (no speech recognized, or dropped as filler) or "failed" (the
transcription raised). A take that is still "pending" at the next start was
cut short by a quit or a crash, and `fail_pending` says so. Any kept recording
can be transcribed again, whatever its status.

Apart from history.json on purpose — and not in the config folder at all, see
`config.failed_takes_dir` for why: every reader of `TranscriptHistory.entries()`
(tray and floating-icon menus, Home's recent rows, `latest()`, Export, Copy
all, add()'s duplicate check) assumes an entry has text, and an older build
drops text-less entries and would then rewrite the file without them.

This is audio of what the user said, so it is bounded on every side: only
while the history is on (the caller checks — history off promises nothing is
stored); the "recording_retention_days" setting (1–7 days, `set_retention_days`),
purged at startup, hourly while the app runs, on every write and every listing;
at most `max_takes` and `max_bytes` of audio (an hour-long take is 115 MB), the
oldest takes that have their transcript going first; a directory only this user can reach, files
0600. A file that cannot be *read* right now is skipped, never deleted — only
corruption drops a take.

One take is ``<id>.wav`` (16 kHz mono 16-bit PCM, `failed_takes_wav`) plus
``<id>.json`` (its metadata: time, source, seconds, error, status), id a uuid4
hex. The json is written last, so it commits the take. The directory is hand-editable: only names matching `_TAKE_FILE` count, an id
comes from a file name (never a json value) and is re-validated before a path
is built from it, and every json field is normalized before it reaches a
QLabel. Qt-free and numpy-optional, so the self-test runs it on the CI runner,
which has no numpy.
"""

from __future__ import annotations

import json
import logging
import os
import re
import threading
import time
import uuid
from pathlib import Path

from . import failed_takes_wav as wav
from .audio import SAMPLE_RATE
from .choices import SOURCE_MIC, TAKE_SOURCES, known_source
from .config import atomic_write_json, sweep_stale_tmp
from .failed_takes_fields import _clock, _error_text, _own_dir, _seconds, valid_id
from .failed_takes_text import (
    DEFAULT_RETENTION_DAYS,
    STATUS_FAILED,
    STATUS_OK,
    STATUS_PENDING,
    STATUSES,
    clamp_retention_days,
    known_status,
)

log = logging.getLogger(__name__)

MAX_TAKES = 500  # every take is kept now (#506), not only the failed ones
MAX_BYTES = 1 << 30  # a week of fifteen-minute meetings

# fullmatch, never `^…$`: `$` also matches before a trailing newline.
_TAKE_FILE = re.compile(r"([0-9a-f]{32})\.(wav|json)")
_JSON_MAX_BYTES = 64 * 1024  # a take's metadata is ~200 bytes
_ORPHAN_AGE_S = 3600.0  # the gate config.sweep_stale_tmp uses


class FailedTakes:
    """The store. Thread-safe: the recording worker keeps a take and settles
    it (and a retry updates or removes one) while the Settings window lists
    them."""

    def __init__(
        self,
        directory: Path,
        retention_days: float = DEFAULT_RETENTION_DAYS,
        max_takes: int = MAX_TAKES,
        max_bytes: int = MAX_BYTES,
    ):
        self.directory = Path(directory)
        self.retention_s = max(1.0, float(retention_days) * 86400.0)
        self.max_takes = max(1, int(max_takes))
        self.max_bytes = max(1, int(max_bytes))
        self._lock = threading.Lock()
        # The take a retry is transcribing right now (see `pin`), or None.
        self._pinned: str | None = None
        # What each take's json held, and its file's time and size then. Every
        # take asks for the list several times, on the main thread as well, and
        # opening hundreds of files for each made the app hang (#543).
        self._known: dict[str, tuple[tuple[int, int], object]] = {}

    def pin(self, take_id) -> dict | None:
        """Look the take up and keep it from the purge and the caps until
        `unpin` (`App._retry_take`); its entry, or None when it is not kept.
        A take retried at the end of its retention would otherwise expire mid-retry
        (every History listing purges, and so does the hourly purge) and its
        finished transcript be discarded as deleted. Delete… and Clear still
        remove it — the user's word, not the purge's. One step under the lock,
        so no purge runs between lookup and pin."""
        if valid_id(take_id) is None:
            return None
        with self._lock:
            takes, _expired = self._current(time.time())
            entry = next((take for take in takes if take["id"] == take_id), None)
            if entry is not None:
                self._pinned = take_id
        return None if entry is None else self._listed(entry)

    def unpin(self) -> None:
        """The retry is over: the purge may take the take once it expired."""
        with self._lock:
            self._pinned = None

    def set_retention_days(self, days) -> int:
        """Keep takes for `days` from now on (the setting, held to its 1–7
        range); the days in effect. Takes past the new limit go with the next
        purge or listing; `entries()` reports the new "expires" at once."""
        days = clamp_retention_days(days)
        with self._lock:
            self.retention_s = days * 86400.0
        return days

    def keep(
        self,
        audio,
        source,
        error="",
        timestamp: float | None = None,
        status: str = STATUS_FAILED,
    ) -> dict | None:
        """Store a take's recording; its listed entry, or None (logged) when
        it could not be written — the caller's notification then says so.
        `status` is "pending" for a take about to be transcribed
        (`set_status` settles it); the default keeps a failed one."""
        take_id = uuid.uuid4().hex
        now = time.time()
        tmp: Path | None = None
        try:
            pcm = wav.pcm16(audio)
            if not pcm:
                raise ValueError("the recording holds no audio")
            entry = {
                "id": take_id,
                "time": _clock(timestamp, now, now),
                "source": known_source(source, TAKE_SOURCES) or SOURCE_MIC,
                "seconds": round(len(pcm) / 2 / SAMPLE_RATE, 2),
                "error": _error_text(error),
                "status": known_status(status),
            }
            _own_dir(self.directory, create=True)
            # Written outside the lock — a long take is tens of megabytes, and
            # the History page lists under that lock on the main thread. The
            # temp name never matches _TAKE_FILE.
            tmp = wav.write_temp(self.directory, f"{take_id}.", pcm)
            with self._lock:
                takes, _expired = self._current(now)
                # Room for this one: the oldest takes that have a transcript
                # first — their words are safe in the history — then the
                # oldest of the others, whose audio is the only copy. The new
                # take itself is always kept, however large: it is the one
                # just recorded — and so is a pinned one, which a retry is
                # reading right now.
                sizes = {take["id"]: self._size(take["id"]) for take in takes}
                total, count = len(pcm) + sum(sizes.values()), len(takes)
                for old in sorted(
                    takes, key=lambda take: (take["status"] != STATUS_OK, take["time"])
                ):
                    if count < self.max_takes and total <= self.max_bytes:
                        break
                    if old["id"] == self._pinned:
                        continue
                    total -= sizes[old["id"]]
                    count -= 1
                    self._delete(old["id"])
                os.replace(tmp, self._path(take_id, "wav"))
                tmp = None
                try:
                    self._write(take_id, entry)
                except Exception:
                    self._delete(take_id)  # a wav nothing commits is no take
                    raise
        except Exception:
            log.exception("could not keep the recording of a take")
            if tmp is not None:
                try:
                    tmp.unlink()
                except OSError:
                    pass
            return None
        log.info(
            "kept the %.1f s recording of a take (%s) as %s",
            entry["seconds"], entry["status"], take_id,
        )
        return self._listed(entry)

    def entries(self) -> list[dict]:
        """Every kept take, newest first, each with its "expires" epoch;
        expired ones are purged on the way. Raises OSError for a directory
        `_own_dir` refuses — the History page logs that and lists none."""
        with self._lock:
            takes, _expired = self._current(time.time())
        return [self._listed(take) for take in sorted(takes, key=lambda t: t["time"], reverse=True)]

    def count(self) -> int:
        return len(self.entries())

    def exists(self, take_id) -> bool:
        """Whether the take is still kept — asked by a retry right before it
        stores the transcript, since Delete… or "Clear history…" may have run
        while the audio was being transcribed. True when that cannot be told
        (a file there but not readable right now): a transcript of a recording
        that does exist must not be thrown away over a lock."""
        take_id = valid_id(take_id)
        if take_id is None:
            return False
        try:
            return self._path(take_id, "json").exists() and self._path(take_id, "wav").exists()
        except OSError:
            return True

    def load_audio(self, take_id):
        """The take's audio as float32 samples at `SAMPLE_RATE`. ValueError
        for an id this store could not have made — it never becomes a path."""
        take_id = valid_id(take_id)
        if take_id is None:
            raise ValueError("not the id of a kept recording")
        path = self._path(take_id, "wav")
        # No lock: the file is only ever replaced or unlinked, never rewritten
        # in place, and an hour of audio is a long read to hold listings up for.
        if not _own_dir(self.directory, create=False):
            raise FileNotFoundError(f"{path} does not exist")
        return wav.read(path)

    def wav_path(self, take_id) -> Path | None:
        """The take's wav file, for playing it back — or None when the id is
        not one this store makes, the take is not kept (any more) or the
        directory is one `_own_dir` refuses. The file can still be purged or
        deleted while it is played: a player has to cope with that."""
        take_id = valid_id(take_id)
        if take_id is None:
            return None
        try:
            if not _own_dir(self.directory, create=False):
                return None
            path = self._path(take_id, "wav")
            if path.is_symlink() or not path.is_file():
                return None
            return path if self._path(take_id, "json").is_file() else None
        except OSError:
            log.warning("could not look up the kept recording %s", take_id, exc_info=True)
            return None

    def set_status(self, take_id, status, error=None) -> bool:
        """Settle a take: `status` is one of `failed_takes_text.STATUSES`,
        `error` its one-line reason (None leaves the stored one). False —
        logged where it is a failure — when the status is unknown, the take is
        gone or it could not be written."""
        if status not in STATUSES:
            log.warning("refusing the status %.40r for a kept recording", status)
            return False
        return self._rewrite(take_id, status, error)

    def update_error(self, take_id, error) -> bool:
        """Replace a take's error after a retry that failed as well; its
        status stays. False — logged where it is a failure — when the take is
        gone or unwritable."""
        return self._rewrite(take_id, None, error)

    def fail_pending(self, before: float, error) -> int:
        """Mark every take still "pending" that was recorded before `before`
        as failed, with `error`; how many. At startup, with the app's start
        time: such a take was being transcribed when the app quit or crashed,
        and nothing will ever settle it. A take recorded since is this run's
        own and left alone."""
        marked = 0
        with self._lock:
            takes, _expired = self._current(time.time())
            for take in takes:
                if take["status"] != STATUS_PENDING or take["time"] >= before:
                    continue
                take["status"], take["error"] = STATUS_FAILED, _error_text(error)
                try:
                    self._write(take["id"], take)
                    marked += 1
                except Exception:
                    log.exception("could not update the kept recording %s", take["id"])
        return marked

    def _rewrite(self, take_id, status, error) -> bool:
        take_id = valid_id(take_id)
        if take_id is None:
            return False
        with self._lock:
            try:
                if not _own_dir(self.directory, create=False):
                    return False
                if not self._path(take_id, "wav").exists():
                    return False
                entry = self._read(take_id, time.time())
                if entry is None:
                    return False
                if status is not None:
                    entry["status"] = status
                if error is not None:
                    entry["error"] = _error_text(error)
                self._write(take_id, entry)
            except Exception:
                log.exception("could not update the kept recording %s", take_id)
                return False
        return True

    def remove(self, take_id) -> bool:
        """Delete one take; False when it was not there or the id is not one
        this store makes. Raises OSError when a file of it could not be
        deleted — the user asked for the audio to be gone, and it is not."""
        if valid_id(take_id) is None:
            log.warning("refusing to delete a kept recording by the id %.80r", take_id)
            return False
        with self._lock:
            if not _own_dir(self.directory, create=False):
                return False
            return self._delete(take_id, strict=True)

    def clear(self) -> int:
        """Delete every take; how many files went. Raises OSError, after
        trying every file, when one could not be deleted."""
        removed, problem = 0, None
        with self._lock:
            if not _own_dir(self.directory, create=False):
                return 0
            for path in self.directory.iterdir():
                # A directory under a take's name is no take file (see
                # _current) — unlinking it would fail and report audio kept.
                if not _TAKE_FILE.fullmatch(path.name) or path.is_dir():
                    continue
                try:
                    path.unlink()
                    removed += 1
                except FileNotFoundError:
                    pass
                except OSError as exc:
                    log.warning("could not delete %s", path, exc_info=True)
                    problem = problem or exc
        if problem is not None:
            raise problem
        return removed

    def purge_expired(self, now: float | None = None) -> int:
        """Drop expired and unreadable takes, orphaned wavs and stale temp
        files; how many takes went."""
        with self._lock:
            _takes, removed = self._current(time.time() if now is None else float(now))
        return removed

    # -------------------------------------------- internal (lock held by caller)

    def _path(self, take_id: str, suffix: str) -> Path:
        return self.directory / f"{take_id}.{suffix}"

    def _size(self, take_id: str) -> int:
        try:
            return self._path(take_id, "wav").stat().st_size
        except OSError:
            return 0

    def _listed(self, entry: dict) -> dict:
        return dict(entry, expires=entry["time"] + self.retention_s)

    def _current(self, now: float) -> tuple[list[dict], int]:
        """The live takes, after removing the expired and broken ones."""
        if not _own_dir(self.directory, create=False):
            return [], 0
        # scandir, not iterdir: on Windows its entries come with type, time and
        # size, so a take that is known costs no access to its files.
        names: dict[str, dict[str, os.DirEntry]] = {"wav": {}, "json": {}}
        with os.scandir(self.directory) as files:
            for file in files:
                match = _TAKE_FILE.fullmatch(file.name)
                # Anything else is not ours, and left alone — a directory under a
                # take's name included: it is no take file, and counting it would
                # keep its wav unpurgeable (skipped as unreadable on every round).
                # Never through a link: asking one that leads to itself raises.
                if match is not None and not file.is_dir(follow_symlinks=False):
                    names[match.group(2)][match.group(1)] = file
        self._known = {take: known for take, known in self._known.items() if take in names["json"]}
        takes, removed = [], 0
        for take_id, file in names["json"].items():
            pinned = take_id == self._pinned
            try:
                entry = self._read(take_id, now, file) if take_id in names["wav"] else None
            except OSError:
                # Not corruption: a virus scanner, an indexer or a backup
                # holding the file (typically at logon, when the startup
                # purge runs). Skipped this round — deleting it would destroy
                # the only copy over a lock that is gone a second later. But
                # one that is never readable (an ACL that denies it) still
                # ages out, by its files' own time, or it would be kept past
                # its retention, unlisted, for good.
                if not pinned and self._aged_out(take_id, now):
                    log.warning("dropping the kept recording %s — unreadable, expired", take_id)
                    removed += int(self._delete(take_id))
                else:
                    log.warning("skipping the kept recording %s for now", take_id, exc_info=True)
                continue
            if entry is not None and (pinned or entry["time"] + self.retention_s > now):
                takes.append(entry)
                continue
            if entry is None:
                log.warning("dropping the kept recording %s — incomplete or unreadable", take_id)
            removed += int(self._delete(take_id))
        for take_id in names["wav"].keys() - names["json"].keys():
            # Age-gated like a temp file: another instance may be mid-write.
            wav = self._path(take_id, "wav")
            try:
                if wav.stat().st_mtime < now - _ORPHAN_AGE_S:
                    wav.unlink()
            except OSError:
                log.debug("could not remove the orphaned %s", wav, exc_info=True)
        sweep_stale_tmp(self.directory)
        return takes, removed

    def _aged_out(self, take_id: str, now: float) -> bool:
        """Whether a take whose metadata cannot be read is past its retention
        by the time of its wav (written with the take), else of its json.
        False when neither can be told — nothing is deleted on a guess."""
        for suffix in ("wav", "json"):
            try:
                return self._path(take_id, suffix).stat().st_mtime + self.retention_s <= now
            except OSError:
                continue
        return False

    def _read(self, take_id: str, now: float, file: os.DirEntry | None = None) -> dict | None:
        """One take's metadata, normalized; None when it is corrupt. An
        OSError is passed on: a file that cannot be opened right now is not
        a broken one (see `_current`). `file` is the json as a listing of the
        directory has it; it is opened only when it changed since the last time."""
        file = file or self._path(take_id, "json")
        if file.is_symlink():
            return None
        stat = file.stat()
        if stat.st_size > _JSON_MAX_BYTES:
            return None
        stamp = (stat.st_mtime_ns, stat.st_size)
        known = self._known.get(take_id)
        if known is None or known[0] != stamp:
            known = self._known[take_id] = (stamp, self._load(file))
        data = known[1]
        mtime = min(stat.st_mtime, now)
        if not isinstance(data, dict):
            return None
        return {
            "id": take_id,  # the file name's, never the json's own "id"
            "time": _clock(data.get("time"), mtime, now),
            "source": known_source(data.get("source"), TAKE_SOURCES) or SOURCE_MIC,
            "seconds": _seconds(data.get("seconds")),
            "error": _error_text(data.get("error")),
            "status": known_status(data.get("status")),
        }

    @staticmethod
    def _load(file) -> object:
        """What a take's json holds, None when it is no JSON."""
        with open(file, encoding="utf-8") as fh:
            try:
                return json.load(fh)
            # ValueError covers UnicodeDecodeError and JSONDecodeError; a
            # hand-made "[[[[…" overflows the decoder's recursion instead.
            except (ValueError, RecursionError):
                return None

    def _write(self, take_id: str, entry: dict) -> None:
        """Write a take's metadata."""
        # Two writes in a row can leave the same time and size.
        self._known.pop(take_id, None)
        atomic_write_json(self._path(take_id, "json"), entry)

    def _delete(self, take_id: str, *, strict: bool = False) -> bool:
        """Remove a take's files, json first — it is what commits the take."""
        removed, problem = False, None
        for suffix in ("json", "wav"):
            path = self._path(take_id, suffix)
            try:
                path.unlink()
                removed = True
            except FileNotFoundError:
                pass
            except OSError as exc:
                log.warning("could not delete %s", path, exc_info=True)
                problem = problem or exc
        if problem is not None and strict:
            raise problem
        return removed


def start_purge(
    store: FailedTakes, interrupted_before: float | None = None, interrupted_error: str = ""
) -> None:
    """Purge expired takes once, off the startup path. Never raises: a store
    that cannot be cleaned up must not cost the app its start.

    With `interrupted_before` (the app's start time, at startup only) the
    takes a quit or a crash left "pending" are marked failed first
    (`FailedTakes.fail_pending`)."""

    def purge() -> None:
        try:
            if interrupted_before is not None:
                marked = store.fail_pending(interrupted_before, interrupted_error)
                if marked:
                    log.info("marked %d interrupted recording(s) as failed", marked)
            removed = store.purge_expired()
        except Exception:
            log.exception("could not purge the expired recordings in %s", store.directory)
            return
        if removed:
            log.info("purged %d expired or unreadable recording(s)", removed)

    try:
        threading.Thread(target=purge, name="failed-takes-purge", daemon=True).start()
    except Exception:
        log.exception("could not start the purge of expired recordings")
