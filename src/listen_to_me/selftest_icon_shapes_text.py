"""The self-test's checks for the texts the app has for the floating icon (#576),
wired up in `selftest.py`: which of them reach the icon, which the bubble, and
for how long. Where the icon goes is up to `selftest_icon_shapes.py`, whose
tools these checks use too."""

from __future__ import annotations

import itertools
import types

from .selftest_icon_shapes import _SHAPES, _become, _drop, _overlay


def _tell(overlay, stub, tells: bool) -> None:
    """Save the switch for the text in the icon."""
    stub.cfg["overlay"]["icon_transcript"] = tells
    _become(overlay, stub)


def texts_reach_the_icon_or_the_bubble() -> None:
    """The icon is told every text in every shape. A bubble appears beside the
    round one and at the mouse pointer, and only there "Listening…" and the like
    can be read: the icon has words of its own for them. A wide one that is to
    keep the transcript to itself gets a bubble like the round one and has just
    the voice, the clock and those words."""
    from .app import App

    def told(text: str) -> str:
        return text if tells else ""

    for shape, anchor, tells in itertools.product(_SHAPES, ("icon", "cursor"), (True, False)):
        with _overlay(shape=shape, preview_anchor=anchor, live_preview=True, icon_transcript=tells,
                      preview_seconds=9) as (overlay, _stub, _saved):
            caption, case = overlay.win.mic.caption, (shape, anchor, tells)
            bubbles = shape == "round" or anchor == "cursor" or not tells
            shows = shape != "round" and tells

            def bubble() -> str | None:
                shown = overlay.bubble.isVisible()
                return overlay.bubble._label.text() if shown else None

            overlay.set_visible(True)
            overlay.set_state("recording")
            assert bubble() == ("● Listening…" if bubbles else None), (case, bubble())
            assert caption.live == "" and caption.clock is None, case
            overlay.set_elapsed(72)
            assert caption.clock == "1:12", (case, caption.clock)
            overlay.show_live("Please check the offer")
            assert caption.live == told("Please check the offer"), (case, caption.live)
            assert bubble() == ("Please check the offer" if bubbles else None), (case, bubble())
            app = types.SimpleNamespace(overlay=overlay, state="recording")
            App._handle(app, "preview_stopped", ("Please check the offer", "(still recording)"))
            said = "Please check the offer\n(still recording)" if bubbles else None
            assert bubble() == said, (case, bubble())
            anim = overlay.win.mic.anim
            words = caption.wanted(anim, True)
            shown = words.text if words else ""
            assert shown == told("Please check the offer (live text stopped)"), (case, shown)
            assert tells or caption.clock_text(anim) == "1:12", case

            overlay.set_state("processing")
            shown = caption.wanted(anim, True).text
            assert shown == (told("Please check the offer") or "Transcribing…"), (case, shown)
            assert caption.clock is None, (case, "the clock of the take goes on")
            assert caption.live == told("Please check the offer"), (case, "words lost")
            assert bubble() == ("Transcribing…" if bubbles else None), (case, bubble())
            overlay.set_elapsed(4)
            assert caption.clock == "0:04", (case, caption.clock)
            assert bubble() == ("Transcribing for 0:04…" if bubbles else None), (case, bubble())
            assert caption.live == told("Please check the offer"), (
                case, "a placeholder on the icon")

            overlay.flash("Please check the offer.")
            assert overlay.win.mic.shows_transcript is shows, case
            assert not shows or caption.seconds == 9, (case, caption.seconds)
            assert bubble() == ("Please check the offer." if bubbles else None), (case, bubble())
            assert overlay._flash_timer.isActive() is bubbles, case
            overlay.set_state("idle")
            assert caption.clock is None and caption.live == "", (case, "left from the last take")
            assert overlay.win.mic.shows_transcript is shows, case

            overlay.set_visible(False)
            overlay.flash("Nobody can see this.")
            assert not overlay.win.mic.shows_transcript, (case, "a hidden icon")
            assert (bubble() is None) is (anchor == "icon"), (case, bubble())


