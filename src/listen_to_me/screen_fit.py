"""Keeps a window that is sized for a desktop monitor on a lower screen."""

from __future__ import annotations

import logging

from PySide6.QtGui import QGuiApplication

log = logging.getLogger(__name__)

# What QDialog takes a title bar to be while nobody can tell: before the first
# show, and on X11 until the window manager has put it there.
_TITLE_BAR = 40


def fit_height(window) -> None:
    """Make `window` no higher than its screen has room for, title bar
    included. A 1366×768 laptop at 125 % scaling has about 566 logical pixels
    above the taskbar, and what lies below them is where a window has its
    buttons. The minimum comes down with the height, Qt does not go below it.

    Height only: the pages scroll, so a lower window costs a scroll, while one
    that is narrower than its forms cuts them off. To be called from
    `showEvent`, because no screen can be named much earlier; without one the
    window stays as it is."""
    screen = window.screen() or QGuiApplication.primaryScreen()
    if screen is None:
        return
    title_bar = max(0, window.frameGeometry().height() - window.height()) or _TITLE_BAR
    # Two pixels stay free, as in Qt's restoreGeometry(): on Windows the line
    # around the window is not part of the frame.
    room = screen.availableGeometry().height() - title_bar - 2
    if room <= 0:
        return
    if window.minimumHeight() > room:
        window.setMinimumHeight(room)
    if window.height() > room:
        log.info("%s made %d px high to fit its screen", type(window).__name__, room)
        window.resize(window.width(), room)
