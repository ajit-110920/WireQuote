"""Real Supabase multi-tenant isolation, RBAC, and auth security integration tests."""

from datetime import datetime, timedelta, timezone
import os
from pathlib import Path
from typing import Any

from cryptography.hazmat.primitives.asymmetric import ec
from fastapi.testclient import TestClient
import httpx2
import jwt
import pytest

from app.core.config import Settings, get_settings
from app.main import create_app

REPO_ROOT = Path(__file__).resolve().parents[2]
ENV_E2E_PATH = REPO_ROOT / "frontend" / ".env.e2e"
TINY_PNG_BYTES = (
    b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01"
    b"\x08\x06\x00\x00\x00\x1f\x15c4\x00\x00\x00\rIDATx\x9cc`\x00\x00\x00"
    b"\x02\x00\x01H\xaf\xa4q\x00\x00\x00\x00IEND\xaeB`\x82"
)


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
        "E2E_UNASSIGNED_USER_EMAIL",
        "E2E_UNASSIGNED_USER_PASSWORD",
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
    http: httpx2.Client,
    settings: Settings,
    email: str,
    password: str,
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
    assert resp.status_code == 200, f"Supabase sign-in failed: {resp.status_code}"
    data = resp.json()
    return str(data["access_token"]), str(data["user"]["id"])


