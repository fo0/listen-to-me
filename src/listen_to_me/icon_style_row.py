"""Settings → Overlay → "Icon style": one tile per style with the running icon.

A name says little about a look, so each tile runs the real `VoiceMicWidget`, in
the shape picked above it and at the size picked below it, as far as that fits.
The one under the pointer or the keyboard focus shows a take, on made-up speech
(`icon_style_preview.py`). While either is on the "Icon text" row, the selected
one shows what is set there.
"""

from __future__ import annotations

import math

from PySide6.QtCore import QCoreApplication, QEvent, QSize, Qt
from PySide6.QtGui import QPainter
from PySide6.QtWidgets import QCheckBox, QComboBox, QFormLayout, QLabel, QSizePolicy, QSpinBox

from .hotkey_edit import HotkeyEdit
from .icon_shape_row import IconShapeRow
from .icon_shapes import ROUND, icon_box
from .icon_style_preview import Shown, TakePreview
from .icon_styles import ICON_STYLES, icon_style
from .icon_text_row import IconTextRow
from .keymap import hotkey_label
from .option_tile import OptionRow, OptionTile
from .overlay import ICON_SIZES, icon_size
from .settings_search import SEARCH_TERMS
from .voice_mic_widget import VoiceMicWidget

_TOOLTIPS = {
    "standard": "Black, with a colourful, wavy outline",
    "classic": "Studio microphone in metal, with LEDs that show the level",
    "modern": "Flat: the colour shows the state, the microphone becomes a waveform "
    "while you speak",
    "fancy": "Glass that glows and swirls with your voice",
}

_GAP = 8  # px between two tiles
_MARGIN = 4  # px below them, on top of the form's own spacing
_SIDE = 8  # px kept free beside the icon and the name
_TOP, _NAME_GAP, _BOTTOM = 11, 4, 10  # px above the icon, above and below the name
_SIZES = [icon_size(value) for value, _label in ICON_SIZES]


