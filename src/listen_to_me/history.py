"""Persistent history of transcribed text.

Keeps the most recent transcripts in a small JSON file next to the config so a
transcript can be recovered from Settings → History if a paste is lost. Only the
text is stored here — never the audio. That lives in its own store: the
recording of every take is kept for "recording_retention_days" so it can be
transcribed again from the same page (`failed_takes.py`, #363, #506); a
transcript is joined to its recording by the take's time, which both carry.
Thread-safe: the
recording worker appends while the settings window reads/clears on the main
thread.

A file that exists but cannot be read is its own answer (`HistoryUnavailable`),
never an empty list: see that class for what the difference costs.
"""

from __future__ import annotations

import json
import logging
import math
import re
import threading
import time
from bisect import bisect_left
from collections.abc import Callable
from datetime import date
from pathlib import Path

from .config import atomic_write_json

log = logging.getLogger(__name__)

DEFAULT_MAX_ENTRIES = 200
_DAY_S = 86400.0


class HistoryUnavailable(RuntimeError):
    """The history file is there but could not be read.

    Raised instead of reporting an empty history, because the two are the
    opposite news: "no transcripts yet" promises the list will fill up, while
    this one means transcripts exist that nobody can see. Every surface that
    lists transcripts already tells the two apart (the tray and floating-icon
    menus, the Home page's recent rows, the History page) — until this
    existed, a file that could not be read reached all four as an empty list
    and they all said the dictations were gone.

    It also stops `add` from writing: a read that failed leaves the stored
    entries unknown, and appending one transcript on top of that assumption
    turns a file that could still be rescued by hand into a file with exactly
    one dictation in it. Same contract as `Config.save()`, which refuses to
    overwrite a config file it could not read. "Clear history…" is the way
    back — it writes without reading, so it repairs a broken file on purpose.
    """


# The characters a search term may consist of to be matched against an entry's
# timestamp as well: digits plus the two separators the stamp renders.
_STAMP_TERM_CHARS = frozenset("0123456789-:")


def _is_stamp_term(term: str) -> bool:
    """Whether `term` reads like a fragment of a ``YYYY-MM-DD HH:MM`` stamp.

    True for "2026-09", "09-05" or "14:" — a term of at least two characters
    that contains a digit and uses nothing but digits, "-" and ":". Everything
    else keeps matching the transcript text only.

    The length and digit guards are the point: a bare "9" is far more likely a
    word from a dictation than a search for September, and matching every term
    against the stamp would quietly return every transcript of that month for
    it. A term that looks like a date can still match the text too — the stamp
    is an additional place to look, never a replacement.
    """
    return (
        len(term) >= 2
        and any(char.isdigit() for char in term)
        and all(char in _STAMP_TERM_CHARS for char in term)
    )


# One search term: a quoted phrase or a whitespace-free word, either of them
# with an optional leading "-". An unclosed quote runs to the end of the query,
# because the History page filters while the user types — a phrase whose
# closing quote is not typed yet must already narrow the list, not empty it.
_QUERY_TOKEN = re.compile(r'(-?)"([^"]*)(?:"|$)|(\S+)')


def _query_terms(query: str) -> list[tuple[str, bool]]:
    """`query` as (term, excluded) pairs, casefolded, in the order written.

    A word stays one term, as it always has. Two additions, both spelled the
    way every search engine spells them:

    - ``"exact phrase"`` is one term, matched as those words in that order.
      AND over single words cannot tell "the release notes" from a dictation
      that merely mentions a release and some notes, and a remembered phrase
      is often exactly what someone looking for an old dictation has.
    - ``-word`` (or ``-"a phrase"``) leaves out every transcript containing
      it — the way to keep fifteen-minute meeting recordings, which mention
      everything, out of a search for a short note.

    A leading "-" only excludes when a letter or digit follows it, so a
    search for "->" or a lone "-" still finds that text; a quoted ``"-5"``
    is the way to search for a word that itself starts with a dash. Empty
    phrases are dropped rather than matched: ``""`` is contained in every
    transcript and would say nothing.
    """
    terms: list[tuple[str, bool]] = []
    for dash, phrase, word in _QUERY_TOKEN.findall(str(query or "")):
        if word:
            excluded = word.startswith("-") and any(char.isalnum() for char in word[1:])
            term = word[1:] if excluded else word
        else:
            excluded = bool(dash)
            # Collapsed like the text it is matched against (see
            # filter_entries), so two spaces typed inside the quotes still
            # find the phrase.
            term = " ".join(phrase.split())
        if term:
            terms.append((term.casefold(), excluded))
    return terms


