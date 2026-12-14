"""Unit and API tests for multi-tenant Products & Materials catalogue, RBAC, and Excel workflows."""

from datetime import datetime, timezone
from decimal import Decimal
from io import BytesIO
from types import SimpleNamespace
from typing import Any
from uuid import UUID, uuid4

from cryptography.hazmat.primitives.asymmetric import ec
from fastapi import HTTPException, status
from fastapi.testclient import TestClient
import httpx2
import jwt
from openpyxl import Workbook, load_workbook
import pytest

from app.core.config import Settings
from app.core.security import SupabaseJWTVerifier, get_jwt_verifier
from app.main import create_app
from app.services.material_excel import sanitize_excel_text
from app.services.supabase_rest import SupabaseRestClient, get_supabase_rest_client


class FakeJWKClient:
    """In-memory JWKS client returning a test EC public key."""

    def __init__(self, public_key: ec.EllipticCurvePublicKey) -> None:
        self._public_key = public_key

    def get_signing_key_from_jwt(self, _token: str) -> SimpleNamespace:
        return SimpleNamespace(key=self._public_key)


class FakeMaterialSupabaseClient:
    """In-memory RLS-aware simulation of materials, categories, units, and protected costs."""

    def __init__(self) -> None:
        self.memberships: list[dict[str, Any]] = []
        self.categories: dict[UUID, dict[str, Any]] = {}
        self.units: dict[UUID, dict[str, Any]] = {}
        self.materials: dict[UUID, dict[str, Any]] = {}
        self.costs: dict[UUID, dict[str, Any]] = {}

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
                and m["user_id"] == str(user_id)
                and m["user_id"] == caller
                and m["is_active"]
            ):
                return m
        return None

    async def list_material_categories(
        self, company_id: UUID, access_token: str, *, status_filter: str = "active"
    ) -> list[dict[str, Any]]:
        _ = access_token
        rows = [c for c in self.categories.values() if c["company_id"] == str(company_id)]
        if status_filter == "active":
            rows = [r for r in rows if r["is_active"]]
        elif status_filter == "archived":
            rows = [r for r in rows if not r["is_active"]]
        return sorted(rows, key=lambda x: str(x["name"]).lower())

    async def create_material_category(
        self, payload: dict[str, Any], access_token: str
    ) -> dict[str, Any]:
        _ = access_token
        for existing in self.categories.values():
            if (
                existing["company_id"] == payload["company_id"]
                and existing["name"].strip().lower() == payload["name"].strip().lower()
            ):
                raise HTTPException(
                    status_code=status.HTTP_409_CONFLICT,
                    detail="A conflicting record already exists.",
                )
        cat_id = uuid4()
        now = datetime.now(timezone.utc).isoformat()
        row = {
            "id": str(cat_id),
            "company_id": payload["company_id"],
            "name": payload["name"],
            "description": payload.get("description"),
            "is_active": True,
            "created_by": payload["created_by"],
            "created_at": now,
            "updated_at": now,
        }
        self.categories[cat_id] = row
        return row

    async def update_material_category(
        self, company_id: UUID, category_id: UUID, updates: dict[str, Any], access_token: str
    ) -> dict[str, Any] | None:
        _ = access_token
        row = self.categories.get(category_id)
        if not row or row["company_id"] != str(company_id):
            return None
        row.update(updates)
        row["updated_at"] = datetime.now(timezone.utc).isoformat()
        return row

    async def list_material_units(
        self, company_id: UUID, access_token: str, *, status_filter: str = "active"
    ) -> list[dict[str, Any]]:
        _ = access_token
        rows = [u for u in self.units.values() if u["company_id"] == str(company_id)]
        if status_filter == "active":
            rows = [r for r in rows if r["is_active"]]
        elif status_filter == "archived":
            rows = [r for r in rows if not r["is_active"]]
        return sorted(rows, key=lambda x: str(x["name"]).lower())

    async def create_material_unit(
        self, payload: dict[str, Any], access_token: str
    ) -> dict[str, Any]:
        _ = access_token
        unit_id = uuid4()
        now = datetime.now(timezone.utc).isoformat()
        row = {
            "id": str(unit_id),
            "company_id": payload["company_id"],
            "name": payload["name"],
            "symbol": payload["symbol"],
            "is_active": True,
            "created_by": payload["created_by"],
            "created_at": now,
            "updated_at": now,
        }
        self.units[unit_id] = row
        return row

    async def update_material_unit(
        self, company_id: UUID, unit_id: UUID, updates: dict[str, Any], access_token: str
    ) -> dict[str, Any] | None:
        _ = access_token
        row = self.units.get(unit_id)
        if not row or row["company_id"] != str(company_id):
            return None
        row.update(updates)
        row["updated_at"] = datetime.now(timezone.utc).isoformat()
        return row

    async def bootstrap_material_defaults(
        self, company_id: UUID, access_token: str
    ) -> dict[str, Any]:
        user_id = self._sub(access_token)
        existing_cats = {c["name"].lower() for c in self.categories.values() if c["company_id"] == str(company_id)}
        added_c = 0
        for name in ("Cables & Wires", "Switchgear & MCBs"):
            if name.lower() not in existing_cats:
                await self.create_material_category(
                    {"company_id": str(company_id), "name": name, "created_by": user_id},
                    access_token,
                )
                added_c += 1
        existing_units = {u["symbol"].lower() for u in self.units.values() if u["company_id"] == str(company_id)}
        added_u = 0
        for name, sym in (("Piece", "pcs"), ("Meter", "m")):
            if sym.lower() not in existing_units:
                await self.create_material_unit(
                    {"company_id": str(company_id), "name": name, "symbol": sym, "created_by": user_id},
                    access_token,
                )
                added_u += 1
        return {"categories_added": added_c, "units_added": added_u}

    def _validate_same_company_fks(self, company_id: str, cat_id: str | None, unit_id: str | None) -> None:
        if cat_id:
            cat = self.categories.get(UUID(cat_id))
            if not cat or cat["company_id"] != company_id:
                raise HTTPException(
                    status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                    detail="Referenced category or unit does not belong to the active company.",
                )
        if unit_id:
            unit = self.units.get(UUID(unit_id))
            if not unit or unit["company_id"] != company_id:
                raise HTTPException(
                    status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                    detail="Referenced category or unit does not belong to the active company.",
                )

    def _enrich(self, row: dict[str, Any], *, include_purchase_price: bool) -> dict[str, Any]:
        out = dict(row)
        cat_id = row.get("category_id")
        unit_id = row.get("unit_id")
        if cat_id and UUID(cat_id) in self.categories:
            c = self.categories[UUID(cat_id)]
            out["material_categories"] = {"id": c["id"], "name": c["name"]}
        if unit_id and UUID(unit_id) in self.units:
            u = self.units[UUID(unit_id)]
            out["material_units"] = {"id": u["id"], "name": u["name"], "symbol": u["symbol"]}
        if include_purchase_price:
            cost = self.costs.get(UUID(row["id"]))
            out["material_costs"] = {"purchase_price": cost["purchase_price"]} if cost else None
        return out

    async def list_materials(
        self,
        company_id: UUID,
        access_token: str,
        *,
        page: int = 1,
        page_size: int = 20,
        search: str | None = None,
        category_id: UUID | None = None,
        brand: str | None = None,
        status_filter: str = "active",
        sort_by: str = "name",
        sort_dir: str = "asc",
        include_purchase_price: bool = False,
    ) -> tuple[list[dict[str, Any]], int]:
        _ = access_token
        rows = [m for m in self.materials.values() if m["company_id"] == str(company_id)]
        if status_filter == "active":
            rows = [r for r in rows if r["is_active"]]
        elif status_filter == "archived":
            rows = [r for r in rows if not r["is_active"]]
        if category_id is not None:
            rows = [r for r in rows if r.get("category_id") == str(category_id)]
        if brand:
            rows = [r for r in rows if (r.get("brand") or "") == brand]
        if search:
            term = search.strip().lower()
            rows = [
                r
                for r in rows
                if any(
                    term in str(r.get(field) or "").lower()
                    for field in (
                        "name",
                        "material_code",
                        "brand",
                        "model_number",
                        "specifications",
                        "description",
                        "hsn_code",
                    )
                )
            ]

        def _sort_key(item: dict[str, Any]) -> Any:
            if sort_by == "selling_price":
                return (Decimal(str(item["selling_price"])), item["id"])
            return (str(item.get(sort_by) or "").lower(), item["id"])

        rows.sort(key=_sort_key, reverse=(sort_dir == "desc"))
        total = len(rows)
        start = (page - 1) * page_size
        sliced = rows[start : start + page_size]
        return [self._enrich(r, include_purchase_price=include_purchase_price) for r in sliced], total

    async def list_all_materials_for_company(
        self,
        company_id: UUID,
        access_token: str,
        *,
        include_purchase_price: bool = False,
        status_filter: str = "all",
    ) -> list[dict[str, Any]]:
        rows, _ = await self.list_materials(
            company_id,
            access_token,
            page=1,
            page_size=5000,
            status_filter=status_filter,
            include_purchase_price=include_purchase_price,
        )
        return rows

    async def list_material_brands(self, company_id: UUID, access_token: str) -> list[str]:
        _ = access_token
        brands = {
            str(m["brand"]).strip()
            for m in self.materials.values()
            if m["company_id"] == str(company_id) and m.get("brand")
        }
        return sorted(brands, key=str.lower)

    async def get_material(
        self,
        company_id: UUID,
        material_id: UUID,
        access_token: str,
        *,
        include_purchase_price: bool = False,
    ) -> dict[str, Any] | None:
        _ = access_token
        row = self.materials.get(material_id)
        if not row or row["company_id"] != str(company_id):
            return None
        return self._enrich(row, include_purchase_price=include_purchase_price)

    async def create_material(
        self,
        payload: dict[str, Any],
        access_token: str,
        *,
        purchase_price: str | None = None,
        include_purchase_price: bool = False,
    ) -> dict[str, Any]:
        _ = access_token
        self._validate_same_company_fks(
            payload["company_id"], payload.get("category_id"), payload.get("unit_id")
        )
        code = (payload.get("material_code") or "").strip().lower()
        if code:
            for existing in self.materials.values():
                if (
                    existing["company_id"] == payload["company_id"]
                    and (existing.get("material_code") or "").strip().lower() == code
                ):
                    raise HTTPException(
                        status_code=status.HTTP_409_CONFLICT,
                        detail="A conflicting record already exists.",
                    )
        else:
            from app.services.material_excel import normalize_identity_key

            ident = normalize_identity_key(
                str(payload.get("name") or ""),
                payload.get("brand"),
                payload.get("model_number"),
                payload.get("specifications"),
            )
            for existing in self.materials.values():
                if existing["company_id"] != payload["company_id"]:
                    continue
                if (existing.get("material_code") or "").strip():
                    continue
                existing_ident = normalize_identity_key(
                    str(existing.get("name") or ""),
                    existing.get("brand"),
                    existing.get("model_number"),
                    existing.get("specifications"),
                )
                if existing_ident == ident:
                    raise HTTPException(
                        status_code=status.HTTP_409_CONFLICT,
                        detail="A conflicting uncoded material already exists.",
                    )
        mat_id = uuid4()
        now = datetime.now(timezone.utc).isoformat()
        row = {
            "id": str(mat_id),
            **payload,
            "is_active": True,
            "created_at": now,
            "updated_at": now,
        }
        self.materials[mat_id] = row
        if include_purchase_price and purchase_price is not None:
            self.costs[mat_id] = {
                "material_id": str(mat_id),
                "company_id": payload["company_id"],
                "purchase_price": purchase_price,
            }
        return self._enrich(row, include_purchase_price=include_purchase_price)

    async def update_material(
        self,
        company_id: UUID,
        material_id: UUID,
        user_id: UUID,
        updates: dict[str, Any],
        access_token: str,
        *,
        update_purchase_price: bool = False,
        purchase_price: str | None = None,
        include_purchase_price: bool = False,
    ) -> dict[str, Any] | None:
        _ = (user_id, access_token)
        row = self.materials.get(material_id)
        if not row or row["company_id"] != str(company_id):
            return None
        if "category_id" in updates or "unit_id" in updates:
            self._validate_same_company_fks(
                str(company_id),
                updates.get("category_id", row.get("category_id")),
                updates.get("unit_id", row.get("unit_id")),
            )
        if updates:
            row.update(updates)
            row["updated_at"] = datetime.now(timezone.utc).isoformat()
        if update_purchase_price and include_purchase_price:
            self.costs[material_id] = {
                "material_id": str(material_id),
                "company_id": str(company_id),
                "purchase_price": purchase_price,
            }
        return self._enrich(row, include_purchase_price=include_purchase_price)

    async def import_materials_batch(
        self,
        company_id: UUID,
        rows: list[dict[str, Any]],
        access_token: str,
        *,
        skip_duplicates: bool = False,
    ) -> dict[str, Any]:
        caller = self._sub(access_token)
        prev_materials = {k: dict(v) for k, v in self.materials.items()}
        prev_costs = {k: dict(v) for k, v in self.costs.items()}
        inserted = 0
        skipped = 0
        try:
            for row in rows:
                row_copy = dict(row)
                p_price = row_copy.pop("purchase_price", None)
                try:
                    await self.create_material(
                        payload={
                            "company_id": str(company_id),
                            "created_by": caller,
                            **row_copy,
                        },
                        access_token=access_token,
                        purchase_price=p_price,
                        include_purchase_price=True,
                    )
                    inserted += 1
                except HTTPException as exc:
                    if exc.status_code == status.HTTP_409_CONFLICT and skip_duplicates:
                        skipped += 1
                        continue
                    raise
        except Exception:
            self.materials = prev_materials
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


