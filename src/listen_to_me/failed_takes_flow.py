"""What the processing worker does with a take's kept recording and with its
retry (#363, #506).

`App._process` hands over here at every point a take's fate is decided. A
fresh take's audio is kept while the transcription runs (`KeptTake`,
status "pending") and settled at each way out: "ok" once a transcript exists,
"empty" for no speech or a filler drop (`no_speech`) or a transcript the
replacement rules deleted (`emptied_by_rules`), "failed" when the
transcription raised (`report_failure`, which says where to retry it).
`transcribe` runs the model, and once more by itself after a failure
("transcription_auto_retry"). A retried take's transcript goes into the
history at the take's own time, replacing the one it had, never to the cursor
(`finish_retry`) — or onto the clipboard while the history is off — and
either way the take stays, as "ok", until it expires. A retry
that finds no speech, produces a recognition error, is deleted by the rules or
raises again keeps its row with the new error (`no_speech`,
`implausible_retry`, `emptied_by_rules`, `retry_failed`) —
or, for a take that already has a transcript, leaves row and transcript as
they are — unless Delete… or "Clear history…" removed it meanwhile, which
discards the retry's transcript and says so. `purge_when_due` keeps the
retention promise while the app runs.

Functions taking the app rather than App methods, for the reason
`app._take_source` is one: `App._process` and `App._retry_take` are borrowed
unbound by the headless self-test onto stubs that define a handful of
attributes — and no stub written before this feature has a `failed_takes` at
all. Qt-free; everything that reaches the user goes through `app.notify`.
"""

from __future__ import annotations

import logging
import time

from . import netutil
from .audio import SAMPLE_RATE
from .cloud_client import UNREACHABLE, CloudError
from .disk_writer import Write, Writer
from .failed_takes import start_purge
from .failed_takes_text import (
    AUTO_RETRY_NOTE,
    EMPTY_NO_SPEECH,
    EMPTY_REPLACED,
    EXPIRED_NOTE,
    KEPT_NOTE,
    NOT_KEPT_NOTE,
    REPLACED_NOTE,
    RETRY_DELETED,
    RETRY_DONE,
    RETRY_NO_SPEECH,
    RETRY_NO_SPEECH_ERROR,
    RETRY_REPLACED,
    STATUS_EMPTY,
    STATUS_FAILED,
    STATUS_OK,
    STATUS_PENDING,
    STAYS_NOTE,
    TRANSCRIPT_STAYS_NOTE,
    UNWRITTEN_KEPT_NOTE,
    UNWRITTEN_NOTE,
    with_note,
)
from .history import same_time, start_prune
from .transcriber import cpu_notice_words, is_cuda_library_error

log = logging.getLogger(__name__)

PURGE_INTERVAL_S = 3600.0  # how often a running app purges expired takes
MIN_TAKE_SECONDS = 0.3  # shorter takes are never transcribed, and never kept

# What a take writes, and how long it waits for that at the most (#558) — a
# drive that is not stalled is through long before — and how long a quit does.
writer = Writer()
WRITE_PATIENCE_S = 0.25
QUIT_PATIENCE_S = 5.0

# A GPU/CUDA library failure the CPU fallback could not recover from: an
# actionable message, not the raw DLL name. Shared by a take and its retry.
# `{field}` is the device field of the engine that failed (`_failure_message`).
_CUDA_MESSAGE = (
    "GPU transcription needs the NVIDIA CUDA 12 libraries. "
    "Set {field} = CPU in Settings → Engine, or see the tray "
    "menu → Help / Troubleshooting."
)


def _failure_message(exc: BaseException, engine: TakeEngine, what: str) -> str:
    """What to say about a take that raised on `engine`. The VRAM fallback
    engine has a device field of its own (`cpu_notice_words`). getattr: stubs."""
    if not is_cuda_library_error(exc):
        return f"{what}: {_error_of(exc)}"
    cfg = getattr(engine.transcriber, "cfg", None)
    return _CUDA_MESSAGE.format(field=cpu_notice_words(cfg)[1])


def _error_of(exc: BaseException) -> str:
    """An exception as the line a failed row shows — never empty, and without
    the credentials of a model mirror whose URL it quotes (#534)."""
    return netutil.redact(str(exc)) or type(exc).__name__


