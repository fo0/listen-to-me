"""Small Qt helpers: bridge the Pillow-drawn icons (icons.py) into Qt
pixmaps/icons, the wheel guard for value widgets on scrollable pages, the
Return and Escape guards for search fields inside a dialog, the width cap
for combo boxes with unbounded item texts, the font-derived height for boxes that
should show a fixed number of lines, the width of a settings page, one width
for the number fields of a card, form labels level with their field, the Tab
order of lists rebuilt at runtime, the wait cursor for a blocking main-thread
call, and the one clipboard
path every "Copy" in the app uses — plus the button feedback that reports how
that copy went, and the generic on-the-button confirmation every one-shot
action uses.

Kept separate from icons.py so that module stays Qt-free (the packaging
self-test and make_icon.py import it without pulling in PySide6).
"""

from __future__ import annotations

import logging
from collections.abc import Callable, Iterator
from contextlib import contextmanager

from PySide6.QtCore import QEvent, QObject, Qt, QTimer
from PySide6.QtGui import QCursor, QIcon, QImage, QPixmap

from .icons import mic_image

log = logging.getLogger(__name__)


class _WheelGuard(QObject):
    """Ignores wheel events on widgets that don't have keyboard focus.

    ``event.ignore()`` + returning True stops the widget from handling the
    wheel itself while letting Qt propagate the (unaccepted) event to the
    parent — so the surrounding scroll area scrolls instead.
    """

    def eventFilter(self, obj, event) -> bool:  # noqa: N802 (Qt naming)
        if event.type() == QEvent.Type.Wheel and not obj.hasFocus():
            event.ignore()
            return True
        return super().eventFilter(obj, event)


_wheel_guard: _WheelGuard | None = None


def guard_wheel(*widgets) -> None:
    """Stop `widgets` (combo/spin boxes) from reacting to a passing mouse wheel.

    On a scrollable settings page, Qt routes wheel events to whatever value
    widget the cursor happens to hover, silently changing it mid-scroll. After
    guarding, the wheel scrolls the page; the widget only responds to the wheel
    once it was deliberately focused (clicked), and an *open* combo popup keeps
    scrolling normally (its list view receives those events, not the combo).
    StrongFocus additionally stops the wheel itself from focusing the widget.
    """
    global _wheel_guard
    if _wheel_guard is None:
        _wheel_guard = _WheelGuard()
    for widget in widgets:
        widget.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        widget.installEventFilter(_wheel_guard)


class _ReturnGuard(QObject):
    """Runs `on_return` on Return/Enter and stops the key there.

    A QLineEdit *ignores* the Return key, so inside a QDialog the unhandled
    event travels on to the dialog's default button — Save, in the settings
    window. The filter runs before the field, so the dialog never gets its
    turn. Parented to the field, so it lives exactly as long as it does.
    """

    def __init__(self, edit, on_return: Callable[[], None] | None):
        super().__init__(edit)
        self._on_return = on_return
        edit.installEventFilter(self)

    def eventFilter(self, obj, event) -> bool:  # noqa: N802 (Qt naming)
        # Key_Enter is the numeric keypad's own key, not a synonym.
        if event.type() == QEvent.Type.KeyPress and event.key() in (
            Qt.Key.Key_Return,
            Qt.Key.Key_Enter,
        ):
            if self._on_return is not None:
                self._on_return()
            return True
        return super().eventFilter(obj, event)


def keep_return_in_field(edit, on_return: Callable[[], None] | None = None) -> None:
    """Stop Return in `edit` from reaching the dialog's default button.

    For a search or find field, where Enter means "search" and never "save
    everything and close the window". `on_return` is what the key does instead;
    without it it simply stays in the field.
    """
    _ReturnGuard(edit, on_return)


class _EscapeGuard(QObject):
    """Clears the field on Escape while it holds text, and stops the key there.

    The Return guard's twin: a QLineEdit ignores Escape too, so inside a
    QDialog the key travels on to `reject()` — which closes the settings
    window, the app's main window, along with the page and the search the
    user was in the middle of (or, with unsaved edits, stops to ask whether
    to discard them). An empty field lets the key through untouched, so a
    second Escape still reaches `reject()` exactly as it always did.
    """

    def __init__(self, edit):
        super().__init__(edit)
        edit.installEventFilter(self)

    def eventFilter(self, obj, event) -> bool:  # noqa: N802 (Qt naming)
        if (
            event.type() == QEvent.Type.KeyPress
            and event.key() == Qt.Key.Key_Escape
            and obj.text()
        ):
            # clear(), not setText(""): it goes through the edit's undo stack,
            # so Ctrl+Z brings back a term cleared by mistake.
            obj.clear()
            return True
        return super().eventFilter(obj, event)


