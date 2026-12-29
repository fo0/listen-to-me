"""Modern Qt look: Fusion base + a light/dark palette that follows the OS,
plus a compact stylesheet for rounded inputs, accent buttons and the settings
sidebar. Call apply_theme(app) once, right after the QApplication is created.
"""

from __future__ import annotations

import hashlib
import logging
import os
from functools import lru_cache
from pathlib import Path

from PySide6.QtCore import QStandardPaths
from PySide6.QtGui import QColor, QImageReader, QPalette
from PySide6.QtWidgets import QApplication

from .config import config_dir

log = logging.getLogger(__name__)

ACCENT = "#4f6ef7"
ACCENT_DOWN = "#3c56cf"
# Fill of a solid accent control — the accent buttons (Save, Apply, Download &
# install, the key picker's OK) and every text selection. Deliberately a shade
# deeper than ACCENT: their label is white at the app's normal 10 pt, and on
# ACCENT itself that reads 4.28:1 — below the 4.5:1 WCAG minimum for normal
# text, and the hover shade it used to lift to (#6a84f8) was 3.35:1. ACCENT
# keeps every place it is a *shape* rather than a label — borders, focus rings,
# the painted nav glyphs — where the 3:1 non-text minimum applies and it clears
# it. gui_smoke asserts both thresholds.
ACCENT_FILL = "#4560db"
ACCENT_HOVER = "#4a66ea"
# The accent as *text* on a light surface: the hero's white record button, and
# the light scheme's "accent_text" token. ACCENT itself reads 4.28:1 on white
# and only 3.50:1 on the tinted sidebar selection, so it is never a label.
ACCENT_DEEP = "#3a4dbb"
# Stops of the hero gradient on the Home page (indigo → violet), darker than
# ACCENT so white and #eef1ff hero text clear >= 4.5:1 WCAG AA contrast across
# both ends of the gradient (6.02:1 and 6.32:1).
HERO_START = "#364fc7"
HERO_END = "#5f3dc4"

# Palette tokens per scheme. Kept together so the QSS below and the QPalette
# stay in sync. "accent_soft" is the tinted selection/hover surface modern
# sidebars use instead of a solid accent block.
_LIGHT = {
    "window": "#f5f6fa",
    "base": "#ffffff",
    "alt": "#eceef4",
    "text": "#1b1d26",
    "muted": "#5c6270",
    "border": "#d8dbe4",
    "hover": "#e8eaf1",
    "sidebar": "#eceff5",
    # Scroll-bar handle. Deliberately NOT "border": at ~1.3:1 against the page
    # the handle was invisible, and with the horizontal bar switched off it is
    # the only hint that a settings page continues below the fold. These clear
    # the 3:1 WCAG minimum for non-text UI components (asserted by gui_smoke).
    "scroll": "#868c9c",
    # Outline of an empty check box / radio button and the unfilled part of the
    # slider. NOT "border": the outline is the whole control while nothing is
    # ticked, so it has to clear 3:1 on every surface (asserted by gui_smoke).
    "control": "#767d8e",
    "accent_soft": "#e2e8fd",
    # The accent wherever it is a label rather than a shape: the selected
    # sidebar entry, the footer link on hover, the Help page's links. ACCENT
    # lands between 3.0:1 and 4.3:1 on all of those, so each scheme carries a
    # shade that clears 4.5:1 on its own surfaces (asserted by gui_smoke).
    "accent_text": ACCENT_DEEP,
    "on_accent": "#ffffff",
    "disabled": "#a2a7b3",
    # Surface of a disabled button. Its own token rather than "alt"/"window":
    # it has to read as inert against BOTH the page background and a card, and
    # dropping the accent fill onto it is the main "this control is dead" cue.
    "disabled_bg": "#e6e8ef",
    "danger": "#b3261e",
    "danger_hover": "#f7e7e5",
    "warning": "#9a4a00",
    "warning_soft": "#fef3c7",
    "success": "#156e38",
}
_DARK = {
    "window": "#17181c",
    "base": "#1f2127",
    "alt": "#24262d",
    "text": "#e7e9ee",
    "muted": "#9aa1ad",
    "border": "#33363f",
    "hover": "#2a2d35",
    "sidebar": "#101114",
    "scroll": "#6e7381",  # see the light palette's note
    "control": "#7f8593",  # see the light palette's note
    "accent_soft": "#28304f",
    "accent_text": "#9aabfc",  # see the light palette's note
    "on_accent": "#ffffff",
    "disabled": "#5b6069",
    "disabled_bg": "#1a1c21",  # see the light palette's note
    "danger": "#f2b8b5",
    "danger_hover": "#3b2a29",
    "warning": "#f5b95b",
    "warning_soft": "#332818",
    "success": "#5ad28b",
}


def tokens() -> dict:
    """The palette tokens for the current OS scheme — for widgets that paint
    or build icons in code (nav glyphs, Home page) and must match the QSS."""
    return _DARK if is_dark() else _LIGHT


def is_dark(app: QApplication | None = None) -> bool:
    """Whether the OS is currently in dark mode (best-effort)."""
    app = app or QApplication.instance()
    try:
        from PySide6.QtCore import Qt

        scheme = app.styleHints().colorScheme()
        if scheme == Qt.ColorScheme.Dark:
            return True
        if scheme == Qt.ColorScheme.Light:
            return False
    except Exception:
        log.debug("colorScheme() unavailable — falling back to palette luminance", exc_info=True)
    # Fallback for Qt < 6.5: guess from the current window colour.
    try:
        return app.palette().color(QPalette.ColorRole.Window).lightness() < 128
    except Exception:
        return False


