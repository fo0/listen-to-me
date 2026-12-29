"""The looks the floating icon can be drawn in (`overlay.style`)."""

from __future__ import annotations

import logging

log = logging.getLogger(__name__)

DEFAULT_ICON_STYLE = "standard"
# (config value, name in Settings): the one list that Settings, the overlay and
# the drawing read, so that no style can be offered that nothing draws.
ICON_STYLES = [
    (DEFAULT_ICON_STYLE, "Standard"),
    ("classic", "Classic"),
    ("modern", "Modern"),
    ("fancy", "Fancy"),
]


def icon_style(value) -> str:
    """`overlay.style` as a style that can be drawn: anything unknown is the
    standard one. config.json is edited by hand too, and a typo there must
    cost the style, never the icon (compare `overlay.icon_size`)."""
    if isinstance(value, str) and value in dict(ICON_STYLES):
        return value
    log.warning("unknown overlay.style %.60r, drawing the standard icon", value)
    return DEFAULT_ICON_STYLE
