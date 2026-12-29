"""Find a setting by name: the field above the settings window's sidebar.

Indexed off the pages' own widgets, so a new option needs no registration, and
rebuilt on every focus-in: which rows a page shows depends on values edited
meanwhile (the OpenVINO rows), and a hit on a hidden row would lead nowhere.
What a folded section hides is listed all the same: going there opens it."""

from __future__ import annotations

import logging
from collections.abc import Callable

from PySide6.QtCore import QEvent, QObject, QPoint, QStringListModel, Qt, QTimer
from PySide6.QtWidgets import (
    QCheckBox, QCompleter, QGroupBox, QLabel, QLineEdit, QRadioButton, QToolTip, QWidget,
)

from .collapsible import Collapsible, shown_when_open
from .qtutil import clear_on_escape, keep_return_in_field

log = logging.getLogger(__name__)

SEPARATOR = " — "  # between the option and its page, in every row
# Property of a widget the index leads to: words that are in no label of its own
# and still find it.
SEARCH_TERMS = "searchTerms"


def _clean_text(text: str) -> str:
    text = " ".join(text.replace("&&", "\0").replace("&", "").replace("\0", "&").split())
    return text.rstrip(":").strip()


def _enclosing_group_title(widget: QWidget, page: QWidget) -> str:
    """Title of the nearest enclosing card or folding section inside `page`, or ''."""
    parent = widget.parentWidget()
    while parent is not None and parent is not page:
        if isinstance(parent, (QGroupBox, Collapsible)):
            title = setting_label(parent)
            if title is not None:
                return title[0]
        parent = parent.parentWidget()
    return ""


def setting_label(widget) -> tuple[str, QWidget] | None:
    """(name, widget to focus) for a card title, a folding section's title, a
    checkbox / radio button or a form row's label (the one with a buddy) —
    never a hint or a push button."""
    if isinstance(widget, QGroupBox):
        text, target = widget.title(), widget
    elif isinstance(widget, Collapsible):
        text, target = widget.header.text(), widget.header
    elif isinstance(widget, (QCheckBox, QRadioButton)):
        text, target = widget.text(), widget
    elif isinstance(widget, QLabel) and widget.buddy() is not None:
        text, target = widget.text(), widget.buddy()
    else:
        return None
    text = _clean_text(text)
    return (text, target) if text else None


def build_index(pages) -> dict[str, tuple[str, QWidget]]:
    """`{"<option> — <page>": (page title, widget)}` for every option shown on
    `pages`, (title, page) pairs in sidebar order; hidden rows are left out,
    unless only a folded section hides them.

    Duplicate labels on the same page (e.g. Audio's Microphone vs System audio
    "Max recording length") are disambiguated with the title of their
    enclosing card or section so neither setting is dropped."""
    index: dict[str, tuple[str, QWidget]] = {}
    for title, page in pages:
        found_on_page: list[tuple[str, QWidget, QWidget]] = []
        for widget in page.findChildren(QWidget):
            found = setting_label(widget)
            if found is not None and shown_when_open(widget, page):
                found_on_page.append((found[0], found[1], widget))
        counts: dict[str, int] = {}
        for label, _target, _widget in found_on_page:
            counts[label] = counts.get(label, 0) + 1
        for label, target, widget in found_on_page:
            display = label
            if counts[label] > 1:
                group = _enclosing_group_title(widget, page)
                if group and group != label:
                    display = f"{group}: {label}"
            index.setdefault(f"{display}{SEPARATOR}{title}", (title, target))
    return index


def match_entries(query: str, keys, terms=None) -> list[str]:
    """The `keys` containing every word of `query`, ignoring case, in order.
    `terms` maps a key to words that find it as well."""
    terms = terms or {}
    words = str(query or "").casefold().split()
    if not words:
        return []
    found_by = {key: f"{key} {terms.get(key, '')}".casefold() for key in keys}
    return [key for key, text in found_by.items() if all(word in text for word in words)]