def _palette(t: dict) -> QPalette:
    p = QPalette()
    C = QColor
    Role = QPalette.ColorRole
    Group = QPalette.ColorGroup
    p.setColor(Role.Window, C(t["window"]))
    p.setColor(Role.WindowText, C(t["text"]))
    p.setColor(Role.Base, C(t["base"]))
    p.setColor(Role.AlternateBase, C(t["alt"]))
    p.setColor(Role.Text, C(t["text"]))
    p.setColor(Role.Button, C(t["window"]))
    p.setColor(Role.ButtonText, C(t["text"]))
    p.setColor(Role.ToolTipBase, C(t["base"]))
    p.setColor(Role.ToolTipText, C(t["text"]))
    p.setColor(Role.Highlight, C(ACCENT_FILL))
    p.setColor(Role.HighlightedText, C(t["on_accent"]))
    p.setColor(Role.PlaceholderText, C(t["muted"]))
    p.setColor(Role.Link, C(t["accent_text"]))
    p.setColor(Role.Mid, C(t["scroll"]))
    for role in (Role.WindowText, Role.Text, Role.ButtonText):
        p.setColor(Group.Disabled, role, C(t["disabled"]))
    return p


# Arrows, check marks and radio dots ------------------------------------------
#
# The stylesheet below paints the input backgrounds and borders, which switches
# Qt to stylesheet rendering for those widgets. The moment QComboBox::drop-down
# (or a spin-box button) is styled, Qt stops drawing the native arrow and expects
# one to be supplied as an image — without it the arrows silently vanish, which
# is barely noticeable on the light palette but completely invisible on the dark
# one. Qt style sheets can't load an inline / `data:` image, so we render tiny
# theme-coloured chevrons to SVG files in the cache dir once and point `image:`
# at them (SVG so they stay crisp at any display scale). The marks of check boxes
# and radio buttons follow the same rule: once the indicator has a background,
# its tick has to come from us too.

# Shape → (path, stroke width). The dot is a round-capped stroke of no length.
_MARK_PATHS = {
    "down": ("M4 6.5 L8 10.5 L12 6.5", 1.7),
    "up": ("M4 9.5 L8 5.5 L12 9.5", 1.7),
    "right": ("M6.5 4 L10.5 8 L6.5 12", 1.7),
    "check": ("M3.8 8.4 L6.8 11.4 L12.2 5.2", 2.0),
    "dot": ("M8 8 L8 8.01", 6.5),
}


def _mark_svg(shape: str, color: str) -> str:
    path, width = _MARK_PATHS[shape]
    return (
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 16 16" '
        'width="16" height="16">'
        f'<path d="{path}" fill="none" stroke="{color}" '
        f'stroke-width="{width}" stroke-linecap="round" stroke-linejoin="round"/></svg>'
    )


@lru_cache(maxsize=1)
def _svg_supported() -> bool:
    """Whether Qt can rasterise SVG here — i.e. the ``qsvg`` image plugin is
    present. A QSS ``image: url(….svg)`` renders through that same plugin, so if
    it's missing (e.g. a packaged build that didn't bundle it) our chevrons would
    silently fail to draw *and* the styled spin-box buttons would lose their
    native arrows — a ticked check box even its tick. When this is False we emit
    none of those rules and let Qt draw its native arrows and indicators instead.
    Constant per process, so cached."""
    try:
        formats = {bytes(f).decode().lower() for f in QImageReader.supportedImageFormats()}
        return "svg" in formats
    except Exception:
        log.debug("could not query supported image formats", exc_info=True)
        return False


def _own_dir(path: Path) -> Path:
    """Create ``path`` as a directory only this user can reach, and refuse it
    if it turns out to belong to somebody else.

    ``mkdir(parents=True, exist_ok=True)`` accepts a directory — or a symlink
    pointing at one — that another user created first. Under a per-user root
    that should never happen, so an unexpected owner is a signal, not a
    detail: every file written here is read back through a QSS ``url()``,
    i.e. it styles the app's own windows. Raising leaves the caller with Qt's
    native arrows, which is a visible fallback rather than a hijack.

    Windows carries the restriction in the profile's ACL, which ``os.chmod``
    cannot express, so the ownership check and the mode are POSIX-only.
    """
    path.mkdir(parents=True, exist_ok=True, mode=0o700)
    if os.name != "posix":
        return path
    # Before chmod/stat, which both follow symlinks.
    if path.is_symlink():
        raise OSError(f"{path} is a symlink — refusing to use it for theme assets")
    owner = os.stat(path).st_uid
    if owner != os.getuid():
        raise OSError(f"{path} is owned by uid {owner}, not {os.getuid()}")
    os.chmod(path, 0o700)
    return path


def _asset_dir() -> Path:
    """Directory for the generated arrow and mark SVGs — always one the current
    user owns.

    The fallback used to be ``<system temp>/listen-to-me``, which is the same
    predictable path for every account on the machine: on a multi-user host
    anyone can create it first and then own a directory this app treats as its
    own. The app's config dir (``config.config_dir()``) is per-user by
    construction, so both branches now land somewhere only we can write.
    """
    base = QStandardPaths.writableLocation(QStandardPaths.StandardLocation.CacheLocation)
    root = Path(base) if base else config_dir() / "cache"
    d = root / "theme-arrows"
    try:
        return _own_dir(d)
    except OSError:
        log.warning(
            "cannot use %s for the generated arrow assets — falling back to Qt's native arrows",
            d,
            exc_info=True,
        )
        raise


