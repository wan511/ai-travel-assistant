"""Safe, OpenAI-compatible streaming model client.

This module deliberately never logs request bodies, response bodies, or
credentials.  Errors exposed to the API are pre-defined messages only.
"""

from __future__ import annotations

import asyncio
import json
import random
from collections.abc import AsyncIterator, Sequence
from typing import Any, Protocol
from urllib.parse import urlparse

import httpx

from .config import Settings
from .resilience import CircuitBreaker, CircuitOpenError


class ModelClientError(Exception):
    """An error with a message that is safe to return to a browser."""

    def __init__(self, code: str, message: str) -> None:
        self.code = code
        self.message = message
        super().__init__(message)


class ChatModelClient(Protocol):
    async def stream_chat(self, messages: Sequence[dict[str, str]]) -> AsyncIterator[str]: ...


def _chat_completions_url(base_url: str) -> str:
    """Accept either an API base URL or a complete chat-completions URL."""
    value = base_url.rstrip("/")
    parsed = urlparse(value)
    if parsed.scheme not in {"http", "https"} or not parsed.netloc:
        raise ModelClientError(
            "MODEL_NOT_CONFIGURED",
            "模型服务地址配置无效，请联系管理员检查服务端配置。",
        )
    if value.endswith("/chat/completions"):
        return value
    return f"{value}/chat/completions"


def _error_for_status(status_code: int) -> ModelClientError:
    if status_code in {401, 403}:
        return ModelClientError("MODEL_AUTH_FAILED", "模型服务认证失败，请联系管理员检查服务端配置。")
    if status_code == 429:
        return ModelClientError("MODEL_RATE_LIMITED", "模型服务繁忙，请稍后重试。")
    if status_code >= 500:
        return ModelClientError("MODEL_UNAVAILABLE", "暂时无法连接模型服务，请稍后重试。")
    return ModelClientError("MODEL_REQUEST_FAILED", "模型服务请求失败，请稍后重试。")


def _delta_from_event(value: object) -> str:
    """Read the content shapes used by common OpenAI-compatible providers."""
    if not isinstance(value, dict):
        return ""
    choices = value.get("choices")
    if not isinstance(choices, list) or not choices or not isinstance(choices[0], dict):
        return ""
    choice = choices[0]
    content: object = choice.get("text")
    if content is None:
        delta = choice.get("delta") or choice.get("message")
        content = delta.get("content") if isinstance(delta, dict) else ""
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        # Some compatible APIs use content parts. Only text parts are relayed.
        return "".join(
            part.get("text", "")
            for part in content
            if isinstance(part, dict) and isinstance(part.get("text"), str)
        )
    return ""


class OpenAICompatibleClient:
    def __init__(self, settings: Settings) -> None:
        self._api_key = settings.llm_api_key.get_secret_value()
        self._url = _chat_completions_url(settings.llm_base_url)
        self._model = settings.llm_model
        self._timeout_seconds = settings.llm_timeout_seconds
        self._max_connections = settings.llm_max_connections
        self._max_retries = settings.llm_max_retries
        self._retry_base_seconds = settings.llm_retry_base_seconds
        self._circuit_breaker = CircuitBreaker(
            failure_threshold=settings.llm_circuit_failure_threshold,
            reset_seconds=settings.llm_circuit_reset_seconds,
        )
        self._client: httpx.AsyncClient | None = None

    def _client_for_request(self) -> httpx.AsyncClient:
        if self._client is None or self._client.is_closed:
            self._client = httpx.AsyncClient(
                timeout=httpx.Timeout(self._timeout_seconds),
                limits=httpx.Limits(
                    max_connections=self._max_connections,
                    max_keepalive_connections=min(10, self._max_connections),
                ),
            )
        return self._client

    async def aclose(self) -> None:
        if self._client is not None and not self._client.is_closed:
            await self._client.aclose()

    async def stream_chat(self, messages: Sequence[dict[str, str]]) -> AsyncIterator[str]:
        payload = {"model": self._model, "messages": list(messages), "stream": True}
        try:
            self._circuit_breaker.allow_request()
        except CircuitOpenError as exc:
            raise ModelClientError("MODEL_CIRCUIT_OPEN", "模型服务正在短暂恢复，请稍后重试。") from exc
        for attempt in range(self._max_retries + 1):
            emitted_content = False
            try:
                async for delta in self._stream_once(payload):
                    emitted_content = True
                    yield delta
            except ModelClientError as exc:
                retryable = exc.code in {"MODEL_TIMEOUT", "MODEL_UNAVAILABLE", "MODEL_RATE_LIMITED"}
                # Once data reaches the browser, replaying could duplicate a
                # partial answer; only retry before the first emitted token.
                if emitted_content or not retryable or attempt >= self._max_retries:
                    if retryable:
                        self._circuit_breaker.record_failure()
                    raise
                delay = self._retry_base_seconds * (2**attempt) * random.uniform(0.5, 1.5)
                await asyncio.sleep(delay)
            else:
                self._circuit_breaker.record_success()
                return

    async def _stream_once(self, payload: dict[str, Any]) -> AsyncIterator[str]:
        try:
            # httpx limits individual network operations; asyncio.timeout
            # additionally enforces the configured deadline for the whole
            # request, including a long-lived stream.
            async with asyncio.timeout(self._timeout_seconds):
                async with self._client_for_request().stream(
                    "POST",
                    self._url,
                    headers={"Authorization": f"Bearer {self._api_key}"},
                    json=payload,
                ) as response:
                    if response.is_error:
                        raise _error_for_status(response.status_code)
                    async for event_data in self._events(response):
                        if event_data == "[DONE]":
                            return
                        try:
                            parsed = json.loads(event_data)
                        except json.JSONDecodeError:
                            continue
                        delta = _delta_from_event(parsed)
                        if delta:
                            yield delta
        except ModelClientError:
            raise
        except (TimeoutError, httpx.TimeoutException) as exc:
            raise ModelClientError("MODEL_TIMEOUT", "模型服务响应超时，请稍后重试。") from exc
        except httpx.HTTPError as exc:
            raise ModelClientError("MODEL_UNAVAILABLE", "暂时无法连接模型服务，请稍后重试。") from exc

    @staticmethod
    async def _events(response: httpx.Response) -> AsyncIterator[str]:
        data_lines: list[str] = []
        async for line in response.aiter_lines():
            if not line:
                if data_lines:
                    yield "\n".join(data_lines)
                    data_lines = []
                continue
            if line.startswith("data:"):
                data_lines.append(line[5:].lstrip())
        if data_lines:
            yield "\n".join(data_lines)


def create_model_client(settings: Settings) -> ChatModelClient:
    # The Settings type constrains the selectable client. Keeping construction in
    # one place makes future provider adapters explicit rather than implicit.
    if settings.llm_client in {"openai_compatible", "kimi"}:
        return OpenAICompatibleClient(settings)
    raise ModelClientError("MODEL_NOT_CONFIGURED", "模型客户端配置无效，请联系管理员检查服务端配置。")
