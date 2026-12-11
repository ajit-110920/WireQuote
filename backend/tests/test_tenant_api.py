"""Integration tests for auth, multi-tenant isolation, and role-based endpoints."""

from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from typing import Any
from uuid import UUID, uuid4

from cryptography.hazmat.primitives.asymmetric import ec
from fastapi.testclient import TestClient
import jwt
import pytest

from app.core.config import Settings
from app.core.security import SupabaseJWTVerifier, get_jwt_verifier
from app.main import create_app
from app.services.supabase_rest import get_supabase_rest_client


class FakeJWKClient:
    """In-memory JWKS client returning a test EC public key."""

    def __init__(self, public_key: ec.EllipticCurvePublicKey) -> None:
        self._public_key = public_key

    def get_signing_key_from_jwt(self, _token: str) -> SimpleNamespace:
        return SimpleNamespace(key=self._public_key)


class FakeSupabaseRestClient:
    """In-memory RLS-aware simulation of Supabase REST/RPC for API testing."""

    def __init__(self) -> None:
        self.profiles: dict[UUID, dict[str, Any]] = {}
        self.companies: dict[UUID, dict[str, Any]] = {}
        self.memberships: list[dict[str, Any]] = []
        self.tokens_seen: list[str] = []

    def seed_user(self, user_id: UUID, email: str, full_name: str) -> None:
        now = datetime.now(timezone.utc).isoformat()
        self.profiles[user_id] = {
            "id": str(user_id),
            "email": email,
            "full_name": full_name,
            "created_at": now,
            "updated_at": now,
        }

    def seed_company(self, name: str, owner_id: UUID) -> UUID:
        company_id = uuid4()
        now = datetime.now(timezone.utc).isoformat()
        self.companies[company_id] = {
            "id": str(company_id),
            "name": name,
            "slug": None,
            "email": None,
            "phone": None,
            "address": None,
            "website": None,
            "tax_id": None,
            "currency_code": "USD",
            "default_tax_rate": 0.0,
            "quote_prefix": "WQ-",
            "terms_and_conditions": None,
            "logo_path": None,
            "created_by": str(owner_id),
            "created_at": now,
            "updated_at": now,
        }
        self.memberships.append(
            {
                "id": str(uuid4()),
                "company_id": str(company_id),
                "user_id": str(owner_id),
                "role": "owner",
                "is_active": True,
                "created_at": now,
            }
        )
        return company_id

    def add_membership(self, company_id: UUID, user_id: UUID, role: str) -> None:
        self.memberships.append(
            {
                "id": str(uuid4()),
                "company_id": str(company_id),
                "user_id": str(user_id),
                "role": role,
                "is_active": True,
                "created_at": datetime.now(timezone.utc).isoformat(),
            }
        )

    @staticmethod
    def _sub_from_token(access_token: str) -> str:
        payload = jwt.decode(access_token, options={"verify_signature": False})
        return str(payload["sub"])

    async def get_profile(self, user_id: UUID, access_token: str) -> dict[str, Any] | None:
        self.tokens_seen.append(access_token)
        caller = self._sub_from_token(access_token)
        if caller != str(user_id):
            return None
        return self.profiles.get(user_id)

    async def list_user_memberships(
        self, user_id: UUID, access_token: str
    ) -> list[dict[str, Any]]:
        self.tokens_seen.append(access_token)
        caller = self._sub_from_token(access_token)
        results: list[dict[str, Any]] = []
        for membership in self.memberships:
            if (
                membership["user_id"] == caller
                and membership["user_id"] == str(user_id)
                and membership["is_active"]
            ):
                company = self.companies.get(UUID(membership["company_id"]))
                results.append({**membership, "companies": company})
        return results

    async def get_membership(
        self, company_id: UUID, user_id: UUID, access_token: str
    ) -> dict[str, Any] | None:
        self.tokens_seen.append(access_token)
        caller = self._sub_from_token(access_token)
        for membership in self.memberships:
            if (
                membership["company_id"] == str(company_id)
                and membership["user_id"] == caller
                and membership["user_id"] == str(user_id)
                and membership["is_active"]
            ):
                return membership
        return None

    async def create_company_with_owner(
        self, payload: dict[str, Any], access_token: str
    ) -> dict[str, Any]:
        self.tokens_seen.append(access_token)
        caller = UUID(self._sub_from_token(access_token))
        company_id = uuid4()
        now = datetime.now(timezone.utc).isoformat()
        company = {
            "id": str(company_id),
            "name": payload["p_name"],
            "slug": None,
            "email": payload.get("p_email"),
            "phone": payload.get("p_phone"),
            "address": payload.get("p_address"),
            "website": payload.get("p_website"),
            "tax_id": payload.get("p_tax_id"),
            "currency_code": payload.get("p_currency_code", "USD"),
            "default_tax_rate": payload.get("p_default_tax_rate", 0.0),
            "quote_prefix": payload.get("p_quote_prefix", "WQ-"),
            "terms_and_conditions": payload.get("p_terms_and_conditions"),
            "logo_path": None,
            "created_by": str(caller),
            "created_at": now,
            "updated_at": now,
        }
        self.companies[company_id] = company
        self.add_membership(company_id, caller, "owner")
        return company

    async def get_company(
        self, company_id: UUID, access_token: str
    ) -> dict[str, Any] | None:
        membership = await self.get_membership(
            company_id=company_id,
            user_id=UUID(self._sub_from_token(access_token)),
            access_token=access_token,
        )
        if not membership:
            return None
        return self.companies.get(company_id)

    async def update_company(
        self, company_id: UUID, updates: dict[str, Any], access_token: str
    ) -> dict[str, Any]:
        membership = await self.get_membership(
            company_id=company_id,
            user_id=UUID(self._sub_from_token(access_token)),
            access_token=access_token,
        )
        assert membership and membership["role"] in {"owner", "admin"}
        company = self.companies[company_id]
        company.update(updates)
        company["updated_at"] = datetime.now(timezone.utc).isoformat()
        return company


