"""Where the floating icon's window is, and how it finds its way back there.

The position is saved as desktop coordinates *and* as the monitor the icon was
left on plus the offset inside it: the coordinates of a screen move whenever the
arrangement, a resolution or the primary screen changes, the monitor someone
dragged the icon onto does not.
"""

from __future__ import annotations

import logging
from collections.abc import Callable

from PySide6.QtCore import QPoint, QTimer
from PySide6.QtGui import QGuiApplication

log = logging.getLogger(__name__)

_RETRY_MS = 2_000  # look again while the saved monitor is still missing
_RETRY_LIMIT = 15  # …for ~30 s after start; later hot-plug arrives as a signal


def _screen_key(screen) -> str:
    """A stable identity for one physical monitor.

    Desktop coordinates are not one: a monitor's geometry moves whenever the
    arrangement, a resolution or the primary screen changes, and Windows hands
    out the device names (``\\\\.\\DISPLAY1``, …) in whatever order it
    enumerates the adapters, which is not guaranteed to survive a reboot. The
    EDID identity does survive all of that, so the saved position is anchored
    to it. Falls back to the device name for screens that report no EDID at all
    (virtual displays, the offscreen platform), and to nothing when even that is
    empty — a key every screen shares would "match" the wrong monitor, so an
    empty one has to disable the anchor and leave the coordinates in charge.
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
    """The place of the icon's window `win`. Reads and writes the position in
    the `overlay` section of `app.cfg`; `moved` is called after every move that
    was not the user's."""

    def __init__(self, app, win, moved: Callable[[], None]) -> None:
        self._app = app
        self._win = win
        self._moved = moved
        self._retries = 0
        # Retries the saved position while the monitor it names is still coming
        # up — see restore.
        self._timer = QTimer(win)
        self._timer.timeout.connect(self._retry)

    def reset(self) -> None:
        """Put the icon back in the default corner of the primary screen and
        persist that.

        Dragging is deliberately unconstrained — the always-on-top icon is
        allowed to park over a taskbar — and a saved position is kept as long
        as the icon's *centre* lands on any screen. Together that leaves the
        icon strandable: dragged until only a sliver is on screen it becomes
        hard to grab again, and a position on a monitor that is later
        rearranged can put it somewhere awkward on every launch. Until now the
        only ways out were dragging it back (if you can hit it) or hand-editing
        overlay.x/y in config.json.
        """
        self._to_default_corner()
        self._moved()
        self.save()

    def restore(self) -> None:
        """Put the icon where the user left it, and keep looking for a while if
        the monitor it belongs on is not up yet.

        At logon the app is running before Windows has finished bringing up the
        secondary displays, so a position on one of them lands on no screen and
        falls back to the primary. Without the retry that fallback is permanent
        — which is why the icon used to be back on the main screen after every
        reboot even though the position had been saved correctly.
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
        self._moved()

    def resize(self, size: int) -> None:
        """Make the icon `size` px large.

        It grows or shrinks around its own centre, so it stays where the user
        parked it rather than spreading towards the bottom right, and is then
        pulled back onto its monitor if the bigger size would hang over an
        edge. A position the user chose is saved again (the top-left corner
        moved with the resize); the never-saved first-run corner is recomputed
        for the new size and stays unsaved, like a first launch leaves it.
        """
        win = self._win
        old = win.width()
        if size == old:
            return
        ocfg = self._app.cfg["overlay"]
        saved = ocfg.get("x") is not None and ocfg.get("y") is not None
        x, y = win.x() + (old - size) // 2, win.y() + (old - size) // 2
        win.set_icon_size(size)
        if not saved:
            self._to_default_corner()
            self._moved()
            return
        half = size // 2
        screen = QGuiApplication.screenAt(QPoint(x + half, y + half)) or win.screen()
        if screen is not None:
            geo = screen.geometry()
            x = max(geo.left(), min(x, geo.right() - size))
            y = max(geo.top(), min(y, geo.bottom() - size))
        win.move(x, y)
        self._moved()
        self.save()

    def save(self) -> None:
        """Persist where the icon is — as desktop coordinates *and* as the
        monitor it sits on plus the offset inside it, so the next start finds
        that monitor again even when its desktop coordinates have changed."""
        ocfg = self._app.cfg["overlay"]
        x, y = self._win.x(), self._win.y()
        ocfg["x"], ocfg["y"] = x, y
        half = self._win.width() // 2
        center = QPoint(x + half, y + half)
        screen = QGuiApplication.screenAt(center) or self._win.screen()
        key = _screen_key(screen) if screen is not None else ""
        if key:
            geo = screen.geometry()
            ocfg["screen"] = key
            ocfg["rel_x"], ocfg["rel_y"] = x - geo.left(), y - geo.top()
        else:
            # Nothing to anchor to (no screen there, or one that reports no
            # identity at all): drop a stale anchor rather than keep one that
            # now points somewhere else.
            ocfg["screen"] = ocfg["rel_x"] = ocfg["rel_y"] = None
        # Wherever the icon is now is what the user chose: a pending restore of
        # the older position must not move it away again.
        self._timer.stop()
        if not self._app.cfg.save():  # logs its own reason
            log.warning("the overlay position was not persisted")

    def on_any_screen(self, x: int | None = None, y: int | None = None) -> bool:
        """Whether the icon's centre lands on a screen — for the position at
        `x`/`y` when given, for where the icon is now otherwise."""
        if x is None or y is None:
            center = self._win.frameGeometry().center()
        else:
            half = self._win.width() // 2
            center = QPoint(x + half, y + half)
        return any(s.geometry().contains(center) for s in QGuiApplication.screens())

    def stop(self) -> None:
        self._timer.stop()

    # ------------------------------------------------------------ the saved one

    def _to_default_corner(self) -> None:
        geo = QGuiApplication.primaryScreen().availableGeometry()
        self._win.move(*_default_corner(self._win.width(), geo))

    def _saved_int(self, key: str) -> int | None:
        """One saved coordinate, or None when it is missing or unusable.

        The overlay coordinates all default to None, so `_coerce` passes
        hand-edited values through unvalidated (Infinity raises OverflowError
        in int()), and Qt geometry is C-int — an out-of-range value would raise
        from move()/contains() far from here. A broken value must cost the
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

    def _saved_screen(self, x: int | None, y: int | None):
        """The monitor the icon was last left on, matched by identity — or None
        when none was saved or that monitor is not connected right now."""
        key = self._app.cfg["overlay"].get("screen")
        if not isinstance(key, str) or not key.strip():
            return None
        matches = [s for s in QGuiApplication.screens() if _screen_key(s) == key]
        if len(matches) > 1 and x is not None and y is not None:
            # Two monitors of the same model without an EDID serial share an
            # identity; the saved desktop coordinates break the tie.
            half = self._win.width() // 2
            center = QPoint(x + half, y + half)
            for screen in matches:
                if screen.geometry().contains(center):
                    return screen
        return matches[0] if matches else None

    def _apply_saved(self) -> bool:
        """Move the icon where the user last left it. Returns whether that
        position could be honoured — False means the monitor it names is not
        there (yet) and the icon had to be parked somewhere else meanwhile.

        The saved monitor identity wins over the saved desktop coordinates: the
        coordinates of a screen move whenever the arrangement, a resolution or
        the primary screen changes, while the monitor someone dragged the icon
        onto is what they actually chose.
        """
        x, y = self._saved_int("x"), self._saved_int("y")
        rel_x, rel_y = self._saved_int("rel_x"), self._saved_int("rel_y")
        screen = self._saved_screen(x, y)
        size = self._win.width()
        if screen is not None and rel_x is not None and rel_y is not None:
            geo = screen.geometry()
            # Clamped to that monitor: a resolution smaller than at save time
            # would otherwise put the icon outside the screen it belongs on.
            self._win.move(
                max(geo.left(), min(geo.left() + rel_x, geo.right() - size)),
                max(geo.top(), min(geo.top() + rel_y, geo.bottom() - size)),
            )
            return True
        if x is None or y is None:
            self._to_default_corner()  # never saved: first-run corner
            return True
        if self.on_any_screen(x, y):
            # No usable identity (a position saved by an older build) but the
            # coordinates still land on a screen: keep them verbatim. Clamping
            # against the primary would drag an icon parked on a secondary
            # monitor back onto the primary's edge on every launch. Full
            # geometry(), same criterion as the watchdog — the drag path lets
            # the always-on-top icon park over a taskbar on purpose.
            self._win.move(x, y)
            return True
        # The saved spot is on no screen at the moment: a monitor unplugged,
        # asleep, or simply not up yet. Park it on the primary for now and
        # report the position as unhonoured so the caller looks again.
        geo = QGuiApplication.primaryScreen().availableGeometry()
        self._win.move(
            max(geo.left(), min(x, geo.right() - size)),
            max(geo.top(), min(y, geo.bottom() - size)),
        )
        return False

    def _retry(self) -> None:
        if self._win.dragging:
            return  # try again on the next tick, once the pointer is free
        self._retries += 1
        placed = self._apply_saved()
        if placed:
            self._moved()
        if placed or self._retries >= _RETRY_LIMIT:
            # Give up quietly: a monitor that returns later still arrives as a
            # screenAdded / primaryScreenChanged signal, which restores the
            # position from scratch.
            self._timer.stop()

    def _anchor_a_legacy_position(self) -> None:
        """Record which monitor a position saved before this anchor existed
        belongs to — once, on the first launch that can place it correctly.

        Without it an upgraded config keeps relying on desktop coordinates
        alone, and the icon would still be misplaced the first time the
        monitors are rearranged. Only for a position the user actually chose:
        with nothing saved the first-run corner stays unsaved, exactly as
        before. Runs after a *successful* placement, so the icon is provably
        where the saved position wanted it and this cannot overwrite it with a
        fallback spot.
        """
        ocfg = self._app.cfg["overlay"]
        if ocfg.get("screen") is not None or ocfg.get("x") is None or ocfg.get("y") is None:
            return
        self.save()