def _rest_headers(
    settings: Settings,
    access_token: str | None,
    *,
    prefer: str | None = None,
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


def _ensure_e2e_company(
    client: TestClient,
    access_token: str,
    company_name: str,
    quote_prefix: str,
) -> str:
    me_resp = client.get(
        "/api/v1/auth/me",
        headers={"Authorization": f"Bearer {access_token}"},
    )
    assert me_resp.status_code == 200
    for membership in me_resp.json()["memberships"]:
        company = membership.get("company")
        if company and company.get("name") == company_name:
            return str(company["id"])

    create_resp = client.post(
        "/api/v1/companies",
        headers={"Authorization": f"Bearer {access_token}"},
        json={
            "name": company_name,
            "currency_code": "USD",
            "default_tax_rate": 10.0,
            "quote_prefix": quote_prefix,
        },
    )
    assert create_resp.status_code == 201
    return str(create_resp.json()["id"])


def _live_skip_reason() -> str | None:
    if _get_live_context() is None:
        return (
            "Set E2E_USER_EMAIL, E2E_USER_PASSWORD, E2E_SECOND_USER_EMAIL, and "
            "E2E_SECOND_USER_PASSWORD in frontend/.env.e2e (plus backend/.env) to "
            "run live Supabase multi-tenant isolation tests."
        )
    return None


@pytest.mark.live_supabase
@pytest.mark.skipif(
    _live_skip_reason() is not None,
    reason=_live_skip_reason() or "",
)
def test_live_supabase_cross_tenant_rbac_storage_and_safeguards() -> None:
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
            http,
            settings,
            e2e_env["E2E_USER_EMAIL"],
            e2e_env["E2E_USER_PASSWORD"],
        )
        token_b, user_b_id = _supabase_sign_in(
            http,
            settings,
            e2e_env["E2E_SECOND_USER_EMAIL"],
            e2e_env["E2E_SECOND_USER_PASSWORD"],
        )
        assert user_a_id != user_b_id

        company_a_id = _ensure_e2e_company(
            api_client, token_a, "WireQuote E2E Primary", "E2P-"
        )
        company_b_id = _ensure_e2e_company(
            api_client, token_b, "WireQuote E2E Tenant B", "E2TB-"
        )
        assert company_a_id != company_b_id

        logo_a_path = f"{company_a_id}/logo/e2e-isolation-check.png"
        admin_logo_path = f"{company_a_id}/logo/e2e-admin-check.png"
        original_company_a = api_client.get(
            "/api/v1/companies/current",
            headers={
                "Authorization": f"Bearer {token_a}",
                "X-Company-ID": company_a_id,
            },
        ).json()

        try:
            # --- 1. Authentication Security (Real JWKS) ---
            assert api_client.get("/api/v1/auth/me").status_code == 401
            assert (
                api_client.get(
                    "/api/v1/auth/me",
                    headers={"Authorization": "Bearer invalid.jwt.value"},
                ).status_code
                == 401
            )

            # Tamper real JWT signature
            tampered_char = "A" if token_a[-1] != "A" else "B"
            tampered_token = f"{token_a[:-1]}{tampered_char}"
            assert (
                api_client.get(
                    "/api/v1/auth/me",
                    headers={"Authorization": f"Bearer {tampered_token}"},
                ).status_code
                == 401
            )

            # Expired ES256 token rejected by live verifier
            ephemeral_key = ec.generate_private_key(ec.SECP256R1())
            expired_jwt = jwt.encode(
                {
                    "sub": user_a_id,
                    "role": "authenticated",
                    "aud": "authenticated",
                    "iss": settings.effective_supabase_jwt_issuer,
                    "exp": int((datetime.now(timezone.utc) - timedelta(minutes=5)).timestamp()),
                },
                ephemeral_key,
                algorithm="ES256",
                headers={"kid": "unknown-kid"},
            )
            assert (
                api_client.get(
                    "/api/v1/auth/me",
                    headers={"Authorization": f"Bearer {expired_jwt}"},
                ).status_code
                == 401
            )

            # Invalid X-Company-ID format
            assert (
                api_client.get(
                    "/api/v1/companies/current",
                    headers={
                        "Authorization": f"Bearer {token_a}",
                        "X-Company-ID": "not-a-uuid",
                    },
                ).status_code
                == 400
            )

            # --- 2. Cross-Tenant Isolation (FastAPI + Direct PostgREST + Direct Storage + Anon) ---
            # Ensure User B is not a member of Company A before cross-tenant probes
            http.delete(
                f"{base_url}/rest/v1/company_members",
                params={"company_id": f"eq.{company_a_id}", "user_id": f"eq.{user_b_id}"},
                headers=_rest_headers(settings, token_a),
            )

            assert (
                api_client.get(
                    "/api/v1/companies/current",
                    headers={
                        "Authorization": f"Bearer {token_b}",
                        "X-Company-ID": company_a_id,
                    },
                ).status_code
                == 403
            )
            assert (
                api_client.patch(
                    "/api/v1/companies/current",
                    headers={
                        "Authorization": f"Bearer {token_b}",
                        "X-Company-ID": company_a_id,
                    },
                    json={"name": "Cross Tenant Hack"},
                ).status_code
                == 403
            )

            # Direct PostgREST bypass attempts as User B
            direct_co_read = http.get(
                f"{base_url}/rest/v1/companies",
                params={"id": f"eq.{company_a_id}", "select": "*"},
                headers=_rest_headers(settings, token_b),
            )
            assert direct_co_read.status_code == 200
            assert direct_co_read.json() == []

            direct_co_update = http.patch(
                f"{base_url}/rest/v1/companies",
                params={"id": f"eq.{company_a_id}"},
                headers=_rest_headers(settings, token_b, prefer="return=representation"),
                json={"name": "Bypassed RLS"},
            )
            assert direct_co_update.status_code in (200, 403)
            if direct_co_update.status_code == 200:
                assert direct_co_update.json() == []

            direct_co_insert = http.post(
                f"{base_url}/rest/v1/companies",
                headers=_rest_headers(settings, token_b),
                json={"name": "Illegal Direct Company", "created_by": user_b_id},
            )
            assert direct_co_insert.status_code in (401, 403)

            direct_profile_read = http.get(
                f"{base_url}/rest/v1/profiles",
                params={"id": f"eq.{user_a_id}", "select": "*"},
                headers=_rest_headers(settings, token_b),
            )
            assert direct_profile_read.status_code == 200
            assert direct_profile_read.json() == []

            direct_member_read = http.get(
                f"{base_url}/rest/v1/company_members",
                params={"company_id": f"eq.{company_a_id}", "select": "*"},
                headers=_rest_headers(settings, token_b),
            )
            assert direct_member_read.status_code == 200
            assert direct_member_read.json() == []

            direct_member_insert = http.post(
                f"{base_url}/rest/v1/company_members",
                headers=_rest_headers(settings, token_b),
                json={
                    "company_id": company_a_id,
                    "user_id": user_b_id,
                    "role": "owner",
                },
            )
            assert direct_member_insert.status_code in (401, 403)

            # Anonymous access to protected tables & private storage must fail
            for table in ("companies", "profiles", "company_members"):
                anon_resp = http.get(
                    f"{base_url}/rest/v1/{table}",
                    params={"select": "id"},
                    headers=_rest_headers(settings, None),
                )
                assert anon_resp.status_code in (401, 403)

            # Storage isolation: User A uploads test logo; User B cannot list/read/sign/upload/replace/delete
            upload_a = http.post(
                f"{base_url}/storage/v1/object/company-assets/{logo_a_path}",
                headers={
                    "apikey": settings.supabase_publishable_key,
                    "Authorization": f"Bearer {token_a}",
                    "Content-Type": "image/png",
                    "x-upsert": "true",
                },
                content=TINY_PNG_BYTES,
            )
            assert upload_a.status_code == 200

            list_b = http.post(
                f"{base_url}/storage/v1/object/list/company-assets",
                headers=_rest_headers(settings, token_b),
                json={"prefix": f"{company_a_id}/logo"},
            )
            assert list_b.status_code == 200
            assert list_b.json() == []

            read_b = http.get(
                f"{base_url}/storage/v1/object/company-assets/{logo_a_path}",
                headers=_rest_headers(settings, token_b),
            )
            assert read_b.status_code in (400, 403, 404)

            sign_b = http.post(
                f"{base_url}/storage/v1/object/sign/company-assets/{logo_a_path}",
                headers=_rest_headers(settings, token_b),
                json={"expiresIn": 60},
            )
            assert sign_b.status_code in (400, 403, 404)

            anon_storage = http.get(
                f"{base_url}/storage/v1/object/company-assets/{logo_a_path}",
                headers={"apikey": settings.supabase_publishable_key},
            )
            assert anon_storage.status_code in (400, 401, 403, 404)

            upload_b_intruder = http.post(
                f"{base_url}/storage/v1/object/company-assets/{company_a_id}/logo/intruder.png",
                headers={
                    "apikey": settings.supabase_publishable_key,
                    "Authorization": f"Bearer {token_b}",
                    "Content-Type": "image/png",
                },
                content=TINY_PNG_BYTES,
            )
            assert upload_b_intruder.status_code in (400, 403)

            replace_b = http.post(
                f"{base_url}/storage/v1/object/company-assets/{logo_a_path}",
                headers={
                    "apikey": settings.supabase_publishable_key,
                    "Authorization": f"Bearer {token_b}",
                    "Content-Type": "image/png",
                    "x-upsert": "true",
                },
                content=b"tampered",
            )
            assert replace_b.status_code in (400, 403)

            delete_b = http.request(
                "DELETE",
                f"{base_url}/storage/v1/object/company-assets",
                headers=_rest_headers(settings, token_b),
                json={"prefixes": [logo_a_path]},
            )
            # Even if Storage returns 200 with [] or 400/403, User A's object MUST remain intact
            assert delete_b.status_code in (200, 400, 403, 404)
            read_a_verify = http.get(
                f"{base_url}/storage/v1/object/company-assets/{logo_a_path}",
                headers=_rest_headers(settings, token_a),
            )
            assert read_a_verify.status_code == 200
            assert read_a_verify.content == TINY_PNG_BYTES

            # --- 3. Role-Based Access Control (owner, admin, estimator, viewer) & Safeguards ---
            add_admin = http.post(
                f"{base_url}/rest/v1/company_members",
                headers=_rest_headers(settings, token_a, prefer="return=representation"),
                json={
                    "company_id": company_a_id,
                    "user_id": user_b_id,
                    "role": "admin",
                },
            )
            assert add_admin.status_code in (200, 201)

            # Admin CAN read & update Company A and upload/delete Storage logo
            assert (
                api_client.get(
                    "/api/v1/companies/current",
                    headers={
                        "Authorization": f"Bearer {token_b}",
                        "X-Company-ID": company_a_id,
                    },
                ).status_code
                == 200
            )
            assert (
                api_client.patch(
                    "/api/v1/companies/current",
                    headers={
                        "Authorization": f"Bearer {token_b}",
                        "X-Company-ID": company_a_id,
                    },
                    json={"quote_prefix": "E2ADM-"},
                ).status_code
                == 200
            )
            assert (
                http.post(
                    f"{base_url}/storage/v1/object/company-assets/{admin_logo_path}",
                    headers={
                        "apikey": settings.supabase_publishable_key,
                        "Authorization": f"Bearer {token_b}",
                        "Content-Type": "image/png",
                        "x-upsert": "true",
                    },
                    content=TINY_PNG_BYTES,
                ).status_code
                == 200
            )

            # Admin CANNOT promote self to owner or demote/remove existing owner
            escalate_self = http.patch(
                f"{base_url}/rest/v1/company_members",
                params={"company_id": f"eq.{company_a_id}", "user_id": f"eq.{user_b_id}"},
                headers=_rest_headers(settings, token_b),
                json={"role": "owner"},
            )
            assert escalate_self.status_code in (400, 403)

            demote_owner = http.patch(
                f"{base_url}/rest/v1/company_members",
                params={"company_id": f"eq.{company_a_id}", "user_id": f"eq.{user_a_id}"},
                headers=_rest_headers(settings, token_b),
                json={"role": "viewer"},
            )
            assert demote_owner.status_code in (400, 403)

            # Estimator & Viewer roles: read allowed (company + signed logo), writes/uploads/self-escalation blocked
            for restricted_role in ("estimator", "viewer"):
                set_role = http.patch(
                    f"{base_url}/rest/v1/company_members",
                    params={
                        "company_id": f"eq.{company_a_id}",
                        "user_id": f"eq.{user_b_id}",
                    },
                    headers=_rest_headers(settings, token_a, prefer="return=representation"),
                    json={"role": restricted_role},
                )
                assert set_role.status_code == 200

                assert (
                    api_client.get(
                        "/api/v1/companies/current",
                        headers={
                            "Authorization": f"Bearer {token_b}",
                            "X-Company-ID": company_a_id,
                        },
                    ).status_code
                    == 200
                )
                assert (
                    api_client.patch(
                        "/api/v1/companies/current",
                        headers={
                            "Authorization": f"Bearer {token_b}",
                            "X-Company-ID": company_a_id,
                        },
                        json={"quote_prefix": "HACK-"},
                    ).status_code
                    == 403
                )

                # Can read/sign company logo as active member, cannot upload
                assert (
                    http.post(
                        f"{base_url}/storage/v1/object/sign/company-assets/{logo_a_path}",
                        headers=_rest_headers(settings, token_b),
                        json={"expiresIn": 60},
                    ).status_code
                    == 200
                )
                assert (
                    http.post(
                        f"{base_url}/storage/v1/object/company-assets/{company_a_id}/logo/{restricted_role}.png",
                        headers={
                            "apikey": settings.supabase_publishable_key,
                            "Authorization": f"Bearer {token_b}",
                            "Content-Type": "image/png",
                        },
                        content=TINY_PNG_BYTES,
                    ).status_code
                    in (400, 403)
                )

                # Self-promotion blocked by RLS (0 rows updated or 403)
                promo_resp = http.patch(
                    f"{base_url}/rest/v1/company_members",
                    params={
                        "company_id": f"eq.{company_a_id}",
                        "user_id": f"eq.{user_b_id}",
                    },
                    headers=_rest_headers(settings, token_b, prefer="return=representation"),
                    json={"role": "admin"},
                )
                assert promo_resp.status_code in (200, 403)
                if promo_resp.status_code == 200:
                    assert promo_resp.json() == []

            # Last-owner demotion and removal safeguards (User A on Company A)
            last_owner_demote = http.patch(
                f"{base_url}/rest/v1/company_members",
                params={"company_id": f"eq.{company_a_id}", "user_id": f"eq.{user_a_id}"},
                headers=_rest_headers(settings, token_a),
                json={"role": "admin"},
            )
            assert last_owner_demote.status_code in (400, 403, 409)

            last_owner_delete = http.delete(
                f"{base_url}/rest/v1/company_members",
                params={"company_id": f"eq.{company_a_id}", "user_id": f"eq.{user_a_id}"},
                headers=_rest_headers(settings, token_a),
            )
            assert last_owner_delete.status_code in (400, 403, 409)
        finally:
            # Clean up temporary membership, storage objects, and restore original quote_prefix
            http.delete(
                f"{base_url}/rest/v1/company_members",
                params={"company_id": f"eq.{company_a_id}", "user_id": f"eq.{user_b_id}"},
                headers=_rest_headers(settings, token_a),
            )
            http.request(
                "DELETE",
                f"{base_url}/storage/v1/object/company-assets",
                headers=_rest_headers(settings, token_a),
                json={"prefixes": [logo_a_path, admin_logo_path]},
            )
            api_client.patch(
                "/api/v1/companies/current",
                headers={
                    "Authorization": f"Bearer {token_a}",
                    "X-Company-ID": company_a_id,
                },
                json={"quote_prefix": original_company_a.get("quote_prefix", "E2P-")},
            )