def clear_on_escape(edit) -> None:
    """Let Escape in a search or find field clear the term first.

    What the key does in every browser's find bar and every search box: the
    first press empties the field, and only a press on an empty field is left
    to the dialog (Cancel — close the window).
    """
    _EscapeGuard(edit)


def elastic_combo(*combos, min_chars: int = 24) -> None:
    """Stop `combos` from demanding the width of their longest item.

    A QComboBox's size hint grows with its widest entry, and a QScrollArea
    never shrinks its content below that hint — so a single long item (a
    Hugging Face model id, an audio device name) silently forces the whole
    page wider than the viewport, and with the horizontal scroll bar off the
    right edge of every card is clipped. After this, the combo only asks for
    `min_chars` characters and takes whatever width the layout offers; an
    entry too long for that ends in "…" in the closed combo (`elided_combo`)
    and stays fully readable in the open list and while editing.
    """
    from PySide6.QtWidgets import QComboBox, QSizePolicy

    from .elided_combo import elide_closed

    for combo in combos:
        combo.setSizeAdjustPolicy(
            QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon
        )
        combo.setMinimumContentsLength(min_chars)
        policy = combo.sizePolicy()
        policy.setHorizontalPolicy(QSizePolicy.Policy.Expanding)
        combo.setSizePolicy(policy)
        elide_closed(combo)
        # An editable combo keeps its cursor at the end, scrolling the start of
        # a long value out of view — show the value from its beginning instead.
        if combo.isEditable() and combo.lineEdit() is not None:
            combo.lineEdit().setCursorPosition(0)


def let_shrink(*combos) -> None:
    """Let `combos` that share a row with others get narrower than they ask
    for: in the smallest window the row would push the page past its viewport."""
    for combo in combos:
        combo.setMinimumWidth(12 * combo.fontMetrics().averageCharWidth())


def elastic_label(*labels, min_chars: int = 24) -> None:
    """Stop wrapping `labels` from demanding the width of their widest word.

    Word wrap breaks at spaces only, so a QLabel's minimum width is the width
    of its longest single word — and a Windows path, a URL or a Hugging Face
    repo id is one unbreakable word (a realistic exe path measures ~550 px).
    A status line that reports one therefore pushes the whole settings page
    past its scroll viewport, and with the horizontal scroll bar off that
    clips the right edge of every card on the page — the label version of the
    trap `elastic_combo` handles for combo boxes.

    The explicit minimum is what does the work: Qt's `qSmartMinSize` uses it
    *instead of* the longest-word minimum, so the label asks for a fixed,
    modest width and stretches into whatever the layout offers. `Ignored`
    additionally drops the label out of the layout's preferred width, so one
    long word can't inflate the window's natural size either. The text stays
    untouched — a selectable label still copies the full path even when it is
    too long to render.
    """
    from PySide6.QtCore import Qt
    from PySide6.QtWidgets import QSizePolicy

    for label in labels:
        label.setWordWrap(True)
        # Keep the label's horizontal alignment, but anchor wrapped text to the
        # top so QFormLayout rows never leave a blank gap above tall hints.
        align = label.alignment()
        label.setAlignment(
            (align & ~Qt.AlignmentFlag.AlignVertical_Mask) | Qt.AlignmentFlag.AlignTop
        )
        policy = label.sizePolicy()
        # Combine Ignored (ignore longest-word sizeHint so long paths/URLs
        # never clip the page) with Expanding (so QFormLayout's
        # ExpandingFieldsGrow stretches the label across the full field column
        # instead of pinning it at minimumWidth).
        policy.setHorizontalPolicy(
            QSizePolicy.Policy(
                QSizePolicy.Policy.Ignored.value | QSizePolicy.Policy.Expanding.value
            )
        )
        label.setSizePolicy(policy)
        label.setMinimumWidth(min_chars * label.fontMetrics().averageCharWidth())
        label.setProperty("_formHeightCap", True)
        label.installEventFilter(_form_height_cap())