@pytest.fixture()
def api_harness() -> dict[str, Any]:
    private_key = ec.generate_private_key(ec.SECP256R1())
    settings = Settings(
        _env_file=None,
        supabase_url="https://demo.supabase.co",
        supabase_publishable_key="sb_publishable_demo",
    )
    verifier = SupabaseJWTVerifier(
        settings=settings,
        jwk_client=FakeJWKClient(private_key.public_key()),  # type: ignore[arg-type]
    )
    fake_supabase = FakeSupabaseRestClient()
    app = create_app(settings=settings)
    app.dependency_overrides[get_jwt_verifier] = lambda: verifier
    app.dependency_overrides[get_supabase_rest_client] = lambda: fake_supabase

    user_a = uuid4()
    user_b = uuid4()
    admin_a = uuid4()
    estimator_a = uuid4()
    viewer_a = uuid4()
    no_company_user = uuid4()

    fake_supabase.seed_user(user_a, "owner-a@example.com", "Owner Alpha")
    fake_supabase.seed_user(user_b, "owner-b@example.com", "Owner Beta")
    fake_supabase.seed_user(admin_a, "admin-a@example.com", "Admin Alpha")
    fake_supabase.seed_user(estimator_a, "estimator-a@example.com", "Estimator Alpha")
    fake_supabase.seed_user(viewer_a, "viewer-a@example.com", "Viewer Alpha")
    fake_supabase.seed_user(no_company_user, "new-user@example.com", "New Contractor")

    company_a = fake_supabase.seed_company("Alpha Electrical", user_a)
    company_b = fake_supabase.seed_company("Beta Wiring", user_b)
    fake_supabase.add_membership(company_a, admin_a, "admin")
    fake_supabase.add_membership(company_a, estimator_a, "estimator")
    fake_supabase.add_membership(company_a, viewer_a, "viewer")

    def sign_token(user_id: UUID, email: str, exp_seconds: int = 300) -> str:
        now = datetime.now(timezone.utc)
        return jwt.encode(
            {
                "sub": str(user_id),
                "email": email,
                "role": "authenticated",
                "aud": "authenticated",
                "iss": "https://demo.supabase.co/auth/v1",
                "iat": int(now.timestamp()),
                "exp": int((now + timedelta(seconds=exp_seconds)).timestamp()),
            },
            private_key,
            algorithm="ES256",
            headers={"kid": "test-kid"},
        )

    return {
        "client": TestClient(app),
        "supabase": fake_supabase,
        "user_a": user_a,
        "user_b": user_b,
        "admin_a": admin_a,
        "estimator_a": estimator_a,
        "viewer_a": viewer_a,
        "no_company_user": no_company_user,
        "company_a": company_a,
        "company_b": company_b,
        "sign_token": sign_token,
    }