class SettingsSearch(QObject):
    """Wires the field: a popup of the matches, Enter opens the first one (and
    never reaches the dialog's default button, Save), Escape clears.
    `go_to(title, widget)` opens a page and focuses the widget on it."""

    def __init__(self, edit: QLineEdit, pages: Callable[[], list], go_to: Callable):
        super().__init__(edit)
        self._edit, self._pages, self._go_to = edit, pages, go_to
        self._index: dict[str, tuple[str, QWidget]] = {}
        self._terms: dict[str, str] = {}
        self._model = QStringListModel(self)
        # setWidget, not QLineEdit.setCompleter: the popup lists exactly what
        # `match_entries` returns, so it and Enter never disagree — the
        # completer's own matching is a single prefix or substring.
        self.completer = QCompleter(self._model, self)
        self.completer.setCompletionMode(QCompleter.CompletionMode.UnfilteredPopupCompletion)
        self.completer.setWidget(edit)
        # Widen the popup past the ~186 px sidebar search field so
        # "<Setting label> — <Page>" entries stay readable without clipping.
        popup = self.completer.popup()
        popup.setMinimumWidth(440)
        popup.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        self.completer.activated[str].connect(self.open)
        edit.textEdited.connect(self._filter)
        # textChanged, not textEdited: Escape and a pick clear the field too.
        edit.textChanged.connect(self._describe)
        edit.installEventFilter(self)
        keep_return_in_field(edit, self._open_first)
        clear_on_escape(edit)

    def refresh(self) -> None:
        try:
            self._index = build_index(self._pages())
            self._terms = {
                key: widget.property(SEARCH_TERMS) or ""
                for key, (_title, widget) in self._index.items()
            }
        except Exception:  # a page torn down mid-walk costs the search, not the window
            log.debug("could not index the settings pages", exc_info=True)
            return
        # No complete(): focus returns here as the popup closes, re-opening it would trap it.
        self._model.setStringList(self._matches(self._edit.text()))
        self._describe(self._edit.text())

    def _matches(self, text: str) -> list[str]:
        return match_entries(text, self._index, self._terms)

    def _describe(self, text: str) -> None:
        """Voice the outcome on the field's accessible description: the popup
        just stays shut for a term that matches nothing, and focus never leaves
        the field, so a screen reader user could not tell a miss from a hit."""
        term = str(text or "").strip()
        count = len(self._matches(term))
        if not term:
            description = ""
        elif count == 0:
            description = f"No setting matches “{term}”"
        elif count == 1:
            description = "1 setting matches"
        else:
            description = f"{count} settings match"
        self._edit.setAccessibleDescription(description)

    def _filter(self, text: str) -> None:
        matches = self._matches(text)
        self._model.setStringList(matches)
        if matches and self._edit.hasFocus():
            self.completer.complete()
        else:
            self.completer.popup().hide()

    def eventFilter(self, obj, event) -> bool:  # noqa: N802 (Qt naming)
        if obj is self._edit and event.type() == QEvent.Type.FocusIn:
            self.refresh()
        return super().eventFilter(obj, event)

    def open(self, key: str) -> bool:
        """Go to the option `key` names; False for a key not in the index."""
        entry = self._index.get(key)
        if entry is None:
            return False
        self.completer.popup().hide()
        self._edit.clear()
        # Next event-loop turn: a closing popup hands the focus back to this
        # field, which would otherwise take it straight off the option.
        QTimer.singleShot(0, self, lambda: self._go_to(*entry))
        return True

    def _open_first(self) -> None:
        matches = self._matches(self._edit.text())
        if matches:
            self.open(matches[0])
        elif self._edit.text().strip():
            # Enter on a miss did nothing at all — say so where the user looks.
            self.show_feedback(self._edit.accessibleDescription())

    def show_feedback(self, message: str) -> None:
        """Show `message` as a tooltip just below the field."""
        anchor = self._edit.mapToGlobal(QPoint(0, self._edit.height()))
        QToolTip.showText(anchor, message, self._edit)