# The words a row may show in place of its date (see `friendly_time`).
_DAY_NAMES = {0: "Today", 1: "Yesterday"}
_DAY_TERMS = frozenset(name.casefold() for name in _DAY_NAMES.values())


def filter_entries(entries: list[dict], query: str, now: float | None = None) -> list[dict]:
    """The entries matching every term of `query`, case-insensitively; an
    empty query returns `entries` unchanged. A term is a word, a quoted
    phrase, or either one with a leading "-" to exclude it (see
    `_query_terms`).

    A term matches when the transcript text contains it — or, for a term that
    reads like a date or clock fragment (see `_is_stamp_term`), when the
    entry's rendered ``YYYY-MM-DD HH:MM`` stamp does. Every row on the History
    page carries that stamp, so "what did I dictate on 2026-09-05" was the one
    obvious question the search field could not answer; the transcript itself
    never repeats its own date. "today" and "yesterday" match the entries of
    that day (as of `now`, default: this moment), whose rows say so — as whole
    words, or typing "day" would list them. An excluded term is looked for in
    the same places, so ``-2025`` leaves out last year's dictations as well as the
    ones that mention the year. Additive for every query without a quote or a
    leading "-": such a query matches exactly what it matched before.

    Kept here (Qt-free) rather than in the History page so the matching rule is
    testable headlessly. AND over terms, order-independent: a user looking for
    a past dictation remembers a few words from it, not the phrase verbatim.
    casefold(), not lower(), so a German "ß"/"SS" or "Ä"/"ä" still matches."""
    terms = _query_terms(query)
    if not terms:
        return list(entries)
    # Only a phrase can span a line break or a double space in the text, so the
    # whitespace is collapsed only for a query that has one: for single words
    # the result is identical, and a long history is not copied a second time
    # on every keystroke for nothing.
    collapse = any(" " in term for term, _excluded in terms)
    matched = []
    for entry in entries:
        text = str(entry.get("text", ""))
        if collapse:
            text = " ".join(text.split())
        text = text.casefold()
        # Rendered on demand: only a date-like term ever needs the stamp, and
        # entry_timestamp() formats one per call.
        stamp: str | None = None
        hit = True
        for term, excluded in terms:
            found = term in text
            if not found and _is_stamp_term(term):
                if stamp is None:
                    stamp = entry_timestamp(entry)
                found = term in stamp
            if not found and term in _DAY_TERMS:
                found = friendly_time(entry.get("time"), now).casefold().startswith(term)
            if found == excluded:
                hit = False
                break
        if hit:
            matched.append(entry)
    return matched


# How much of a transcript a collapsed History row shows before it is cut.
# Both limits bite, whichever comes first: a recorded meeting is one very long
# paragraph (no line breaks to stop at) and a dictated note is a dozen short
# lines (few characters, a lot of height).
PREVIEW_CHARS = 320
PREVIEW_LINES = 5


