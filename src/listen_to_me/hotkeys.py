"""Global hotkey registration via pynput.

Two modes:
- "toggle": the classic behaviour — the combo fires once per press. A
            modifier-only combo (Ctrl+Alt) fires on its release instead, and
            only if no other key went down meanwhile: otherwise every
            Ctrl+Alt+X shortcut would start or stop a take unnoticed.
- "hold":   true push-to-talk — on_press fires when the full combo goes down,
            on_release fires as soon as any key of the combo comes back up. A
            modifier-only combo that turns out to be the start of a shortcut
            (Ctrl+Alt+X) reports on_shortcut instead of the release.

A combo is complete as soon as its own keys are down, whatever else is held.
With two hotkeys that is ambiguous when one contains the other (Ctrl+Alt+Space
and Ctrl+Alt+Shift+Space): the larger one wins, see Hotkeys.register.
"""

from __future__ import annotations

import logging
import sys
import threading
import time
from collections.abc import Callable

from .injector import held_keys

log = logging.getLogger(__name__)

# X11 key auto-repeat delivers release+press pairs while a key is held. A
# release only counts as a real release if the key is not pressed again
# within this window (Windows/macOS repeats send no release, so the tiny
# extra latency there is the only cost).
_RELEASE_DEBOUNCE_S = 0.05
# How old a tracked key must be before Windows is asked whether it is still
# down (see Hotkeys._forget_released). A listener runs a moment behind the
# keyboard, so a key of the combination just tapped may be up already.
_RECHECK_AFTER_S = 1.0
# Where nobody can be asked, a held key shows that it is down by repeating. The
# wait before its first repeat is the long one: a fraction of a second unless
# the user slowed it down (see Hotkeys.held).
_REPEATS_WITHIN_S = 2.0
# How long a hold-mode press of modifiers alone can turn out to be the start of
# a shortcut. Later, a stray key must not cost what was dictated so far.
_SHORTCUT_WITHIN_S = 3.0
# What X11 calls the left and the right Alt while Shift is down (Meta_L, Meta_R).
_X11_META_VKS = (0xFFE7, 0xFFE8)


def _modifier_keys(keyboard) -> set:
    """Ctrl/Alt/Shift/Cmd in every variant this pynput version knows."""
    return {
        key
        for name in (
            "ctrl", "ctrl_l", "ctrl_r",
            "alt", "alt_l", "alt_r", "alt_gr",
            "shift", "shift_l", "shift_r",
            "cmd", "cmd_l", "cmd_r",
        )
        if (key := getattr(keyboard.Key, name, None)) is not None
    }


def _chord_keys(combo: str) -> list:
    """The keys of a combination in the order they are pressed, named the way a
    listener reports them: the left and right Ctrl/Alt/Shift/Win both arrive as
    the plain modifier (pynput's canonical()). Raises like HotKey.parse."""
    from pynput import keyboard

    plain = {}
    for name in ("ctrl", "alt", "shift", "cmd"):
        for side in ("_l", "_r"):
            key = getattr(keyboard.Key, name + side, None)
            if key is not None:
                plain[key.value.vk] = getattr(keyboard.Key, name)
    return [
        key if getattr(key, "vk", None) is None else plain.get(key.vk, key)
        for key in keyboard.HotKey.parse(combo)
    ]


def _name_alt_under_shift(listener, alt) -> None:
    """Have `listener` report an Alt pressed or let go while Shift is down as
    `alt`. On X11 it is another symbol then, which pynput matches to no "<alt>":
    with a push-to-mute keybind like Shift+F8, whose Shift the app holds during
    the take, a hotkey with Alt could not stop that take any more."""
    canonical = listener.canonical
    listener.canonical = (
        lambda key: alt if getattr(key, "vk", None) in _X11_META_VKS else canonical(key)
    )


