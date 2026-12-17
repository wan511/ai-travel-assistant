"""Small, private MiniMax adapter for user-triggered travel media.

The adapter intentionally accepts only bounded, already-visible itinerary
content.  It neither stores media nor returns provider diagnostics, so a
generated cover/audio clip cannot leak credentials or become a durable copy of
the user's trip.
"""

from __future__ import annotations

import base64
import binascii
import re
from typing import Any

import httpx

from .config import Settings
from .resilience import CircuitBreaker, CircuitOpenError, retry_async


class MiniMaxServiceError(Exception):
    """A browser-safe MiniMax provider failure."""

    def __init__(self, code: str, message: str) -> None:
        self.code = code
        self.message = message
        super().__init__(message)


class MiniMaxService:
    """Text-to-speech and image-generation calls over one bounded client."""

    _MAX_AUDIO_BYTES = 8 * 1024 * 1024
    _MAX_IMAGE_BYTES = 10 * 1024 * 1024

    def __init__(self, settings: Settings, *, transport: httpx.AsyncBaseTransport | None = None) -> None:
        self._api_key = settings.minimax_api_key.get_secret_value()
        self._base_url = settings.minimax_api_base_url.rstrip("/")
        self._timeout_seconds = settings.minimax_timeout_seconds
        self._max_connections = settings.minimax_max_connections
        self._max_retries = settings.minimax_max_retries
        self._retry_base_seconds = settings.minimax_retry_base_seconds
        self._tts_model = settings.minimax_tts_model
        self._tts_voice_id = settings.minimax_tts_voice_id
        self._image_model = settings.minimax_image_model
        self._transport = transport
        self._client: httpx.AsyncClient | None = None
        self._circuit_breaker = CircuitBreaker(
            failure_threshold=settings.minimax_circuit_failure_threshold,
            reset_seconds=settings.minimax_circuit_reset_seconds,
        )

    async def aclose(self) -> None:
        if self._client is not None and not self._client.is_closed:
            await self._client.aclose()

    def _client_for_request(self) -> httpx.AsyncClient:
        if self._client is None or self._client.is_closed:
            self._client = httpx.AsyncClient(
                base_url=self._base_url,
                timeout=httpx.Timeout(self._timeout_seconds),
                transport=self._transport,
                limits=httpx.Limits(
                    max_connections=self._max_connections,
                    max_keepalive_connections=min(4, self._max_connections),
                ),
            )
        return self._client

    async def synthesize(self, text: str) -> bytes:
        if not self._api_key:
            raise MiniMaxServiceError("MINIMAX_NOT_CONFIGURED", "云端语音服务尚未完成配置。")
        payload = {
            "model": self._tts_model,
            "text": text,
            "stream": False,
            "language_boost": "Chinese",
            "output_format": "hex",
            "voice_setting": {
                "voice_id": self._tts_voice_id,
                "speed": 1,
                "vol": 1,
                "pitch": 0,
            },
            "audio_setting": {"sample_rate": 32000, "bitrate": 128000, "format": "mp3", "channel": 1},
        }
        data = await self._post_json("/v1/t2a_v2", payload)
        audio = data.get("data", {}).get("audio") if isinstance(data.get("data"), dict) else None
        if not isinstance(audio, str) or not audio:
            raise MiniMaxServiceError("MINIMAX_REQUEST_FAILED", "云端语音未返回可播放内容，请稍后重试。")
        try:
            result = bytes.fromhex(audio.removeprefix("0x"))
        except (ValueError, binascii.Error) as exc:
            raise MiniMaxServiceError("MINIMAX_REQUEST_FAILED", "云端语音未返回可播放内容，请稍后重试。") from exc
        if not result or len(result) > self._MAX_AUDIO_BYTES:
            raise MiniMaxServiceError("MINIMAX_REQUEST_FAILED", "云端语音内容异常，请缩短播报后重试。")
        return result

    async def generate_trip_cover(self, *, city: str, theme: str, places: list[str]) -> bytes:
        if not self._api_key:
            raise MiniMaxServiceError("MINIMAX_NOT_CONFIGURED", "景点视觉服务尚未完成配置。")
        safe_city = self._safe_prompt_part(city, 40)
        safe_theme = self._safe_prompt_part(theme, 100)
        safe_places = [self._safe_prompt_part(item, 100) for item in places[:4]]
        prompt = (
            f"A premium editorial travel cover for {safe_city}, themed {safe_theme}, featuring "
            f"{', '.join(safe_places)}. Atmospheric local architecture and streetscape, refined natural "
            "light, travel magazine art direction, no people, no text, no logo, no watermark."
        )
        data = await self._post_json("/v1/image_generation", {
            "model": self._image_model,
            "prompt": prompt,
            "aspect_ratio": "16:9",
            "response_format": "base64",
            "n": 1,
            "prompt_optimizer": True,
        })
        image_base64 = data.get("data", {}).get("image_base64") if isinstance(data.get("data"), dict) else None
        first = image_base64[0] if isinstance(image_base64, list) and image_base64 else None
        if not isinstance(first, str) or not first:
            raise MiniMaxServiceError("MINIMAX_REQUEST_FAILED", "景点视觉未返回图片，请稍后重试。")
        try:
            result = base64.b64decode(first, validate=True)
        except ValueError as exc:
            raise MiniMaxServiceError("MINIMAX_REQUEST_FAILED", "景点视觉未返回图片，请稍后重试。") from exc
        if not result or len(result) > self._MAX_IMAGE_BYTES:
            raise MiniMaxServiceError("MINIMAX_REQUEST_FAILED", "景点视觉内容异常，请稍后重试。")
        return result

    @staticmethod
    def _safe_prompt_part(value: str, limit: int) -> str:
        # Keep fields recognisable while excluding control characters and prompt
        # delimiters. The product creates the surrounding prompt itself.
        cleaned = re.sub(r"[\x00-\x1f\[\]{}<>]", " ", value)
        return re.sub(r"\s+", " ", cleaned).strip(" ,.;:：；")[:limit] or "travel destination"

    async def _post_json(self, path: str, payload: dict[str, Any]) -> dict[str, Any]:
        if not self._api_key:
            raise MiniMaxServiceError("MINIMAX_NOT_CONFIGURED", "多模态服务尚未完成配置。")
        try:
            self._circuit_breaker.allow_request()
        except CircuitOpenError as exc:
            raise MiniMaxServiceError("MINIMAX_CIRCUIT_OPEN", "多模态服务正在短暂恢复，请稍后重试。") from exc

        async def fetch() -> dict[str, Any]:
            try:
                response = await self._client_for_request().post(
                    path,
                    headers={"Authorization": f"Bearer {self._api_key}", "Content-Type": "application/json"},
                    json=payload,
                )
                if response.status_code in {401, 403}:
                    raise MiniMaxServiceError("MINIMAX_AUTH_FAILED", "多模态服务认证失败，请联系管理员检查服务端配置。")
                if response.status_code == 429:
                    raise MiniMaxServiceError("MINIMAX_RATE_LIMITED", "多模态服务当前繁忙，请稍后重试。")
                if response.status_code >= 500:
                    raise MiniMaxServiceError("MINIMAX_UNAVAILABLE", "暂时无法连接多模态服务，请稍后重试。")
                response.raise_for_status()
                data = response.json()
            except httpx.TimeoutException as exc:
                raise MiniMaxServiceError("MINIMAX_TIMEOUT", "多模态服务响应超时，请稍后重试。") from exc
            except (httpx.HTTPError, ValueError) as exc:
                raise MiniMaxServiceError("MINIMAX_UNAVAILABLE", "暂时无法连接多模态服务，请稍后重试。") from exc
            if not isinstance(data, dict):
                raise MiniMaxServiceError("MINIMAX_REQUEST_FAILED", "多模态服务请求失败，请稍后重试。")
            base_resp = data.get("base_resp")
            if isinstance(base_resp, dict) and str(base_resp.get("status_code", "0")) not in {"0", ""}:
                raise MiniMaxServiceError("MINIMAX_REQUEST_FAILED", "多模态服务请求失败，请稍后重试。")
            return data

        try:
            data = await retry_async(
                fetch,
                max_retries=self._max_retries,
                base_delay_seconds=self._retry_base_seconds,
                is_retryable=lambda exc: isinstance(exc, MiniMaxServiceError) and exc.code in {
                    "MINIMAX_TIMEOUT", "MINIMAX_UNAVAILABLE", "MINIMAX_RATE_LIMITED",
                },
            )
        except MiniMaxServiceError:
            self._circuit_breaker.record_failure()
            raise
        self._circuit_breaker.record_success()
        return data
