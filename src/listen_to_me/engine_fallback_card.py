"""The "Fallback engine" card on Settings → Engine (#524, #567): the switch,
when it takes over, and the second engine itself.

When depends on the main engine: a hosted one is left while its provider does
not answer, one on this PC while the graphics memory is full. Only the two
fields that matter for the selected one show.

The card edits the `vram_fallback` config section; the key and the address of a
hosted fallback engine are the window's (`cloud_connections`). The fallback
engine is picked with dropdowns that mean what the same-named rows of the card
above mean; the precision keys keep the value the recommendation or the config
file gave them.

Main thread only, like every widget.
"""

from __future__ import annotations

import copy
import logging

from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QFormLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QSpinBox,
    QWidget,
)

from .autoconfig import TargetUnavailable, recommend
from .autoconfig_hardware import hardware_from_status
from .autoconfig_targets import unavailable_reason
from .choices import (
    DEVICES,
    OPENVINO_DEVICES,
    PARAKEET_MODELS,
    backend_from_label,
    backend_label,
    choice_label,
    choice_value,
    model_from_label,
    model_label,
    models_for_backend,
    openvino_alternative,
)
from .cloud_engine_fields import CloudEngineFields
from .cloud_providers import is_cloud
from .config import DEFAULTS, clamp_setting
from .engine_fallback import ENGINE_KEYS, FallbackConfig, describe_transcriber
from .grouped_combo import fill_backends
from .mic_test_widget import StatusLabel
from .qtutil import elastic_combo, elastic_label, match_widths
from .widgets import with_beta_badge

log = logging.getLogger(__name__)

SECTION = "vram_fallback"

# How often the status line under the card re-reads the running check.
_STATUS_REFRESH_MS = 2000


def recommend_fallback(status: dict, language: str, focus: str, *, hosted: bool = False):
    """The engine to fall back to on the machine `status` (a hardware probe
    result) describes: the NPU when OpenVINO lists one, else the CPU — never
    a GPU, whose memory being full is the reason to fall back at all. For a
    `hosted` main engine the best one this PC runs, the GPU included. Never a
    hosted one: that is for the user to choose (ADR-0015)."""
    hardware = hardware_from_status(status)
    if hosted:
        return recommend(hardware, language, "auto", focus)
    target = "cpu" if unavailable_reason(hardware, "npu") else "npu"
    try:
        return recommend(hardware, language, target, focus)
    except TargetUnavailable:
        return recommend(hardware, language, "cpu", focus)


