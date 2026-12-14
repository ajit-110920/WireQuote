"""Unit and API tests for multi-tenant Labour & Service catalogue, RBAC, and Excel workflows."""

import asyncio
from datetime import datetime, timezone
from decimal import Decimal
from io import BytesIO
from types import SimpleNamespace
from typing import Any
from uuid import UUID, uuid4
import zipfile

from cryptography.hazmat.primitives.asymmetric import ec
from fastapi import HTTPException, status
from fastapi.testclient import TestClient
import httpx2
import jwt
from openpyxl import Workbook, load_workbook

from app.core.config import Settings
from app.core.security import SupabaseJWTVerifier, get_jwt_verifier
from app.main import create_app
from app.services.excel_common import sanitize_excel_text
from app.services.supabase_rest import SupabaseRestClient, get_supabase_rest_client


class FakeJWKClient:
    """In-memory JWKS client returning a test EC public key."""

    def __init__(self, public_key: ec.EllipticCurvePublicKey) -> None:
        self._public_key = public_key

    def get_signing_key_from_jwt(self, _token: str) -> SimpleNamespace:
        return SimpleNamespace(key=self._public_key)


class FakeServiceSupabaseClient:
    """In-memory RLS-aware simulation of services, service_categories, shared material_units, and service_costs."""

    def __init__(self) -> None:
        self.memberships: list[dict[str, Any]] = []
        self.service_categories: dict[UUID, dict[str, Any]] = {}
        self.units: dict[UUID, dict[str, Any]] = {}
        self.services: dict[UUID, dict[str, Any]] = {}
        self.costs: dict[UUID, dict[str, Any]] = {}

    def add_membership(self, company_id: UUID, user_id: UUID, role: str) -> None:
        self.memberships.append(
            {
                "company_id": str(company_id),
                "user_id": str(user_id),
                "role": role,
                "is_active": True,
            }
        )

    def _decode_user(self, access_token: str) -> UUID:
        claims = jwt.decode(access_token, options={"verify_signature": False})
        return UUID(str(claims["sub"]))

    def _require_role(self, company_id: UUID, access_token: str, allowed: set[str]) -> tuple[UUID, str]:
        user_id = self._decode_user(access_token)
        for m in self.memberships:
            if m["company_id"] == str(company_id) and m["user_id"] == str(user_id) and m["is_active"]:
                if m["role"] in allowed:
                    return user_id, str(m["role"])
                break
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Insufficient permissions.")

    async def get_membership(self, company_id: UUID, user_id: UUID, access_token: str) -> dict[str, Any] | None:
        caller_id = self._decode_user(access_token)
        if caller_id != user_id:
            return None
        for m in self.memberships:
            if m["company_id"] == str(company_id) and m["user_id"] == str(user_id) and m["is_active"]:
                return m
        return None

    async def list_service_categories(
        self, company_id: UUID, access_token: str, *, status_filter: str = "active"
    ) -> list[dict[str, Any]]:
        self._require_role(company_id, access_token, {"owner", "admin", "estimator", "viewer"})
        rows = [c for c in self.service_categories.values() if c["company_id"] == str(company_id)]
        if status_filter == "active":
            rows = [c for c in rows if c["is_active"]]
        elif status_filter == "archived":
            rows = [c for c in rows if not c["is_active"]]
        return sorted(rows, key=lambda r: str(r["name"]).lower())

    async def create_service_category(self, payload: dict[str, Any], access_token: str) -> dict[str, Any]:
        company_id = UUID(str(payload["company_id"]))
        user_id, _ = self._require_role(company_id, access_token, {"owner", "admin", "estimator"})
        name_key = str(payload["name"]).strip().lower()
        for existing in self.service_categories.values():
            if existing["company_id"] == str(company_id) and str(existing["name"]).strip().lower() == name_key:
                raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Category already exists.")
        cat_id = uuid4()
        now = datetime.now(timezone.utc).isoformat()
        row = {
            "id": str(cat_id),
            "company_id": str(company_id),
            "name": str(payload["name"]).strip(),
            "description": payload.get("description"),
            "is_active": True,
            "created_by": str(user_id),
            "created_at": now,
            "updated_at": now,
        }
        self.service_categories[cat_id] = row
        return row

    async def update_service_category(
        self, company_id: UUID, category_id: UUID, updates: dict[str, Any], access_token: str
    ) -> dict[str, Any] | None:
        _, role = self._require_role(company_id, access_token, {"owner", "admin", "estimator"})
        row = self.service_categories.get(category_id)
        if not row or row["company_id"] != str(company_id):
            return None
        if "is_active" in updates and role not in {"owner", "admin"}:
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Only owners/admins can archive.")
        row.update(updates)
        row["updated_at"] = datetime.now(timezone.utc).isoformat()
        return row

    async def list_material_units(
        self, company_id: UUID, access_token: str, *, status_filter: str = "active"
    ) -> list[dict[str, Any]]:
        self._require_role(company_id, access_token, {"owner", "admin", "estimator", "viewer"})
        rows = [u for u in self.units.values() if u["company_id"] == str(company_id)]
        if status_filter == "active":
            rows = [u for u in rows if u["is_active"]]
        elif status_filter == "archived":
            rows = [u for u in rows if not u["is_active"]]
        return sorted(rows, key=lambda r: str(r["name"]).lower())

    async def create_material_unit(self, payload: dict[str, Any], access_token: str) -> dict[str, Any]:
        company_id = UUID(str(payload["company_id"]))
        user_id, _ = self._require_role(company_id, access_token, {"owner", "admin", "estimator"})
        unit_id = uuid4()
        now = datetime.now(timezone.utc).isoformat()
        row = {
            "id": str(unit_id),
            "company_id": str(company_id),
            "name": str(payload["name"]).strip(),
            "symbol": str(payload["symbol"]).strip(),
            "is_active": True,
            "created_by": str(user_id),
            "created_at": now,
            "updated_at": now,
        }
        self.units[unit_id] = row
        return row

    async def update_material_unit(
        self, company_id: UUID, unit_id: UUID, updates: dict[str, Any], access_token: str
    ) -> dict[str, Any] | None:
        _, role = self._require_role(company_id, access_token, {"owner", "admin", "estimator"})
        row = self.units.get(unit_id)
        if not row or row["company_id"] != str(company_id):
            return None
        if "is_active" in updates and role not in {"owner", "admin"}:
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Only owners/admins can archive.")
        row.update(updates)
        row["updated_at"] = datetime.now(timezone.utc).isoformat()
        return row

    async def bootstrap_service_defaults(self, company_id: UUID, access_token: str) -> dict[str, Any]:
        self._require_role(company_id, access_token, {"owner", "admin", "estimator"})
        cats_added = 0
        units_added = 0
        for name in ("Point Wiring & Cabling", "Switchgear & DB Installation", "Testing & Commissioning"):
            if not any(
                c["company_id"] == str(company_id) and str(c["name"]).lower() == name.lower()
                for c in self.service_categories.values()
            ):
                await self.create_service_category({"company_id": str(company_id), "name": name}, access_token)
                cats_added += 1
        for uname, sym in (("Point", "pt"), ("Hour", "hr"), ("Day", "day"), ("Job", "job")):
            if not any(
                u["company_id"] == str(company_id) and str(u["symbol"]).lower() == sym
                for u in self.units.values()
            ):
                await self.create_material_unit({"company_id": str(company_id), "name": uname, "symbol": sym}, access_token)
                units_added += 1
        return {"categories_added": cats_added, "units_added": units_added}

    def _enrich(self, srv: dict[str, Any], *, include_cost_price: bool) -> dict[str, Any]:
        cat_rel = None
        if srv.get("category_id"):
            c = self.service_categories.get(UUID(str(srv["category_id"])))
            if c:
                cat_rel = {"id": c["id"], "name": c["name"]}
        unit_rel = None
        if srv.get("unit_id"):
            u = self.units.get(UUID(str(srv["unit_id"])))
            if u:
                unit_rel = {"id": u["id"], "name": u["name"], "symbol": u["symbol"]}
        out = {
            **srv,
            "service_categories": cat_rel,
            "material_units": unit_rel,
        }
        if include_cost_price:
            cost_row = self.costs.get(UUID(str(srv["id"])))
            out["service_costs"] = {"cost_price": cost_row["cost_price"]} if cost_row else None
        return out

    async def list_services(
        self,
        company_id: UUID,
        access_token: str,
        *,
        page: int = 1,
        page_size: int = 20,
        search: str | None = None,
        category_id: UUID | None = None,
        status_filter: str = "active",
        sort_by: str = "name",
        sort_dir: str = "asc",
        include_cost_price: bool = False,
    ) -> tuple[list[dict[str, Any]], int]:
        _, role = self._require_role(company_id, access_token, {"owner", "admin", "estimator", "viewer"})
        allow_cost = include_cost_price and role in {"owner", "admin"}
        rows = [s for s in self.services.values() if s["company_id"] == str(company_id)]
        if status_filter == "active":
            rows = [s for s in rows if s["is_active"]]
        elif status_filter == "archived":
            rows = [s for s in rows if not s["is_active"]]
        if category_id is not None:
            rows = [s for s in rows if s.get("category_id") == str(category_id)]
        if search:
            term = search.strip().lower()
            rows = [
                s
                for s in rows
                if any(
                    term in str(s.get(f) or "").lower()
                    for f in ("name", "service_code", "description", "sac_code")
                )
            ]
        reverse = sort_dir == "desc"
        if sort_by == "selling_price":
            rows.sort(key=lambda r: Decimal(str(r.get("selling_price", "0.00"))), reverse=reverse)
        else:
            rows.sort(key=lambda r: str(r.get(sort_by) or "").lower(), reverse=reverse)
        total = len(rows)
        start = (page - 1) * page_size
        return [self._enrich(r, include_cost_price=allow_cost) for r in rows[start : start + page_size]], total

    async def list_all_services_for_company(
        self, company_id: UUID, access_token: str, *, include_cost_price: bool = False, status_filter: str = "all"
    ) -> list[dict[str, Any]]:
        rows, _ = await self.list_services(
            company_id, access_token, page=1, page_size=5000, status_filter=status_filter, include_cost_price=include_cost_price
        )
        return rows

    async def get_service(
        self, company_id: UUID, service_id: UUID, access_token: str, *, include_cost_price: bool = False
    ) -> dict[str, Any] | None:
        _, role = self._require_role(company_id, access_token, {"owner", "admin", "estimator", "viewer"})
        srv = self.services.get(service_id)
        if not srv or srv["company_id"] != str(company_id):
            return None
        return self._enrich(srv, include_cost_price=include_cost_price and role in {"owner", "admin"})

    async def create_service(
        self,
        payload: dict[str, Any],
        access_token: str,
        *,
        cost_price: str | None = None,
        include_cost_price: bool = False,
    ) -> dict[str, Any]:
        company_id = UUID(str(payload["company_id"]))
        user_id, role = self._require_role(company_id, access_token, {"owner", "admin", "estimator"})

        if payload.get("category_id"):
            cat = self.service_categories.get(UUID(str(payload["category_id"])))
            if not cat or cat["company_id"] != str(company_id):
                raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail="Cross-company category rejected.")
        if payload.get("unit_id"):
            unit = self.units.get(UUID(str(payload["unit_id"])))
            if not unit or unit["company_id"] != str(company_id):
                raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail="Cross-company unit rejected.")

        # Database-level unique checks: company_id + lower(service_code), company_id + lower(name)
        name_key = str(payload["name"]).strip().lower()
        code_val = payload.get("service_code")
        code_key = str(code_val).strip().lower() if code_val else None
        for existing in self.services.values():
            if existing["company_id"] != str(company_id):
                continue
            if code_key and existing.get("service_code") and str(existing["service_code"]).strip().lower() == code_key:
                raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Service code already exists.")
            if str(existing["name"]).strip().lower() == name_key:
                raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Service name already exists.")

        srv_id = uuid4()
        now = datetime.now(timezone.utc).isoformat()
        row = {
            "id": str(srv_id),
            "company_id": str(company_id),
            "category_id": payload.get("category_id"),
            "unit_id": payload.get("unit_id"),
            "name": str(payload["name"]).strip(),
            "service_code": code_val,
            "description": payload.get("description"),
            "selling_price": str(payload.get("selling_price", "0.00")),
            "gst_rate": str(payload.get("gst_rate", "18.00")),
            "sac_code": payload.get("sac_code"),
            "is_active": True,
            "created_by": str(user_id),
            "created_at": now,
            "updated_at": now,
        }
        self.services[srv_id] = row
        if role in {"owner", "admin"} and cost_price is not None:
            self.costs[srv_id] = {
                "service_id": str(srv_id),
                "company_id": str(company_id),
                "cost_price": cost_price,
                "updated_by": str(user_id),
            }
        return self._enrich(row, include_cost_price=include_cost_price and role in {"owner", "admin"})

    async def update_service(
        self,
        company_id: UUID,
        service_id: UUID,
        user_id: UUID,
        updates: dict[str, Any],
        access_token: str,
        *,
        update_cost_price: bool = False,
        cost_price: str | None = None,
        include_cost_price: bool = False,
    ) -> dict[str, Any] | None:
        _, role = self._require_role(company_id, access_token, {"owner", "admin", "estimator"})
        srv = self.services.get(service_id)
        if not srv or srv["company_id"] != str(company_id):
            return None
        if "is_active" in updates and role not in {"owner", "admin"}:
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Only owners/admins can archive.")
        srv.update(updates)
        srv["updated_at"] = datetime.now(timezone.utc).isoformat()
        if update_cost_price and role in {"owner", "admin"}:
            self.costs[service_id] = {
                "service_id": str(service_id),
                "company_id": str(company_id),
                "cost_price": cost_price,
                "updated_by": str(user_id),
            }
        return self._enrich(srv, include_cost_price=include_cost_price and role in {"owner", "admin"})

    async def import_services_batch(
        self,
        company_id: UUID,
        rows: list[dict[str, Any]],
        access_token: str,
        *,
        skip_duplicates: bool = False,
    ) -> dict[str, Any]:
        self._require_role(company_id, access_token, {"owner", "admin"})
        # Snapshot rollback simulation for transactional atomicity + DB unique check
        prev_services = {k: dict(v) for k, v in self.services.items()}
        prev_costs = {k: dict(v) for k, v in self.costs.items()}
        inserted = 0
        skipped = 0
        try:
            for item in rows:
                name_key = str(item["name"]).strip().lower()
                code_val = item.get("service_code")
                code_key = str(code_val).strip().lower() if code_val else None
                dup = any(
                    s["company_id"] == str(company_id)
                    and (
                        (code_key and s.get("service_code") and str(s["service_code"]).strip().lower() == code_key)
                        or str(s["name"]).strip().lower() == name_key
                    )
                    for s in self.services.values()
                )
                if dup:
                    if not skip_duplicates:
                        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Duplicate service conflict.")
                    skipped += 1
                    continue
                await self.create_service(
                    {
                        "company_id": str(company_id),
                        "category_id": item.get("category_id"),
                        "unit_id": item.get("unit_id"),
                        "name": item["name"],
                        "service_code": code_val,
                        "description": item.get("description"),
                        "selling_price": item.get("selling_price", "0.00"),
                        "gst_rate": item.get("gst_rate", "18.00"),
                        "sac_code": item.get("sac_code"),
                    },
                    access_token,
                    cost_price=item.get("cost_price"),
                    include_cost_price=True,
                )
                inserted += 1
        except Exception:
            # Transactional rollback
            self.services = prev_services
            self.costs = prev_costs
            raise
        return {"inserted_count": inserted, "skipped_duplicate_count": skipped}


