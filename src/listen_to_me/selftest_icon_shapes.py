"""The self-test's checks for the wide shapes of the floating icon on the desktop
(#576), wired up in `selftest.py`: where its window goes, and which of the app's
texts it is told. How a shape is painted is up to `selftest_icon_styles.py`."""

from __future__ import annotations

import contextlib
import itertools
import tempfile
import types
from pathlib import Path

_SHAPES = ("round", "line", "card")
_SIZES = {"small": 48, "normal": 64, "large": 96}
# (name, left, top, width, height), the main one first: one on its own, one to
# the left of it and lower, one above it and to the left.
_DESKS = (
    (("MAIN", 0, 0, 1920, 1080),),
    (("MAIN", 0, 0, 1920, 1080), ("LEFT", -1280, 200, 1280, 1024)),
    (("MAIN", 0, 0, 1366, 768), ("ABOVE", -300, -1440, 2560, 1440)),
)
_TASKBAR = 48


class _Screen:
    def __init__(self, name: str, *rect: int) -> None:
        from PySide6.QtCore import QRect

        self._name, self._geo = name, QRect(*rect)

    def geometry(self):
        return self._geo

    def availableGeometry(self):
        return self._geo.adjusted(0, 0, 0, -_TASKBAR)

    def manufacturer(self) -> str:
        return ""

    model = serialNumber = manufacturer

    def name(self) -> str:
        return self._name


@contextlib.contextmanager
def _screens(desk):
    """Let the place of the icon see the monitors `desk`; the offscreen platform
    has one. Yields the list, so a monitor can go and come back."""
    from . import overlay_place

    there = [_Screen(*screen) for screen in desk]

    def at(point):
        return next((s for s in there if s.geometry().contains(point)), None)

    real = overlay_place.QGuiApplication
    overlay_place.QGuiApplication = types.SimpleNamespace(
        screens=lambda: list(there), primaryScreen=lambda: there[0], screenAt=at
    )
    try:
        yield there
    finally:
        overlay_place.QGuiApplication = real


@contextlib.contextmanager
def _overlay(**settings):
    """A floating icon that starts with `settings`, its app, and the list of
    the positions that were saved since then."""
    from .overlay import Overlay
    from .selftest import _ensure_qapp, _StubApp

    _ensure_qapp()
    with tempfile.TemporaryDirectory() as tmp:
        stub = _StubApp(Path(tmp))
        stub.cfg["overlay"].update(settings)
        saved: list[tuple[int, int]] = []
        save = stub.cfg.save

        def counted() -> bool:
            saved.append((stub.cfg["overlay"]["x"], stub.cfg["overlay"]["y"]))
            return save()

        stub.cfg.save = counted
        overlay = Overlay(stub)
        try:
            yield overlay, stub, saved
        finally:
            overlay.destroy()


def _at(overlay) -> tuple[int, int]:
    return overlay.win.x(), overlay.win.y()


def _drop(overlay, x: int, y: int) -> None:
    """Drag the icon by hand until its window is at (x, y) and let go."""
    _hold(overlay, x, y)
    _let_go(overlay)


def _hold(overlay, x: int, y: int) -> None:
    from PySide6.QtCore import QPoint

    grip = QPoint(5, 5)
    _mouse(overlay, "MouseButtonPress", overlay.win.pos() + grip)
    # A detour: a few pixels alone are a click.
    _mouse(overlay, "MouseMove", QPoint(x + 60, y + 60) + grip)
    _mouse(overlay, "MouseMove", QPoint(x, y) + grip)
    assert _at(overlay) == (x, y), "the icon does not follow the pointer"


def _let_go(overlay) -> None:
    from PySide6.QtCore import QPoint

    _mouse(overlay, "MouseButtonRelease", overlay.win.pos() + QPoint(5, 5))


def _mouse(overlay, kind: str, at) -> None:
    from PySide6.QtCore import QEvent, QPointF, Qt
    from PySide6.QtGui import QMouseEvent
    from PySide6.QtWidgets import QApplication

    left, win = Qt.MouseButton.LeftButton, overlay.win
    QApplication.sendEvent(win, QMouseEvent(
        QEvent.Type[kind], QPointF(at - win.pos()), QPointF(at), left, left,
        Qt.KeyboardModifier.NoModifier,
    ))


def _become(overlay, stub, shape: str | None = None, size: str | None = None) -> None:
    """Save another shape or size in Settings: the calls of `App.apply_settings`."""
    ocfg = stub.cfg["overlay"]
    ocfg.update({k: v for k, v in (("shape", shape), ("size", size)) if v})
    overlay.apply_size()
    overlay.apply_style()


