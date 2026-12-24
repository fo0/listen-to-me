"""The Home page's "What's new" dialog: the newest changelog section's
highlights, with the full release history from CHANGELOG.md one click away.

Split out of home_page.py, which opens it from the version pill. The two
version helpers moved with it; home_page.py imports them back, so the pill,
the release list and this dialog keep one rule for version labels.
"""

from __future__ import annotations

import html
import re

from PySide6.QtCore import QRect, Qt
from PySide6.QtGui import QGuiApplication
from PySide6.QtWidgets import (
    QDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QScrollArea,
    QTextBrowser,
    QVBoxLayout,
    QWidget,
)

from . import APP_NAME, __version__, changelog
from .qtutil import elastic_label


def _is_dev_version(version: str) -> bool:
    v = (version or "").strip().lower()
    return not v or "dev" in v or v.startswith("0.0.0")


def _format_tag(tag: str) -> str:
    clean = str(tag or "").strip()
    if not clean:
        return ""
    return clean if clean.lower().startswith("v") else f"v{clean}"


_NO_LIMIT = 16777215  # Qt's QWIDGETSIZE_MAX

# "(#541)", "(#532, #534)": where the work is tracked, nothing to read here.
_ISSUES = re.compile(r"\s*\(#\d+(?:,\s*#\d+)*\)")
_SENTENCE_END = re.compile(r"(?<=[.!?])\s+(?=[A-Z“\"])")
# What a sentence longer than _BRIEF_CHARS can do without, in the order it goes:
# a remark in brackets, a second main clause, an aside between dashes, what a
# dash or a colon adds, a subordinate clause. The main clause is left whole.
_BRIEF_CHARS = 150
_SPARE_PARTS = tuple(
    (re.compile(pattern), replacement)
    for pattern, replacement in (
        (r"\s*\([^()]*\)", ""),
        (r";\s.*", ""),
        (r"\s—\s[^—]*\s—\s", " "),
        (r"\s—\s.*", ""),
        (r":\s.*", ""),
        (r",\s(?:so|and|because|which|where)\s.*", ""),
    )
)


def _whole(text: str) -> bool:
    """No quotation or bracket is left open, so `text` can end here."""
    return text.count('"') % 2 == 0 and all(
        text.count(left) == text.count(right) for left, right in ("“”", "()")
    )


def _brief(detail: str) -> str:
    """One sentence out of a changelog entry's text, as short as it gets while
    it still reads as a sentence — never cut off in the middle."""
    detail = _ISSUES.sub("", detail).lstrip(" ,;:—–-").rstrip()
    sentence = detail
    for end in _SENTENCE_END.finditer(detail):
        if _whole(detail[: end.start()]):
            sentence = detail[: end.start()]
            break
    for pattern, replacement in _SPARE_PARTS:
        if len(sentence) <= _BRIEF_CHARS:
            break
        shorter = pattern.sub(replacement, sentence)
        # Next to nothing left: that part carried the news.
        if len(shorter) >= 40 and _whole(shorter):
            sentence = shorter
    sentence = sentence.rstrip(" ,;:—–-")
    return sentence if not sentence or sentence[-1] in ".!?…" else f"{sentence}."


