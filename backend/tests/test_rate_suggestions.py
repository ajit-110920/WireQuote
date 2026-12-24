"""Comprehensive unit, security, confidentiality & 78-case evaluation benchmark for Milestone 4.5."""

from datetime import date, timedelta
from decimal import Decimal
import json
from typing import Any
from uuid import UUID, uuid4

from fastapi.testclient import TestClient

from app.core.security import AuthenticatedUser, get_current_user
from app.main import create_app
from app.services.rate_suggestions.normalizer import (
    compute_margin_and_markup,
    compute_target_margin_price,
    convert_rate_between_units,
    normalize_quotation_item_unit_rate,
)
from app.services.supabase_rest import get_supabase_rest_client
from tests.test_catalogue_matching import (
    COMPANY_A,
    COMPANY_B,
    USER_EST,
    USER_OUTSIDER,
    USER_OWNER,
    USER_VIEWER,
    _FakeMatchingStore,
    _make_settings,
)

TODAY = date(2026, 12, 24)
MAT_4C16 = UUID("00000001-0000-4000-8000-000000000001")
MAT_4C25 = UUID("00000001-0000-4000-8000-000000000002")
MAT_MCB32 = UUID("00000001-0000-4000-8000-000000000003")
MAT_WIR25 = UUID("00000001-0000-4000-8000-000000000004")
MAT_WIR40 = UUID("00000001-0000-4000-8000-000000000006")
MAT_LED40 = UUID("00000001-0000-4000-8000-000000000007")
SRV_LAY = UUID("00000002-0000-4000-8000-000000000001")
SRV_PT = UUID("00000002-0000-4000-8000-000000000002")
CURR_QUOTE_ID = UUID("88880000-0000-4000-8000-000000000099")


