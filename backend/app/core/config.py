"""Application settings loaded from environment variables."""

from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import Field, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

BASE_DIR = Path(__file__).resolve().parents[2]

DEPRECATED_GEMINI_MODEL_PREFIXES: tuple[str, ...] = (
    "gemini-1.0",
    "gemini-1.5",
    "gemini-2.0",
    "gemini-2.5",
    "gemini-4-argon",
    "text-embedding-004",
)


def _is_deprecated_ai_model(model_name: str) -> bool:
    normalized = model_name.strip().lower()
    if normalized.startswith("models/"):
        normalized = normalized[len("models/") :]
    return any(normalized.startswith(prefix) for prefix in DEPRECATED_GEMINI_MODEL_PREFIXES)


class Settings(BaseSettings):
    """Runtime configuration for the WireQuote backend."""

    app_name: str = "WireQuote API"
    app_env: str = "development"
    app_version: str = "0.1.0"
    api_v1_prefix: str = "/api/v1"
    cors_origins: str = "http://localhost:5173,http://127.0.0.1:5173"

    # Supabase configuration (populated via backend/.env; optional in Phase 1)
    supabase_url: str | None = None
    supabase_publishable_key: str | None = None
    supabase_jwt_audience: str = "authenticated"
    supabase_jwt_issuer: str | None = None
    supabase_jwt_secret: str | None = None
    supabase_storage_bucket: str = "company-assets"

    # Server-only quotation finalization attestation settings (never expose to frontend)
    quotation_attestation_key_id: str = "v1"
    quotation_attestation_secret: str | None = None
    quotation_attestation_ttl_seconds: int = 300

    # Server-only AI infrastructure settings (Milestone 4.1; never expose keys to frontend)
    ai_enabled: bool = False
    ai_provider: Literal["gemini"] = "gemini"
    gemini_api_key: str | None = Field(default=None, repr=False)
    ai_generation_model: str = "gemini-4-hydrogen"
    ai_embedding_model: str = "gemini-embedding-001"
    ai_request_timeout_seconds: float = Field(default=30.0, ge=1.0, le=120.0)
    ai_total_timeout_seconds: float = Field(default=90.0, ge=5.0, le=300.0)
    ai_max_retries: int = Field(default=3, ge=0, le=5)
    ai_max_output_tokens: int = Field(default=2048, ge=64, le=65536)
    ai_max_input_tokens: int = Field(default=16384, ge=256, le=1048576)
    ai_max_response_bytes: int = Field(default=65536, ge=1024, le=1048576)

    # Dedicated server-only AI usage attestation secret (isolated from QUOTATION_ATTESTATION_SECRET)
    ai_usage_attestation_key_id: str = "ai-v1"
    ai_usage_attestation_secret: str | None = Field(default=None, repr=False)
    ai_usage_attestation_ttl_seconds: int = Field(default=300, ge=60, le=900)

    # Server-only Historical Document Intelligence & Worker Settings (Milestone 4.2)
    historical_storage_bucket: str = "historical-documents"
    historical_max_file_bytes: int = Field(default=26_214_400, ge=1024, le=104_857_600)
    historical_max_batch_files: int = Field(default=20, ge=1, le=100)
    historical_max_docx_uncompressed_bytes: int = Field(default=67_108_864, ge=1_048_576, le=268_435_456)
    historical_max_docx_entries: int = Field(default=2500, ge=50, le=10000)
    historical_max_docx_compression_ratio: int = Field(default=100, ge=10, le=500)
    historical_ocr_enabled: bool = False
    historical_embedding_dimensions: int = Field(default=1536, ge=768, le=1536)
    historical_embedding_config_version: str = "gemini-embedding-001:d1536:l2:v1"
    historical_worker_key_id: str = "worker-v1"
    historical_worker_secret: str | None = Field(default=None, repr=False)
    historical_worker_attestation_ttl_seconds: int = Field(default=300, ge=60, le=900)
    historical_worker_lease_seconds: int = Field(default=180, ge=30, le=900)
    historical_worker_per_tenant_limit: int = Field(default=2, ge=1, le=20)
    worker_supabase_email: str | None = Field(default=None, repr=False)
    worker_supabase_password: str | None = Field(default=None, repr=False)

    model_config = SettingsConfigDict(
        env_file=BASE_DIR / ".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    @field_validator("ai_provider", mode="before")
    @classmethod
    def _normalize_ai_provider(cls, value: object) -> str:
        if not isinstance(value, str):
            raise ValueError("AI_PROVIDER must be a string.")
        return value.strip().lower()

    @field_validator("ai_generation_model", "ai_embedding_model")
    @classmethod
    def _validate_ai_model_identifier(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned or len(cleaned) > 120:
            raise ValueError("AI model identifier must be 1..120 non-whitespace characters.")
        if any(ch.isspace() for ch in cleaned):
            raise ValueError("AI model identifier cannot contain whitespace.")
        if _is_deprecated_ai_model(cleaned):
            raise ValueError(
                f"Configured AI model '{cleaned}' is deprecated. Use a supported Gemini 3/4 or gemini-embedding model."
            )
        return cleaned

    @model_validator(mode="after")
    def _validate_ai_bounds(self) -> "Settings":
        if self.ai_max_output_tokens > self.ai_max_input_tokens * 4:
            raise ValueError(
                "AI_MAX_OUTPUT_TOKENS exceeds reasonable bounds relative to AI_MAX_INPUT_TOKENS."
            )
        if self.ai_total_timeout_seconds < self.ai_request_timeout_seconds:
            raise ValueError(
                "AI_TOTAL_TIMEOUT_SECONDS must be greater than or equal to AI_REQUEST_TIMEOUT_SECONDS."
            )
        return self

    @property
    def cors_origin_list(self) -> list[str]:
        """Parse comma-separated CORS origins into a clean list."""
        return [
            origin.strip()
            for origin in self.cors_origins.split(",")
            if origin.strip()
        ]

    @property
    def normalized_supabase_url(self) -> str | None:
        """Return Supabase URL without trailing slashes, or None if unset."""
        if not self.supabase_url:
            return None
        cleaned = self.supabase_url.strip().rstrip("/")
        return cleaned or None

    @property
    def effective_supabase_jwt_issuer(self) -> str | None:
        """Return explicit JWT issuer or derive the standard Supabase Auth issuer."""
        if self.supabase_jwt_issuer and self.supabase_jwt_issuer.strip():
            return self.supabase_jwt_issuer.strip().rstrip("/")
        base_url = self.normalized_supabase_url
        if not base_url:
            return None
        return f"{base_url}/auth/v1"

    @property
    def supabase_jwks_url(self) -> str | None:
        """Return the Supabase Auth JWKS URL for asymmetric JWT verification."""
        base_url = self.normalized_supabase_url
        if not base_url:
            return None
        return f"{base_url}/auth/v1/.well-known/jwks.json"

    @property
    def is_supabase_configured(self) -> bool:
        """Return True when required public Supabase settings are configured."""
        return bool(
            self.normalized_supabase_url
            and self.supabase_publishable_key
            and self.supabase_publishable_key.strip()
        )

    @property
    def normalized_gemini_api_key(self) -> str | None:
        """Return trimmed Gemini API key or None if unset."""
        if not self.gemini_api_key:
            return None
        cleaned = self.gemini_api_key.strip()
        return cleaned or None

    @property
    def is_ai_provider_configured(self) -> bool:
        """Return True when the active AI provider has server credentials configured."""
        if self.ai_provider == "gemini":
            return bool(self.normalized_gemini_api_key)
        return False

    @property
    def is_ai_available(self) -> bool:
        """Return True when platform AI is both enabled and configured."""
        return bool(self.ai_enabled and self.is_ai_provider_configured)

    @property
    def ai_unavailable_reason(self) -> str | None:
        """Return a safe, credential-free status explanation when AI is unavailable."""
        if not self.ai_enabled:
            return "Platform AI is currently disabled by server configuration (AI_ENABLED=false)."
        if not self.is_ai_provider_configured:
            return "AI provider credentials are not configured on the server."
        return None

    @property
    def normalized_historical_worker_secret(self) -> str | None:
        """Return trimmed worker HMAC secret or None if unset."""
        if not self.historical_worker_secret:
            return None
        cleaned = self.historical_worker_secret.strip()
        return cleaned or None

    @property
    def is_historical_worker_configured(self) -> bool:
        """Return True when standalone background worker auth + HMAC secret are configured."""
        return bool(
            self.is_supabase_configured
            and self.normalized_historical_worker_secret
            and self.worker_supabase_email
            and self.worker_supabase_email.strip()
            and self.worker_supabase_password
            and self.worker_supabase_password.strip()
        )


@lru_cache
def get_settings() -> Settings:
    """Return a cached Settings instance."""
    return Settings()
