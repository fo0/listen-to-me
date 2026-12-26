"""Access keys of the tray menu and the floating icon's right-click menu.

One table for both menus: the same entry answers to the same letter wherever it
is offered. The labels stay plain text — notifications, tooltips and the docs
quote them — and get their key only on the way into a QAction (`menu_text`).
"""

from __future__ import annotations

import re

# Entry → letter. An entry keeps its letter through every label it swaps
# through ("Start recording" / "Stop recording (insert text)"), so a letter has
# to occur in all of them. No letter twice among entries that can meet in one
# menu, hidden ones included; the tray's "More" submenu is a menu of its own,
# but the floating icon's menu carries two of its entries on the first level.
MENU_KEYS = {
    "toggle": "S",  # the most used entry; Settings… makes way for it
    "system": "A",
    "cancel": "N",  # "Cancel recording" / "Don't insert …" / "Discard this transcript"
    "copy": "C",
    "original": "W",
    "recent": "R",
    "language": "D",
    "microphone": "M",
    "assistant": "T",
    "pause": "P",
    "overlay": "F",
    "settings": "E",
    "updates": "U",
    "help": "H",
    "more": "O",
    "quit": "Q",
    # In the tray's "More" submenu.
    "reset": "I",
    "unload": "M",
    "config": "C",
    "log": "L",
    "project": "P",
}


def menu_text(entry: str, label: str) -> str:
    """`label` as the text of the menu entry `entry`, its access key marked.

    The key goes to the first word that starts with its letter, else to the
    letter's first occurrence. Every "&" of the label is doubled first: it is
    text from outside (a device name, a version tag), and Qt would swallow a
    single one and underline whatever follows it.
    """
    key = re.escape(MENU_KEYS[entry])
    match = re.search(rf"\b{key}", label, re.IGNORECASE) or re.search(key, label, re.IGNORECASE)
    if match is None:
        return label.replace("&", "&&")
    head, tail = label[: match.start()], label[match.start() :]
    return f"{head.replace('&', '&&')}&{tail.replace('&', '&&')}"
