"""Unit and API integration tests for multi-tenant customer management."""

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
from app.services.supabase_rest import (
    get_supabase_rest_client,
    sanitize_postgrest_search,
)


class FakeJWKClient:
    """In-memory JWKS client returning a test EC public key."""

    def __init__(self, public_key: ec.EllipticCurvePublicKey) -> None:
        self._public_key = public_key

    def get_signing_key_from_jwt(self, _token: str) -> SimpleNamespace:
        return SimpleNamespace(key=self._public_key)


class FakeCustomerSupabaseClient:
    """In-memory RLS-aware simulation for company memberships and customers."""

    def __init__(self) -> None:
        self.memberships: list[dict[str, Any]] = []
        self.customers: dict[UUID, dict[str, Any]] = {}

    def add_membership(self, company_id: UUID, user_id: UUID, role: str) -> None:
        self.memberships.append(
            {
                "id": str(uuid4()),
                "company_id": str(company_id),
                "user_id": str(user_id),
                "role": role,
                "is_active": True,
            }
        )

    @staticmethod
    def _sub(token: str) -> str:
        payload = jwt.decode(token, options={"verify_signature": False})
        return str(payload["sub"])

    async def get_membership(
        self, company_id: UUID, user_id: UUID, access_token: str
    ) -> dict[str, Any] | None:
        caller = self._sub(access_token)
        for m in self.memberships:
            if (
                m["company_id"] == str(company_id)
                and m["user_id"] == caller
                and m["user_id"] == str(user_id)
                and m["is_active"]
            ):
                return m
        return None

    async def list_user_memberships(
        self, user_id: UUID, access_token: str
    ) -> list[dict[str, Any]]:
        caller = self._sub(access_token)
        return [
            m
            for m in self.memberships
            if m["user_id"] == caller and m["user_id"] == str(user_id) and m["is_active"]
        ]

    async def list_customers(
        self,
        company_id: UUID,
        access_token: str,
        *,
        page: int = 1,
        page_size: int = 20,
        search: str | None = None,
        status_filter: str = "active",
        customer_type: str | None = None,
        sort_by: str = "name",
        sort_dir: str = "asc",
    ) -> tuple[list[dict[str, Any]], int]:
        membership = await self.get_membership(
            company_id, UUID(self._sub(access_token)), access_token
        )
        if not membership:
            return [], 0

        rows = [
            c
            for c in self.customers.values()
            if c["company_id"] == str(company_id)
        ]

        if status_filter == "active":
            rows = [r for r in rows if r["is_active"] is True]
        elif status_filter == "archived":
            rows = [r for r in rows if r["is_active"] is False]

        if customer_type in {"individual", "business"}:
            rows = [r for r in rows if r["customer_type"] == customer_type]

        if search:
            term = sanitize_postgrest_search(search).lower()
            if term:
                rows = [
                    r
                    for r in rows
                    if any(
                        term in str(r.get(field) or "").lower()
                        for field in ("name", "business_name", "email", "phone")
                    )
                ]

        reverse = sort_dir == "desc"
        rows.sort(key=lambda r: (str(r.get(sort_by) or "").lower(), str(r["id"])), reverse=reverse)
        total = len(rows)
        start = (page - 1) * page_size
        return rows[start : start + page_size], total

    async def get_customer(
        self, company_id: UUID, customer_id: UUID, access_token: str
    ) -> dict[str, Any] | None:
        membership = await self.get_membership(
            company_id, UUID(self._sub(access_token)), access_token
        )
        if not membership:
            return None
        row = self.customers.get(customer_id)
        if not row or row["company_id"] != str(company_id):
            return None
        return row

    async def create_customer(
        self, payload: dict[str, Any], access_token: str
    ) -> dict[str, Any]:
        del access_token
        cid = uuid4()
        now = datetime.now(timezone.utc).isoformat()
        record = {
            "id": str(cid),
            **payload,
            "created_at": now,
            "updated_at": now,
        }
        self.customers[cid] = record
        return record

    async def update_customer(
        self,
        company_id: UUID,
        customer_id: UUID,
        updates: dict[str, Any],
        access_token: str,
    ) -> dict[str, Any] | None:
        del access_token
        row = self.customers.get(customer_id)
        if not row or row["company_id"] != str(company_id):
            return None
        row.update(updates)
        row["updated_at"] = datetime.now(timezone.utc).isoformat()
        return row