def _make_settings() -> Settings:
    return Settings(
        _env_file=None,
        supabase_url="https://demo.supabase.co",
        supabase_publishable_key="sb_publishable_demo",
        supabase_jwt_audience="authenticated",
    )


def _issue_token(private_key: ec.EllipticCurvePublicKey | Any, user_id: UUID, email: str) -> str:
    now = datetime.now(timezone.utc)
    return jwt.encode(
        {
            "sub": str(user_id),
            "email": email,
            "role": "authenticated",
            "aud": "authenticated",
            "iss": "https://demo.supabase.co/auth/v1",
            "iat": int(now.timestamp()),
            "exp": int(now.timestamp()) + 3600,
        },
        private_key,
        algorithm="ES256",
        headers={"kid": "test-kid"},
    )


def _build_test_client(fake_supabase: FakeServiceSupabaseClient):
    private_key = ec.generate_private_key(ec.SECP256R1())
    settings = _make_settings()
    verifier = SupabaseJWTVerifier(settings=settings, jwk_client=FakeJWKClient(private_key.public_key()))  # type: ignore[arg-type]
    app = create_app(settings=settings)
    app.dependency_overrides[get_jwt_verifier] = lambda: verifier
    app.dependency_overrides[get_supabase_rest_client] = lambda: fake_supabase
    return TestClient(app), app, private_key


