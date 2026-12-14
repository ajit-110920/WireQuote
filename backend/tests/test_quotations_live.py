"""Real Supabase multi-tenant isolation, atomic numbering, concurrency & RBAC tests for quotations."""

from concurrent.futures import ThreadPoolExecutor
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


def _ensure_company(api_client: TestClient, token: str, name: str, prefix: str) -> str:
    me_resp = api_client.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {token}"})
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
def test_live_supabase_quotations_numbering_concurrency_snapshots_and_rbac() -> None:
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

        # Reuse deterministic customer, material & service in Company A & Company B
        cust_a_list = api_client.get("/api/v1/customers?status=all&search=WireQuote%20E2E%20Customer", headers=owner_a_headers).json()["items"]
        if cust_a_list:
            cust_a_id = cust_a_list[0]["id"]
            if not cust_a_list[0]["is_active"]:
                api_client.post(f"/api/v1/customers/{cust_a_id}/restore", headers=owner_a_headers)
        else:
            cust_a_id = api_client.post(
                "/api/v1/customers",
                headers=owner_a_headers,
                json={"customer_type": "business", "name": "WireQuote E2E Customer", "state": "Maharashtra"},
            ).json()["id"]

        cust_b_list = api_client.get("/api/v1/customers?status=all", headers=owner_b_headers).json()["items"]
        if cust_b_list:
            cust_b_id = cust_b_list[0]["id"]
        else:
            cust_b_id = api_client.post(
                "/api/v1/customers",
                headers=owner_b_headers,
                json={"customer_type": "individual", "name": "Tenant B Customer", "state": "Karnataka"},
            ).json()["id"]

        mat_a_list = api_client.get("/api/v1/materials?status=active", headers=owner_a_headers).json()["items"]
        mat_a_id = mat_a_list[0]["id"] if mat_a_list else api_client.post(
            "/api/v1/materials",
            headers=owner_a_headers,
            json={"name": "WireQuote E2E Quote Mat", "selling_price": "200.00", "gst_rate": "18.00"},
        ).json()["id"]

        srv_a_list = api_client.get("/api/v1/services?status=active", headers=owner_a_headers).json()["items"]
        srv_a_id = srv_a_list[0]["id"] if srv_a_list else api_client.post(
            "/api/v1/services",
            headers=owner_a_headers,
            json={"name": "WireQuote E2E Quote Srv", "selling_price": "500.00", "gst_rate": "18.00"},
        ).json()["id"]

        base_quote_payload = {
            "customer_id": cust_a_id,
            "title": "WireQuote E2E Live Draft",
            "quotation_date": "2026-12-14",
            "validity_date": "2026-12-29",
            "company_state": "Maharashtra",
            "place_of_supply_state": "Maharashtra",
            "gst_pricing_mode": "exclusive",
            "tax_mode": "auto",
            "discount_type": "percentage",
            "discount_value": "5.00",
            "internal_notes": "Live Confidential Internal Note",
            "sections": [{"client_key": "s1", "title": "Distribution Board", "sort_order": 0}],
            "items": [
                {
                    "section_key": "s1",
                    "item_type": "material",
                    "material_id": mat_a_id,
                    "name": "Snapshot Mat Line",
                    "unit_name": "Nos",
                    "quantity": "2.500",
                    "unit_price": "200.00",
                    "discount_type": "none",
                    "discount_value": "0.00",
                    "tax_treatment": "taxable",
                    "gst_rate": "18.00",
                    "sort_order": 0,
                },
                {
                    "section_key": "s1",
                    "item_type": "service",
                    "service_id": srv_a_id,
                    "name": "Snapshot Srv Line",
                    "unit_name": "Job",
                    "quantity": "1.000",
                    "unit_price": "500.00",
                    "discount_type": "none",
                    "discount_value": "0.00",
                    "tax_treatment": "taxable",
                    "gst_rate": "12.00",
                    "sort_order": 1,
                },
            ],
        }

        created_q = api_client.post("/api/v1/quotations", headers=owner_a_headers, json=base_quote_payload)
        assert created_q.status_code == 201
        q_data = created_q.json()
        quote_id = q_data["id"]
        quote_number = q_data["quotation_number"]
        assert q_data["version"] == 1
        assert "purchase_price" not in created_q.text and "cost_price" not in created_q.text

        try:
            http.delete(
                f"{base_url}/rest/v1/company_members",
                params={"company_id": f"eq.{company_a_id}", "user_id": f"eq.{user_b_id}"},
                headers=_rest_headers(settings, token_a),
            )

            # 1. Atomic concurrent creation across independent app connections yields unique quote numbers
            def _create_concurrent() -> tuple[str, str]:
                ind_app = create_app(settings=settings)
                with TestClient(ind_app) as c:
                    resp = c.post("/api/v1/quotations", headers=owner_a_headers, json=base_quote_payload)
                    assert resp.status_code == 201
                    body = resp.json()
                    return body["id"], body["quotation_number"]

            with ThreadPoolExecutor(max_workers=2) as pool:
                f1 = pool.submit(_create_concurrent)
                f2 = pool.submit(_create_concurrent)
                (id1, n1), (id2, n2) = f1.result(), f2.result()
                assert n1 != n2 and n1 != quote_number
                api_client.post(f"/api/v1/quotations/{id1}/archive", headers=owner_a_headers)
                api_client.post(f"/api/v1/quotations/{id2}/archive", headers=owner_a_headers)

            # 2. Optimistic concurrency: update v1 -> v2, stale v1 -> 409 Conflict
            upd = api_client.put(
                f"/api/v1/quotations/{quote_id}",
                headers=owner_a_headers,
                json={**base_quote_payload, "expected_version": 1, "title": "WireQuote E2E Live Draft v2"},
            )
            assert upd.status_code == 200
            assert upd.json()["version"] == 2
            assert upd.json()["quotation_number"] == quote_number

            stale = api_client.put(
                f"/api/v1/quotations/{quote_id}",
                headers=owner_a_headers,
                json={**base_quote_payload, "expected_version": 1, "title": "Stale Attempt"},
            )
            assert stale.status_code == 409

            # 3. Cross-company customer FK, permanent DELETE, immutable number blocked
            assert api_client.put(
                f"/api/v1/quotations/{quote_id}",
                headers=owner_a_headers,
                json={**base_quote_payload, "customer_id": cust_b_id, "expected_version": 2},
            ).status_code == 422
            assert http.delete(f"{base_url}/rest/v1/quotations", params={"id": f"eq.{quote_id}"}, headers=_rest_headers(settings, token_a)).status_code in (401, 403)
            assert http.patch(f"{base_url}/rest/v1/quotations", params={"id": f"eq.{quote_id}"}, headers=_rest_headers(settings, token_a), json={"quotation_number": "HACK-0001"}).status_code in (400, 403)

            # 3b. Direct PostgREST & direct save_quotation_draft RPC financial-integrity tamper resistance (Migration 0009)
            assert (
                http.post(
                    f"{base_url}/rest/v1/quotations",
                    headers=_rest_headers(settings, token_a),
                    json={
                        "company_id": company_a_id,
                        "customer_id": cust_a_id,
                        "quotation_number": "TAMPER-DIRECT-01",
                        "sequence_number": 99999,
                        "title": "Direct Bypass Probe",
                        "customer_name_snapshot": "Forged Name",
                        "grand_total": 1.00,
                    },
                ).status_code
                in (401, 403)
            )
            assert (
                http.patch(
                    f"{base_url}/rest/v1/quotations",
                    params={"id": f"eq.{quote_id}"},
                    headers=_rest_headers(settings, token_a),
                    json={"grand_total": 1.00, "tax_amount": 0.00, "is_active": False},
                ).status_code
                in (400, 403)
            )
            # Even with custom session header or direct PostgREST table update, table privileges block direct writes
            assert (
                http.post(
                    f"{base_url}/rest/v1/quotation_items",
                    headers=_rest_headers(settings, token_a),
                    json={
                        "company_id": company_a_id,
                        "quotation_id": quote_id,
                        "item_type": "custom",
                        "name": "Forged Item",
                        "quantity": 1,
                        "unit_price": 100,
                        "gst_rate": 18,
                        "line_total": 1.00,
                        "sort_order": 99,
                    },
                ).status_code
                in (401, 403)
            )

            # Live parity check: calling save_quotation_draft RPC directly with manipulated totals/snapshots
            # recomputes inclusive/exclusive/mixed GST identically to Python and preserves header-item reconciliation
            direct_rpc = http.post(
                f"{base_url}/rest/v1/rpc/save_quotation_draft",
                headers=_rest_headers(settings, token_a),
                json={
                    "p_company_id": company_a_id,
                    "p_quotation_id": quote_id,
                    "p_expected_version": 2,
                    "p_header": {
                        "customer_id": cust_a_id,
                        "title": "Direct RPC Authoritative Parity Check",
                        "quotation_date": "2026-12-14",
                        "company_state": "Maharashtra",
                        "place_of_supply_state": "Maharashtra",
                        "gst_pricing_mode": "exclusive",
                        "tax_mode": "auto",
                        "discount_type": "fixed",
                        "discount_value": "20.01",
                        "customer_name_snapshot": "FORGED CLIENT SNAPSHOT",
                        "gross_subtotal": "0.00",
                        "tax_amount": "0.00",
                        "grand_total": "1.00",
                    },
                    "p_sections": [],
                    "p_items": [
                        {
                            "item_type": "custom",
                            "name": "Parity Switchgear 18%",
                            "unit_name": "Nos",
                            "quantity": "1.000",
                            "unit_price": "100.00",
                            "tax_treatment": "taxable",
                            "gst_rate": "18.00",
                            "line_total": "0.01",
                            "sort_order": 0,
                        },
                        {
                            "item_type": "custom",
                            "name": "Parity Earthing 5%",
                            "unit_name": "Nos",
                            "quantity": "1.000",
                            "unit_price": "100.00",
                            "tax_treatment": "taxable",
                            "gst_rate": "5.00",
                            "line_total": "0.01",
                            "sort_order": 1,
                        },
                        {
                            "item_type": "custom",
                            "name": "Parity Exempt",
                            "unit_name": "Nos",
                            "quantity": "1.000",
                            "unit_price": "100.00",
                            "tax_treatment": "exempt",
                            "gst_rate": "0.00",
                            "line_total": "0.01",
                            "sort_order": 2,
                        },
                    ],
                    "p_internal_notes": "Live Confidential Internal Note",
                },
            )
            assert direct_rpc.status_code == 200
            assert direct_rpc.json()["version"] == 3
            reloaded_parity = api_client.get(f"/api/v1/quotations/{quote_id}", headers=owner_a_headers).json()
            assert reloaded_parity["customer_name_snapshot"] != "FORGED CLIENT SNAPSHOT"
            assert Decimal(str(reloaded_parity["gross_subtotal"])) == Decimal("300.00")
            assert Decimal(str(reloaded_parity["quote_discount_amount"])) == Decimal("20.01")
            assert Decimal(str(reloaded_parity["taxable_amount"])) == Decimal("279.99")
            assert Decimal(str(reloaded_parity["tax_amount"])) == Decimal("20.70")
            assert Decimal(str(reloaded_parity["cgst_amount"])) == Decimal("10.35")
            assert Decimal(str(reloaded_parity["sgst_amount"])) == Decimal("10.35")
            assert Decimal(str(reloaded_parity["grand_total"])) == Decimal("300.69")
            assert sum((Decimal(str(it["line_total"])) for it in reloaded_parity["items"]), Decimal("0.00")) == Decimal("300.69")

            # Live inclusive + fractional parity check against /quotations/calculate -> version=4
            inc_items = [
                {
                    "item_type": "custom",
                    "name": "Inclusive Fractional Conduit",
                    "unit_name": "Meter",
                    "quantity": "12.345",
                    "unit_price": "118.00",
                    "discount_type": "percentage",
                    "discount_value": "5.00",
                    "tax_treatment": "taxable",
                    "gst_rate": "18.00",
                    "sort_order": 0,
                }
            ]
            calc_preview = api_client.post(
                "/api/v1/quotations/calculate",
                headers=owner_a_headers,
                json={
                    "company_state": "Maharashtra",
                    "place_of_supply_state": "Karnataka",
                    "gst_pricing_mode": "inclusive",
                    "tax_mode": "auto",
                    "discount_type": "none",
                    "discount_value": "0.00",
                    "items": inc_items,
                },
            ).json()
            inc_saved = api_client.put(
                f"/api/v1/quotations/{quote_id}",
                headers=owner_a_headers,
                json={
                    "customer_id": cust_a_id,
                    "expected_version": 3,
                    "title": "Live Inclusive Fractional Parity Check",
                    "quotation_date": "2026-12-14",
                    "company_state": "Maharashtra",
                    "place_of_supply_state": "Karnataka",
                    "gst_pricing_mode": "inclusive",
                    "tax_mode": "auto",
                    "discount_type": "none",
                    "discount_value": "0.00",
                    "internal_notes": "Live Confidential Internal Note",
                    "sections": [],
                    "items": inc_items,
                },
            ).json()
            assert Decimal(str(inc_saved["grand_total"])) == Decimal(str(calc_preview["grand_total"]))
            assert Decimal(str(inc_saved["igst_amount"])) == Decimal(str(calc_preview["igst_amount"]))

            # Estimator direct set_quotation_active_state RPC call must return 403 once estimator is assigned below
            # (also tested in section 5 via API + direct RPC)

            # 4. Cross-tenant & anonymous isolation (including PostgREST internal_notes & sequences)
            assert api_client.get(f"/api/v1/quotations/{quote_id}", headers=owner_b_headers).status_code == 404
            assert api_client.get("/api/v1/quotations", headers={"Authorization": f"Bearer {token_b}", "X-Company-ID": company_a_id}).status_code == 403
            assert http.get(f"{base_url}/rest/v1/quotations", params={"id": f"eq.{quote_id}"}, headers=_rest_headers(settings, None)).status_code in (401, 403)
            assert http.get(f"{base_url}/rest/v1/quotation_internal_notes", params={"quotation_id": f"eq.{quote_id}"}, headers=_rest_headers(settings, token_b)).json() == []

            # 5. Estimator & Viewer RBAC
            http.post(
                f"{base_url}/rest/v1/company_members",
                headers=_rest_headers(settings, token_a, prefer="return=representation"),
                json={"company_id": company_a_id, "user_id": user_b_id, "role": "estimator"},
            )
            est_headers = {"Authorization": f"Bearer {token_b}", "X-Company-ID": company_a_id}
            assert api_client.get(f"/api/v1/quotations/{quote_id}", headers=est_headers).json()["internal_notes"] == "Live Confidential Internal Note"
            assert api_client.patch("/api/v1/quotations/numbering", headers=est_headers, json={"prefix": "BAD-", "separator": "-", "use_financial_year": True, "financial_year_format": "YY-YY", "sequence_padding": 4, "starting_number": 1}).status_code == 403
            assert api_client.post(f"/api/v1/quotations/{quote_id}/archive", headers=est_headers).status_code == 403
            assert (
                http.post(
                    f"{base_url}/rest/v1/rpc/set_quotation_active_state",
                    headers=_rest_headers(settings, token_b),
                    json={"p_company_id": company_a_id, "p_quotation_id": quote_id, "p_is_active": False},
                ).status_code
                == 403
            )

            http.patch(
                f"{base_url}/rest/v1/company_members",
                params={"company_id": f"eq.{company_a_id}", "user_id": f"eq.{user_b_id}"},
                headers=_rest_headers(settings, token_a),
                json={"role": "viewer"},
            )
            viewer_headers = {"Authorization": f"Bearer {token_b}", "X-Company-ID": company_a_id}
            v_detail = api_client.get(f"/api/v1/quotations/{quote_id}", headers=viewer_headers)
            assert v_detail.status_code == 200
            assert "internal_notes" not in v_detail.json()
            assert http.get(f"{base_url}/rest/v1/quotation_internal_notes", params={"quotation_id": f"eq.{quote_id}"}, headers=_rest_headers(settings, token_b)).json() == []
            assert api_client.post("/api/v1/quotations", headers=viewer_headers, json=base_quote_payload).status_code == 403
            assert Decimal(str(v_detail.json()["grand_total"])) > Decimal("0")

            # Cleanly archive created draft so test runs don't clutter active queue
            api_client.post(f"/api/v1/quotations/{quote_id}/archive", headers=owner_a_headers)
        finally:
            http.delete(
                f"{base_url}/rest/v1/company_members",
                params={"company_id": f"eq.{company_a_id}", "user_id": f"eq.{user_b_id}"},
                headers=_rest_headers(settings, token_a),
            )
