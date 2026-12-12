"""The Home page's "What's new" dialog: the newest changelog section's
highlights, with the full release history from CHANGELOG.md one click away.

Split out of home_page.py, which opens it from the version pill. The two
version helpers moved with it; home_page.py imports them back, so the pill,
the release list and this dialog keep one rule for version labels.
"""

from __future__ import annotations

import html

from PySide6.QtCore import QRect, Qt
from PySide6.QtGui import QGuiApplication
from PySide6.QtWidgets import (
    QDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QPushButton,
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


class WhatsNewDialog(QDialog):
    """Compact modal dialog showing the latest highlights and expandable full
    release history from CHANGELOG.md."""

    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        self.setModal(True)
        self.setWindowTitle(f"What's new in {APP_NAME}")
        self.setMinimumWidth(460)
        self.resize(540, 360)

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
        summary_box.setSpacing(6)
        if highlights:
            for entry in highlights[:5]:
                safe_title = html.escape(entry.title, quote=True)
                if entry.detail:
                    brief = entry.detail.split(". ", 1)[0].rstrip(".")
                    if len(brief) > 130:
                        brief = brief[:129].rsplit(" ", 1)[0].rstrip(" ,;:-—–") + "…"
                    else:
                        brief = f"{brief}."
                    safe_detail = html.escape(brief, quote=True)
                    bullet_html = f"<b>{safe_title}</b> — {safe_detail}"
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
        root.addWidget(summary_card)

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

    def _toggle_full_changelog(self) -> None:
        showing = self.full_browser.isHidden()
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
            screen = self.screen() or QGuiApplication.primaryScreen()
            avail = screen.availableGeometry() if screen is not None else QRect()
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
            self.adjustSize()
