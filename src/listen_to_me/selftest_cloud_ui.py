"""The self-test's checks for what the Engine page shows of the hosted engines
(ADR-0015), wired up in `selftest.py`. No request leaves: `_window` answers the
question for the models."""

from __future__ import annotations

import contextlib
import tempfile
from pathlib import Path

from .selftest_cloud import pick_backend


@contextlib.contextmanager
def _window(change=lambda cfg: None, listed=None, error=None):
    """The settings window on the Engine page, with `change` applied to the
    config first. A provider asked for its models answers with `listed`, or
    fails with `error`."""
    from . import cloud_connections, theme
    from .cloud_client import CloudError
    from .selftest import _delete_now, _ensure_qapp, _StubApp
    from .settings_ui import SettingsWindow

    app = _ensure_qapp()
    theme.apply_theme(app)

    def answer(provider, _conn, _within):
        if error is not None:
            raise CloudError(error, "key")
        return list(listed or ())

    class _Now:
        """A thread that is over before `start` returns."""

        def __init__(self, target, **_kw):
            self.start = target

    saved = cloud_connections.list_models, cloud_connections.threading.Thread
    threads = cloud_connections.threading
    cloud_connections.list_models = answer
    cloud_connections.threading = type("threading", (), {"Thread": _Now})
    try:
        with tempfile.TemporaryDirectory() as tmp:
            stub = _StubApp(Path(tmp))
            change(stub.cfg)
            window = SettingsWindow(stub)
            try:
                window._status_probed = True  # no hardware probe on opening Engine
                window.show()
                window._show_page("Engine")
                yield window
            finally:
                _delete_now(app, window)
    finally:
        cloud_connections.list_models = saved[0]
        cloud_connections.threading = threads


def _litellm(cfg) -> None:
    cfg["backend"], cfg["cloud_model"] = "litellm", "dictation"
    cfg["cloud"]["litellm"].update(base_url="https://llm.example.com", api_key="sk-secret")


_LISTED = [
    ("sonnet", "chat", "anthropic/claude-sonnet-5-6"),
    ("dictation", "audio_transcription", "groq/whisper-large-v3-turbo"),
    ("best", "audio_transcription", "mistral/voxtral-mini-transcribe-3.1"),
]


def engine_dropdown_has_groups() -> None:
    """The engines stand under two headings that nothing can choose, and every
    engine is there once."""
    from PySide6.QtCore import Qt
    from PySide6.QtWidgets import QComboBox

    from .choices import BACKENDS, backend_from_label
    from .cloud_providers import CLOUD_BACKENDS
    from .grouped_combo import GROUP_CLOUD, GROUP_LOCAL, fill_backends
    from .selftest import _delete_now, _ensure_qapp

    app = _ensure_qapp()
    combo = QComboBox()
    try:
        fill_backends(combo, without="openvino")
        flags = [combo.model().index(row, 0).flags() for row in range(combo.count())]
        texts = [combo.itemText(row) for row in range(combo.count())]
        free = [text for text, flag in zip(texts, flags) if flag & Qt.ItemFlag.ItemIsSelectable]
        every = [backend for backend, _label in (*BACKENDS, *CLOUD_BACKENDS)]
        assert [backend_from_label(text) for text in free] == [
            backend for backend in every if backend != "openvino"
        ], free
        assert GROUP_LOCAL in texts and GROUP_CLOUD in texts, texts
        assert combo.currentIndex() == -1
    finally:
        _delete_now(app, combo)


