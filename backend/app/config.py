from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import Field, SecretStr, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

PROJECT_ROOT = Path(__file__).resolve().parents[2]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=PROJECT_ROOT / ".env", env_file_encoding="utf-8", extra="ignore"
    )
    app_name: str = "AI城市旅游助手"
    app_env: Literal["development", "local", "test", "production"] = "development"
    # Kimi exposes an OpenAI-compatible streaming endpoint. Keeping the
    # explicit value makes the selected provider clear without changing the
    # common request implementation.
    llm_client: Literal["openai_compatible", "kimi"] = "openai_compatible"
    llm_api_key: SecretStr = SecretStr("")
    llm_base_url: str = ""
    llm_model: str = "qwen-plus"
    # A travel plan performs several tool calls after the model interpretation.
    # Give compatible hosted models enough time to begin their SSE response.
    llm_timeout_seconds: int = Field(default=90, ge=1, le=120)
    llm_max_connections: int = Field(default=10, ge=1, le=100)
    llm_max_retries: int = Field(default=1, ge=0, le=3)
    llm_retry_base_seconds: float = Field(default=0.25, ge=0.01, le=5)
    llm_circuit_failure_threshold: int = Field(default=3, ge=1, le=20)
    llm_circuit_reset_seconds: float = Field(default=20, ge=1, le=300)
    # MiniMax is optional.  Keeping this provider separate from the chat model
    # lets the product add voice and visual output without changing the
    # planning graph or exposing a second credential to the browser.
    minimax_api_key: SecretStr = SecretStr("")
    minimax_api_base_url: str = "https://api.minimax.io"
    minimax_timeout_seconds: int = Field(default=45, ge=1, le=120)
    minimax_max_connections: int = Field(default=4, ge=1, le=20)
    minimax_max_retries: int = Field(default=1, ge=0, le=3)
    minimax_retry_base_seconds: float = Field(default=0.25, ge=0.01, le=5)
    minimax_circuit_failure_threshold: int = Field(default=3, ge=1, le=20)
    minimax_circuit_reset_seconds: float = Field(default=20, ge=1, le=300)
    minimax_tts_model: str = "speech-2.8-turbo"
    minimax_tts_voice_id: str = "Chinese (Mandarin)_Warm_Girl"
    minimax_image_model: str = "image-01"
    amap_web_service_key: SecretStr = SecretStr("")
    amap_js_key: str = ""
    amap_security_code: SecretStr = SecretStr("")
    amap_timeout_seconds: int = Field(default=10, ge=1, le=30)
    amap_max_retries: int = Field(default=2, ge=0, le=5)
    amap_retry_base_seconds: float = Field(default=0.15, ge=0.01, le=5)
    amap_circuit_failure_threshold: int = Field(default=3, ge=1, le=20)
    amap_circuit_reset_seconds: float = Field(default=20, ge=1, le=300)
    # Cache only already-public map results. A value of zero explicitly disables
    # caching, which is useful when diagnosing a provider response.
    amap_cache_seconds: int = Field(default=300, ge=0, le=3600)
    amap_cache_max_entries: int = Field(default=256, ge=0, le=4096)
    amap_max_connections: int = Field(default=20, ge=1, le=100)
    auth_session_hours: int = Field(default=168, ge=1, le=24 * 30)
    # New public snapshots expire by default. Production must set a private
    # signing secret so share URLs never need to be stored in plain text.
    share_default_hours: int = Field(default=24 * 30, ge=1, le=24 * 365)
    idempotency_record_hours: int = Field(default=24, ge=1, le=24 * 30)
    share_token_secret: SecretStr = SecretStr("")
    # The in-process limiter is deliberately configurable so local development
    # can remain convenient while public deployments fail safely by default.
    rate_limit_enabled: bool = True
    rate_limit_window_seconds: int = Field(default=60, ge=1, le=3600)
    api_rate_limit: int = Field(default=120, ge=1, le=10_000)
    costly_api_rate_limit: int = Field(default=12, ge=1, le=1_000)
    trust_proxy_headers: bool = False
    # Comma-separated hostnames accepted by the application in production.
    # Deployment must replace the local defaults with its public hostnames.
    trusted_hosts: str = "localhost,127.0.0.1,testserver"
    max_concurrent_plans: int = Field(default=2, ge=1, le=32)
    max_concurrent_chat_streams: int = Field(default=8, ge=1, le=128)
    max_request_body_bytes: int = Field(default=1_000_000, ge=1_024, le=20_000_000)
    database_path: Path = PROJECT_ROOT / "data" / "city_travel.sqlite3"

    @field_validator("llm_base_url", "llm_model", "minimax_api_base_url", "minimax_tts_model", "minimax_tts_voice_id", "minimax_image_model", mode="before")
    @classmethod
    def strip_llm_values(cls, value: str | None) -> str:
        return value.strip() if isinstance(value, str) else ""

    @property
    def llm_configured(self) -> bool:
        return bool(
            self.llm_api_key.get_secret_value()
            and self.llm_base_url
            and self.llm_model
        )

    @property
    def minimax_tts_configured(self) -> bool:
        return bool(
            self.minimax_api_key.get_secret_value()
            and self.minimax_api_base_url
            and self.minimax_tts_model
            and self.minimax_tts_voice_id
        )

    @property
    def minimax_image_configured(self) -> bool:
        return bool(
            self.minimax_api_key.get_secret_value()
            and self.minimax_api_base_url
            and self.minimax_image_model
        )

    @property
    def amap_web_service_configured(self) -> bool:
        return bool(self.amap_web_service_key.get_secret_value())

    @property
    def amap_client_configured(self) -> bool:
        return bool(self.amap_js_key and self.amap_security_code.get_secret_value())

    @property
    def maps_configured(self) -> bool:
        return self.amap_web_service_configured and self.amap_client_configured

    @property
    def share_signing_configured(self) -> bool:
        return bool(self.share_token_secret.get_secret_value())

    @property
    def trusted_host_list(self) -> list[str]:
        return [host.strip() for host in self.trusted_hosts.split(",") if host.strip()]


@lru_cache
def get_settings() -> Settings:
    return Settings()