def test_missing_or_invalid_tokens_return_401(api_harness: dict[str, Any]) -> None:
    client: TestClient = api_harness["client"]

    for method, path in [
        ("GET", "/api/v1/auth/me"),
        ("POST", "/api/v1/companies"),
        ("GET", "/api/v1/companies/current"),
        ("PATCH", "/api/v1/companies/current"),
    ]:
        response = client.request(method, path)
        assert response.status_code == 401

    expired_token = api_harness["sign_token"](
        api_harness["user_a"], "owner-a@example.com", exp_seconds=-30
    )
    assert (
        client.get(
            "/api/v1/auth/me",
            headers={"Authorization": f"Bearer {expired_token}"},
        ).status_code
        == 401
    )
    assert (
        client.get(
            "/api/v1/auth/me",
            headers={"Authorization": "Bearer invalid.jwt.token"},
        ).status_code
        == 401
    )


def test_auth_me_returns_user_and_forwards_jwt(api_harness: dict[str, Any]) -> None:
    client: TestClient = api_harness["client"]
    token_a = api_harness["sign_token"](api_harness["user_a"], "owner-a@example.com")

    response = client.get(
        "/api/v1/auth/me",
        headers={"Authorization": f"Bearer {token_a}"},
    )

    assert response.status_code == 200
    body = response.json()
    assert body["user_id"] == str(api_harness["user_a"])
    assert body["email"] == "owner-a@example.com"
    assert len(body["memberships"]) == 1
    assert body["memberships"][0]["company"]["name"] == "Alpha Electrical"
    assert token_a in api_harness["supabase"].tokens_seen


def test_onboarding_creates_company_and_owner_membership(
    api_harness: dict[str, Any],
) -> None:
    client: TestClient = api_harness["client"]
    token = api_harness["sign_token"](
        api_harness["no_company_user"], "new-user@example.com"
    )

    response = client.post(
        "/api/v1/companies",
        headers={"Authorization": f"Bearer {token}"},
        json={
            "name": "Gamma Power Solutions",
            "currency_code": "aud",
            "default_tax_rate": 10.0,
            "quote_prefix": "GP-",
        },
    )

    assert response.status_code == 201
    body = response.json()
    assert body["name"] == "Gamma Power Solutions"
    assert body["currency_code"] == "AUD"
    assert body["current_role"] == "owner"

    me_response = client.get(
        "/api/v1/auth/me",
        headers={"Authorization": f"Bearer {token}"},
    )
    assert me_response.status_code == 200
    assert len(me_response.json()["memberships"]) == 1


def test_cross_tenant_company_access_is_blocked(api_harness: dict[str, Any]) -> None:
    client: TestClient = api_harness["client"]
    token_a = api_harness["sign_token"](api_harness["user_a"], "owner-a@example.com")
    company_b = str(api_harness["company_b"])

    get_resp = client.get(
        "/api/v1/companies/current",
        headers={
            "Authorization": f"Bearer {token_a}",
            "X-Company-ID": company_b,
        },
    )
    assert get_resp.status_code == 403

    patch_resp = client.patch(
        "/api/v1/companies/current",
        headers={
            "Authorization": f"Bearer {token_a}",
            "X-Company-ID": company_b,
        },
        json={"name": "Hijacked Name"},
    )
    assert patch_resp.status_code == 403