def preview_text(
    text: str, max_chars: int = PREVIEW_CHARS, max_lines: int = PREVIEW_LINES
) -> tuple[str, bool]:
    """The opening of `text` for a collapsed History row, and whether it was cut.

    The History page renders every stored transcript in full, which was fine
    while a transcript was a dictated sentence. The second recording source
    (#191) stores what the computer played for up to fifteen minutes, and one
    such entry fills the page many screens deep — scrolling past a single
    meeting to reach yesterday's dictation is the whole list becoming unusable
    because of one row.

    Line breaks are kept, unlike the tray's one-line labels: the History row
    shows the real text, and folding a transcript's paragraphs into one blob
    would misrepresent what Copy hands back. The cut is on whole lines where a
    line limit ends it, so a collapsed row never breaks mid-word for that
    reason; a character cut trims the trailing partial word instead of
    stopping mid-syllable.

    Returns ``(shown, truncated)``. `truncated` is what the caller hangs a
    "Show more" button on, and it is compared on the stripped texts on
    purpose: `TranscriptHistory.add` strips what it stores, but history.json
    is hand-editable, and a transcript whose only excess is trailing blank
    lines would otherwise get a button that reveals nothing but whitespace.

    str(): history.json is untrusted input and the store's own normalization
    is not this function's to assume.
    """
    text = str(text or "")
    lines = text.split("\n")
    cut = "\n".join(lines[:max_lines]) if len(lines) > max_lines else text
    if len(cut) > max_chars:
        cut = cut[:max_chars].rstrip()
        # Drop the word the cut landed inside — unless that is more than a word:
        # a 400-character token would collapse to "…", and a Japanese transcript
        # with a single blank near its start to what stands in front of it.
        head, _space, last = cut.rpartition(" ")
        if head and len(last) <= max_chars // 4:
            cut = head
    if cut.rstrip() == text.rstrip():
        return text, False
    # "…" with no space, the spelling the tray labels and every other preview
    # in this app already use.
    return cut.rstrip() + "…", True


# How much of the line in front of a match a search excerpt keeps: enough to
# read the sentence the word stands in, little enough that the match is seen.
_MATCH_LEAD_CHARS = 80


def match_preview(text: str, query: str) -> tuple[str, bool]:
    """What a collapsed History row shows while `query` narrows the list: the
    opening like `preview_text`, unless a word searched for is further back —
    then the passage around it, "…" in front.

    The search reads the whole transcript, the collapsed row only its opening:
    a fifteen-minute meeting found for one word showed none of it, and why it
    was listed took a "Show more" and reading all of it.

    With several terms the first one (in the order typed) the opening lacks
    decides. A term that is excluded or that matched the row's date is not in
    the text and moves nothing. The same ``(shown, truncated)``.
    """
    text = str(text or "")
    shown, truncated = preview_text(text)
    if not truncated:
        return shown, truncated
    folded = text.casefold()
    for term, excluded in _query_terms(query):
        if excluded:
            continue
        # A phrase matches across line breaks and double spaces, as it does in
        # filter_entries.
        pattern = re.compile(r"\s+".join(re.escape(word) for word in term.split()))
        hit = pattern.search(folded)
        if hit is None or pattern.search(shown.casefold()):
            continue
        # Folding can lengthen a text ("ß" → "ss"): the first index whose
        # folded prefix reaches the hit is where it is in the real one.
        at = bisect_left(
            range(len(text)), hit.start(), key=lambda end: len(text[:end].casefold())
        )
        # On the match's own line, so that the line limit cannot cut it off.
        start = text.rfind("\n", 0, at) + 1
        if at - start > _MATCH_LEAD_CHARS:
            start = at - _MATCH_LEAD_CHARS
            start = text.find(" ", start, at) + 1 or start
        passage, _cut = preview_text(text[start:])
        if not pattern.search(passage.casefold()):
            start = at  # inside one endless token, which the cut dropped whole
            passage, _cut = preview_text(text[start:])
        return ("…" if start else "") + passage.rstrip(), True
    return shown, truncated


def entry_timestamp(entry: dict) -> str:
    """The entry's local ``YYYY-MM-DD HH:MM`` stamp, or "" when it has none
    that can be rendered.

    The stored value is untrusted input: ``float()`` raises TypeError on a
    non-numeric one and ``localtime()`` OverflowError/OSError on an
    out-of-range one, and an export must lose at most the stamp of a single
    line — never the whole file."""
    when = entry.get("time")
    if not when:
        return ""
    try:
        return time.strftime("%Y-%m-%d %H:%M", time.localtime(float(when)))
    except (TypeError, ValueError, OverflowError, OSError):
        return ""