def _unassigned_skip_reason() -> str | None:
    get_settings.cache_clear()
    settings = get_settings()
    e2e_env = _load_e2e_env()
    if not settings.is_supabase_configured:
        return "Supabase settings not configured in backend/.env."
    if not (
        e2e_env.get("E2E_UNASSIGNED_USER_EMAIL")
        and e2e_env.get("E2E_UNASSIGNED_USER_PASSWORD")
    ):
        return (
            "Optional unassigned user E2E_UNASSIGNED_USER_EMAIL / "
            "E2E_UNASSIGNED_USER_PASSWORD not configured in frontend/.env.e2e."
        )
    return None


@pytest.mark.live_supabase
@pytest.mark.skipif(
    _unassigned_skip_reason() is not None,
    reason=_unassigned_skip_reason() or "",
)
def test_live_authenticated_user_without_company_membership_is_blocked_from_tenant_routes() -> None:
    get_settings.cache_clear()
    settings = get_settings()
    e2e_env = _load_e2e_env()
    app = create_app(settings=settings)
    api_client = TestClient(app)

    with httpx2.Client(
        timeout=60.0,
        transport=httpx2.HTTPTransport(retries=2),
    ) as http:
        token_c, _ = _supabase_sign_in(
            http,
            settings,
            e2e_env["E2E_UNASSIGNED_USER_EMAIL"],
            e2e_env["E2E_UNASSIGNED_USER_PASSWORD"],
        )

    me_resp = api_client.get(
        "/api/v1/auth/me",
        headers={"Authorization": f"Bearer {token_c}"},
    )
    assert me_resp.status_code == 200
    assert me_resp.json()["memberships"] == []

    current_resp = api_client.get(
        "/api/v1/companies/current",
        headers={"Authorization": f"Bearer {token_c}"},
    )
    assert current_resp.status_code == 403
