"""Tests for backend configuration and Supabase settings derivation."""

from app.core.config import Settings


def test_supabase_defaults_when_unconfigured() -> None:
    settings = Settings(_env_file=None)

    assert settings.normalized_supabase_url is None
    assert settings.effective_supabase_jwt_issuer is None
    assert settings.supabase_jwks_url is None
    assert settings.is_supabase_configured is False
    assert settings.supabase_jwt_audience == "authenticated"
    assert settings.supabase_storage_bucket == "company-assets"


def test_supabase_derived_urls_and_configured_state() -> None:
    settings = Settings(
        _env_file=None,
        supabase_url="https://example.supabase.co/",
        supabase_publishable_key="sb_publishable_demo",
    )

    assert settings.normalized_supabase_url == "https://example.supabase.co"
    assert (
        settings.effective_supabase_jwt_issuer
        == "https://example.supabase.co/auth/v1"
    )
    assert (
        settings.supabase_jwks_url
        == "https://example.supabase.co/auth/v1/.well-known/jwks.json"
    )
    assert settings.is_supabase_configured is True


def test_supabase_explicit_issuer_override() -> None:
    settings = Settings(
        _env_file=None,
        supabase_url="https://example.supabase.co",
        supabase_jwt_issuer="https://custom-auth.example.com/v1/",
    )

    assert settings.effective_supabase_jwt_issuer == "https://custom-auth.example.com/v1"

