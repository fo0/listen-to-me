"""Key naming: Qt key code → pynput token for the hotkey capture dialog, pynput
combo → human key caps for everything that shows a hotkey to the user (Home
page, tray, floating icon, hotkey fields), and what the user types → combo.

Kept apart from widgets.py (which needs QtWidgets/QtGui) so this pure mapping
imports only QtCore — it stays unit-testable on a headless machine.
"""

from __future__ import annotations

import re

from PySide6.QtCore import Qt

# pynput modifier tokens, in the canonical order used to render a combo.
MOD_ORDER = ["<ctrl>", "<alt>", "<shift>", "<cmd>"]

# The physical modifier keys, mapped to their pynput token. The Windows/Super
# key arrives as Qt.Key_Meta and is pynput's <cmd>; AltGr counts as <alt>, but
# no hotkey hears it as one: the key picker refuses it (`widgets._alt_gr_down`).
MODIFIER_KEY_TOKENS = {
    int(Qt.Key.Key_Control): "<ctrl>",
    int(Qt.Key.Key_Alt): "<alt>",
    int(Qt.Key.Key_AltGr): "<alt>",
    int(Qt.Key.Key_Shift): "<shift>",
    int(Qt.Key.Key_Meta): "<cmd>",
    int(Qt.Key.Key_Super_L): "<cmd>",
    int(Qt.Key.Key_Super_R): "<cmd>",
}

# Named (non-printable) keys → pynput token.
_NAMED_KEYS = {
    int(Qt.Key.Key_Space): "<space>",
    int(Qt.Key.Key_Return): "<enter>",
    int(Qt.Key.Key_Enter): "<enter>",
    int(Qt.Key.Key_Tab): "<tab>",
    int(Qt.Key.Key_Backspace): "<backspace>",
    int(Qt.Key.Key_Delete): "<delete>",
    int(Qt.Key.Key_Insert): "<insert>",
    int(Qt.Key.Key_Home): "<home>",
    int(Qt.Key.Key_End): "<end>",
    int(Qt.Key.Key_PageUp): "<page_up>",
    int(Qt.Key.Key_PageDown): "<page_down>",
    int(Qt.Key.Key_Up): "<up>",
    int(Qt.Key.Key_Down): "<down>",
    int(Qt.Key.Key_Left): "<left>",
    int(Qt.Key.Key_Right): "<right>",
    int(Qt.Key.Key_Pause): "<pause>",
    int(Qt.Key.Key_Print): "<print_screen>",
    int(Qt.Key.Key_ScrollLock): "<scroll_lock>",
    int(Qt.Key.Key_NumLock): "<num_lock>",
    int(Qt.Key.Key_CapsLock): "<caps_lock>",
    int(Qt.Key.Key_Menu): "<menu>",
}

# Printable punctuation keys → the literal character pynput expects.
_PUNCT_KEYS = {
    int(Qt.Key.Key_Comma): ",",
    int(Qt.Key.Key_Period): ".",
    int(Qt.Key.Key_Minus): "-",
    int(Qt.Key.Key_Plus): "+",
    int(Qt.Key.Key_Equal): "=",
    int(Qt.Key.Key_Slash): "/",
    int(Qt.Key.Key_Backslash): "\\",
    int(Qt.Key.Key_Semicolon): ";",
    int(Qt.Key.Key_Apostrophe): "'",
    int(Qt.Key.Key_QuoteLeft): "`",
    int(Qt.Key.Key_BracketLeft): "[",
    int(Qt.Key.Key_BracketRight): "]",
    int(Qt.Key.Key_NumberSign): "#",
    int(Qt.Key.Key_Less): "<",
}

_F1 = int(Qt.Key.Key_F1)
_F35 = int(Qt.Key.Key_F35)
_A, _Z = int(Qt.Key.Key_A), int(Qt.Key.Key_Z)
_0, _9 = int(Qt.Key.Key_0), int(Qt.Key.Key_9)

# Non-text keys that are safe to bind on their own (they don't fire during
# ordinary typing or text editing, unlike letters/digits/space/arrows/etc.).
_STANDALONE_OK = {"<pause>", "<print_screen>", "<scroll_lock>", "<menu>"}


def key_token(key: int, text: str = "") -> str | None:
    """Map a Qt key code (+ optional event text) to a pynput key token, or None
    if the key can't be used in a hotkey."""
    key = int(key)
    if key in _NAMED_KEYS:
        return _NAMED_KEYS[key]
    if key in _PUNCT_KEYS:
        return _PUNCT_KEYS[key]
    if _F1 <= key <= _F35:
        # pynput's Key enum only defines f1..f20.
        n = key - _F1 + 1
        return f"<f{n}>" if 1 <= n <= 20 else None
    if _A <= key <= _Z:
        return chr(ord("a") + (key - _A))
    if _0 <= key <= _9:
        return chr(ord("0") + (key - _0))
    # Fallback for layout-specific printable keys not in the tables above.
    if text and len(text) == 1 and text.isprintable() and not text.isspace():
        return text.lower()
    return None


def is_function_key(token: str) -> bool:
    return token.startswith("<f") and token[2:-1].isdigit()


def allowed_standalone(token: str) -> bool:
    """Whether `token` is safe to bind without any modifier."""
    return is_function_key(token) or token in _STANDALONE_OK