def test_unauthorized_role_cannot_update_company_profile(
    api_harness: dict[str, Any],
) -> None:
    client: TestClient = api_harness["client"]
    admin_token = api_harness["sign_token"](
        api_harness["admin_a"], "admin-a@example.com"
    )
    estimator_token = api_harness["sign_token"](
        api_harness["estimator_a"], "estimator-a@example.com"
    )
    viewer_token = api_harness["sign_token"](
        api_harness["viewer_a"], "viewer-a@example.com"
    )
    company_a = str(api_harness["company_a"])

    # Admin can read and update active company
    assert (
        client.get(
            "/api/v1/companies/current",
            headers={"Authorization": f"Bearer {admin_token}", "X-Company-ID": company_a},
        ).status_code
        == 200
    )
    assert (
        client.patch(
            "/api/v1/companies/current",
            headers={"Authorization": f"Bearer {admin_token}", "X-Company-ID": company_a},
            json={"quote_prefix": "ADM-"},
        ).status_code
        == 200
    )

    # Estimator and viewer can read active company, but cannot update
    for role_name, token in [("estimator", estimator_token), ("viewer", viewer_token)]:
        read_resp = client.get(
            "/api/v1/companies/current",
            headers={
                "Authorization": f"Bearer {token}",
                "X-Company-ID": company_a,
            },
        )
        assert read_resp.status_code == 200
        assert read_resp.json()["current_role"] == role_name

        patch_resp = client.patch(
            "/api/v1/companies/current",
            headers={
                "Authorization": f"Bearer {token}",
                "X-Company-ID": company_a,
            },
            json={"name": f"Unauthorized Rename by {role_name}"},
        )
        assert patch_resp.status_code == 403


def test_owner_can_update_company_and_logo_path_is_tenant_scoped(
    api_harness: dict[str, Any],
) -> None:
    client: TestClient = api_harness["client"]
    token_a = api_harness["sign_token"](api_harness["user_a"], "owner-a@example.com")
    company_a = str(api_harness["company_a"])
    company_b = str(api_harness["company_b"])

    # Reject cross-tenant or traversal logo_path
    bad_logo = client.patch(
        "/api/v1/companies/current",
        headers={"Authorization": f"Bearer {token_a}", "X-Company-ID": company_a},
        json={"logo_path": f"{company_b}/logo/stolen.png"},
    )
    assert bad_logo.status_code == 400

    traversal_logo = client.patch(
        "/api/v1/companies/current",
        headers={"Authorization": f"Bearer {token_a}", "X-Company-ID": company_a},
        json={"logo_path": f"{company_a}/logo/../other.png"},
    )
    assert traversal_logo.status_code == 400

    empty_patch = client.patch(
        "/api/v1/companies/current",
        headers={"Authorization": f"Bearer {token_a}", "X-Company-ID": company_a},
        json={},
    )
    assert empty_patch.status_code == 400

    # Valid update succeeds
    ok_resp = client.patch(
        "/api/v1/companies/current",
        headers={"Authorization": f"Bearer {token_a}", "X-Company-ID": company_a},
        json={
            "name": "Alpha Electrical Pty Ltd",
            "quote_prefix": "AE-",
            "logo_path": f"{company_a}/logo/brand.png",
        },
    )
    assert ok_resp.status_code == 200
    body = ok_resp.json()
    assert body["name"] == "Alpha Electrical Pty Ltd"
    assert body["quote_prefix"] == "AE-"
    assert body["logo_path"] == f"{company_a}/logo/brand.png"


def test_tenant_header_validation_and_multi_company_requirement(
    api_harness: dict[str, Any],
) -> None:
    client: TestClient = api_harness["client"]
    token_a = api_harness["sign_token"](api_harness["user_a"], "owner-a@example.com")
    no_co_token = api_harness["sign_token"](
        api_harness["no_company_user"], "new-user@example.com"
    )

    # Malformed X-Company-ID -> 400
    assert (
        client.get(
            "/api/v1/companies/current",
            headers={
                "Authorization": f"Bearer {token_a}",
                "X-Company-ID": "not-a-uuid",
            },
        ).status_code
        == 400
    )

    # User with zero companies -> 403
    assert (
        client.get(
            "/api/v1/companies/current",
            headers={"Authorization": f"Bearer {no_co_token}"},
        ).status_code
        == 403
    )

    # User belonging to multiple companies must specify X-Company-ID -> 400
    client.post(
        "/api/v1/companies",
        headers={"Authorization": f"Bearer {token_a}"},
        json={"name": "Alpha Second Division"},
    )
    assert (
        client.get(
            "/api/v1/companies/current",
            headers={"Authorization": f"Bearer {token_a}"},
        ).status_code
        == 400
    )


def test_phase1_health_endpoints_remain_public(api_harness: dict[str, Any]) -> None:
    client: TestClient = api_harness["client"]

    assert client.get("/health").status_code == 200
    assert client.get("/api/v1/health").status_code == 200
