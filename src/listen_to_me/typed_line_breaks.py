"""The note for text replacements that write a line break while “Simulate typing”
is on: typing one would press Enter, so a space is typed instead
(`injector.sanitize_typed_text`). Qt-free."""

from __future__ import annotations

from .replacements import _MAX_REPLACEMENT_LINES, LINE_BREAK

NOTE = (
    f"{LINE_BREAK} is typed as a space: “Simulate typing” never presses Enter. For a new "
    "line, pick “Paste via clipboard” in Settings → General."
)


def with_typing_note(status: str, spec: str, typing: bool) -> str:
    """`status`, the line under the rules in `spec`, with NOTE behind it when
    the text is typed and a rule writes a line break."""
    if not typing or not _writes_line_break(spec):
        return status
    return f"{status} {NOTE}".strip()


def _writes_line_break(spec: str) -> bool:
    """Not by `parse_replacements`: it logs every malformed line, and the status
    has parsed the rules for this keystroke already."""
    for line in str(spec or "").splitlines()[:_MAX_REPLACEMENT_LINES]:
        find, _, written = line.strip().partition("=>")
        if find.strip() and not find.startswith("#") and LINE_BREAK in written.lower():
            return True
    return False
