"""Self-test of `elided_combo`: a closed dropdown says when its entry goes on."""

from __future__ import annotations


def closed_dropdown_says_when_text_is_cut() -> None:
    """Too narrow for its entry, it looks like one whose entry is the shortened
    text with "…"; with room it looks as Qt paints it."""
    from PySide6.QtCore import Qt
    from PySide6.QtWidgets import QComboBox, QStyleOptionComboBox

    from .elided_combo import shown_text
    from .qtutil import elastic_combo
    from .selftest import _delete_now, _themed_qapp

    app = _themed_qapp()
    entry, combos = "small (recommended — good balance of speed and accuracy, ~490 MB)", []

    def picture(text: str, width: int, *, elastic: bool):
        combo = QComboBox()
        combos.append(combo)
        combo.setFocusPolicy(Qt.FocusPolicy.NoFocus)  # one with the focus has another border
        combo.addItem(text)
        if elastic:
            elastic_combo(combo)
            elastic_combo(combo)  # a second call paints no other text
        combo.setFixedWidth(width)
        combo.show()
        app.processEvents()
        option = QStyleOptionComboBox()
        combo.initStyleOption(option)
        return shown_text(combo, option), combo.grab().toImage()

    try:
        shown, cut = picture(entry, 220, elastic=True)
        assert shown.endswith("…") and entry.startswith(shown[:-1].rstrip()), shown
        assert cut == picture(shown, 220, elastic=False)[1], "the closed combo shows no “…”"
        assert cut != picture(entry, 220, elastic=False)[1]
        shown, whole = picture(entry, 900, elastic=True)
        assert shown == entry and whole == picture(entry, 900, elastic=False)[1]
    finally:
        _delete_now(app, *combos)
