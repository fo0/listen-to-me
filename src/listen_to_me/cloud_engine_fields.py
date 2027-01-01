"""The rows of a hosted engine on Settings → Engine: server, API key with its
test, model, live text, and where the recordings go (ADR-0015).

The main card and the fallback card each have a set. Both edit the window's one
`CloudConnections`, so a key entered on one card is there on the other. Main
thread only, like every widget.
"""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QCheckBox,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QWidget,
)

from . import cloud_providers, netutil
from .busy_button import BusyButton
from .cloud_connections import CONNECTED, FAILED, TESTING, CloudConnections
from .cloud_model_combo import CloudModelCombo
from .cloud_providers import LITELLM, RATING_TIP
from .mic_test_widget import StatusLabel
from .qtutil import elastic_combo, let_shrink, pin_width, set_status_feedback
from .widgets import InfoButton, make_label_with_info

_SENT_TIP = (
    "The recording and your initial prompt go to the provider, which bills your key. "
    "Engines on this PC send nothing."
)
_LIVE_TIP = (
    "The text appears in the bubble or in a wide icon while you speak. For that the "
    "recording is sent while you speak, also one you cancel.\n"
    "Full stream: word by word.\n"
    "Partial stream: a phrase at a time, about five seconds or longer and up to a clear "
    "pause.\n"
    "The same switch as on the Overlay page."
)
_FINAL_TIP = (
    "The final text is made of the phrases you have seen. Sent again as a whole, the "
    "recording gives better text where two phrases meet, but costs twice as much."
)
_KEY_TIPS = {
    "openai": "An API key from platform.openai.com. A ChatGPT subscription has none.",
    "google": (
        "An API key from aistudio.google.com. Without billing, Google may use what it gets "
        "to improve its products, except in the EEA, Switzerland and the UK."
    ),
    LITELLM: "The master key or a virtual key of the proxy. Empty if it runs without one.",
}


class _Destination(QWidget):
    """"Recordings are sent to …" with its info button behind it."""

    def __init__(self, about: str):
        super().__init__()
        line = QHBoxLayout(self)
        line.setContentsMargins(0, 0, 0, 0)
        line.setSpacing(4)
        self._label = QLabel("")
        self._label.setProperty("role", "hint")
        self._label.setWordWrap(True)
        self._info = InfoButton(_SENT_TIP, accessible_name=about)
        self._info.follow_text(line, self._label)

    def set_text(self, text: str) -> None:
        self._label.setText(text)
        self._info.fit_text(self._label)
        self._fit()

    def text(self) -> str:
        return self._label.text()

    def resizeEvent(self, event) -> None:  # noqa: N802 (Qt naming)
        super().resizeEvent(event)
        self._fit()

    def _fit(self) -> None:
        """As high as the text needs at this width: a form gives a row that can
        wrap the height of its narrowest shape."""
        width = min(self.width() - InfoButton.SIZE - 4, self._label.maximumWidth())
        height = self._label.heightForWidth(max(width, self._label.minimumWidth()))
        self.setFixedHeight(max(InfoButton.SIZE, height))


def _switch_row(text: str, tip: str, about: str) -> tuple[QWidget, QCheckBox]:
    """A check box with its info button."""
    container = QWidget()
    row = QHBoxLayout(container)
    row.setContentsMargins(0, 0, 0, 0)
    row.setSpacing(6)
    box = QCheckBox(text)
    box.setToolTip(tip)
    row.addWidget(box, 0, Qt.AlignmentFlag.AlignVCenter)
    row.addWidget(InfoButton(tip, accessible_name=about))
    row.addStretch(1)
    return container, box