class WhatsNewDialog(QDialog):
    """Compact modal dialog showing the latest highlights and expandable full
    release history from CHANGELOG.md."""

    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        self.setModal(True)
        self.setWindowTitle(f"What's new in {APP_NAME}")
        self.setMinimumWidth(460)
        self.resize(540, 360)  # until shown, see _fit_height
        self._fitted = False

        root = QVBoxLayout(self)
        root.setContentsMargins(20, 18, 20, 16)
        root.setSpacing(10)

        title = QLabel(f"What's new in {APP_NAME}")
        title.setProperty("role", "title")
        elastic_label(title, min_chars=16)
        root.addWidget(title)

        heading, highlights = changelog.latest_highlights(limit=5)
        installed = (
            f"Development build ({__version__})"
            if _is_dev_version(__version__)
            else f"Installed version: {_format_tag(__version__)}"
        )
        subtitle_text = f"{heading} · {installed}" if heading else installed
        subtitle = QLabel(subtitle_text)
        subtitle.setProperty("role", "hint")
        elastic_label(subtitle, min_chars=16)
        root.addWidget(subtitle)

        summary_card = QFrame()
        summary_card.setProperty("card", "stat")
        summary_box = QVBoxLayout(summary_card)
        summary_box.setContentsMargins(14, 12, 14, 12)
        summary_box.setSpacing(8)
        if highlights:
            for entry in highlights[:5]:
                safe_title = html.escape(entry.title, quote=True)
                brief = _brief(entry.detail)
                if brief:
                    bullet_html = f"<b>{safe_title}</b> — {html.escape(brief, quote=True)}"
                else:
                    bullet_html = f"<b>{safe_title}</b>"
                bullet = QLabel(f"• {bullet_html}")
                bullet.setTextFormat(Qt.TextFormat.RichText)
                bullet.setOpenExternalLinks(False)
                elastic_label(bullet, min_chars=20)
                summary_box.addWidget(bullet)
        else:
            empty = QLabel("No changelog entries are available in this build.")
            empty.setProperty("role", "hint")
            elastic_label(empty, min_chars=16)
            summary_box.addWidget(empty)
        summary_box.addStretch(1)
        self._summary_card = summary_card
        self.summary_area = QScrollArea()
        self.summary_area.setWidgetResizable(True)
        self.summary_area.setFrameShape(QFrame.Shape.NoFrame)
        self.summary_area.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.summary_area.setAccessibleName("Newest changes")
        self.summary_area.setWidget(summary_card)
        root.addWidget(self.summary_area, 1)

        self.full_browser = QTextBrowser()
        self.full_browser.setReadOnly(True)
        self.full_browser.setOpenLinks(False)
        self.full_browser.setOpenExternalLinks(False)
        self.full_browser.setAccessibleName("Full release changelog")
        self.full_browser.setMinimumHeight(200)
        self.full_browser.setHtml(changelog.changelog_html())
        self.full_browser.setVisible(False)
        root.addWidget(self.full_browser, 1)

        footer = QHBoxLayout()
        footer.setSpacing(10)
        self.toggle_button = QPushButton("Show full changelog")
        self.toggle_button.setAutoDefault(False)
        self.toggle_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.toggle_button.setToolTip("Expand or collapse the complete release history.")
        self.toggle_button.clicked.connect(self._toggle_full_changelog)
        footer.addWidget(self.toggle_button)
        footer.addStretch(1)

        self.close_button = QPushButton("Close")
        self.close_button.setProperty("accent", True)
        self.close_button.setDefault(True)
        self.close_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.close_button.clicked.connect(self.accept)
        footer.addWidget(self.close_button)
        root.addLayout(footer)
        self.close_button.setFocus()

    def showEvent(self, event) -> None:  # noqa: N802 (Qt naming)
        # Before QDialog places the window, which goes by its size.
        if not self._fitted:
            self._fitted = True
            self._fit_height()
        super().showEvent(event)

    def _available(self) -> QRect:
        """The room of the screen the dialog is on; empty when Qt names none."""
        screen = self.screen() or QGuiApplication.primaryScreen()
        return screen.availableGeometry() if screen is not None else QRect()

    def _fit_height(self) -> None:
        """As high as the newest changes need, at most the screen; then they
        scroll."""
        layout = self.layout()
        margins = layout.contentsMargins()
        for child in self.findChildren(QWidget):
            child.ensurePolished()
        card = self._summary_card
        listed = card.heightForWidth(self.width() - margins.left() - margins.right())
        self.summary_area.setFixedHeight(listed)  # its own hint stops at 24 lines
        height = layout.totalHeightForWidth(self.width())
        self.summary_area.setMinimumHeight(0)
        self.summary_area.setMaximumHeight(_NO_LIMIT)
        room = self._available().height()
        if room > 0:
            # No frame is known before the first show; QDialog assumes 40 too.
            frame = max(0, self.frameGeometry().height() - self.height()) or 40
            height = min(height, room - frame)
        # The bar of the lower dialog would stay: it narrows the text, which
        # then needs more height than there is.
        policy = Qt.ScrollBarPolicy
        self.summary_area.setVerticalScrollBarPolicy(policy.ScrollBarAlwaysOff)
        self.resize(self.width(), height)
        layout.activate()
        self.summary_area.setVerticalScrollBarPolicy(policy.ScrollBarAsNeeded)

    def _toggle_full_changelog(self) -> None:
        showing = self.full_browser.isHidden()
        # In place of the highlights, which it contains.
        self.summary_area.setVisible(not showing)
        self.full_browser.setVisible(showing)
        self.toggle_button.setText(
            "Hide full changelog" if showing else "Show full changelog"
        )
        if showing:
            height = max(self.height(), 560)
            # Never taller than the screen the dialog is on, title bar
            # included, and moved up when growing pushed its bottom edge past
            # the screen's: a 1600×900 laptop at 150 % has about 570 usable
            # pixels, and whatever lies below them — Close — sits under the
            # taskbar (as SettingsWindow._clamp_to_screen).
            avail = self._available()
            if avail.height() > 0:
                frame = max(0, self.frameGeometry().height() - self.height())
                height = min(height, avail.height() - frame)
            self.resize(max(self.width(), 560), height)
            if avail.height() > 0:
                overflow = self.frameGeometry().bottom() - avail.bottom()
                if overflow > 0:
                    self.move(self.x(), max(avail.top(), self.y() - overflow))
            # Into the history just opened: the arrow keys and Page Down
            # scroll it at once instead of after a Tab, and a screen reader
            # announces "Full release changelog" as the answer to the press.
            self.full_browser.setFocus(Qt.FocusReason.OtherFocusReason)
        else:
            self._fit_height()
