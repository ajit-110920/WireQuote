"""Real Supabase multi-tenant isolation, purchase-cost confidentiality, and RBAC tests for materials."""

from decimal import Decimal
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
def test_live_supabase_materials_cost_confidentiality_fks_and_rbac() -> None:
    ctx = _get_live_context()
    assert ctx is not None
    settings, e2e_env = ctx
    base_url = settings.normalized_supabase_url
    assert base_url and settings.supabase_publishable_key

    app = create_app(settings=settings)
    with TestClient(app) as api_client, httpx2.Client(
        timeout=60.0,
        transport=httpx2.HTTPTransport(retries=2),
    ) as http:
        token_a, _ = _supabase_sign_in(
            http, settings, e2e_env["E2E_USER_EMAIL"], e2e_env["E2E_USER_PASSWORD"]
        )
        token_b, user_b_id = _supabase_sign_in(
            http,
            settings,
            e2e_env["E2E_SECOND_USER_EMAIL"],
            e2e_env["E2E_SECOND_USER_PASSWORD"],
        )

        company_a_id = _ensure_company(api_client, token_a, "WireQuote E2E Primary", "E2P-")
        company_b_id = _ensure_company(api_client, token_b, "WireQuote E2E Tenant B", "E2TB-")

        owner_a_headers = {"Authorization": f"Bearer {token_a}", "X-Company-ID": company_a_id}
        owner_b_headers = {"Authorization": f"Bearer {token_b}", "X-Company-ID": company_b_id}

        # Reuse deterministic category/unit/material records to avoid test accumulation
        assert api_client.post("/api/v1/materials/bootstrap-defaults", headers=owner_a_headers).status_code == 200
        cats_a = api_client.get("/api/v1/materials/categories", headers=owner_a_headers).json()
        units_a = api_client.get("/api/v1/materials/units", headers=owner_a_headers).json()
        cat_a_id = cats_a[0]["id"]
        unit_a_id = units_a[0]["id"]

        assert api_client.post("/api/v1/materials/bootstrap-defaults", headers=owner_b_headers).status_code == 200
        cat_b_id = api_client.get("/api/v1/materials/categories", headers=owner_b_headers).json()[0]["id"]

        existing_resp = api_client.get(
            "/api/v1/materials?status=all&search=WQ-E2E-MAT-01",
            headers=owner_a_headers,
        )
        assert existing_resp.status_code == 200
        existing = [
            row
            for row in existing_resp.json()["items"]
            if row.get("material_code") == "WQ-E2E-MAT-01"
        ]
        if existing:
            material_a_id = existing[0]["id"]
            if not existing[0]["is_active"]:
                assert api_client.post(f"/api/v1/materials/{material_a_id}/restore", headers=owner_a_headers).status_code == 200
            assert api_client.patch(
                f"/api/v1/materials/{material_a_id}",
                headers=owner_a_headers,
                json={"purchase_price": "185.40", "selling_price": "240.00"},
            ).status_code == 200
        else:
            created = api_client.post(
                "/api/v1/materials",
                headers=owner_a_headers,
                json={
                    "category_id": cat_a_id,
                    "unit_id": unit_a_id,
                    "name": "WireQuote E2E Material",
                    "material_code": "WQ-E2E-MAT-01",
                    "brand": "E2E Brand",
                    "purchase_price": "185.40",
                    "selling_price": "240.00",
                    "gst_rate": "18.00",
                },
            )
            assert created.status_code == 201
            material_a_id = created.json()["id"]

        try:
            http.delete(
                f"{base_url}/rest/v1/company_members",
                params={"company_id": f"eq.{company_a_id}", "user_id": f"eq.{user_b_id}"},
                headers=_rest_headers(settings, token_a),
            )

            # 1. Cross-company composite FK rejection (FastAPI + Direct PostgREST)
            assert (
                api_client.post(
                    "/api/v1/materials",
                    headers=owner_a_headers,
                    json={
                        "category_id": cat_b_id,
                        "unit_id": unit_a_id,
                        "name": "Cross Co FK Blocked",
                        "selling_price": "10.00",
                    },
                ).status_code
                == 422
            )
            assert (
                http.post(
                    f"{base_url}/rest/v1/materials",
                    headers=_rest_headers(settings, token_a),
                    json={
                        "company_id": company_a_id,
                        "category_id": cat_b_id,
                        "name": "Direct PostgREST Cross Co FK Blocked",
                        "created_by": api_client.get("/api/v1/auth/me", headers=owner_a_headers).json()["user_id"],
                    },
                ).status_code
                in (400, 409)
            )

            # 1b. Category & unit management (reuse custom records)
            existing_cats = api_client.get("/api/v1/materials/categories?status=all", headers=owner_a_headers).json()
            custom_cat = next((c for c in existing_cats if c["name"] == "E2E Custom Category"), None)
            if not custom_cat:
                c_resp = api_client.post("/api/v1/materials/categories", headers=owner_a_headers, json={"name": "E2E Custom Category", "description": "Live category"})
                assert c_resp.status_code == 201
                custom_cat = c_resp.json()
            assert api_client.patch(f"/api/v1/materials/categories/{custom_cat['id']}", headers=owner_a_headers, json={"description": "Live verified category"}).status_code == 200

            existing_units = api_client.get("/api/v1/materials/units?status=all", headers=owner_a_headers).json()
            custom_unit = next((u for u in existing_units if u["name"] == "E2E Custom Pack"), None)
            if not custom_unit:
                u_resp = api_client.post("/api/v1/materials/units", headers=owner_a_headers, json={"name": "E2E Custom Pack", "symbol": "e2epk"})
                assert u_resp.status_code == 201

            # 2. Cross-tenant & anonymous isolation (including embedded PostgREST joins)
            assert api_client.get(f"/api/v1/materials/{material_a_id}", headers=owner_b_headers).status_code == 404
            assert api_client.get("/api/v1/materials", headers={"Authorization": f"Bearer {token_b}", "X-Company-ID": company_a_id}).status_code == 403
            assert http.get(f"{base_url}/rest/v1/materials", params={"select": "id"}, headers=_rest_headers(settings, None)).status_code in (401, 403)
            assert http.get(f"{base_url}/rest/v1/material_costs", params={"material_id": f"eq.{material_a_id}"}, headers=_rest_headers(settings, token_b)).json() == []
            assert http.get(
                f"{base_url}/rest/v1/materials",
                params={"id": f"eq.{material_a_id}", "select": "id,material_costs(purchase_price)"},
                headers=_rest_headers(settings, token_b),
            ).json() == []

            # 3. Permanent DELETE and immutable audit fields blocked even for owner
            assert http.delete(f"{base_url}/rest/v1/materials", params={"id": f"eq.{material_a_id}"}, headers=_rest_headers(settings, token_a)).status_code in (401, 403)
            assert http.patch(f"{base_url}/rest/v1/materials", params={"id": f"eq.{material_a_id}"}, headers=_rest_headers(settings, token_a), json={"company_id": company_b_id}).status_code in (400, 403)
            assert http.patch(f"{base_url}/rest/v1/materials", params={"id": f"eq.{material_a_id}"}, headers=_rest_headers(settings, token_a), json={"created_by": str(uuid4())}).status_code in (400, 403)

            # 3b. Live Excel export (owner sees cost column) & import preview/confirm duplicate protection
            from io import BytesIO
            from openpyxl import Workbook, load_workbook

            owner_exp = api_client.get("/api/v1/materials/export", headers=owner_a_headers)
            assert owner_exp.status_code == 200
            owner_wb = load_workbook(BytesIO(owner_exp.content))
            assert "purchase_price" in [c.value for c in owner_wb.active[1]]

            wb_dup = Workbook()
            ws_dup = wb_dup.active
            ws_dup.append(["name", "material_code", "purchase_price", "selling_price", "gst_rate"])
            ws_dup.append(["Duplicate Probe", "WQ-E2E-MAT-01", "999.00", "999.00", "18"])
            dup_buf = BytesIO()
            wb_dup.save(dup_buf)

            preview_dup = api_client.post(
                "/api/v1/materials/import/preview",
                headers=owner_a_headers,
                files={"file": ("dup.xlsx", dup_buf.getvalue(), "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")},
            )
            assert preview_dup.status_code == 200
            assert preview_dup.json()["duplicate_count"] == 1
            dup_raw = preview_dup.json()["rows"][0]
            dup_row = {
                k: dup_raw[k]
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
                if k in dup_raw
            }
            assert (
                api_client.post(
                    "/api/v1/materials/import/confirm",
                    headers=owner_a_headers,
                    json={"rows": [dup_row], "skip_duplicates": False},
                ).status_code
                == 409
            )
            assert (
                api_client.post(
                    "/api/v1/materials/import/confirm",
                    headers=owner_a_headers,
                    json={"rows": [dup_row], "skip_duplicates": True},
                ).json()
                == {"inserted_count": 0, "skipped_duplicate_count": 1}
            )
            assert (
                api_client.post(
                    "/api/v1/materials/import/confirm",
                    headers=owner_a_headers,
                    json={"rows": [{**dup_row, "category_id": cat_b_id}], "skip_duplicates": True},
                ).status_code
                == 422
            )

            # 3c. Uncoded duplicate protection, legitimate variants, rollback & independent-connection concurrency (Migration 0007)
            from concurrent.futures import ThreadPoolExecutor

            wb_uncoded = Workbook()
            ws_unc = wb_uncoded.active
            ws_unc.append(["name", "brand", "model_number", "specifications", "selling_price"])
            ws_unc.append(["WireQuote E2E Uncoded Variant", "Polycab", "M-100", "2.5 sqmm Red", "110.00"])
            unc_buf = BytesIO()
            wb_uncoded.save(unc_buf)
            prev_unc = api_client.post(
                "/api/v1/materials/import/preview",
                headers=owner_a_headers,
                files={"file": ("uncoded.xlsx", unc_buf.getvalue(), "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")},
            )
            assert prev_unc.status_code == 200
            unc_raw = prev_unc.json()["rows"][0]
            unc_confirm_row = {
                k: unc_raw[k]
                for k in ("row_number", "category_id", "unit_id", "name", "material_code", "brand", "model_number", "specifications", "description", "purchase_price", "selling_price", "gst_rate", "hsn_code")
                if k in unc_raw
            }
            if unc_raw["status"] == "valid":
                assert api_client.post("/api/v1/materials/import/confirm", headers=owner_a_headers, json={"rows": [unc_confirm_row], "skip_duplicates": False}).json()["inserted_count"] == 1

            # Legitimate variants differing by brand, model_number, specifications, or distinct material_code MUST succeed
            wb_variants = Workbook()
            ws_var = wb_variants.active
            ws_var.append(["name", "material_code", "brand", "model_number", "specifications", "selling_price"])
            ws_var.append(["WireQuote E2E Uncoded Variant", "", "Havells", "M-100", "2.5 sqmm Red", "112.00"])
            ws_var.append(["WireQuote E2E Uncoded Variant", "", "Polycab", "M-101", "2.5 sqmm Red", "114.00"])
            ws_var.append(["WireQuote E2E Uncoded Variant", "", "Polycab", "M-100", "4.0 sqmm Black", "116.00"])
            ws_var.append(["WireQuote E2E Uncoded Variant", "WQ-E2E-MAT-VAR-01", "Polycab", "M-100", "2.5 sqmm Red", "118.00"])
            var_buf = BytesIO()
            wb_variants.save(var_buf)
            prev_var = api_client.post(
                "/api/v1/materials/import/preview",
                headers=owner_a_headers,
                files={"file": ("variants.xlsx", var_buf.getvalue(), "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")},
            )
            assert prev_var.status_code == 200
            for var_raw in prev_var.json()["rows"]:
                assert var_raw["status"] in ("valid", "duplicate_existing")
            valid_var_rows = [
                {
                    k: r[k]
                    for k in ("row_number", "category_id", "unit_id", "name", "material_code", "brand", "model_number", "specifications", "description", "purchase_price", "selling_price", "gst_rate", "hsn_code")
                    if k in r
                }
                for r in prev_var.json()["rows"]
                if r["status"] == "valid"
            ]
            if valid_var_rows:
                assert (
                    api_client.post(
                        "/api/v1/materials/import/confirm",
                        headers=owner_a_headers,
                        json={"rows": valid_var_rows, "skip_duplicates": False},
                    ).json()["inserted_count"]
                    == len(valid_var_rows)
                )

            # Transactional rollback + concurrent independent-connection imports hitting PostgreSQL advisory locks
            probe_suffix = uuid4().hex[:8]
            conc_probe_name = f"WQ-E2E-CONC-MAT-{probe_suffix}"
            conc_payload = {
                "rows": [
                    {**unc_confirm_row, "row_number": 2, "name": conc_probe_name, "selling_price": "55.00"},
                    {
                        **unc_confirm_row,
                        "row_number": 3,
                        "name": "  wirequote e2e uncoded variant ",
                        "brand": " polycab ",
                        "model_number": "m-100",
                        "specifications": "2.5 SQMM RED",
                    },
                ],
                "skip_duplicates": False,
            }

            def _post_confirm_independent(payload: dict) -> int:
                independent_app = create_app(settings=settings)
                with TestClient(independent_app) as c:
                    return c.post("/api/v1/materials/import/confirm", headers=owner_a_headers, json=payload).status_code

            with ThreadPoolExecutor(max_workers=2) as pool:
                f1 = pool.submit(_post_confirm_independent, conc_payload)
                f2 = pool.submit(_post_confirm_independent, conc_payload)
                assert (f1.result(), f2.result()) == (409, 409)

            # Confirm row 1 rolled back completely across both concurrent transactions
            assert api_client.get(f"/api/v1/materials?status=all&search={conc_probe_name}", headers=owner_a_headers).json()["items"] == []

            # Concurrent direct PostgREST RPC connections: skip_duplicates=True preserves rates; skip_duplicates=False rolls back cleanly (409)
            rpc_probe_name = f"WQ-E2E-RPC-RB-{probe_suffix}"
            def _post_rpc(skip: bool) -> int:
                with httpx2.Client(timeout=30.0) as c:
                    rows = (
                        [{**unc_confirm_row, "name": "WIREQUOTE E2E UNCODED VARIANT", "selling_price": "999.00"}]
                        if skip
                        else [
                            {**unc_confirm_row, "name": rpc_probe_name, "selling_price": "45.00"},
                            {**unc_confirm_row, "name": "  wirequote e2e uncoded variant "},
                        ]
                    )
                    resp = c.post(
                        f"{base_url}/rest/v1/rpc/import_materials_batch",
                        headers=_rest_headers(settings, token_a),
                        json={
                            "p_company_id": company_a_id,
                            "p_rows": rows,
                            "p_skip_duplicates": skip,
                        },
                    )
                    if skip:
                        assert resp.status_code == 200
                        assert resp.json() == {"inserted_count": 0, "skipped_duplicate_count": 1}
                    return resp.status_code

            with ThreadPoolExecutor(max_workers=2) as pool:
                rf1 = pool.submit(_post_rpc, True)
                rf2 = pool.submit(_post_rpc, True)
                assert (rf1.result(), rf2.result()) == (200, 200)

                rb1 = pool.submit(_post_rpc, False)
                rb2 = pool.submit(_post_rpc, False)
                assert (rb1.result(), rb2.result()) == (409, 409)

            assert api_client.get(f"/api/v1/materials?status=all&search={rpc_probe_name}", headers=owner_a_headers).json()["items"] == []

            # Verify old 2-arg overload is gone (no PGRST203 300 ambiguity when defaulting p_skip_duplicates) & auth enforced
            two_key_rpc = http.post(
                f"{base_url}/rest/v1/rpc/import_materials_batch",
                headers=_rest_headers(settings, token_a),
                json={"p_company_id": company_a_id, "p_rows": [unc_confirm_row]},
            )
            assert two_key_rpc.status_code == 409
            assert (
                http.post(
                    f"{base_url}/rest/v1/rpc/import_materials_batch",
                    headers=_rest_headers(settings, None),
                    json={"p_company_id": company_a_id, "p_rows": [unc_confirm_row], "p_skip_duplicates": True},
                ).status_code
                in (401, 403)
            )
            assert (
                http.post(
                    f"{base_url}/rest/v1/rpc/import_materials_batch",
                    headers=_rest_headers(settings, token_b),
                    json={"p_company_id": company_a_id, "p_rows": [unc_confirm_row], "p_skip_duplicates": True},
                ).status_code
                == 403
            )

            # Cross-tenant Company B CAN import identical uncoded material inside Company B
            prev_b = api_client.post(
                "/api/v1/materials/import/preview",
                headers=owner_b_headers,
                files={"file": ("uncoded_b.xlsx", unc_buf.getvalue(), "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")},
            )
            assert prev_b.status_code == 200
            if prev_b.json()["rows"][0]["status"] == "valid":
                b_raw = prev_b.json()["rows"][0]
                b_row = {k: b_raw[k] for k in unc_confirm_row if k in b_raw}
                assert api_client.post("/api/v1/materials/import/confirm", headers=owner_b_headers, json={"rows": [b_row], "skip_duplicates": False}).json()["inserted_count"] == 1

            # 4. Estimator: CANNOT read/write purchase_price or archive even via direct PostgREST/joins/export
            assert (
                http.post(
                    f"{base_url}/rest/v1/company_members",
                    headers=_rest_headers(settings, token_a, prefer="return=representation"),
                    json={"company_id": company_a_id, "user_id": user_b_id, "role": "estimator"},
                ).status_code
                in (200, 201)
            )
            est_headers = {"Authorization": f"Bearer {token_b}", "X-Company-ID": company_a_id}
            est_get = api_client.get(f"/api/v1/materials/{material_a_id}", headers=est_headers)
            assert est_get.status_code == 200
            assert "purchase_price" not in est_get.json()
            assert api_client.patch(f"/api/v1/materials/{material_a_id}", headers=est_headers, json={"purchase_price": "99.00"}).status_code == 403
            assert api_client.post(f"/api/v1/materials/{material_a_id}/archive", headers=est_headers).status_code == 403
            assert api_client.get("/api/v1/materials/import/template", headers=est_headers).status_code == 403

            est_exp = api_client.get("/api/v1/materials/export", headers=est_headers)
            assert est_exp.status_code == 200
            est_wb = load_workbook(BytesIO(est_exp.content))
            assert "purchase_price" not in [c.value for c in est_wb.active[1]]

            # Direct PostgREST & embedded join cost bypass attempts MUST return empty / 403 and keep 185.40 unchanged
            assert http.get(f"{base_url}/rest/v1/material_costs", params={"material_id": f"eq.{material_a_id}"}, headers=_rest_headers(settings, token_b)).json() == []
            est_join = http.get(
                f"{base_url}/rest/v1/materials",
                params={"id": f"eq.{material_a_id}", "select": "id,material_costs(purchase_price)"},
                headers=_rest_headers(settings, token_b),
            )
            assert est_join.status_code == 200
            assert est_join.json()[0]["material_costs"] == []
            # RLS UPDATE USING(is_company_admin) filters out non-admin rows (returns [] / 0 updated rows)
            cost_patch = http.patch(
                f"{base_url}/rest/v1/material_costs",
                params={"material_id": f"eq.{material_a_id}"},
                headers=_rest_headers(settings, token_b, prefer="return=representation"),
                json={"purchase_price": 1.00},
            )
            assert cost_patch.status_code in (200, 204, 403)
            if cost_patch.status_code == 200:
                assert cost_patch.json() == []
            assert http.post(
                f"{base_url}/rest/v1/material_costs",
                headers=_rest_headers(settings, token_b),
                json={"material_id": material_a_id, "company_id": company_a_id, "purchase_price": 1.00, "updated_by": user_b_id},
            ).status_code in (401, 403)
            assert Decimal(str(api_client.get(f"/api/v1/materials/{material_a_id}", headers=owner_a_headers).json()["purchase_price"])) == Decimal("185.40")
            assert http.patch(f"{base_url}/rest/v1/materials", params={"id": f"eq.{material_a_id}"}, headers=_rest_headers(settings, token_b), json={"is_active": False}).status_code in (400, 403)
            assert (
                http.post(
                    f"{base_url}/rest/v1/rpc/import_materials_batch",
                    headers=_rest_headers(settings, token_b),
                    json={"p_company_id": company_a_id, "p_rows": [unc_confirm_row], "p_skip_duplicates": True},
                ).status_code
                == 403
            )

            # 5. Viewer: strictly read-only, no export, no costs (direct or embedded join)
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
            v_get = api_client.get(f"/api/v1/materials/{material_a_id}", headers=viewer_headers)
            assert v_get.status_code == 200
            assert "purchase_price" not in v_get.json()
            assert api_client.get("/api/v1/materials/export", headers=viewer_headers).status_code == 403
            assert api_client.post("/api/v1/materials", headers=viewer_headers, json={"name": "Viewer Denied", "selling_price": "10.00"}).status_code == 403
            assert http.get(f"{base_url}/rest/v1/material_costs", params={"material_id": f"eq.{material_a_id}"}, headers=_rest_headers(settings, token_b)).json() == []
            viewer_join = http.get(
                f"{base_url}/rest/v1/materials",
                params={"id": f"eq.{material_a_id}", "select": "id,material_costs(purchase_price)"},
                headers=_rest_headers(settings, token_b),
            )
            assert viewer_join.status_code == 200
            assert viewer_join.json()[0]["material_costs"] == []

            # 6. Admin: sees cost, can archive & restore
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
            assert Decimal(str(api_client.get(f"/api/v1/materials/{material_a_id}", headers=admin_headers).json()["purchase_price"])) == Decimal("185.40")
            assert api_client.post(f"/api/v1/materials/{material_a_id}/archive", headers=admin_headers).json()["is_active"] is False
            assert api_client.post(f"/api/v1/materials/{material_a_id}/restore", headers=admin_headers).json()["is_active"] is True
        finally:
            http.delete(
                f"{base_url}/rest/v1/company_members",
                params={"company_id": f"eq.{company_a_id}", "user_id": f"eq.{user_b_id}"},
                headers=_rest_headers(settings, token_a),
            )