def combo_tokens(combo: str) -> tuple[set[str], set[str]]:
    """The modifiers and the other keys of a pynput combo, spelled the way
    MODIFIER_KEY_TOKENS and `key_token` name a pressed key: the left and right
    variant of a modifier ("<ctrl_l>", "<alt_gr>") counts as the plain one."""
    modifiers: set[str] = set()
    keys: set[str] = set()
    # "<ctrl>++" is Ctrl+Plus, see pretty_keys.
    for part in str(combo or "").lower().replace("++", "+<plus>").split("+"):
        plain = f"<{part[1:-1].split('_')[0]}>"
        if plain in MOD_ORDER:
            modifiers.add(plain)
        elif part:
            keys.add("+" if part == "<plus>" else part)
    return modifiers, keys


# pynput token → the label shown on a key cap / in a status line.
_PRETTY_KEYS = {
    "ctrl": "Ctrl",
    "ctrl_l": "Ctrl",
    "ctrl_r": "Ctrl",
    "alt": "Alt",
    "alt_l": "Alt",
    "alt_r": "Alt",
    "alt_gr": "AltGr",
    "shift": "Shift",
    "shift_l": "Shift",
    "shift_r": "Shift",
    "cmd": "Win",
    "cmd_l": "Win",
    "cmd_r": "Win",
    "space": "Space",
    "enter": "Enter",
    "tab": "Tab",
    "esc": "Esc",
    "backspace": "Backspace",
    "caps_lock": "Caps",
    # The remaining named-key tokens — the caps/underscore fallback below
    # would render these as "UP", "Page_up" or "Print_screen", and the four
    # standalone-safe PTT keys (Pause/PrtScr/ScrLk/Menu) are exactly the ones
    # a user is most likely to see on the Home page, tray and overlay.
    "up": "Up",
    "down": "Down",
    "left": "Left",
    "right": "Right",
    "home": "Home",
    "end": "End",
    "page_up": "PgUp",
    "page_down": "PgDn",
    "delete": "Del",
    "insert": "Ins",
    "print_screen": "PrtScr",
    "scroll_lock": "ScrLk",
    "num_lock": "NumLk",
    "pause": "Pause",
    "menu": "Menu",
}

# What a person types for a key → its pynput token: the labels above (the plain
# variant of a modifier comes first and wins) and other common spellings.
_TYPED_KEYS = {
    **{label.lower(): f"<{name}>" for name, label in reversed(_PRETTY_KEYS.items())},
    "control": "<ctrl>",
    "windows": "<cmd>",
    "super": "<cmd>",
    "escape": "<esc>",
    "return": "<enter>",
    "pageup": "<page_up>",
    "pagedown": "<page_down>",
    "print": "<print_screen>",
    "plus": "+",
}


def _split_combo(combo: str) -> list[str]:
    """The keys of a combination, stripped. A "+" where a key has to start is
    the plus key itself ("<ctrl>++" = Ctrl+Plus), as in pynput's own parser; a
    combination that ends on its separator ends with an empty key."""
    parts = [""]
    for char in combo:
        if char == "+" and parts[-1].strip():
            parts.append("")
        else:
            parts[-1] += char
    return [part.strip() for part in parts]


def pretty_keys(combo: str) -> list[str]:
    """Human key-cap labels for a pynput combo ("<ctrl>+<alt>+<space>" →
    ["Ctrl", "Alt", "Space"]). Unknown tokens pass through readably."""
    combo = str(combo)
    if not combo.strip():
        return []
    caps: list[str] = []
    for token in _split_combo(combo):
        if token.startswith("<") and token.endswith(">"):
            token = token[1:-1].strip()
            if token.isdecimal():  # a virtual key code; "65" alone reads as the keys 6 and 5
                token = f"key {token}"
        if not token:
            continue
        cap = token.upper() if len(token) <= 3 else token.capitalize()
        # "ß" has no capital of its own: "SS" is no key.
        cap = cap if cap.lower() == token.lower() else token
        caps.append(_PRETTY_KEYS.get(token.lower(), cap))
    return caps or [str(combo)]


def parse_keys(text: str) -> str:
    """The stored (pynput) spelling of a combination as a person reads or types
    it: "Ctrl + Alt + Space" → "<ctrl>+<alt>+<space>". The inverse of
    `pretty_keys`; a stored spelling comes back as it is. What names no key
    stays in the result in a form `Hotkeys.validate` refuses."""
    text = str(text or "").strip()
    return "+".join(map(_typed_token, _split_combo(text))) if text else ""


def _typed_token(word: str) -> str:
    lower = word.lower()
    if len(lower) <= 1 or (word.startswith("<") and word.endswith(">")):
        return word if len(word) > 1 else lower
    name = "_".join(lower.split())
    if name in _TYPED_KEYS:
        return _TYPED_KEYS[name]
    if code := re.fullmatch(r"key_(\d+)", name):
        return f"<{code[1]}>"
    # pynput knows more names than the table (F-keys, "media_next") and refuses
    # the rest. Never a number in brackets: that would be a key code.
    return f"<{name}>" if name.isascii() and name.isidentifier() else lower


def readable_keys(combo: str) -> str:
    """`combo` the way a hotkey field shows it ("Ctrl + Alt + Space"), or as it
    is when that would read back as something else: a broken value from a
    hand-edited config.json has to be seen to be fixed."""
    label = " + ".join(pretty_keys(combo))

    def plain(keys: str) -> str:  # both sides of a modifier read the same
        return re.sub(r"_[lr]>", ">", keys.strip().lower())

    return label if plain(parse_keys(label)) == plain(combo) else combo


def hotkey_label(combo: str) -> str:
    """`combo` as one readable combination ("Ctrl+Alt+Space"), or "" when it is
    empty/unusable — callers fall back to generic wording then, never to a raw
    pynput token in a sentence."""
    try:
        caps = pretty_keys(combo)
    except Exception:  # a combo from an untrusted config.json
        return ""
    return "+".join(caps) if caps else ""