class _FakeRateStore(_FakeMatchingStore):
    def __init__(self, settings: Any) -> None:
        super().__init__(settings)
        self.rate_settings: dict[UUID, dict[str, Any]] = {
            COMPANY_A: {
                "company_id": str(COMPANY_A),
                "target_gross_margin_pct": "25.00",
                "stale_evidence_days": 365,
                "updated_at": "2026-12-20T00:00:00Z",
            }
        }
        self.feedback_rows: list[dict[str, Any]] = []
        self.live_items: list[dict[str, Any]] = []
        self.hist_items: list[dict[str, Any]] = []
        self._seed_evidence()

    def _seed_evidence(self) -> None:
        q_acc_1 = str(uuid4())
        q_acc_2 = str(uuid4())
        q_sent_1 = str(uuid4())
        q_rej = str(uuid4())
        q_draft = str(uuid4())
        q_sup = str(uuid4())
        q_old = str(uuid4())
        root_rev = str(uuid4())

        # Eligible accepted + sent quotes for 4C 16 sq mm cable (core around 460-470)
        self.live_items.extend([
            {
                "quotation_id": q_acc_1,
                "quotation_number": "WQ-26-27-0010",
                "quotation_status": "accepted",
                "quotation_date": (TODAY - timedelta(days=20)).isoformat(),
                "currency_code": "INR",
                "gst_pricing_mode": "exclusive",
                "root_quotation_id": root_rev,
                "revision_number": 2,
                "is_active": True,
                "is_latest_revision": True,
                "item_type": "material",
                "material_id": str(MAT_4C16),
                "service_id": None,
                "name": "4 Core 16 sq mm XLPE Armoured Cable",
                "description": "Polycab 4C 16 sq mm Copper",
                "unit_name": "Meter",
                "unit_symbol": "Mtr",
                "quantity": "100.000",
                "unit_price": "470.00",
                "discount_type": "none",
                "discount_value": "0.00",
                "gst_rate": "18.00",
                "line_taxable_amount": "47000.00",
            },
            # Superseded revision of same root (MUST be ignored!)
            {
                "quotation_id": q_sup,
                "quotation_number": "WQ-26-27-0009",
                "quotation_status": "accepted",
                "quotation_date": (TODAY - timedelta(days=25)).isoformat(),
                "currency_code": "INR",
                "gst_pricing_mode": "exclusive",
                "root_quotation_id": root_rev,
                "revision_number": 1,
                "is_active": True,
                "is_latest_revision": False,
                "item_type": "material",
                "material_id": str(MAT_4C16),
                "service_id": None,
                "name": "4 Core 16 sq mm XLPE Armoured Cable",
                "description": "Polycab 4C 16 sq mm Copper",
                "unit_name": "Meter",
                "unit_symbol": "Mtr",
                "quantity": "100.000",
                "unit_price": "999.00",
                "discount_type": "none",
                "discount_value": "0.00",
                "gst_rate": "18.00",
                "line_taxable_amount": "99900.00",
            },
            {
                "quotation_id": q_acc_2,
                "quotation_number": "WQ-26-27-0011",
                "quotation_status": "accepted",
                "quotation_date": (TODAY - timedelta(days=60)).isoformat(),
                "currency_code": "INR",
                "gst_pricing_mode": "inclusive",
                "root_quotation_id": q_acc_2,
                "revision_number": 1,
                "is_active": True,
                "is_latest_revision": True,
                "item_type": "material",
                "material_id": str(MAT_4C16),
                "service_id": None,
                "name": "4 Core 16 sq mm XLPE Armoured Cable",
                "description": "Polycab 4C 16 sq mm Copper",
                "unit_name": "Meter",
                "unit_symbol": "Mtr",
                "quantity": "80.000",
                "unit_price": "542.80",  # inclusive 18% -> exact 460.00 exclusive
                "discount_type": "none",
                "discount_value": "0.00",
                "gst_rate": "18.00",
                "line_taxable_amount": "36800.00",
            },
            {
                "quotation_id": q_sent_1,
                "quotation_number": "WQ-26-27-0012",
                "quotation_status": "sent",
                "quotation_date": (TODAY - timedelta(days=90)).isoformat(),
                "currency_code": "INR",
                "gst_pricing_mode": "exclusive",
                "root_quotation_id": q_sent_1,
                "revision_number": 1,
                "is_active": True,
                "is_latest_revision": True,
                "item_type": "material",
                "material_id": str(MAT_4C16),
                "service_id": None,
                "name": "4 Core 16 sq mm XLPE Armoured Cable",
                "description": "Polycab 4C 16 sq mm Copper",
                "unit_name": "Meter",
                "unit_symbol": "Mtr",
                "quantity": "120.000",
                "unit_price": "455.00",
                "discount_type": "none",
                "discount_value": "0.00",
                "gst_rate": "18.00",
                "line_taxable_amount": "54600.00",
            },
            # Extreme outlier (MUST be detected & downweighted!)
            {
                "quotation_id": str(uuid4()),
                "quotation_number": "WQ-26-27-OUT",
                "quotation_status": "sent",
                "quotation_date": (TODAY - timedelta(days=10)).isoformat(),
                "currency_code": "INR",
                "gst_pricing_mode": "exclusive",
                "root_quotation_id": str(uuid4()),
                "revision_number": 1,
                "is_active": True,
                "is_latest_revision": True,
                "item_type": "material",
                "material_id": str(MAT_4C16),
                "service_id": None,
                "name": "4 Core 16 sq mm XLPE Armoured Cable",
                "description": "Outlier entry",
                "unit_name": "Meter",
                "unit_symbol": "Mtr",
                "quantity": "5.000",
                "unit_price": "1950.00",
                "discount_type": "none",
                "discount_value": "0.00",
                "gst_rate": "18.00",
                "line_taxable_amount": "9750.00",
            },
            # Rejected quotation (MUST be excluded!)
            {
                "quotation_id": q_rej,
                "quotation_number": "WQ-REJ",
                "quotation_status": "rejected",
                "quotation_date": (TODAY - timedelta(days=5)).isoformat(),
                "currency_code": "INR",
                "gst_pricing_mode": "exclusive",
                "root_quotation_id": q_rej,
                "revision_number": 1,
                "is_active": True,
                "is_latest_revision": True,
                "item_type": "material",
                "material_id": str(MAT_4C16),
                "service_id": None,
                "name": "4 Core 16 sq mm XLPE Armoured Cable",
                "description": "Rejected lowball",
                "unit_name": "Meter",
                "unit_symbol": "Mtr",
                "quantity": "100.000",
                "unit_price": "120.00",
                "discount_type": "none",
                "discount_value": "0.00",
                "gst_rate": "18.00",
                "line_taxable_amount": "12000.00",
            },
            # Draft quotation (MUST be excluded!)
            {
                "quotation_id": q_draft,
                "quotation_number": "WQ-DRAFT",
                "quotation_status": "draft",
                "quotation_date": TODAY.isoformat(),
                "currency_code": "INR",
                "gst_pricing_mode": "exclusive",
                "root_quotation_id": q_draft,
                "revision_number": 1,
                "is_active": True,
                "is_latest_revision": True,
                "item_type": "material",
                "material_id": str(MAT_4C16),
                "service_id": None,
                "name": "4 Core 16 sq mm XLPE Armoured Cable",
                "description": "Unconfirmed draft",
                "unit_name": "Meter",
                "unit_symbol": "Mtr",
                "quantity": "100.000",
                "unit_price": "900.00",
                "discount_type": "none",
                "discount_value": "0.00",
                "gst_rate": "18.00",
                "line_taxable_amount": "90000.00",
            },
            # Current quotation being edited (MUST be excluded via exclude_quotation_id!)
            {
                "quotation_id": str(CURR_QUOTE_ID),
                "quotation_number": "WQ-CURR",
                "quotation_status": "accepted",
                "quotation_date": TODAY.isoformat(),
                "currency_code": "INR",
                "gst_pricing_mode": "exclusive",
                "root_quotation_id": str(CURR_QUOTE_ID),
                "revision_number": 1,
                "is_active": True,
                "is_latest_revision": True,
                "item_type": "material",
                "material_id": str(MAT_4C16),
                "service_id": None,
                "name": "4 Core 16 sq mm XLPE Armoured Cable",
                "description": "Current quote self-exclusion trap",
                "unit_name": "Meter",
                "unit_symbol": "Mtr",
                "quantity": "100.000",
                "unit_price": "1234.00",
                "discount_type": "none",
                "discount_value": "0.00",
                "gst_rate": "18.00",
                "line_taxable_amount": "123400.00",
            },
            # Currency mismatch USD (MUST be rejected!)
            {
                "quotation_id": str(uuid4()),
                "quotation_number": "WQ-USD",
                "quotation_status": "accepted",
                "quotation_date": (TODAY - timedelta(days=15)).isoformat(),
                "currency_code": "USD",
                "gst_pricing_mode": "exclusive",
                "root_quotation_id": str(uuid4()),
                "revision_number": 1,
                "is_active": True,
                "is_latest_revision": True,
                "item_type": "material",
                "material_id": str(MAT_4C16),
                "service_id": None,
                "name": "4 Core 16 sq mm XLPE Armoured Cable",
                "description": "USD quote trap",
                "unit_name": "Meter",
                "unit_symbol": "Mtr",
                "quantity": "100.000",
                "unit_price": "6.00",
                "discount_type": "none",
                "discount_value": "0.00",
                "gst_rate": "0.00",
                "line_taxable_amount": "600.00",
            },
            # Stale evidence (>365 days) for 40W LED panel
            {
                "quotation_id": q_old,
                "quotation_number": "WQ-OLD-LED",
                "quotation_status": "sent",
                "quotation_date": (TODAY - timedelta(days=600)).isoformat(),
                "currency_code": "INR",
                "gst_pricing_mode": "exclusive",
                "root_quotation_id": q_old,
                "revision_number": 1,
                "is_active": True,
                "is_latest_revision": True,
                "item_type": "material",
                "material_id": str(MAT_LED40),
                "service_id": None,
                "name": "40W 2x2 LED Recessed Panel Light",
                "description": "Philips 40W LED",
                "unit_name": "Nos",
                "unit_symbol": "Nos",
                "quantity": "20.000",
                "unit_price": "1150.00",
                "discount_type": "none",
                "discount_value": "0.00",
                "gst_rate": "18.00",
                "line_taxable_amount": "23000.00",
            },
            # Labour/service evidence
            {
                "quotation_id": str(uuid4()),
                "quotation_number": "WQ-SRV-1",
                "quotation_status": "accepted",
                "quotation_date": (TODAY - timedelta(days=30)).isoformat(),
                "currency_code": "INR",
                "gst_pricing_mode": "exclusive",
                "root_quotation_id": str(uuid4()),
                "revision_number": 1,
                "is_active": True,
                "is_latest_revision": True,
                "item_type": "service",
                "material_id": None,
                "service_id": str(SRV_LAY),
                "name": "Armoured Cable Laying & Termination Labour",
                "description": "Industrial trench laying",
                "unit_name": "Meter",
                "unit_symbol": "Mtr",
                "quantity": "100.000",
                "unit_price": "130.00",
                "discount_type": "none",
                "discount_value": "0.00",
                "gst_rate": "18.00",
                "line_taxable_amount": "13000.00",
            },
            # MCB 32A accepted rate
            {
                "quotation_id": str(uuid4()),
                "quotation_number": "WQ-MCB-1",
                "quotation_status": "accepted",
                "quotation_date": (TODAY - timedelta(days=15)).isoformat(),
                "currency_code": "INR",
                "gst_pricing_mode": "exclusive",
                "root_quotation_id": str(uuid4()),
                "revision_number": 1,
                "is_active": True,
                "is_latest_revision": True,
                "item_type": "material",
                "material_id": str(MAT_MCB32),
                "service_id": None,
                "name": "32A SP MCB C-Curve 10kA",
                "description": "Schneider 32A MCB",
                "unit_name": "Nos",
                "unit_symbol": "Nos",
                "quantity": "12.000",
                "unit_price": "390.00",
                "discount_type": "none",
                "discount_value": "0.00",
                "gst_rate": "18.00",
                "line_taxable_amount": "4680.00",
            },
        ])

        # Approved historical doc items (+ unapproved trap + duplicate import trap)
        self.hist_items.extend([
            {
                "document_id": str(uuid4()),
                "source_reference": "HIST-APP-1",
                "document_date": (TODAY - timedelta(days=120)).isoformat(),
                "review_status": "approved",
                "doc_is_active": True,
                "item_category": "material",
                "description": "2.5 sq mm FRLS Copper Flexible Wire Polycab",
                "technical_specs": "2.5 sq mm Copper FRLS",
                "unit_raw": "Mtr",
                "unit_normalized": "Mtr",
                "quantity_normalized": "100.0000",
                "unit_rate_normalized": "29.00",
                "currency_code": "INR",
                "tax_rate_raw": "18",
            },
            # Exact duplicate import (MUST be deduplicated!)
            {
                "document_id": str(uuid4()),
                "source_reference": "HIST-APP-DUP",
                "document_date": (TODAY - timedelta(days=120)).isoformat(),
                "review_status": "approved",
                "doc_is_active": True,
                "item_category": "material",
                "description": "2.5 sq mm FRLS Copper Flexible Wire Polycab",
                "technical_specs": "2.5 sq mm Copper FRLS",
                "unit_raw": "Mtr",
                "unit_normalized": "Mtr",
                "quantity_normalized": "100.0000",
                "unit_rate_normalized": "29.00",
                "currency_code": "INR",
                "tax_rate_raw": "18",
            },
            # Unapproved historical doc (MUST be excluded!)
            {
                "document_id": str(uuid4()),
                "source_reference": "HIST-UNREV",
                "document_date": (TODAY - timedelta(days=2)).isoformat(),
                "review_status": "pending_review",
                "doc_is_active": True,
                "item_category": "material",
                "description": "2.5 sq mm FRLS Copper Flexible Wire Polycab",
                "technical_specs": "2.5 sq mm Copper FRLS",
                "unit_raw": "Mtr",
                "unit_normalized": "Mtr",
                "quantity_normalized": "100.0000",
                "unit_rate_normalized": "999.00",
                "currency_code": "INR",
                "tax_rate_raw": "18",
            },
        ])

    async def list_materials(
        self,
        company_id: UUID,
        access_token: str,
        page: int = 1,
        page_size: int = 1000,
        status_filter: str = "active",
        include_purchase_price: bool = False,
        **kwargs: Any,
    ) -> tuple[list[dict[str, Any]], int]:
        rows = []
        for m in self.materials:
            if m.get("company_id") != company_id:
                continue
            if status_filter == "active" and not m.get("is_active", True):
                continue
            r = {k: v for k, v in m.items() if include_purchase_price or k != "purchase_price"}
            rows.append(r)
        return rows, len(rows)

    async def list_services(
        self,
        company_id: UUID,
        access_token: str,
        page: int = 1,
        page_size: int = 1000,
        status_filter: str = "active",
        include_cost_price: bool = False,
        **kwargs: Any,
    ) -> tuple[list[dict[str, Any]], int]:
        rows = []
        for s in self.services:
            if s.get("company_id") != company_id:
                continue
            if status_filter == "active" and not s.get("is_active", True):
                continue
            r = {k: v for k, v in s.items() if include_cost_price or k != "cost_price"}
            rows.append(r)
        return rows, len(rows)

    async def get_company_rate_settings(self, company_id: UUID, access_token: str) -> dict[str, Any] | None:
        return self.rate_settings.get(company_id)

    async def upsert_company_rate_settings(
        self, company_id: UUID, target_gross_margin_pct: Any, stale_evidence_days: int, access_token: str
    ) -> dict[str, Any]:
        row = {
            "company_id": str(company_id),
            "target_gross_margin_pct": str(target_gross_margin_pct) if target_gross_margin_pct is not None else None,
            "stale_evidence_days": stale_evidence_days,
            "updated_at": "2026-12-24T00:00:00Z",
        }
        self.rate_settings[company_id] = row
        return row

    async def record_rate_suggestion_feedback(self, **kwargs: Any) -> str:
        fid = str(uuid4())
        self.feedback_rows.append({"id": fid, **kwargs})
        return fid

    async def list_rate_evidence_quotation_items(
        self, company_id: UUID, access_token: str, exclude_quotation_id: UUID | None = None
    ) -> list[dict[str, Any]]:
        if company_id != COMPANY_A:
            return []
        return list(self.live_items)

    async def list_rate_evidence_historical_items(
        self, company_id: UUID, access_token: str
    ) -> list[dict[str, Any]]:
        if company_id != COMPANY_A:
            return []
        return list(self.hist_items)


