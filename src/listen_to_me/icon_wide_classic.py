"""The classic style as a bar: a rack unit of brushed metal with a lit display,
a lamp that is on while it listens, and chains of LEDs that show the level.

The metal looks the same in every frame and is kept as a picture; see
`icon_wide_leds.py` for the lights.
"""

from __future__ import annotations

import math

from PySide6.QtCore import QLineF, QRectF, Qt
from PySide6.QtGui import QBrush, QColor, QFont, QPainter, QPen

from .icon_anim import PROCESSING, PROGRESS, RECORDING, IconAnimation
from .icon_look_classic import AMBER, GLYPH, RED, draw_microphone
from .icon_paint import WHITE, Frame, Rgb, by_mode, color, disc, linear, mix, radial, rgb
from .icon_shapes import CARD, LINE
from .icon_wide import WIDTH, Ink, Places, WideLook
from .icon_wide_leds import Chain, draw_chain
from .icon_wide_paint import Bar, crisp, room_around, soft_bar, whole

_FRAME = {  # the metal
    LINE: Bar(8.0, 184.0, 8.0, 36.0, 6.0),
    CARD: Bar(8.0, 184.0, 8.0, 56.0, 6.0),
}
_DISPLAY = {
    LINE: Bar(14.5, 177.5, 9.6, 34.4, 3.4),
    CARD: Bar(14.5, 177.5, 9.8, 54.2, 3.4),
}
_SCREWS = {  # x, y and how far it is turned (rad)
    LINE: ((185.2, 11.0, 0.6), (185.2, 33.0, -0.3), (6.9, 10.6, 1.1), (6.9, 33.4, 0.2)),
    CARD: ((185.2, 13.0, 0.6), (185.2, 51.0, -0.3), (6.8, 13.0, 1.1), (6.8, 51.0, 0.2)),
}
_LAMP_X, _LAMP = 6.9, 2.5

# Left of the words on the line: the level twice, a little apart as in stereo.
_ROWS = Chain(16.4, 45.0, 17.4, 5.6, 7), Chain(16.4, 45.0, 26.6, 5.6, 7)
_LOADED = Chain(16.4, 176.0, 34.0, 2.2, 40)  # below the words of a download on the line
_GLINT_WIDTH, _GLINT_LEAN = 44.0, 0.35  # … of its height that its top is ahead
_GLINT_SPEED = 0.35  # rad/s of the way to and fro


def _shade(*stops: tuple[float, Rgb, float]) -> list[tuple[float, QColor]]:
    return [(at, color(tint, alpha)) for at, tint, alpha in stops]


_BLACK: Rgb = (0.0, 0.0, 0.0)
_METAL = [(0.0, QColor("#646974")), (0.12, QColor("#4a4e58")), (0.55, QColor("#2c2f36")),
          (1.0, QColor("#17181c"))]
_SHEEN = _shade((0.0, WHITE, 0.1), (0.2, WHITE, 0.0), (0.42, WHITE, 0.09), (0.6, WHITE, 0.0),
                (0.85, WHITE, 0.12), (1.0, WHITE, 0.02))
_BEVEL = _shade((0.0, WHITE, 0.55), (0.4, WHITE, 0.08), (1.0, WHITE, 0.14))
_GLASS = [(0.0, QColor("#040506")), (0.35, QColor("#0a0e11")), (1.0, QColor("#10171b"))]
_REFLECTION = _shade((0.0, WHITE, 0.085), (0.42, WHITE, 0.03), (0.43, WHITE, 0.0),
                     (1.0, WHITE, 0.0))
_RECESS = _shade((0.0, _BLACK, 0.9), (0.7, _BLACK, 0.4), (1.0, WHITE, 0.22))
_GLINT = _shade((0.0, WHITE, 0.0), (0.5, WHITE, 0.045), (1.0, WHITE, 0.0))
_TAKE = _shade((0.0, RED, 0.0), (0.35, RED, 0.08), (1.0, RED, 0.62))


def _border(layer: QPainter, frame: Frame, bar: Bar, width: float,
            ink: QBrush | QColor) -> None:
    """A line of `width` along the inner side of the edge of `bar`."""
    drawn = whole(frame, width)
    layer.setPen(QPen(QBrush(ink), drawn))
    layer.setBrush(Qt.BrushStyle.NoBrush)
    layer.setOpacity(min(1.0, width / drawn))  # no stronger where a pixel is wider
    layer.drawPath(bar._replace(radius=bar.radius - drawn / 2).path)
    layer.setOpacity(1.0)