class StyleTile(OptionTile):
    """One style: the icon in it, and its name."""

    def __init__(self, style: str, name: str, row: "IconStyleRow"):
        super().__init__(style, name, _TOOLTIPS.get(style, ""), row)
        self.icon = VoiceMicWidget(self)
        self.icon.set_icon_style(style)
        self.icon.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)

    def sizeHint(self) -> QSize:  # noqa: N802 (Qt naming)
        """The least that the smallest icon and the name need."""
        fm, icon = self.fontMetrics(), icon_box(self.icon.icon_shape, min(_SIZES))[0]
        width = max(icon, fm.horizontalAdvance(self.text())) + 2 * _SIDE
        return QSize(width, _TOP + self._area() + _NAME_GAP + fm.height() + _BOTTOM)

    def _area(self) -> int:
        """Height kept for the icon: that of the largest one in this shape, so
        that another size moves nothing on the page."""
        return icon_box(self.icon.icon_shape, max(_SIZES))[1]

    def place_icon(self, size: int) -> None:
        width, height = icon_box(self.icon.icon_shape, size)
        self.icon.setFixedSize(width, height)
        self.icon.move((self.width() - width) // 2, _TOP + (self._area() - height) // 2)

    def paint_option(self, painter: QPainter, _colors: dict) -> None:
        name = self.rect().adjusted(0, _TOP + self._area() + _NAME_GAP, 0, -_BOTTOM)
        painter.drawText(name, Qt.AlignmentFlag.AlignCenter, self.text())


class IconStyleRow(OptionRow):
    """The row; `value()` is the selected style, `add_to_form` puts it in place."""

    def __init__(
        self, style, size_combo: QComboBox, shape_row: IconShapeRow, text_row: IconTextRow
    ):
        """`style` is `overlay.style` as stored; the previews follow the "Icon
        size" dropdown and the rows "Icon shape" and "Icon text" at once."""
        super().__init__()
        self._size_combo, self._shape_row, self._text_row = size_combo, shape_row, text_row
        self.columns = 0
        self.preview = TakePreview(self)
        self.setAccessibleName("Icon style")
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        # The names are on the tiles, which the search does not list one by one.
        self.setProperty(SEARCH_TERMS, " ".join([name for _v, name in ICON_STYLES] + ["look"]))
        self._take(
            [StyleTile(value, name, self) for value, name in ICON_STYLES],
            icon_style(style),  # so a hand-edited value shows what is drawn
        )
        size_combo.currentIndexChanged.connect(self.arrange)
        shape_row.changed.connect(self._reshape)
        text_row.changed.connect(self._retext)
        text_row.looked_at.connect(self._text_looked_at)
        self._retext()
        self._reshape()

    def add_to_form(self, form: QFormLayout) -> None:
        """The label gets a line of its own: beside it, two wide icons would not
        fit next to each other."""
        label = QLabel("Icon style:")
        label.setBuddy(self)
        form.addRow(label)
        form.addRow(self)

    def show_as_set(
        self, hotkey: HotkeyEdit, live: QCheckBox, transcript: QCheckBox, seconds: QSpinBox
    ) -> None:
        """Have the previews say and show what these settings make the icon say
        and show, saved or not."""

        def name_hotkey(*_args) -> None:
            for tile in self.tiles:
                tile.icon.set_idle_words(hotkey_label(hotkey.combo()))

        hotkey.textChanged.connect(name_hotkey)
        name_hotkey()
        self.preview.shown = lambda: Shown(
            live.isChecked(), transcript.isChecked(), seconds.value()
        )

    # ---------------------------------------------------------- layout

    def _reshape(self) -> None:
        self.preview.play(None)
        for tile in self.tiles:
            tile.icon.set_icon_shape(self._shape_row.value())
        self.arrange()
        self._make_room()
        self.looked_at()

    def _make_room(self) -> None:
        """Lay out the page now, from here outwards: one level per frame, as Qt
        does it, shows the taller tiles on top of the rows below them first."""
        around = self.parentWidget()
        while around is not None:
            QCoreApplication.sendPostedEvents(around, QEvent.Type.LayoutRequest)
            around = around.parentWidget()

    def arrange(self, *_args) -> None:
        """Four tiles in a line for the round icon, two for a wide one."""
        shape, count = self._shape_row.value(), len(self.tiles)
        self.columns = columns = count if shape == ROUND else 2
        height = max(tile.sizeHint().height() for tile in self.tiles)
        room = (self.width() + _GAP) // columns - _GAP - 2 * _SIDE
        # As large as set, or as fits; the same in all tiles.
        size = max(min(_SIZES), min(icon_size(self._size_combo.currentData()),
                                    room // icon_box(shape, 1)[0]))
        for index, tile in enumerate(self.tiles):
            line, column = divmod(index, columns)
            # From the edges, so that what does not divide evenly adds up again.
            left, right = (i * (self.width() + _GAP) // columns for i in (column, column + 1))
            tile.setGeometry(left, line * (height + _GAP), right - left - _GAP, height)
            tile.place_icon(size)
        lines = math.ceil(count / columns)
        total = lines * height + (lines - 1) * _GAP + _MARGIN
        if self.minimumHeight() != total or self.maximumHeight() != total:
            self.setFixedHeight(total)
        self.updateGeometry()

    def sizeHint(self) -> QSize:  # noqa: N802 (Qt naming)
        widest = max(tile.sizeHint().width() for tile in self.tiles)
        return QSize(self.columns * (widest + _GAP) - _GAP, self.minimumHeight())

    def minimumSizeHint(self) -> QSize:  # noqa: N802 (Qt naming)
        return self.sizeHint()

    def resizeEvent(self, event) -> None:  # noqa: N802 (Qt naming)
        super().resizeEvent(event)
        if event.size().width() != event.oldSize().width():
            self.arrange()

    # ---------------------------------------------------------- previews

    def looked_at(self, tile: StyleTile | None = None) -> None:
        """Let the preview of `tile` play: the pointer or the focus just came to
        it. Without one, whichever the two still rest on, or none."""
        super().looked_at(tile)
        if tile is None:
            tile = next((t for t in self.tiles if t.pointed), None)
            if tile is None and self._text_row.in_use:
                self._play_text()
                return
            tile = tile or next((t for t in self.tiles if t.keyed), None)
        self.preview.play(tile.icon if tile else None)

    def _text_looked_at(self) -> None:
        if self._text_row.in_use:
            self._play_text()
        else:
            self.looked_at()

    def _play_text(self) -> None:
        """What the "Icon text" row does shows on the selected style: with the
        text on, only that, or one would wait for it through a whole take."""
        self.preview.play(self.current().icon, only_text=self._text_row.box.isChecked())

    def _retext(self) -> None:
        values = self._text_row.values()
        for tile in self.tiles:
            tile.icon.set_tells_text(values["icon_transcript"])
            tile.icon.set_text_speed(values["icon_text_speed"] / 100)
        self._text_looked_at()