def _setting(app, key: str, default):
    """A setting, or `default` on a stub whose cfg predates it."""
    try:
        return app.cfg[key]
    except (KeyError, TypeError):
        return default


class KeptTake:
    """A fresh take's recording in the store, from "pending" to settled (#506).

    Built as soon as the worker has the audio, which goes to disk while the
    transcription already runs (#558): once it is there, a crash, a quit or a
    hang costs the transcript, never the words. Only with the history on — off
    promises that nothing is stored, and audio least of all — and never for a
    take too short to be transcribed. A recording that could not be kept is
    logged and costs nothing else: `entry` is None then, as it is until the
    recording is written, and `wanted` still True, which is how a failure's
    notification knows to say so.
    """

    def __init__(self, app, audio, source: str):
        self.app = app
        self.entry: dict | None = None
        self.settled = False
        self.wanted = False
        self.transcript_lost = False  # its history write failed (`_failed_late`)
        self._time: float | None = None
        self._kept: Write | None = None
        try:
            store = getattr(app, "failed_takes", None)
            self.wanted = bool(
                store is not None
                and audio is not None
                and len(audio) / SAMPLE_RATE >= MIN_TAKE_SECONDS
                and app.cfg["history_enabled"]
            )
            if self.wanted:
                self._time = time.time()
                self._kept = writer.submit(lambda: self._keep(store, audio, source))
        except Exception:  # keep() logs and answers None; this is the last net
            log.exception("could not keep the recording of a take")

    def _keep(self, store, audio, source: str) -> None:
        self.entry = store.keep(audio, source, "", self._time, STATUS_PENDING)
        if self.entry is not None:
            # Its "Transcribing…" row: an open History page is otherwise not
            # told before the transcription is over (#534).
            self.app.post("take_kept")

    def on_disk(self) -> bool:
        """Whether the recording is written, after `WRITE_PATIENCE_S` at the latest."""
        return (
            self._kept is not None
            and self._kept.wait(WRITE_PATIENCE_S)
            and self.entry is not None
        )

    @property
    def time(self) -> float | None:
        """The take's time — what its history entry is stored under, so the
        History page can join a transcript to its recording. None when no
        recording is kept (the history then stamps the entry itself)."""
        if self._kept is not None and self._kept.wait(0) and self.entry is None:
            return None
        return self._time

    def settle(self, status: str, error: str = "") -> Write | None:
        """Write the take's final status, behind its recording; the result is
        whether the store has it. Once per take — the first verdict stands, a
        later failure does not unsettle a take whose transcript is in the
        history. None when there is nothing to settle."""
        if self._kept is None or self.settled:
            return None
        self.settled = True
        return writer.submit(lambda: self._settle(status, error))

    def _settle(self, status: str, error: str) -> bool:
        if self.entry is None:
            return False
        return bool(self.app.failed_takes.set_status(self.entry["id"], status, error))

    def finish(self) -> None:
        """Post the "done" of this take behind everything it writes: the app
        then reads the history and the kept recordings on the main thread,
        which would hang on a store that is still writing. On a stalled drive
        the text is long inserted when it comes; the caller goes on."""
        writer.submit(lambda: self.app.post("done")).wait(WRITE_PATIENCE_S)


def still_writing() -> bool:
    """Whether the drive keeps a take's writes waiting for longer than a moment."""
    return not writer.idle(WRITE_PATIENCE_S)


def add_to_history(app, text: str, take: KeptTake) -> None:
    """Store a fresh take's transcript — at the take's own time when its
    recording is kept: that exact value, on both, is what joins a History row
    to its recording. Without one the history stamps the entry itself, called
    as it always was (the self-test's stub histories take the text alone).
    Raises what `TranscriptHistory.add` raises; the caller logs it."""
    when = take.time
    if when is None:
        app.history.add(text)
    else:
        app.history.add(text, timestamp=when)


def store_transcript(app, text: str, take: KeptTake) -> bool:
    """`add_to_history` without waiting for a stalled drive; whether the
    transcript is stored. One still being written after `WRITE_PATIENCE_S`
    counts as stored, and the user is told should it fail after all."""

    def store() -> bool:
        try:
            add_to_history(app, text, take)
        except Exception:
            log.exception("could not add transcript to history")
            return False
        return True

    write = writer.submit(store)
    if write.wait(WRITE_PATIENCE_S):
        return bool(write.result)
    log.warning("the history is slow to write — going on without waiting for it")
    writer.submit(lambda: write.result or _failed_late(app, take))
    return True


