import unittest

from backend.app.config import Settings
from backend.app.llm import ModelClientError, OpenAICompatibleClient


class ScriptedModelClient(OpenAICompatibleClient):
    def __init__(self, settings: Settings, outcomes: list[object]) -> None:
        super().__init__(settings)
        self.outcomes = outcomes
        self.calls = 0

    async def _stream_once(self, _payload):
        outcome = self.outcomes[self.calls]
        self.calls += 1
        if isinstance(outcome, Exception):
            raise outcome
        for value in outcome:
            if isinstance(value, Exception):
                raise value
            yield value


def settings(**overrides) -> Settings:
    return Settings(
        llm_api_key="test-key", llm_base_url="https://model.example/v1", llm_model="test-model",
        llm_retry_base_seconds=0.01, **overrides,
    )


class ModelResilienceTests(unittest.IsolatedAsyncioTestCase):
    async def test_transient_failure_before_content_is_retried(self):
        client = ScriptedModelClient(settings(llm_max_retries=1), [
            ModelClientError("MODEL_UNAVAILABLE", "temporary"), ["ok"],
        ])
        received = [value async for value in client.stream_chat([{"role": "user", "content": "hi"}])]
        self.assertEqual(received, ["ok"])
        self.assertEqual(client.calls, 2)

    async def test_partial_stream_is_not_replayed_after_failure(self):
        client = ScriptedModelClient(settings(llm_max_retries=1), [
            ["partial", ModelClientError("MODEL_UNAVAILABLE", "temporary")], ["would repeat"],
        ])
        received: list[str] = []
        with self.assertRaises(ModelClientError):
            async for value in client.stream_chat([{"role": "user", "content": "hi"}]):
                received.append(value)
        self.assertEqual(received, ["partial"])
        self.assertEqual(client.calls, 1)

    async def test_repeated_failure_opens_the_circuit(self):
        client = ScriptedModelClient(settings(llm_max_retries=0, llm_circuit_failure_threshold=1), [
            ModelClientError("MODEL_TIMEOUT", "temporary"),
        ])
        with self.assertRaises(ModelClientError):
            async for _ in client.stream_chat([{"role": "user", "content": "hi"}]):
                pass
        with self.assertRaisesRegex(ModelClientError, "恢复"):
            async for _ in client.stream_chat([{"role": "user", "content": "hi"}]):
                pass


if __name__ == "__main__":
    unittest.main()