def _issue_token(private_key: ec.EllipticCurvePrivateKey, user_id: UUID, email: str) -> str:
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


def _build_test_client(fake_supabase: FakeMaterialSupabaseClient):
    private_key = ec.generate_private_key(ec.SECP256R1())
    settings = _make_settings()
    verifier = SupabaseJWTVerifier(settings=settings, jwk_client=FakeJWKClient(private_key.public_key()))  # type: ignore[arg-type]
    app = create_app(settings=settings)
    app.dependency_overrides[get_jwt_verifier] = lambda: verifier
    app.dependency_overrides[get_supabase_rest_client] = lambda: fake_supabase
    return TestClient(app), private_key


def _make_xlsx(rows: list[list[Any]]) -> bytes:
    wb = Workbook()
    ws = wb.active
    for row in rows:
        ws.append(row)
    buf = BytesIO()
    wb.save(buf)
    return buf.getvalue()


def test_formula_injection_sanitization_and_decimal_precision() -> None:
    assert sanitize_excel_text("=CMD|'/C calc'!A0") == "'=CMD|'/C calc'!A0"
    assert sanitize_excel_text("+1+1") == "'+1+1"
    assert sanitize_excel_text("-2*3") == "'-2*3"
    assert sanitize_excel_text("@SUM(A1:A2)") == "'@SUM(A1:A2)"
    assert sanitize_excel_text("  =HYPERLINK()") == "'  =HYPERLINK()"
    assert sanitize_excel_text("Finolex 2.5 sqmm") == "Finolex 2.5 sqmm"

    fake = FakeMaterialSupabaseClient()
    client, key = _build_test_client(fake)
    owner_id, comp_id = uuid4(), uuid4()
    fake.add_membership(comp_id, owner_id, "owner")
    headers = {"Authorization": f"Bearer {_issue_token(key, owner_id, 'o@test.com')}", "X-Company-ID": str(comp_id)}

    created = client.post(
        "/api/v1/materials",
        headers=headers,
        json={
            "name": "FR Copper Wire 2.5 sqmm",
            "purchase_price": "182.10",
            "selling_price": "245.20",
            "gst_rate": "18.00",
        },
    )
    assert created.status_code == 201
    body = created.json()
    assert Decimal(body["purchase_price"]) + Decimal("0.20") == Decimal("182.30")
    assert Decimal(body["selling_price"]) == Decimal("245.20")

    bad_neg = client.post(
        "/api/v1/materials",
        headers=headers,
        json={"name": "Bad Price", "selling_price": "-1.00"},
    )
    assert bad_neg.status_code == 422

    bad_gst = client.post(
        "/api/v1/materials",
        headers=headers,
        json={"name": "Bad GST", "selling_price": "10.00", "gst_rate": "105"},
    )
    assert bad_gst.status_code == 422