def _failed_late(app, take: KeptTake) -> None:
    """The history write `store_transcript` did not wait for has failed."""
    take.transcript_lost = True
    if getattr(app, "newest_take", None) is take:
        app.last_transcript_unstored = True
    app.notify(f"The transcript {unwritten_note(app, take)}", force=True)


def unwritten_note(app, take: KeptTake | None) -> str:
    """What is left of a transcript the history could not be written with:
    its recording, unless that could not be kept either — or was deleted
    meanwhile (Delete…, "Clear history…")."""
    if take is None or not take.on_disk() or not app.failed_takes.exists(take.entry["id"]):
        return UNWRITTEN_NOTE
    return UNWRITTEN_KEPT_NOTE


def note_stored(app, take: KeptTake, stored: bool) -> None:
    """Remember whether the newest transcript, `take`'s, is in the history —
    and, when it is not, when it was recorded (without a recording: now).
    "Copy last transcript" reads the first (`App.last_transcript_unstored`),
    `_store` the second."""
    app.last_transcript_unstored = not stored
    app.unstored_since = time.time() if take.time is None else take.time
    app.newest_take = take
    if take.transcript_lost:  # by now, after `store_transcript` went on
        app.last_transcript_unstored = True


class TakeEngine:
    """The transcriber of one take, whatever a save puts at `app.transcriber`
    while it runs — so also the one a failure or an echo is blamed on.

    Unless its model is not loaded any more for what the config says now: the
    replaced transcriber reads the same live config, so loading it again would
    fetch the *new* engine's model into the old engine (#534). The take has
    nothing left to lose there and moves to the new one."""

    def __init__(self, app):
        self._app = app
        self.transcriber = app.transcriber
        self._pinned = False

    def replace(self, transcriber) -> None:
        """Go on with `transcriber`, whatever `app.transcriber` is: the engine
        that stands in for one that failed (`EngineFallback.stand_in`)."""
        self.transcriber, self._pinned = transcriber, True

    def current(self):
        """The transcriber to use for the next step."""
        if self._pinned:
            return self.transcriber
        latest = self._app.transcriber
        # getattr: `App._process` runs on stubs that load nothing.
        if latest is not self.transcriber and not getattr(self.transcriber, "loaded", False):
            self.transcriber = latest
        return self.transcriber


def transcribe(app, engine: TakeEngine, audio, *, auto_retry: bool) -> str:
    """Load the model and transcribe `audio` — and, with `auto_retry` and the
    "transcription_auto_retry" setting on, once more after a failure (#506).
    `engine` afterwards names the transcriber that produced the text or failed.

    Between the two attempts the model is unloaded, so the second one starts
    from a fresh load: a session that went bad is what one more attempt can
    actually fix. `unload` never waits and may answer "busy" (a live-typing
    decode that outlived its join) — the second attempt then runs on the
    model as it is. A second failure is raised to the caller's failure path.

    A hosted engine that failed is not asked twice while there is another one:
    the take goes to that right away (`EngineFallback.stand_in`), with or
    without the setting. Without one, only a provider that did not answer is
    worth a second attempt; a refusal stays one.

    Not for a CUDA-library error: all three backends already fall back to the
    CPU and retry inside `ensure_loaded` / `transcribe`, so one that still
    arrives here is the one that fallback could not recover from — a second
    attempt would fail the same way and only delay the message with the fix.
    Not for a manual retry either (`auto_retry` False): the user is watching
    that one and clicks again.
    """

    def attempt() -> str:
        transcriber = None
        # Asked again after each load: a first download takes minutes, time
        # enough for a save that replaces the engine under it.
        while engine.current() is not transcriber:
            transcriber = engine.transcriber
            transcriber.ensure_loaded(notify=app.notify, progress=app.progress)
        return transcriber.transcribe(audio, notify=app.notify, progress=app.progress)

    # getattr: `App._process` runs on stubs that predate the fallback.
    fallback = getattr(app, "engine_fallback", None)
    if fallback is not None:
        known = fallback.engine_for_take(engine.current())
        if known is not engine.transcriber:
            engine.replace(known)
    try:
        text = attempt()
        if fallback is not None:
            fallback.take_worked(engine.transcriber)
        return text
    except Exception as exc:
        other = fallback.stand_in(exc, engine.transcriber) if fallback is not None else None
        if other is not None:
            engine.replace(other)
            return attempt()
        if (
            not auto_retry
            or not _setting(app, "transcription_auto_retry", False)
            or is_cuda_library_error(exc)
            or (isinstance(exc, CloudError) and exc.kind != UNREACHABLE)
        ):
            raise
        log.warning("transcription failed (%s) — trying once more", _error_of(exc), exc_info=True)
    try:
        unload = getattr(engine.transcriber, "unload", None)
        if unload is not None:
            log.info("model before the second attempt: %s", unload())
    except Exception:
        log.exception("could not unload the model before the second attempt")
    app.notify(AUTO_RETRY_NOTE)
    return attempt()