def _is_whole(overlay, area) -> bool:
    return area.contains(overlay.win.geometry())


# ------------------------------------------------------------------- the place


def wide_shapes_grow_towards_the_middle() -> None:
    """A wide icon is three round ones wide at most and keeps the round one's
    outer edge and height on the screen, wherever that is. The way back ends on
    the same pixel. All of it for screens left of and above the main one, too."""
    from .icon_shapes import home_of, icon_box, window_at

    for desk, size, shape in itertools.product(_DESKS, _SIZES.values(), _SHAPES):
        width, height = icon_box(shape, size)
        assert width <= 3 * size and height <= size, (shape, size, width, height)
        assert (width, height) == (size, size) or shape != "round"
        for screen in desk:
            geo = _Screen(*screen).geometry()
            middle = geo.left() + geo.width() / 2
            across = (*range(geo.left() - size, geo.right() + size, 37), geo.right() - size + 1)
            for x, y in itertools.product(across, (geo.top() - 9, geo.top(), geo.bottom() - size)):
                left, top = window_at((x, y), shape, size, geo)
                case = (screen[0], shape, size, x, y, left, top)
                if x + size / 2 > middle:
                    assert left + width == x + size and left <= x, case
                else:
                    assert left == x, case
                assert abs((top + height / 2) - (y + size / 2)) <= 0.5, case
                home = home_of((x, y), shape, size, geo)
                assert window_at(home, shape, size, geo) == (x, y), case
                outer = x + width - size if x + width / 2 > middle else x
                assert home[0] == outer, (case, home, "not at the outer end")


