"""The self-test's checks for how the "Icon shape" buttons and the "Icon style"
tiles are laid out and coloured, listed with the others of these rows in
`selftest_icon_style_row.py`."""

from __future__ import annotations

import time


def tiles_fit_the_page() -> None:
    """Four tiles in a line for the round icon and two for a wide one, across the
    card, at the least width of the window, as it opens and maximised. All
    equally wide and nothing cut off, the icons as large as set or, where the
    largest does not fit, as large as fits. In the colours of either scheme."""
    from PySide6.QtCore import QPoint, QRect
    from PySide6.QtGui import QColor
    from PySide6.QtWidgets import QApplication, QScrollArea

    from . import theme
    from .icon_shapes import icon_box
    from .overlay import icon_size
    from .selftest_icon_style_row import SHAPES, _focus, _point, _window

    real_scheme = theme.is_dark
    with _window(style="modern") as (window, _stub):
        row, shapes, combo = window.icon_style_row, window.icon_shape_row, window.icon_size_combo
        view = window.stack.currentWidget().findChild(QScrollArea).viewport()

        def left(widget) -> int:
            return widget.mapTo(view, QPoint(0, 0)).x()

        assert abs(shapes.height() - combo.height()) <= 1, (shapes.height(), combo.height())
        assert left(shapes) == left(combo), "not in line with the field below"
        # Else Windows cuts it to the screen, and that of a release is a small one.
        window.setMaximumSize(2000, 2000)
        for width in (window.minimumWidth(), 980, 1500):
            window.resize(width, window.minimumHeight())
            # A real window system answers later, and the rows move last.
            deadline = time.monotonic() + 2
            for _ in range(3):
                QApplication.processEvents()
            while time.monotonic() < deadline and window.width() != width:
                QApplication.processEvents()
            assert window.width() == width
            for index, shape in enumerate(SHAPES):
                shapes.tiles[index].click()
                for size in ("small", "large", "normal"):
                    combo.setCurrentIndex(combo.findData(size))
                    when, columns = (width, shape, size), 4 if shape == "round" else 2
                    tiles = [tile.geometry() for tile in row.tiles]
                    assert len({tile.y() for tile in tiles}) == 4 // columns, (when, tiles)
                    widths = [tile.width() for tile in tiles]
                    assert max(widths) - min(widths) <= 1, (when, widths)
                    assert all(b.x() - a.right() - 1 == 8 for a, b in zip(tiles[::2], tiles[1::2]))
                    assert tiles[columns - 1].right() == row.width() - 1, (when, tiles)
                    assert left(row) == left(window.chk_o_fade), "not across the card"
                    assert left(row) + row.width() <= view.width(), when
                    icons = {(t.icon.width(), t.icon.height()) for t in row.tiles}
                    assert len(icons) == 1, (when, icons)
                    set_to = icon_box(shape, icon_size(size))
                    if icons != {set_to}:
                        assert (width, size) == (window.minimumWidth(), "large"), (when, icons)
                        free = min(widths) - next(iter(icons))[0]
                        assert shape != "round" and 16 <= free < 24, (when, icons, widths)
                    for tile in row.tiles:
                        assert row.rect().contains(tile.geometry()), (when, tile.geometry())
                        need, icon = tile.sizeHint(), tile.icon.geometry()
                        assert need.width() <= tile.width(), when
                        assert need.height() == tile.height(), when
                        # Clear of the two frames, and of the name.
                        inside = QRect(6, 6, tile.width() - 12, tile.height() - 12)
                        assert inside.contains(icon), (when, icon, tile.size())
                        name = tile.height() - tile.fontMetrics().height() - 10
                        assert icon.bottom() < name, when
        shapes.tiles[0].click()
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


def another_shape_or_size_keeps_the_page() -> None:
    """Another size moves nothing on the page. Another shape leaves its own row
    where it is, also on a page scrolled to its end, and the rows below the
    tiles are never painted under them."""
    from PySide6.QtCore import QEvent, QObject, QPoint
    from PySide6.QtWidgets import QApplication, QScrollArea

    from .selftest_icon_style_row import _window

    with _window() as (window, _stub):
        row, shapes, combo = window.icon_style_row, window.icon_shape_row, window.icon_size_combo
        area = window.stack.currentWidget().findChild(QScrollArea)
        window.resize(window.minimumSize())
        for _ in range(3):
            QApplication.processEvents()

        def top(widget) -> int:
            return widget.mapTo(area.viewport(), QPoint(0, 0)).y()

        gaps: list[int] = []

        class _Watch(QObject):
            def eventFilter(self, _obj, event):  # noqa: N802 (Qt naming)
                if event.type() == QEvent.Type.Paint:
                    gaps.append(top(combo) - top(row) - row.height())
                return False

        watch = _Watch()
        row.installEventFilter(watch)
        bar = area.verticalScrollBar()
        bar.setValue(bar.maximum())
        hidden = 8 - top(shapes)
        if hidden > 0:  # a larger font makes the page longer: as much more of it, then
            high = window.height() + hidden
            window.setMaximumSize(2000, 2000)  # else Windows cuts it to a small screen
            window.resize(window.width(), high)
            deadline = time.monotonic() + 2  # a real window system answers later
            while time.monotonic() < deadline and (window.height() != high or top(shapes) < 8):
                QApplication.processEvents()
                bar.setValue(bar.maximum())
        at = top(shapes)
        assert at >= 8 and bar.value() == bar.maximum() > 0, (at, "out of sight", bar.value())
        for index in (1, 2, 0, 2, 1, 0):
            shapes.tiles[index].click()
            for _ in range(3):
                QApplication.processEvents()
            assert top(shapes) == at, (shapes.value(), top(shapes), at)
            places = set()
            for size in range(combo.count()):
                combo.setCurrentIndex(size)
                QApplication.processEvents()
                places.add((top(shapes), top(combo), row.height()))
            assert len(places) == 1, (shapes.value(), places)
        row.removeEventFilter(watch)
        assert gaps and min(gaps) >= 0, ("painted over the row below", sorted(set(gaps)))


def tooltip_covers_no_tile() -> None:
    """What a style or a shape is opens below its row, not on the option that
    the pointer rests on, nor on one beside it."""
    from PySide6.QtCore import QEvent, QPoint
    from PySide6.QtGui import QHelpEvent
    from PySide6.QtWidgets import QApplication, QToolTip

    from .selftest_icon_style_row import _window

    with _window() as (window, _stub):
        for tile in window.icon_shape_row.tiles + window.icon_style_row.tiles:
            row = tile.parentWidget()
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