def _make_xlsx(rows: list[list[Any]]) -> bytes:
    wb = Workbook()
    ws = wb.active
    for row in rows:
        ws.append(row)
    buf = BytesIO()
    wb.save(buf)
    return buf.getvalue()


def test_service_decimal_precision_validation_and_search_filtering() -> None:
    fake = FakeServiceSupabaseClient()
    client, _app, key = _build_test_client(fake)
    owner_id, comp_id = uuid4(), uuid4()
    fake.add_membership(comp_id, owner_id, "owner")
    h_owner = {"Authorization": f"Bearer {_issue_token(key, owner_id, 'o@t.com')}", "X-Company-ID": str(comp_id)}

    boot = client.post("/api/v1/services/bootstrap-defaults", headers=h_owner)
    assert boot.status_code == 200
    assert boot.json()["categories_added"] >= 1
    assert boot.json()["units_added"] >= 1
    assert client.get("/api/v1/services", headers=h_owner).json()["total"] == 0

    cats = client.get("/api/v1/services/categories", headers=h_owner).json()
    units = client.get("/api/v1/services/units", headers=h_owner).json()
    pt_unit = next(u for u in units if u["symbol"] == "pt")

    created = client.post(
        "/api/v1/services",
        headers=h_owner,
        json={
            "category_id": cats[0]["id"],
            "unit_id": pt_unit["id"],
            "name": "Concealed Point Wiring",
            "service_code": "SRV-PT-10",
            "sac_code": "995461",
            "description": "Chasing, PVC conduit laying, and copper point draw",
            "cost_price": "265.10",
            "selling_price": "420.20",
            "gst_rate": "18.00",
        },
    )
    assert created.status_code == 201
    body = created.json()
    assert Decimal(body["cost_price"]) + Decimal("0.15") == Decimal("265.25")
    assert Decimal(body["selling_price"]) == Decimal("420.20")
    assert body["unit_symbol"] == "pt"

    # Negative rates & invalid GST > 100 rejected
    assert client.post("/api/v1/services", headers=h_owner, json={"name": "Neg Rate", "selling_price": "-1.00"}).status_code == 422
    assert client.post("/api/v1/services", headers=h_owner, json={"name": "Bad GST", "selling_price": "10.00", "gst_rate": "101"}).status_code == 422

    # Search by description/SAC/code and category filter work
    listed = client.get(f"/api/v1/services?search=995461&category_id={cats[0]['id']}", headers=h_owner)
    assert listed.status_code == 200
    assert listed.json()["total"] == 1