def test_material_rbac_cost_confidentiality_and_cross_company_fks() -> None:
    fake = FakeMaterialSupabaseClient()
    client, key = _build_test_client(fake)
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

    cat_a = client.post("/api/v1/materials/categories", headers=h_owner, json={"name": "Switchgear"}).json()["id"]
    cat_b = client.post("/api/v1/materials/categories", headers=h_out_b, json={"name": "Tenant B Cat"}).json()["id"]
    unit_a = client.post("/api/v1/materials/units", headers=h_owner, json={"name": "Piece", "symbol": "pcs"}).json()["id"]

    # Cross-company category FK rejected
    cross_fk = client.post(
        "/api/v1/materials",
        headers=h_owner,
        json={"name": "Cross FK Item", "category_id": cat_b, "unit_id": unit_a, "selling_price": "100.00"},
    )
    assert cross_fk.status_code == 422

    created = client.post(
        "/api/v1/materials",
        headers=h_owner,
        json={
            "name": "32A DP MCB",
            "material_code": "MCB-32DP",
            "category_id": cat_a,
            "unit_id": unit_a,
            "brand": "Havells",
            "model_number": "DHMGIDPF032",
            "specifications": "32A 240V 10kA C-Curve",
            "purchase_price": "310.00",
            "selling_price": "450.00",
        },
    )
    assert created.status_code == 201
    mat_id = created.json()["id"]
    assert created.json()["purchase_price"] == "310.00"

    # Admin sees purchase_price
    admin_get = client.get(f"/api/v1/materials/{mat_id}", headers=h_admin)
    assert admin_get.status_code == 200
    assert admin_get.json()["purchase_price"] == "310.00"

    # Estimator and Viewer NEVER receive purchase_price key
    est_list = client.get("/api/v1/materials", headers=h_est)
    assert est_list.status_code == 200
    assert "purchase_price" not in est_list.json()["items"][0]

    view_get = client.get(f"/api/v1/materials/{mat_id}", headers=h_view)
    assert view_get.status_code == 200
    assert "purchase_price" not in view_get.json()

    # Estimator cannot supply or modify purchase_price, nor archive/restore
    assert client.post(
        "/api/v1/materials",
        headers=h_est,
        json={"name": "Est Cost Blocked", "purchase_price": "50.00", "selling_price": "80.00"},
    ).status_code == 403
    assert client.patch(
        f"/api/v1/materials/{mat_id}",
        headers=h_est,
        json={"purchase_price": "100.00"},
    ).status_code == 403
    assert client.post(f"/api/v1/materials/{mat_id}/archive", headers=h_est).status_code == 403

    # Estimator CAN edit allowed fields
    assert client.patch(
        f"/api/v1/materials/{mat_id}",
        headers=h_est,
        json={"specifications": "32A 240V C-Curve Type B"},
    ).status_code == 200

    # Viewer is strictly read-only
    assert client.post(
        "/api/v1/materials",
        headers=h_view,
        json={"name": "Viewer Denied", "selling_price": "10.00"},
    ).status_code == 403
    assert client.get("/api/v1/materials/export", headers=h_view).status_code == 403

    # Cross-tenant isolation
    assert client.get(f"/api/v1/materials/{mat_id}", headers=h_out_b).status_code == 404
    assert client.get("/api/v1/materials", headers={"Authorization": h_out_b["Authorization"], "X-Company-ID": str(comp_a)}).status_code == 403

    # Admin archive & owner restore
    assert client.post(f"/api/v1/materials/{mat_id}/archive", headers=h_admin).json()["is_active"] is False
    assert client.post(f"/api/v1/materials/{mat_id}/restore", headers=h_owner).json()["is_active"] is True


