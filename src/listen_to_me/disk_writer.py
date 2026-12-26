"""Writes that nobody has to wait for, one after the other on a thread of
their own (#558).

A write to a busy drive can take seconds, a flushed one most of all, and a
dictation makes three: its recording, its transcript, its final state. In the
order they were handed in, so a take's state never overtakes its recording.
stdlib only, Qt-free.
"""

from __future__ import annotations

import logging
import threading
from collections import deque
from collections.abc import Callable

log = logging.getLogger(__name__)


class Write:
    """One write handed in: `result` is what it returned, None before it is
    through and when it raised (logged)."""

    def __init__(self, job: Callable[[], object]):
        self._job = job
        self._done = threading.Event()
        self.result: object = None

    def wait(self, timeout: float) -> bool:
        """Whether it is through, after `timeout` seconds at the latest."""
        return self._done.wait(timeout)

    def run(self) -> None:
        try:
            self.result = self._job()
        except Exception:
            log.exception("a write in the background failed")
        finally:
            self._done.set()


class Writer:
    """The queue and its thread, which only lives while there is something to
    write."""

    def __init__(self):
        self._changed = threading.Condition()
        self._queue: deque[Write] = deque()
        self._running = False

    def submit(self, job: Callable[[], object]) -> Write:
        write = Write(job)
        with self._changed:
            self._queue.append(write)
            if not self._running:
                threading.Thread(target=self._run, name="disk-writer", daemon=True).start()
                self._running = True
        return write

    def idle(self, timeout: float) -> bool:
        """Whether everything handed in is written, after `timeout` seconds at
        the latest."""
        with self._changed:
            return self._changed.wait_for(lambda: not self._running, timeout)

    def _run(self) -> None:
        while True:
            with self._changed:
                if not self._queue:
                    self._running = False
                    self._changed.notify_all()
                    return
                write = self._queue.popleft()
            write.run()