def _spots(area, width: int, height: int):
    """Places a window can be dropped at: well inside, flush with each corner,
    and over an edge on purpose."""
    left, top = area.left(), area.top()
    right, bottom = area.right() + 1 - width, area.bottom() + 1 - height
    yield from ((left + 300, top + 200), (right - 300, bottom - 200))
    yield from itertools.product((left, right), (top, bottom))
    yield from ((left - width // 3, top + 90), (right + width // 3, bottom - 90))
    yield from ((left + 400, top - height // 3), (right - 400, bottom + height // 3))


def shape_alone_never_moves_the_icon() -> None:
    """Round, one line, two lines and back is the same pixel, for an icon parked
    anywhere, and nothing of it is saved. A round icon that sticks out only
    because it is taller than the line is shown whole meanwhile. After a restart
    all of it holds for the place on the screen that the icon was pulled to."""
    from .icon_shapes import icon_box

    for desk, start in itertools.product(_DESKS, _SHAPES):
        with _screens(desk) as screens, _overlay(shape=start) as (overlay, stub, saved):
            box = icon_box(start, 64)
            for screen in screens:
                area = screen.geometry()
                for spot in _spots(area, *box):
                    _drop(overlay, *spot)
                    assert _at(overlay) == spot, "it jumps when it is let go"
                    whole = _is_whole(overlay, area)
                    before = dict(stub.cfg["overlay"], shape=None)
                    assert before["screen"] == screen.name(), (spot, before["screen"])
                    saved.clear()
                    for shape in (*_SHAPES, *reversed(_SHAPES), start):
                        case = (screen.name(), start, spot, shape, _at(overlay))
                        _become(overlay, stub, shape)
                        assert overlay.win.mic.icon_shape == shape, case
                        size = (overlay.win.width(), overlay.win.height())
                        assert size == icon_box(shape, 64), case
                        assert overlay.win.mic.geometry() == overlay.win.rect(), case
                        assert area.contains(overlay.win.geometry().center()), case
                        if whole:
                            assert _is_whole(overlay, area), (case, "sticks out")
                        if shape == start:
                            assert _at(overlay) == spot, (case, "not back")
                        if "round" not in (shape, start):
                            assert overlay.win.x() == spot[0], (case, "overhang lost")
                    overlay.reapply_position()
                    again = _at(overlay)
                    for shape in (start, *_SHAPES, start):
                        _become(overlay, stub, shape)
                        case = (screen.name(), start, spot, shape, _at(overlay))
                        assert _is_whole(overlay, area), (case, "sticks out after a restart")
                    assert _at(overlay) == again, (case, again)
                    assert not saved and dict(stub.cfg["overlay"], shape=None) == before, spot


def saved_place_is_the_round_icon_s() -> None:
    """config.json holds the round icon's place in every shape, so an icon in
    any other shape starts where it belongs. A bar that lies across two
    monitors stays with the one that has its middle."""
    from .icon_shapes import home_of, icon_box
    from .overlay import Overlay

    for shape in ("line", "card"):
        with _screens(_DESKS[1]) as (main, left), _overlay(shape=shape) as (overlay, stub, _saved):
            ocfg = stub.cfg["overlay"]
            for screen, spot in ((main, (1500, 300)), (left, (-1200, 900)), (main, (40, 500))):
                geo = screen.geometry()
                _drop(overlay, *spot)
                home = home_of(spot, shape, 64, geo)
                assert (ocfg["x"], ocfg["y"]) == home, (shape, spot)
                inside = (home[0] - geo.left(), home[1] - geo.top())
                assert (ocfg["rel_x"], ocfg["rel_y"]) == inside, (shape, spot)
                for then in _SHAPES:
                    ocfg["shape"] = then
                    restarted = Overlay(stub)
                    _become(overlay, stub, then)
                    assert _at(restarted) == _at(overlay), (shape, spot, then)
                    assert restarted.win.size() == overlay.win.size()
                    restarted.destroy()
                _become(overlay, stub, shape)

            # Dropped across the border, its middle still on the left one: the
            # round icon's place is on the right one.
            _drop(overlay, -100, 600)
            assert ocfg["screen"] == "LEFT" and ocfg["x"] >= 0, (ocfg["screen"], ocfg["x"])
            _become(overlay, stub, size="large")
            assert _is_whole(overlay, left.geometry()), overlay.win.geometry()
            _become(overlay, stub, size="normal")
            restarted = Overlay(stub)
            assert _is_whole(restarted, left.geometry()), restarted.win.geometry()
            restarted.destroy()
            assert icon_box(shape, 64)[0] == overlay.win.width()


def size_and_shape_change_in_one_move() -> None:
    """The icon grows around the round icon's centre and onto its monitor, and
    is saved once. No step in between is to be seen, whatever changes together:
    the window shows nothing until the new picture is in it."""
    from PySide6.QtCore import QEvent, QObject
    from PySide6.QtWidgets import QApplication

    class _Watch(QObject):
        def eventFilter(self, win, event):  # noqa: N802 (Qt naming)
            if event.type() in (QEvent.Type.Move, QEvent.Type.Resize):
                seen.append(win.geometry().getRect())
            if event.type() in (QEvent.Type.Resize, QEvent.Type.Paint):
                drawn.append((event.type().name, win.windowOpacity()))
            return False

    class _Fails(QObject):
        def eventFilter(self, mic, event):  # noqa: N802 (Qt naming)
            if event.type() == QEvent.Type.Paint and not mic.window().windowOpacity():
                raise RuntimeError("the self-test lets one picture fail")
            return False

    seen: list[tuple] = []
    drawn: list[tuple] = []
    with _screens(_DESKS[1]) as (main, left), _overlay() as (overlay, stub, saved):
        ocfg, watch = stub.cfg["overlay"], _Watch()
        overlay.set_visible(True)
        QApplication.processEvents()
        overlay.win.installEventFilter(watch)
        for screen, spot in ((main, (900, 400)), (left, (-300, 700)), (main, (1856, 1016))):
            _become(overlay, stub, "round", "normal")
            _drop(overlay, *spot)
            for size, shape in (("large", "line"), ("small", "card"), ("normal", "round"),
                                ("small", "line"), ("large", "round")):
                was, px = (ocfg["x"], ocfg["y"]), overlay.win.width()
                old = {"round": px}.get(overlay.win.mic.icon_shape, px // 3)
                for events in (saved, seen, drawn):
                    events.clear()
                _become(overlay, stub, shape, size)
                case = (spot, size, shape)
                assert drawn[:2] == [("Resize", 0.0), ("Paint", 0.0)], (case, drawn)
                assert overlay.win.windowOpacity() == 1.0, case
                assert saved == [(ocfg["x"], ocfg["y"])], (case, saved)
                assert seen and set(seen) == {overlay.win.geometry().getRect()}, (case, seen)
                assert _is_whole(overlay, screen.geometry()), case
                if spot != (1856, 1016):
                    grown = (_SIZES[size] - old) // 2
                    assert (ocfg["x"] + grown, ocfg["y"] + grown) == was, case
                saved.clear()
                _become(overlay, stub, shape, size)
                assert not saved, (case, "the same settings again are no change")
        # Never moved: the corner is computed anew, and stays unsaved.
        for key in ("x", "y", "screen", "rel_x", "rel_y"):
            ocfg[key] = None
        for size, shape in (("small", "line"), ("large", "card"), ("normal", "line")):
            _become(overlay, stub, shape, size)
            corner = 1920 - 1 - 24, 1080 - _TASKBAR - 1 - 120 - _SIZES[size] // 2
            geo = overlay.win.geometry()
            assert geo.x() + geo.width() == corner[0], (size, shape, geo)
            assert abs(geo.y() + geo.height() / 2 - corner[1]) <= 1, (size, shape, geo)
        assert not saved and ocfg["x"] is None
        # A picture that fails does not leave an icon behind that nobody sees.
        fails = _Fails()
        overlay.win.mic.installEventFilter(fails)
        with contextlib.suppress(RuntimeError):
            _become(overlay, stub, "round", "normal")
        assert overlay.win.windowOpacity() == 1.0, "invisible for good"


def wide_icon_finds_its_way_back() -> None:
    """Reset, a factory reset, an unplugged monitor and an unusable saved place
    end where they do for the round icon, in every shape."""
    for shape in _SHAPES:
        with _screens(_DESKS[2]) as screens, _overlay(shape=shape) as (overlay, stub, saved):
            (main, above), ocfg = screens, stub.cfg["overlay"]
            first = _at(overlay)
            _drop(overlay, 1700, -900)
            overlay.reset_position()
            assert _at(overlay) == first and ocfg["screen"] == "MAIN", (shape, _at(overlay))
            home = (1365 - 64 - 24, 767 - _TASKBAR - 64 - 120)
            assert saved[-1] == (ocfg["x"], ocfg["y"]) == home, (shape, saved)

            # Unplugged: parked where it can be seen, until that monitor is back.
            for spot in ((1700, -900), (-200, -1300)):
                _drop(overlay, *spot)
                saved.clear()
                screens.remove(above)
                overlay._on_screens_settled()
                assert _is_whole(overlay, main.availableGeometry()), (shape, _at(overlay))
                assert overlay.place._timer.isActive(), "given up on"
                screens.append(above)
                overlay.place._retry()
                assert _at(overlay) == spot, (shape, spot, _at(overlay))
                assert not saved and not overlay.place._timer.isActive()

            # Not known by name, saved by an older version: taken as it is, and
            # its monitor noted. A bar that hangs over the edge counts as there
            # although the round icon's place is off every screen.
            spot = (-300 - overlay.win.width() // 3, -1300)
            _drop(overlay, *spot)
            ocfg["screen"] = ocfg["rel_x"] = ocfg["rel_y"] = None
            overlay.reapply_position()
            assert _at(overlay) == spot and ocfg["screen"] == "ABOVE", (shape, _at(overlay))

            for x, y in (("left", 3), (float("inf"), 3), (2**31 - 1, 2**31 - 1), (None, None)):
                ocfg["screen"] = ocfg["rel_x"] = ocfg["rel_y"] = None
                ocfg["x"], ocfg["y"] = x, y
                overlay.reapply_position()
                parked = (x, y) == (2**31 - 1, 2**31 - 1)
                assert (_at(overlay) == first) is not parked, (shape, x, y, _at(overlay))
                assert _is_whole(overlay, main.availableGeometry()), (shape, x, y)

        # Two monitors nothing tells apart: dropped across their border, the
        # icon stays on the one that has its middle.
        twins = (("TWIN", 0, 0, 1920, 1080), ("TWIN", 1920, 0, 1920, 1080))
        with _screens(twins) as screens, _overlay(shape=shape) as (overlay, _stub, _saved):
            for x in range(1700, 1950, 20):
                _drop(overlay, x, 500)
                middle = overlay.win.geometry().center()
                its_own = next(s for s in screens if s.geometry().contains(middle))
                overlay.reapply_position()
                assert _is_whole(overlay, its_own.geometry()), (shape, x, _at(overlay))


def held_icon_stays_under_the_pointer() -> None:
    """Whatever is saved or plugged in while the icon is dragged waits until it
    is let go, and then grows from where it was dropped."""
    with _screens(_DESKS[1]) as (main, _left), _overlay() as (overlay, stub, saved):
        ocfg = stub.cfg["overlay"]
        _hold(overlay, 1500, 500)
        _become(overlay, stub, "line", "large")
        overlay._on_screens_settled()
        assert overlay.win.geometry().getRect() == (1500, 500, 64, 64), overlay.win.geometry()
        assert not saved
        _let_go(overlay)
        assert overlay.win.mic.icon_shape == "line"
        # The round icon's right edge at the large size, and its middle.
        geo = overlay.win.geometry()
        assert geo.x() + geo.width() == 1500 + 64 + 16, geo
        assert geo.y() + geo.height() // 2 == 500 + 32, geo
        assert (ocfg["x"], ocfg["y"]) == (1500 - 16, 500 - 16)

        # On the other half of the screen the next shape grows the other way.
        _drop(overlay, 100, 300)
        _become(overlay, stub, "round")
        assert overlay.win.x() == 100, overlay.win.geometry()
        assert not stub.posts, "a drag is no click"


# ------------------------------------------------------------------- the texts


def texts_reach_the_icon_or_the_bubble() -> None:
    """The icon is told every text in every shape. A bubble appears beside the
    round one and at the mouse pointer, and only there "Listening…" and the like
    can be read: the icon has words of its own for them."""
    from .app import App

    for shape, anchor in itertools.product(_SHAPES, ("icon", "cursor")):
        with _overlay(shape=shape, preview_anchor=anchor, live_preview=True,
                      preview_seconds=9) as (overlay, _stub, _saved):
            caption, case = overlay.win.mic.caption, (shape, anchor)
            bubbles = shape == "round" or anchor == "cursor"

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
            assert caption.live == "Please check the offer", (case, caption.live)
            assert bubble() == ("Please check the offer" if bubbles else None), (case, bubble())
            app = types.SimpleNamespace(overlay=overlay, state="recording")
            App._handle(app, "preview_stopped", ("Please check the offer", "(still recording)"))
            said = "Please check the offer\n(still recording)" if bubbles else None
            assert bubble() == said, (case, bubble())
            anim = overlay.win.mic.anim
            shown = caption.wanted(anim, True).text
            assert shown == "Please check the offer (live text stopped)", (case, shown)

            overlay.set_state("processing")
            shown = caption.wanted(anim, True).text
            assert shown == "Please check the offer", (case, shown)
            assert caption.clock is None, (case, "the clock of the take goes on")
            assert caption.live == "Please check the offer", (case, "words lost")
            assert bubble() == ("Transcribing…" if bubbles else None), (case, bubble())
            overlay.set_elapsed(4)
            assert caption.clock == "0:04", (case, caption.clock)
            assert bubble() == ("Transcribing for 0:04…" if bubbles else None), (case, bubble())
            assert caption.live == "Please check the offer", (case, "a placeholder on the icon")

            overlay.flash("Please check the offer.")
            assert overlay.win.mic.shows_transcript is (shape != "round"), case
            assert shape == "round" or caption.seconds == 9, (case, caption.seconds)
            assert bubble() == ("Please check the offer." if bubbles else None), (case, bubble())
            assert overlay._flash_timer.isActive() is bubbles, case
            overlay.set_state("idle")
            assert caption.clock is None and caption.live == "", (case, "left from the last take")
            assert overlay.win.mic.shows_transcript is (shape != "round"), case

            overlay.set_visible(False)
            overlay.flash("Nobody can see this.")
            assert not overlay.win.mic.shows_transcript, (case, "a hidden icon")
            assert (bubble() is None) is (anchor == "icon"), (case, bubble())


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


def bubble_goes_when_the_icon_becomes_a_bar() -> None:
    """The bubble comes along when the app moves the icon. Saved in the middle of
    a take, a bar has the words at once and the bubble is gone; round again, the
    next words bring it back."""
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
    ("wide icon grows towards the middle", wide_shapes_grow_towards_the_middle),
    ("icon shape alone never moves the icon", shape_alone_never_moves_the_icon),
    ("saved icon place is the round icon's", saved_place_is_the_round_icon_s),
    ("icon size and shape change in one move", size_and_shape_change_in_one_move),
    ("wide icon finds its way back", wide_icon_finds_its_way_back),
    ("held icon stays under the pointer", held_icon_stays_under_the_pointer),
    ("texts reach the icon or the bubble", texts_reach_the_icon_or_the_bubble),
    ("transcript stays on the icon for its time", transcript_stays_on_the_icon_for_its_time),
    ("bubble goes when the icon becomes a bar", bubble_goes_when_the_icon_becomes_a_bar),
    ("icon at rest names the saved hotkey", icon_at_rest_names_the_saved_hotkey),
]