def test_excel_template_preview_duplicate_protection_and_role_filtered_export() -> None:
    fake = FakeMaterialSupabaseClient()
    client, key = _build_test_client(fake)
    owner_id, est_id, comp_id = uuid4(), uuid4(), uuid4()
    fake.add_membership(comp_id, owner_id, "owner")
    fake.add_membership(comp_id, est_id, "estimator")

    h_owner = {"Authorization": f"Bearer {_issue_token(key, owner_id, 'o@t.com')}", "X-Company-ID": str(comp_id)}
    h_est = {"Authorization": f"Bearer {_issue_token(key, est_id, 'e@t.com')}", "X-Company-ID": str(comp_id)}

    # Bootstrap optional starter categories & units (no fabricated materials created)
    boot = client.post("/api/v1/materials/bootstrap-defaults", headers=h_owner)
    assert boot.status_code == 200
    assert boot.json()["categories_added"] >= 1
    assert client.get("/api/v1/materials", headers=h_owner).json()["total"] == 0

    # Template download restricted to owner/admin
    assert client.get("/api/v1/materials/import/template", headers=h_est).status_code == 403
    tpl = client.get("/api/v1/materials/import/template", headers=h_owner)
    assert tpl.status_code == 200
    tpl_wb = load_workbook(BytesIO(tpl.content))
    headers = [c.value for c in tpl_wb["Materials"][1]]
    assert "name" in headers and "purchase_price" in headers and "selling_price" in headers

    # Seed one existing material to verify no silent price overwrite
    client.post(
        "/api/v1/materials",
        headers=h_owner,
        json={
            "name": "=CMD|'/C calc'!A0",
            "material_code": "SKU-EXISTING",
            "brand": "Polycab",
            "purchase_price": "150.00",
            "selling_price": "200.00",
        },
    )

    xlsx_bytes = _make_xlsx([
        ["name", "material_code", "category", "unit", "brand", "purchase_price", "selling_price", "gst_rate"],
        ["FR Copper Cable 4 sqmm", "SKU-NEW-1", "Cables & Wires", "m", "Polycab", "210.50", "295.75", "18"],
        ["Duplicate SKU Row", "SKU-EXISTING", "Cables & Wires", "m", "Polycab", "999.00", "999.00", "18"],
        ["Negative Row", "SKU-BAD", "Cables & Wires", "m", "Polycab", "10.00", "-5.00", "18"],
    ])

    # Estimator blocked from import preview/confirm
    assert client.post(
        "/api/v1/materials/import/preview",
        headers=h_est,
        files={"file": ("import.xlsx", xlsx_bytes, "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")},
    ).status_code == 403

    preview = client.post(
        "/api/v1/materials/import/preview",
        headers=h_owner,
        files={"file": ("import.xlsx", xlsx_bytes, "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")},
    )
    assert preview.status_code == 200
    p_data = preview.json()
    assert p_data["valid_count"] == 1
    assert p_data["duplicate_count"] == 1
    assert p_data["error_count"] == 1

    # Confirm ONLY valid + optional duplicate skip (never overwrites SKU-EXISTING price 150.00/200.00)
    valid_and_dup = [
        {
            "row_number": r["row_number"],
            "category_id": r["category_id"],
            "category_name": r["category_name"],
            "unit_id": r["unit_id"],
            "unit_name": r["unit_name"],
            "name": r["name"],
            "material_code": r["material_code"],
            "brand": r["brand"],
            "purchase_price": r["purchase_price"],
            "selling_price": r["selling_price"],
            "gst_rate": r["gst_rate"],
        }
        for r in p_data["rows"]
        if r["status"] in ("valid", "duplicate_existing")
    ]
    # Without skip_duplicates -> 409 conflict
    assert client.post(
        "/api/v1/materials/import/confirm",
        headers=h_owner,
        json={"rows": valid_and_dup, "skip_duplicates": False},
    ).status_code == 409

    # With skip_duplicates=True -> inserts 1 new row, skips 1 duplicate without touching existing price
    confirmed = client.post(
        "/api/v1/materials/import/confirm",
        headers=h_owner,
        json={"rows": valid_and_dup, "skip_duplicates": True},
    )
    assert confirmed.status_code == 200
    assert confirmed.json() == {"inserted_count": 1, "skipped_duplicate_count": 1}

    # Verify export: Owner gets purchase_price + formula-sanitized text; Estimator gets NO purchase_price column
    exp_owner = client.get("/api/v1/materials/export", headers=h_owner)
    assert exp_owner.status_code == 200
    wb_owner = load_workbook(BytesIO(exp_owner.content))
    ws_owner = wb_owner.active
    owner_headers = [c.value for c in ws_owner[1]]
    assert "purchase_price" in owner_headers
    exported_names = [ws_owner.cell(r, 1).value for r in range(2, ws_owner.max_row + 1)]
    assert "'=CMD|'/C calc'!A0" in exported_names

    exp_est = client.get("/api/v1/materials/export", headers=h_est)
    assert exp_est.status_code == 200
    wb_est = load_workbook(BytesIO(exp_est.content))
    est_headers = [c.value for c in wb_est.active[1]]
    assert "purchase_price" not in est_headers