def test_service_rbac_cost_confidentiality_and_cross_company_fks() -> None:
    fake = FakeServiceSupabaseClient()
    client, _app, key = _build_test_client(fake)
    owner_id, admin_id, est_id, viewer_id, outsider_id = uuid4(), uuid4(), uuid4(), uuid4(), uuid4()
    comp_a, comp_b = uuid4(), uuid4()

    fake.add_membership(comp_a, owner_id, "owner")
    fake.add_membership(comp_a, admin_id, "admin")
    fake.add_membership(comp_a, est_id, "estimator")
    fake.add_membership(comp_a, viewer_id, "viewer")
    fake.add_membership(comp_b, outsider_id, "owner")

    h_owner = {"Authorization": f"Bearer {_issue_token(key, owner_id, 'owner@t.com')}", "X-Company-ID": str(comp_a)}
    h_admin = {"Authorization": f"Bearer {_issue_token(key, admin_id, 'admin@t.com')}", "X-Company-ID": str(comp_a)}
    h_est = {"Authorization": f"Bearer {_issue_token(key, est_id, 'est@t.com')}", "X-Company-ID": str(comp_a)}
    h_view = {"Authorization": f"Bearer {_issue_token(key, viewer_id, 'view@t.com')}", "X-Company-ID": str(comp_a)}
    h_out_b = {"Authorization": f"Bearer {_issue_token(key, outsider_id, 'out@t.com')}", "X-Company-ID": str(comp_b)}

    cat_b = client.post("/api/v1/services/categories", headers=h_out_b, json={"name": "Co B Cat"}).json()["id"]
    unit_b = client.post("/api/v1/services/units", headers=h_out_b, json={"name": "Co B Unit", "symbol": "cbu"}).json()["id"]

    # Cross-company category & unit FKs blocked
    assert client.post("/api/v1/services", headers=h_owner, json={"name": "Bad Cat", "category_id": cat_b, "selling_price": "10.00"}).status_code == 422
    assert client.post("/api/v1/services", headers=h_owner, json={"name": "Bad Unit", "unit_id": unit_b, "selling_price": "10.00"}).status_code == 422

    srv = client.post(
        "/api/v1/services",
        headers=h_owner,
        json={"name": "8-Way DB Dressing", "service_code": "SRV-DB-08", "cost_price": "850.00", "selling_price": "1350.00"},
    ).json()
    srv_id = srv["id"]

    # Estimator: can read/edit permitted fields, CANNOT read/write cost_price or archive/import
    est_get = client.get(f"/api/v1/services/{srv_id}", headers=h_est)
    assert est_get.status_code == 200
    assert "cost_price" not in est_get.json()
    assert client.post("/api/v1/services", headers=h_est, json={"name": "Blocked Cost", "cost_price": "10.00", "selling_price": "20.00"}).status_code == 403
    assert client.patch(f"/api/v1/services/{srv_id}", headers=h_est, json={"cost_price": "10.00"}).status_code == 403
    assert client.post(f"/api/v1/services/{srv_id}/archive", headers=h_est).status_code == 403
    assert client.get("/api/v1/services/import/template", headers=h_est).status_code == 403
    assert client.patch(f"/api/v1/services/{srv_id}", headers=h_est, json={"description": "Includes earthing bus termination"}).status_code == 200

    # Viewer: strictly read-only, no cost_price, no export
    v_list = client.get("/api/v1/services", headers=h_view)
    assert v_list.status_code == 200
    assert "cost_price" not in v_list.json()["items"][0]
    assert client.post("/api/v1/services", headers=h_view, json={"name": "Viewer Denied", "selling_price": "10.00"}).status_code == 403
    assert client.get("/api/v1/services/export", headers=h_view).status_code == 403

    # Cross-tenant isolation
    assert client.get(f"/api/v1/services/{srv_id}", headers=h_out_b).status_code == 404
    assert client.get("/api/v1/services", headers={"Authorization": h_out_b["Authorization"], "X-Company-ID": str(comp_a)}).status_code == 403

    # Admin: reads cost_price, archives and restores
    assert client.get(f"/api/v1/services/{srv_id}", headers=h_admin).json()["cost_price"] == "850.00"
    assert client.post(f"/api/v1/services/{srv_id}/archive", headers=h_admin).json()["is_active"] is False
    assert client.post(f"/api/v1/services/{srv_id}/restore", headers=h_owner).json()["is_active"] is True


