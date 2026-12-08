"""Tests for the WireQuote health-check endpoints and configuration."""

from datetime import datetime

from fastapi.testclient import TestClient

from app.core.config import Settings
from app.main import app


client = TestClient(app)


def test_api_v1_health_returns_ok() -> None:
    response = client.get("/api/v1/health")

    assert response.status_code == 200
    payload = response.json()
    assert payload["status"] == "ok"
    assert payload["service"] == "WireQuote API"
    assert payload["version"] == "0.1.0"
    assert payload["environment"] == "development"
    # Verify timestamp parses as ISO 8601 datetime
    datetime.fromisoformat(payload["timestamp"].replace("Z", "+00:00"))


def test_root_health_returns_ok() -> None:
    response = client.get("/health")

    assert response.status_code == 200
    assert response.json()["status"] == "ok"


def test_health_cors_allows_frontend_origin() -> None:
    response = client.get(
        "/api/v1/health",
        headers={"Origin": "http://localhost:5173"},
    )

    assert response.status_code == 200
    assert response.headers.get("access-control-allow-origin") == "http://localhost:5173"


def test_settings_parses_cors_origins() -> None:
    settings = Settings(cors_origins=" http://localhost:5173 , , https://app.example.com ")

    assert settings.cors_origin_list == [
        "http://localhost:5173",
        "https://app.example.com",
    ]