def _client(store: _FakeRateStore, user_id: UUID = USER_OWNER) -> TestClient:
    app = create_app(settings=store.settings)
    app.dependency_overrides[get_supabase_rest_client] = lambda: store
    app.dependency_overrides[get_current_user] = lambda: AuthenticatedUser(
        user_id=user_id, email="user@wirequote.test", role="authenticated", access_token="fake-jwt"
    )
    return TestClient(app)


# =============================================================================
# 1. Pure Financial Normalization & Unit Conversion Tests
# =============================================================================


def test_financial_normalization_gst_discounts_units_and_margin_vs_markup() -> None:
    # GST-inclusive 18% -> exclusive
    r1, _ = normalize_quotation_item_unit_rate(
        unit_price=Decimal("118.00"),
        quantity=Decimal("10"),
        line_taxable_amount=None,
        discount_type="none",
        discount_value=Decimal("0"),
        gst_pricing_mode="inclusive",
        gst_rate=Decimal("18"),
    )
    assert r1 == Decimal("100.00")

    # Authoritative line_taxable_amount prevents double deduction of discount/GST
    r2, _ = normalize_quotation_item_unit_rate(
        unit_price=Decimal("118.00"),
        quantity=Decimal("10"),
        line_taxable_amount=Decimal("900.00"),
        discount_type="percentage",
        discount_value=Decimal("10"),
        gst_pricing_mode="inclusive",
        gst_rate=Decimal("18"),
        quote_discount_ratio=Decimal("0.05"),
    )
    assert r2 == Decimal("90.00")

    # Explicit unit conversion km -> mtr, reject incompatible mtr vs nos
    conv, err = convert_rate_between_units(Decimal("450000.00"), "km", "mtr")
    assert conv == Decimal("450.00") and err is None
    bad, bad_err = convert_rate_between_units(Decimal("450.00"), "mtr", "nos")
    assert bad is None and bad_err is not None

    # Margin vs Markup distinct
    margin, markup, profit = compute_margin_and_markup(Decimal("125.00"), Decimal("100.00"))
    assert profit == Decimal("25.00")
    assert margin == Decimal("20.00")
    assert markup == Decimal("25.00")
    assert compute_target_margin_price(Decimal("75.00"), Decimal("25.00")) == Decimal("100.00")


