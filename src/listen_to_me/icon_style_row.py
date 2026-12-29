"""Settings → Overlay → "Icon style": one tile per style with the running icon.

A name says little about a look, so each tile runs the real `VoiceMicWidget`, at
the size picked below it. The one under the pointer or the keyboard focus shows
the recording state, on made-up speech: no microphone is opened for it.
"""

from __future__ import annotations

import math
import time

from PySide6.QtCore import QEvent, QPoint, QRectF, QSize, Qt, QTimer
from PySide6.QtGui import QColor, QPainter, QPen
from PySide6.QtWidgets import (
    QAbstractButton, QComboBox, QFormLayout, QLabel, QSizePolicy, QToolTip, QWidget,
)

from .icon_styles import ICON_STYLES, icon_style
from .overlay import ICON_SIZES, icon_size
from .settings_search import SEARCH_TERMS
from .theme import ACCENT, tokens
from .voice_mic_widget import VoiceMicWidget

_TOOLTIPS = {
    "standard": "Microphone in a colourful, wavy ring",
    "classic": "Studio microphone with a ring of LEDs that shows the level",
    "modern": "Flat tile: the colour shows the state, the microphone becomes a waveform "
    "while you speak",
    "fancy": "Glass ball that glows and swirls with your voice",
}

_GAP = 8  # px between two tiles
_MARGIN = 4  # px above and below them, on top of the form's own spacing
_RADIUS = 10
_SIDE = 8  # px kept free beside the icon and the name
_TOP, _NAME_GAP, _BOTTOM = 11, 4, 10  # px above the icon, above and below the name
_RING = 4  # px the keyboard outline and the space inside it take
# As tall as the largest icon, so that another size moves nothing on the page.
_AREA = max(icon_size(value) for value, _label in ICON_SIZES)

_FEED_MS = 50  # how often the floating icon gets levels too (overlay._LEVEL_POLL_MS)
_SYLLABLES = 4.0  # per second
_PHRASE_START = 14.7  # where `speech` begins a phrase: a preview must not open on a pause
# The focus comes and goes with the window or a menu: neither is the user's move.
_NOT_MOVED = (Qt.FocusReason.ActiveWindowFocusReason, Qt.FocusReason.PopupFocusReason)


def _hash(n: float) -> float:
    x = math.sin(n * 127.1 + 311.7) * 43758.5453
    return x - math.floor(x)


def _noise(x: float) -> float:
    """Smooth noise, 0.0-1.0: the same for the same `x`."""
    start = math.floor(x)
    f = x - start
    here = _hash(start)
    return here + (_hash(start + 1) - here) * f * f * (3 - 2 * f)


def speech(t: float) -> tuple[float, float, float]:
    """Levels (low, mid, high) of someone talking, `t` seconds in: phrases with
    pauses between them, and syllables."""
    x = min(1.0, max(0.0, (_noise(t * 0.62 + 3.1) - 0.16) / 0.24))
    phrase = x * x * (3 - 2 * x)
    syllable = abs(math.sin(math.pi * (t * _SYLLABLES + 0.7 * _noise(t * 1.1)))) ** 0.75
    loud = phrase * (0.3 + 0.7 * syllable) * (0.7 + 0.3 * _noise(t * 2.3 + 9))
    return (
        loud * (0.5 + 0.5 * _noise(t * 3.1 + 20)),
        loud * (0.4 + 0.6 * _noise(t * 4.7 + 40)),
        loud * (0.2 + 0.8 * _noise(t * 6.1 + 60)),
    )