def test_service_excel_formula_cell_rejection_zip_safety_and_export_sanitization() -> None:
    fake = FakeServiceSupabaseClient()
    client, _app, key = _build_test_client(fake)
    owner_id, est_id, comp_id = uuid4(), uuid4(), uuid4()
    fake.add_membership(comp_id, owner_id, "owner")
    fake.add_membership(comp_id, est_id, "estimator")

    h_owner = {"Authorization": f"Bearer {_issue_token(key, owner_id, 'o@t.com')}", "X-Company-ID": str(comp_id)}
    h_est = {"Authorization": f"Bearer {_issue_token(key, est_id, 'e@t.com')}", "X-Company-ID": str(comp_id)}

    assert client.post("/api/v1/services/bootstrap-defaults", headers=h_owner).status_code == 200
    tpl = client.get("/api/v1/services/import/template", headers=h_owner)
    assert tpl.status_code == 200
    assert "cost_price" in [c.value for c in load_workbook(BytesIO(tpl.content))["Services"][1]]

    # Formula cell inside uploaded workbook MUST be rejected (422)
    formula_xlsx = _make_xlsx([
        ["name", "service_code", "selling_price"],
        ["=SUM(1,2)", "FRM-01", "100.00"],
    ])
    formula_resp = client.post(
        "/api/v1/services/import/preview",
        headers=h_owner,
        files={"file": ("formula.xlsx", formula_xlsx, "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")},
    )
    assert formula_resp.status_code == 422
    assert "formula" in formula_resp.json()["detail"].lower()

    # Zip-bomb workbook MUST be rejected (422)
    bomb_buf = BytesIO()
    with zipfile.ZipFile(bomb_buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("xl/worksheets/sheet1.xml", b"X" * (21 * 1024 * 1024))
    assert (
        client.post(
            "/api/v1/services/import/preview",
            headers=h_owner,
            files={"file": ("bomb.xlsx", bomb_buf.getvalue(), "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")},
        ).status_code
        == 422
    )

    # Seed item with leading '='-like formula string created directly via JSON to test export escaping
    assert sanitize_excel_text("=CMD|'/C calc'!A0") == "'=CMD|'/C calc'!A0"
    client.post(
        "/api/v1/services",
        headers=h_owner,
        json={"name": "=CMD|'/C calc'!A0", "service_code": "SRV-CALC", "cost_price": "50.00", "selling_price": "90.00"},
    )

    exp_owner = client.get("/api/v1/services/export", headers=h_owner)
    assert exp_owner.status_code == 200
    wb_owner = load_workbook(BytesIO(exp_owner.content))
    assert "cost_price" in [c.value for c in wb_owner.active[1]]
    assert wb_owner.active.cell(2, 1).value == "'=CMD|'/C calc'!A0"

    exp_est = client.get("/api/v1/services/export", headers=h_est)
    assert exp_est.status_code == 200
    wb_est = load_workbook(BytesIO(exp_est.content))
    assert "cost_price" not in [c.value for c in wb_est.active[1]]


def test_service_import_transactional_rollback_and_db_duplicate_protection() -> None:
    fake = FakeServiceSupabaseClient()
    client, app, key = _build_test_client(fake)
    owner_id, comp_id = uuid4(), uuid4()
    fake.add_membership(comp_id, owner_id, "owner")
    h_owner = {"Authorization": f"Bearer {_issue_token(key, owner_id, 'o@t.com')}", "X-Company-ID": str(comp_id)}

    client.post(
        "/api/v1/services",
        headers=h_owner,
        json={"name": "Existing Fan Point", "service_code": "SRV-FAN-01", "cost_price": "180.00", "selling_price": "300.00"},
    )

    # Row 1 is new, Row 2 collides with existing name -> skip_duplicates=False rolls back ALL rows cleanly!
    async def _run() -> tuple[int, int, int, int]:
        transport = httpx2.ASGITransport(app=app)
        async with httpx2.AsyncClient(transport=transport, base_url="http://testserver") as async_client:
            rollback_attempt = await async_client.post(
                "/api/v1/services/import/confirm",
                headers=h_owner,
                json={
                    "rows": [
                        {"row_number": 2, "name": "Brand New Service", "selling_price": "500.00", "gst_rate": "18.00"},
                        {"row_number": 3, "name": "Existing Fan Point", "selling_price": "999.00", "gst_rate": "18.00"},
                    ],
                    "skip_duplicates": False,
                },
            )
            after_rollback = await async_client.get("/api/v1/services", headers=h_owner)

            # Concurrent cross-worker confirm attempts without relying on asyncio.Lock (enforced by DB/RPC layer)
            concurrent_payload = {
                "rows": [
                    {"row_number": 2, "name": "Concurrent Megger Testing", "selling_price": "750.00", "gst_rate": "18.00"},
                ],
                "skip_duplicates": False,
            }
            r1, r2 = await asyncio.gather(
                async_client.post("/api/v1/services/import/confirm", headers=h_owner, json=concurrent_payload),
                async_client.post("/api/v1/services/import/confirm", headers=h_owner, json=concurrent_payload),
            )
            return rollback_attempt.status_code, after_rollback.json()["total"], r1.status_code, r2.status_code

    rb_status, count_after_rb, s1, s2 = asyncio.run(_run())
    assert rb_status == 409
    assert count_after_rb == 1  # Brand New Service rolled back cleanly!
    assert sorted([s1, s2]) == [200, 409]