def friendly_time(when, now: float | None = None) -> str:
    """`when` as a list row shows it: "Today 10:34", "Yesterday 09:49", and
    `entry_timestamp`'s full stamp for every other day — or "" where that has
    none (the stored value is untrusted, so this never raises either).

    Calendar days in local time, not 24-hour distances: the day a clock change
    makes 23 or 25 hours long still has exactly one yesterday. A time ahead of
    `now` (default: this moment) keeps the full stamp, which cannot mislead.

    For the screen only, and only where the label is renewed when the day
    changes: exports and copies keep the full stamp."""
    stamp = entry_timestamp({"time": when})
    if not stamp:
        return ""
    try:
        now = time.time() if now is None else float(now)
        if float(when) > now:
            return stamp
        days = (date.fromtimestamp(now) - date.fromtimestamp(float(when))).days
    except (TypeError, ValueError, OverflowError, OSError):
        return stamp
    name = _DAY_NAMES.get(days)
    return f"{name} {stamp[-5:]}" if name else stamp


def next_midnight(now: float) -> float:
    """When the local day after `now` begins, and every "Today" on screen with
    it. mktime finds the real length of a day with a clock change in it."""
    day = time.localtime(now)
    return time.mktime((day.tm_year, day.tm_mon, day.tm_mday + 1, 0, 0, 0, 0, 0, -1))


def format_entries(entries: list[dict]) -> str:
    """The given transcripts as a plain-text document, in the order given.

    One block per transcript — its local timestamp on its own line, then the
    text verbatim with its line breaks intact — separated by a blank line, so
    the result reads as notes and can be pasted into any editor. Qt-free and
    deterministic (the caller supplies the entries and their order), which is
    what makes the export rule testable headlessly.

    Entries without a usable timestamp keep their text and simply lose the
    stamp line: an export exists to get the words out, and dropping a
    transcript because its metadata is odd would defeat that."""
    blocks = []
    for entry in entries:
        text = str(entry.get("text", ""))
        if not text:
            continue
        stamp = entry_timestamp(entry)
        blocks.append(f"{stamp}\n{text}" if stamp else text)
    return "\n\n".join(blocks) + "\n" if blocks else ""


def export_start_path(
    filename: str, last_dir: str | None, documents_dir: str | None
) -> str:
    """Where Settings → History → "Export…" opens its save dialog, with
    `filename` already filled in.

    The dialog used to get the bare file name, and Qt resolves a relative name
    against the process's working directory — whatever launched the app left
    there. For the autostart entry that is typically the Windows system
    folder, for a double-clicked exe its download folder: neither is where
    anyone keeps notes, and the first is not even writable. And the folder
    the user did walk to was forgotten by the next export.

    So: the folder the previous export of this run went to, else the user's
    Documents folder (`documents_dir`, from QStandardPaths — passed in to keep
    this Qt-free), else the home directory. A candidate that is no longer a
    directory (an unplugged stick, a deleted folder) is skipped rather than
    handed to the dialog. With none of them usable the bare name comes back,
    which is exactly the old behaviour.
    """
    candidates: list[str | None] = [last_dir, documents_dir]
    try:
        candidates.append(str(Path.home()))
    except Exception:  # RuntimeError when no home directory can be resolved
        pass
    for candidate in candidates:
        if not candidate:
            continue
        try:
            folder = Path(candidate)
            if folder.is_dir():
                return str(folder / filename)
        except (OSError, ValueError):
            continue  # an unreadable or malformed path is just not a candidate
    return filename