def report_failure(
    app, exc: BaseException, take: KeptTake | None, engine: TakeEngine
) -> None:
    """Notify about a fresh take whose processing raised, and settle its kept
    recording as failed (#363, #506).

    The audio is on its way to the disk already (`KeptTake`) — never stored a
    second time here. A take that was settled before it raised (inserting, live typing:
    its text is in the history) stays "ok" and gets the plain message; one
    still pending becomes "failed", with the error on its row and a note that
    says where to retry it — or that the recording could not be kept, when
    that is what happened. No `take` (a stub without a store), the history
    off or a take too short to keep: the message as it always was. `engine` is
    the one the take ran on.
    """
    message = _failure_message(exc, engine, "Transcription failed")
    if take is not None and take.wanted and not take.settled:
        kept = take.settle(STATUS_FAILED, _error_of(exc))

        def tell() -> None:
            note = KEPT_NOTE if kept is not None and kept.result else NOT_KEPT_NOTE
            app.notify(with_note(message, note), force=True)

        if kept is None or kept.wait(WRITE_PATIENCE_S):
            tell()
        else:  # a stalled drive: said once it is known (#558)
            writer.submit(tell)
    else:
        app.notify(message, force=True)
    app._beep("fail")


def _has_transcript(app, retry: dict) -> bool:
    """Whether the retried take already has a transcript — "ok", and its
    entry still in the history at the take's time — a retry that does not
    deliver then leaves both as they are. An "ok" take whose transcript is
    gone (deleted, trimmed, the history cleared) has none to keep, and is
    settled like any other retry. True when the history cannot be read:
    nothing is changed on a guess."""
    if retry.get("status") != STATUS_OK:
        return False
    try:
        return any(same_time(e.get("time"), retry.get("time")) for e in app.history.entries())
    except Exception:
        log.debug("could not look the retried take's transcript up", exc_info=True)
        return True


def _keep_row(app, retry: dict, error: str, message: str, status: str | None = None) -> None:
    """A retry that stored nothing: the take stays, with `error` (and
    `status`, when the retry changed what is known about it) on its row —
    and the notification says it stays only when that is true. Delete… or
    "Clear history…" may have removed it while it was being transcribed (an
    update that fails for another reason leaves it there, hence the second
    question). A take whose retention ran out while it was retried is not
    kept on: the pin held it for this retry only (`FailedTakes.pin`), and
    saying it stays would be undone by the very next listing.

    A take that already has a transcript keeps status, error and transcript
    untouched — the retry was an attempt at a better one, and its failure
    says nothing about the one that exists."""
    store = app.failed_takes
    if retry.get("expires", float("inf")) <= time.time():
        try:
            store.remove(retry["id"])
        except Exception:
            log.exception("could not delete the expired recording %s", retry["id"])
        app.notify(with_note(message, EXPIRED_NOTE), force=True)
        return
    if _has_transcript(app, retry):
        if store.exists(retry["id"]):
            app.notify(with_note(message, TRANSCRIPT_STAYS_NOTE), force=True)
        else:
            app.notify(RETRY_DELETED, force=True)
        return
    if status is None:
        updated = store.update_error(retry["id"], error)
    else:
        updated = store.set_status(retry["id"], status, error)
    if updated or store.exists(retry["id"]):
        app.notify(with_note(message, STAYS_NOTE), force=True)
    else:
        app.notify(RETRY_DELETED, force=True)


