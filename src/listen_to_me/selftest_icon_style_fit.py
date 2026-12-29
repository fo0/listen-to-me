"""The self-test's checks for how the "Icon style" tiles are laid out and coloured,
listed with the others of that row in `selftest_icon_style_row.py`."""

from __future__ import annotations

import time


def tiles_fit_the_page() -> None:
    """Four tiles in a line in the window as it opens, at every size; two where
    four of the largest no longer fit. All equally wide and nothing cut off, in
    the colours of either scheme."""
    from PySide6.QtCore import QPoint, QRect
    from PySide6.QtGui import QColor
    from PySide6.QtWidgets import QApplication, QScrollArea

    from . import theme
    from .selftest_icon_style_row import _focus, _point, _window

    real_scheme = theme.is_dark
    with _window(style="modern") as (window, _stub):
        row, combo = window.icon_style_row, window.icon_size_combo
        view = window.stack.currentWidget().findChild(QScrollArea).viewport()

        def gap_below() -> int:
            bottom = row.mapTo(view, QPoint(0, row.height())).y()
            return combo.mapTo(view, QPoint(0, 0)).y() - bottom

        for width, size, columns in (
            (980, "small", 4), (980, "normal", 4), (980, "large", 4), (840, "large", 2),
            (980, "large", 4),  # and back
        ):
            when = (width, size)
            window.resize(width, window.minimumHeight())
            combo.setCurrentIndex(combo.findData(size))
            for _ in range(3):
                QApplication.processEvents()
            # A real window system answers later, and the rows below move last.
            deadline = time.monotonic() + 2
            while time.monotonic() < deadline and (
                (window.width(), row.columns) != (width, columns) or gap_below() < 0
            ):
                QApplication.processEvents()
            assert window.width() == width and row.columns == columns, (when, row.columns)
            tiles = [tile.geometry() for tile in row.tiles]
            assert len({tile.y() for tile in tiles}) == 4 // columns, (when, tiles)
            widths = [tile.width() for tile in tiles]
            assert max(widths) - min(widths) <= 1, (when, widths)
            assert all(b.x() - a.right() - 1 == 8 for a, b in zip(tiles[::2], tiles[1::2])), tiles
            assert tiles[columns - 1].right() == row.width() - 1, (when, tiles)
            left = row.mapTo(view, QPoint(0, 0)).x()
            assert left == combo.mapTo(view, QPoint(0, 0)).x(), "not in line with the field below"
            assert left + row.width() <= view.width(), when
            assert gap_below() >= 0, (when, "the row lies on the one below")
            for tile in row.tiles:
                assert row.rect().contains(tile.geometry()), (when, tile.geometry())
                need, icon = tile.sizeHint(), tile.icon.geometry()
                assert need.width() <= tile.width() and need.height() <= tile.height(), when
                # Clear of the two frames, and of the name.
                inside = QRect(6, 6, tile.width() - 12, tile.height() - 12)
                assert inside.contains(icon), (when, icon, tile.size())
                assert icon.bottom() < tile.height() - tile.fontMetrics().height() - 10, when
        try:
            for dark, colors in ((False, theme._LIGHT), (True, theme._DARK)):
                theme.is_dark = lambda _app=None, dark=dark: dark
                classic, modern = row.tiles[1:3]

                def seen(tile, x: int) -> QColor:
                    image = tile.grab().toImage()
                    x = round((x + 0.5) * image.devicePixelRatio() - 0.5)
                    return image.pixelColor(x, image.height() // 2)

                assert seen(modern, 1) == QColor(theme.ACCENT), "no accent on the selected tile"
                assert seen(modern, 7) == QColor(colors["accent_soft"]), "not tinted"
                rest = seen(classic, 7)
                assert rest not in (seen(modern, 7), QColor(colors["hover"]))
                _point(classic, True)
                assert seen(classic, 7) == QColor(colors["hover"]), "no answer to the pointer"
                _point(classic, False)
                assert seen(classic, 7) == rest
                _focus(modern, True)
                assert seen(modern, 1) == QColor(colors["accent_text"]), "no focus outline"
                assert seen(modern, 5) == QColor(theme.ACCENT), "the outline hides the selection"
                _focus(modern, False)
        finally:
            theme.is_dark = real_scheme


def tooltip_covers_no_tile() -> None:
    """What a style looks like opens below the tiles, not on the preview that
    the pointer rests on."""
    from PySide6.QtCore import QEvent, QPoint
    from PySide6.QtGui import QHelpEvent
    from PySide6.QtWidgets import QApplication, QToolTip

    from .selftest_icon_style_row import _window

    with _window() as (window, _stub):
        row = window.icon_style_row
        for tile in row.tiles:
            at = tile.rect().center()
            QApplication.sendEvent(
                tile, QHelpEvent(QEvent.Type.ToolTip, at, tile.mapToGlobal(at))
            )
            shown = [w for w in QApplication.topLevelWidgets()
                     if w.inherits("QTipLabel") and w.isVisible()]
            assert QToolTip.text() == tile.toolTip() and len(shown) == 1, tile.text()
            lowest = row.mapToGlobal(QPoint(0, tile.geometry().bottom())).y()
            assert shown[0].y() > lowest, (tile.text(), shown[0].y(), lowest)
            QToolTip.hideText()
