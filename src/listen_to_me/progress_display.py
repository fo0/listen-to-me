"""Which of two running downloads the one progress display shows.

An update started in Settings and a model that a take loads can run at the same
time, and both report several times a second. Shown as they come in, the
percentage jumps between the two and the words of a wide icon flash with it. So
the display stays with the download it shows until that one is over.
"""

from __future__ import annotations

import time

# A download that reports nothing for this long gives the display to one that
# does: an update whose connection hangs sends no byte count. Several times the
# distance between two reports of `progress.DownloadWatcher`.
_SILENT_S = 3.0


class DownloadOnDisplay:
    """Main thread only, like the display."""

    def __init__(self) -> None:
        self._label: str | None = None
        self._reported = 0.0

    def takes(self, label: str | None) -> bool:
        """Whether the display shows this report of `App.progress`, whose
        `label` names the download. None, the end of one, does not say of which:
        it always counts, and the one still running is back with its next
        report."""
        now = time.monotonic()
        if (
            label is not None
            and self._label not in (None, label)
            and now - self._reported < _SILENT_S
        ):
            return False
        self._label, self._reported = label, now
        return True
