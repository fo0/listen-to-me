"""Insert text at the current cursor position of the focused window."""

from __future__ import annotations

import logging
import sys
import time
from typing import TYPE_CHECKING

from .choices import clipboard_copy_mode
from .foreground import NoTextFrontError, require_text_front

if TYPE_CHECKING:
    from .config import Config

log = logging.getLogger(__name__)

# Windows virtual-key codes of the keys that turn a typed character into a
# chord/shortcut when physically held: Shift, Ctrl, Alt, LWin, RWin.
_WIN32_MODIFIER_VKS = (0x10, 0x11, 0x12, 0x5B, 0x5C)

# How often wait_for_quiet_modifiers() re-polls the physical modifier state.
_SETTLE_POLL_S = 0.01
# How long a finished transcript waits for the stop-hotkey chord to be let go
# before Ctrl+V / simulated typing is refused. Releasing a chord takes tens of
# milliseconds; a modifier held for seconds means the user is doing something
# else with the keyboard, and a chord sent into that fires whatever shortcut
# it completes there.
_INSERT_SETTLE_TIMEOUT_S = 2.0

# How long the transcript stays on the clipboard after Ctrl+V went out, before
# the previous content is put back. There is no way to observe that the target
# has serviced WM_PASTE — a local text field reads the clipboard within a few
# milliseconds, but an RDP/Citrix session or a busy Electron app can take
# noticeably longer, and one that reads *after* the restore pastes the old
# clipboard content where the dictation should have gone. Half a second is the
# cheap half of that trade: the clipboard belongs to the transcript a little
# longer, and every realistic target has read it by then.
_PASTE_READ_WINDOW_S = 0.5


def drop_final_period(text: str) -> str:
    """`text` without the one period it ends with, if it ends with one.

    Whisper closes every transcript as a sentence, which is right for a
    paragraph and wrong for what is typed into a chat box or a search field.
    Only a single final "." goes: an ellipsis ("..." or "…") is a statement
    of its own, and "?" / "!" carry meaning a period does not. Trailing
    whitespace is kept where it was. A text that would be left with nothing
    is returned unchanged — a lone "." is not worth inserting nothing for.
    """
    body = text.rstrip()
    if not body.endswith(".") or body.endswith("..") or not body[:-1].strip():
        return text
    return body[:-1] + text[len(body):]


class ModifierHeldError(RuntimeError):
    """Raised by the insertion paths when a modifier key stayed physically held
    past the settle timeout, so no chord or keystroke was sent. The transcript
    is on the clipboard (paste mode) or still in the caller's hands (type
    mode); ``App._insert_transcript`` turns this into the forced "press Ctrl+V /
    see History" notification."""


def sanitize_typed_text(text: str) -> str:
    """Reduce `text` to plain typeable characters.

    Every whitespace run (including newlines and tabs) becomes a single space
    and all other non-printable characters are dropped, so simulated typing can
    only ever produce visible text — never an Enter (which could submit a chat
    message or form) or a Tab (which could move the focus away mid-dictation).
    """
    cleaned = "".join(ch if ch.isprintable() else " " for ch in text)
    return " ".join(cleaned.split())


def _clip_text_equal(stored: str | None, text: str) -> bool:
    """Whether a clipboard read-back matches `text`.

    Windows hands back \\r\\n for the \\n that went in — compare normalized.
    """
    return (stored or "").replace("\r\n", "\n") == text.replace("\r\n", "\n")


def held_keys(vks) -> set[int] | None:
    """Those of the Windows virtual keys `vks` that are down right now, or None
    where the keyboard cannot be polled (off Windows, or the call failed)."""
    if sys.platform != "win32":
        return None
    try:
        import ctypes

        user32 = ctypes.windll.user32
        return {vk for vk in vks if user32.GetAsyncKeyState(vk) & 0x8000}
    except Exception:
        log.debug("key state poll failed", exc_info=True)
        return None


