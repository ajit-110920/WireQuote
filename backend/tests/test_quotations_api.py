"""Offline integration tests for Milestone 3.4 Quotation APIs, concurrency, snapshots & RBAC."""

from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from decimal import Decimal
import threading
from typing import Any
from uuid import UUID, uuid4

from fastapi import HTTPException, status
from fastapi.testclient import TestClient

from app.core.config import Settings
from app.core.security import AuthenticatedUser, get_current_user
from app.main import create_app
from app.services.quotation_calculator import compute_financial_year, format_quotation_number_preview
from app.services.supabase_rest import get_supabase_rest_client

USER_OWNER = UUID("11111111-1111-1111-1111-111111111111")
USER_ESTIMATOR = UUID("22222222-2222-2222-2222-222222222222")
USER_VIEWER = UUID("33333333-3333-3333-3333-333333333333")
USER_OUTSIDER = UUID("44444444-4444-4444-4444-444444444444")

COMPANY_A = UUID("aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa")
COMPANY_B = UUID("bbbbbbbb-bbbb-bbbb-bbbb-bbbbbbbbbbbb")

CUST_A = UUID("cccccccc-0000-0000-0000-000000000001")
CUST_B = UUID("cccccccc-0000-0000-0000-000000000002")
MAT_A = UUID("dddddddd-0000-0000-0000-000000000001")
MAT_B = UUID("dddddddd-0000-0000-0000-000000000002")
SRV_A = UUID("eeeeeeee-0000-0000-0000-000000000001")


class FakeQuotationDB:
    """Thread-safe in-memory store modeling PostgreSQL RLS, FKs, sequences, and MVCC locks."""

    def __init__(self) -> None:
        self.lock = threading.Lock()
        self.companies: dict[UUID, dict[str, Any]] = {
            COMPANY_A: {
                "id": str(COMPANY_A),
                "name": "Apex Electricals",
                "currency_code": "INR",
                "default_tax_rate": 12.0,
                "quote_prefix": "WQ-",
                "terms_and_conditions": "100% tested before dispatch.",
            },
            COMPANY_B: {
                "id": str(COMPANY_B),
                "name": "Bolt Contractors",
                "currency_code": "INR",
                "default_tax_rate": 18.0,
                "quote_prefix": "BC-",
                "terms_and_conditions": "Standard terms.",
            },
        }
        self.memberships: dict[tuple[UUID, UUID], str] = {
            (COMPANY_A, USER_OWNER): "owner",
            (COMPANY_A, USER_ESTIMATOR): "estimator",
            (COMPANY_A, USER_VIEWER): "viewer",
            (COMPANY_B, USER_OUTSIDER): "owner",
        }
        self.customers: dict[UUID, dict[str, Any]] = {
            CUST_A: {
                "id": str(CUST_A),
                "company_id": str(COMPANY_A),
                "customer_type": "business",
                "name": "Metro Builders",
                "business_name": "Metro Infra Pvt Ltd",
                "contact_person": "Asha Rao",
                "email": "asha@metro.example.com",
                "phone": "+919800000001",
                "billing_address": "Plot 12, MIDC",
                "site_address": "Tower C, Pune",
                "city": "Pune",
                "state": "Maharashtra",
                "postal_code": "411001",
                "country": "India",
                "tax_id": "27AABCM1234A1Z5",
                "is_active": True,
            },
            CUST_B: {
                "id": str(CUST_B),
                "company_id": str(COMPANY_B),
                "customer_type": "individual",
                "name": "Company B Client",
                "state": "Karnataka",
                "is_active": True,
            },
        }
        self.materials: dict[UUID, dict[str, Any]] = {
            MAT_A: {
                "id": str(MAT_A),
                "company_id": str(COMPANY_A),
                "name": "Polycab 4C 16sqmm Cable",
                "material_code": "CAB-16",
                "selling_price": "320.00",
                "gst_rate": "18.00",
                "purchase_price": "210.00",
            },
            MAT_B: {
                "id": str(MAT_B),
                "company_id": str(COMPANY_B),
                "name": "Foreign Co B Cable",
                "selling_price": "999.00",
                "gst_rate": "18.00",
            },
        }
        self.services: dict[UUID, dict[str, Any]] = {
            SRV_A: {
                "id": str(SRV_A),
                "company_id": str(COMPANY_A),
                "name": "Main LT Panel Termination",
                "service_code": "SRV-TERM",
                "selling_price": "1500.00",
                "gst_rate": "18.00",
                "cost_price": "800.00",
            }
        }
        self.configs: dict[UUID, dict[str, Any]] = {}
        self.sequences: dict[tuple[UUID, str], int] = {}
        self.quotations: dict[UUID, dict[str, Any]] = {}
        self.internal_notes: dict[UUID, str] = {}
        self.sections: dict[UUID, list[dict[str, Any]]] = {}
        self.items: dict[UUID, list[dict[str, Any]]] = {}