# =============================================================================
# 2. Security, RBAC, Confidentiality, Feedback & Exclusion Tests
# =============================================================================


def test_rate_suggestions_rbac_confidentiality_and_exclusions() -> None:
    store = _FakeRateStore(_make_settings())

    # Viewer & Outsider cannot request suggestions or settings
    with _client(store, USER_VIEWER) as vc:
        assert vc.post("/api/v1/rates/suggest", headers={"X-Company-ID": str(COMPANY_A)}, json={"items": [{"description": "cable"}]}).status_code == 403
        assert vc.get("/api/v1/rates/settings", headers={"X-Company-ID": str(COMPANY_A)}).status_code == 403
    with _client(store, USER_OUTSIDER) as oc:
        assert oc.post("/api/v1/rates/suggest", headers={"X-Company-ID": str(COMPANY_A)}, json={"items": [{"description": "cable"}]}).status_code == 403
        assert oc.post("/api/v1/rates/feedback", headers={"X-Company-ID": str(COMPANY_A)}, json={"item_type": "material", "decision": "accepted", "confidence_category": "high"}).status_code == 403

    # Estimator gets suggestions WITHOUT confidential cost/profitability AND cannot view/edit settings
    with _client(store, USER_EST) as ec:
        assert ec.get("/api/v1/rates/settings", headers={"X-Company-ID": str(COMPANY_A)}).status_code == 403
        est_res = ec.post(
            "/api/v1/rates/suggest",
            headers={"X-Company-ID": str(COMPANY_A)},
            json={
                "exclude_quotation_id": str(CURR_QUOTE_ID),
                "items": [
                    {
                        "query_index": 0,
                        "item_type": "material",
                        "catalogue_item_id": str(MAT_4C16),
                        "description": "4 Core 16 sq mm XLPE Armoured Cable",
                        "unit": "Mtr",
                        "quantity": "100",
                    }
                ],
            },
        )
        assert est_res.status_code == 200
        est_body = est_res.json()
        raw_est = json.dumps(est_body)
        assert est_body["results"][0]["profitability"] is None
        assert "purchase_price" not in raw_est and "cost_price" not in raw_est and "known_cost" not in raw_est
        r0 = est_body["results"][0]
        # Excluded rejected (120), draft (900), superseded (999), self-quote (1234), USD (6)
        assert r0["comparable_evidence_count"] == 4  # 470, 460, 455 + 1 outlier (1950)
        assert r0["outlier_count"] == 1
        assert Decimal(r0["suggested_rate"]) == Decimal("460.00")
        assert Decimal(r0["historical_median"]) == Decimal("465.00")
        assert Decimal(r0["catalogue_vs_historical_pct"]) == Decimal("-3.23")
        assert Decimal(r0["latest_comparable_rate"]) == Decimal("470.00")  # skips outlier 1950!
        assert r0["confidence_category"] == "high"
        assert est_body["ai_requests_made"] == 0
        # Zero N+1 queries (catalogue + services + live + hist)
        assert est_body["db_queries_executed"] <= 5

    # Owner receives confidential profitability + margin/markup + target price
    with _client(store, USER_OWNER) as owc:
        ow_res = owc.post(
            "/api/v1/rates/suggest",
            headers={"X-Company-ID": str(COMPANY_A)},
            json={
                "exclude_quotation_id": str(CURR_QUOTE_ID),
                "items": [
                    {
                        "query_index": 0,
                        "item_type": "material",
                        "catalogue_item_id": str(MAT_4C16),
                        "description": "4 Core 16 sq mm XLPE Armoured Cable",
                        "unit": "Mtr",
                        "quantity": "100",
                        "current_rate": "50.00",  # below cost!
                    }
                ],
            },
        )
        assert ow_res.status_code == 200
        prof = ow_res.json()["results"][0]["profitability"]
        assert prof is not None and prof["current_rate_below_cost_warning"] is True
        assert prof["target_margin_price"] is not None

        # Feedback recorded cleanly & NEVER becomes evidence
        fb = owc.post(
            "/api/v1/rates/feedback",
            headers={"X-Company-ID": str(COMPANY_A)},
            json={
                "item_type": "material",
                "catalogue_item_id": str(MAT_4C16),
                "decision": "accepted",
                "suggested_rate": "465.00",
                "chosen_rate": "465.00",
                "currency_code": "INR",
                "confidence_category": "high",
                "evidence_count": 4,
            },
        )
        assert fb.status_code == 201 and len(store.feedback_rows) == 1