class StyleTile(QAbstractButton):
    """One style. Checkable and exclusive, which is what makes it a radio button
    to a screen reader and to the arrow keys."""

    def __init__(self, style: str, name: str, row: "IconStyleRow"):
        super().__init__(row)
        self.style_value = style
        self._row = row
        self.pointed = False
        # Focused by the keyboard: a click leaves the focus here too, and that
        # tile must come to rest when the pointer goes.
        self.keyed = self._came_by_key = False
        self.setText(name)
        self.setToolTip(_TOOLTIPS.get(style, ""))
        self.setCheckable(True)
        self.setAutoExclusive(True)
        self.setFocusPolicy(Qt.FocusPolicy.ClickFocus)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.icon = VoiceMicWidget(self)
        self.icon.set_icon_style(style)
        self.icon.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)

    def sizeHint(self) -> QSize:  # noqa: N802 (Qt naming)
        """The least that the icon at its size and the name need."""
        fm = self.fontMetrics()
        width = max(self.icon.width(), fm.horizontalAdvance(self.text())) + 2 * _SIDE
        return QSize(width, _TOP + _AREA + _NAME_GAP + fm.height() + _BOTTOM)

    def place_icon(self) -> None:
        size = self.icon.width()
        self.icon.move((self.width() - size) // 2, _TOP + (_AREA - size) // 2)

    def resizeEvent(self, event) -> None:  # noqa: N802 (Qt naming)
        super().resizeEvent(event)
        self.place_icon()

    def event(self, event) -> bool:
        if event.type() == QEvent.Type.ToolTip:
            # Below the tiles: at the pointer it would lie on the preview and on
            # the names. Qt adds some 20 px, the height of a pointer.
            below = QPoint(0, self._row.height() - self.y() - 16)
            QToolTip.showText(self.mapToGlobal(below), self.toolTip(), self)
            return True
        return super().event(event)

    def changeEvent(self, event) -> None:  # noqa: N802 (Qt naming)
        super().changeEvent(event)
        if event.type() == QEvent.Type.FontChange:
            self._row.arrange()

    def enterEvent(self, event) -> None:  # noqa: N802 (Qt naming)
        super().enterEvent(event)
        self.pointed = True
        self._row.show_recording(self)

    def leaveEvent(self, event) -> None:  # noqa: N802 (Qt naming)
        super().leaveEvent(event)
        self.pointed = False
        self._row.show_recording()

    def focusInEvent(self, event) -> None:  # noqa: N802 (Qt naming)
        super().focusInEvent(event)
        if event.reason() not in _NOT_MOVED:
            self._came_by_key = event.reason() != Qt.FocusReason.MouseFocusReason
        self.keyed = self._came_by_key
        self._row.show_recording(self if self.keyed else None)

    def focusOutEvent(self, event) -> None:  # noqa: N802 (Qt naming)
        super().focusOutEvent(event)
        self.keyed = False
        self._row.show_recording()

    def paintEvent(self, _event) -> None:  # noqa: N802 (Qt naming)
        colors = tokens()  # on every paint, so a light/dark switch needs no code
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        rect, radius = QRectF(self.rect()), float(_RADIUS)
        if self.keyed:
            # Inside the tile: outside it, the edges of the row would cut it off.
            self._frame(p, rect, radius, 2, colors["accent_text"])
            rect.adjust(_RING, _RING, -_RING, -_RING)
            radius -= _RING
        if self.isChecked():
            self._frame(p, rect, radius, 2, ACCENT, colors["accent_soft"])
        else:
            fill = colors["hover"] if self.pointed else None
            self._frame(p, rect, radius, 1, colors["border"], fill)
        p.setPen(QColor(colors["text"]))
        name = self.rect().adjusted(0, _TOP + _AREA + _NAME_GAP, 0, -_BOTTOM)
        p.drawText(name, Qt.AlignmentFlag.AlignCenter, self.text())

    @staticmethod
    def _frame(p, rect: QRectF, radius: float, width: int, color: str, fill=None) -> None:
        """A rounded border of `width` px that lies inside `rect`."""
        half = width / 2
        p.setPen(QPen(QColor(color), width))
        p.setBrush(QColor(fill) if fill else Qt.BrushStyle.NoBrush)
        p.drawRoundedRect(rect.adjusted(half, half, -half, -half), radius - half, radius - half)


class IconStyleRow(QWidget):
    """The row; `value()` is the selected style, `add_to_form` puts it in place."""

    def __init__(self, style, size_combo: QComboBox):
        """`style` is `overlay.style` as stored, `size_combo` the "Icon size"
        dropdown, which the previews follow at once."""
        super().__init__()
        self._size_combo = size_combo
        self._label: QLabel | None = None
        self.columns = 0
        self.recording: StyleTile | None = None  # the one preview that records
        self._began = 0.0
        self._feed = QTimer(self)
        self._feed.setInterval(_FEED_MS)
        self._feed.timeout.connect(self._feed_levels)
        self.setAccessibleName("Icon style")
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        # Focusable itself, or "Find a setting" would go to the first tile
        # instead of the selected one, which the proxy below stands for. Before
        # the proxy: it would be given the policy instead.
        self.setFocusPolicy(Qt.FocusPolicy.ClickFocus)
        # The names are on the tiles, which the search does not list one by one.
        self.setProperty(SEARCH_TERMS, " ".join([name for _v, name in ICON_STYLES] + ["look"]))
        self.tiles = [StyleTile(value, name, self) for value, name in ICON_STYLES]
        for tile in self.tiles:
            tile.toggled.connect(self._selected)
        shown = icon_style(style)  # so a hand-edited value shows what is drawn
        next(tile for tile in self.tiles if tile.style_value == shown).setChecked(True)
        size_combo.currentIndexChanged.connect(self._resize_icons)
        self._resize_icons()

    def value(self) -> str:
        return self.current().style_value

    def current(self) -> StyleTile:
        return next(tile for tile in self.tiles if tile.isChecked())

    def add_to_form(self, form: QFormLayout) -> None:
        self._label = QLabel("Icon style:")
        self._label.setBuddy(self)
        form.addRow(self._label, self)
        self.arrange()

    def _selected(self, _checked: bool) -> None:
        # Tab enters at the selected tile only (Qt sees to that no earlier than
        # the first focus), the arrow keys do the rest.
        for tile in self.tiles:
            on = tile.isChecked()
            tile.setFocusPolicy(Qt.FocusPolicy.StrongFocus if on else Qt.FocusPolicy.ClickFocus)
            if on:
                self.setFocusProxy(tile)

    # ---------------------------------------------------------- layout

    def _resize_icons(self, *_args) -> None:
        size = icon_size(self._size_combo.currentData())
        for tile in self.tiles:
            tile.icon.setFixedSize(size, size)
            tile.place_icon()
        self.arrange()

    def _width_for(self, columns: int) -> int:
        widest = max(tile.sizeHint().width() for tile in self.tiles)
        return columns * widest + (columns - 1) * _GAP

    def arrange(self) -> None:
        """All tiles in one line where they fit, else two per line."""
        count = len(self.tiles)
        self.columns = columns = count if self.width() >= self._width_for(count) else 2
        height = max(tile.sizeHint().height() for tile in self.tiles)
        for index, tile in enumerate(self.tiles):
            line, column = divmod(index, columns)
            # From the edges, so that what does not divide evenly adds up again.
            left, right = (i * (self.width() + _GAP) // columns for i in (column, column + 1))
            tile.setGeometry(left, _MARGIN + line * (height + _GAP), right - left - _GAP, height)
        lines = math.ceil(count / columns)
        total = lines * height + (lines - 1) * _GAP + 2 * _MARGIN
        if self.minimumHeight() != total or self.maximumHeight() != total:
            self.setFixedHeight(total)
        if self._label is not None:
            # A form puts the label of a tall field near its top; as high as the
            # field, it centres itself.
            self._label.setMinimumHeight(total)
        self.updateGeometry()

    def sizeHint(self) -> QSize:  # noqa: N802 (Qt naming)
        return QSize(self._width_for(len(self.tiles)), self.minimumHeight())

    def minimumSizeHint(self) -> QSize:  # noqa: N802 (Qt naming)
        return QSize(self._width_for(2), self.minimumHeight())

    def resizeEvent(self, event) -> None:  # noqa: N802 (Qt naming)
        super().resizeEvent(event)
        if event.size().width() != event.oldSize().width():
            self.arrange()

    # ---------------------------------------------------------- previews

    def show_recording(self, tile: StyleTile | None = None) -> None:
        """Let the preview of `tile` record: the pointer or the focus just came
        to it. Without one, whichever the two still rest on, or none."""
        if tile is None:
            tile = next((t for t in self.tiles if t.pointed), None) or next(
                (t for t in self.tiles if t.keyed), None
            )
        for each in self.tiles:
            each.update()
        if tile is self.recording:
            return
        if self.recording is not None:
            self.recording.icon.set_recording(False)
        self.recording = tile
        if tile is None:
            self._feed.stop()
            return
        self._began = time.monotonic()
        self._feed_levels()
        tile.icon.set_recording(True)
        self._feed.start()

    def _feed_levels(self) -> None:
        if self.recording is not None:
            now = _PHRASE_START + time.monotonic() - self._began
            self.recording.icon.set_levels(*speech(now))

    def hideEvent(self, event) -> None:  # noqa: N802 (Qt naming)
        # A page that goes away tells the pointer nothing; the icons themselves
        # stop with it.
        super().hideEvent(event)
        for tile in self.tiles:
            tile.pointed = False
        self.show_recording()
