"""The connections to the hosted providers as the open settings window has
them: what is entered, saved or not, and what a provider answered last
(ADR-0015).

One object for the window, because the main and the fallback engine share a
provider's key: whichever card shows it edits the same value. Main thread only;
the request runs on a worker and reports back through a signal.
"""

from __future__ import annotations

import logging
import threading
from dataclasses import dataclass, replace

from PySide6.QtCore import QObject, Signal
from PySide6.QtWidgets import QCheckBox

from . import cloud_providers
from .cloud_client import CloudError, list_models
from .cloud_providers import SPEECH, UNKNOWN, CloudModel
from .config import DEFAULTS
from .transcriber_cloud import answer_within

log = logging.getLogger(__name__)

IDLE, TESTING, CONNECTED, FAILED = "idle", "testing", "connected", "failed"


@dataclass(frozen=True)
class State:
    """What is known about a provider with the values entered now."""

    kind: str = IDLE
    text: str = ""


class CloudConnections(QObject):
    """`changed` names the provider whose values, models or state are new,
    `live_changed` says that live text was switched on or off, `costs_changed`
    that this or the final pass was: the two that decide what a model costs."""

    changed = Signal(str)
    live_changed = Signal(bool)
    costs_changed = Signal()
    _answered = Signal(int, str, object, str)  # generation, provider, models, error

    def __init__(self, cfg, parent=None):
        super().__init__(parent)
        self._cfg = cfg
        # The whole section, so that a key without a field survives a save.
        self._values = {
            provider: {**defaults, **(cfg["cloud"].get(provider) or {})}
            for provider, defaults in DEFAULTS["cloud"].items()
        }
        self._listed: dict[str, list] = {}
        self._states: dict[str, State] = {}
        self._running: dict[str, int] = {}
        self._generation = 0
        self.live_text = bool(cfg["overlay"]["live_preview"])
        self.final_pass = bool(cfg["cloud_final_pass"])
        self._live_by_model = False  # a streaming model switched it on, not the user
        self._answered.connect(self._on_answered)

    # ----------------------------------------------------------------- values

    def values(self) -> dict:
        """The `cloud` section of the config."""
        return {
            provider: {key: str(value or "").strip() for key, value in conn.items()}
            for provider, conn in self._values.items()
        }

    def get(self, provider: str) -> dict:
        return self.values().get(provider, {})

    def set(self, provider: str, key: str, value: str) -> None:
        """An edit in a field. What the provider said was about the old value."""
        if self._values[provider].get(key) == value:
            return
        self._values[provider][key] = value
        self._running.pop(provider, None)
        self._listed.pop(provider, None)
        self._states.pop(provider, None)
        self.changed.emit(provider)

    # -------------------------------------------------------------- live text

    def set_live_text(self, on: bool) -> None:
        if on != self.live_text:
            self.live_text, self._live_by_model = on, False
            self.live_changed.emit(on)
            self.costs_changed.emit()

    def set_final_pass(self, on: bool) -> None:
        """Whether the whole recording is sent again after its phrases."""
        if on != self.final_pass:
            self.final_pass = on
            self.costs_changed.emit()

    def follow_model(self, streams: bool, picked: bool = False) -> None:
        """The main engine has another model now, `picked` by hand or not. One
        with a stream costs more for nothing but live text, so picking it
        switches that on. As soon as the model has none it goes off again: nobody
        asked for that one's recordings to be sent before they are over. What the
        user switched stays."""
        if picked and streams and not self.live_text:
            self.set_live_text(True)
            self._live_by_model = True
        elif not streams and self._live_by_model:
            self.set_live_text(False)

    def mirror_live_text(self, box: QCheckBox) -> None:
        """Make `box` a switch for live text: the Engine page and the Overlay
        page each have one, since it decides what is sent when."""
        box.setChecked(self.live_text)
        box.toggled.connect(self.set_live_text)
        self.live_changed.connect(box.setChecked)

    # ------------------------------------------------------------ the provider

    def state(self, provider: str) -> State:
        return self._states.get(provider, State())

    def models(self, provider: str, selected: str = "") -> list[CloudModel]:
        """The provider's models, or the ones the app knows until it was asked —
        with `selected` among them in any case: it is what the config says."""
        listed = self._listed.get(provider)
        costs = {"live_text": self.live_text, "final_pass": self.final_pass}
        rows = cloud_providers.models(provider, listed, **costs)
        if selected and all(row.id != selected for row in rows):
            if listed is None:
                (row,) = cloud_providers.models(provider, [(selected, None, "")], **costs)
                row = replace(row, recommended=False)
            else:
                row = CloudModel(selected, UNKNOWN, note="Not offered by the provider")
            rows.insert(0, row)
        return rows

    def problem(self, provider: str) -> tuple[str, str] | None:
        """What is missing to ask the provider, as `(field, reason)`."""
        return cloud_providers.problem(provider, self.get(provider), "any")

    def fetch_once(self, provider: str) -> None:
        """Ask for the models if that can work and was not done yet."""
        if provider not in self._listed and self.problem(provider) is None:
            self.test(provider)

    def test(self, provider: str) -> None:
        """Ask the provider for its models with the values entered now."""
        if provider in self._running:
            return
        self._generation += 1
        generation = self._running[provider] = self._generation
        self._set_state(provider, State(TESTING, "Testing…"))
        conn, within = self.get(provider), answer_within(self._cfg)

        def work() -> None:
            models, error = None, ""
            try:
                models = list_models(provider, conn, within)
            except CloudError as exc:
                error = str(exc)
            except Exception as exc:
                log.exception("could not list the models of %s", provider)
                error = f"{cloud_providers.provider_name(provider)}: {type(exc).__name__}"
            try:
                self._answered.emit(generation, provider, models, error)
            except RuntimeError:
                log.debug("the settings window closed before the provider answered")

        threading.Thread(target=work, name="cloud-models", daemon=True).start()

    def _on_answered(self, generation: int, provider: str, models, error: str) -> None:
        if self._running.get(provider) != generation:
            return  # the values were edited meanwhile
        del self._running[provider]
        if models is None:
            self._set_state(provider, State(FAILED, error))
            return
        self._listed[provider] = models
        count = sum(model.kind == SPEECH for model in self.models(provider))
        noun = "compatible model" if count == 1 else "compatible models"
        self._set_state(provider, State(CONNECTED, f"Connected, {count or 'no'} {noun}"))

    def _set_state(self, provider: str, state: State) -> None:
        self._states[provider] = state
        self.changed.emit(provider)