def clear_prompt(count: int | None, filtered: bool = False, recordings: int = 0) -> str:
    """The question Settings → History → "Clear history…" asks before it
    deletes anything.

    It used to read "Delete the entire transcript history?" whatever was
    stored — a destructive prompt that never said how much it destroys. The
    number is what tells a history of three test dictations apart from
    months of notes, so it is named whenever it is known.

    `count` is None when the file could not be read (`HistoryUnavailable`):
    clearing is exactly what repairs such a file, so the question is still
    asked, in the wording it always had rather than with a number that would
    be a guess. `filtered` says a search term narrows the list on screen. The
    page's Export… and Copy all take that narrowed set; Clear does not, and a
    prompt that names the total right under a "3 of 120 match" list should say
    so instead of leaving the user to infer it. An unreadable file lists no
    rows at all, so there the note would explain nothing and is left out.

    `recordings` is how many take recordings are kept (`failed_takes.py`,
    #363, #506) — whatever became of their transcription, so none of them is
    called "failed" here. Clear deletes their audio as well, and audio is the
    one thing this page holds that may have no transcript anywhere — so the
    prompt names them, and asks about them alone when no transcript is stored.

    Qt-free, so the wording is checkable on a headless runner.
    """
    try:
        recordings = max(0, int(recordings))
    except (TypeError, ValueError, OverflowError):
        recordings = 0
    if count == 0 and recordings:
        if recordings == 1:
            head = "Delete the kept recording?"
            body = (
                "Its audio is deleted, so it can no longer be played or transcribed "
                "again, and this cannot be undone."
            )
        else:
            head = f"Delete the {recordings} kept recordings?"
            body = (
                "Their audio is deleted, so they can no longer be played or transcribed "
                "again, and this cannot be undone."
            )
        if filtered:
            body += (
                "\n\nThe search field only narrows the list on this page — this "
                "deletes every one of them, not just the ones listed."
            )
        return f"{head}\n\n{body}"
    if count is None:
        head = "Delete the entire transcript history?"
        body = "Every stored transcript is removed and this cannot be undone."
    elif count == 1:
        head = "Delete the one stored transcript?"
        body = "It is removed from the history and this cannot be undone."
    else:
        head = f"Delete all {count} stored transcripts?"
        body = "Every one of them is removed from the history and this cannot be undone."
    if recordings == 1:
        body += "\n\nThe audio of the one kept recording is deleted too."
    elif recordings:
        body += f"\n\nThe audio of the {recordings} kept recordings is deleted too."
    if filtered and count is not None:
        body += (
            "\n\nThe search field only narrows the list on this page — this "
            "deletes every stored transcript, not just the ones listed."
        )
    return f"{head}\n\n{body}"


def _later(stored, wanted: float) -> bool:
    """Whether a stored timestamp is later than `wanted`. A value that is no
    number (untrusted input, see `_same_time`) is not later — the walk in
    `add` stops at it rather than carrying a retried take past it."""
    try:
        return float(stored) > wanted
    except (TypeError, ValueError, OverflowError):  # a 400-digit int overflows float()
        return False


def _same_time(stored, wanted) -> bool:
    """Whether two history timestamps denote the same entry.

    Compared numerically with a sub-millisecond tolerance instead of `==` on
    the raw values: the stored one came back through a JSON round-trip and an
    older build (or a hand-edit) may have written it as an int or a string, so
    a strict comparison would refuse to match the very row the user clicked.

    A stamp that is no usable number — "yesterday", NaN, Infinity, a list —
    matches itself: the History page hands back the value it read from this
    same file, and with "never equal" such a row could be shown but not
    deleted, short of clearing the whole history (#489)."""
    try:
        a, b = float(stored), float(wanted)
    except (TypeError, ValueError, OverflowError):
        return type(stored) is type(wanted) and stored == wanted
    if math.isfinite(a) and math.isfinite(b):
        return abs(a - b) < 1e-6
    return a == b or (math.isnan(a) and math.isnan(b))


# The public name: Settings → History joins a transcript to its kept recording
# by it (`failed_takes_text.join_recordings`), the take's time being the one
# the transcript was stored under.
same_time = _same_time