class EngineFallbackCard:
    """Builds the card and answers `values()` — the `vram_fallback` section
    as the widgets show it.

    `window` is the settings window: the card reads its last hardware probe
    (`_hw_last`, `_hw_busy`, `_refresh_hw_status`) and its selected language
    and focus for the recommendation, its connections (`cloud`), and
    `app.engine_fallback` for the status line.
    """

    def __init__(self, window, cfg):
        self._window = window
        stored = cfg[SECTION]
        # The whole section, so the keys this card has no widget for survive a
        # save untouched and `values()` always returns the same shape.
        self._values = copy.deepcopy(DEFAULTS[SECTION])
        self._values.update({key: stored[key] for key in self._values if key in stored})

        self._main = str(cfg["backend"])  # the main engine as selected, saved or not
        # The fallback engine as somebody chose it, and whether that was for a
        # hosted main engine. `main_changed` fits it to another one, which must
        # not outlast a look at that one. `_ticked` is what `_on_enabled` stored
        # and what stood there before.
        self._keep()
        self._ticked: tuple = (None, None)

        self.box = QGroupBox("Fallback engine")
        form = QFormLayout(self.box)
        form.setLabelAlignment(Qt.AlignmentFlag.AlignRight)  # like the page's other cards
        form.setRowWrapPolicy(QFormLayout.RowWrapPolicy.DontWrapRows)
        form.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.ExpandingFieldsGrow)
        form.setHorizontalSpacing(12)
        form.setVerticalSpacing(8)
        self._form = form

        # The one control of the card while the option is off: alone on its
        # row at the left edge, where the eye lands after the title. In the
        # field column, among greyed-out rows, it was overlooked.
        self.enabled_box = QCheckBox("Enable the fallback engine")
        self.enabled_box.setChecked(bool(self._values["enabled"]))
        tip = (
            "A second engine for the time the main one cannot be used; the app switches "
            "to it and back by itself. A cloud engine is left while the provider does "
            "not answer, is at its limit or refuses the key, and the recording that "
            "found out is transcribed again with the fallback engine. An engine on this "
            "PC is left while the memory of the NVIDIA graphics card is full, and its "
            "model unloaded."
        )
        self.enabled_box.setToolTip(tip)
        form.addRow(
            with_beta_badge(self.enabled_box, tip, info_name="About the fallback engine")
        )

        self.timeout_spin = self._seconds_spin("cloud_timeout_seconds", 3, 120, 1)
        self.timeout_spin.setToolTip(
            "How long the provider may stay silent before the fallback engine takes "
            "over. A long recording gets more time."
        )
        form.addRow("No answer within:", self.timeout_spin)
        self.retry_spin = self._seconds_spin("cloud_retry_seconds", 10, 3600, 10)
        self.retry_spin.setToolTip(
            "How long to wait before asking the provider whether it answers again. Asked "
            "only while it did not; the wait gets longer if it fails again right away."
        )
        form.addRow("Try again every:", self.retry_spin)

        self.threshold_spin = QSpinBox()
        self.threshold_spin.setRange(10, 99)
        self.threshold_spin.setSuffix(" %")
        self.threshold_spin.setValue(
            int(clamp_setting("vram_fallback.threshold_percent", self._values["threshold_percent"], 10, 99))
        )
        self.threshold_spin.setToolTip(
            "VRAM usage of the whole card, this app's own model included, at which "
            "the fallback engine takes over. The app returns once the usage — with "
            "the main model counted back in — has stayed a few points below it."
        )
        form.addRow("Graphics memory at:", self.threshold_spin)

        self.interval_spin = self._seconds_spin("interval_seconds", 1, 600, 1)
        self.interval_spin.setToolTip("How often the VRAM usage is read.")
        form.addRow("Check every:", self.interval_spin)
        match_widths(self.threshold_spin, self.interval_spin, self.timeout_spin, self.retry_spin)

        self.backend_combo = QComboBox()
        self.backend_combo.setToolTip("The engine that transcribes while the main one cannot be used.")
        self.model_combo = QComboBox()
        self.model_combo.setToolTip("The model the fallback engine runs.")
        self.device_combo = QComboBox()
        self.device_combo.setToolTip(
            "Where the fallback model runs. For a main engine on this PC, an NPU or the "
            "CPU: a GPU would need the very memory that is full. A device that does "
            "not work is replaced by the CPU."
        )
        elastic_combo(self.backend_combo, self.model_combo, self.device_combo)
        form.addRow("Fallback backend:", self.backend_combo)
        self.cloud_fields = CloudEngineFields(form, window.cloud, FallbackConfig(cfg), "Fallback")
        self.cloud_fields.add_rows()
        form.addRow("Fallback model:", self.model_combo)
        form.addRow("Fallback device:", self.device_combo)
        self.cloud_fields.add_destination()

        row = QWidget()
        rh = QHBoxLayout(row)
        rh.setContentsMargins(0, 0, 0, 0)
        self.recommend_button = QPushButton("Recommend a fallback for this PC")
        self.recommend_button.setAutoDefault(False)
        self.recommend_button.setToolTip(
            "Fill in the best engine this PC can run for the spoken language selected "
            "above — one that needs no graphics memory if the main engine runs on this "
            "PC as well. Nothing is saved until you press Apply or Save."
        )
        self.recommend_button.clicked.connect(self.recommend)
        rh.addWidget(self.recommend_button)
        rh.addStretch(1)
        form.addRow("", row)
        self._recommend_row = row

        self.note = self._hint("")
        form.addRow("", self.note)
        form.setRowVisible(self.note, False)
        self.status = StatusLabel()
        self.status.add_to_form(form)
        self._ask_row = QWidget()
        ah = QHBoxLayout(self._ask_row)
        ah.setContentsMargins(0, 0, 0, 0)
        self.ask_button = QPushButton("Try now")
        self.ask_button.setAutoDefault(False)
        self.ask_button.setToolTip("Ask the provider right away whether it answers again.")
        self.ask_button.clicked.connect(self._ask_now)
        ah.addWidget(self.ask_button)
        ah.addStretch(1)
        form.addRow("", self._ask_row)

        self._show_engine()
        self.backend_combo.currentIndexChanged.connect(self._on_backend_changed)
        self.model_combo.currentIndexChanged.connect(self._on_model_changed)
        self.device_combo.currentIndexChanged.connect(self._on_device_changed)
        self.enabled_box.toggled.connect(self._on_enabled)

        self._timer = QTimer(self.box)
        self._timer.setInterval(_STATUS_REFRESH_MS)
        self._timer.timeout.connect(self.refresh_status)
        self._timer.start()
        self._sync_enabled()

    @staticmethod
    def _hint(text: str) -> QLabel:
        label = QLabel(text)
        label.setProperty("role", "hint")
        label.setWordWrap(True)
        elastic_label(label)
        return label

    def _seconds_spin(self, key: str, low: int, high: int, step: int) -> QSpinBox:
        spin = QSpinBox()
        spin.setRange(low, high)
        spin.setSingleStep(step)
        spin.setSuffix(" s")
        spin.setValue(int(clamp_setting(f"{SECTION}.{key}", self._values[key], low, high)))
        return spin

    # ---------------------------------------------------------- the main engine

    def main_changed(self, backend: str, engine: dict) -> None:
        """The main engine was set to `backend`, on the card above. `engine` has
        the values of the one on this PC that was selected there last.

        Leaving it for a hosted one makes it the obvious fallback: its model is
        downloaded and known to work. It is filled in while the card is off.
        Always worked out from what was chosen, so going back brings it back."""
        hosted, self._main = is_cloud(backend), backend
        if engine["backend"] == "openvino":
            engine = {**engine, "model": openvino_alternative(engine["model"])}
        self._values.update(self._chosen)
        if hosted and not self._chosen_for_hosted and not self.enabled_box.isChecked():
            self._values.update({key: engine[key] for key in ENGINE_KEYS if key in engine})
        elif hosted and self._chosen["backend"] == backend:
            # An outage of the provider would take both.
            self._values["backend"] = engine["backend"]
        elif not hosted and self._chosen_for_hosted:
            self._values["device"] = "cpu"  # the graphics card is the main engine's
        self._show_engine()
        self._sync_enabled()

    def _keep(self) -> None:
        """What the card shows now was chosen, for the main engine selected now."""
        self._chosen = {key: self._values[key] for key in ENGINE_KEYS}
        self._chosen_for_hosted = is_cloud(self._main)

    def _on_enabled(self, on: bool) -> None:
        if on:
            before = self._chosen, self._chosen_for_hosted
            self._keep()  # switched on with what it shows
            self._ticked = self._chosen, before
        elif self._chosen is self._ticked[0]:
            # Only a look: nothing was edited or applied since.
            self._chosen, self._chosen_for_hosted = self._ticked[1]
        self._sync_enabled()

    # ------------------------------------------------------------- the engine

    def _device_key(self) -> str:
        return "openvino_device" if self._values["backend"] == "openvino" else "device"

    def _show_engine(self) -> None:
        """Put `_values` on the three dropdowns, re-listing model and device
        for the backend. Signals stay blocked: nothing here is an edit."""
        backend = self._values["backend"]
        hosted_main = is_cloud(self._main)
        combos = (self.backend_combo, self.model_combo, self.device_combo)
        blocked = [combo.blockSignals(True) for combo in combos]
        try:
            fill_backends(self.backend_combo, without=self._main if hosted_main else "")
            self._select(self.backend_combo, backend_label(backend))
            self.model_combo.clear()
            if backend == "parakeet":
                labels = [choice_label(PARAKEET_MODELS, value) for value, _ in PARAKEET_MODELS]
                current = choice_label(PARAKEET_MODELS, self._values["parakeet_model"])
            else:
                labels = [model_label(preset) for preset, _ in models_for_backend(backend)]
                current = model_label(self._values["model"])
            self.model_combo.addItems(labels)
            self._select(self.model_combo, current)
            self.device_combo.clear()
            # OpenVINO's devices are Intel's, with memory of their own. The
            # other two backends know one GPU, the NVIDIA card: with a main
            # engine on this PC the one that is full, so only the processor is
            # offered (a hand-edited value is kept).
            nvidia = DEVICES if hosted_main else ["cpu"]
            self.device_combo.addItems(OPENVINO_DEVICES if backend == "openvino" else nvidia)
            self._select(self.device_combo, str(self._values[self._device_key()]))
        finally:
            for combo, was in zip(combos, blocked):
                combo.blockSignals(was)
        self.cloud_fields.show(backend if is_cloud(backend) else "")

    @staticmethod
    def _select(combo: QComboBox, label: str) -> None:
        """Select `label`, adding it when the list has no such entry: a
        hand-edited model id stays what it is instead of becoming item 0."""
        row = combo.findText(label)
        if row < 0:
            combo.addItem(label)
            row = combo.count() - 1
        combo.setCurrentIndex(row)

    def _on_backend_changed(self, *_args) -> None:
        backend = backend_from_label(self.backend_combo.currentText())
        self._values["backend"] = backend
        if is_cloud(backend):
            self._show_engine()
            self._sync_enabled()
            self.clear_note()
            return
        if backend == "openvino":
            # A preset without an OpenVINO conversion can only fail there.
            self._values["model"] = openvino_alternative(self._values["model"])
        self._show_engine()
        # The re-listed dropdowns may show another entry than the stored one
        # (a model this backend cannot run): what is on screen is what counts.
        self._on_model_changed()
        self._on_device_changed()
        self._sync_enabled()

    def _on_model_changed(self, *_args) -> None:
        label = self.model_combo.currentText()
        if self._values["backend"] == "parakeet":
            self._values["parakeet_model"] = choice_value(PARAKEET_MODELS, label)
        else:
            self._values["model"] = model_from_label(label)
        self.clear_note()

    def _on_device_changed(self, *_args) -> None:
        self._values[self._device_key()] = self.device_combo.currentText()
        self.clear_note()

    def _sync_enabled(self) -> None:
        """Show the settings only while the option is on: switched off, the
        card is its checkbox and one status line — nothing greyed out that
        could be taken for a feature this PC cannot use."""
        on = self.enabled_box.isChecked()
        hosted_main, hosted = is_cloud(self._main), is_cloud(self._values["backend"])
        for widget, shown in (
            (self.timeout_spin, hosted_main),
            (self.retry_spin, hosted_main),
            (self.threshold_spin, not hosted_main),
            (self.interval_spin, not hosted_main),
            (self.backend_combo, True),
            (self.model_combo, not hosted),
            (self.device_combo, not hosted),
            (self._recommend_row, True),
        ):
            self._form.setRowVisible(widget, on and shown)
        self.cloud_fields.show(self._values["backend"] if on and hosted else "")
        self._form.setRowVisible(self.note, on and bool(self.note.text()))
        self.refresh_status()

    def clear_note(self) -> None:
        """Retire "Filled in: … Press Apply or Save": the engine was changed by
        hand since, or it is saved now (`SettingsWindow` after an Apply). Either
        way what the card shows is what somebody chose."""
        self._keep()
        self._set_note("")

    def _set_note(self, text: str) -> None:
        self.note.setText(text)
        self._form.setRowVisible(self.note, bool(text) and self.enabled_box.isChecked())
        self.recommend_button.setAccessibleDescription(text)

    # --------------------------------------------------------- recommendation

    def recommend(self) -> None:
        """Fill in the recommended fallback engine for this PC. Uses the
        Engine page's last hardware probe; while there is none yet it starts
        one and asks to press again — never probes on this thread."""
        window = self._window
        status = getattr(window, "_hw_last", None)
        if status is None or getattr(window, "_hw_busy", False):
            self._set_note("Still checking this PC — press the button again in a moment.")
            if status is None:
                window._refresh_hw_status()
            return
        rec = recommend_fallback(
            status,
            window._selected_language(),
            window._selected_autoconfig_focus(),
            hosted=is_cloud(self._main),
        )
        self.set_engine(rec.values)
        self._set_note(
            f"Filled in: {rec.summary}. {rec.reason} Press Apply or Save to keep it."
        )

    def set_engine(self, values: dict) -> None:
        """Take the engine keys of `values` (a recommendation's) as the
        fallback engine and show them."""
        for key in ENGINE_KEYS:
            if key in values:
                self._values[key] = values[key]
        self._keep()
        self._show_engine()
        self._sync_enabled()

    # ---------------------------------------------------------------- reading

    def values(self) -> dict:
        """The `vram_fallback` section as the card shows it."""
        result = dict(self._values)
        result["enabled"] = self.enabled_box.isChecked()
        result["threshold_percent"] = int(self.threshold_spin.value())
        result["interval_seconds"] = int(self.interval_spin.value())
        result["cloud_timeout_seconds"] = int(self.timeout_spin.value())
        result["cloud_retry_seconds"] = int(self.retry_spin.value())
        result["cloud_model"] = self.cloud_fields.model()
        return result

    def refresh_status(self) -> None:
        """The running check's own words: the reading and the active engine.
        What is saved, not what the fields show — the note says so while the
        two differ."""
        fallback = getattr(self._window.app, "engine_fallback", None)
        waiting = self.enabled_box.isChecked() and getattr(fallback, "waiting", False)
        self._form.setRowVisible(self._ask_row, bool(waiting))
        if fallback is None or is_cloud(self._main) != is_cloud(self._window.app.cfg["backend"]):
            self.status.setText("")  # nothing runs that the card describes
            return
        if self.enabled_box.isChecked() != bool(self._window.app.cfg[SECTION]["enabled"]):
            # Ticked or unticked but not saved: the check still runs as saved.
            self.status.setText("Press Apply or Save to switch it " + (
                "on." if self.enabled_box.isChecked() else "off."
            ))
            return
        if not self.enabled_box.isChecked():
            self.status.setText("")  # the box itself says that it is off
            return
        try:
            text = fallback.status_text()
            if fallback.active:
                text += f" Fallback: {describe_transcriber(fallback.fallback)}."
        except Exception:
            log.debug("could not read the fallback status", exc_info=True)
            text = ""
        if self.status.text() != text:
            self.status.setText(text)

    def _ask_now(self) -> None:
        self._window.app.engine_fallback.ask_now()
        self.status.setText("Asking the provider…")