class Hotkeys:
    def __init__(
        self,
        on_press: Callable[[], None],
        on_release: Callable[[], None] | None = None,
        app_holds: Callable[[set], bool] = lambda keys: False,
        mutes: bool = False,
        on_shortcut: Callable[[], None] | None = None,
    ):
        """`app_holds` tells whether the app itself has these keys down for a
        mute target, `mutes` whether it does that during this source's takes.
        `on_shortcut` takes back a hold-mode press, see _modifiers_press."""
        self._on_press = on_press
        self._on_release = on_release or (lambda: None)
        self._on_shortcut = on_shortcut or (lambda: None)
        self._app_holds, self._mutes = app_holds, mutes
        self._listener = None
        self._combo: set = set()
        # Which of them are down: key → (virtual key, when it was last pressed).
        self._pressed: dict = {}
        self._active = False
        # The keys that tell the larger of two overlapping hotkeys from the
        # smaller one (empty: this one overlaps with no other), which of them
        # are down, and whether the press now running was left to the other
        # hotkey (see register) or to a shortcut (see _modifiers_press).
        self._extra: set = set()
        self._extra_down: dict = {}
        self._yielded = False
        self._hold = False
        # Modifier-only hold: until when another key makes it a shortcut.
        self._shortcut_until = 0.0
        # Modifier-only toggle: armed while the combo is fully down, spoiled by
        # any other key pressed before every combo key is up again.
        self._armed = self._spoiled = False
        self._release_timer: threading.Timer | None = None
        # Guards the hold-mode and modifier-only state above, touched by the
        # pynput listener thread, the debounce Timer thread and stop().
        self._lock = threading.Lock()

    def register(self, combo: str, mode: str = "toggle", other: str = "") -> None:
        """(Re-)register the global hotkey, e.g. "<ctrl>+<alt>+<space>".

        `other` is the app's second hotkey, served by its own instance. When
        one contains the other, pressing the larger one completes both and both
        sources would answer, so the larger combination wins: the smaller one
        stays quiet while the extra keys are down (see _others_turn). It
        decides that from the keys it tracked itself — the other listener runs
        on a thread of its own, and asking what that one saw would be a race. A
        smaller combo completed *before* the extra key goes down has fired
        already; nothing can tell it apart from a press of its own.
        """
        from pynput import keyboard

        self.stop()
        combo_keys = set(keyboard.HotKey.parse(combo))  # parse before locking
        extra = self.extra_keys(other, combo) or self.extra_keys(combo, other) or set()
        hold = mode == "hold"
        modifiers_only = combo_keys <= _modifier_keys(keyboard)
        tap = modifiers_only and not hold
        if hold or tap or extra:
            with self._lock:
                self._combo, self._extra, self._hold = combo_keys, extra, hold
                self._pressed = {}
                self._active = False
            if tap:
                handlers = self._tap_press, self._tap_release
            elif modifiers_only:
                handlers = self._modifiers_press, self._handle_release
            else:
                handlers = self._handle_press, self._handle_release
            self._listener = keyboard.Listener(on_press=handlers[0], on_release=handlers[1])
        else:
            self._listener = keyboard.GlobalHotKeys({combo: self._on_press})
        if sys.platform not in ("win32", "darwin"):
            _name_alt_under_shift(self._listener, keyboard.Key.alt)
        self._listener.start()
        log.info("hotkey registered: %s (mode=%s)", combo, mode)

    # ------------------------------------------------- hold-mode tracking

    def held(self, idle: bool = False) -> bool:
        """Whether a hold-mode press is running: its release is still to come,
        and only this listener can report it.

        That release can get lost, and only Windows tells that the key is up.
        Elsewhere a press without a sign of life counts as over once no take
        depends on it (`idle`), so that nobody waits for it forever. During a
        take it does not: a modifier never repeats, nor does any key with the
        auto-repeat switched off, and without its release the take would run on.
        """
        with self._lock:
            self._forget_released()
            if not (self._hold and self._active and not self._yielded):
                return False
            if self._release_timer is not None:
                return True  # between the two halves of an X11 repeat
            if self._pressed.keys() != self._combo:
                return False
            latest = max(since for _vk, since in self._pressed.values())
            return not idle or time.monotonic() - latest <= _REPEATS_WITHIN_S

    def _canonical(self, key):
        try:
            return self._listener.canonical(key)
        except Exception:
            return key

    def _others_turn(self) -> bool:
        """Whether a completed press belongs to the other source's hotkey: this
        is the smaller one and the extra keys are down, whoever pressed them.

        While the app itself holds them for a mute target they say nothing, but
        a take of the source that mutes is running, and every press is that
        one's: the other source's hotkey ends the take or does nothing. Caller
        holds self._lock."""
        if self._extra and self._app_holds(self._extra):
            return not self._mutes
        return self._extra_down.keys() == self._extra and not self._extra <= self._combo

    @staticmethod
    def _track(keys: set, book: dict, key, name, down: bool) -> None:
        """Enter the event of one of `keys` in `book`. `name` is what the
        combinations call the key; the poll needs the physical one, because the
        plain Shift of pynput is the left one only."""
        if name in keys and down:
            vk = getattr(getattr(key, "value", key), "vk", None)
            book[name] = vk, time.monotonic()
        else:
            book.pop(name, None)

    def _forget_released(self, current=None) -> None:
        """Drop the tracked keys Windows reports as up, except the one whose
        event is being handled (its state may lag behind the event).

        No release arrives while an elevated window or the lock screen has the
        keyboard: Ctrl+Shift+Esc or Win+L left a Shift behind that was never
        let go, and from then on the smaller hotkey made room for the larger
        one on every press. Elsewhere nothing can be polled and nothing is
        dropped. Caller holds self._lock."""
        books = self._pressed, self._extra_down
        before = time.monotonic() - _RECHECK_AFTER_S
        known = [
            (book, name, vk)
            for book in books
            for name, (vk, since) in book.items()
            if vk and name != current and since <= before
        ]
        held = held_keys({vk for _book, _name, vk in known}) if known else None
        if held is not None:
            for book, name, vk in known:
                if vk not in held:
                    del book[name]

    def _modifiers_press(self, key, injected: bool = False) -> None:
        """A press while a hold combo of modifiers alone is registered. Another
        key right after it is the X of Ctrl+Alt+X: the user wanted that
        shortcut and not a take, so the press is taken back and its release
        reports nothing. Not a key of the other hotkey, and none the app sends
        for its mute targets as the take starts: Windows and macOS mark those,
        X11 does not."""
        name = self._canonical(key)
        with self._lock:
            shortcut = (
                self._active
                and not self._yielded
                and name not in self._combo | self._extra
                and not (injected or self._app_holds({name}))
                and time.monotonic() < self._shortcut_until
            )
            self._yielded = self._yielded or shortcut
        if shortcut:
            self._on_shortcut()
        self._handle_press(key, injected)

    def _handle_press(self, key, injected: bool = False) -> None:
        name = self._canonical(key)
        fire = False
        with self._lock:
            self._track(self._extra, self._extra_down, key, name, True)
            if name not in self._combo or self._ignored(injected):
                return
            self._track(self._combo, self._pressed, key, name, True)
            if self._active:
                # An auto-repeat pair: the key is still held. The repeats of
                # one key say nothing about another that came up meanwhile.
                if self._pressed.keys() == self._combo:
                    self._cancel_release_timer()
                return
            self._forget_released(name)
            if self._pressed.keys() == self._combo:
                # A press left to the other hotkey is still this combo's
                # press, only a silent one: otherwise the repeats of a held key
                # would fire it once the extra key is let go first.
                self._active = True
                self._yielded = self._others_turn()
                fire = not self._yielded
                self._shortcut_until = time.monotonic() + _SHORTCUT_WITHIN_S
        if fire:
            self._on_press()

    def _handle_release(self, key, injected: bool = False) -> None:
        name = self._canonical(key)
        with self._lock:
            self._track(self._extra, self._extra_down, key, name, False)
            if name not in self._combo or self._ignored(injected):
                return
            self._track(self._combo, self._pressed, key, name, False)
            # A timer already running belongs to the first key that came up, and
            # the repeats of a key still held must not put it off.
            if self._active and self._release_timer is None:
                self._release_timer = threading.Timer(_RELEASE_DEBOUNCE_S, self._deactivate)
                self._release_timer.daemon = True
                self._release_timer.start()

    def _deactivate(self) -> None:
        fire = False
        with self._lock:
            # Re-check the real key state: if the combo is fully held again by
            # the time the timer fires (auto-repeat re-press, even when delayed
            # past the debounce under load), this was not a genuine release.
            if self._active and self._pressed.keys() != self._combo:
                self._active = False
                fire = self._hold and not self._yielded
            self._release_timer = None
        if fire:
            self._on_release()

    def _ignored(self, injected: bool) -> bool:
        """A toggle combo that overlaps with the other hotkey is tracked here
        like a hold combo, but without the keys the app itself sends, which
        GlobalHotKeys, serving every other toggle combo, ignores too."""
        return injected and not self._hold

    def _tap_press(self, key, injected: bool = False) -> None:
        name = self._canonical(key)
        with self._lock:
            self._track(self._extra, self._extra_down, key, name, True)
            self._forget_released(name)
            if not self._pressed:
                self._spoiled = False  # the release that ends it was missed
            if name in self._combo:
                self._track(self._combo, self._pressed, key, name, True)
                complete = self._pressed.keys() == self._combo
                if complete and self._others_turn():
                    self._spoiled = True  # the other hotkey's press, not ours
                self._armed = complete and not self._spoiled
            elif self._pressed:  # Ctrl+Alt+X: a shortcut sharing the modifiers
                self._armed, self._spoiled = False, True

    def _tap_release(self, key, injected: bool = False) -> None:
        name = self._canonical(key)
        with self._lock:
            self._track(self._extra, self._extra_down, key, name, False)
            if name not in self._combo:
                return
            fire, self._armed = self._armed, False
            self._track(self._combo, self._pressed, key, name, False)
            if not self._pressed:
                self._spoiled = False
        if fire:
            self._on_press()

    def _cancel_release_timer(self) -> None:
        """Cancel a pending release timer. Caller holds self._lock."""
        if self._release_timer is not None:
            self._release_timer.cancel()
            self._release_timer = None

    # ------------------------------------------------------------- misc

    def stop(self) -> None:
        if self._listener is not None:
            try:
                self._listener.stop()
            except Exception:
                log.debug("error stopping hotkey listener", exc_info=True)
            self._listener = None
        with self._lock:
            self._cancel_release_timer()
            self._pressed, self._extra_down = {}, {}
            self._extra = set()
            self._active = self._yielded = self._armed = self._spoiled = False

    @staticmethod
    def validate(combo: str) -> bool:
        from pynput import keyboard

        try:
            keyboard.HotKey.parse(combo)
            return True
        except (ValueError, KeyError):
            return False

    @staticmethod
    def combo_flags(combo: str) -> tuple[bool, bool]:
        """(has_modifier, has_typable) for a hotkey string.

        has_modifier: the combo contains Ctrl/Alt/Shift/Cmd — while such a key
        is physically held, injected characters could form chords.
        has_typable: the combo contains a key that simulated typing itself can
        produce (a plain character key or Space) — in hold mode the listener
        would mistake our injected text for a hotkey release.
        Both drive app._live_typing_gate(); an unparseable combo reports the
        unsafe case so live typing stays off rather than guessing.
        """
        from pynput import keyboard

        try:
            keys = keyboard.HotKey.parse(combo)
        except (ValueError, KeyError):
            return True, True
        modifier_keys = _modifier_keys(keyboard)
        has_modifier = any(key in modifier_keys for key in keys)
        # pynput >= 1.8 parses non-modifier special keys ("<f9>", "<space>") to
        # KeyCode.from_vk(...) instead of Key members, so "is a KeyCode" no
        # longer implies "plain character key". A char-less KeyCode is typable
        # only if its vk is Space's; other vks belonging to Key members
        # (F-keys, arrows, ...) are not. Unknown raw vks ("<66>") stay unsafe —
        # they may denote character keys.
        special_vks = {
            key.value.vk
            for key in keyboard.Key
            if getattr(key.value, "vk", None) is not None
        }
        space_vk = getattr(keyboard.Key.space.value, "vk", None)

        def typable(key) -> bool:
            if key == keyboard.Key.space:  # pynput < 1.8 parses "<space>" to Key.space
                return True
            if not isinstance(key, keyboard.KeyCode):
                return False
            if key.char is not None:
                return True
            if key.vk is None or key.vk == space_vk:
                return True
            return key.vk not in special_vks

        has_typable = any(typable(key) for key in keys)
        return has_modifier, has_typable

    @staticmethod
    def extra_keys(chord: str, combo: str) -> set | None:
        """The keys `chord` adds to `combo`, or None when it does not contain
        all of them (or either side does not parse). A listener only ever looks
        for its own keys, so every chord that contains them completes the combo
        — being equal is just the case with nothing to add."""
        try:
            keys, own = set(_chord_keys(chord)), set(_chord_keys(combo))
        except (ValueError, KeyError):
            return None
        return keys - own if own <= keys else None

    @staticmethod
    def fired_by(combo: str, mode: str, chord: str, platform: str = sys.platform) -> bool:
        """Whether the hotkey `combo`, registered in `mode`, goes off when the
        app itself sends the keys of `chord` (a mute keybind).

        Containing the hotkey is not enough. A toggle combo ignores the keys
        that are marked as synthesized: all of them on Windows and macOS, on
        X11 only the characters, which pynput sends another way than named keys
        (so Ctrl+M is safe there and Ctrl+Space is not). Hold mode and
        modifier-only combos take them for typed ones everywhere; a
        modifier-only combo then goes off only when no other key follows its
        own (see _tap_press), so Ctrl+Shift+M does not set off Ctrl+Shift.
        """
        from pynput import keyboard

        if Hotkeys.extra_keys(chord, combo) is None:
            return False
        own = set(_chord_keys(combo))
        if mode == "hold":
            return True
        if own <= _modifier_keys(keyboard):
            keys = _chord_keys(chord)
            return own.issuperset(keys[min(map(keys.index, own)) :])
        characters = any(getattr(key, "char", None) for key in own)
        return platform not in ("win32", "darwin") and not characters

    @staticmethod
    def equal(combo_a: str, combo_b: str) -> bool:
        """Whether two hotkey strings denote the same combination, ignoring token
        order (so "<alt>+<ctrl>+m" == "<ctrl>+<alt>+m"). Falls back to a
        normalized string compare if either side doesn't parse."""
        from pynput import keyboard

        try:
            return set(keyboard.HotKey.parse(combo_a)) == set(keyboard.HotKey.parse(combo_b))
        except (ValueError, KeyError):
            return combo_a.strip().lower() == combo_b.strip().lower()