def _mark_asset(shape: str, color: str) -> str | None:
    """Write a themed arrow or mark SVG (idempotently) and return its path with
    forward slashes, ready to drop into a QSS ``url("…")``. Returns None if the
    file can't be written so the caller can fall back to Qt's native look.

    Written via a temp sibling + ``os.replace`` like config.atomic_write_json,
    fsync included: the existence check never re-validates the content, so a
    write cut short (crash, full disk) would otherwise leave a truncated SVG
    that every later run happily reuses — arrows silently broken for good.
    Closing the temp file only hands the bytes to the OS cache; without the
    flush a power loss can land the rename ahead of the data and leave exactly
    the zero-length asset the replace exists to rule out.
    """
    try:
        svg = _mark_svg(shape, color)
        digest = hashlib.md5(svg.encode("utf-8"), usedforsecurity=False).hexdigest()[:10]
        path = _asset_dir() / f"{shape}-{digest}.svg"
        if not path.exists():
            tmp = path.with_name(f"{path.name}.{os.getpid()}.tmp")
            try:
                with open(tmp, "w", encoding="utf-8") as fh:
                    fh.write(svg)
                    fh.flush()
                    os.fsync(fh.fileno())
                os.replace(tmp, path)
            except Exception:
                tmp.unlink(missing_ok=True)
                raise
        return path.as_posix()
    except Exception:
        log.debug("could not generate the %s asset", shape, exc_info=True)
        return None


def _arrows(t: dict) -> dict | None:
    """Paths of the arrows and marks the QSS needs, each in its normal and its
    disabled colour. None if SVG can't be rendered or any asset failed, so the
    QSS can fall back to Qt's native arrows and indicators instead of hiding
    them."""
    if not _svg_supported():
        return None
    normal = {
        "down": t["text"],
        "up": t["text"],
        "right": t["muted"],
        "check": t["on_accent"],
        "dot": t["on_accent"],
    }
    assets = {shape: _mark_asset(shape, color) for shape, color in normal.items()}
    assets |= {f"{shape}_disabled": _mark_asset(shape, t["disabled"]) for shape in normal}
    if any(v is None for v in assets.values()):
        return None
    return assets


def _arrow_qss(t: dict, arrows: dict | None) -> str:
    """Arrow rules for combo boxes and spin boxes. With generated chevrons the
    drop-down button stays borderless and shows our themed glyph; without them we
    emit nothing so Qt keeps drawing its native (palette-coloured) arrows."""
    if not arrows:
        return ""
    return f"""
    QComboBox::drop-down {{ border: none; width: 22px; }}
    QComboBox::down-arrow {{ image: url("{arrows["down"]}"); width: 12px; height: 12px; }}
    QComboBox::down-arrow:disabled {{ image: url("{arrows["down_disabled"]}"); }}
    /* A button that opens a menu carries the chevron of a combo box. */
    QPushButton::menu-indicator {{
        image: url("{arrows["down"]}"); width: 12px; height: 12px;
        subcontrol-origin: padding; subcontrol-position: center right; right: 6px;
    }}
    QPushButton::menu-indicator:disabled {{ image: url("{arrows["down_disabled"]}"); }}

    QSpinBox, QDoubleSpinBox {{ padding-right: 22px; }}
    QSpinBox::up-button, QDoubleSpinBox::up-button {{
        subcontrol-origin: border; subcontrol-position: top right;
        width: 20px; border: none; border-top-right-radius: 8px;
    }}
    QSpinBox::down-button, QDoubleSpinBox::down-button {{
        subcontrol-origin: border; subcontrol-position: bottom right;
        width: 20px; border: none; border-bottom-right-radius: 8px;
    }}
    QSpinBox::up-button:hover, QDoubleSpinBox::up-button:hover,
    QSpinBox::down-button:hover, QDoubleSpinBox::down-button:hover {{ background: {t["hover"]}; }}
    QSpinBox::up-arrow, QDoubleSpinBox::up-arrow {{ image: url("{arrows["up"]}"); width: 11px; height: 11px; }}
    QSpinBox::down-arrow, QDoubleSpinBox::down-arrow {{ image: url("{arrows["down"]}"); width: 11px; height: 11px; }}
    /* ':off' dims the arrow once a step reaches the min/max limit, matching the
       disabled look (and the native arrows this replaced). */
    QSpinBox::up-arrow:disabled, QSpinBox::up-arrow:off,
    QDoubleSpinBox::up-arrow:disabled, QDoubleSpinBox::up-arrow:off {{ image: url("{arrows["up_disabled"]}"); }}
    QSpinBox::down-arrow:disabled, QSpinBox::down-arrow:off,
    QDoubleSpinBox::down-arrow:disabled, QDoubleSpinBox::down-arrow:off {{ image: url("{arrows["down_disabled"]}"); }}
    """


