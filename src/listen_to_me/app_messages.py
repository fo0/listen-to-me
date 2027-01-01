"""What the app says in its notifications, and where a click on one leads.
Qt-free; moved out of `app`, whose state none of it needs."""

from __future__ import annotations

import logging
from urllib.parse import urlsplit

from . import netutil
from .choices import SOURCE_MIC

# App's logger, as before the split — the log file prints logger names.
log = logging.getLogger("listen_to_me.app")

# How long before the maximum recording length the heads-up goes out.
_LENGTH_WARNING_SECONDS = 30

# How far into a microphone take the captured audio is checked once for a dead
# device (see `silent_microphone_message`). Long enough for the stream to have
# delivered real buffers and for a breath or a room to register on a working
# microphone, short enough that the user has not dictated a paragraph yet.
_SILENT_MIC_CHECK_SECONDS = 3.0


def _duration_words(seconds: int) -> str:
    """`seconds` as a phrase for a sentence: "5 minutes", "1 minute", "90 seconds"."""
    if seconds >= 60 and seconds % 60 == 0:
        minutes = seconds // 60
        return f"{minutes} minute{'s' if minutes != 1 else ''}"
    return f"{seconds} second{'s' if seconds != 1 else ''}"


def length_warning_message(
    elapsed: float,
    max_seconds,
    warn_seconds: float = _LENGTH_WARNING_SECONDS,
    *,
    extend_by: int = 0,
) -> str | None:
    """The heads-up for a take that has been running `elapsed` seconds, or
    None when none is due.

    The maximum recording length used to be invisible until it hit: the take
    was cut off mid-sentence with "Maximum recording length reached." and
    everything said past that point was never captured at all. One warning in
    the closing seconds is enough to wrap the sentence up (or to stop and
    continue in a second take).

    Silent for a cap that is not comfortably longer than the warning window
    itself — warning at 30 of 45 seconds is noise about a limit that short
    because the user asked for it. NaN/None/garbage from a hand-edited config
    falls through the `not (... > ...)` guards to None rather than raising
    inside the 100 ms poll.
    """
    try:
        cap = float(max_seconds)
    except (TypeError, ValueError):
        return None
    if not cap > warn_seconds * 2:
        return None
    remaining = cap - float(elapsed)
    if not 0 < remaining <= warn_seconds:
        return None
    message = (
        f"{int(round(remaining))} seconds left of the {int(cap)} s maximum "
        "recording length — the recording stops by itself then."
    )
    if extend_by > 0:
        # The click on this notification is the way to keep going (see
        # App._extend_take): stopping mid-sentence and starting a second take
        # loses the words in between and splits one text into two insertions.
        message += (
            f" Click this notification to keep recording for up to "
            f"{_duration_words(int(extend_by))} longer."
        )
    return message


def silent_microphone_message(verdict: str, source: str = SOURCE_MIC) -> str | None:
    """The early warning for a microphone take that has carried no signal at
    all for its first `_SILENT_MIC_CHECK_SECONDS`, or None when none is due.

    A dead microphone — the wrong input device, a hardware mute switch, an OS
    permission that was revoked — used to be noticed only after the take:
    "No sound reached the microphone …" arrives once the user has finished
    speaking, and everything said into the dead device is lost. This goes out
    while the recording is still running, so the fix costs one sentence
    instead of the whole dictation.

    Only the "silent" verdict counts: "quiet" is what a working microphone
    reports before the user has started to speak, and a warning about that
    would interrupt every take that begins with a pause. Only the microphone:
    a system-audio take is silent until something plays, which is normal.
    Takes the verdict of `diagnostics.clip_stats` so it says the same as the
    finished-take message and the microphone test on the Audio page.
    """
    if source != SOURCE_MIC or verdict != "silent":
        return None
    return (
        f"No sound has reached the microphone in the first {int(_SILENT_MIC_CHECK_SECONDS)} "
        "seconds — the recording is still running. Check the input device under "
        "Settings → Audio and whether the microphone is muted."
    )


def nothing_to_copy_message(history, history_enabled) -> str:
    """Why "Copy last transcript" has nothing to put on the clipboard.

    `TranscriptHistory.latest()` answers "" for three different stores, and
    the menu entry used to say "No transcript in the history yet." for all of
    them. Two of those are the wrong news. A history file that cannot be read
    still holds every transcript — "yet" sends the user off to dictate again
    while the one they are after is in the file — and a history that is
    switched off will never fill up, so the same sentence came back on every
    click with nothing pointing at the setting that decides it. The tray and
    floating-icon "Recent transcripts" submenus, the Home page and the History
    page already tell the three apart; this is the one surface that did not.

    `latest()` keeps its contract (never an exception into a menu handler):
    this is a second read, only on the path where there was nothing to copy,
    and it swallows everything as well. An unreadable file outranks the
    switch — it holds transcripts whether or not new ones are being stored.
    """
    from .history import HistoryUnavailable

    try:
        history.entries()
    except HistoryUnavailable:
        return (
            "Could not read the transcript history, so there is nothing to copy. "
            "Settings → History names the file."
        )
    except Exception:
        log.exception("could not read the transcript history")
        return "Could not read the transcript history."
    if not history_enabled:
        return (
            "Nothing to copy — the history is off, so transcripts are not stored. "
            "Turn on “Keep a history of transcribed text” in Settings → History."
        )
    return "No transcript in the history yet."


