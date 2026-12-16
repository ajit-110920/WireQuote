"""Thread-safe process-level Supabase session cache for live integration test files."""

import threading
import time

import httpx2

from app.core.config import Settings

_AUTH_LOCK = threading.Lock()
# Keyed by (supabase_url, email) -> (access_token, user_id, expires_at_epoch)
_SESSION_CACHE: dict[tuple[str, str], tuple[str, str, float]] = {}


def sign_in_cached(
    http: httpx2.Client, settings: Settings, email: str, password: str
) -> tuple[str, str]:
    """Authenticate against Supabase password grant once per test process while TTL > 120s."""
    assert settings.normalized_supabase_url and settings.supabase_publishable_key
    cache_key = (settings.normalized_supabase_url, email.strip().lower())
    now = time.monotonic()

    with _AUTH_LOCK:
        cached = _SESSION_CACHE.get(cache_key)
        if cached and cached[2] > now + 120:
            return cached[0], cached[1]

    resp = http.post(
        f"{settings.normalized_supabase_url}/auth/v1/token",
        params={"grant_type": "password"},
        headers={
            "apikey": settings.supabase_publishable_key,
            "Content-Type": "application/json",
        },
        json={"email": email, "password": password},
    )
    assert resp.status_code == 200, f"Supabase test sign-in failed: {resp.status_code}"
    data = resp.json()
    token = str(data["access_token"])
    user_id = str(data["user"]["id"])
    expires_in = max(60, int(data.get("expires_in") or 3600))

    with _AUTH_LOCK:
        _SESSION_CACHE[cache_key] = (token, user_id, time.monotonic() + expires_in)
    return token, user_id
