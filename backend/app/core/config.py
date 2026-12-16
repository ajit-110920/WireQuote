"""Application settings loaded from environment variables."""

from functools import lru_cache
from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict

BASE_DIR = Path(__file__).resolve().parents[2]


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

    model_config = SettingsConfigDict(
        env_file=BASE_DIR / ".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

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


@lru_cache
def get_settings() -> Settings:
    """Return a cached Settings instance."""
    return Settings()