# What "Copy last transcript" says when the newest transcript is not in the
# history while older ones are: there is something stored, but not what the
# entry promises. Two causes, two sentences — the switch is the wrong place to
# send someone whose history is on and whose disk refused the write. Each names
# a place a click on the notification opens (Settings → History, the log file).
LAST_TRANSCRIPT_UNSTORED_MESSAGE = (
    "The last transcript was not stored, so it is not available — see "
    "“Keep a history of transcribed text” in Settings → History. Older "
    "transcripts are under “Recent transcripts”."
)
LAST_TRANSCRIPT_UNWRITTEN_MESSAGE = (
    "The last transcript could not be written to the history, so it is not "
    "available — see the log file. Older transcripts are under “Recent transcripts”."
)


# What "Hide floating icon" on the icon's own menu says. The click removes the
# very surface it was made on, and the way back (the tray entry, the Overlay
# page) was nowhere in sight — so the icon went away without a word. Leads with
# "Settings → Overlay" so a click on the notification opens that page.
OVERLAY_HIDDEN_MESSAGE = (
    "Floating icon hidden. Bring it back in Settings → Overlay, or with "
    "“Show floating icon” in the tray menu."
)


def _endpoint_host(url) -> str:
    """The host (and port) of an assistant base URL, for a sentence.

    Never the netloc: a URL may carry "user:password@" in front of the host,
    and a notification is no place for a credential.
    """
    if netutil.host_is_doubtful(str(url)):
        return "the configured endpoint"
    try:
        parts = urlsplit(str(url))
        host = parts.hostname or ""
        if ":" in host:  # IPv6, bracketed again so the port stays readable
            host = f"[{host}]"
        if host and parts.port:
            host = f"{host}:{parts.port}"
    except ValueError:  # an unparsable port
        host = ""
    return host or "the configured endpoint"


# The pages of the main window a notification can name as "Settings → <Page>".
# Mirrors SettingsWindow's sidebar (the self-test holds the two together); Home
# is left out, no message sends anybody there.
NOTIFICATION_PAGES = (
    "General",
    "Engine",
    "Audio",
    "Overlay",
    "Integrations",
    "Assistant",
    "History",
    "Updates",
    "Help",
)


def notification_target(message) -> tuple[str, str] | None:
    """Where a click on the notification `message` should take the user.

    Many notifications end on a place to act — "Settings → Audio", "it is in
    Settings → History", "see the log file", "tray menu → Help" — and a
    notification was a dead end: reading it, then walking the tray menu and the
    sidebar to the place it named. Returns ("page", title) for a page of the
    main window, ("log", "") for the log file, or None when the message names
    nowhere to go (a click then does nothing, as it always did). When a message
    names several places, the first one wins — that is the one it leads with.

    Only this app's own page titles count: an integration's note may name
    another program's "Settings → Keybinds", which is no page here. "No log
    file at …" / "Could not open the log file" are not pointers to it — opening
    it is what just failed — so only "see the log file" is.
    """
    import re

    text = str(message or "")
    found: list[tuple[int, tuple[str, str]]] = []
    for match in re.finditer(r"Settings → (\w+)", text):
        if match.group(1) in NOTIFICATION_PAGES:
            found.append((match.start(), ("page", match.group(1))))
    for pattern, target in (
        (r"tray menu → Check for updates", ("page", "Updates")),
        (r"\bopen Updates\b", ("page", "Updates")),
        (r"tray menu → Help", ("page", "Help")),
        (r"\bsee the log file\b", ("log", "")),
    ):
        match = re.search(pattern, text, flags=re.IGNORECASE)
        if match:
            found.append((match.start(), target))
    return min(found)[1] if found else None


def withheld_message(kept: bool, *, done: bool, history_enabled: bool = True) -> str:
    """What "Don't insert this transcript" says — when it is chosen while the
    take is still being transcribed (`done=False`), and once the transcript
    the user held back has arrived (`done=True`).

    `kept` is whether the transcript goes (or went) into the history. With the
    history switched off, holding it back means it is gone, and the message
    must say so instead of pointing at a page that will not have it; a history
    that is on but could not be written is named as the failure it is.
    """
    if not done:
        if kept:
            return (
                "The transcript will not be inserted — it will be in Settings → History "
                "when the transcription is done."
            )
        return (
            "The transcript will not be inserted — the history is off, so it will be "
            "discarded."
        )
    if kept:
        return "Transcript not inserted, as requested — it is in Settings → History."
    if history_enabled:
        return (
            "Transcript not inserted, as requested — and it could not be saved to the "
            "history. See the log file."
        )
    return "Transcript not inserted, as requested — the history is off, so it was discarded."


def assistant_failure_message(exc: BaseException, secrets: tuple[str, ...] = ()) -> str:
    """What to show when the assistant could not clean up a finished dictation.

    The Assistant page's "Test connection" has translated transport failures
    into one actionable sentence since it existed, but this — the path that
    fires after a *real* dictation — still put the raw exception in the
    notification: `requests` renders an endpoint that is simply not running as
    its whole transport chain ("HTTPSConnectionPool(host='localhost',
    port=11434): Max retries exceeded with url: … NewConnectionError(…)"), a
    stack-trace fragment where a next step belongs, in the one place the user
    is not sitting in the settings window looking for it.

    The app's own wording (`AssistantError`, e.g. a base_url the config check
    rejected) and an HTTP status from raise_for_status pass through —
    describe_error only rewrites the transport failures, and takes `secrets`
    (`assistant.secrets`) out of everything else.

    Always closes on the transcript, which is never lost to an assistant
    failure: the take goes on with the unrefined one. Not on where that ends
    up, which is open at this point — the cursor, the clipboard, only the
    history, or nowhere, when the replacement rules delete all of it.
    """
    reason = str(netutil.describe_error(exc, secrets)).strip()
    # The translated sentences end in a full stop; a passed-through exception
    # message (or a bare class name) does not, and would run straight into the
    # next sentence.
    if reason and reason[-1] not in ".!?":
        reason += "."
    return f"Assistant failed: {reason} Continuing with the raw transcript."
