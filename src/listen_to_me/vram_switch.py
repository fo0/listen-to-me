"""When a full graphics card hands over to the fallback engine, and when it
gives back (#524) — the pure decision of `engine_fallback`, one VRAM reading at
a time, with the hysteresis that keeps it from flipping back and forth."""

from __future__ import annotations

# Percentage points the usage must stay below the threshold before the app
# returns to the primary engine, and for how many readings in a row. One
# reading above the threshold is enough to leave: a full card fails a model
# load, a late return only costs speed.
RETURN_MARGIN = 5.0
RETURN_READINGS = 3
# Readings after which a learned `Switch.released` that alone blocks the way
# back is halved (ten minutes at the default interval).
FORGET_READINGS = 120


class Switch:
    """Decides which engine should run, one VRAM reading at a time.

    The threshold applies to the card's total usage, the app's own model
    included — that is the number that says whether the card runs full.

    The way back needs the app's own share, though. Unloading the primary
    model lowers the usage; returning as soon as the usage is below the
    threshold would load it again, cross the threshold again and flip forever.
    So `released` records how many percentage points the unload freed, and the
    app only returns once `usage + released` — the usage with the primary
    model back on the card — stays `RETURN_MARGIN` below the threshold for
    `RETURN_READINGS` readings.

    `released` is measured, so it can be wrong: another program that frees
    memory in the same moment is counted as the app's own share. A value that
    alone holds the way back shut — the card itself is free enough — is
    therefore halved every `FORGET_READINGS` readings, so a wrong one costs
    time on the fallback engine, never the main engine for good.
    """

    def __init__(self):
        self.released = 0.0
        self._peak: float | None = None
        self._calm = 0
        self._held = 0

    def switched(self, percent: float | None, primary_loaded: bool) -> None:
        """The fallback engine just became the active one, at the usage
        `percent`. Only a loaded primary model can release anything; a switch
        made before it was ever loaded keeps what was learned last."""
        self._peak = percent if primary_loaded else None
        self._calm = self._held = 0

    def update(self, percent: float, limit: float, active: bool, primary_loaded: bool) -> bool:
        """Take the reading `percent` against the threshold `limit`; returns
        whether the fallback engine should be the active one. `active` is
        whether it is right now, `primary_loaded` whether the primary model is
        still on the card."""
        if not active:
            # Nothing is remembered here: a switch that is due but waits for a
            # running take is simply not due any more once the usage drops.
            self._calm = 0
            return percent >= limit
        if self._peak is not None:
            if primary_loaded:
                # Still unloading (a take is finishing on it): the usage says
                # nothing about the way back yet.
                return True
            self.released = max(0.0, self._peak - percent)
            self._peak = None
        free = limit - RETURN_MARGIN
        if percent + self.released <= free:
            self._calm += 1
            self._held = 0
        else:
            self._calm = 0
            self._held = self._held + 1 if percent <= free else 0
            if self._held >= FORGET_READINGS:
                self.released /= 2
                self._held = 0
        return self._calm < RETURN_READINGS
