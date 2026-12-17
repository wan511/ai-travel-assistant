"""Small, dependency-free request protection for a single API process.

The application is intentionally deployable as a local Windows program, so a
Redis dependency would be premature. This limiter provides a safe baseline
for one process and has a narrow interface that can later be backed by Redis
without changing HTTP handlers.
"""

from __future__ import annotations

from collections import deque
from dataclasses import dataclass
from math import ceil
from time import monotonic


@dataclass(frozen=True)
class RateLimitDecision:
    allowed: bool
    remaining: int
    retry_after_seconds: int = 0


class SlidingWindowRateLimiter:
    """A bounded in-memory sliding-window limiter keyed by client and route."""

    def __init__(self, *, window_seconds: int, max_buckets: int = 10_000) -> None:
        self._window_seconds = window_seconds
        self._max_buckets = max_buckets
        self._buckets: dict[str, deque[float]] = {}

    def check(self, key: str, *, limit: int) -> RateLimitDecision:
        now = monotonic()
        cutoff = now - self._window_seconds
        bucket = self._buckets.get(key)
        if bucket is None:
            self._discard_oldest_bucket_if_needed()
            bucket = deque()
            self._buckets[key] = bucket

        while bucket and bucket[0] <= cutoff:
            bucket.popleft()

        if len(bucket) >= limit:
            retry_after = max(1, ceil(self._window_seconds - (now - bucket[0])))
            return RateLimitDecision(False, remaining=0, retry_after_seconds=retry_after)

        bucket.append(now)
        return RateLimitDecision(True, remaining=max(0, limit - len(bucket)))

    def _discard_oldest_bucket_if_needed(self) -> None:
        if len(self._buckets) < self._max_buckets:
            return
        oldest_key = next(iter(self._buckets), None)
        if oldest_key is not None:
            self._buckets.pop(oldest_key, None)
