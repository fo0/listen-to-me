"""Where the floating icon's window is, and how it finds its way back there.

The place is that of the round icon, its "home", whatever `overlay.shape` is
(`icon_shapes.py`). It is saved as desktop coordinates *and* as the monitor the
icon was left on plus the offset inside it: the coordinates of a screen move
whenever the arrangement, a resolution or the primary screen changes, the
monitor someone dragged the icon onto does not.
"""

from __future__ import annotations

import logging
from collections.abc import Callable

from PySide6.QtCore import QPoint, QRect, QTimer
from PySide6.QtGui import QGuiApplication

from .icon_shapes import ROUND, home_of, icon_box, pulled_in, window_at

log = logging.getLogger(__name__)

_RETRY_MS = 2_000  # look again while the saved monitor is still missing
_RETRY_LIMIT = 15  # …for ~30 s after start; later hot-plug arrives as a signal


def _screen_key(screen) -> str:
    """A stable identity for one physical monitor.

    Desktop coordinates are not one, and Windows hands out the device names
    (``\\\\.\\DISPLAY1``, …) in whatever order it enumerates the adapters, which
    may change with a reboot. The EDID identity does not. Falls back to the
    device name for screens that report no EDID at all (virtual displays, the
    offscreen platform), and to nothing when even that is empty — a key every
    screen shares would "match" the wrong monitor, so an empty one has to
    disable the anchor and leave the coordinates in charge.
    """
    parts = [
        (screen.manufacturer() or "").strip(),
        (screen.model() or "").strip(),
        (screen.serialNumber() or "").strip(),
    ]
    key = "|".join(parts)
    return key if key.strip("|") else (screen.name() or "").strip()


def _default_corner(size: int, geo) -> tuple[int, int]:
    """The icon's place on `geo` until the user picks one: bottom right, clear
    of the taskbar. Shared by the first-run placement and "Reset position", so
    the two can never drift apart."""
    return geo.right() - size - 24, geo.bottom() - size - 120