def icon_says_what_is_downloaded() -> None:
    """What the app reports of a download arrives on the icon: how far it is and
    whether it is a model or an update. The tooltip has the name and the sizes.
    Of two at once it stays with the one it shows, unless that one falls silent."""
    from . import progress_display
    from .app import App

    with _overlay(shape="card") as (overlay, _stub, _saved):
        overlay.set_visible(True)
        mic, told = overlay.win.mic, []
        app = types.SimpleNamespace(
            overlay=overlay, state="idle", tray=types.SimpleNamespace(set_progress=told.append)
        )
        app._set_progress = types.MethodType(App._set_progress, app)
        at_rest = mic.caption.wanted(mic.anim, True)
        for name, what in (("model large-v3", "model"), ("update v2026.12.29.38", "update")):
            App._handle(app, "progress", (f"Downloading {name}", 0.4, 2 * 2**20, 5 * 2**20))
            words = mic.caption.wanted(mic.anim, True)
            assert (words.title, words.text) == ("40%", f"Downloading {what}"), words
            said, tip = f"Downloading {name} 40% (2.0 MB / 5.0 MB)", overlay.win.toolTip()
            assert told[-1] == said and tip.startswith(f"{said}\n"), (tip, told)
        App._handle(app, "progress", None)
        assert mic.caption.wanted(mic.anim, True) == at_rest, "the download is over"

        app._download_shown = progress_display.DownloadOnDisplay()
        model, update = "Downloading model large-v3", "Downloading update v2026.12.29.38"

        def after(*reports) -> str:
            for report in reports:
                App._handle(app, "progress", report and (*report, 0, 0))
            return mic.caption.wanted(mic.anim, True).title

        assert after((update, 0.1), (model, 0.5), (update, 0.2), (model, 0.6)) == "20%"
        assert after(None, (model, 0.7), (update, 0.3)) == "70%", "the first one is over"
        silent, progress_display._SILENT_S = progress_display._SILENT_S, 0.0
        try:
            assert after((update, 0.4)) == "40%", "a silent download keeps the display"
        finally:
            progress_display._SILENT_S = silent
        assert after(None) == at_rest.title


def transcript_stays_on_the_icon_for_its_time() -> None:
    """A hand-edited number of seconds counts for the icon as for the bubble. No
    repair of the window cuts it short. It ends early where the next one is made,
    also without a take, and with the icon or its room for text."""
    with _overlay(shape="card", preview_anchor="cursor") as (overlay, stub, _saved):
        ocfg, mic = stub.cfg["overlay"], overlay.win.mic
        overlay.set_visible(True)
        for stored, seconds in ((6, 6), (-1, 2), (10**12, 600), ("soon", 6), (None, 6)):
            ocfg["preview_seconds"] = stored
            overlay.flash("Please check the offer.")
            assert mic.caption.seconds == seconds, stored
            assert overlay._flash_timer.interval() == seconds * 1000, stored

        def other_level() -> None:
            ocfg["always_on_top"] = not ocfg["always_on_top"]
            overlay.apply_always_on_top()

        for name, change, stays in (
            ("a repair of the window", lambda: overlay._reassert(hard=True), True),
            ("other monitors", overlay._on_screens_settled, True),
            ("no longer on top", other_level, True),
            ("another shape", lambda: _become(overlay, stub, "line"), True),
            ("the next job, without a take", lambda: overlay.set_state("processing"), False),
            ("the round shape", lambda: _become(overlay, stub, "round"), False),
            ("switched off", lambda: overlay.set_visible(False), False),
            ("the text switched off", lambda: _tell(overlay, stub, False), False),
        ):
            _become(overlay, stub, "card")
            overlay.set_state("idle")
            overlay.set_visible(True)
            overlay.flash("Please check the offer.")
            assert mic.shows_transcript, name
            change()
            assert mic.shows_transcript is stays, name
            kind = mic.caption.wanted(mic.anim, True).kind
            assert (kind == "done") is stays, (name, kind)