_FORM_HEIGHT_CAP = None


def _form_height_cap():
    """The shared event filter that keeps an elastic label in a QFormLayout
    row no taller than its text.

    QFormLayout sizes a row by the field's `sizeHint()`, and a wrapping
    QLabel's hint is the height of its text wrapped at the hint's *width* —
    for an elastic label that is the narrow explicit minimum, so a two-line
    note laid out across the whole card still reserved five lines and left a
    blank gap under it (Settings → Updates, Engine, Audio). Capping the
    maximum height at `heightForWidth(actual width)` is what the layout
    honours; it is re-measured whenever the width, the text or the font can
    have changed. Other layouts already do height-for-width, and a cap would
    only re-centre the label in its row there, so they are left alone.

    A new text reaches the label itself with nothing but the `Paint` that shows
    it. A label scrolled out of view gets none, and its old cap cut the text off
    until it was scrolled to — so the row's parent is watched as well: it gets a
    `LayoutRequest` for every changed size hint in it.

    Measuring on every one of these never ends: a label with selectable text
    answers `heightForWidth()` with another update, so an open page kept a
    whole core busy repainting itself. Both therefore measure only when
    something the height depends on differs from the last one that did, and
    once after each of the other events: they come here before the label has
    dealt with them, so a selectable one still answers for its old font then.

    And a QFormLayout squeezed while the page grows keeps the rows it worked
    out for that width when its parent then only gets higher: the last line
    stayed cut off with the room for it empty below. So it works them out anew.
    """
    global _FORM_HEIGHT_CAP
    if _FORM_HEIGHT_CAP is None:
        from PySide6.QtCore import QEvent, QObject
        from PySide6.QtWidgets import QFormLayout, QLabel

        watched = (
            QEvent.Type.Resize,
            QEvent.Type.Show,
            QEvent.Type.Paint,
            QEvent.Type.FontChange,
            QEvent.Type.StyleChange,
        )

        def basis(label) -> str:
            """What the cap was computed from, and the cap itself."""
            return repr((
                label.width(), label.text(), label.font().key(), label.devicePixelRatioF(),
                label.wordWrap(), label.minimumHeight(), label.maximumHeight(),
            ))

        class _Cap(QObject):
            def eventFilter(self, obj, event):  # noqa: N802 (Qt naming)
                if event.type() == QEvent.Type.LayoutRequest:
                    direct = Qt.FindChildOption.FindDirectChildrenOnly
                    for label in obj.findChildren(QLabel, options=direct):
                        if label.property("_formHeightCap") and not label.isHidden():
                            self._measure(label, if_changed=True)
                elif event.type() == QEvent.Type.Resize and obj.property("_formHeightWatch"):
                    if event.size().width() == event.oldSize().width():
                        obj.layout().invalidate()
                elif obj.property("_formHeightCap") and event.type() in watched:
                    self._measure(obj, if_changed=event.type() == QEvent.Type.Paint)
                return False

            def _measure(self, label, *, if_changed: bool) -> None:
                parent = label.parentWidget()
                form = parent.layout() if parent is not None else None
                if not isinstance(form, QFormLayout) or form.indexOf(label) < 0:
                    return
                if not parent.property("_formHeightWatch"):
                    parent.setProperty("_formHeightWatch", True)
                    parent.installEventFilter(self)
                if if_changed and label.property("_capBasis") == basis(label):
                    return
                need = label.heightForWidth(label.width())
                if need > 0:
                    need = max(need, label.minimumHeight())
                    if label.maximumHeight() != need:
                        label.setMaximumHeight(need)
                label.setProperty("_capBasis", basis(label) if if_changed else None)

        _FORM_HEIGHT_CAP = _Cap()
    return _FORM_HEIGHT_CAP


def _set_label_role(label, role: str) -> None:
    gen = int(label.property("_feedbackGen") or 0) + 1
    label.setProperty("_feedbackGen", gen)
    if label.property("role") != role:
        label.setProperty("role", role)
        # A dynamic property only restyles once the style re-polishes.
        label.style().unpolish(label)
        label.style().polish(label)