def modifiers_down() -> bool:
    """Best-effort check whether a modifier key is physically held right now.

    Used to pause simulated typing so an injected character can never combine
    with a held Ctrl/Alt/Shift/Win into an accidental shortcut (e.g. the user
    still holding the recording hotkey chord). Only Windows offers a cheap
    poll (GetAsyncKeyState); elsewhere this returns False and the hold-mode
    gate in app._live_typing_gate() is the protection instead.
    """
    return bool(held_keys(_WIN32_MODIFIER_VKS))


def wait_for_quiet_modifiers(timeout: float, poll: float = _SETTLE_POLL_S) -> bool:
    """Block until no modifier key is physically held, or `timeout` passes.
    True when the keyboard went quiet, False when it timed out.

    Shared by every injection that sends a chord into the *shared* keyboard
    state: Ctrl+V for a paste, simulated typing, and the mute keybinds of
    ``integrations.py``. Whatever the user still holds — typically the
    recording hotkey that just started or stopped the take — is part of the
    combination the focused application sees, so a chord sent underneath it
    is a different chord (Ctrl+Alt+V instead of Ctrl+V), and typed text turns
    into shortcuts. Waiting the few dozen milliseconds it takes to lift a
    finger is what makes the difference; the ceiling keeps a caller from
    hanging on a key held for other reasons.

    AutoHotkey solves the same problem by releasing held modifiers itself and
    pressing them back afterwards. Not here: a hold-mode recording hotkey
    would read its own modifier going up as "the user let go" and stop the
    recording (see ``integrations.py``).

    Off Windows ``modifiers_down()`` can't poll the physical state and reports
    False, so this returns at once — behaviour there is unchanged.
    """
    deadline = time.monotonic() + timeout
    while modifiers_down():
        if time.monotonic() >= deadline:
            return False
        time.sleep(poll)
    return True


def _typist():
    """What types plain characters into the focused window. Not pynput on
    Windows, where Caps Lock and dead keys would change them (`unicode_input`).

    One for a whole text elsewhere, never one per word: a new Controller is a
    new connection on X11 and reads the keyboard layout again on macOS."""
    if sys.platform == "win32":
        from .unicode_input import type_text

        return type_text
    from pynput.keyboard import Controller

    return Controller().type


# Why typing stopped, as a message to the user puts it.
_MODIFIER_HELD = "A modifier key was held down"
_REFUSED = "Windows took no typing: the lock screen or a prompt had the keyboard"
_FAILED = "The text could not be typed"


