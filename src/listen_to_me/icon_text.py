"""What `overlay.icon_transcript` and `overlay.icon_text_speed` say: whether a
wide icon shows what was said itself, and how fast the text runs there. No Qt."""

from __future__ import annotations

from .config import DEFAULTS, _coerce, clamp_setting

SLOWEST, FASTEST = 50, 300  # percent of the usual speed


def icon_text(ocfg) -> tuple[bool, int]:
    """(whether the icon shows the text, its speed in percent) from the `overlay`
    section, for the icon and for Settings. What a hand-edit made unusable costs
    that one value."""
    usual = DEFAULTS["overlay"]
    tells, speed = (
        _coerce(key, usual[key], ocfg.get(key, usual[key]))
        for key in ("icon_transcript", "icon_text_speed")
    )
    return tells, clamp_setting("overlay.icon_text_speed", speed, SLOWEST, FASTEST)