@pytest.fixture()
def customer_harness() -> dict[str, Any]:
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
    fake_supabase = FakeCustomerSupabaseClient()
    app = create_app(settings=settings)
    app.dependency_overrides[get_jwt_verifier] = lambda: verifier
    app.dependency_overrides[get_supabase_rest_client] = lambda: fake_supabase

    company_a = uuid4()
    company_b = uuid4()

    owner_a = uuid4()
    admin_a = uuid4()
    estimator_a = uuid4()
    viewer_a = uuid4()
    owner_b = uuid4()
    no_company = uuid4()

    fake_supabase.add_membership(company_a, owner_a, "owner")
    fake_supabase.add_membership(company_a, admin_a, "admin")
    fake_supabase.add_membership(company_a, estimator_a, "estimator")
    fake_supabase.add_membership(company_a, viewer_a, "viewer")
    fake_supabase.add_membership(company_b, owner_b, "owner")

    def sign(user_id: UUID, exp_seconds: int = 300) -> str:
        now = datetime.now(timezone.utc)
        return jwt.encode(
            {
                "sub": str(user_id),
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
        "company_a": company_a,
        "company_b": company_b,
        "owner_a": owner_a,
        "admin_a": admin_a,
        "estimator_a": estimator_a,
        "viewer_a": viewer_a,
        "owner_b": owner_b,
        "no_company": no_company,
        "sign": sign,
    }


def test_sanitize_postgrest_search_strips_filter_delimiters() -> None:
    assert sanitize_postgrest_search("  Volt(Tech), *100%_test\\ ") == r"Volt Tech 100\%\_test"
    assert sanitize_postgrest_search("(),*\\") == ""


def test_customer_creation_validation_defaults_and_duplicates_allowed(
    customer_harness: dict[str, Any],
) -> None:
    client: TestClient = customer_harness["client"]
    token = customer_harness["sign"](customer_harness["owner_a"])
    company_a = str(customer_harness["company_a"])
    company_b = str(customer_harness["company_b"])
    headers = {"Authorization": f"Bearer {token}", "X-Company-ID": company_a}

    # Minimal individual customer defaults country to India
    resp1 = client.post(
        "/api/v1/customers",
        headers=headers,
        json={"name": "Rohan Sharma", "phone": "+91 98765 43210"},
    )
    assert resp1.status_code == 201
    body1 = resp1.json()
    assert body1["customer_type"] == "individual"
    assert body1["country"] == "India"
    assert body1["company_id"] == company_a
    assert body1["created_by"] == str(customer_harness["owner_a"])
    assert body1["is_active"] is True

    # Duplicate customer name and phone number are allowed
    resp2 = client.post(
        "/api/v1/customers",
        headers=headers,
        json={"name": "Rohan Sharma", "phone": "+91 98765 43210"},
    )
    assert resp2.status_code == 201
    assert resp2.json()["id"] != body1["id"]

    # Blank name rejected
    assert (
        client.post(
            "/api/v1/customers",
            headers=headers,
            json={"name": "   "},
        ).status_code
        == 422
    )

    # Invalid email rejected
    assert (
        client.post(
            "/api/v1/customers",
            headers=headers,
            json={"name": "Bad Email", "email": "not-an-email"},
        ).status_code
        == 422
    )

    # Attempting to spoof company_id or created_by in body is rejected
    assert (
        client.post(
            "/api/v1/customers",
            headers=headers,
            json={"name": "Spoof Co", "company_id": company_b},
        ).status_code
        == 422
    )


def test_customer_search_filtering_sorting_and_pagination(
    customer_harness: dict[str, Any],
) -> None:
    client: TestClient = customer_harness["client"]
    owner_token = customer_harness["sign"](customer_harness["owner_a"])
    company_a = str(customer_harness["company_a"])
    headers = {"Authorization": f"Bearer {owner_token}", "X-Company-ID": company_a}

    c1 = client.post(
        "/api/v1/customers",
        headers=headers,
        json={
            "customer_type": "business",
            "name": "Apex Builders",
            "business_name": "Apex Infrastructure Pvt Ltd",
            "email": "projects@apex.in",
            "phone": "9900112233",
        },
    ).json()
    c2 = client.post(
        "/api/v1/customers",
        headers=headers,
        json={
            "customer_type": "individual",
            "name": "Bala Krishnan",
            "email": "bala@home.in",
            "phone": "8800112233",
        },
    ).json()
    client.post(
        "/api/v1/customers",
        headers=headers,
        json={"customer_type": "business", "name": "Zenith Tech Park"},
    )

    # Archive Bala
    assert client.post(f"/api/v1/customers/{c2['id']}/archive", headers=headers).status_code == 200

    # Active list paginated (2 active: Apex, Zenith)
    page1 = client.get(
        "/api/v1/customers?page=1&page_size=1&sort_by=name&sort_dir=asc",
        headers=headers,
    )
    assert page1.status_code == 200
    assert page1.json()["total"] == 2
    assert page1.json()["total_pages"] == 2
    assert page1.json()["items"][0]["name"] == "Apex Builders"

    page2 = client.get(
        "/api/v1/customers?page=2&page_size=1&sort_by=name&sort_dir=asc",
        headers=headers,
    )
    assert page2.status_code == 200
    assert page2.json()["items"][0]["name"] == "Zenith Tech Park"

    # Search by business name / phone / email
    by_biz = client.get("/api/v1/customers?search=Infrastructure", headers=headers)
    assert by_biz.status_code == 200
    assert len(by_biz.json()["items"]) == 1
    assert by_biz.json()["items"][0]["id"] == c1["id"]

    # Archived status filter
    archived = client.get("/api/v1/customers?status=archived", headers=headers)
    assert archived.status_code == 200
    assert archived.json()["total"] == 1
    assert archived.json()["items"][0]["id"] == c2["id"]

    # Restore Bala
    restored = client.post(f"/api/v1/customers/{c2['id']}/restore", headers=headers)
    assert restored.status_code == 200
    assert restored.json()["is_active"] is True


def test_customer_rbac_permissions_across_all_four_roles(
    customer_harness: dict[str, Any],
) -> None:
    client: TestClient = customer_harness["client"]
    company_a = str(customer_harness["company_a"])
    owner_headers = {
        "Authorization": f"Bearer {customer_harness['sign'](customer_harness['owner_a'])}",
        "X-Company-ID": company_a,
    }
    admin_headers = {
        "Authorization": f"Bearer {customer_harness['sign'](customer_harness['admin_a'])}",
        "X-Company-ID": company_a,
    }
    estimator_headers = {
        "Authorization": f"Bearer {customer_harness['sign'](customer_harness['estimator_a'])}",
        "X-Company-ID": company_a,
    }
    viewer_headers = {
        "Authorization": f"Bearer {customer_harness['sign'](customer_harness['viewer_a'])}",
        "X-Company-ID": company_a,
    }

    # Estimator can create and update, CANNOT archive or restore
    est_create = client.post(
        "/api/v1/customers",
        headers=estimator_headers,
        json={"name": "Metro Switchgear Client"},
    )
    assert est_create.status_code == 201
    cid = est_create.json()["id"]

    assert (
        client.patch(
            f"/api/v1/customers/{cid}",
            headers=estimator_headers,
            json={"city": "Bengaluru"},
        ).status_code
        == 200
    )
    assert (
        client.post(f"/api/v1/customers/{cid}/archive", headers=estimator_headers).status_code
        == 403
    )
    assert (
        client.post(f"/api/v1/customers/{cid}/restore", headers=estimator_headers).status_code
        == 403
    )
    # Estimator cannot smuggle is_active in PATCH
    assert (
        client.patch(
            f"/api/v1/customers/{cid}",
            headers=estimator_headers,
            json={"is_active": False},
        ).status_code
        == 422
    )

    # Viewer can list and read, CANNOT create, update, archive, or restore
    assert client.get("/api/v1/customers", headers=viewer_headers).status_code == 200
    assert client.get(f"/api/v1/customers/{cid}", headers=viewer_headers).status_code == 200
    assert (
        client.post("/api/v1/customers", headers=viewer_headers, json={"name": "No"}).status_code
        == 403
    )
    assert (
        client.patch(
            f"/api/v1/customers/{cid}", headers=viewer_headers, json={"city": "Pune"}
        ).status_code
        == 403
    )
    assert (
        client.post(f"/api/v1/customers/{cid}/archive", headers=viewer_headers).status_code
        == 403
    )

    # Admin and Owner can archive and restore
    assert (
        client.post(f"/api/v1/customers/{cid}/archive", headers=admin_headers).status_code
        == 200
    )
    assert (
        client.post(f"/api/v1/customers/{cid}/restore", headers=owner_headers).status_code
        == 200
    )


def test_customer_cross_tenant_isolation_and_auth_guards(
    customer_harness: dict[str, Any],
) -> None:
    client: TestClient = customer_harness["client"]
    company_a = str(customer_harness["company_a"])
    company_b = str(customer_harness["company_b"])
    owner_a_headers = {
        "Authorization": f"Bearer {customer_harness['sign'](customer_harness['owner_a'])}",
        "X-Company-ID": company_a,
    }
    owner_b_headers_co_b = {
        "Authorization": f"Bearer {customer_harness['sign'](customer_harness['owner_b'])}",
        "X-Company-ID": company_b,
    }
    owner_b_headers_spoof_a = {
        "Authorization": f"Bearer {customer_harness['sign'](customer_harness['owner_b'])}",
        "X-Company-ID": company_a,
    }
    no_co_headers = {
        "Authorization": f"Bearer {customer_harness['sign'](customer_harness['no_company'])}",
    }

    created = client.post(
        "/api/v1/customers",
        headers=owner_a_headers,
        json={"name": "Tenant A Private Customer"},
    ).json()
    cid = created["id"]

    # Missing / invalid / expired JWT -> 401
    assert client.get("/api/v1/customers").status_code == 401
    assert (
        client.get("/api/v1/customers", headers={"Authorization": "Bearer bad.jwt"}).status_code
        == 401
    )
    expired = customer_harness["sign"](customer_harness["owner_a"], exp_seconds=-30)
    assert (
        client.get(
            "/api/v1/customers",
            headers={"Authorization": f"Bearer {expired}", "X-Company-ID": company_a},
        ).status_code
        == 401
    )

    # Valid user without company -> 403
    assert client.get("/api/v1/customers", headers=no_co_headers).status_code == 403

    # Owner B spoofing X-Company-ID=company_a -> 403
    assert client.get("/api/v1/customers", headers=owner_b_headers_spoof_a).status_code == 403
    assert (
        client.post(
            "/api/v1/customers",
            headers=owner_b_headers_spoof_a,
            json={"name": "Cross Tenant"},
        ).status_code
        == 403
    )

    # Owner B querying Company A customer_id under Company B -> 404 (not found / isolated)
    assert client.get(f"/api/v1/customers/{cid}", headers=owner_b_headers_co_b).status_code == 404
    assert (
        client.patch(
            f"/api/v1/customers/{cid}",
            headers=owner_b_headers_co_b,
            json={"name": "Tampered"},
        ).status_code
        == 404
    )
    assert (
        client.post(
            f"/api/v1/customers/{cid}/archive", headers=owner_b_headers_co_b
        ).status_code
        == 404
    )
