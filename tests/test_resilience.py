import asyncio
import unittest

from backend.app.resilience import CircuitBreaker, CircuitOpenError, retry_async


class ResilienceTests(unittest.IsolatedAsyncioTestCase):
    async def test_retry_uses_capped_backoff_then_returns_value(self):
        calls = 0
        delays: list[float] = []

        async def operation() -> str:
            nonlocal calls
            calls += 1
            if calls < 3:
                raise ConnectionError("temporary")
            return "ok"

        async def sleep(delay: float) -> None:
            delays.append(delay)

        value = await retry_async(
            operation, is_retryable=lambda exc: isinstance(exc, ConnectionError), max_retries=2,
            base_delay_seconds=0.1, sleep=sleep, jitter=lambda _low, high: high,
        )
        self.assertEqual(value, "ok")
        self.assertEqual(calls, 3)
        self.assertAlmostEqual(delays[0], 0.15)
        self.assertAlmostEqual(delays[1], 0.3)

    async def test_non_retryable_error_is_not_replayed(self):
        calls = 0

        async def operation() -> None:
            nonlocal calls
            calls += 1
            raise ValueError("bad input")

        with self.assertRaises(ValueError):
            await retry_async(operation, is_retryable=lambda _exc: False, max_retries=2, base_delay_seconds=0.1)
        self.assertEqual(calls, 1)

    def test_circuit_fails_fast_after_threshold(self):
        breaker = CircuitBreaker(failure_threshold=2, reset_seconds=30)
        breaker.record_failure()
        breaker.allow_request()
        breaker.record_failure()
        with self.assertRaises(CircuitOpenError):
            breaker.allow_request()


if __name__ == "__main__":
    unittest.main()