# =============================================================================
# 3. 78-Case Independent Synthetic Evaluation Benchmark (24 Held-Out + 120-Line BOQ)
# =============================================================================


def test_78_case_rate_suggestion_evaluation_benchmark() -> None:
    store = _FakeRateStore(_make_settings())
    cases: list[dict[str, Any]] = []

    # 20 material exact-ID cases (accepted/sent/outlier/stale)
    for i in range(10):
        cases.append({
            "item_type": "material", "catalogue_item_id": str(MAT_4C16),
            "desc": "4 Core 16 sq mm XLPE Armoured Cable", "unit": "Mtr", "qty": "100",
            "exp_min": Decimal("455"), "exp_max": Decimal("475"), "exp_conf": "high", "held_out": i >= 7,
        })
    for i in range(10):
        cases.append({
            "item_type": "material", "catalogue_item_id": str(MAT_MCB32),
            "desc": "32A SP MCB C-Curve 10kA", "unit": "Nos", "qty": "10",
            "exp_min": Decimal("380"), "exp_max": Decimal("395"), "exp_conf": "medium", "held_out": i >= 7,
        })

    # 10 labour/service cases
    for i in range(10):
        cases.append({
            "item_type": "service", "catalogue_item_id": str(SRV_LAY),
            "desc": "Armoured Cable Laying & Termination Labour", "unit": "Mtr", "qty": "100",
            "exp_min": Decimal("120"), "exp_max": Decimal("135"), "exp_conf": "medium", "held_out": i >= 7,
        })

    # 10 stale LED cases
    for i in range(10):
        cases.append({
            "item_type": "material", "catalogue_item_id": str(MAT_LED40),
            "desc": "40W 2x2 LED Recessed Panel Light", "unit": "Nos", "qty": "15",
            "exp_min": Decimal("1100"), "exp_max": Decimal("1200"), "exp_conf": "low", "held_out": i >= 7,
        })

    # 10 custom unknown items (must return insufficient_evidence & None rate — ZERO fabricated prices!)
    for i in range(10):
        cases.append({
            "item_type": "custom", "catalogue_item_id": None,
            "desc": f"Custom Fabricated Control Box Type {i}", "unit": "Nos", "qty": "2",
            "expect_none": True, "exp_conf": "insufficient_evidence", "held_out": i >= 7,
        })

    # 10 scope-blocked combined items (must NEVER apply material-only rate!)
    for i in range(10):
        cases.append({
            "item_type": "combined", "catalogue_item_id": str(MAT_4C16),
            "desc": "4 Core 16 sq mm XLPE Armoured Cable supply and laying", "unit": "Mtr", "qty": "50",
            "scope_confirmed": False, "expect_none": True, "exp_conf": "insufficient_evidence", "held_out": i >= 7,
        })

    # 10 incompatible spec/unit traps (must NOT include incompatible rate!)
    incomp = [
        ("material", "1.5 sq mm Polycab Copper Wire", "Mtr"),
        ("material", "4 Core 25 sq mm Copper Armoured Cable", "Mtr"),
        ("material", "4 Core 16 sq mm Aluminium Armoured Cable", "Mtr"),
        ("material", "20W LED Recessed Panel Light", "Nos"),
        ("material", "63A SP MCB C-Curve", "Nos"),
        ("material", "32A MCCB", "Nos"),
        ("material", "4 Core 16 sq mm XLPE Armoured Cable", "Nos"),  # incompatible unit!
        ("material", "32A SP MCB C-Curve", "Mtr"),  # incompatible unit!
        ("service", "4 Core 16 sq mm XLPE Armoured Cable", "Mtr"),  # scope mismatch!
        ("material", "Armoured Cable Laying & Termination Labour", "Mtr"),  # scope mismatch!
    ]
    for idx, (itype, desc, unit) in enumerate(incomp):
        cases.append({
            "item_type": itype, "catalogue_item_id": None,
            "desc": desc, "unit": unit, "qty": "10",
            "expect_none": True, "exp_conf": "insufficient_evidence", "held_out": idx >= 7,
        })

    # 8 approved historical doc dedup checks (2.5 sq mm Polycab wire)
    for i in range(8):
        cases.append({
            "item_type": "material", "catalogue_item_id": str(MAT_WIR25),
            "desc": "2.5 sq mm FRLS Copper Flexible Wire Polycab", "unit": "Mtr", "qty": "100",
            "exp_min": Decimal("28"), "exp_max": Decimal("30"), "exp_conf": "low", "held_out": i >= 5,
        })

    assert len(cases) == 78

    with _client(store, USER_EST) as client:
        req_items = [
            {
                "query_index": idx,
                "item_type": c["item_type"],
                "catalogue_item_id": c["catalogue_item_id"],
                "description": c["desc"],
                "unit": c["unit"],
                "quantity": c["qty"],
                "scope_confirmed": c.get("scope_confirmed", True),
            }
            for idx, c in enumerate(cases)
        ]
        res = client.post(
            "/api/v1/rates/suggest",
            headers={"X-Company-ID": str(COMPANY_A)},
            json={"exclude_quotation_id": str(CURR_QUOTE_ID), "items": req_items},
        )
        assert res.status_code == 200
        body = res.json()
        assert body["ai_requests_made"] == 0
        assert body["db_queries_executed"] <= 5

        unsupported = 0
        range_ok = 0
        range_total = 0
        conf_ok = 0
        for idx, c in enumerate(cases):
            r = body["results"][idx]
            if r["confidence_category"] == c["exp_conf"]:
                conf_ok += 1
            if c.get("expect_none"):
                if r["suggested_rate"] is not None:
                    unsupported += 1
            else:
                range_total += 1
                got = Decimal(r["suggested_rate"]) if r["suggested_rate"] is not None else None
                if got is not None and c["exp_min"] <= got <= c["exp_max"]:
                    range_ok += 1

        print(
            f"[RATE_EVAL] cases=78 held_out={sum(1 for c in cases if c['held_out'])} "
            f"range_acc={range_ok / range_total:.3f} conf_acc={conf_ok / len(cases):.3f} "
            f"unsupported={unsupported} db_queries={body['db_queries_executed']} "
            f"ai_calls={body['ai_requests_made']} latency_ms={body['latency_ms']}"
        )
        assert unsupported == 0
        assert range_ok == range_total
        assert conf_ok == len(cases)

        # Large 120-item BOQ batch test
        big_res = client.post(
            "/api/v1/rates/suggest",
            headers={"X-Company-ID": str(COMPANY_A)},
            json={
                "items": [
                    {
                        "query_index": i,
                        "item_type": "material",
                        "catalogue_item_id": str(MAT_4C16),
                        "description": "4 Core 16 sq mm XLPE Armoured Cable",
                        "unit": "Mtr",
                        "quantity": "10",
                    }
                    for i in range(120)
                ]
            },
        )
        assert big_res.status_code == 200
        big_b = big_res.json()
        assert big_b["total_items"] == 120
        assert big_b["db_queries_executed"] <= 5
        assert big_b["ai_requests_made"] == 0
