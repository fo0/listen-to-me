"""How long the steps of something the user waits for took, for one log line.

"It got slower" cannot be told apart from the log's own timestamps where
nothing is logged before the wait begins: a hotkey press, a click on Save.
stdlib only, Qt-free.
"""

from __future__ import annotations

import time


class Laps:
    """A stopwatch read step by step: :meth:`lap` books the time since the
    last reading under a name, the same name twice adds up. As text it is
    ``340 ms (opening the device 240 ms, device check 100 ms)``.

    `since` (``time.monotonic()``) starts it in the past, for a wait that began
    on another thread."""

    def __init__(self, since: float | None = None):
        self._mark = time.monotonic() if since is None else since
        self._steps: dict[str, float] = {}

    def lap(self, step: str) -> None:
        now = time.monotonic()
        self._steps[step] = self._steps.get(step, 0.0) + now - self._mark
        self._mark = now

    def skip(self) -> None:
        """Book the time since the last reading nowhere: a question was open,
        and the user took it, not the app."""
        self._mark = time.monotonic()

    @property
    def seconds(self) -> float:
        """All steps together."""
        return sum(self._steps.values())

    def __str__(self) -> str:
        steps = ", ".join(f"{step} {took * 1000:.0f} ms" for step, took in self._steps.items())
        return f"{self.seconds * 1000:.0f} ms ({steps})"