def _store(app, retry: dict, text: str) -> str:
    """Put a retried take's transcript into the history at the take's own
    time, in place of the one it had. "stored" — the take is "ok" now and
    stays until it expires; "failed" — nothing was written (logged), the
    audio stays the one durable copy and a transcript it had is untouched;
    "deleted" — the take was deleted while it was being retried, and its
    transcript is not stored (or taken back out).

    The write is strict: the lenient default only logs a failed write, which
    here would report a transcript that never reached the disk. The take is
    asked for twice, around the write, so a Delete… or "Clear history…" that
    lands between the two (it takes the transcript, then the recording) cannot
    leave a transcript of a deleted recording in the history. Taking it out
    restores the transcript it replaced — unless the history was cleared
    meanwhile, which `remove` tells by not finding the new one.
    """
    store, take_id = app.failed_takes, retry["id"]
    if not store.exists(take_id):
        return "deleted"
    try:
        replaced = app.history.replace(text, retry["time"], strict=True)
    except Exception:
        log.exception("could not add the retried transcript to the history")
        return "failed"
    if replaced is None:  # blank text: nothing was written
        return "failed"
    if not store.exists(take_id):
        try:
            if app.history.remove(text.strip(), retry["time"]) and replaced:
                app.history.replace(replaced[-1]["text"], retry["time"], strict=True)
        except Exception:
            log.exception("could not take back the transcript of a deleted recording")
        return "deleted"
    if not store.set_status(take_id, STATUS_OK, "") and not store.exists(take_id):
        log.info("the kept recording %s was deleted right after its retry", take_id)
    since = getattr(app, "unstored_since", 0.0)
    if retry["time"] >= since or same_time(retry["time"], since):
        # The transcript the history did not take the first time, or one of a
        # take recorded after it: the newest transcript is a stored one again.
        app.last_transcript_unstored = False
    return "stored"


def finish_retry(app, retry: dict, text: str) -> None:
    """Deliver a retried take's transcript — never to the cursor: the user is
    in the Settings window, which is where the click came from.

    Into the history at the take's own time while the history is on,
    replacing the transcript the take had; the take stays, as "ok". A
    history that cannot be written keeps the take as it was (the audio is the
    durable copy) and puts the text on the clipboard on top. With the history off it
    keeps its promise to store nothing, and the transcript the user explicitly
    asked for goes on the clipboard instead, whatever "clipboard_copy" says
    (that setting is about insertions, and this is none). The take stays
    until it expires here too (#534): the clipboard is no place that lasts,
    and the audio is what brings the words back once it was overwritten.
    """
    if app.cfg["history_enabled"]:
        outcome = _store(app, retry, text)
        if outcome == "stored":
            app.notify(RETRY_DONE, force=True)
        elif outcome == "deleted":
            app.notify(RETRY_DELETED, force=True)
        else:
            on_clipboard = app.injector.copy_to_clipboard(text)
            _keep_row(
                app,
                retry,
                "Transcribed, but the history could not be written — see the log file.",
                "Retry worked, but the transcript could not be saved to the history"
                + (" — it is on the clipboard" if on_clipboard else " or put on the clipboard"),
            )
        return
    if not app.failed_takes.exists(retry["id"]):
        app.notify(RETRY_DELETED, force=True)
        return
    if app.injector.copy_to_clipboard(text):
        preview = text if len(text) <= 60 else text[:60].rstrip() + "…"
        _keep_row(
            app,
            retry,
            "",
            "Retry worked — the history is off, so the transcript is on the clipboard: "
            f"{preview}",
            STATUS_OK,
        )
        return
    _keep_row(
        app,
        retry,
        "Transcribed, but the history is off and the clipboard could not be written.",
        "Retry worked, but the history is off and the clipboard could not be written",
    )