def _indicator_qss(t: dict, marks: dict | None) -> str:
    """Check boxes, radio buttons and the checkable menu entries, which share one
    look. Without the generated marks nothing is styled here: a background on
    `::indicator` switches the native tick off, and an accent-filled box that
    never shows its tick is worse than Qt's own."""
    if not marks:
        return "QCheckBox::indicator, QRadioButton::indicator { width: 17px; height: 17px; }"
    return f"""
    QCheckBox::indicator, QRadioButton::indicator, QMenu::indicator {{
        width: 16px;
        height: 16px;
        background: {t["base"]};
        border: 1px solid {t["control"]};
        border-radius: 5px;
    }}
    QRadioButton::indicator, QMenu::indicator:exclusive {{ border-radius: 9px; }}
    QMenu::indicator {{ margin-left: 8px; }}
    QCheckBox::indicator:hover, QRadioButton::indicator:hover {{ border-color: {ACCENT}; }}
    QCheckBox::indicator:checked, QRadioButton::indicator:checked, QMenu::indicator:checked {{
        background: {ACCENT_FILL};
        border-color: {ACCENT_FILL};
        image: url("{marks["check"]}");
    }}
    QRadioButton::indicator:checked, QMenu::indicator:exclusive:checked {{
        image: url("{marks["dot"]}");
    }}
    QCheckBox::indicator:checked:hover, QRadioButton::indicator:checked:hover {{
        border-color: {ACCENT};
    }}
    /* Last and as specific as the rules above, so neither the accent fill nor
       the hover outline comes back on a dead option; the mark stays. */
    QCheckBox::indicator:disabled, QCheckBox::indicator:checked:disabled,
    QRadioButton::indicator:disabled, QRadioButton::indicator:checked:disabled,
    QMenu::indicator:disabled, QMenu::indicator:checked:disabled {{
        background: {t["disabled_bg"]};
        border-color: {t["disabled"]};
    }}
    QCheckBox::indicator:checked:disabled, QMenu::indicator:checked:disabled {{
        image: url("{marks["check_disabled"]}");
    }}
    QRadioButton::indicator:checked:disabled, QMenu::indicator:exclusive:checked:disabled {{
        image: url("{marks["dot_disabled"]}");
    }}

    QMenu::right-arrow {{ image: url("{marks["right"]}"); width: 14px; height: 14px; }}
    QMenu::right-arrow:disabled {{ image: url("{marks["right_disabled"]}"); }}
    """