def hosted_engine_shows_its_own_rows() -> None:
    """A hosted engine has server, key and model instead of a download, a
    device and a model folder; opening the page changes nothing, and what is
    entered is what gets saved."""
    with _window(_litellm, _LISTED) as window:
        fields = window.cloud_fields
        form = window._engine_form
        assert window._collect() == window._saved_snapshot, "opening it is no change"
        assert form.isRowVisible(fields.server_edit) and form.isRowVisible(fields.key_row)
        assert not form.isRowVisible(window.model_combo)
        assert not form.isRowVisible(window.engine_advanced)
        assert window.model_download_button.isHidden()
        assert "llm.example.com" in fields.destination.text(), fields.destination.text()

        # The key is dots until asked for, and again on the next visit.
        assert fields.key_edit.echoMode() == fields.key_edit.EchoMode.Password
        fields.show_button.click()
        assert fields.key_edit.echoMode() == fields.key_edit.EchoMode.Normal
        window._show_page("Audio")
        window._show_page("Engine")
        assert fields.key_edit.echoMode() == fields.key_edit.EchoMode.Password

        fields.test_button.click()
        assert fields.status.text() == "Connected, 2 compatible models", fields.status.text()
        assert fields.model() == "dictation", "the saved model stays selected"
        assert window._collect() == window._saved_snapshot, "asking changes nothing"
        fields.key_edit.setText("sk-other")
        fields.key_edit.textEdited.emit("sk-other")
        assert not fields.status.text(), "the answer was about the old key"
        assert window._collect()["cloud"]["litellm"]["api_key"] == "sk-other"

        # A pasted line break stays in the field: no other host is shown for it.
        address = fields.server_edit.text()
        window.cloud.set("litellm", "base_url", "http://192.168.1.\n5")
        assert "192.168" not in fields.destination.text(), fields.destination.text()
        assert fields.problem()[0] is fields.server_edit
        fields.test_button.click()
        assert "address" in fields.status.text(), fields.status.text()
        window.cloud.set("litellm", "base_url", address)

        # OpenAI has no address to enter, and nothing of LiteLLM's is lost.
        pick_backend(window, "openai")
        assert not form.isRowVisible(fields.server_edit) and not fields.key_edit.text()
        assert fields.model() == "gpt-transcribe", fields.model()
        assert "api.openai.com" in fields.destination.text()
        field, reason = fields.problem()
        assert field is fields.key_edit and "API key" in reason, reason
        pick_backend(window, "litellm")
        assert fields.key_edit.text() == "sk-other" and fields.model() == "dictation"
        assert fields.problem() is None
        pick_backend(window, "faster-whisper")
        assert form.isRowVisible(window.model_combo) and not form.isRowVisible(fields.key_row)
        assert fields.problem() is None and window.model_download_button.isVisible()

    with _window(_litellm, error="LiteLLM did not accept the API key") as window:
        window.cloud_fields.test_button.click()
        status = window.cloud_fields.status
        assert "did not accept" in status.text() and status.property("role") == "error"


def fallback_card_fits_the_main_engine() -> None:
    """The card asks about the provider for a hosted main engine and about the
    graphics memory for a local one, never offers the main provider, suggests
    the engine that was the main one — and no hosted one by itself."""
    from .cloud_providers import is_cloud

    def local(cfg) -> None:
        cfg["model"], cfg["device"] = "medium", "cuda"
        cfg["cloud"]["openai"]["api_key"] = "sk-secret"

    with _window(local) as window:
        card = window.fallback_card
        before = card.values()
        pick_backend(window, "openai")
        values = card.values()
        assert not values["enabled"], "switching the card on is for the user"
        assert (values["backend"], values["model"], values["device"]) == (
            "faster-whisper", "medium", "cuda",
        ), values
        card.enabled_box.setChecked(True)
        form = card._form
        assert form.isRowVisible(card.timeout_spin) and form.isRowVisible(card.retry_spin)
        assert not form.isRowVisible(card.threshold_spin)
        assert card.backend_combo.findText("OpenAI") < 0, "an outage would take both"
        assert card.backend_combo.findText("LiteLLM") >= 0

        # Both cards edit one key.
        window.cloud.set("google", "api_key", "AIza-secret")
        pick_backend(card, "google")
        assert card.cloud_fields.key_edit.text() == "AIza-secret"
        assert "while it runs" in card.cloud_fields.destination.text()
        assert card.values()["cloud_model"] == "gemini-transcribe-1", card.values()
        window._hw_last = {
            "cuda": {"available": True, "count": 1, "error": None},
            "openvino": {"installed": False, "devices": [], "error": None},
            "parakeet": {"installed": False},
            "cpu": {"physical_cores": 8, "x86": True},
        }
        card.recommend()
        assert not is_cloud(card.values()["backend"]), card.values()

        card.enabled_box.setChecked(False)
        pick_backend(window, "faster-whisper")
        card.enabled_box.setChecked(True)
        assert form.isRowVisible(card.threshold_spin) and not form.isRowVisible(card.timeout_spin)
        card.enabled_box.setChecked(False)
        after = card.values()
        assert after["device"] == before["device"] == "cpu", after


