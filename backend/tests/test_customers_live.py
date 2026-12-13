"""Real Supabase multi-tenant isolation, RBAC, and PostgREST bypass tests for customers."""

import os
from pathlib import Path
from uuid import uuid4

from fastapi.testclient import TestClient
import httpx2
import pytest

from app.core.config import Settings, get_settings
from app.main import create_app

REPO_ROOT = Path(__file__).resolve().parents[2]
ENV_E2E_PATH = REPO_ROOT / "frontend" / ".env.e2e"


def _load_e2e_env() -> dict[str, str]:
    values: dict[str, str] = {}
    if ENV_E2E_PATH.is_file():
        for raw_line in ENV_E2E_PATH.read_text(encoding="utf-8").splitlines():
            line = raw_line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, val = line.split("=", 1)
            values[key.strip()] = val.strip()
    for key in (
        "E2E_USER_EMAIL",
        "E2E_USER_PASSWORD",
        "E2E_SECOND_USER_EMAIL",
        "E2E_SECOND_USER_PASSWORD",
    ):
        if os.environ.get(key):
            values[key] = os.environ[key].strip()
    return values


def _get_live_context() -> tuple[Settings, dict[str, str]] | None:
    get_settings.cache_clear()
    settings = get_settings()
    e2e_env = _load_e2e_env()
    if not settings.is_supabase_configured:
        return None
    if not (
        e2e_env.get("E2E_USER_EMAIL")
        and e2e_env.get("E2E_USER_PASSWORD")
        and e2e_env.get("E2E_SECOND_USER_EMAIL")
        and e2e_env.get("E2E_SECOND_USER_PASSWORD")
    ):
        return None
    return settings, e2e_env


def _supabase_sign_in(
    http: httpx2.Client, settings: Settings, email: str, password: str
) -> tuple[str, str]:
    assert settings.normalized_supabase_url and settings.supabase_publishable_key
    resp = http.post(
        f"{settings.normalized_supabase_url}/auth/v1/token",
        params={"grant_type": "password"},
        headers={
            "apikey": settings.supabase_publishable_key,
            "Content-Type": "application/json",
        },
        json={"email": email, "password": password},
    )
    assert resp.status_code == 200
    data = resp.json()
    return str(data["access_token"]), str(data["user"]["id"])


def _rest_headers(
    settings: Settings, access_token: str | None, *, prefer: str | None = None
) -> dict[str, str]:
    assert settings.supabase_publishable_key
    headers = {
        "apikey": settings.supabase_publishable_key,
        "Accept": "application/json",
        "Content-Type": "application/json",
    }
    if access_token:
        headers["Authorization"] = f"Bearer {access_token}"
    if prefer:
        headers["Prefer"] = prefer
    return headers


def _ensure_company(
    api_client: TestClient, token: str, name: str, prefix: str
) -> str:
    me_resp = api_client.get(
        "/api/v1/auth/me",
        headers={"Authorization": f"Bearer {token}"},
    )
    assert me_resp.status_code == 200
    for membership in me_resp.json()["memberships"]:
        co = membership.get("company")
        if co and co.get("name") == name:
            return str(co["id"])

    created = api_client.post(
        "/api/v1/companies",
        headers={"Authorization": f"Bearer {token}"},
        json={"name": name, "currency_code": "INR", "quote_prefix": prefix},
    )
    assert created.status_code == 201
    return str(created.json()["id"])


def _skip_reason() -> str | None:
    if _get_live_context() is None:
        return "Live E2E credentials not configured in frontend/.env.e2e."
    return None