def no_speech(
    app,
    audio,
    source: str,
    verdict: str | None,
    retry: dict | None,
    take: KeptTake | None = None,
    reason: str = EMPTY_NO_SPEECH,
) -> None:
    """Report a take that produced no text. A fresh take gets
    `_notify_no_speech`'s device diagnosis, and its kept recording (`take`)
    is settled as "empty" with the one-line `reason`; a retried one keeps its
    row with that as its error — the audio is still the only copy, and a
    model or language switched afterwards may hear what this one did not."""
    if retry is None:
        if take is not None:
            take.settle(STATUS_EMPTY, reason)
        app._notify_no_speech(audio, source, verdict)
        return
    _keep_row(app, retry, RETRY_NO_SPEECH_ERROR, RETRY_NO_SPEECH, STATUS_EMPTY)


def emptied_by_rules(app, retry: dict | None, take: KeptTake | None) -> None:
    """Report a take whose whole transcript the user's replacement rules
    deleted. Like one that produced no text (`no_speech`), but with the rules
    as the reason: the device diagnosis would blame a microphone that worked,
    and it used to end without a word (#534)."""
    log.info("transcript dropped: the replacement rules left nothing of it")
    if retry is not None:
        _keep_row(app, retry, EMPTY_REPLACED, RETRY_REPLACED, STATUS_EMPTY)
        return
    if take is not None:
        take.settle(STATUS_EMPTY, EMPTY_REPLACED)
    app.notify(REPLACED_NOTE)
    app._beep("fail")


def implausible_retry(app, retry: dict, reason: str, text: str) -> None:
    """A retried transcript `implausible_reason` rejects. Stored in the history
    like every such transcript (never inserted), which makes the take "ok";
    when it could not be stored, the take stays as it was for another try. A
    take that already has a transcript keeps that one instead: a recognition
    error is no replacement for it."""
    note = f"The retry produced what looks like a recognition error ({reason})"
    if app.cfg["history_enabled"] and not _has_transcript(app, retry):
        outcome = _store(app, retry, text)
        if outcome == "stored":
            app.notify(
                "Retry done, but the transcript looks like a recognition error "
                f"({reason}). It is in Settings → History.",
                force=True,
            )
            return
        if outcome == "deleted":
            app.notify(RETRY_DELETED, force=True)
            return
    _keep_row(app, retry, note + ".", note)


def retry_failed(app, retry: dict, exc: BaseException, engine: TakeEngine) -> None:
    """A retry that raised again — the take stays, "failed" with the new
    error (one that has a transcript stays as it is). One whose audio was
    deleted under it (Delete…, "Clear history…") raises too, and is told
    apart by `_keep_row`."""
    reason = _failure_message(exc, engine, "Retry failed")
    _keep_row(app, retry, _error_of(exc), reason, STATUS_FAILED)


def purge_when_due(app, now: float | None = None) -> None:
    """Start the hourly purge of expired takes once it is due — ridden by
    `App._poll` on the main thread every 100 ms, so all it costs there is a
    clock read; the purge runs on its own thread (`start_purge`). Transcripts
    past `history_days` go in the same beat (`start_prune`), for the same
    reason: a tray app runs for weeks.

    The purge at startup alone did not keep the retention: a tray app runs
    for weeks, and the listing that purges as well only runs while someone
    looks at the History page. getattr: `App._poll` is borrowed by stubs too.
    """
    store = getattr(app, "failed_takes", None)
    if store is None:
        return
    now = time.monotonic() if now is None else now
    if now < getattr(app, "_next_purge", 0.0):
        return
    app._next_purge = now + PURGE_INTERVAL_S
    start_purge(store)
    history = getattr(app, "history", None)
    if history is not None:
        start_prune(history)


def end_retry(app) -> None:
    """The worker's "done": no take is being retried any more. Clears
    `retrying_take` (before the state change, whose History re-render reads
    it) and unpins the take, so the purge may take it once it has expired
    (`FailedTakes.pin`). getattr: `App._handle` is borrowed by stubs too."""
    app.retrying_take = None
    store = getattr(app, "failed_takes", None)
    if store is not None:
        store.unpin()


def refresh_history_page(app) -> None:
    """Have an open settings window re-render its History page (or mark it
    stale) — for a retry refused before any state change, whose button
    already reads "Retrying…"."""
    window = getattr(app, "_settings_window", None)
    if window is None:
        return
    try:
        window.history_changed()
    except RuntimeError:
        app._settings_window = None  # deleted by _open_settings, see _set_state
    except Exception:
        log.debug("could not refresh the History page", exc_info=True)