def set_status_error(label, error: bool) -> None:
    """Style a status line built as a hint (`role="hint"`) as a failure
    (`role="error"`, the danger colour of theme.py) or back as the muted note
    — the shape of `widgets.HotkeyCaptureDialog._set_display`. A writer calls
    it on every write, so an error style never survives into the next result."""
    _set_label_role(label, "error" if error else "hint")


def set_status_feedback(
    label,
    text: str,
    *,
    error: bool = False,
    warning: bool = False,
    success: bool = False,
    auto_clear_ms: int = 0,
    default_role: str = "hint",
) -> None:
    """Write `text` into a status label with semantic styling and optional
    auto-clear for transient notices (success/hint).

    Errors and warnings stay sticky regardless of `auto_clear_ms` so the user
    never misses a problem. A generation counter on the label ensures a newer
    message cancels any pending clear timer from an earlier one.
    """
    if error:
        role = "error"
    elif warning:
        role = "warning"
    elif success:
        role = "success"
    else:
        role = default_role
    _set_label_role(label, role)
    label.setText(text)
    gen = int(label.property("_feedbackGen") or 0)
    if auto_clear_ms > 0 and text and not error and not warning:
        def _clear() -> None:
            try:
                if (
                    label.property("_feedbackGen") == gen
                    and label.property("role") not in ("error", "warning")
                ):
                    label.setText("")
                    _set_label_role(label, default_role)
            except RuntimeError:
                pass

        QTimer.singleShot(auto_clear_ms, _clear)


def text_rows_height(widget, rows: int, *, extra: int = 12) -> int:
    """A pixel height that holds `rows` lines of `widget`'s own font.

    A hard `setFixedHeight(80)` is four lines at the default font and two at
    150 % text scaling: everything the user types past that is reachable only
    by scrolling a box that looks like it should show it. Reading the height
    off the widget's own `fontMetrics()` keeps the box the same *number of
    lines* whatever the font, which is what the layout was drawn for.

    `extra` covers the frame and the document margin a QPlainTextEdit adds
    around its lines — a couple of pixels either way is invisible, a clipped
    last line is not.
    """
    return widget.fontMetrics().lineSpacing() * max(1, rows) + extra


def tab_after(anchor, container) -> None:
    """Put the Tab stops inside `container` directly after `anchor`.

    Qt appends a widget created after its window to the *end* of that
    window's focus chain. A list rebuilt at runtime — the History rows, the
    Home page's recent transcripts — therefore lands behind the footer's
    Save, and Tab walks the page, the footer and only then back up into the
    rows that sit between them on screen (WCAG 2.4.3). Call this after
    every rebuild. Children come in creation order, i.e. top to bottom; the
    inner parts of a compound control (a spin box's line edit) stay with it.
    """
    from PySide6.QtWidgets import QWidget

    tab = Qt.FocusPolicy.TabFocus
    previous = anchor
    for widget in container.findChildren(QWidget):
        parent = widget.parentWidget()
        compound = parent is not container and parent.focusPolicy() & tab
        if compound or not widget.focusPolicy() & tab:
            continue
        QWidget.setTabOrder(previous, widget)
        previous = widget


def own_window_takes_no_text() -> bool:
    """Whether the keyboard belongs to one of the app's own windows, and there
    to nothing that text can go into (`App.own_window_focused`).

    A field the user can write in — a prompt, the replacement rules — is a
    target like any other: dictating into it works. A spin box is none, it
    refuses a sentence. The floating icon and its bubble never take the focus.
    Nor does the tray icon, but where it is a window of its own (X11 trays that
    embed one) Qt calls that active while another program has the keyboard. No
    window manager handles it, which tells it from the real ones.
    """
    from PySide6.QtWidgets import QApplication, QLineEdit, QPlainTextEdit, QTextEdit

    window = QApplication.activeWindow()
    if window is None or window.windowFlags() & Qt.WindowType.BypassWindowManagerHint:
        return False
    field = QApplication.focusWidget()
    return not (
        isinstance(field, (QLineEdit, QPlainTextEdit, QTextEdit)) and not field.isReadOnly()
    )