class CloudEngineFields:
    """The rows, added to `form` where it stands now by `add_rows` and
    `add_destination`; `show` picks the provider, "" hides them all. `prefix`
    goes in front of each label ("Fallback"); the fallback engine's rows have no
    switches for live text, which are one for both."""

    def __init__(self, form: QFormLayout, connections: CloudConnections, cfg, prefix: str = ""):
        self._form = form
        self._connections = connections
        self._provider = ""
        self._prefix = prefix
        self._loading = False
        # The model of each provider, so that a look at another one loses none.
        self._stored = str(cfg["cloud_model"] or "").strip()
        self._models: dict[str, str] = {}
        self._listed = ""  # the provider whose models the dropdown has
        if cloud_providers.is_cloud(cfg["backend"]):
            self._models[cfg["backend"]] = cloud_providers.selected_model(cfg)

        self.server_edit = QLineEdit()
        self.server_edit.setPlaceholderText("e.g. https://litellm.example.com")
        self.server_edit.setToolTip(
            "The address of the LiteLLM proxy. Any other server with OpenAI's "
            "/v1/audio/transcriptions works as well."
        )
        self.key_row = QWidget()
        row = QHBoxLayout(self.key_row)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(8)
        self.key_edit = QLineEdit()
        self.key_edit.setAccessibleName(self._label("API key").rstrip(":"))
        row.addWidget(self.key_edit, 1)
        self.show_button = QPushButton("Show")
        self.show_button.setCheckable(True)
        self.show_button.setAutoDefault(False)
        pin_width(self.show_button, "Show", "Hide")
        row.addWidget(self.show_button)
        self.test_button = QPushButton("Test connection")
        self.test_button.setAutoDefault(False)
        self.test_button.setToolTip(
            "Ask the provider for its models with the values above. Sends no recording "
            "and costs nothing."
        )
        if prefix:  # the main card has the same button
            self.test_button.setAccessibleName("Test connection of the fallback engine")
        self._test_busy = BusyButton(self.test_button)
        row.addWidget(self.test_button)
        self.status = StatusLabel()
        self.model_combo = CloudModelCombo()
        elastic_combo(self.model_combo)
        let_shrink(self.model_combo)
        self.live_row = self.final_row = None
        if not prefix:
            self.live_row, live_box = _switch_row(
                "Live text while you speak", _LIVE_TIP, "About live text while you speak"
            )
            connections.mirror_live_text(live_box)
            self.final_row, self.final_box = _switch_row(
                "Send the whole recording again at the end",
                _FINAL_TIP,
                "About sending the recording again",
            )
            self.final_box.setChecked(connections.final_pass)
            self.final_box.toggled.connect(connections.set_final_pass)
        self.destination = _Destination(
            "About recordings the fallback engine sends" if prefix else "About sent recordings"
        )

        self.mask_key()
        self.server_edit.textEdited.connect(lambda text: self._edit("base_url", text))
        self.key_edit.textEdited.connect(lambda text: self._edit("api_key", text))
        self.show_button.toggled.connect(self._set_key_shown)
        self.test_button.clicked.connect(self._test)
        self.model_combo.currentIndexChanged.connect(self._on_model_changed)
        self.model_combo.activated.connect(lambda _index: self._follow_model(picked=True))
        self.model_combo.opened.connect(self._on_list_opened)
        connections.changed.connect(self._on_connection_changed)
        connections.costs_changed.connect(self._on_costs_changed)

    def _label(self, text: str) -> str:
        return f"{self._prefix} {text}:" if self._prefix else f"{text[0].upper()}{text[1:]}:"

    def add_rows(self) -> None:
        form = self._form
        form.addRow(self._label("server"), self.server_edit)
        key_label = QLabel(self._label("API key"))
        key_label.setBuddy(self.key_edit)
        form.addRow(key_label, self.key_row)
        self.status.add_to_form(form)
        form.addRow(
            make_label_with_info(self._label("model"), RATING_TIP, buddy=self.model_combo),
            self.model_combo,
        )
        if self.live_row is not None:
            form.addRow("", self.live_row)
            form.addRow("", self.final_row)

    def add_destination(self) -> None:
        self._form.addRow("", self.destination)

    # ---------------------------------------------------------------- content

    def show(self, provider: str) -> None:
        """Show the rows of `provider`, or none for ""."""
        if not provider:
            # A model picked by hand is stored beside the engine on this PC.
            self._stored = self._models.get(self._provider) or self._stored
        self._provider = provider
        shown = bool(provider)
        self._form.setRowVisible(self.server_edit, provider == LITELLM)
        for field in (self.key_row, self.model_combo, self.live_row, self.destination):
            if field is not None:
                self._form.setRowVisible(field, shown)
        if shown:
            self.key_edit.setToolTip(_KEY_TIPS.get(provider, ""))
            self.mask_key()
            self._refresh()
        else:
            self.status.setText("")
        self._follow_model()

    def model(self) -> str:
        """The `cloud_model` to store. Of an engine that is not a hosted one,
        the one it had: switching back finds it again."""
        if not self._provider:
            return self._stored
        return self._models.get(self._provider) or self.model_combo.model_id()

    def live_text_hint(self) -> str:
        """What live text means for the selected model, in one line; "" while
        it is off or this is not a hosted engine."""
        model = self.model() if self._provider else ""
        if not model or not self._connections.live_text:
            return ""
        who = cloud_providers.provider_name(self._provider)
        if cloud_providers.streams(self._provider, model):
            return f"The recording is sent to {who} while you speak."
        if self._connections.final_pass:
            return (
                f"Each phrase is sent to {who} while you speak, and the whole recording "
                "again at the end, which doubles the cost."
            )
        return f"Each phrase is sent to {who} while you speak."

    def problem(self) -> tuple[QWidget, str] | None:
        """What Save has to refuse: the field to fill in, and why."""
        if not self._provider:
            return None
        found = cloud_providers.problem(
            self._provider, self._connections.get(self._provider), self.model()
        )
        if found is None:
            return None
        field, reason = found
        widgets = {"base_url": self.server_edit, "api_key": self.key_edit}
        who = cloud_providers.provider_name(self._provider)
        return widgets.get(field, self.model_combo), f"{who}: {reason}"

    def mask_key(self) -> None:
        """Dots again: on another page, and for another provider's key."""
        self.show_button.setChecked(False)
        self._set_key_shown(False)

    def _set_key_shown(self, shown: bool) -> None:
        mode = QLineEdit.EchoMode.Normal if shown else QLineEdit.EchoMode.Password
        self.key_edit.setEchoMode(mode)
        self.show_button.setText("Hide" if shown else "Show")
        whose = f"{self._prefix.lower()} " if self._prefix else ""
        self.show_button.setAccessibleName(f"{self.show_button.text()} the {whose}API key")

    def _edit(self, key: str, text: str) -> None:
        self._connections.set(self._provider, key, text)

    def _test(self) -> None:
        missing = self._connections.problem(self._provider)
        if missing is not None:
            field, reason = missing
            edit = self.server_edit if field == "base_url" else self.key_edit
            self._say(f"Cannot test: {reason}.", error=True)
            # The focus goes there, so the reason has to be heard there.
            edit.setAccessibleDescription(f"Cannot test: {reason}. {edit.toolTip()}")
            edit.setFocus()
            return
        self._connections.test(self._provider)

    def _say(self, text: str, **style: bool) -> None:
        """Show what came of the test, and voice it on the button that started
        it: the line below is never read out. "" leaves the button its tooltip."""
        set_status_feedback(self.status, text, **style)
        self.test_button.setAccessibleDescription(text)

    def _on_model_changed(self, _index: int) -> None:
        if self._provider and not self._loading:
            self._models[self._provider] = self.model_combo.model_id()
        self._follow_model()

    def _follow_model(self, picked: bool = False) -> None:
        """Live text follows the main engine's model only: a fallback engine may
        never run, and the switch is for the recordings of the main one as well."""
        if self.live_row is not None:
            streams = cloud_providers.streams(self._provider, self.model_combo.model_id())
            self._connections.follow_model(streams, picked)
            self._show_final_row()

    def _show_final_row(self) -> None:
        """The final pass is a question only for live text without a stream."""
        model = self.model() if self._provider else ""
        phrases = bool(model) and not cloud_providers.streams(self._provider, model)
        self._form.setRowVisible(self.final_row, phrases and self._connections.live_text)

    def _on_costs_changed(self) -> None:
        """New prices, but every model where it is: sorted anew under an arrow
        key that has just picked one, the next would lead back to it."""
        if self._provider:
            selected = self.model_combo.model_id()
            self.model_combo.renew_models(self._connections.models(self._provider, selected))
            self._show_destination()
            if self.final_row is not None:
                self._show_final_row()

    def _on_list_opened(self) -> None:
        if self._provider:
            self._list_models()  # in the order of the prices now
            self._connections.fetch_once(self._provider)

    def _on_connection_changed(self, provider: str) -> None:
        if provider == self._provider:
            self._refresh()

    def _refresh(self) -> None:
        """Everything on screen, from what is entered and what was answered."""
        provider, conn = self._provider, self._connections.get(self._provider)
        for edit, key in ((self.server_edit, "base_url"), (self.key_edit, "api_key")):
            value = conn.get(key, "")
            if edit.text().strip() != value:
                edit.setText(value)
        self.server_edit.setAccessibleDescription("")  # why a test was refused
        state = self._connections.state(provider)
        self._say(state.text, error=state.kind == FAILED, success=state.kind == CONNECTED)
        self._test_busy.set_busy(state.kind == TESTING)
        self.model_combo.set_state_text("Loading…" if state.kind == TESTING else "")
        self._list_models()
        self._show_destination()

    def _show_destination(self) -> None:
        provider, conn = self._provider, self._connections.get(self._provider)
        host = cloud_providers.server_name(provider, conn) or "this server"
        text = f"Recordings are sent to {host}"
        if self._prefix:
            # The switch for live text is on the main engine's card, if anywhere.
            live = " as you speak" if self._connections.live_text else ""
            text = f"Recordings are sent{live} to {host} while it runs"
        if cloud_providers.travels_in_clear(provider, conn):
            text += " over plain http: they and the API key travel unencrypted"
        elif not (netutil.verify() or cloud_providers.on_this_pc(provider, conn)):
            text += " without checking its certificate (Settings → General)"
        self.destination.set_text(text)
        # Never read out where it stands. On the key and not on the server, or it
        # would be said again with every letter of an address.
        self.key_edit.setAccessibleDescription(f"{text}. {self.key_edit.toolTip()}")

    def _list_models(self) -> None:
        """Fill the dropdown anew, best first, and leave the model that is
        selected in it."""
        provider = self._provider
        selected = self._models.get(provider, "")
        rows = self._connections.models(provider, selected)
        if not selected:
            # The one from before a change to an engine on this PC, else the one
            # that was suggested here.
            suggested = self.model_combo.model_id() if provider == self._listed else ""
            offered = {row.id for row in rows}
            selected = next((m for m in (self._stored, suggested) if m in offered), "")
        self._listed = provider
        self._loading = True
        try:
            self.model_combo.set_models(rows, selected)
        finally:
            self._loading = False