def bubble_goes_when_the_icon_has_the_text() -> None:
    """The bubble comes along when the app moves the icon. Saved in the middle of
    a take, a bar has the words at once and the bubble is gone; round again, the
    next words bring it back. So does the switch for the text in a bar, and the
    round icon's bubble stays if both change at once."""
    with _overlay(live_preview=True) as (overlay, stub, _saved):
        overlay.set_visible(True)
        overlay.set_state("recording")
        overlay.show_live("Please check")
        assert overlay.bubble.isVisible()
        beside = overlay.bubble.pos() - overlay.win.pos()
        _drop(overlay, 300, 300)
        overlay.reset_position()
        assert overlay.bubble.pos() - overlay.win.pos() == beside, "the bubble stayed behind"
        _become(overlay, stub, "line")
        assert not overlay.bubble.isVisible(), "a bubble beside a bar"
        assert overlay.win.mic.caption.live == "Please check"
        _become(overlay, stub, "round")
        overlay.show_live("Please check the")
        assert overlay.bubble.isVisible()
        _become(overlay, stub, "card")
        stub.cfg["overlay"]["preview_anchor"] = "cursor"
        overlay.show_live("Please check the offer")
        assert overlay.bubble.isVisible()
        stub.cfg["overlay"]["preview_anchor"] = "icon"
        overlay.apply_size()
        assert not overlay.bubble.isVisible(), "the other anchor was ignored"

        caption = overlay.win.mic.caption
        overlay.show_live("Please check the offer by")
        assert caption.live and not overlay.bubble.isVisible()
        _tell(overlay, stub, False)
        assert caption.live == "", "the words stay until the next ones come"
        overlay.show_live("Please check the offer by Friday")
        assert caption.live == "" and overlay.bubble.isVisible()
        _become(overlay, stub, "line")
        assert overlay.bubble.isVisible(), "gone, and the text is nowhere"
        _tell(overlay, stub, True)
        assert not overlay.bubble.isVisible(), "a bubble beside a bar with text"
        overlay.show_live("Please check the offer by Friday and")
        assert caption.live and not overlay.bubble.isVisible()
        _tell(overlay, stub, False)
        overlay.show_live("Please check the offer by Friday and let")
        stub.cfg["overlay"]["icon_transcript"] = True
        _become(overlay, stub, "round", "small")
        assert overlay.bubble.isVisible(), "the round icon lost its bubble"
        stub.cfg["overlay"]["icon_transcript"] = False
        _become(overlay, stub, "line")
        assert overlay.bubble.isVisible(), "judged by the switch as it was"


def icon_at_rest_names_the_saved_hotkey() -> None:
    """The icon and its tooltip name the same hotkey, also right after another
    one was saved, and both say that it is paused."""
    from .app import App
    from .selftest import _fake_pynput

    def nothing(*_args, **_kwargs):
        pass

    with _fake_pynput(), _overlay(shape="line") as (overlay, stub, _saved):
        # The parts of App that a save goes through, on the stub.
        for name in ("engine_fallback", "failed_takes", "tray"):
            setattr(stub, name, types.SimpleNamespace(
                sync=nothing, set_retention_days=nothing, purge_expired=nothing,
                set_state=nothing,
            ))
        stub.overlay, stub._sync_autostart, stub.notify = overlay, nothing, nothing
        caption = overlay.win.mic.caption
        assert caption.hotkey == "Ctrl+Alt+Space" and not caption.paused, caption.hotkey
        for stored, name in (("<ctrl>+<alt>+<f9>", "Ctrl+Alt+F9"), ("", ""),
                             ("<ctrl>+<alt>+<space>", "Ctrl+Alt+Space")):
            stub.cfg["hotkey"] = stored
            App.apply_settings(stub)
            assert caption.hotkey == name, (stored, caption.hotkey)
            tip = overlay.win.toolTip()
            assert tip.startswith(f"Idle — click or press {name or 'the hotkey'} to"), tip
        del stub.cfg.data["hotkey"]
        overlay.refresh_status()
        assert caption.hotkey == "" and "press the hotkey" in overlay.win.toolTip()
        stub.cfg["hotkey"] = "<f8>"
        stub.hotkey_paused = True
        overlay.refresh_status()
        assert caption.paused and "paused" in overlay.win.toolTip()
        stub.hotkey_paused = False
        overlay.refresh_status()
        assert not caption.paused


LIGHT_CHECKS = [
    ("texts reach the icon or the bubble", texts_reach_the_icon_or_the_bubble),
    ("icon says what is downloaded", icon_says_what_is_downloaded),
    ("transcript stays on the icon for its time", transcript_stays_on_the_icon_for_its_time),
    ("bubble goes when the icon has the text", bubble_goes_when_the_icon_has_the_text),
    ("icon at rest names the saved hotkey", icon_at_rest_names_the_saved_hotkey),
]
