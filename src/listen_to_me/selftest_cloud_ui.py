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


def _providers(cfg) -> None:
    """The config of somebody with a key for every provider."""
    _litellm(cfg)
    cfg["backend"], cfg["cloud_model"] = "google", "gemini-transcribe-1"
    for provider in ("openai", "google"):
        cfg["cloud"][provider]["api_key"] = "sk-secret"


def _pick_model(combo, name: str) -> None:
    """Open the list of `combo` and click the model `name`."""
    combo.showPopup()
    combo._popup._pick(combo.model().index(combo.findText(name), 0))
    assert combo.currentText() == name, combo.currentText()


def live_text_is_one_switch() -> None:
    """The Engine page and the Overlay page switch the same setting, only for a
    hosted main engine on the first. The line on the second says what is sent."""
    from PySide6.QtWidgets import QCheckBox

    with _window(_providers, _LISTED) as window:
        fields, form, hint = window.cloud_fields, window._engine_form, window._live_preview_hint
        box, other = fields.live_row.findChild(QCheckBox), window.chk_o_live
        assert form.isRowVisible(fields.live_row) and window.fallback_card.cloud_fields.live_row is None
        assert not box.isChecked() and not other.isChecked() and hint.isHidden()
        for clicked in (box, other):
            clicked.click()
            assert box.isChecked() and other.isChecked()
            assert window._collect()["overlay"]["live_preview"] is True
            assert window._collect() != window._saved_snapshot, "waits for Save"
            clicked.click()
            assert not box.isChecked() and window._collect() == window._saved_snapshot

        other.click()
        assert not hint.isHidden() and "doubles" in hint.text(), hint.text()
        combo = fields.model_combo
        combo.setCurrentIndex(combo.findText("gemini-transcribe-live-1"))
        assert "Google Gemini while you speak" in hint.text(), hint.text()
        pick_backend(window, "openai")
        assert "OpenAI" in hint.text() and "doubles" in hint.text(), hint.text()
        pick_backend(window, "litellm")
        assert hint.isHidden(), "no model yet, so nothing is known"
        window.cloud_fields.test_button.click()
        assert "LiteLLM" in hint.text() and not hint.isHidden(), hint.text()
        box.click()
        assert hint.isHidden()
        box.click()
        pick_backend(window, "faster-whisper")
        assert hint.isHidden() and not form.isRowVisible(fields.live_row)
        assert other.isChecked(), "the engine on this PC shows live text as well"

    def stored(cfg) -> None:
        cfg["overlay"]["live_preview"] = True

    with _window(stored) as window:
        assert window.cloud.live_text and window._collect() == window._saved_snapshot


def live_text_decides_the_prices() -> None:
    """The switch re-prices and re-orders both lists without a request, and
    leaves the selected model alone, also one nobody picked."""
    from . import cloud_providers

    def change(cfg) -> None:
        _providers(cfg)
        cfg["vram_fallback"].update(enabled=True, backend="openai", cloud_model="whisper-1")

    with _window(change) as window:
        def rows(fields) -> dict:
            combo = fields.model_combo
            return {combo.itemText(i): combo.itemData(i) for i in range(combo.count())}

        def recommended(fields) -> list:
            return [name for name, row in rows(fields).items() if row.recommended]

        def no_request(provider) -> None:
            raise AssertionError(f"asked {provider}")

        main, fallback = window.cloud_fields, window.fallback_card.cloud_fields
        window.cloud.test = no_request
        assert recommended(main) == ["gemini-transcribe-1"]
        assert rows(fallback)["gpt-transcribe"].cost == 1
        window.chk_o_live.click()
        assert recommended(main) == ["gemini-transcribe-live-1"]
        assert rows(main)["gemini-transcribe-1"].note == "Partial stream, about $0.38 / h"
        assert rows(fallback)["gpt-transcribe"].cost == 2
        assert (main.model(), fallback.model()) == ("gemini-transcribe-1", "whisper-1")
        window.chk_o_live.click()
        assert window._collect() == window._saved_snapshot

    # No model in the config: the one the engine uses then, not the suggestion.
    def unnamed(cfg) -> None:
        cfg["backend"], cfg["overlay"]["live_preview"] = "google", True

    with _window(unnamed) as window:
        assert window.cloud_fields.model() == cloud_providers.selected_model(window.cfg)

    # Suggested when the engine was selected, and it stays when the provider answers.
    def local(cfg) -> None:
        cfg["cloud"]["google"]["api_key"] = "sk-secret"

    listed = [("gemini-transcribe-1", None, ""), ("gemini-transcribe-live-1", None, "")]
    with _window(local, listed) as window:
        pick_backend(window, "google")
        window.chk_o_live.click()
        window.cloud_fields.test_button.click()
        assert "Connected" in window.cloud_fields.status.text()
        assert window.cloud_fields.model() == "gemini-transcribe-1", window.cloud_fields.model()


def streaming_model_brings_live_text() -> None:
    """A model with a stream, picked by hand, switches live text on: nothing
    else is worth its price. Loaded, it does not, and off stays off. The next
    model without one takes back only what the last one did."""

    def stored(cfg) -> None:
        _providers(cfg)
        cfg["cloud_model"] = "gemini-transcribe-live-1"
        cfg["vram_fallback"].update(enabled=True, backend="openai", cloud_model="gpt-transcribe")

    listed = [("gemini-transcribe-1", None, ""), ("gemini-transcribe-live-1", None, "")]
    with _window(stored, listed) as window:
        live, combo = window.chk_o_live, window.cloud_fields.model_combo
        window.cloud_fields.test_button.click()
        _pick_model(combo, "gemini-transcribe-live-1")
        assert not live.isChecked() and window._collect() == window._saved_snapshot
        _pick_model(combo, "gemini-transcribe-1")
        assert not live.isChecked(), "a phrase at a time costs double: not by itself"
        _pick_model(combo, "gemini-transcribe-live-1")
        assert live.isChecked() and window.cloud_fields.model() == "gemini-transcribe-live-1"
        live.click()
        _pick_model(combo, "gemini-transcribe-live-1")
        window.cloud_fields.test_button.click()
        assert not live.isChecked(), "switched off by hand"
        _pick_model(combo, "gemini-transcribe-1")
        _pick_model(combo, "gemini-transcribe-live-1")
        assert live.isChecked()
        _pick_model(window.fallback_card.cloud_fields.model_combo, "gemini-transcribe-1")
        assert live.isChecked(), "the other card's model did not switch it on"
        _pick_model(combo, "gemini-transcribe-1")
        assert not live.isChecked(), "it would double the cost, and nobody asked for it"
        live.click()
        _pick_model(combo, "gemini-transcribe-live-1")
        _pick_model(combo, "gemini-transcribe-1")
        assert live.isChecked(), "switched on by hand"

    listed = [("gpt-transcribe", None, ""), ("gpt-live-transcribe", None, "")]
    with _window(stored, listed) as window:
        fallback = window.fallback_card.cloud_fields.model_combo
        fallback.setCurrentIndex(fallback.findText("gpt-live-transcribe"))
        assert not window.chk_o_live.isChecked(), "not a choice by hand"
        _pick_model(fallback, "gpt-transcribe")
        _pick_model(fallback, "gpt-live-transcribe")
        assert window.chk_o_live.isChecked()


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
        combo.set_models(cloud_providers.models("litellm", listed, live_text=True), "")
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
    ("live text is one switch", live_text_is_one_switch),
    ("live text decides the prices", live_text_decides_the_prices),
    ("streaming model brings live text", streaming_model_brings_live_text),
    ("model rows show what they cost", model_rows_show_what_they_cost),
]