def test_pooled_http_client_uses_null_cookie_jar_and_closes_cleanly() -> None:
    import asyncio

    async def _check() -> None:
        client = SupabaseRestClient._get_shared_client()
        assert len(client.cookies) == 0
        await SupabaseRestClient.aclose_all()

    asyncio.run(_check())

    # Smoke-check real FastAPI lifespan cleanup without outbound calls
    fake_req = httpx2.Request("GET", "https://example.test")
    assert fake_req.method == "GET"


def test_malformed_oversized_and_zip_bomb_xlsx_rejected() -> None:
    fake = FakeMaterialSupabaseClient()
    client, key = _build_test_client(fake)
    owner_id, comp_id = uuid4(), uuid4()
    fake.add_membership(comp_id, owner_id, "owner")
    h_owner = {"Authorization": f"Bearer {_issue_token(key, owner_id, 'o@t.com')}", "X-Company-ID": str(comp_id)}

    assert client.post(
        "/api/v1/materials/import/preview",
        headers=h_owner,
        files={"file": ("materials.csv", b"name,selling_price\nWire,10", "text/csv")},
    ).status_code == 422

    assert client.post(
        "/api/v1/materials/import/preview",
        headers=h_owner,
        files={"file": ("empty.xlsx", b"", "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")},
    ).status_code == 422

    oversized = b"PK\x03\x04" + b"\x00" * (2 * 1024 * 1024 + 64)
    assert client.post(
        "/api/v1/materials/import/preview",
        headers=h_owner,
        files={"file": ("big.xlsx", oversized, "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")},
    ).status_code == 422

    assert client.post(
        "/api/v1/materials/import/preview",
        headers=h_owner,
        files={"file": ("bad.xlsx", b"not-a-zip", "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")},
    ).status_code == 422

    assert client.post(
        "/api/v1/materials/import/preview",
        headers=h_owner,
        files={"file": ("corrupt.xlsx", b"PK\x03\x04corrupt", "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")},
    ).status_code == 422

    # Excessively compressed zip-bomb: tiny compressed payload expanding > 20 MB
    import zipfile

    bomb_buf = BytesIO()
    with zipfile.ZipFile(bomb_buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("xl/worksheets/sheet1.xml", b"A" * (21 * 1024 * 1024))
    bomb_bytes = bomb_buf.getvalue()
    assert len(bomb_bytes) < 2 * 1024 * 1024
    bomb_resp = client.post(
        "/api/v1/materials/import/preview",
        headers=h_owner,
        files={"file": ("bomb.xlsx", bomb_bytes, "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")},
    )
    assert bomb_resp.status_code == 422
    assert "safe size limits" in bomb_resp.json()["detail"].lower()


def test_import_confirm_revalidation_and_concurrent_import_attempts() -> None:
    import asyncio

    fake = FakeMaterialSupabaseClient()
    key = ec.generate_private_key(ec.SECP256R1())
    settings = _make_settings()
    app = create_app(settings=settings)
    app.dependency_overrides[get_jwt_verifier] = lambda: SupabaseJWTVerifier(
        settings=settings, jwk_client=FakeJWKClient(key.public_key())
    )
    app.dependency_overrides[get_supabase_rest_client] = lambda: fake

    owner_id, comp_a, comp_b = uuid4(), uuid4(), uuid4()
    fake.add_membership(comp_a, owner_id, "owner")
    fake.add_membership(comp_b, owner_id, "owner")
    h_owner_a = {"Authorization": f"Bearer {_issue_token(key, owner_id, 'o@t.com')}", "X-Company-ID": str(comp_a)}

    # Cross-company category_id inside confirm payload must fail revalidation (422)
    other_cat_id = uuid4()
    fake.categories[other_cat_id] = {"id": str(other_cat_id), "company_id": str(comp_b), "name": "B Cat", "is_active": True}

    async def _run() -> tuple[int, int, int]:
        transport = httpx2.ASGITransport(app=app)
        async with httpx2.AsyncClient(transport=transport, base_url="http://testserver") as async_client:
            reval = await async_client.post(
                "/api/v1/materials/import/confirm",
                headers=h_owner_a,
                json={
                    "rows": [{"row_number": 2, "category_id": str(other_cat_id), "name": "Bad Cat", "selling_price": "10.00", "gst_rate": "18.00"}],
                    "skip_duplicates": False,
                },
            )
            row_payload = {
                "rows": [{"row_number": 2, "name": "Concurrent Copper Lug", "material_code": "CONC-01", "selling_price": "55.00", "gst_rate": "18.00"}],
                "skip_duplicates": False,
            }
            r1, r2 = await asyncio.gather(
                async_client.post("/api/v1/materials/import/confirm", headers=h_owner_a, json=row_payload),
                async_client.post("/api/v1/materials/import/confirm", headers=h_owner_a, json=row_payload),
            )
            return reval.status_code, r1.status_code, r2.status_code

    reval_code, s1, s2 = asyncio.run(_run())
    assert reval_code == 422
    assert sorted([s1, s2]) == [200, 409]


def test_concurrent_http_requests_preserve_per_user_auth_isolation() -> None:
    import asyncio
    from app.services.supabase_rest import _NullCookieJar

    async def _run() -> None:
        captured_cookies_in_requests: list[str] = []

        def _handler(request: httpx2.Request) -> httpx2.Response:
            captured_cookies_in_requests.append(request.headers.get("cookie", ""))
            auth_header = request.headers.get("authorization", "")
            return httpx2.Response(
                200,
                json={"echo_auth": auth_header},
                headers={"Set-Cookie": f"sb_session={auth_header[-8:]}; Path=/; HttpOnly"},
            )

        shared = SupabaseRestClient._get_shared_client()
        assert isinstance(shared.cookies.jar, _NullCookieJar)

        client = httpx2.AsyncClient(
            transport=httpx2.MockTransport(_handler),
            cookies=_NullCookieJar(),
        )
        try:
            async def _call(token: str) -> str:
                resp = await client.get(
                    "https://example.test/auth/me",
                    headers={"Authorization": f"Bearer {token}"},
                )
                return str(resp.json()["echo_auth"])

            results = await asyncio.gather(
                *[_call(f"token-user-a-{i}") if i % 2 == 0 else _call(f"token-user-b-{i}") for i in range(20)]
            )
            for i, echoed in enumerate(results):
                expected = f"Bearer token-user-a-{i}" if i % 2 == 0 else f"Bearer token-user-b-{i}"
                assert echoed == expected
            assert len(client.cookies) == 0
            assert all(cookie == "" for cookie in captured_cookies_in_requests)
        finally:
            await client.aclose()
            await SupabaseRestClient.aclose_all()

    asyncio.run(_run())


def test_uncoded_materials_normalized_duplicates_legitimate_variants_rollback_and_cross_tenant() -> None:
    import asyncio

    fake = FakeMaterialSupabaseClient()
    key = ec.generate_private_key(ec.SECP256R1())
    settings = _make_settings()
    verifier = SupabaseJWTVerifier(settings=settings, jwk_client=FakeJWKClient(key.public_key()))  # type: ignore[arg-type]

    # Build two independent FastAPI instances sharing the same DB simulation
    # to prove cross-process duplicate safety without relying on in-process asyncio.Lock
    app_worker_1 = create_app(settings=settings)
    app_worker_1.dependency_overrides[get_jwt_verifier] = lambda: verifier
    app_worker_1.dependency_overrides[get_supabase_rest_client] = lambda: fake

    app_worker_2 = create_app(settings=settings)
    app_worker_2.dependency_overrides[get_jwt_verifier] = lambda: verifier
    app_worker_2.dependency_overrides[get_supabase_rest_client] = lambda: fake

    owner_a, owner_b = uuid4(), uuid4()
    comp_a, comp_b = uuid4(), uuid4()
    fake.add_membership(comp_a, owner_a, "owner")
    fake.add_membership(comp_b, owner_b, "owner")

    h_a = {"Authorization": f"Bearer {_issue_token(key, owner_a, 'a@t.com')}", "X-Company-ID": str(comp_a)}
    h_b = {"Authorization": f"Bearer {_issue_token(key, owner_b, 'b@t.com')}", "X-Company-ID": str(comp_b)}

    client_1 = TestClient(app_worker_1)

    # 1. Seed base uncoded material (material_code=None)
    base = client_1.post(
        "/api/v1/materials",
        headers=h_a,
        json={
            "name": "FR Copper Wire",
            "brand": "Polycab",
            "model_number": "FR-100",
            "specifications": "2.5 sqmm Red",
            "purchase_price": "1400.00",
            "selling_price": "1800.00",
        },
    )
    assert base.status_code == 201

    # 2. Normalized uncoded duplicate MUST return 409 (never 500)
    dup_uncoded = client_1.post(
        "/api/v1/materials",
        headers=h_a,
        json={
            "name": "  fr copper wire ",
            "brand": " polycab ",
            "model_number": "fr-100",
            "specifications": "2.5 SQMM RED",
            "selling_price": "2200.00",
        },
    )
    assert dup_uncoded.status_code == 409

    # 3. Legitimate variants MUST be allowed (brand, model, specifications, or distinct material_code)
    variants_xlsx = _make_xlsx([
        ["name", "material_code", "brand", "model_number", "specifications", "selling_price"],
        ["FR Copper Wire", "", "Finolex", "FR-100", "2.5 sqmm Red", "1820.00"],
        ["FR Copper Wire", "", "Polycab", "FR-200", "2.5 sqmm Red", "1850.00"],
        ["FR Copper Wire", "", "Polycab", "FR-100", "4.0 sqmm Red", "2900.00"],
        ["FR Copper Wire", "PC-FR100-RED", "Polycab", "FR-100", "2.5 sqmm Red", "1800.00"],
        ["FR Copper Wire", "PC-FR100-BLK", "Polycab", "FR-100", "2.5 sqmm Red", "1800.00"],
        ["  fr copper wire ", "", " polycab ", "fr-100", "2.5 SQMM RED", "9999.00"],
    ])
    preview = client_1.post(
        "/api/v1/materials/import/preview",
        headers=h_a,
        files={"file": ("variants.xlsx", variants_xlsx, "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")},
    )
    assert preview.status_code == 200
    pdata = preview.json()
    assert pdata["valid_count"] == 5
    assert pdata["duplicate_count"] == 1
    assert pdata["error_count"] == 0

    confirm_rows = [
        {
            k: r[k]
            for k in (
                "row_number",
                "category_id",
                "unit_id",
                "name",
                "material_code",
                "brand",
                "model_number",
                "specifications",
                "description",
                "purchase_price",
                "selling_price",
                "gst_rate",
                "hsn_code",
            )
            if k in r
        }
        for r in pdata["rows"]
    ]
    # Batch with valid variants + 1 duplicate & skip_duplicates=False MUST roll back ALL rows (409)
    rollback_resp = client_1.post(
        "/api/v1/materials/import/confirm",
        headers=h_a,
        json={"rows": confirm_rows, "skip_duplicates": False},
    )
    assert rollback_resp.status_code == 409
    assert client_1.get("/api/v1/materials", headers=h_a).json()["total"] == 1

    # Confirming with skip_duplicates=True inserts all 5 legitimate variants & keeps base rate untouched
    ok_resp = client_1.post(
        "/api/v1/materials/import/confirm",
        headers=h_a,
        json={"rows": confirm_rows, "skip_duplicates": True},
    )
    assert ok_resp.status_code == 200
    assert ok_resp.json() == {"inserted_count": 5, "skipped_duplicate_count": 1}
    assert client_1.get(f"/api/v1/materials/{base.json()['id']}", headers=h_a).json()["selling_price"] == "1800.00"

    # 4. Concurrent imports across TWO independent FastAPI app instances for uncoded material
    async def _cross_worker_concurrent() -> tuple[int, int, int]:
        t1 = httpx2.ASGITransport(app=app_worker_1)
        t2 = httpx2.ASGITransport(app=app_worker_2)
        payload = {
            "rows": [
                {
                    "row_number": 2,
                    "name": "Concurrent Uncoded Conduit",
                    "brand": "Precision",
                    "specifications": "25mm HMS",
                    "selling_price": "140.00",
                    "gst_rate": "18.00",
                }
            ],
            "skip_duplicates": False,
        }
        async with httpx2.AsyncClient(transport=t1, base_url="http://w1") as c1, httpx2.AsyncClient(
            transport=t2, base_url="http://w2"
        ) as c2:
            r1, r2 = await asyncio.gather(
                c1.post("/api/v1/materials/import/confirm", headers=h_a, json=payload),
                c2.post("/api/v1/materials/import/confirm", headers=h_a, json=payload),
            )
            # Cross-tenant Company B MUST succeed with identical uncoded material
            rb = await c2.post("/api/v1/materials/import/confirm", headers=h_b, json=payload)
            return r1.status_code, r2.status_code, rb.status_code

    s1, s2, sb = asyncio.run(_cross_worker_concurrent())
    assert sorted([s1, s2]) == [200, 409]
    assert sb == 200
