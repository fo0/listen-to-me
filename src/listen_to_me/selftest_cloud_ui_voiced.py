"""The self-test's checks for what the keyboard and a screen reader get from the
rows of a hosted engine on Settings → Engine, wired up in `selftest.py`."""

from __future__ import annotations

from .selftest_cloud import pick_backend
from .selftest_cloud_ui import _LISTED, _litellm, _window
from .selftest_icon_style_row import _voiced


def connection_test_keeps_the_keyboard() -> None:
    """"Test connection" is greyed out while it runs, gets the focus back and
    says what came of it; whoever moved on meanwhile stays where they are."""
    seen: list = []
    leave = False

    def answer():
        """The provider's models; read while the test runs."""
        fields = opened[0].cloud_fields
        seen.append((fields.test_button.isEnabled(), fields.test_button.hasFocus()))
        if leave:
            fields.server_edit.setFocus()
        yield from _LISTED

    class _Models:
        def __iter__(self):
            return answer()

    opened: list = []
    with _window(_litellm, _Models()) as window:
        opened.append(window)
        fields = window.cloud_fields
        button = fields.test_button
        button.setFocus()
        button.click()
        assert seen == [(False, False)], seen
        assert button.isEnabled() and window.focusWidget() is button
        heard = _voiced(button)[1:]
        assert heard == ("Test connection", "Connected, 2 compatible models"), heard

        leave = True
        button.click()
        assert window.focusWidget() is fields.server_edit

        # Without an address the focus goes to the field, and so does the reason.
        fields.server_edit.clear()
        fields.server_edit.textEdited.emit("")
        assert _voiced(button)[2] == button.toolTip(), "the answer was for the old address"
        button.setFocus()
        button.click()
        assert window.focusWidget() is fields.server_edit
        heard = _voiced(fields.server_edit)[2]
        assert heard.startswith("Cannot test: no server address is set."), heard
        fields.server_edit.setText("https://llm.example.com")
        fields.server_edit.textEdited.emit("https://llm.example.com")
        assert _voiced(fields.server_edit)[2] == fields.server_edit.toolTip()


def both_cards_name_their_buttons() -> None:
    """With two hosted engines each card has a "Show" and a "Test connection":
    their names say whose they are."""

    def both(cfg) -> None:
        _litellm(cfg)
        cfg["vram_fallback"].update(enabled=True, backend="google")

    with _window(both) as window:
        cards = window.cloud_fields, window.fallback_card.cloud_fields
        assert [card.test_button.isVisible() for card in cards] == [True, True]
        names = [_voiced(b)[1] for card in cards for b in (card.show_button, card.test_button)]
        assert names == [
            "Show the API key", "Test connection",
            "Show the fallback API key", "Test connection of the fallback engine",
        ], names
        cards[1].show_button.click()
        assert _voiced(cards[1].show_button)[1] == "Hide the fallback API key"


def key_field_says_where_recordings_go() -> None:
    """The line with the server, and with what is wrong about the way there, is
    heard on the field for the key; the server field does not repeat it with
    every letter of the address."""
    with _window(_litellm) as window:
        fields = window.cloud_fields
        edit, tip = fields.server_edit, fields.key_edit.toolTip()
        heard = _voiced(fields.key_edit)[2]
        assert heard == f"Recordings are sent to llm.example.com. {tip}", heard
        edit.setText("http://llm.example.com")
        edit.textEdited.emit(edit.text())
        heard = _voiced(fields.key_edit)[2]
        assert "the API key travel unencrypted" in heard and heard.endswith(tip), heard
        assert _voiced(edit)[2] == edit.toolTip()

        # A test that cannot start says why instead, until the next edit.
        pick_backend(window, "openai")
        fields.test_button.click()
        heard = _voiced(fields.key_edit)[2]
        assert heard.startswith("Cannot test: no API key is set."), heard
        fields.key_edit.setText("sk-new")
        fields.key_edit.textEdited.emit("sk-new")
        heard = _voiced(fields.key_edit)[2]
        assert heard.startswith("Recordings are sent to api.openai.com."), heard


def closed_model_dropdown_says_its_rating() -> None:
    """Stars, cost and note of the selected model are heard without opening the
    list, and follow the arrow keys and a new price. With models that have no
    day on which they retire, or the check would fail from then on."""

    def google(cfg) -> None:
        cfg["backend"] = "google"
        cfg["cloud"]["google"]["api_key"] = "AIza-secret"

    with _window(google) as window:
        combo = window.cloud_fields.model_combo
        heard = _voiced(combo)[2]
        assert heard.startswith("recommended, 3 of 3 stars, cost 1 of 3, "), heard
        combo.setCurrentIndex(combo.findText("gemini-3.5-transcribe"))
        heard = _voiced(combo)[2]
        assert heard.startswith("2 of 3 stars, cost 1 of 3, About $0.30 / h"), heard
        window.cloud.set_live_text(True)
        window.cloud.set_final_pass(True)  # everything is sent twice
        heard = _voiced(combo)[2]
        assert "cost 2 of 3" in heard, heard
        combo.setCurrentIndex(-1)
        assert _voiced(combo)[2] == "", "nothing is selected"


LIGHT_CHECKS = [
    ("connection test keeps the keyboard", connection_test_keeps_the_keyboard),
    ("both cards name their buttons", both_cards_name_their_buttons),
    ("key field says where recordings go", key_field_says_where_recordings_go),
    ("closed model dropdown says its rating", closed_model_dropdown_says_its_rating),
]
