"""Dropdowns with group headings.

Qt combo boxes have no group headers, so a heading has to be a row, and a row
that can be picked is a bug with teeth: choosing it would store something that
means nothing. `add_unselectable` is what prevents that; the Audio page's
device list and the two engine dropdowns are built with it.
"""

from __future__ import annotations

import logging

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QComboBox

from .choices import BACKENDS
from .cloud_providers import CLOUD_BACKENDS

log = logging.getLogger(__name__)

GROUP_LOCAL = "On this PC"
GROUP_CLOUD = "Cloud (Beta)"


def add_unselectable(combo: QComboBox, text: str, announce: str) -> bool:
    """Append a row to `combo` that nothing can choose — a group heading or a
    "none found" line — and report whether that worked.

    Clearing every flag is what prevents a pick — Qt's arrow-key walk skips a
    row without `ItemIsSelectable`, the popup refuses a click on a disabled
    one, and a screen reader announces it as unavailable instead of as one of
    the choices. `AccessibleTextRole` carries `announce`, because "greyed out,
    under a separator" has no audible equivalent: the heading has to say that
    it is one.

    The flags are read back rather than assumed (the house rule for autostart
    and `Config.save` alike): the combo's model is Qt's own, and a build that
    handed out one without `setFlags` would leave a selectable heading behind.
    In that case the row is removed again — no heading is better than a
    pickable one.
    """
    combo.addItem(text)
    row = combo.count() - 1
    model = combo.model()
    item = model.item(row) if hasattr(model, "item") else None
    if item is not None:
        item.setFlags(Qt.ItemFlag.NoItemFlags)
        item.setData(announce, Qt.ItemDataRole.AccessibleTextRole)
    if bool(model.flags(model.index(row, 0)) & Qt.ItemFlag.ItemIsSelectable):
        log.debug("could not make the dropdown row %r non-selectable — dropped", text)
        combo.removeItem(row)
        return False
    return True


def add_group(combo: QComboBox, heading: str) -> None:
    """A group heading: a separator (unless it is the first row), then the
    heading as a row nothing can choose (`add_unselectable`).

    The separator is the visual half — Qt draws a real dividing line for it,
    and it is skipped by every navigation path — and the heading row is the
    half that says what the group is. A separator on its own carries no text
    at all, so a screen reader would announce the grouping as nothing.
    """
    first = combo.count() == 0
    if not first:
        combo.insertSeparator(combo.count())
    if not add_unselectable(combo, heading, f"Group heading. {heading}") and not first:
        # Don't leave a dividing line introducing nothing.
        combo.removeItem(combo.count() - 1)


def fill_backends(combo: QComboBox, without: str = "") -> None:
    """List the engines in `combo`: those that run on this PC, then the hosted
    ones, `without` that one. Selects nothing."""
    combo.clear()
    for heading, backends in ((GROUP_LOCAL, BACKENDS), (GROUP_CLOUD, CLOUD_BACKENDS)):
        add_group(combo, heading)
        for backend, label in backends:
            if backend != without:
                combo.addItem(label, backend)
    combo.setCurrentIndex(-1)