def looking_around_changes_nothing() -> None:
    """Another main engine selected and the old one again: the fallback engine
    is the one of before, and the window has nothing to save. A cloud model
    picked by hand survives the change to an engine on this PC."""
    from .cloud_providers import GOOGLE, OPENAI

    def hosted(**fallback):
        def change(cfg) -> None:
            cfg["backend"], cfg["cloud_model"] = "openai", "gpt-transcribe"
            for provider in (OPENAI, GOOGLE):
                cfg["cloud"][provider]["api_key"] = "sk-secret"
            cfg["vram_fallback"].update(fallback)

        return change

    for fallback, detour in (
        ({"enabled": True, "backend": "faster-whisper", "device": "cuda"}, "faster-whisper"),
        ({"enabled": True, "backend": "google", "cloud_model": "gemini-transcribe-1"}, "google"),
        ({"enabled": False, "backend": "openvino", "openvino_device": "npu"}, "faster-whisper"),
    ):
        with _window(hosted(**fallback)) as window:
            assert window._collect() == window._saved_snapshot, fallback
            pick_backend(window, detour)
            assert window.fallback_card.values()["device"] == "cpu" or detour == "google"
            assert window.fallback_card.values()["backend"] != detour or detour != "google"
            pick_backend(window, "openai")
            assert window._collect() == window._saved_snapshot, (fallback, detour)

    # Ticked and unticked again on the way: still only a look.
    def local(cfg) -> None:
        cfg["cloud"]["openai"]["api_key"] = "sk-secret"
        cfg["vram_fallback"].update(backend="openvino", openvino_device="npu")

    for change, detour in ((local, "openai"), (hosted(backend="openvino"), "faster-whisper")):
        with _window(change) as window:
            main = window._selected_backend()
            pick_backend(window, detour)
            window.fallback_card.enabled_box.setChecked(True)
            window.fallback_card.enabled_box.setChecked(False)
            pick_backend(window, main)
            assert window._collect() == window._saved_snapshot, (main, detour)

    with _window(hosted()) as window:
        combo = window.cloud_fields.model_combo
        combo.setCurrentIndex(combo.count() - 1)
        picked = window.cloud_fields.model()
        assert picked != "gpt-transcribe"
        pick_backend(window, "faster-whisper")
        assert window._collect()["cloud_model"] == picked


def server_text_is_never_html() -> None:
    """What a server says is shown letter by letter: as HTML it could load a
    picture from another machine or show a link."""
    from PySide6.QtCore import Qt

    said = "<img src='file:///x.png'><a href='https://example.com'>Renew your key</a>"
    with _window(_litellm, error=said) as window:
        window.cloud_fields.test_button.click()
        assert window.cloud_fields.status.text() == said
        labels = [
            window.cloud_fields.status, window.diag_status, window.hw_runtime_label,
            *(label for card in window.home.findChildren(type(window.home.card_model))
              for label in (card.value, card.detail)),
        ]
        for label in labels:
            assert label.textFormat() == Qt.TextFormat.PlainText, label.text()