def _qss(t: dict) -> str:
    arrows = _arrows(t)
    return f"""
    QWidget {{ color: {t["text"]}; }}
    QDialog, QMainWindow {{ background: {t["window"]}; }}

    /* Sidebar: branding header + navigation. The selected row uses a tinted
       accent surface with accent text (not a solid accent block) — the modern
       "pill" look, and the icon recolours via its Selected pixmap. */
    QWidget#sidebar {{ background: {t["sidebar"]}; }}
    QLabel#brandName {{ font-size: 12.5pt; font-weight: 700; }}
    QLabel#brandTag {{ color: {t["muted"]}; font-size: 8.5pt; }}
    QListWidget#nav {{
        background: transparent;
        border: none;
        outline: 0;
        padding: 4px 8px;
        min-width: 172px;
        max-width: 210px;
    }}
    /* `outline: 0` above drops the native focus rect, and the selected row
       looks the same with or without focus — so tabbing into the sidebar
       changed not a pixel. The row that holds focus is ringed in its own
       text colour, like the hero buttons; the transparent border reserves
       the ring's width (padding is 1px smaller to match), so rows never
       move when focus arrives. */
    QListWidget#nav::item {{
        padding: 8px 11px;
        border: 1px solid transparent;
        border-radius: 8px;
        margin: 2px 2px;
        color: {t["muted"]};
    }}
    QListWidget#nav::item:selected {{ background: {t["accent_soft"]}; color: {t["accent_text"]}; }}
    QListWidget#nav::item:focus {{ border-color: {t["accent_text"]}; }}
    QListWidget#nav::item:hover:!selected:!disabled {{ background: {t["hover"]}; color: {t["text"]}; }}
    /* Section headers are non-selectable (disabled) rows: muted, extra space above. */
    QListWidget#nav::item:disabled {{
        background: transparent;
        color: {t["muted"]};
        padding: 11px 11px 1px 11px;
    }}

    QStackedWidget > QWidget {{ background: {t["window"]}; }}

    QLabel[role="hint"] {{ color: {t["muted"]}; }}
    /* An inline validation error must not look like the help text next to it:
       in muted grey the two are indistinguishable, so the message reads as one
       more hint rather than as the reason the wizard refused to continue. */
    QLabel[role="error"] {{ color: {t["danger"]}; font-weight: 600; }}
    QLabel[role="warning"] {{ color: {t["warning"]}; font-weight: 600; }}
    QLabel[role="success"] {{ color: {t["success"]}; font-weight: 600; }}
    QLabel[role="beta"] {{
        background: {t["accent_soft"]};
        color: {t["accent_text"]};
        border-radius: 4px;
        padding: 1px 5px;
        font-size: 8pt;
        font-weight: 600;
    }}
    QLabel[role="title"] {{ font-size: 15pt; font-weight: 600; }}
    /* Setup wizard: the step line above each page's title. */
    QLabel[role="step"] {{ color: {t["muted"]}; font-size: 8.5pt; }}
    QFrame[role="stepDone"] {{ background: {ACCENT}; border-radius: 1px; }}
    QFrame[role="stepOpen"] {{ background: {t["border"]}; border-radius: 1px; }}

    /* Home page ------------------------------------------------------- */
    /* Hero card: accent gradient with white content; its children must not
       inherit an opaque background. */
    QFrame#hero {{
        background: qlineargradient(x1:0, y1:0, x2:1, y2:1,
            stop:0 {HERO_START}, stop:1 {HERO_END});
        border: none;
        border-radius: 14px;
    }}
    /* While recording the hero flips to a warm "live" gradient. Deliberately
       deep enough that both #ffffff and #fff0ed clear >= 4.5:1 across both
       gradient stops. */
    QFrame#hero[state="recording"] {{
        background: qlineargradient(x1:0, y1:0, x2:1, y2:1,
            stop:0 #b91c1c, stop:1 #c2410c);
    }}
    QFrame#hero QLabel {{ background: transparent; color: #ffffff; }}
    QLabel#heroState {{ font-size: 16pt; font-weight: 700; }}
    /* Secondary line: dimmed enough to keep the hierarchy, bright enough to
       read on the gradient — and warm-tinted on the red one, where a cool
       tint washes out. */
    QLabel#heroHint {{ color: #eef1ff; }}
    QFrame#hero[state="recording"] QLabel#heroHint {{ color: #fff0ed; }}
    QLabel#keycap {{
        background: #30ffffff;
        border: 1px solid #55ffffff;
        border-radius: 6px;
        padding: 3px 10px;
        font-weight: 600;
    }}
    QPushButton#recordBtn {{
        background: #ffffff;
        color: {ACCENT_DEEP};
        border: none;
        border-radius: 10px;
        padding: 11px 24px;
        font-weight: 700;
    }}
    QPushButton#recordBtn:hover {{ background: #eef1ff; }}
    QPushButton#recordBtn:pressed {{ background: #dbe2fe; }}
    QFrame#hero[state="recording"] QPushButton#recordBtn {{ color: #d93a3f; }}
    QPushButton#recordBtn:disabled {{ background: #66ffffff; color: {ACCENT_DOWN}; }}
    QPushButton#heroCancel {{
        background: transparent;
        color: #ffffff;
        border: 1px solid #66ffffff;
        border-radius: 10px;
        padding: 11px 18px;
    }}
    QPushButton#heroCancel:hover {{ background: #22ffffff; }}
    QPushButton#whatsNewPill {{
        background: #2e000000;
        color: #ffffff;
        border: 1px solid #55ffffff;
        border-radius: 12px;
        padding: 4px 12px;
        min-height: 0;
        font-size: 8.5pt;
        font-weight: 600;
    }}
    QPushButton#whatsNewPill:hover {{ background: #42000000; border-color: #88ffffff; }}
    QPushButton#whatsNewPill:pressed {{ background: #55000000; }}
    QPushButton#whatsNewPill:focus {{ border: 1px solid #ffffff; }}

    QFrame#alertBar {{
        background: {t["warning_soft"]};
        border: 1px solid {t["border"]};
        border-left: 3px solid {t["warning"]};
        border-radius: 10px;
        padding: 8px 12px;
    }}
    QFrame#updateBanner {{
        background: {t["accent_soft"]};
        border: 1px solid {t["border"]};
        border-left: 3px solid {ACCENT_FILL};
        border-radius: 10px;
        padding: 8px 12px;
    }}
    QFrame#alertBar QLabel, QFrame#updateBanner QLabel {{
        background: transparent;
    }}

    /* Clickable at-a-glance stat cards + quick-action tiles. */
    /* Two widget classes wear this look: the at-a-glance cards are buttons
       (home_page._StatCard — a QAbstractButton, so a screen reader is told
       so), the Recent transcripts panel is a plain frame. */
    QFrame[card="stat"], QAbstractButton[card="stat"] {{
        background: {t["base"]};
        border: 1px solid {t["border"]};
        border-radius: 12px;
    }}
    QFrame[card="stat"]:hover, QAbstractButton[card="stat"]:hover {{
        border: 1px solid {ACCENT};
    }}
    /* The at-a-glance cards are clickable controls and take keyboard focus —
       ring them like a button (same width, so nothing shifts). */
    QAbstractButton[card="stat"]:focus {{ border: 1px solid {ACCENT}; }}
    QFrame[card="stat"] QLabel, QAbstractButton[card="stat"] QLabel {{
        background: transparent;
    }}
    QLabel[role="cardTitle"] {{
        color: {t["muted"]};
        font-size: 8.5pt;
        font-weight: 600;
        letter-spacing: 1px;
    }}
    QLabel[role="cardValue"] {{ font-weight: 600; }}
    QFrame[role="divider"] {{ background: {t["border"]}; border: none; }}
    QPushButton[quick="true"] {{
        background: {t["base"]};
        border: 1px solid {t["border"]};
        border-radius: 10px;
        padding: 10px 14px;
        text-align: left;
    }}
    QPushButton[quick="true"]:hover {{ background: {t["hover"]}; border-color: {ACCENT}; }}
    QPushButton[quick="true"]:pressed {{ background: {t["alt"]}; }}
    /* Section headings between the Home card groups. */
    QLabel[role="section"] {{
        color: {t["muted"]};
        font-size: 9pt;
        font-weight: 700;
        letter-spacing: 1px;
    }}
    /* Header row of a section that opens on demand (collapsible.py): no box of
       its own inside a card. The transparent border reserves the ring's space. */
    QToolButton[role="collapse"] {{
        background: transparent;
        border: 1px solid transparent;
        border-radius: 6px;
    }}
    QToolButton[role="collapse"]:hover {{ background: {t["hover"]}; }}
    QToolButton[role="collapse"]:pressed {{ background: {t["alt"]}; }}
    QToolButton[role="collapse"]:focus {{ border-color: {ACCENT}; }}

    /* The title is a heading above the card, not a legend on its border: the
       margin holds it, and more of that margin sits above the text than below,
       so a title belongs to the card under it. In em, because the reserved
       space has to follow the font's line height. */
    QGroupBox {{
        border: 1px solid {t["border"]};
        border-radius: 12px;
        margin-top: 1.8em;
        padding: 8px 12px 6px 12px;
        background: {t["base"]};
        font-weight: 600;
    }}
    QGroupBox::title {{
        subcontrol-origin: margin;
        subcontrol-position: top left;
        top: 0.35em;
        /* Qt measures the title with a space appended and centres it. */
        left: -2px;
        color: {t["text"]};
    }}
    /* A list row that is a card of its own, for lists of items (not clickable,
       so no hover). A frame: a group box keeps space for its title, even for
       a missing one. */
    QFrame[card="row"] {{
        background: {t["base"]};
        border: 1px solid {t["border"]};
        border-radius: 10px;
    }}
    QFrame[card="row"] QLabel {{ background: transparent; }}
    /* The open list of the hosted models (cloud_model_combo.py). */
    QFrame[card="popup"] {{
        background: {t["alt"]};
        border: 1px solid {t["border"]};
    }}
    QFrame[card="popup"] QLabel {{ background: transparent; }}
    QFrame[card="popup"] QListView {{ background: transparent; border: none; }}

    QLineEdit, QPlainTextEdit, QTextEdit, QSpinBox, QDoubleSpinBox, QComboBox {{
        background: {t["base"]};
        border: 1px solid {t["border"]};
        border-radius: 8px;
        padding: 6px 9px;
        selection-background-color: {ACCENT_FILL};
        selection-color: {t["on_accent"]};
    }}
    QLineEdit:focus, QPlainTextEdit:focus, QTextEdit:focus,
    QSpinBox:focus, QDoubleSpinBox:focus, QComboBox:focus {{ border: 1px solid {ACCENT}; }}
    /* A disabled input should read as inactive, not just grey its text. */
    QLineEdit:disabled, QPlainTextEdit:disabled, QTextEdit:disabled,
    QSpinBox:disabled, QDoubleSpinBox:disabled, QComboBox:disabled {{
        background: {t["alt"]};
        color: {t["disabled"]};
    }}
    QComboBox QAbstractItemView {{
        background: {t["base"]};
        border: 1px solid {t["border"]};
        selection-background-color: {ACCENT_FILL};
        selection-color: {t["on_accent"]};
        outline: 0;
    }}
    /* Breathing room in the dropdown list — the dense native rows make long
       lists (languages, models) hard to scan and easy to mis-click. */
    QComboBox QAbstractItemView::item {{ padding: 5px 8px; min-height: 22px; }}

    QPushButton {{
        background: {t["base"]};
        border: 1px solid {t["border"]};
        border-radius: 8px;
        padding: 7px 16px;
        min-height: 18px;
    }}
    QPushButton:hover {{ background: {t["hover"]}; }}
    QPushButton:pressed {{ background: {t["alt"]}; }}
    QPushButton[accent="true"] {{
        background: {ACCENT_FILL}; color: {t["on_accent"]};
        border: 1px solid {ACCENT_FILL}; font-weight: 600;
    }}
    QPushButton[accent="true"]:hover {{ background: {ACCENT_HOVER}; border-color: {ACCENT_HOVER}; }}
    QPushButton[accent="true"]:pressed {{ background: {ACCENT_DOWN}; border-color: {ACCENT_DOWN}; }}
    /* Destructive actions (Clear history, Remove) are flagged in red so they
       can't be mistaken for a neutral action at a glance. */
    QPushButton[destructive="true"] {{ color: {t["danger"]}; }}
    QPushButton[destructive="true"]:hover {{
        background: {t["danger_hover"]};
        border-color: {t["danger"]};
    }}
    /* Footer link: the GitHub button that opens the project page. Quiet text
       rather than a raised button — it sits at the far end of the same row as
       Close/Apply/Save and must not read as a fourth action there. The
       transparent border reserves the focus ring's space, so focusing it never
       nudges the footer. */
    QPushButton[link="true"] {{
        background: transparent;
        border: 1px solid transparent;
        border-radius: 8px;
        padding: 4px 8px;
        min-height: 0;
        color: {t["muted"]};
    }}
    QPushButton[link="true"]:hover {{ background: {t["hover"]}; color: {t["accent_text"]}; }}
    QPushButton[link="true"]:pressed {{ background: {t["alt"]}; }}
    QPushButton[link="true"]:focus {{ border: 1px solid {ACCENT}; }}
    /* A disabled button MUST look disabled. This used to be a single
       `QPushButton:disabled {{ color: ... }}` placed ABOVE the variant rules —
       and `:disabled` and `[accent="true"]` carry the same CSS specificity, so
       the later variant rule simply won: the accent and destructive buttons
       rendered pixel-identically enabled and disabled. Settings → Updates
       disables "Download & install" while it queries GitHub, so users clicked a
       button that still looked live, got nothing, and reported having to press
       every button twice.

       Position is what fixes that — the block now sits after every variant, so
       even the bare selector outranks them. The per-variant selectors are the
       belt to that braces: `[accent="true"]:hover` and friends are *more*
       specific than a bare `:disabled`, so should any Qt version start
       reporting a hover state on a disabled widget, the accent fill would come
       straight back. Each one drops the variant's colour cue (accent fill,
       danger red) rather than only dimming the label. Border width and padding
       stay untouched so enabling/disabling never nudges the layout; gui_smoke
       asserts both. #recordBtn is the one deliberate omission — its own
       :disabled rule above outranks anything here by id. */
    QPushButton:disabled,
    QPushButton[accent="true"]:disabled,
    QPushButton[destructive="true"]:disabled,
    QPushButton[link="true"]:disabled,
    QPushButton[quick="true"]:disabled {{
        background: {t["disabled_bg"]};
        border: 1px solid {t["border"]};
        color: {t["disabled"]};
    }}
    /* Keyboard focus must stay visible. Giving a button a border above switches
       Qt to stylesheet rendering, which drops the native focus rect — without a
       :focus rule of their own, tabbing through the window highlights nothing at
       all (the inputs already carry one). Every ring keeps the border WIDTH of
       the unfocused state, so gaining focus never nudges the layout. Placed
       after the variant rules: equal specificity, so the later rule wins. */
    QPushButton:focus {{ border: 1px solid {ACCENT}; }}
    QPushButton[accent="true"]:focus {{ border: 1px solid {t["on_accent"]}; }}
    QPushButton[destructive="true"]:focus {{ border: 1px solid {t["danger"]}; }}
    /* Actions inside a list row (Copy, Play, Delete… — qtutil.quiet_button):
       plain labels at rest, because a frame around each of them, on every row,
       outweighs the text the list is there for. Delete… shows its red once it
       is pointed at or focused. The transparent border reserves the ring's
       space. After the disabled and focus rules, which would frame them. */
    QPushButton[quiet="true"] {{
        background: transparent;
        border: 1px solid transparent;
        border-radius: 6px;
        padding: 3px 8px;
    }}
    QPushButton[quiet="true"]:hover {{ background: {t["hover"]}; }}
    QPushButton[quiet="true"]:pressed {{ background: {t["alt"]}; }}
    QPushButton[quiet="true"]:focus {{ border-color: {ACCENT}; }}
    QPushButton[quiet="true"][destructive="true"] {{ color: {t["muted"]}; }}
    QPushButton[quiet="true"][destructive="true"]:hover {{
        background: {t["danger_hover"]};
        color: {t["danger"]};
    }}
    QPushButton[quiet="true"][destructive="true"]:focus {{
        border-color: {t["danger"]};
        color: {t["danger"]};
    }}
    QPushButton[quiet="true"]:disabled, QPushButton[quiet="true"][destructive="true"]:disabled {{
        background: transparent;
        border-color: transparent;
        color: {t["disabled"]};
    }}
    /* Hero buttons sit on the accent gradient, where the accent ring would
       disappear — ring them in the button's own foreground colour instead. */
    QPushButton#recordBtn:focus {{ border: 2px solid {ACCENT_DOWN}; padding: 9px 22px; }}
    QPushButton#heroCancel:focus {{ border: 1px solid #ffffff; }}

    /* Inline info tooltip triggers — circular muted icon button with a
       reserved transparent border so keyboard focus never shifts layout. The
       size is InfoButton's alone (setFixedSize): a minimum here would be added
       to padding and border and outgrow it. */
    QToolButton[role="info"], QPushButton[role="info"] {{
        background: transparent;
        border: 1px solid transparent;
        border-radius: 12px;
        padding: 0;
        color: {t["muted"]};
    }}
    QToolButton[role="info"]:hover, QPushButton[role="info"]:hover {{
        background: {t["hover"]};
        color: {t["accent_text"]};
    }}
    QToolButton[role="info"]:pressed, QPushButton[role="info"]:pressed {{
        background: {t["alt"]};
    }}
    QToolButton[role="info"]:focus, QPushButton[role="info"]:focus {{
        border: 1px solid {ACCENT};
    }}
    QToolButton[role="info"]:disabled, QPushButton[role="info"]:disabled {{
        background: transparent;
        border: 1px solid transparent;
        color: {t["disabled"]};
    }}

    QProgressBar {{
        background: {t["alt"]};
        border: 1px solid {t["border"]};
        border-radius: 4px;
        min-height: 8px;
        max-height: 8px;
        text-align: center;
        color: {t["text"]};
    }}
    QProgressBar::chunk {{
        background: {ACCENT_FILL};
        border-radius: 3px;
    }}

    QListWidget#update_list {{
        background: {t["base"]};
        border: 1px solid {t["border"]};
        border-radius: 8px;
        padding: 4px;
        outline: 0;
    }}
    QListWidget#update_list::item {{
        padding: 6px 8px;
        border-radius: 6px;
        border: 1px solid transparent;
    }}
    QListWidget#update_list::item:hover:!selected {{
        background: {t["hover"]};
    }}
    QListWidget#update_list::item:selected {{
        background: {t["accent_soft"]};
        color: {t["accent_text"]};
    }}
    QListWidget#update_list::item:focus {{
        border-color: {t["accent_text"]};
    }}

    /* The transparent border reserves the ring's space, so :focus only
       recolours it and the label never shifts. */
    QCheckBox, QRadioButton {{
        spacing: 8px;
        padding: 2px 0;
        border: 1px solid transparent;
        border-radius: 6px;
    }}
    QCheckBox:focus, QRadioButton:focus {{ border-color: {ACCENT}; }}
    /* The rule above switches check boxes to stylesheet rendering, and the
       palette's Disabled group stops applying: a greyed-out option rendered
       pixel-identically to a live one (same trap as the buttons below). The
       app disables options that another setting overrules — "restore the
       previous clipboard" under clipboard_copy = "always" — so it has to be
       visible that they no longer apply. */
    QCheckBox:disabled, QRadioButton:disabled, QLabel:disabled {{ color: {t["disabled"]}; }}

    /* Slider: slim groove, the part up to the value in the accent, a round
       handle. The handle's lighter outline carries it on the dark card, where
       the accent fill alone is only just visible. */
    QSlider {{ border: 1px solid transparent; border-radius: 6px; min-height: 22px; }}
    QSlider:focus {{ border-color: {ACCENT}; }}
    QSlider::groove:horizontal {{
        height: 4px;
        margin: 0 4px;
        border-radius: 2px;
        background: {t["control"]};
    }}
    QSlider::sub-page:horizontal {{
        margin: 0 4px;
        border-radius: 2px;
        background: {ACCENT_FILL};
    }}
    QSlider::handle:horizontal {{
        width: 14px;
        height: 14px;
        margin: -6px 0;
        border: 1px solid {t["accent_text"]};
        border-radius: 8px;
        background: {ACCENT_FILL};
    }}
    QSlider::handle:horizontal:hover {{ background: {ACCENT_HOVER}; }}
    QSlider::handle:horizontal:pressed {{ background: {ACCENT_DOWN}; }}
    QSlider::groove:horizontal:disabled {{ background: {t["border"]}; }}
    QSlider::sub-page:horizontal:disabled {{ background: {t["disabled"]}; }}
    QSlider::handle:horizontal:disabled {{
        background: {t["disabled_bg"]};
        border-color: {t["disabled"]};
    }}

    /* Menus: tray, floating icon, "Add app", context menus. No rounded corners
       (see the QToolTip note below). */
    QMenu {{
        background: {t["base"]};
        border: 1px solid {t["border"]};
        padding: 4px 0;
    }}
    QMenu::item {{ padding: 6px 28px 6px 12px; background: transparent; }}
    QMenu::item:selected {{ background: {t["accent_soft"]}; color: {t["text"]}; }}
    /* `QWidget {{ color }}` overrules the palette's Disabled group, so a dead
       entry looked live. "muted", not "disabled": the tray menu's first line is
       a disabled entry that carries the app's status and has to stay readable. */
    QMenu::item:disabled {{ background: transparent; color: {t["muted"]}; }}
    QMenu::separator {{ height: 1px; margin: 4px 0; background: {t["border"]}; }}

    QScrollArea {{ border: none; background: transparent; }}
    /* 11 px to see, but an even width: Qt centres the pages with a bar and those
       without one a pixel apart otherwise (qtutil.fit_page, cap_page). */
    QScrollBar:vertical {{ background: transparent; width: 12px; margin: 0 0 0 1px; }}
    QScrollBar::handle:vertical {{ background: {t["scroll"]}; border-radius: 5px; min-height: 28px; }}
    /* The History rows reach the edge of their list: the bar keeps off them. */
    QScrollArea#historyList QScrollBar:vertical {{ width: 13px; margin-left: 2px; }}
    QScrollBar::handle:vertical:hover {{ background: {t["muted"]}; }}
    /* qtutil.fit_page: a bar with nothing to scroll only keeps its place. */
    QScrollBar::handle:vertical:disabled {{ background: transparent; }}
    QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {{ height: 0; }}
    QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical {{ background: transparent; }}
    /* Match the horizontal bars (Help browser, changelog) to the vertical ones
       instead of leaving them native. */
    QScrollBar:horizontal {{ background: transparent; height: 11px; margin: 0; }}
    QScrollBar::handle:horizontal {{ background: {t["scroll"]}; border-radius: 5px; min-width: 28px; }}
    QScrollBar::handle:horizontal:hover {{ background: {t["muted"]}; }}
    QScrollBar::add-line:horizontal, QScrollBar::sub-line:horizontal {{ width: 0; }}
    QScrollBar::add-page:horizontal, QScrollBar::sub-page:horizontal {{ background: transparent; }}

    /* Tooltips carry most of the in-app documentation — style them to match
       the theme instead of the OS default. (No border-radius: QToolTip windows
       aren't translucent, rounded corners would show opaque black.) */
    QToolTip {{
        background: {t["base"]};
        color: {t["text"]};
        border: 1px solid {t["border"]};
        padding: 5px 7px;
    }}
    """ + _arrow_qss(t, arrows) + _indicator_qss(t, arrows)


def _apply_font(app: QApplication) -> None:
    """A consistent UI font at a comfortable size (the platform default is often
    a touch small); falls back through common families per OS."""
    font = app.font()
    try:
        font.setFamilies(["Segoe UI", "Inter", "SF Pro Text", "Noto Sans", "Cantarell", "sans-serif"])
    except Exception:
        log.debug("QFont.setFamilies unavailable", exc_info=True)
    font.setPointSizeF(10.0)
    app.setFont(font)


def apply_theme(app: QApplication) -> None:
    """Apply the Fusion style, a consistent font, an OS-matching palette and the QSS."""
    try:
        app.setStyle("Fusion")
    except Exception:
        log.debug("could not set Fusion style", exc_info=True)
    _apply_font(app)
    _refresh(app)
    # React to a live OS light/dark switch (Qt 6.5+); harmless if unsupported.
    try:
        app.styleHints().colorSchemeChanged.connect(lambda _scheme: _refresh(app))
    except Exception:
        log.debug("colorSchemeChanged signal unavailable", exc_info=True)


def _refresh(app: QApplication) -> None:
    t = tokens()  # not a local dict lookup: keep the single source in tokens()
    app.setPalette(_palette(t))
    app.setStyleSheet(_qss(t))
