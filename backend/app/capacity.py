"""In-process concurrency guards for expensive streaming work.

Each Uvicorn worker owns one event loop, so the synchronous counter update is
atomic within the worker. A future multi-worker deployment can replace this
narrow abstraction with a Redis-backed semaphore.
"""

from __future__ import annotations


class CapacityGate:
    def __init__(self, maximum: int) -> None:
        self._maximum = maximum
        self._active = 0

    @property
    def active(self) -> int:
        return self._active

    def try_acquire(self) -> bool:
        if self._active >= self._maximum:
            return False
        self._active += 1
        return True

    def release(self) -> None:
        if self._active <= 0:
            raise RuntimeError("capacity gate released without an active reservation")
        self._active -= 1