@contextmanager
def busy_cursor() -> Iterator[None]:
    """Show the wait cursor for the duration of a blocking main-thread call.

    Enumerating audio devices goes through PortAudio, which is documented all
    over this app as able to stall for hundreds of milliseconds — and it runs
    on the Qt main thread, so for that whole time the window neither repaints
    nor answers. Opening the Audio page switches the page *first*, so what the
    user gets is the new page with an empty dropdown and a frozen window: the
    app looks hung exactly when it is working.

    Qt applies an override cursor straight through the platform plugin rather
    than via an event, so it is on screen before the blocking call starts —
    which is what makes this worth anything without moving the enumeration to
    a worker thread (it feeds Qt widgets, and workers never touch Qt here).

    Qt main thread only, and restored in `finally` so a raising call cannot
    leave the whole application stuck behind an hourglass.
    """
    from PySide6.QtWidgets import QApplication

    QApplication.setOverrideCursor(QCursor(Qt.CursorShape.WaitCursor))
    try:
        yield
    finally:
        QApplication.restoreOverrideCursor()


def width_for(button, *labels: str) -> int:
    """How wide `button` is with the widest of `labels` on it. Measured through
    the real size hint (style, padding and font all count) rather than by
    comparing string lengths."""
    original = button.text()
    widest = 0
    for label in labels:
        button.setText(label)
        widest = max(widest, button.sizeHint().width())
    button.setText(original)
    return widest


def pin_width(button, *labels: str) -> None:
    """Stop `button` from resizing when its label is swapped at runtime.

    A control that changes width while the user is pressing it can move out
    from under the cursor, so the release lands nowhere and the click is
    lost — the very failure the Updates page was already reported for.
    """
    button.setMinimumWidth(width_for(button, *labels))


# A settings page grows with the window up to this width, then it stays in the
# middle: across a maximized window "Copy" stood a metre of pixels away from the
# transcript it belongs to.
PAGE_WIDTH = 1000


def cap_page(body) -> None:
    """Keep `body`, alone in its layout, within the width of a page."""
    body.setMaximumWidth(PAGE_WIDTH)


def fit_page(scroll) -> None:
    """Keep the page in `scroll` as wide without its scroll bar as with it, and
    within the width of a page.

    A bar that comes and goes takes its width off the page, so opening a
    section moved the very button that had been clicked. The bar keeps its
    place instead, inside the page's right margin; with nothing to scroll it is
    disabled, and the theme draws no handle for it."""
    bar = scroll.verticalScrollBar()
    scroll.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOn)
    bar.setEnabled(bar.maximum() > bar.minimum())
    bar.rangeChanged.connect(lambda low, high: bar.setEnabled(high > low))
    page = scroll.widget()
    margins = page.layout().contentsMargins()
    bar.ensurePolished()
    room = bar.sizeHint().width()
    margins.setRight(max(0, margins.right() - room))
    page.layout().setContentsMargins(margins)
    page.setMaximumWidth(PAGE_WIDTH - room)  # in line with cap_page
    scroll.setAlignment(Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignTop)


def match_widths(*fields) -> None:
    """Give number fields that stand below one another the width of the widest:
    each asks for the room its own limits need, which leaves a ragged edge."""
    for field in fields:
        field.ensurePolished()  # or the hint lacks the padding of the style sheet
    widest = max(field.sizeHint().width() for field in fields)
    for field in fields:
        field.setMinimumWidth(widest)


def _is_one_line(field) -> bool:
    """Whether a form's field is a single control, or controls side by side —
    not a radio group, whose label belongs to its first line."""
    from PySide6.QtWidgets import QAbstractSpinBox, QComboBox, QHBoxLayout, QLineEdit, QPushButton

    controls = (QComboBox, QAbstractSpinBox, QLineEdit, QPushButton)
    if isinstance(field, controls):
        return True
    row = field.layout()
    return isinstance(row, QHBoxLayout) and any(
        isinstance(row.itemAt(index).widget(), controls) for index in range(row.count())
    )


def level_form_labels(root) -> None:
    """Put the labels of the forms below `root` level with their one-line field,
    and that of a radio group with its first button.

    QFormLayout gives a label at most 7/4 of the height it asks for, at the top
    of the row, so beside a field with a frame the text sits a few pixels high.
    With a little margin the label asks for enough to get the field's whole
    height and centres itself. Not an expanding size policy, which the form
    hands on: the page would then spread the rows over its free height.
    """
    from PySide6.QtWidgets import QFormLayout, QLabel, QRadioButton

    role = QFormLayout.ItemRole
    for form in root.findChildren(QFormLayout):
        for row in range(form.rowCount()):
            items = form.itemAt(row, role.LabelRole), form.itemAt(row, role.FieldRole)
            label, field = (item.widget() if item is not None else None for item in items)
            if not isinstance(label, QLabel) or field is None:
                continue
            radios = field.findChild(QRadioButton) is not None
            if radios or _is_one_line(field):
                # Also the space a radio button has above its text (theme.py).
                label.setContentsMargins(0, 3, 0, 3)
            if radios:
                across = label.alignment() & Qt.AlignmentFlag.AlignHorizontal_Mask
                label.setAlignment(across | Qt.AlignmentFlag.AlignTop)