class FakeQuotationSupabaseClient:
    def __init__(self, db: FakeQuotationDB) -> None:
        self._db = db

    @staticmethod
    def _user_id(token: str) -> UUID:
        return UUID(token.split(":", 1)[0])

    async def get_membership(self, company_id: UUID, user_id: UUID, access_token: str) -> dict[str, Any] | None:
        role = self._db.memberships.get((company_id, user_id))
        if not role:
            return None
        return {"id": str(uuid4()), "company_id": str(company_id), "user_id": str(user_id), "role": role, "is_active": True}

    async def list_user_memberships(self, user_id: UUID, access_token: str) -> list[dict[str, Any]]:
        return [
            {"id": str(uuid4()), "company_id": str(cid), "user_id": str(user_id), "role": role, "is_active": True}
            for (cid, uid), role in self._db.memberships.items()
            if uid == user_id
        ]

    async def get_company(self, company_id: UUID, access_token: str) -> dict[str, Any] | None:
        return self._db.companies.get(company_id)

    async def get_customer(self, company_id: UUID, customer_id: UUID, access_token: str) -> dict[str, Any] | None:
        c = self._db.customers.get(customer_id)
        if c and c["company_id"] == str(company_id):
            return dict(c)
        return None

    async def get_material(self, company_id: UUID, material_id: UUID, access_token: str, *, include_purchase_price: bool = False) -> dict[str, Any] | None:
        m = self._db.materials.get(material_id)
        if m and m["company_id"] == str(company_id):
            copy = dict(m)
            if not include_purchase_price:
                copy.pop("purchase_price", None)
            return copy
        return None

    async def get_service(self, company_id: UUID, service_id: UUID, access_token: str, *, include_cost_price: bool = False) -> dict[str, Any] | None:
        s = self._db.services.get(service_id)
        if s and s["company_id"] == str(company_id):
            copy = dict(s)
            if not include_cost_price:
                copy.pop("cost_price", None)
            return copy
        return None

    async def get_quotation_number_config(self, company_id: UUID, access_token: str) -> dict[str, Any] | None:
        with self._db.lock:
            return dict(self._db.configs[company_id]) if company_id in self._db.configs else None

    async def get_quotation_number_sequence(self, company_id: UUID, financial_year_key: str, access_token: str) -> int:
        with self._db.lock:
            return self._db.sequences.get((company_id, financial_year_key), 0)

    async def upsert_quotation_number_config(self, payload: dict[str, Any], access_token: str) -> dict[str, Any]:
        cid = UUID(payload["company_id"])
        uid = self._user_id(access_token)
        if self._db.memberships.get((cid, uid)) not in ("owner", "admin"):
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Admin required.")
        with self._db.lock:
            self._db.configs[cid] = dict(payload)
            return dict(payload)

    async def list_quotations(
        self,
        company_id: UUID,
        access_token: str,
        *,
        page: int = 1,
        page_size: int = 20,
        search: str | None = None,
        status_filter: str = "active",
        quote_status: str | None = None,
        customer_id: UUID | None = None,
        sort_by: str = "quotation_date",
        sort_dir: str = "desc",
    ) -> tuple[list[dict[str, Any]], int]:
        with self._db.lock:
            rows = [dict(q) for q in self._db.quotations.values() if q["company_id"] == str(company_id)]
        if status_filter == "active":
            rows = [r for r in rows if r["is_active"]]
        elif status_filter == "archived":
            rows = [r for r in rows if not r["is_active"]]
        if search:
            term = search.lower()
            rows = [r for r in rows if term in r["quotation_number"].lower() or term in r["title"].lower()]
        rows.sort(key=lambda r: (r["sequence_number"], r["id"]), reverse=(sort_dir == "desc"))
        total = len(rows)
        start = (page - 1) * page_size
        return rows[start : start + page_size], total

    async def get_quotation_detail(self, company_id: UUID, quotation_id: UUID, access_token: str, *, include_internal_notes: bool = False) -> dict[str, Any] | None:
        with self._db.lock:
            q = self._db.quotations.get(quotation_id)
            if not q or q["company_id"] != str(company_id):
                return None
            detail = dict(q)
            if include_internal_notes:
                detail["internal_notes"] = self._db.internal_notes.get(quotation_id)
            detail["sections"] = [dict(s) for s in self._db.sections.get(quotation_id, [])]
            detail["items"] = [dict(i) for i in self._db.items.get(quotation_id, [])]
            return detail

    async def save_quotation_draft_rpc(
        self,
        company_id: UUID,
        quotation_id: UUID | None,
        expected_version: int | None,
        header: dict[str, Any],
        sections: list[dict[str, Any]],
        items: list[dict[str, Any]],
        internal_notes: str | None,
        access_token: str,
    ) -> dict[str, Any]:
        uid = self._user_id(access_token)
        if self._db.memberships.get((company_id, uid)) not in ("owner", "admin", "estimator"):
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Forbidden")

        with self._db.lock:
            now = datetime.now(timezone.utc).isoformat()
            if quotation_id is None:
                cfg = self._db.configs.get(company_id) or {
                    "company_id": str(company_id),
                    "prefix": self._db.companies[company_id]["quote_prefix"],
                    "separator": "-",
                    "use_financial_year": True,
                    "financial_year_format": "YY-YY",
                    "sequence_padding": 4,
                    "starting_number": 1,
                }
                qdate = datetime.fromisoformat(header["quotation_date"]).date()
                fy = compute_financial_year(qdate, cfg["financial_year_format"]) if cfg["use_financial_year"] else None
                fy_key = fy or "ALL"
                prev_seq = self._db.sequences.get((company_id, fy_key), 0)
                seq_num = max(prev_seq + 1, int(cfg["starting_number"]))
                self._db.sequences[(company_id, fy_key)] = seq_num
                quote_num = format_quotation_number_preview(
                    prefix=cfg["prefix"],
                    separator=cfg["separator"],
                    use_financial_year=cfg["use_financial_year"],
                    financial_year_format=cfg["financial_year_format"],
                    sequence_padding=int(cfg["sequence_padding"]),
                    sequence_number=seq_num,
                    quote_date=qdate,
                )
                qid = uuid4()
                record = {
                    **header,
                    "id": str(qid),
                    "company_id": str(company_id),
                    "quotation_number": quote_num,
                    "financial_year": fy,
                    "sequence_number": seq_num,
                    "status": "draft",
                    "version": 1,
                    "revision_number": 1,
                    "is_active": True,
                    "created_by": str(uid),
                    "updated_by": str(uid),
                    "created_at": now,
                    "updated_at": now,
                }
                self._db.quotations[qid] = record
                ver = 1
            else:
                existing = self._db.quotations.get(quotation_id)
                if not existing or existing["company_id"] != str(company_id):
                    raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Quotation not found.")
                if expected_version != existing["version"]:
                    raise HTTPException(
                        status_code=status.HTTP_409_CONFLICT,
                        detail="This quotation was modified by another session. Reload before saving.",
                    )
                ver = existing["version"] + 1
                qid = quotation_id
                quote_num = existing["quotation_number"]
                self._db.quotations[qid] = {
                    **existing,
                    **header,
                    "version": ver,
                    "updated_by": str(uid),
                    "updated_at": now,
                }

            self._db.sections[qid] = [
                {**s, "company_id": str(company_id), "quotation_id": str(qid)}
                for s in sections
            ]
            self._db.items[qid] = [
                {**it, "company_id": str(company_id), "quotation_id": str(qid)}
                for it in items
            ]
            if internal_notes:
                self._db.internal_notes[qid] = internal_notes
            else:
                self._db.internal_notes.pop(qid, None)
            return {"id": str(qid), "quotation_number": quote_num, "version": ver}

    async def set_quotation_active_state(self, company_id: UUID, quotation_id: UUID, is_active: bool, access_token: str) -> dict[str, Any] | None:
        with self._db.lock:
            q = self._db.quotations.get(quotation_id)
            if not q or q["company_id"] != str(company_id):
                return None
            q["is_active"] = is_active
            return dict(q)


