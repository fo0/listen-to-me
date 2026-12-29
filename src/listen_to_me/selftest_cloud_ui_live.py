"""The self-test's checks for the live text of a hosted engine in the settings
window (ADR-0016), wired up in `selftest.py`. No request leaves."""

from __future__ import annotations

from .selftest_cloud import pick_backend
from .selftest_cloud_ui import _LISTED, _litellm, _window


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
        assert form.isRowVisible(fields.live_row)
        assert window.fallback_card.cloud_fields.live_row is None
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
    else is worth its price. Loaded, it does not, and off stays off. As soon as
    the main engine has another model that is taken back, and only that."""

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
        _pick_model(combo, "gemini-transcribe-1")
        assert not live.isChecked(), "it would double the cost, and nobody asked for it"
        live.click()
        _pick_model(combo, "gemini-transcribe-live-1")
        _pick_model(combo, "gemini-transcribe-1")
        assert live.isChecked(), "switched on by hand"

        # Another engine is another model as well, one on this PC has none.
        for engine in ("openai", "faster-whisper"):
            for by_hand in (False, True):
                pick_backend(window, "google")
                if live.isChecked():
                    live.click()
                _pick_model(combo, "gemini-transcribe-1")
                if by_hand:
                    live.click()
                _pick_model(combo, "gemini-transcribe-live-1")
                assert live.isChecked()
                pick_backend(window, engine)
                assert live.isChecked() == by_hand, (engine, by_hand)
                assert window.cloud.live_text == by_hand


def fallback_model_leaves_live_text_alone() -> None:
    """A streaming model for the fallback engine, which may never run, does not
    double what the main one costs, nor does it start a local one's live text."""
    listed = [(name, None, "") for name in (
        "gemini-transcribe-1", "gemini-transcribe-live-1", "gpt-transcribe", "gpt-live-transcribe",
    )]

    def engines(main):
        def change(cfg) -> None:
            _providers(cfg)
            cfg["backend"], cfg["cloud_model"] = main, ""
            cfg["vram_fallback"].update(
                enabled=True, backend="google", cloud_model="gemini-transcribe-1"
            )

        return change

    for main in ("openai", "faster-whisper"):
        with _window(engines(main), listed) as window:
            combo = window.fallback_card.cloud_fields.model_combo
            for name in ("gemini-transcribe-live-1", "gemini-transcribe-1"):
                _pick_model(combo, name)
                assert not window.chk_o_live.isChecked(), (main, name)
    with _window(engines("openai"), listed) as window:
        _pick_model(window.cloud_fields.model_combo, "gpt-live-transcribe")
        _pick_model(window.fallback_card.cloud_fields.model_combo, "gemini-transcribe-live-1")
        _pick_model(window.fallback_card.cloud_fields.model_combo, "gemini-transcribe-1")
        assert window.chk_o_live.isChecked(), "the main engine's model has not changed"


def arrow_keys_reach_every_model() -> None:
    """On the closed dropdown each key goes one model on, also past one that
    switches live text and with it the prices. The next look into the list finds
    it in their order."""
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest

    from . import cloud_providers

    listed = [(name, None, "") for name in (
        "gemini-transcribe-1", "gemini-transcribe-live-1", "gemini-3.5-transcribe",
    )]
    with _window(_providers, listed) as window:
        fields, combo = window.cloud_fields, window.cloud_fields.model_combo

        def names() -> list[str]:
            return [combo.itemText(row) for row in range(combo.count())]

        def ranked(live: bool) -> list[str]:
            return [row.id for row in cloud_providers.models("google", listed, live_text=live)]

        fields.test_button.click()
        order = names()
        assert order == ranked(False) != ranked(True), order
        reached = [combo.model_id()]
        for key in (Qt.Key.Key_Down,) * 3 + (Qt.Key.Key_Up,) * 2:
            QTest.keyClick(combo, key)
            assert names() == order
            live = window.chk_o_live.isChecked()
            assert live == combo.model_id().endswith("live-1"), combo.model_id()
            assert ("Partial" in combo.itemData(0).note) == live, combo.itemData(0)
            assert ("Partial" in combo.itemData(0, Qt.ItemDataRole.AccessibleTextRole)) == live
            reached.append(combo.model_id())
        assert reached == [*order, order[-1], *order[1::-1]], reached

        for live in (True, False):
            window.chk_o_live.setChecked(live)
            selected = combo.model_id()
            combo.showPopup()
            assert names() == ranked(live) and combo.model_id() == selected, names()
            assert combo._popup.view.currentIndex().row() == combo.currentIndex()
            combo.hidePopup()
        window.chk_o_live.setChecked(True)
        assert names() == ranked(False)
        fields.test_button.click()
        assert names() == ranked(True), "the provider has answered"


LIGHT_CHECKS = [
    ("live text is one switch", live_text_is_one_switch),
    ("live text decides the prices", live_text_decides_the_prices),
    ("streaming model brings live text", streaming_model_brings_live_text),
    ("fallback model leaves live text alone", fallback_model_leaves_live_text_alone),
    ("arrow keys reach every model", arrow_keys_reach_every_model),
]