def quiet_button(*labels: str):
    """An action inside a list row, in the quiet look of theme.py, reading
    `labels[0]`. Name every label it can show: it is wide enough for each of
    them, so none that changes moves its neighbours. A Copy button is the
    first of its group instead and grows into the free space on its left
    (`copy_with_feedback`): as wide as its rare "Copy failed" it would stand
    apart from the others all the time."""
    from PySide6.QtWidgets import QPushButton

    button = QPushButton(labels[0])
    button.setProperty("quiet", True)  # before the width is measured
    if len(labels) > 1:
        pin_width(button, *labels)
    return button


# What a Copy button reads after a click: it worked, it did not.
COPY_OUTCOMES = ("Copied ✓", "Copy failed")


def copy_to_clipboard(text: str) -> bool:
    """Put `text` on the system clipboard; True when it got there.

    Two backends because either one alone loses transcripts: pyperclip works
    without a Qt clipboard owner (and is what the paste injection already
    uses), but needs `xclip`/`xsel` on Linux and raises without them; Qt's own
    clipboard has no such requirement but is bound to this process. Trying the
    second when the first raises means a "Copy" only fails when both do — and
    then it says so (the caller reports it) instead of looking like it worked.

    The pyperclip write is read back, exactly like its worker-thread twin
    `Injector.copy_to_clipboard`: a returning `copy()` only means the call
    returned, and another application can own or overwrite the clipboard in the
    same moment. Every caller announces "Copied to the clipboard" on the
    strength of this return value, so a write that silently took nothing must
    not report True — it falls through to the Qt backend instead.

    Qt main thread only: the fallback touches QApplication.
    """
    if not text:
        return False
    try:
        import pyperclip

        pyperclip.copy(text)
        stored = pyperclip.paste()
        # Windows hands back \r\n for the \n that went in — compare normalized.
        if (stored or "").replace("\r\n", "\n") == text.replace("\r\n", "\n"):
            return True
        log.warning("the clipboard did not take the text (%d chars) — trying Qt", len(text))
    except Exception:
        log.debug("pyperclip clipboard write failed — trying Qt", exc_info=True)
    try:
        from PySide6.QtWidgets import QApplication

        clipboard = QApplication.clipboard()
        clipboard.setText(text)
        # Read back for the same reason the pyperclip branch above does: a
        # returning setText() only means the call returned. Every caller
        # announces "Copied to the clipboard" on this return value, so a Qt
        # write that silently took nothing must report False rather than a
        # promise that fails at the user's next Ctrl+V.
        if (clipboard.text() or "").replace("\r\n", "\n") != text.replace("\r\n", "\n"):
            log.warning("the Qt clipboard did not take the text (%d chars)", len(text))
            return False
        return True
    except Exception:
        log.exception("could not copy text to the clipboard")
        return False