def _make_client(db: FakeQuotationDB, user_id: UUID) -> TestClient:
    app = create_app(Settings(_env_file=None))
    fake_supabase = FakeQuotationSupabaseClient(db)

    async def _override_user() -> AuthenticatedUser:
        return AuthenticatedUser(
            user_id=user_id,
            email=f"{user_id}@example.com",
            role="authenticated",
            access_token=f"{user_id}:token",
            claims={},
        )

    app.dependency_overrides[get_current_user] = _override_user
    app.dependency_overrides[get_supabase_rest_client] = lambda: fake_supabase
    return TestClient(app)


def _sample_save_payload(customer_id: UUID = CUST_A) -> dict[str, Any]:
    return {
        "customer_id": str(customer_id),
        "title": "Main Switchboard & Cabling",
        "project_name": "Plant Expansion Phase 2",
        "quotation_date": "2026-12-14",
        "validity_date": "2026-12-29",
        "company_state": "Maharashtra",
        "place_of_supply_state": "Maharashtra",
        "gst_pricing_mode": "exclusive",
        "tax_mode": "auto",
        "discount_type": "percentage",
        "discount_value": "10.00",
        "payment_terms": "50% advance",
        "internal_notes": "Target margin 24%",
        "sections": [
            {"client_key": "sec-1", "title": "Cables & Supply", "sort_order": 0},
            {"client_key": "sec-2", "title": "Panel Erection", "sort_order": 1},
        ],
        "items": [
            {
                "section_key": "sec-1",
                "item_type": "material",
                "material_id": str(MAT_A),
                "item_code": "CAB-16",
                "name": "Polycab 4C 16sqmm Cable",
                "unit_name": "Meter",
                "unit_symbol": "m",
                "quantity": "10.500",
                "unit_price": "320.00",
                "discount_type": "none",
                "discount_value": "0.00",
                "tax_treatment": "taxable",
                "gst_rate": "18.00",
                "sort_order": 0,
            },
            {
                "section_key": "sec-2",
                "item_type": "service",
                "service_id": str(SRV_A),
                "item_code": "SRV-TERM",
                "name": "Main LT Panel Termination",
                "unit_name": "Job",
                "quantity": "1.000",
                "unit_price": "1500.00",
                "discount_type": "fixed",
                "discount_value": "100.00",
                "tax_treatment": "taxable",
                "gst_rate": "12.00",
                "sort_order": 1,
            },
            {
                "section_key": "sec-2",
                "item_type": "custom",
                "name": "Testing & Commissioning Kit",
                "unit_name": "Nos",
                "quantity": "2.000",
                "unit_price": "250.00",
                "discount_type": "none",
                "discount_value": "0.00",
                "tax_treatment": "zero_rated",
                "gst_rate": "0.00",
                "sort_order": 2,
            },
        ],
    }