class IconPlace:
    """The place of the icon's window `win`, and the size and shape it has.
    Reads and writes the position in the `overlay` section of `app.cfg`;
    `moved` is called after every move that was not the user's."""

    def __init__(self, app, win, size: int, shape: str, moved: Callable[[], None]) -> None:
        self._app = app
        self._win = win
        self._moved = moved
        self.size, self.shape = self._wanted = size, shape
        # The home, the rectangle of the screen the icon belongs to, and the
        # shape it had when this place was chosen. The screen has to be kept:
        # the home of a wide icon at the edge between two monitors can be on
        # the other one.
        self._home = (0, 0)
        self._area = QRect()
        self._chosen_as = shape
        self._retries = 0
        self._timer = QTimer(win)  # looks for a monitor that is not up yet
        self._timer.timeout.connect(self._retry)

    def reset(self) -> None:
        """Put the icon back in the default corner of the primary screen and
        save that: the way out for one that was dragged, which nothing limits,
        to where it is hard to grab again."""
        self._to_default_corner()
        self._save()

    def restore(self) -> None:
        """Put the icon where the user left it, and keep looking for a while if
        the monitor it belongs on is not up yet.

        At logon the app is running before Windows has finished bringing up the
        secondary displays, so a position on one of them lands on no screen and
        falls back to the primary. Without the retry the icon would stay there.
        """
        if self._win.dragging:
            # Whatever the drag ends on is saved on release; moving the window
            # now would only fight the pointer.
            return
        if self._apply_saved():
            self._timer.stop()
            self._anchor_a_legacy_position()
        else:
            self._retries = 0
            self._timer.start(_RETRY_MS)

    def change(self, size: int, shape: str) -> None:
        """Make the icon `size` px large and give it `shape`, in one move.

        Another shape alone leaves the home where it is and saves nothing. With
        another size the home grows or shrinks around its own centre, so the
        icon stays where the user parked it, and is then pulled back onto its
        monitor. A position the user chose is saved again (its top left corner
        moved); the never-saved first-run corner is computed anew and stays
        unsaved, like a first launch leaves it.

        While the icon is dragged it has to wait (`catch_up`), or the pointer
        would lose the icon.
        """
        self._wanted = size, shape
        if self._win.dragging or (size, shape) == (self.size, self.shape):
            return
        grows, inwards = size != self.size, (self.size - size) // 2
        self.size, self.shape = size, shape
        if not grows:
            self._show(self._in_new_shape())
            return
        ocfg = self._app.cfg["overlay"]
        if ocfg.get("x") is None or ocfg.get("y") is None:
            self._to_default_corner()
            return
        x, y = self._home
        self._put((x + inwards, y + inwards), self._area, inside=self._area)
        self._save()

    def catch_up(self) -> None:
        """Make the change that came in the middle of a drag."""
        self.change(*self._wanted)

    def dropped(self) -> None:
        """The user let go of the icon: this is its place now."""
        screen = self._screen_here()
        if screen is not None:
            self._area = screen.geometry()
        window = (self._win.x(), self._win.y())
        self._home = home_of(window, self.shape, self.size, self._area)
        self._chosen_as = self.shape
        self._save()

    def on_any_screen(self) -> bool:
        """Whether the centre of the icon is on a screen right now."""
        center = self._win.frameGeometry().center()
        return any(s.geometry().contains(center) for s in QGuiApplication.screens())

    def stop(self) -> None:
        self._timer.stop()

    # -------------------------------------------------------------- the window

    def _put(self, home: tuple[int, int], area, inside=None) -> None:
        """Make `home` the icon's place, on the screen `area`. `inside` is what
        the window must not hang over; the home then moves along with it."""
        x, y = window_at(home, self.shape, self.size, area)
        self._home, self._area, self._chosen_as = home, area, self.shape
        if inside is not None:
            window = pulled_in((x, y), self.shape, self.size, inside)
            self._home = (home[0] + window[0] - x, home[1] + window[1] - y)
            x, y = window
        self._show((x, y))

    def _show(self, window: tuple[int, int]) -> None:
        self._win.take_place(self.shape, QRect(*window, *icon_box(self.shape, self.size)))
        self._moved()

    def _in_new_shape(self) -> tuple[int, int]:
        """Where the window goes in another shape than the place was chosen in.

        It may hang over an edge as far as it did when it was dropped, on
        purpose then, and with its centre on the screen. Anything beyond that
        comes from the shape alone (the round icon is taller than the line), so
        the window is pulled in. The home stays: back in its old shape, the
        icon finds its old place.
        """
        window = window_at(self._home, self.shape, self.size, self._area)
        if self.shape == self._chosen_as:
            return window
        chosen = QRect(
            *window_at(self._home, self._chosen_as, self.size, self._area),
            *icon_box(self._chosen_as, self.size),
        )
        width, height = ((side - 1) // 2 for side in icon_box(self.shape, self.size))
        visible = self._area.adjusted(-width, -height, width, height)
        # One pixel more: `pulled_in` stops short of the right and lower edge.
        room = self._area.united(chosen).intersected(visible).adjusted(0, 0, 1, 1)
        return pulled_in(window, self.shape, self.size, room)

    def _to_default_corner(self) -> None:
        screen = QGuiApplication.primaryScreen()
        self._put(_default_corner(self.size, screen.availableGeometry()), screen.geometry())

    # --------------------------------------------------------------- the screen

    def _screen_here(self):
        """The screen that has the window's centre, else the one Qt names."""
        box = self._win.geometry()
        center = QPoint(box.x() + box.width() // 2, box.y() + box.height() // 2)
        return QGuiApplication.screenAt(center) or self._win.screen()

    def _screen_of(self, home: tuple[int, int], screens):
        """The one of `screens` that has the icon's centre with that `home`."""
        for shape in dict.fromkeys((ROUND, self.shape)):
            width, height = icon_box(shape, self.size)
            for screen in screens:
                geo = screen.geometry()
                x, y = window_at(home, shape, self.size, geo)
                x, y = x + width // 2, y + height // 2
                if geo.left() <= x <= geo.right() and geo.top() <= y <= geo.bottom():
                    return screen
        return None

    # ------------------------------------------------------------ the saved one

    def _save(self) -> None:
        """Persist the home, as desktop coordinates and inside its monitor."""
        ocfg = self._app.cfg["overlay"]
        ocfg["x"], ocfg["y"] = x, y = self._home
        screen = self._screen_here()
        key = _screen_key(screen) if screen is not None else ""
        if key:
            geo = screen.geometry()
            ocfg["screen"] = key
            ocfg["rel_x"], ocfg["rel_y"] = x - geo.left(), y - geo.top()
        else:
            # Nothing to anchor to: drop a stale anchor rather than keep one
            # that now points somewhere else.
            ocfg["screen"] = ocfg["rel_x"] = ocfg["rel_y"] = None
        # Wherever the icon is now is what the user chose: a pending restore of
        # the older position must not move it away again.
        self._timer.stop()
        if not self._app.cfg.save():  # logs its own reason
            log.warning("the overlay position was not persisted")

    def _saved_int(self, key: str) -> int | None:
        """One saved coordinate, or None when it is missing or unusable.

        They all default to None, so `_coerce` passes hand-edited values through
        unvalidated, and Qt geometry is C-int. A broken value must cost the
        saved position, never the whole floating icon.
        """
        value = self._app.cfg["overlay"].get(key)
        if value is None:
            return None
        try:
            coord = int(value)
            if abs(coord) >= 2**31:
                raise ValueError("coordinate out of C-int range")
        except (TypeError, ValueError, OverflowError):
            log.warning("ignoring an unusable saved overlay %s %r", key, value)
            return None
        return coord

    def _saved_screen(self, x: int | None, y: int | None, rel_x: int | None, rel_y: int | None):
        """The monitor the icon was last left on, matched by identity — or None
        when none was saved or that monitor is not connected right now."""
        key = self._app.cfg["overlay"].get("screen")
        if not isinstance(key, str) or not key.strip():
            return None
        matches = [s for s in QGuiApplication.screens() if _screen_key(s) == key]
        if len(matches) > 1 and x is not None and y is not None:
            # Two monitors of the same model without an EDID serial share an
            # identity; the saved desktop coordinates break the tie. Where the
            # offset fits them, that is the monitor it was measured from: the
            # home of a bar near the border can be on the other one.
            for screen in matches:
                geo = screen.geometry()
                if (x - geo.left(), y - geo.top()) == (rel_x, rel_y):
                    return screen
            return self._screen_of((x, y), matches) or matches[0]
        return matches[0] if matches else None

    def _apply_saved(self) -> bool:
        """Move the icon where the user last left it. Returns whether that
        position could be honoured — False means the monitor it names is not
        there (yet) and the icon had to be parked somewhere else meanwhile.

        The saved monitor identity wins over the saved desktop coordinates: the
        monitor someone dragged the icon onto is what they actually chose.
        """
        x, y = self._saved_int("x"), self._saved_int("y")
        rel_x, rel_y = self._saved_int("rel_x"), self._saved_int("rel_y")
        screen = self._saved_screen(x, y, rel_x, rel_y)
        if screen is not None and rel_x is not None and rel_y is not None:
            geo = screen.geometry()
            # Clamped to that monitor: a resolution smaller than at save time
            # would otherwise put the icon outside the screen it belongs on.
            self._put((geo.left() + rel_x, geo.top() + rel_y), geo, inside=geo)
            return True
        if x is None or y is None:
            self._to_default_corner()  # never saved: first-run corner
            return True
        screen = self._screen_of((x, y), QGuiApplication.screens())
        if screen is not None:
            # No usable identity (a position saved by an older build) but the
            # coordinates still land on a screen: keep them verbatim.
            self._put((x, y), screen.geometry())
            return True
        # The saved spot is on no screen at the moment: a monitor unplugged,
        # asleep, or simply not up yet. Park it on the primary for now and
        # report the position as unhonoured so the caller looks again.
        screen = QGuiApplication.primaryScreen()
        self._put((x, y), screen.geometry(), inside=screen.availableGeometry())
        return False

    def _retry(self) -> None:
        if self._win.dragging:
            return  # try again on the next tick, once the pointer is free
        self._retries += 1
        if self._apply_saved() or self._retries >= _RETRY_LIMIT:
            # Give up quietly: a monitor that returns later still arrives as a
            # signal, which restores the position from scratch.
            self._timer.stop()

    def _anchor_a_legacy_position(self) -> None:
        """Record which monitor a position saved before this anchor existed
        belongs to, or the icon is misplaced once the monitors are rearranged.
        Only for a position the user chose, and only after a *successful*
        placement: this must not overwrite it with a fallback spot."""
        ocfg = self._app.cfg["overlay"]
        if ocfg.get("screen") is not None or ocfg.get("x") is None or ocfg.get("y") is None:
            return
        self._save()