class Injector:
    # What made type_plain() stop short the last time.
    blocked_by = _MODIFIER_HELD

    def __init__(self, cfg: Config):
        self.cfg = cfg

    def clipboard_mode(self) -> str:
        """The configured clipboard policy: "off", "on_failure" or "always"."""
        return clipboard_copy_mode(self.cfg["clipboard_copy"])

    def trailing_space(self, pasted: str = "") -> str:
        """" " when `append_space` is on, else "" — what goes in after a
        transcript so the next dictation into the same field does not stick to
        it. None after a `pasted` text that ends in a line break: the next line
        would start with it. `is True`, not truthiness: the key's default is a
        bool, so the config's type guard already repairs a hand-edited value, and
        anything that still is not exactly True must not add text nobody asked
        for."""
        return " " if self.cfg["append_space"] is True and not pasted.endswith("\n") else ""

    def cursor_text(self, text: str) -> str:
        """`text` as it goes to the cursor: without its final period when
        `drop_final_period` is on. `is True` for the reason `trailing_space`
        gives. The history and every recovery copy keep the transcript as it
        was recognised — only the insertion is shaped for the target field."""
        if self.cfg["drop_final_period"] is True:
            return drop_final_period(text)
        return text

    def insert(self, text: str) -> bool:
        """Insert `text` at the cursor of whatever window has focus.

        Paste mode falls back to simulated typing when the clipboard can't be
        used (no clipboard backend on this platform, or another application
        holding it open): the transcript already exists at that point, so
        dropping it because a clipboard write failed would be the worst
        possible outcome. Only a failure of both paths propagates; typing
        fails, too, when Windows took none of the characters.

        Returns whether the transcript is on the clipboard afterwards — either
        because paste mode left it there or because `clipboard_copy = "always"`
        put it there on purpose.

        Raises ``ModifierHeldError`` when a modifier key stayed physically held
        past the settle timeout on either path: the chord or keystrokes were
        not sent, and typing is no fallback for that (it would run into the
        same held key). The caller reports where the text can be recovered.
        ``NoTextFrontError`` likewise, for a paste with the taskbar in front.
        """
        if not text:
            return False
        keep = self.clipboard_mode() == "always"
        mode = self.cfg["injection_mode"]
        # Only what reaches the cursor carries the space; the clipboard copy
        # below and every recovery copy the caller makes keep the transcript
        # as it is. A kept paste is the one exception — that clipboard holds
        # exactly what was pasted, so pasting it again spaces the same way.
        suffix = self.trailing_space()
        # The final period goes the same way: only the insertion loses it.
        shown = self.cursor_text(text)
        on_clipboard = False
        if mode == "type":
            self._type(shown, suffix)
        else:
            try:
                on_clipboard = self._paste(shown + self.trailing_space(shown), keep=keep)
            except (ModifierHeldError, NoTextFrontError):
                raise
            except Exception:
                log.exception("clipboard paste failed — falling back to typing")
                self._type(shown, suffix)
                mode = "type (clipboard unavailable)"
        if keep and not on_clipboard:
            # Typing mode, or a paste that fell back to it: the option promises
            # the clipboard copy independently of how the text got inserted.
            on_clipboard = self.copy_to_clipboard(text)
        log.info(
            "inserted %d chars via %s%s",
            len(text),
            mode,
            " (kept on the clipboard)" if on_clipboard else "",
        )
        return on_clipboard

    def copy_to_clipboard(self, text: str) -> bool:
        """Put `text` on the clipboard and confirm it arrived; True when it did.

        The worker-thread twin of `qtutil.copy_to_clipboard`: this runs on the
        processing thread, so it must never touch Qt — pyperclip only, no
        QApplication fallback. The write is read back because a successful
        `copy()` only means the call returned: another application can own or
        overwrite the clipboard in the same moment, and a clipboard that
        silently didn't take the transcript is exactly the failure this option
        exists to prevent — the caller tells the user which it was.
        """
        if not text:
            return False
        try:
            import pyperclip

            pyperclip.copy(text)
            stored = pyperclip.paste()
        except Exception:
            log.exception("could not copy the transcript to the clipboard")
            return False
        if not _clip_text_equal(stored, text):
            log.warning("the clipboard did not take the transcript (%d chars)", len(text))
            return False
        return True

    def clipboard_has(self, text: str) -> bool:
        """Whether `text`, or what `insert` made of it, is on the clipboard —
        reads only, so it is no breach of `clipboard_copy = "off"`: a paste
        that failed half-way leaves the transcript there under every policy
        unless there was old content to restore. False when unreadable."""
        try:
            import pyperclip

            stored = pyperclip.paste()
        except Exception:
            log.debug("could not read the clipboard", exc_info=True)
            return False
        pasted = self.cursor_text(text)
        pasted += self.trailing_space(pasted)
        return _clip_text_equal(stored, text) or _clip_text_equal(stored, pasted)

    def _type(self, text: str, suffix: str = "") -> None:
        # Typed under a held Ctrl/Alt/Win every character is a shortcut in the
        # focused window; the live-typing path (type_plain) pauses for the same
        # reason. Refusing is the only safe outcome once the wait runs out.
        if not wait_for_quiet_modifiers(_INSERT_SETTLE_TIMEOUT_S):
            log.warning(
                "modifier key still held after %.1fs — %d chars not typed",
                _INSERT_SETTLE_TIMEOUT_S, len(text),
            )
            raise ModifierHeldError("a modifier key was held down")
        # pynput maps \n and \t to real Enter/Tab presses — in a chat box or a
        # terminal that submits instead of typing (`unicode_input` sends them
        # as characters, which is no better there). Whisper output is flat, but
        # assistant output arrives verbatim, so every simulated-typing path
        # gets the sanitized text; pasting is unaffected (a pasted newline
        # presses no key). The trailing space goes on after sanitizing, which
        # would otherwise strip it as trailing whitespace.
        typed = sanitize_typed_text(text) + suffix
        if typed and _typist()(typed) == len(typed):
            # Windows refused every character (off Windows nothing is counted).
            raise RuntimeError(_REFUSED)

    def type_plain(self, text: str) -> str:
        """Type already-sanitized plain text word by word, re-checking the
        physical modifier state between words. Stops as soon as a modifier is
        held, Windows takes no typing or typing raises, and returns the untyped
        remainder ("" when everything went out) — the caller retries later, and
        `blocked_by` says what it was. This is the only insertion path live
        typing uses: no clipboard, no chords, only printable characters.
        """
        if not text:
            return ""
        type_text = None  # not before the first word: the caller may be polling
        words = text.split(" ")
        for i, word in enumerate(words):
            if modifiers_down():
                rest = " ".join(words[i:])
                log.info("typing paused (%d chars pending) — modifier key held", len(rest))
                self.blocked_by = _MODIFIER_HELD
                return rest
            chunk = word + (" " if i < len(words) - 1 else "")
            try:
                type_text = type_text or _typist()
                refused = bool(chunk) and type_text(chunk) == len(chunk)
            except Exception:
                rest = " ".join(words[i:])
                log.exception("typing failed (%d chars pending)", len(rest))
                self.blocked_by = _FAILED
                return rest
            if refused:
                self.blocked_by = _REFUSED  # logged with the error code there
                return " ".join(words[i:])
        return ""

    def type_plain_blocking(self, text: str, timeout: float = 10.0) -> str:
        """type_plain(), but wait for held modifiers to be released, or for a
        prompt to give the keyboard back — used for the final flush after a
        recording, where the user may still hold the stop-hotkey chord for a
        moment. Gives up after `timeout` seconds, or at once when typing raised,
        and returns the untyped remainder: typing despite a held modifier could
        fire shortcuts in whatever has focus by then (a modifier held that
        long means the user is doing something else entirely), so the caller
        reports the loss instead — the transcript is already in the history.
        """
        deadline = time.monotonic() + timeout
        rest = text
        while rest:
            rest = self.type_plain(rest)
            if not rest:
                return ""
            if self.blocked_by == _FAILED:
                return rest
            if time.monotonic() >= deadline:
                log.warning(
                    "%d chars left untyped after %.0fs — %s", len(rest), timeout, self.blocked_by
                )
                return rest
            time.sleep(0.05)
        return ""

    def _paste(self, text: str, keep: bool = False) -> bool:
        """Copy the text, send Ctrl+V, restore the previous clipboard content.

        Returns whether the transcript is still on the clipboard when this
        returns. `keep` (clipboard_copy = "always") suppresses the restore:
        putting the old content back would undo exactly what that option
        promises, so the two settings must not fight over the clipboard.
        """
        import pyperclip
        from pynput.keyboard import Controller, Key

        from .unicode_input import keyboard_refused

        previous = None
        if self.cfg["restore_clipboard"] and not keep:
            try:
                previous = pyperclip.paste()
            except Exception:
                previous = None

        def give_up() -> None:
            """Before raising: nothing was pasted."""
            if previous is not None and self.clipboard_mode() == "off":
                # "off" promises that dictated text never lingers on the
                # clipboard: put the old content back exactly as a completed
                # paste would have. Every other policy leaves the transcript
                # there — it is the recovery the caller points the user at.
                try:
                    pyperclip.copy(previous)
                except Exception:
                    log.debug("could not restore clipboard", exc_info=True)

        pyperclip.copy(text)
        time.sleep(0.15)  # give the clipboard time to settle

        # The chord goes into the shared keyboard state: with the stop hotkey
        # still held, Ctrl+V arrives as Ctrl+Alt+V (or whatever the hotkey
        # adds) and pastes nothing — or triggers something else. Every other
        # injection path already waits for the keys to be let go; this one
        # sent the chord blind.
        if not wait_for_quiet_modifiers(_INSERT_SETTLE_TIMEOUT_S):
            log.warning(
                "modifier key still held after %.1fs — Ctrl+V not sent, the "
                "transcript stays on the clipboard",
                _INSERT_SETTLE_TIMEOUT_S,
            )
            give_up()
            raise ModifierHeldError("a modifier key was held down")

        # Behind the lock screen or a UAC prompt the chord goes nowhere, and
        # what follows would put the old clipboard back over the transcript.
        # insert() then tries to type: the prompt may be gone by now.
        if keyboard_refused():
            give_up()
            raise RuntimeError(_REFUSED)
        try:
            require_text_front()
        except NoTextFrontError:
            give_up()
            raise

        keyboard = Controller()
        modifier = Key.cmd if sys.platform == "darwin" else Key.ctrl
        with keyboard.pressed(modifier):
            keyboard.press("v")
            keyboard.release("v")

        time.sleep(_PASTE_READ_WINDOW_S)  # let the target read the clipboard first
        if previous:
            try:
                still_ours = _clip_text_equal(pyperclip.paste(), text)
            except Exception:
                log.debug("clipboard read-back failed", exc_info=True)
                return False
            if not still_ours:
                # Another application grabbed the clipboard meanwhile — it
                # owns it now; restoring would clobber a copy the user made.
                return False
            try:
                # Restore only while the clipboard still holds our transcript.
                pyperclip.copy(previous)
            except Exception:
                # The read-back above proved the transcript IS still there —
                # a failed restore must not hide that recovery from the user.
                log.debug("could not restore clipboard", exc_info=True)
                return True
            # The one line that says the window was closed. "It pasted the
            # wrong text" is otherwise indistinguishable from a target that
            # ignored Ctrl+V, and this is the only place that knows a restore
            # happened and how long the target had before it.
            log.debug(
                "restored the previous clipboard %.1fs after Ctrl+V", _PASTE_READ_WINDOW_S
            )
            return False
        if previous == "" and self.clipboard_mode() != "always":
            # Restore was configured but the old content was non-text
            # (pyperclip reads images/files as ""), so there is nothing to put
            # back — yet the transcript must not be what stays behind, so
            # scrub it like the restore would have. Only while the clipboard is
            # still ours, same as the restore branch above.
            #
            # "off" promises dictated text never lingers at all; "on_failure"
            # promises it only when the insertion failed (config.py, and the
            # README settings table) — and Ctrl+V went out above, so this is
            # the success path for both. Leaving the transcript here made the
            # outcome depend on whether the previous clipboard happened to be
            # text: a non-empty one is restored two branches up under exactly
            # the same settings. "always" is the one mode that wants it kept,
            # and it never reaches this branch — it arrives as `keep`, which
            # leaves `previous` at None — so the guard is belt and braces.
            try:
                still_ours = _clip_text_equal(pyperclip.paste(), text)
            except Exception:
                log.debug("clipboard read-back failed", exc_info=True)
                return False
            if not still_ours:
                return False
            try:
                pyperclip.copy("")
            except Exception:
                log.debug("could not clear the clipboard", exc_info=True)
                return True  # scrub failed — the transcript is still there
            # The sibling of the restore branch's line, and it earns its place
            # for the same reason: this is now the default mode's success path,
            # so "my clipboard is empty after dictating" has to be answerable
            # from the log the user is told to send.
            log.debug(
                "cleared the transcript off the clipboard %.1fs after Ctrl+V "
                "— the previous content was not text",
                _PASTE_READ_WINDOW_S,
            )
            return False
        # No restore (keep requested, restoring disabled, or the read-back of
        # the old content failed): read the write back before the caller
        # promises a working Ctrl+V.
        try:
            return _clip_text_equal(pyperclip.paste(), text)
        except Exception:
            log.debug("clipboard read-back failed", exc_info=True)
            return False