def test_quotation_lifecycle_snapshots_concurrency_and_cost_protection() -> None:
    db = FakeQuotationDB()
    owner_headers = {"X-Company-ID": str(COMPANY_A)}
    est_headers = {"X-Company-ID": str(COMPANY_A)}
    viewer_headers = {"X-Company-ID": str(COMPANY_A)}
    outsider_headers = {"X-Company-ID": str(COMPANY_B)}

    with (
        _make_client(db, USER_OWNER) as owner_c,
        _make_client(db, USER_ESTIMATOR) as est_c,
        _make_client(db, USER_VIEWER) as viewer_c,
        _make_client(db, USER_OUTSIDER) as outsider_c,
    ):
        # 1. Estimator creates draft atomically -> gets WQ-26-27-0001 and version=1
        create_res = est_c.post("/api/v1/quotations", headers=est_headers, json=_sample_save_payload())
        assert create_res.status_code == 201
        created = create_res.json()
        qid = created["id"]
        assert created["quotation_number"] == "WQ-26-27-0001"
        assert created["version"] == 1
        assert created["internal_notes"] == "Target margin 24%"
        assert Decimal(created["cgst_amount"]) > Decimal("0")
        assert Decimal(created["sgst_amount"]) > Decimal("0")
        assert len(created["sections"]) == 2
        assert len(created["items"]) == 3

        # Confidential material/service costs NEVER leaked in quotation responses
        raw_text = create_res.text
        assert "purchase_price" not in raw_text
        assert "cost_price" not in raw_text

        # 2. Historical snapshot isolation: mutate catalogue & customer afterwards -> saved quote unchanged
        db.materials[MAT_A]["selling_price"] = "9999.00"
        db.customers[CUST_A]["name"] = "Renamed Customer Corp"
        fetched = owner_c.get(f"/api/v1/quotations/{qid}", headers=owner_headers).json()
        assert fetched["customer_name_snapshot"] == "Metro Builders"
        assert fetched["items"][0]["unit_price"] == "320.00"

        # 3. Client-submitted calculated totals rejected by schema validation (extra="forbid")
        assert est_c.post(
            "/api/v1/quotations",
            headers=est_headers,
            json={**_sample_save_payload(), "grand_total": "1.00"},
        ).status_code == 422

        # 4. Optimistic concurrency + historical customer snapshot preservation vs explicit refresh + rate overrides
        v2_payload = _sample_save_payload()
        v2_payload["expected_version"] = 1
        v2_payload["title"] = "Updated v2 Title"
        v2_payload["items"][0]["unit_price"] = "345.00"  # Authorized quotation rate override vs catalogue 9999.00
        v2_res = est_c.put(
            f"/api/v1/quotations/{qid}",
            headers=est_headers,
            json=v2_payload,
        )
        assert v2_res.status_code == 200
        v2_json = v2_res.json()
        assert v2_json["version"] == 2
        assert v2_json["quotation_number"] == "WQ-26-27-0001"
        assert v2_json["customer_name_snapshot"] == "Metro Builders"
        assert v2_json["items"][0]["unit_price"] == "345.00"

        # Explicit refresh_customer_snapshot=True pulls updated CRM customer snapshot cleanly -> version=3
        v3_res = est_c.put(
            f"/api/v1/quotations/{qid}",
            headers=est_headers,
            json={**_sample_save_payload(), "expected_version": 2, "refresh_customer_snapshot": True, "title": "Updated v3 Refreshed"},
        )
        assert v3_res.status_code == 200
        assert v3_res.json()["version"] == 3
        assert v3_res.json()["customer_name_snapshot"] == "Renamed Customer Corp"

        stale_res = est_c.put(
            f"/api/v1/quotations/{qid}",
            headers=est_headers,
            json={**_sample_save_payload(), "expected_version": 2, "title": "Stale Overwrite"},
        )
        assert stale_res.status_code == 409

        # 5. Cross-company customer or material rejected (422) with zero partial save
        assert est_c.put(
            f"/api/v1/quotations/{qid}",
            headers=est_headers,
            json={**_sample_save_payload(customer_id=CUST_B), "expected_version": 3},
        ).status_code == 422
        bad_item_payload = _sample_save_payload()
        bad_item_payload["expected_version"] = 3
        bad_item_payload["items"][0]["material_id"] = str(MAT_B)
        assert est_c.put(
            f"/api/v1/quotations/{qid}",
            headers=est_headers,
            json=bad_item_payload,
        ).status_code == 422
        # Confirm version stayed 3 cleanly (no partial overwrite)
        assert owner_c.get(f"/api/v1/quotations/{qid}", headers=owner_headers).json()["title"] == "Updated v3 Refreshed"

        # 6. Viewer: read-only, internal_notes key completely omitted
        v_get = viewer_c.get(f"/api/v1/quotations/{qid}", headers=viewer_headers)
        assert v_get.status_code == 200
        assert "internal_notes" not in v_get.json()
        assert viewer_c.post("/api/v1/quotations", headers=viewer_headers, json=_sample_save_payload()).status_code == 403

        # 7. Numbering config & Archive: owner/admin only (estimator blocked)
        assert est_c.patch(
            "/api/v1/quotations/numbering",
            headers=est_headers,
            json={"prefix": "HACK-", "separator": "-", "use_financial_year": True, "financial_year_format": "YY-YY", "sequence_padding": 4, "starting_number": 1},
        ).status_code == 403
        assert owner_c.patch(
            "/api/v1/quotations/numbering",
            headers=owner_headers,
            json={"prefix": "ELX-", "separator": "-", "use_financial_year": False, "financial_year_format": "YY-YY", "sequence_padding": 4, "starting_number": 50},
        ).status_code == 200
        assert est_c.post(f"/api/v1/quotations/{qid}/archive", headers=est_headers).status_code == 403
        assert owner_c.post(f"/api/v1/quotations/{qid}/archive", headers=owner_headers).json()["is_active"] is False
        assert owner_c.post(f"/api/v1/quotations/{qid}/restore", headers=owner_headers).json()["is_active"] is True

        # 8. Cross-tenant outsider isolation
        assert outsider_c.get(f"/api/v1/quotations/{qid}", headers=outsider_headers).status_code == 404
        assert outsider_c.get(f"/api/v1/quotations/{qid}", headers={"X-Company-ID": str(COMPANY_A)}).status_code == 403


def test_concurrent_quotation_numbering_across_independent_apps() -> None:
    """Concurrent creates across separate app instances must allocate strictly unique sequential numbers."""
    db = FakeQuotationDB()

    def _create_quote() -> str:
        with _make_client(db, USER_OWNER) as client:
            resp = client.post(
                "/api/v1/quotations",
                headers={"X-Company-ID": str(COMPANY_A)},
                json=_sample_save_payload(),
            )
            assert resp.status_code == 201
            return resp.json()["quotation_number"]

    with ThreadPoolExecutor(max_workers=4) as pool:
        numbers = list(pool.map(lambda _: _create_quote(), range(4)))

    assert len(set(numbers)) == 4
    assert sorted(numbers) == ["WQ-26-27-0001", "WQ-26-27-0002", "WQ-26-27-0003", "WQ-26-27-0004"]