def _draw_screw(layer: QPainter, x: float, y: float, turn: float) -> None:
    disc(layer, 2.1, QColor(0, 0, 0, 140), x, y + 0.3)
    disc(layer, 1.7, linear(0, y - 1.7, 0, y + 1.7, [
        (0.0, QColor("#b9bfca")), (1.0, QColor("#4b505b")),
    ]), x, y)
    layer.setPen(QPen(QColor(10, 12, 16, 204), 0.6, Qt.PenStyle.SolidLine,
                      Qt.PenCapStyle.FlatCap))
    slot_x, slot_y = 1.2 * math.cos(turn), 1.2 * math.sin(turn)
    layer.drawLine(QLineF(x - slot_x, y - slot_y, x + slot_x, y + slot_y))


class ClassicWide(WideLook):
    INK = Ink(rgb("#c4fbef"), QFont.Weight.Medium, glow=0.13)
    PLACES = {
        LINE: Places(mic=(30.0, 22.0, 0.74), words=(51.0, 178.0, 22.0), number=16.5),
        CARD: Places(mic=(32.0, 32.0, 0.92), words=(18.0, 174.0, 25.0), load=25.0,
                     strip=(18.0, 174.0, 49.6, 5.0)),
    }

    def _draw(self, canvas: QPainter, anim: IconAnimation) -> None:
        frame, take, loading = self.frame, anim.outside[RECORDING], anim.weights[PROGRESS]
        frame.layer(canvas, "metal", None, self._draw_metal)
        if take > 0.02:
            frame.layer(canvas, "rim", None, lambda layer: _border(
                layer, frame, self._metal, 1.3, color(RED)), 0.95 * take)
        if take * loading > 0.02:
            # Under a download the lights are its own: the voice glows around
            # the display.
            frame.layer(canvas, "take", None, self._draw_take,
                        take * loading * min(1.0, 0.12 + 1.3 * anim.volume))
        lit = take + anim.outside[PROCESSING]
        if lit > 0.02:
            tint = mix(RED, AMBER, anim.outside[PROCESSING] / lit)
            frame.layer(canvas, "lamp", tint, lambda layer: self._draw_light(layer, tint),
                        lit * (0.8 + 0.2 * math.sin(4.0 * anim.t)))
        self._draw_chains(canvas, anim, loading)
        if self.ready > 0.02:
            self._draw_glint(canvas, anim)
            tint = by_mode(anim.weights, GLYPH)
            x, y, size = self.places.mic

            def draw_mic(layer: QPainter) -> None:
                layer.translate(x, y + 0.6)
                layer.scale(size, size)
                draw_microphone(layer, tint, frame.scale * size)

            frame.layer(canvas, "mic", tint, draw_mic, self.ready)

    def _draw_chains(self, canvas: QPainter, anim: IconAnimation, loading: float) -> None:
        scale = self.frame.scale
        # Not a product: from rest into a take the two would let it flash.
        words = max(0.0, 1.0 - self.ready - self.fill)
        left, end, middle = self.room
        right = self.places.words[1]
        level = anim.volume, anim.peak
        if self.card:
            below, room = Chain(*self.places.strip, 30), Chain(left, right, middle, 19.0, 28)
        else:
            one, other = _ROWS
            beside = words * (1.0 - loading)
            draw_chain(canvas, scale, one, anim, beside, *level)
            draw_chain(canvas, scale, other, anim, beside,
                       0.82 * anim.volume + 0.12 * anim.high, 0.9 * anim.peak)
            below, words = _LOADED, words * loading
            room = Chain(one.left, right, middle, 11.5, 29)
        draw_chain(canvas, scale, below, anim, words, *level)
        # Laid out as if there were no clock: a wider one only takes lights away.
        draw_chain(canvas, scale, room, anim, self.fill, *level, end)

    # ------------------------------------------------- what looks always the same

    @property
    def _metal(self) -> Bar:
        """The body on whole device pixels. The outermost one stays empty, and
        the next one is for its shadow."""
        frame = self.frame
        least = 2.0 / frame.scale
        bar = _FRAME[CARD if self.card else LINE]
        space = max(least, bar.left - bar.radius) + bar.radius
        return crisp(frame, Bar(space, WIDTH - space, space, self.height - space, bar.radius))

    @property
    def _display(self) -> Bar:
        return crisp(self.frame, _DISPLAY[CARD if self.card else LINE])

    def _draw_metal(self, layer: QPainter) -> None:
        frame, bar = self.frame, self._metal
        rect, most = bar.rect, room_around(frame, bar, WIDTH, self.height)
        around, below = (min(most, whole(frame, units)) for units in (1.0, 1.5))
        shadow = rect.adjusted(-around, 0.0, around, below)
        layer.setPen(Qt.PenStyle.NoPen)
        layer.setBrush(color(_BLACK, 0.34))
        layer.drawRoundedRect(shadow, bar.radius + 1.0, bar.radius + 1.0)

        layer.fillPath(bar.path, linear(0, rect.top(), 0, rect.bottom(), _METAL))
        layer.save()
        layer.setClipPath(bar.path)
        layer.fillRect(rect, linear(rect.left(), 0, rect.right(), 0, _SHEEN))
        groove, step = whole(frame, 0.5), whole(frame, 2.1, 2)
        y = rect.top() + whole(frame, 1.6)
        while y < rect.bottom():
            layer.fillRect(QRectF(rect.left(), y, rect.width(), groove),
                           color(WHITE, 0.05 * min(1.0, 0.5 / groove)))
            y += step
        layer.restore()
        _border(layer, frame, bar, 0.9, linear(0, rect.top(), 0, rect.bottom(), _BEVEL))

        display = self._display
        glass = display.rect
        layer.fillPath(display.path, linear(0, glass.top(), 0, glass.bottom(), _GLASS))
        high = glass.height()
        layer.fillPath(display.path, linear(
            glass.left(), glass.top(), glass.left() + 0.9 * high, glass.bottom() + 1.3 * high,
            _REFLECTION))
        _border(layer, frame, display, 0.9,
                linear(0, glass.top(), 0, glass.bottom(), _RECESS))

        for x, y, turn in _SCREWS[CARD if self.card else LINE]:
            _draw_screw(layer, x, y, turn)
        x, y = _LAMP_X, self.height / 2
        disc(layer, _LAMP + 1.0, QColor("#0b0c0f"), x, y)
        disc(layer, _LAMP, radial(x - 0.3 * _LAMP, y - 0.4 * _LAMP, 1.6 * _LAMP, [
            (0.0, QColor("#6b3338")), (1.0, QColor("#2a1114")),
        ]), x, y)

    def _draw_light(self, layer: QPainter, tint: Rgb) -> None:
        """The lamp while it is on."""
        x, y = _LAMP_X, self.height / 2
        disc(layer, 2.3 * _LAMP, radial(x, y, 2.3 * _LAMP, [
            (0.0, color(tint, 0.55)), (1.0, color(tint, 0.0)),
        ]), x, y)
        disc(layer, _LAMP, radial(x - 0.25 * _LAMP, y - 0.35 * _LAMP, 1.3 * _LAMP, [
            (0.0, color(mix(tint, WHITE, 0.75))), (0.5, color(tint)),
            (1.0, color(mix(tint, (40.0, 0.0, 0.0), 0.3))),
        ]), x, y)

    def _draw_take(self, layer: QPainter) -> None:
        """A red glow that comes from the edge of the display."""
        display = self._display
        layer.setClipPath(display.path)
        reach, inner = 7.0, 7.0 - display.radius
        soft_bar(layer, self.frame, Bar(display.left + inner, display.right - inner,
                                        display.top + inner, display.bottom - inner, reach),
                 _TAKE, core=False)

    # ------------------------------------------------------------- the glass at rest

    def _draw_glint(self, canvas: QPainter, anim: IconAnimation) -> None:
        """A reflection that wanders over the glass: an icon that waits is alive."""
        glass = self._display.rect
        lean = _GLINT_LEAN * glass.height()
        # The filled part ends only where the reflection has run out.
        before, after = lean * glass.height() / _GLINT_WIDTH, lean * lean / _GLINT_WIDTH
        travel = (glass.width() - before - _GLINT_WIDTH - after) / 2 - 1.0
        x = (glass.left() + 1.0 + before
             + travel * (1.0 + math.sin(_GLINT_SPEED * anim.t)))
        canvas.setOpacity(self.ready)
        canvas.fillRect(
            QRectF(x - before, glass.top() + 1.0, before + _GLINT_WIDTH + after,
                   glass.height() - 2.0),
            linear(x, glass.top(), x + _GLINT_WIDTH, glass.top() + lean, _GLINT),
        )
        canvas.setOpacity(1.0)