def model_dropdown_filters_and_recommends() -> None:
    """The list shows what can transcribe, best first; with the filter off the
    rest is there to see, but nothing to pick. A screen reader hears what the
    stars show."""
    from PySide6.QtCore import Qt

    from . import cloud_providers
    from .cloud_model_combo import CloudModelCombo
    from .selftest import _delete_now, _ensure_qapp

    app = _ensure_qapp()
    combo = CloudModelCombo()
    try:
        combo.resize(400, 30)
        combo.show()
        combo.set_models(cloud_providers.models("litellm", _LISTED), "")
        assert combo.model_id() == "best", "the recommended one, unless one is selected"
        spoken = combo.itemData(0, Qt.ItemDataRole.AccessibleTextRole)
        assert "3 of 3 stars" in spoken and "ecommended" in spoken, spoken
        combo.showPopup()
        popup = combo._popup
        hidden = [popup.view.isRowHidden(row) for row in range(combo.count())]
        assert hidden == [False, False, True] and popup.count.text() == "2 of 3 models"
        popup.compatible.setChecked(False)
        assert popup.count.text() == "3 of 3 models" and not popup.view.isRowHidden(2)
        popup._pick(combo.model().index(2, 0))
        assert combo.model_id() == "best" and popup.isVisible(), "a chat model is no choice"
        popup._pick(combo.model().index(1, 0))
        assert combo.model_id() == "dictation" and not popup.isVisible()
        assert not combo.grab().isNull() and not popup.grab().isNull()

        # The same models again, as after a test: no change, no signal.
        changes: list[int] = []
        combo.currentIndexChanged.connect(changes.append)
        combo.set_models(cloud_providers.models("litellm", _LISTED), "dictation")
        assert combo.model_id() == "dictation" and not changes, changes
        combo.set_models([], "")
        assert combo.model_id() == "" and len(changes) == 1, changes
    finally:
        _delete_now(app, combo)


def model_rows_show_what_they_cost() -> None:
    """Stars, cost and the kind of stream reach a screen reader; every row can
    be painted at any width, one without a known price too."""
    from PySide6.QtCore import Qt

    from . import cloud_providers
    from .cloud_model_combo import CloudModelCombo
    from .cloud_providers import OTHER, SPEECH, UNKNOWN, CloudModel
    from .selftest import _delete_now, _ensure_qapp

    app = _ensure_qapp()
    combo = CloudModelCombo()
    try:
        listed = [("gemini-transcribe-1", "audio_transcription", ""), ("own", None, "")]
        rows = cloud_providers.models("litellm", listed, live_text=True, final_pass=True)
        combo.set_models(rows, "")
        spoken = [combo.itemData(row, Qt.ItemDataRole.AccessibleTextRole) for row in (0, 1)]
        assert "3 of 3 stars, cost 2 of 3, Partial stream" in spoken[0], spoken
        assert "cost" not in spoken[1], spoken
        combo.show()
        kinds = [CloudModel(f"{kind}-{cost}", kind, stars, "note", cost > 1, cost == 1, cost)
                 for kind in (SPEECH, UNKNOWN, OTHER) for stars in (0, 2) for cost in range(4)]
        for model in kinds:
            combo.set_models([model, *kinds], model.id)
            for width in (60, 160, 260, 500):
                combo.resize(width, 30)
                assert not combo.grab().isNull()
        combo.showPopup()
        combo._popup.compatible.setChecked(False)
        assert not combo._popup.grab().isNull()
    finally:
        _delete_now(app, combo)


LIGHT_CHECKS = [
    ("engine dropdown has groups", engine_dropdown_has_groups),
    ("hosted engine shows its own rows", hosted_engine_shows_its_own_rows),
    ("fallback card fits the main engine", fallback_card_fits_the_main_engine),
    ("looking around changes nothing", looking_around_changes_nothing),
    ("server text is never HTML", server_text_is_never_html),
    ("model dropdown filters and recommends", model_dropdown_filters_and_recommends),
    ("model rows show what they cost", model_rows_show_what_they_cost),
]
