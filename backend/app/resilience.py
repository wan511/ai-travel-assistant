"""Small, dependency-free retry and circuit-breaker primitives for providers."""

from __future__ import annotations

import asyncio
import random
from collections.abc import Awaitable, Callable
from time import monotonic
from typing import TypeVar


T = TypeVar("T")


class CircuitOpenError(Exception):
    """Raised before making a request while a provider is cooling down."""


class CircuitBreaker:
    """A local fail-fast breaker; use a distributed breaker after multi-node deployment."""

    def __init__(self, *, failure_threshold: int, reset_seconds: float) -> None:
        self._failure_threshold = failure_threshold
        self._reset_seconds = reset_seconds
        self._failures = 0
        self._open_until = 0.0

    def allow_request(self) -> None:
        if monotonic() < self._open_until:
            raise CircuitOpenError()

    def record_success(self) -> None:
        self._failures = 0
        self._open_until = 0.0

    def record_failure(self) -> None:
        self._failures += 1
        if self._failures >= self._failure_threshold:
            self._open_until = monotonic() + self._reset_seconds
            self._failures = 0


async def retry_async(
    operation: Callable[[], Awaitable[T]],
    *,
    is_retryable: Callable[[Exception], bool],
    max_retries: int,
    base_delay_seconds: float,
    max_delay_seconds: float = 2.0,
    sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
    jitter: Callable[[float, float], float] = random.uniform,
) -> T:
    """Retry transient failures using capped exponential backoff and jitter."""
    for attempt in range(max_retries + 1):
        try:
            return await operation()
        except Exception as exc:
            if attempt >= max_retries or not is_retryable(exc):
                raise
            upper = min(max_delay_seconds, base_delay_seconds * (2**attempt))
            await sleep(jitter(upper * 0.5, upper * 1.5))
    raise RuntimeError("unreachable")
