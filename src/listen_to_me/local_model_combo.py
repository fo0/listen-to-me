"""The list of a dropdown with the models of an engine on this PC, for the
settings window and the setup wizard."""

from __future__ import annotations

from PySide6.QtWidgets import QComboBox

from .choices import model_label, models_for_backend


def list_models(combo: QComboBox, backend: str, model: str, *more: str) -> None:
    """(Re)list `combo` with the presets `backend` can run and `more` behind
    them, and select `model`. One that is no preset of it (a custom id, a
    hand-edited file) stays selectable verbatim instead of turning into item 0.

    Signals stay blocked while the items are swapped, so nobody sees a
    half-built list; the closing setCurrentIndex emits once."""
    presets = [preset for preset, _ in models_for_backend(backend)]
    labels = [model_label(preset) for preset in presets]
    if model not in presets:
        labels.append(model)
    labels.extend(more)
    blocked = combo.blockSignals(True)
    try:
        combo.clear()
        combo.addItems(labels)
    finally:
        combo.blockSignals(blocked)
    row = combo.findText(model_label(model) if model in presets else model)
    combo.setCurrentIndex(max(0, row))