def _expired(entry: dict, cutoff: float) -> bool:
    """Whether `entry` was recorded before `cutoff` (epoch seconds).

    An entry whose time cannot be read is never expired: history.json is
    hand-editable, and a transcript nobody can date must not be deleted on a
    guess — the `max_entries` cap still bounds it.
    """
    try:
        return float(entry.get("time")) < cutoff
    except (TypeError, ValueError, OverflowError):
        return False


class TranscriptHistory:
    def __init__(
        self, path: Path, max_entries: int = DEFAULT_MAX_ENTRIES, max_age_days: int = 0
    ):
        self.path = Path(path)
        self.max_entries = max(1, int(max_entries))
        # Transcripts older than this many days are deleted; 0 keeps them.
        self.max_age_days = max(0, int(max_age_days))
        self._lock = threading.Lock()

    def _cutoff(self, now: float | None = None) -> float | None:
        """The epoch time before which a transcript is expired, or None when
        no age limit is set."""
        if self.max_age_days <= 0:
            return None
        return (time.time() if now is None else now) - self.max_age_days * _DAY_S

    def prune(self, now: float | None = None) -> int:
        """Delete every transcript older than `max_age_days` and the oldest
        beyond `max_entries`; the count deleted. A lowered "Transcripts to
        keep" used to wait for the next dictation to take effect (#534).

        Never raises: it runs off a timer and from the settings save, where a
        history file that cannot be read or written must cost the clean-up,
        not the caller (`_load` and `_save` log the reason). An unreadable file
        is left alone, for the reason `add` refuses to write over one.
        """
        cutoff = self._cutoff(now)
        with self._lock:
            try:
                entries = self._load()
            except HistoryUnavailable:
                return 0
            kept = [e for e in entries if cutoff is None or not _expired(e, cutoff)]
            expired = len(entries) - len(kept)
            kept = kept[-self.max_entries :]
            removed = len(entries) - len(kept)
            if removed:
                self._save(kept)
        if removed:
            log.info(
                "deleted %d transcript(s): %d older than %d day(s), %d beyond the newest %d",
                removed, expired, self.max_age_days, removed - expired, self.max_entries,
            )
        return removed

    def add(self, text: str, timestamp: float | None = None) -> bool:
        """Append a transcript; False when blank text or the same take stored
        twice was ignored, True once the file is written.

        The same take: the entry just before the new one holds the same text
        at the same `timestamp`. Two takes that say the same words are two
        transcripts, with a kept recording of their own or without one: a
        transcript is joined to its recording by the time, and dropping the
        second left that recording listed as one whose transcript is not in
        the history (#534).

        An explicit `timestamp` older than the newest entry is inserted where
        it belongs in time instead: a failed take retried from Settings →
        History (#363) was recorded days ago, and appended it would sit on top
        of the list — and top every "recent transcripts" menu — with an old
        stamp. Such an entry is never the one the `max_entries` cap trims away: the user
        asked for exactly this transcript, so the oldest other one goes.

        Raises `HistoryUnavailable` — and writes nothing — when the stored
        file could not be read: see there. The caller in `app._process`
        already logs it, and the transcript itself is unaffected, so a broken
        history file costs the record of the dictation, never the dictation.

        A failed *write* is re-raised (logged by `_save`) for the same
        caller, like `remove` and `clear` do. It used to be logged only, and
        the app then said "it is in Settings → History" about a transcript
        that never reached the disk, and copied an older one as the last
        (#534).
        """
        text = (text or "").strip()
        if not text:
            return False
        entry = {"time": time.time() if timestamp is None else float(timestamp), "text": text}
        with self._lock:
            entries = self._load()
            index = len(entries)
            if timestamp is not None:
                while index and _later(entries[index - 1].get("time"), entry["time"]):
                    index -= 1
            if index and timestamp is not None and entries[index - 1].get("text") == text:
                if _same_time(entries[index - 1].get("time"), timestamp):
                    return False
            entries.insert(index, entry)
            cutoff = self._cutoff()
            if cutoff is not None:
                # The new entry is never the one this drops, for the reason
                # the cap below spares it: a retried take is stored at the
                # time it was recorded, which may already be past the limit.
                entries = [e for e in entries if e is entry or not _expired(e, cutoff)]
                index = next(i for i, e in enumerate(entries) if e is entry)
            excess = len(entries) - self.max_entries
            if excess > 0:
                # The default path always appends, so for it this is the
                # plain "drop the oldest" it has always been.
                entries = [entry] + entries[excess + 1 :] if index < excess else entries[excess:]
            self._save(entries, strict=True)
        return True

    def replace(self, text: str, timestamp: float, *, strict: bool = False) -> list[dict] | None:
        """Store `text` as *the* transcript of the take recorded at
        `timestamp`: every entry at that time is taken out and this one put
        where it belongs in time, in one step under the lock. The entries it
        replaced (none for a take that had no transcript yet); None — and
        nothing written — for blank text.

        For a kept recording transcribed again (#506): its transcript is
        joined to it by this time (`_same_time`), so a second entry at the
        same time would be a second transcript of one recording. No duplicate
        check against the neighbouring entry, unlike `add`: skipping the write
        would leave the recording without the transcript the user asked for.

        Raises `HistoryUnavailable` like `add` for a file that cannot be
        read, and with `strict` the error of a write that failed — the stored
        transcript is then untouched, the write being atomic.
        """
        text = (text or "").strip()
        if not text:
            return None
        entry = {"time": float(timestamp), "text": text}
        with self._lock:
            entries = self._load()
            replaced = [e for e in entries if _same_time(e.get("time"), entry["time"])]
            entries = [e for e in entries if not _same_time(e.get("time"), entry["time"])]
            index = len(entries)
            while index and _later(entries[index - 1].get("time"), entry["time"]):
                index -= 1
            entries.insert(index, entry)
            # Neither limit drops this entry, for the reasons `add` gives.
            cutoff = self._cutoff()
            if cutoff is not None:
                entries = [e for e in entries if e is entry or not _expired(e, cutoff)]
                index = next(i for i, e in enumerate(entries) if e is entry)
            excess = len(entries) - self.max_entries
            if excess > 0:
                entries = [entry] + entries[excess + 1 :] if index < excess else entries[excess:]
            self._save(entries, strict=strict)
        return replaced

    def entries(self) -> list[dict]:
        """All stored transcripts, newest first.

        Raises `HistoryUnavailable` when the file cannot be read, so a list
        that could not be produced is never rendered as an empty one. Every
        caller that lists transcripts is a view and already handles it.
        """
        with self._lock:
            return list(reversed(self._load()))

    def latest(self) -> str:
        """The text of the most recent transcript, or "" when there is none.

        Read from the file rather than a cached value: the recording worker
        appends here while the main thread (tray → "Copy last transcript")
        reads, and the file is the single source both already agree on.

        The one reader that swallows `HistoryUnavailable` instead of passing
        it on: this answers a menu click that puts text on the clipboard, not
        a view, so there is nothing here to render the difference into — and
        an exception out of a menu handler is the failure mode this has always
        promised not to have. The menu click still tells the two apart: only
        when this returns "" does `app.nothing_to_copy_message` read the store
        a second time to say why.
        """
        with self._lock:
            try:
                entries = self._load()
            except HistoryUnavailable:
                return ""
        return entries[-1]["text"] if entries else ""

    def remove(
        self,
        text: str,
        timestamp: float | None = None,
        then: Callable[[], object] | None = None,
    ) -> bool:
        """Delete a single stored transcript; True when one was removed.

        "Clear history" used to be the only way out of the store, so a single
        dictation that must not stay on disk (a password read aloud, a name,
        a mis-heard sentence) cost every other transcript with it. Matching is
        on the entry's own values rather than an index: the History page hands
        back the row it rendered, while the recording worker may have appended
        or trimmed entries in between — an index would then delete the wrong
        transcript, which is the one mistake this must never make.

        The newest match wins when the same text was dictated twice at the
        same second: it is the row nearest the top of the list the user just
        clicked in.

        Raises `HistoryUnavailable` — and deletes nothing — when the file
        cannot be read: a delete that cannot see the other entries would write
        them away with the one it was asked to remove. The History page says
        so instead of reporting the transcript as already gone. A file that
        cannot be *written* re-raises the write error (logged by `_save`):
        the transcript is still on disk, and True would say otherwise.

        `then` deletes what belongs to the transcript — its kept recording.
        It is called once the transcript is known to be off the disk, matched
        or not, and never when this raises: a recording deleted ahead of a
        history that then could not be changed was gone under a message that
        said nothing was (#534). It runs under the lock, so a retry storing
        the same take's transcript comes either before all of this or after
        the recording is gone, which it checks (`failed_takes_flow._store`).
        """
        text = str(text or "")
        removed = False
        with self._lock:
            entries = self._load()
            for index in range(len(entries) - 1, -1, -1):
                entry = entries[index]
                if entry.get("text") != text:
                    continue
                if timestamp is not None and not _same_time(entry.get("time"), timestamp):
                    continue
                del entries[index]
                self._save(entries, strict=True)
                removed = True
                break
            if then is not None:
                then()
        return removed

    def clear(self, then: Callable[[], object] | None = None) -> None:
        """Drop every stored transcript.

        Writes without reading, deliberately: this is also the way back from a
        file that `_load` refuses (see `HistoryUnavailable`), and a clear that
        first had to read the entries it is about to delete would be the one
        action that cannot repair the file it exists to replace.

        Re-raises a failed write (see `remove`): the user asked for the
        transcripts to be gone, and they are not. `then` deletes the kept
        recordings, after the write and under the lock (see `remove`).
        """
        with self._lock:
            self._save([], strict=True)
            if then is not None:
                then()

    # -------------------------------------------- internal (lock held by caller)

    def _load(self) -> list[dict]:
        """Stored entries, normalized. The file is untrusted input (hand-edited,
        truncated, written by an older build), and its values are handed
        straight to QLabel by the History/Home renderers — a non-string "text"
        (e.g. a number) would raise there. Keeping only entries with a
        non-empty string keeps every consumer, including add()'s duplicate
        check, on a known type.

        No file at all is an empty history and returns ``[]``. A file that is
        there but cannot be turned into a list of entries raises
        `HistoryUnavailable` instead — see there for why the two must not
        arrive as the same answer. Unusable *entries inside* a readable list
        are still dropped rather than raised over: that is one transcript
        nobody can render, not a file nobody can read.
        """
        try:
            if not self.path.exists():
                return []
            with open(self.path, encoding="utf-8") as fh:
                data = json.load(fh)
        except Exception as exc:
            log.exception("could not read transcript history %s", self.path)
            raise HistoryUnavailable(f"{self.path}: {exc}") from exc
        if not isinstance(data, list):
            log.error(
                "transcript history %s holds %s, not a list of entries",
                self.path,
                type(data).__name__,
            )
            raise HistoryUnavailable(f"{self.path}: the file holds no list of transcripts")
        return [
            e for e in data if isinstance(e, dict) and isinstance(e.get("text"), str) and e["text"]
        ]

    def _save(self, entries: list[dict], *, strict: bool = False) -> None:
        """Write `entries`; a failure is logged, and re-raised with `strict`.

        `prune` runs off a timer with nobody to tell, so it stays lenient.
        Everybody else goes on to say what became of the transcript, and
        needs to know whether that is true."""
        try:
            atomic_write_json(self.path, entries)
        except Exception:
            log.exception("could not write transcript history %s", self.path)
            if strict:
                raise


def start_prune(history: TranscriptHistory) -> None:
    """Run `history.prune()` once on its own thread — for startup and the
    hourly clean-up, which must not wait on file I/O. A no-op without an age
    limit — time alone never exceeds the number of transcripts, `add` and a
    settings save hold that — and never raises (`prune` does not either)."""
    if history.max_age_days <= 0:
        return
    try:
        threading.Thread(target=history.prune, name="history-prune", daemon=True).start()
    except Exception:
        log.exception("could not start the transcript history clean-up")