@pytest.mark.live_supabase
@pytest.mark.skipif(_skip_reason() is not None, reason=_skip_reason() or "")
def test_live_supabase_customers_isolation_rbac_and_postgrest_safeguards() -> None:
    ctx = _get_live_context()
    assert ctx is not None
    settings, e2e_env = ctx
    base_url = settings.normalized_supabase_url
    assert base_url and settings.supabase_publishable_key

    app = create_app(settings=settings)
    api_client = TestClient(app)

    with httpx2.Client(
        timeout=60.0,
        transport=httpx2.HTTPTransport(retries=2),
    ) as http:
        token_a, user_a_id = _supabase_sign_in(
            http, settings, e2e_env["E2E_USER_EMAIL"], e2e_env["E2E_USER_PASSWORD"]
        )
        token_b, user_b_id = _supabase_sign_in(
            http,
            settings,
            e2e_env["E2E_SECOND_USER_EMAIL"],
            e2e_env["E2E_SECOND_USER_PASSWORD"],
        )

        company_a_id = _ensure_company(
            api_client, token_a, "WireQuote E2E Primary", "E2P-"
        )
        company_b_id = _ensure_company(
            api_client, token_b, "WireQuote E2E Tenant B", "E2TB-"
        )

        owner_a_headers = {
            "Authorization": f"Bearer {token_a}",
            "X-Company-ID": company_a_id,
        }
        # Reuse a single deterministic E2E customer in Company A to avoid accumulating records
        list_resp = api_client.get(
            "/api/v1/customers?status=all&search=WireQuote%20E2E%20Customer",
            headers=owner_a_headers,
        )
        assert list_resp.status_code == 200
        existing = [
            row
            for row in list_resp.json()["items"]
            if row["name"] == "WireQuote E2E Customer"
        ]
        if existing:
            customer_a_id = existing[0]["id"]
            if not existing[0]["is_active"]:
                assert (
                    api_client.post(
                        f"/api/v1/customers/{customer_a_id}/restore",
                        headers=owner_a_headers,
                    ).status_code
                    == 200
                )
        else:
            created = api_client.post(
                "/api/v1/customers",
                headers=owner_a_headers,
                json={
                    "customer_type": "business",
                    "name": "WireQuote E2E Customer",
                    "business_name": "E2E Electrical Supplies Pvt Ltd",
                    "email": "e2e-customer@example.com",
                    "phone": "+91 98111 00001",
                },
            )
            assert created.status_code == 201
            customer_a_id = created.json()["id"]

        try:
            # Ensure User B is not a member of Company A
            http.delete(
                f"{base_url}/rest/v1/company_members",
                params={"company_id": f"eq.{company_a_id}", "user_id": f"eq.{user_b_id}"},
                headers=_rest_headers(settings, token_a),
            )

            # 1. Cross-tenant isolation (FastAPI + Direct PostgREST + Anonymous)
            assert (
                api_client.get(
                    "/api/v1/customers",
                    headers={"Authorization": f"Bearer {token_b}", "X-Company-ID": company_a_id},
                ).status_code
                == 403
            )
            assert (
                api_client.get(
                    f"/api/v1/customers/{customer_a_id}",
                    headers={"Authorization": f"Bearer {token_b}", "X-Company-ID": company_b_id},
                ).status_code
                == 404
            )

            direct_get = http.get(
                f"{base_url}/rest/v1/customers",
                params={"id": f"eq.{customer_a_id}", "select": "*"},
                headers=_rest_headers(settings, token_b),
            )
            assert direct_get.status_code == 200
            assert direct_get.json() == []

            direct_insert = http.post(
                f"{base_url}/rest/v1/customers",
                headers=_rest_headers(settings, token_b),
                json={
                    "company_id": company_a_id,
                    "name": "Cross Tenant Bypass",
                    "created_by": user_b_id,
                },
            )
            assert direct_insert.status_code in (401, 403)

            anon_get = http.get(
                f"{base_url}/rest/v1/customers",
                params={"select": "id"},
                headers=_rest_headers(settings, None),
            )
            assert anon_get.status_code in (401, 403)

            # 2. Permanent DELETE blocked even for owner
            owner_delete = http.delete(
                f"{base_url}/rest/v1/customers",
                params={"id": f"eq.{customer_a_id}"},
                headers=_rest_headers(settings, token_a),
            )
            assert owner_delete.status_code in (401, 403)

            # 3. Immutable company_id and created_by cannot be altered even by owner
            spoof_company = http.patch(
                f"{base_url}/rest/v1/customers",
                params={"id": f"eq.{customer_a_id}"},
                headers=_rest_headers(settings, token_a),
                json={"company_id": company_b_id},
            )
            assert spoof_company.status_code in (400, 403)

            spoof_creator = http.patch(
                f"{base_url}/rest/v1/customers",
                params={"id": f"eq.{customer_a_id}"},
                headers=_rest_headers(settings, token_a),
                json={"created_by": str(uuid4())},
            )
            assert spoof_creator.status_code in (400, 403)

            # 4. Role permissions: estimator cannot archive/restore even via direct PostgREST
            assert (
                http.post(
                    f"{base_url}/rest/v1/company_members",
                    headers=_rest_headers(settings, token_a, prefer="return=representation"),
                    json={"company_id": company_a_id, "user_id": user_b_id, "role": "estimator"},
                ).status_code
                in (200, 201)
            )
            est_headers = {"Authorization": f"Bearer {token_b}", "X-Company-ID": company_a_id}
            assert (
                api_client.patch(
                    f"/api/v1/customers/{customer_a_id}",
                    headers=est_headers,
                    json={"city": "Pune"},
                ).status_code
                == 200
            )
            assert (
                api_client.post(
                    f"/api/v1/customers/{customer_a_id}/archive",
                    headers=est_headers,
                ).status_code
                == 403
            )
            # Direct PostgREST archive bypass attempt by estimator MUST fail with 403/400 (42501)
            est_direct_archive = http.patch(
                f"{base_url}/rest/v1/customers",
                params={"id": f"eq.{customer_a_id}"},
                headers=_rest_headers(settings, token_b),
                json={"is_active": False},
            )
            assert est_direct_archive.status_code in (400, 403)

            # 5. Viewer is read-only (list ok, create/update/archive blocked)
            assert (
                http.patch(
                    f"{base_url}/rest/v1/company_members",
                    params={"company_id": f"eq.{company_a_id}", "user_id": f"eq.{user_b_id}"},
                    headers=_rest_headers(settings, token_a),
                    json={"role": "viewer"},
                ).status_code
                in (200, 204)
            )
            viewer_headers = {"Authorization": f"Bearer {token_b}", "X-Company-ID": company_a_id}
            assert api_client.get("/api/v1/customers", headers=viewer_headers).status_code == 200
            assert (
                api_client.post(
                    "/api/v1/customers",
                    headers=viewer_headers,
                    json={"name": "Viewer Denied"},
                ).status_code
                == 403
            )
            assert (
                api_client.patch(
                    f"/api/v1/customers/{customer_a_id}",
                    headers=viewer_headers,
                    json={"city": "Delhi"},
                ).status_code
                == 403
            )
            assert (
                api_client.post(
                    f"/api/v1/customers/{customer_a_id}/archive",
                    headers=viewer_headers,
                ).status_code
                == 403
            )

            # 6. Search, type filter, sorting, and pagination against live Supabase
            search_resp = api_client.get(
                "/api/v1/customers?page=1&page_size=1&search=WireQuote%20E2E%20Customer&status=active&customer_type=business&sort_by=name&sort_dir=asc",
                headers=owner_a_headers,
            )
            assert search_resp.status_code == 200
            search_payload = search_resp.json()
            assert search_payload["total"] >= 1
            assert len(search_payload["items"]) == 1
            assert search_payload["items"][0]["id"] == customer_a_id

            # 7. Admin and owner can archive and restore
            assert (
                http.patch(
                    f"{base_url}/rest/v1/company_members",
                    params={"company_id": f"eq.{company_a_id}", "user_id": f"eq.{user_b_id}"},
                    headers=_rest_headers(settings, token_a),
                    json={"role": "admin"},
                ).status_code
                in (200, 204)
            )
            admin_headers = {"Authorization": f"Bearer {token_b}", "X-Company-ID": company_a_id}
            arch = api_client.post(
                f"/api/v1/customers/{customer_a_id}/archive",
                headers=admin_headers,
            )
            assert arch.status_code == 200
            assert arch.json()["is_active"] is False

            rest = api_client.post(
                f"/api/v1/customers/{customer_a_id}/restore",
                headers=admin_headers,
            )
            assert rest.status_code == 200
            assert rest.json()["is_active"] is True
        finally:
            http.delete(
                f"{base_url}/rest/v1/company_members",
                params={"company_id": f"eq.{company_a_id}", "user_id": f"eq.{user_b_id}"},
                headers=_rest_headers(settings, token_a),
            )