def copy_with_feedback(text: str, button, *, label: str = "Copy") -> bool:
    """Copy `text` and say **on the button** whether it got there.

    Every in-window "Copy" used to flash "Copied ✓" on success and do nothing
    at all on failure — visually identical to a button that was never clicked,
    for the one action whose whole point is that the text is now somewhere
    else. The tray's "Copy last transcript" has always reported the failure
    (App._copy_last_transcript notifies); these buttons are where the user is
    looking, so they report it here instead.

    The failure state stays up longer than the confirmation: "Copied ✓" only
    has to be noticed, "Copy failed" has to be read and acted on. The outcome
    also goes into the button's accessible description, so it is reported to
    assistive tech too and not only to the eye.

    Qt main thread only — `copy_to_clipboard`'s fallback touches QApplication.
    """
    if not text:
        return False
    # Pin the width across every label this button can show, once. Without it
    # the button (and in a transcript row, the text beside it) reflows as the
    # label changes and again when it changes back. A quiet one has room of its
    # own to grow into, see `quiet_button`.
    if not button.property("copyWidthPinned"):
        button.setProperty("copyWidthPinned", True)
        if not button.property("quiet"):
            pin_width(button, label, *COPY_OUTCOMES)
        # Captured in the same one-shot branch, because `restore` below puts it
        # back: reading it at every call would let a second click while the
        # first flash is still pending "restore" that flash's own outcome.
        button.setProperty("copyBaseDescription", button.accessibleDescription())
    ok = copy_to_clipboard(text)
    outcome = COPY_OUTCOMES[0] if ok else COPY_OUTCOMES[1]
    button.setText(outcome)
    # The swapped label is the whole report, and Qt reads an explicit
    # accessible name *instead of* a button's text (QAccessibleButton::text) —
    # so on the Copy buttons that carry one, which is every per-transcript one
    # on the Home and History pages, assistive tech keeps announcing "Copy the
    # transcript from …" and never hears the failure this helper exists to
    # report. The description is the channel that still gets through, and the
    # one the settings window already uses to voice a field's status.
    button.setAccessibleDescription(outcome)

    def restore():
        # The window (and with it this button) may be gone by now — a deleted
        # C++ object raises RuntimeError through the Python wrapper.
        try:
            button.setText(label)
            button.setAccessibleDescription(button.property("copyBaseDescription") or "")
        except RuntimeError:
            pass

    QTimer.singleShot(1200 if ok else 3000, restore)
    return ok


def flash_button(button, message: str, label: str, *, ms: int = 1500) -> None:
    """Show `message` on `button` briefly, then put `label` back.

    The confirmation belongs where the user is looking. A modal box would have
    to be dismissed for an action whose result is already on screen (or on
    disk), and an action whose usual outcome *looks* like nothing happened —
    a device rescan that finds the same list, a reset that was already applied
    — is otherwise indistinguishable from a button that never registered.

    The width is pinned across both labels first so the button (and the row
    beside it) does not reflow twice — same reasoning as `copy_with_feedback`.
    The flashed outcome is also written to the accessible description so screen
    readers announce it, and restored once the flash ends.

    Qt main thread only.
    """
    if not button.property("flashBaseDescriptionSaved"):
        button.setProperty("flashBaseDescriptionSaved", True)
        button.setProperty("flashBaseDescription", button.accessibleDescription())
    widest = button.minimumWidth()
    for candidate in (label, message):
        button.setText(candidate)
        widest = max(widest, button.sizeHint().width())
    button.setMinimumWidth(widest)
    button.setText(message)
    button.setAccessibleDescription(message)
    gen = int(button.property("_flashGen") or 0) + 1
    button.setProperty("_flashGen", gen)

    def restore():
        # The window (and with it this button) may be gone by now — a deleted
        # C++ object raises RuntimeError through the Python wrapper.
        try:
            if button.property("_flashGen") == gen:
                button.setText(label)
                button.setAccessibleDescription(button.property("flashBaseDescription") or "")
        except RuntimeError:
            pass

    QTimer.singleShot(ms, restore)


def pil_to_pixmap(img) -> QPixmap:
    """Convert a Pillow RGBA image to a QPixmap.

    QImage wraps the given buffer without owning it, so we take a deep copy
    before the local `data` bytes go out of scope — otherwise the pixmap would
    reference freed memory.
    """
    img = img.convert("RGBA")
    data = img.tobytes("raw", "RGBA")
    qimg = QImage(data, img.width, img.height, QImage.Format.Format_RGBA8888).copy()
    return QPixmap.fromImage(qimg)


_TRAY_SIZES = (16, 20, 24, 32, 48)


def tray_icon(
    state: str = "idle",
    size: int | None = None,
    *,
    light_bg: bool | None = None,
    badge: str | None = None,
) -> QIcon:
    """Multi-size QIcon of the microphone glyph for sharp HiDPI system trays."""
    if light_bg is None:
        from .theme import is_dark

        light_bg = not is_dark()
    sizes = _TRAY_SIZES if size is None or size in _TRAY_SIZES else (*_TRAY_SIZES, size)
    icon = QIcon()
    for px in sizes:
        icon.addPixmap(pil_to_pixmap(mic_image(state, px, light_bg=light_bg, badge=badge)))
    return icon
