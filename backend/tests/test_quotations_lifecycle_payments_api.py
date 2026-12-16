"""Offline comprehensive tests for Milestone 3.6 lifecycle, revisions, duplication, payments, snapshots & dashboard."""

from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timezone
from decimal import Decimal
import threading
from typing import Any
from uuid import UUID, uuid4

from fastapi import HTTPException, status
from fastapi.testclient import TestClient

from app.core.config import Settings, get_settings
from app.core.security import AuthenticatedUser, get_current_user
from app.main import create_app
from app.services.quotation_attestation import (
    build_attempt_canonical_message,
    build_finalization_canonical_message,
    canonical_json_sha256,
    verify_hmac_sha256_hex,
)
from app.services.quotation_calculator import compute_financial_year, format_quotation_number_preview
from app.services.quotation_document_data import sha256_hex
from app.services.supabase_rest import get_supabase_rest_client

TEST_ATTESTATION_KEY_ID = "v1"
TEST_ATTESTATION_SECRET = "test-only-quotation-attestation-secret-32bytes-minimum-key!"

USER_OWNER = UUID("11111111-1111-1111-1111-111111111111")
USER_ADMIN = UUID("11111111-2222-3333-4444-555555555555")
USER_ESTIMATOR = UUID("22222222-2222-2222-2222-222222222222")
USER_VIEWER = UUID("33333333-3333-3333-3333-333333333333")
USER_OUTSIDER = UUID("44444444-4444-4444-4444-444444444444")

COMPANY_A = UUID("aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa")
COMPANY_B = UUID("bbbbbbbb-bbbb-bbbb-bbbb-bbbbbbbbbbbb")
CUST_A = UUID("cccccccc-0000-0000-0000-000000000001")
MAT_A = UUID("dddddddd-0000-0000-0000-000000000001")
SRV_A = UUID("eeeeeeee-0000-0000-0000-000000000001")


class FakeLifecycleDB:
    """Thread-safe in-memory store simulating Milestone 3.6 Postgres constraints, RPCs & write-once storage."""

    def __init__(self) -> None:
        self.lock = threading.Lock()
        self.memberships: dict[tuple[UUID, UUID], str] = {
            (COMPANY_A, USER_OWNER): "owner",
            (COMPANY_A, USER_ADMIN): "admin",
            (COMPANY_A, USER_ESTIMATOR): "estimator",
            (COMPANY_A, USER_VIEWER): "viewer",
            (COMPANY_B, USER_OUTSIDER): "owner",
        }
        self.companies: dict[UUID, dict[str, Any]] = {
            COMPANY_A: {
                "id": str(COMPANY_A),
                "name": "Apex Electricals Pvt Ltd",
                "email": "quotes@apex.example.com",
                "phone": "+91-20-5555-0100",
                "address": "Plot 18, MIDC Bhosari, Pune",
                "website": "https://apex.example.com",
                "tax_id": "27AABCA1234E1Z5",
                "currency_code": "INR",
                "default_tax_rate": 12.0,
                "quote_prefix": "WQ-",
                "timezone": "Asia/Kolkata",
                "terms_and_conditions": "50% advance, balance before dispatch.",
                "logo_path": None,
            },
            COMPANY_B: {
                "id": str(COMPANY_B),
                "name": "Bolt Overseas Inc",
                "email": "sales@bolt.example.com",
                "phone": "+1-555-0200",
                "address": "Dallas, TX",
                "website": None,
                "tax_id": "US-998877",
                "currency_code": "USD",
                "default_tax_rate": 0.0,
                "quote_prefix": "US-",
                "timezone": "America/New_York",
                "terms_and_conditions": "Net 30.",
                "logo_path": None,
            },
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
            }
        }
        self.materials: dict[UUID, dict[str, Any]] = {
            MAT_A: {
                "id": str(MAT_A),
                "company_id": str(COMPANY_A),
                "name": "Polycab 4C 16sqmm Cable",
                "material_code": "CAB-16",
                "hsn_code": "8544",
                "selling_price": "250.00",
                "purchase_price": "195.00",
                "gst_rate": "18.00",
                "unit": {"name": "Meter", "symbol": "m"},
                "is_active": True,
            }
        }
        self.services: dict[UUID, dict[str, Any]] = {
            SRV_A: {
                "id": str(SRV_A),
                "company_id": str(COMPANY_A),
                "name": "Panel Erection & Testing",
                "service_code": "SRV-01",
                "sac_code": "995461",
                "selling_price": "1000.00",
                "cost_price": "620.00",
                "gst_rate": "18.00",
                "unit": {"name": "Job", "symbol": "job"},
                "is_active": True,
            }
        }
        self.templates: dict[UUID, dict[str, Any]] = {}
        self.storage: dict[str, bytes] = {}
        self.attempts: dict[UUID, dict[str, Any]] = {}
        self.signing_secrets: dict[str, str] = {TEST_ATTESTATION_KEY_ID: TEST_ATTESTATION_SECRET}
        self.sequences: dict[tuple[UUID, str], int] = {}
        self.quotations: dict[UUID, dict[str, Any]] = {}
        self.sections: dict[UUID, list[dict[str, Any]]] = {}
        self.items: dict[UUID, list[dict[str, Any]]] = {}
        self.internal_notes: dict[UUID, str] = {}
        self.payments: dict[UUID, list[dict[str, Any]]] = {}
        self.activity: dict[UUID, list[dict[str, Any]]] = {}
        self.snapshots: dict[UUID, dict[str, Any]] = {}

        now = datetime.now(timezone.utc).isoformat()
        for cname in (COMPANY_A, COMPANY_B):
            tid = uuid4()
            self.templates[tid] = {
                "id": str(tid),
                "company_id": str(cname),
                "name": "Classic Contractor",
                "layout_key": "classic_contractor",
                "description": "Classic compact",
                "is_default": True,
                "is_active": True,
                "template_version": 1,
                "document_title": "QUOTATION",
                "paper_size": "A4",
                "primary_color": "#1E293B",
                "accent_color": "#B45309",
                "margin_top_mm": Decimal("16.0"),
                "margin_bottom_mm": Decimal("16.0"),
                "margin_left_mm": Decimal("14.0"),
                "margin_right_mm": Decimal("14.0"),
                "use_company_logo": True,
                "letterhead_path": None,
                "signature_path": None,
                "header_text": None,
                "footer_text": None,
                "signatory_label": "Authorized Signatory",
                "signatory_name": "P. Engineer",
                "show_customer_signature": True,
                "customer_signatory_label": "Customer Signature",
                "show_company_address": True,
                "show_company_gstin": True,
                "show_company_contact": True,
                "show_hsn_sac": False,
                "show_item_code": False,
                "show_item_description": True,
                "show_discount_column": False,
                "show_gst_column": False,
                "show_gst_breakup": True,
                "show_advance_balance": True,
                "show_amount_in_words": True,
                "show_payment_terms": True,
                "show_terms_and_conditions": True,
                "show_customer_notes": True,
                "show_signature_block": True,
                "show_page_numbers": True,
                "show_draft_watermark": True,
                "default_payment_terms": None,
                "default_terms_and_conditions": None,
                "default_customer_notes": None,
                "created_by": str(USER_OWNER),
                "updated_by": str(USER_OWNER),
                "created_at": now,
                "updated_at": now,
            }

    def log(self, company_id: UUID, quotation_id: UUID, event_type: str, user_id: UUID, metadata: dict[str, Any] | None = None) -> None:
        self.activity.setdefault(quotation_id, []).insert(
            0,
            {
                "id": str(uuid4()),
                "company_id": str(company_id),
                "quotation_id": str(quotation_id),
                "event_type": event_type,
                "actor_user_id": str(user_id),
                "metadata": metadata or {},
                "created_at": datetime.now(timezone.utc).isoformat(),
            },
        )


class FakeLifecycleSupabaseClient:
    def __init__(self, db: FakeLifecycleDB) -> None:
        self._db = db

    @staticmethod
    def _uid(token: str) -> UUID:
        return UUID(token.split(":", 1)[0])

    async def get_membership(self, company_id: UUID, user_id: UUID, access_token: str) -> dict[str, Any] | None:
        role = self._db.memberships.get((company_id, user_id))
        return (
            {"id": str(uuid4()), "company_id": str(company_id), "user_id": str(user_id), "role": role, "is_active": True}
            if role
            else None
        )

    async def get_company(self, company_id: UUID, access_token: str) -> dict[str, Any] | None:
        with self._db.lock:
            row = self._db.companies.get(company_id)
            return dict(row) if row else None

    async def get_customer(self, company_id: UUID, customer_id: UUID, access_token: str) -> dict[str, Any] | None:
        with self._db.lock:
            c = self._db.customers.get(customer_id)
            return dict(c) if c and c["company_id"] == str(company_id) else None

    async def get_material(self, company_id: UUID, material_id: UUID, access_token: str, *, include_purchase_price: bool = False) -> dict[str, Any] | None:
        with self._db.lock:
            m = self._db.materials.get(material_id)
            if not m or m["company_id"] != str(company_id):
                return None
            copy = dict(m)
            if not include_purchase_price:
                copy.pop("purchase_price", None)
            return copy

    async def get_service(self, company_id: UUID, service_id: UUID, access_token: str, *, include_cost_price: bool = False) -> dict[str, Any] | None:
        with self._db.lock:
            s = self._db.services.get(service_id)
            if not s or s["company_id"] != str(company_id):
                return None
            copy = dict(s)
            if not include_cost_price:
                copy.pop("cost_price", None)
            return copy

    async def list_quotation_document_templates(self, company_id: UUID, access_token: str, *, include_archived: bool = False) -> list[dict[str, Any]]:
        with self._db.lock:
            return [
                dict(t)
                for t in self._db.templates.values()
                if t["company_id"] == str(company_id) and (include_archived or t["is_active"])
            ]

    async def get_quotation_document_template(self, company_id: UUID, template_id: UUID, access_token: str) -> dict[str, Any] | None:
        with self._db.lock:
            t = self._db.templates.get(template_id)
            return dict(t) if t and t["company_id"] == str(company_id) else None

    async def set_quotation_document_template(self, company_id: UUID, quotation_id: UUID, template_id: UUID, access_token: str, *, expected_version: int) -> dict[str, Any] | None:
        with self._db.lock:
            q = self._db.quotations.get(quotation_id)
            if not q or q["company_id"] != str(company_id):
                return None
            if q["is_finalized"] or q["status"] != "draft":
                raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Issued quotations are immutable.")
            if q["version"] != expected_version:
                raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Version conflict.")
            q["template_id"] = str(template_id)
            q["version"] += 1
            return dict(q)

    async def get_quotation_number_config(self, company_id: UUID, access_token: str) -> dict[str, Any] | None:
        return None

    async def get_quotation_number_sequence(self, company_id: UUID, fy: str, access_token: str) -> int:
        return self._db.sequences.get((company_id, fy), 0)

    async def upload_storage_object(self, object_path: str, payload_bytes: bytes, content_type: str, access_token: str, *, bucket: str = "company-assets") -> None:
        uid = self._uid(access_token)
        with self._db.lock:
            if bucket == "quotation-documents":
                parts = object_path.split("/")
                if len(parts) != 6 or parts[1] != "quotations" or parts[3] != "final" or parts[5] not in {"quotation.pdf", "quotation.docx"}:
                    raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Unauthorized artifact upload path.")
                qid = UUID(parts[2])
                aid = UUID(parts[4])
                q = self._db.quotations.get(qid)
                att = self._db.attempts.get(aid)
                now_epoch = int(datetime.now(timezone.utc).timestamp())
                if (
                    not q
                    or not att
                    or att["quotation_id"] != str(qid)
                    or att["initiated_by"] != str(uid)
                    or att["status"] != "pending"
                    or att["expires_at_epoch"] <= now_epoch
                    or q["is_finalized"]
                    or q["status"] != "draft"
                    or object_path not in {att["expected_pdf_path"], att["expected_docx_path"]}
                ):
                    raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Unauthorized or expired finalization attempt upload.")
            key = f"{bucket}:{object_path}"
            if key in self._db.storage:
                raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Artifact already exists.")
            self._db.storage[key] = payload_bytes

    async def download_storage_object(self, object_path: str, access_token: str, *, bucket: str = "company-assets", max_bytes: int = 26214400) -> bytes:
        with self._db.lock:
            raw = self._db.storage.get(f"{bucket}:{object_path}")
            if raw is None:
                raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Storage object missing.")
            return raw

    async def delete_storage_object(self, object_path: str, access_token: str, *, bucket: str = "quotation-documents") -> None:
        with self._db.lock:
            if bucket == "quotation-documents":
                parts = object_path.split("/")
                if len(parts) != 6:
                    raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Forbidden path.")
                qid = UUID(parts[2])
                aid = UUID(parts[4])
                q = self._db.quotations.get(qid)
                att = self._db.attempts.get(aid)
                now_epoch = int(datetime.now(timezone.utc).timestamp())
                is_cleanable_status = att is not None and (
                    att["status"] in {"failed", "abandoned", "expired"}
                    or (att["status"] == "pending" and att["expires_at_epoch"] <= now_epoch)
                )
                snap = self._db.snapshots.get(qid)
                is_snap_ref = snap is not None and object_path in {snap["pdf_storage_path"], snap["docx_storage_path"]}
                if not q or q["is_finalized"] or q["status"] != "draft" or not is_cleanable_status or is_snap_ref:
                    raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Cannot delete finalized or active storage object.")
            self._db.storage.pop(f"{bucket}:{object_path}", None)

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
        uid = self._uid(access_token)
        with self._db.lock:
            now = datetime.now(timezone.utc).isoformat()
            if quotation_id is None:
                seq_num = self._db.sequences.get((company_id, "26-27"), 0) + 1
                self._db.sequences[(company_id, "26-27")] = seq_num
                prefix = self._db.companies[company_id]["quote_prefix"]
                qdate = date.fromisoformat(header["quotation_date"])
                fy = compute_financial_year(qdate, "YY-YY")
                qnum = format_quotation_number_preview(
                    prefix=prefix,
                    separator="-",
                    use_financial_year=True,
                    financial_year_format="YY-YY",
                    sequence_padding=4,
                    sequence_number=seq_num,
                    quote_date=qdate,
                )
                qid = uuid4()
                grand = Decimal(str(header["grand_total"]))
                adv_amt = Decimal(str(header.get("requested_advance_amount") or "0.00"))
                rec = {
                    **header,
                    "id": str(qid),
                    "company_id": str(company_id),
                    "quotation_number": qnum,
                    "financial_year": fy,
                    "sequence_number": seq_num,
                    "status": "draft",
                    "version": 1,
                    "revision_number": 1,
                    "root_quotation_id": str(qid),
                    "parent_quotation_id": None,
                    "superseded_by_quotation_id": None,
                    "is_latest_revision": True,
                    "requested_advance_type": header.get("requested_advance_type", "none"),
                    "requested_advance_value": header.get("requested_advance_value", "0.00"),
                    "requested_advance_amount": f"{adv_amt:.2f}",
                    "total_received": "0.00",
                    "outstanding_balance": f"{grand:.2f}",
                    "is_finalized": False,
                    "finalized_at": None,
                    "finalized_by": None,
                    "sent_at": None,
                    "accepted_at": None,
                    "rejected_at": None,
                    "expired_at": None,
                    "superseded_at": None,
                    "lifecycle_reason": None,
                    "is_active": True,
                    "created_by": str(uid),
                    "updated_by": str(uid),
                    "created_at": now,
                    "updated_at": now,
                }
                self._db.quotations[qid] = rec
                self._db.log(company_id, qid, "quotation_created", uid)
                if header.get("duplicated_from_quotation_id"):
                    self._db.log(company_id, qid, "quotation_duplicated", uid)
            else:
                qid = quotation_id
                existing = self._db.quotations.get(qid)
                if not existing or existing["company_id"] != str(company_id):
                    raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Not found.")
                if existing["is_finalized"] or existing["status"] != "draft":
                    raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Only unfinalized draft quotations may be edited.")
                if expected_version != existing["version"]:
                    raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Concurrency conflict.")
                grand = Decimal(str(header["grand_total"]))
                rec = {
                    **existing,
                    **header,
                    "version": existing["version"] + 1,
                    "outstanding_balance": f"{grand:.2f}",
                    "updated_by": str(uid),
                    "updated_at": now,
                }
                self._db.quotations[qid] = rec
                self._db.log(company_id, qid, "quotation_updated", uid)

            self._db.sections[qid] = [{**s, "company_id": str(company_id), "quotation_id": str(qid)} for s in sections]
            self._db.items[qid] = [{**it, "company_id": str(company_id), "quotation_id": str(qid)} for it in items]
            if internal_notes:
                self._db.internal_notes[qid] = internal_notes
            return {"id": str(qid), "quotation_number": rec["quotation_number"], "version": rec["version"]}

    async def get_quotation_detail(self, company_id: UUID, quotation_id: UUID, access_token: str, *, include_internal_notes: bool = False) -> dict[str, Any] | None:
        with self._db.lock:
            q = self._db.quotations.get(quotation_id)
            if not q or q["company_id"] != str(company_id):
                return None
            detail = dict(q)
            if include_internal_notes:
                detail["internal_notes"] = self._db.internal_notes.get(quotation_id)
            detail["sections"] = [dict(s) for s in self._db.sections.get(quotation_id, [])]
            detail["items"] = [dict(it) for it in self._db.items.get(quotation_id, [])]
            return detail

    async def list_quotations(self, company_id: UUID, access_token: str, *, page: int = 1, page_size: int = 20, search: str | None = None, status_filter: str = "active", quote_status: str | None = None, customer_id: UUID | None = None, date_from: str | None = None, date_to: str | None = None, revision_scope: str = "all", sort_by: str = "quotation_date", sort_dir: str = "desc") -> tuple[list[dict[str, Any]], int]:
        with self._db.lock:
            rows = [dict(q) for q in self._db.quotations.values() if q["company_id"] == str(company_id)]
        if status_filter == "active":
            rows = [r for r in rows if r["is_active"]]
        elif status_filter == "archived":
            rows = [r for r in rows if not r["is_active"]]
        if quote_status:
            rows = [r for r in rows if r["status"] == quote_status]
        if revision_scope == "latest_only":
            rows = [r for r in rows if r["is_latest_revision"]]
        if date_from:
            rows = [r for r in rows if r["quotation_date"] >= date_from]
        if date_to:
            rows = [r for r in rows if r["quotation_date"] <= date_to]
        if sort_by == "outstanding_balance":
            rows.sort(key=lambda r: Decimal(str(r["outstanding_balance"])), reverse=(sort_dir == "desc"))
        else:
            rows.sort(key=lambda r: r["quotation_number"], reverse=(sort_dir == "desc"))
        return rows[(page - 1) * page_size : page * page_size], len(rows)

    async def begin_quotation_finalization_attempt_rpc(
        self,
        *,
        company_id: UUID,
        quotation_id: UUID,
        expected_version: int,
        attempt_id: UUID,
        pdf_storage_path: str,
        docx_storage_path: str,
        expires_at_epoch: int,
        key_id: str,
        attempt_hmac: str,
        access_token: str,
    ) -> dict[str, Any]:
        uid = self._uid(access_token)
        with self._db.lock:
            now_epoch = int(datetime.now(timezone.utc).timestamp())
            if expires_at_epoch <= now_epoch or expires_at_epoch > now_epoch + 900:
                raise HTTPException(status_code=422, detail="Attempt expiration invalid or expired.")
            secret = self._db.signing_secrets.get(key_id)
            canon = build_attempt_canonical_message(
                key_id=key_id,
                company_id=company_id,
                quotation_id=quotation_id,
                expected_version=expected_version,
                attempt_id=attempt_id,
                pdf_storage_path=pdf_storage_path,
                docx_storage_path=docx_storage_path,
                expires_at_epoch=expires_at_epoch,
            )
            if not secret or not verify_hmac_sha256_hex(secret, canon, attempt_hmac):
                raise HTTPException(status_code=403, detail="Invalid attempt attestation.")
            q = self._db.quotations.get(quotation_id)
            if not q or q["company_id"] != str(company_id):
                raise HTTPException(status_code=404, detail="Not found.")
            if q["is_finalized"] or q["status"] != "draft" or not q["is_active"]:
                raise HTTPException(status_code=403, detail="Draft quotation required.")
            if q["version"] != expected_version:
                raise HTTPException(status_code=409, detail="Concurrency conflict.")
            for a in self._db.attempts.values():
                if a["quotation_id"] == str(quotation_id) and a["status"] == "pending" and a["expires_at_epoch"] <= now_epoch:
                    a["status"] = "expired"
            active_pending = sum(
                1 for a in self._db.attempts.values()
                if a["quotation_id"] == str(quotation_id) and a["status"] == "pending" and a["expires_at_epoch"] > now_epoch
            )
            if active_pending >= 2:
                raise HTTPException(status_code=429, detail="Too many concurrent finalization attempts.")
            recent_non_final = sum(
                1 for a in self._db.attempts.values()
                if a["quotation_id"] == str(quotation_id) and a["status"] != "finalized"
            )
            if recent_non_final >= 10:
                raise HTTPException(status_code=429, detail="Excessive finalization attempts.")
            self._db.attempts[attempt_id] = {
                "id": str(attempt_id),
                "company_id": str(company_id),
                "quotation_id": str(quotation_id),
                "expected_version": expected_version,
                "key_id": key_id,
                "expected_pdf_path": pdf_storage_path,
                "expected_docx_path": docx_storage_path,
                "status": "pending",
                "initiated_by": str(uid),
                "expires_at_epoch": expires_at_epoch,
                "storage_cleaned_at": None,
            }
            return {"attempt_id": str(attempt_id), "expires_at_epoch": expires_at_epoch, "status": "pending"}

    async def abandon_quotation_finalization_attempt_rpc(
        self, *, company_id: UUID, quotation_id: UUID, attempt_id: UUID, status_value: str, access_token: str
    ) -> dict[str, Any]:
        with self._db.lock:
            att = self._db.attempts.get(attempt_id)
            if not att or att["quotation_id"] != str(quotation_id) or att["company_id"] != str(company_id):
                raise HTTPException(status_code=404, detail="Attempt not found.")
            if att["status"] == "finalized":
                raise HTTPException(status_code=403, detail="Finalized attempt cannot be abandoned.")
            if att["status"] == "pending":
                att["status"] = status_value
            return {"attempt_id": str(attempt_id), "status": att["status"], "pdf_storage_path": att["expected_pdf_path"], "docx_storage_path": att["expected_docx_path"]}

    async def list_cleanable_finalization_attempts_rpc(
        self, *, company_id: UUID, quotation_id: UUID, access_token: str
    ) -> list[dict[str, Any]]:
        with self._db.lock:
            now_epoch = int(datetime.now(timezone.utc).timestamp())
            q = self._db.quotations.get(quotation_id)
            if not q or q["is_finalized"] or q["status"] != "draft":
                return []
            out: list[dict[str, Any]] = []
            for a in self._db.attempts.values():
                if a["company_id"] != str(company_id) or a["quotation_id"] != str(quotation_id):
                    continue
                if a["status"] == "pending" and a["expires_at_epoch"] <= now_epoch:
                    a["status"] = "expired"
                if a["status"] in {"failed", "abandoned", "expired"} and a["storage_cleaned_at"] is None:
                    out.append({
                        "attempt_id": a["id"],
                        "pdf_storage_path": a["expected_pdf_path"],
                        "docx_storage_path": a["expected_docx_path"],
                        "status": a["status"],
                    })
            return out

    async def mark_finalization_attempt_cleaned_rpc(
        self, *, company_id: UUID, quotation_id: UUID, attempt_id: UUID, access_token: str
    ) -> dict[str, Any]:
        with self._db.lock:
            att = self._db.attempts.get(attempt_id)
            if not att:
                raise HTTPException(status_code=404, detail="Attempt not found.")
            if f"quotation-documents:{att['expected_pdf_path']}" in self._db.storage or f"quotation-documents:{att['expected_docx_path']}" in self._db.storage:
                raise HTTPException(status_code=422, detail="Objects still exist.")
            att["storage_cleaned_at"] = datetime.now(timezone.utc).isoformat()
            return {"attempt_id": str(attempt_id), "cleaned": True}

    async def finalize_and_issue_quotation_rpc(self, payload: dict[str, Any], access_token: str) -> dict[str, Any]:
        uid = self._uid(access_token)
        cid = UUID(payload["p_company_id"])
        qid = UUID(payload["p_quotation_id"])
        aid = UUID(payload["p_attempt_id"])
        now_epoch = int(datetime.now(timezone.utc).timestamp())
        with self._db.lock:
            if int(payload["p_expires_at_epoch"]) < now_epoch:
                raise HTTPException(status_code=403, detail="Finalization attestation expired.")
            q = self._db.quotations.get(qid)
            if not q or q["company_id"] != str(cid):
                raise HTTPException(status_code=404, detail="Not found.")
            if q["is_finalized"] or q["status"] != "draft":
                raise HTTPException(status_code=409, detail="Already finalized.")
            if q["version"] != payload["p_expected_version"]:
                raise HTTPException(status_code=409, detail="Concurrency conflict.")
            att = self._db.attempts.get(aid)
            if (
                not att
                or att["company_id"] != str(cid)
                or att["quotation_id"] != str(qid)
                or att["status"] != "pending"
                or att["initiated_by"] != str(uid)
                or att["expires_at_epoch"] <= now_epoch
                or att["expires_at_epoch"] != int(payload["p_expires_at_epoch"])
                or att["expected_version"] != q["version"]
            ):
                raise HTTPException(status_code=403, detail="Invalid finalization attempt.")
            snap_dig = canonical_json_sha256(payload["p_snapshot_payload"])
            tb_dig = canonical_json_sha256({"company": payload["p_company_snapshot"], "template": payload["p_template_snapshot"]})
            if snap_dig != payload["p_snapshot_digest"].lower() or tb_dig != payload["p_template_branding_digest"].lower():
                raise HTTPException(status_code=403, detail="Canonical digest mismatch.")
            secret = self._db.signing_secrets.get(payload["p_key_id"])
            canon = build_finalization_canonical_message(
                key_id=payload["p_key_id"],
                company_id=cid,
                quotation_id=qid,
                expected_version=int(payload["p_expected_version"]),
                attempt_id=aid,
                pdf_storage_path=payload["p_pdf_storage_path"],
                docx_storage_path=payload["p_docx_storage_path"],
                pdf_sha256=payload["p_pdf_sha256"],
                docx_sha256=payload["p_docx_sha256"],
                pdf_size_bytes=int(payload["p_pdf_size_bytes"]),
                docx_size_bytes=int(payload["p_docx_size_bytes"]),
                snapshot_digest=snap_dig,
                template_branding_digest=tb_dig,
                expires_at_epoch=int(payload["p_expires_at_epoch"]),
            )
            if not secret or not verify_hmac_sha256_hex(secret, canon, payload["p_attestation_hmac"]):
                raise HTTPException(status_code=403, detail="Forged or invalid attestation HMAC.")
            if (
                f"quotation-documents:{payload['p_pdf_storage_path']}" not in self._db.storage
                or f"quotation-documents:{payload['p_docx_storage_path']}" not in self._db.storage
            ):
                raise HTTPException(status_code=422, detail="Artifacts missing in storage.")
            snap_pay = payload["p_snapshot_payload"]
            if (
                Decimal(str(snap_pay["grand_total"])) != Decimal(str(q["grand_total"]))
                or snap_pay["quotation_number"] != q["quotation_number"]
                or snap_pay["status"] != "sent"
            ):
                raise HTTPException(status_code=422, detail="Snapshot mismatch against quotation.")
            now = datetime.now(timezone.utc).isoformat()
            att["status"] = "finalized"
            q["status"] = "sent"
            q["is_finalized"] = True
            q["finalized_at"] = now
            q["finalized_by"] = str(uid)
            q["sent_at"] = now
            q["version"] += 1
            if q.get("parent_quotation_id"):
                parent = self._db.quotations.get(UUID(str(q["parent_quotation_id"])))
                if parent and parent["status"] == "sent" and Decimal(str(parent["total_received"])) == Decimal("0.00"):
                    parent["status"] = "superseded"
                    parent["superseded_at"] = now
                    parent["superseded_by_quotation_id"] = str(qid)
                    parent["version"] += 1
                    self._db.log(cid, UUID(str(parent["id"])), "quotation_superseded", uid)
            self._db.snapshots[qid] = {
                "id": str(uuid4()),
                "company_id": str(cid),
                "quotation_id": str(qid),
                "attempt_id": str(aid),
                "quotation_version": q["version"],
                "revision_number": q["revision_number"],
                "quotation_number": q["quotation_number"],
                "snapshot_payload": payload["p_snapshot_payload"],
                "template_snapshot": payload["p_template_snapshot"],
                "company_snapshot": payload["p_company_snapshot"],
                "customer_snapshot": payload["p_customer_snapshot"],
                "advance_balance_snapshot": payload["p_advance_balance_snapshot"],
                "snapshot_digest": snap_dig,
                "template_branding_digest": tb_dig,
                "document_generator_version": payload["p_document_generator_version"],
                "pdf_storage_path": payload["p_pdf_storage_path"],
                "pdf_sha256": payload["p_pdf_sha256"],
                "pdf_size_bytes": payload["p_pdf_size_bytes"],
                "docx_storage_path": payload["p_docx_storage_path"],
                "docx_sha256": payload["p_docx_sha256"],
                "docx_size_bytes": payload["p_docx_size_bytes"],
                "finalized_at": now,
                "finalized_by": str(uid),
            }
            self._db.log(cid, qid, "quotation_finalized", uid)
            self._db.log(cid, qid, "quotation_sent", uid)
            return dict(q)

    async def get_quotation_document_snapshot(self, company_id: UUID, quotation_id: UUID, access_token: str) -> dict[str, Any] | None:
        with self._db.lock:
            snap = self._db.snapshots.get(quotation_id)
            return dict(snap) if snap and snap["company_id"] == str(company_id) else None

    async def transition_quotation_status_rpc(self, company_id: UUID, quotation_id: UUID, target_status: str, expected_version: int, reason: str | None, access_token: str) -> dict[str, Any]:
        uid = self._uid(access_token)
        role = self._db.memberships.get((company_id, uid))
        with self._db.lock:
            q = self._db.quotations.get(quotation_id)
            if not q or q["company_id"] != str(company_id):
                raise HTTPException(status_code=404, detail="Not found.")
            if target_status in {"accepted", "rejected"} and role not in {"owner", "admin"}:
                raise HTTPException(status_code=403, detail="Only owners/admins may accept or reject.")
            if q["version"] != expected_version:
                raise HTTPException(status_code=409, detail="Concurrency conflict.")
            allowed = {("sent", "accepted"), ("sent", "rejected"), ("sent", "expired"), ("draft", "expired")}
            if (q["status"], target_status) not in allowed:
                raise HTTPException(status_code=409, detail="Invalid lifecycle transition.")
            q["status"] = target_status
            q["lifecycle_reason"] = reason
            q["version"] += 1
            self._db.log(company_id, quotation_id, f"quotation_{target_status}", uid, {"reason": reason})
            return dict(q)

    async def create_quotation_revision_rpc(self, company_id: UUID, quotation_id: UUID, expected_version: int, access_token: str) -> dict[str, Any]:
        uid = self._uid(access_token)
        with self._db.lock:
            src = self._db.quotations.get(quotation_id)
            if not src or src["company_id"] != str(company_id):
                raise HTTPException(status_code=404, detail="Not found.")
            if not src["is_latest_revision"] or src["status"] in {"draft", "superseded"}:
                raise HTTPException(status_code=409, detail="Only latest issued revision may spawn a new revision.")
            if src["version"] != expected_version:
                raise HTTPException(status_code=409, detail="Concurrency conflict.")

            new_rev_num = int(src["revision_number"]) + 1
            base_num = src["quotation_number"].split("-R")[0]
            new_qid = uuid4()
            now = datetime.now(timezone.utc).isoformat()
            src["is_latest_revision"] = False
            src["version"] += 1

            new_q = {
                **src,
                "id": str(new_qid),
                "quotation_number": f"{base_num}-R{new_rev_num}",
                "status": "draft",
                "version": 1,
                "revision_number": new_rev_num,
                "parent_quotation_id": str(quotation_id),
                "superseded_by_quotation_id": None,
                "is_latest_revision": True,
                "is_finalized": False,
                "finalized_at": None,
                "total_received": "0.00",
                "outstanding_balance": src["grand_total"],
                "created_at": now,
                "updated_at": now,
            }
            self._db.quotations[new_qid] = new_q
            self._db.sections[new_qid] = [dict(s) for s in self._db.sections.get(quotation_id, [])]
            self._db.items[new_qid] = [dict(it) for it in self._db.items.get(quotation_id, [])]
            if quotation_id in self._db.internal_notes:
                self._db.internal_notes[new_qid] = self._db.internal_notes[quotation_id]
            self._db.log(company_id, new_qid, "revision_created", uid)
            return {"id": str(new_qid), "quotation_number": new_q["quotation_number"], "version": 1}

    async def list_quotation_revisions(self, company_id: UUID, root_quotation_id: UUID, access_token: str) -> list[dict[str, Any]]:
        with self._db.lock:
            rows = [
                dict(q)
                for q in self._db.quotations.values()
                if q["company_id"] == str(company_id) and q["root_quotation_id"] == str(root_quotation_id)
            ]
            rows.sort(key=lambda r: r["revision_number"], reverse=True)
            return rows

    async def list_quotation_payments(self, company_id: UUID, quotation_id: UUID, access_token: str, *, include_notes: bool = True) -> list[dict[str, Any]]:
        with self._db.lock:
            entries = [dict(p) for p in self._db.payments.get(quotation_id, [])]
            if not include_notes:
                for e in entries:
                    e.pop("notes", None)
            return entries

    async def record_quotation_payment_rpc(self, company_id: UUID, quotation_id: UUID, amount: str, payment_date: str | None, payment_category: str, payment_method: str, idempotency_key: str, reference_number: str | None, notes: str | None, access_token: str) -> dict[str, Any]:
        uid = self._uid(access_token)
        with self._db.lock:
            q = self._db.quotations.get(quotation_id)
            if not q or q["company_id"] != str(company_id):
                raise HTTPException(status_code=404, detail="Not found.")
            if q["status"] not in {"sent", "accepted"}:
                raise HTTPException(status_code=409, detail="Payments require sent or accepted quotation.")
            eff_date = payment_date or date.today().isoformat()
            amt = Decimal(amount)
            existing_list = self._db.payments.setdefault(quotation_id, [])
            for p in existing_list:
                if p["idempotency_key"] == idempotency_key:
                    if (
                        p["entry_type"] == "payment"
                        and Decimal(p["amount"]) == amt
                        and p["payment_category"] == payment_category
                        and p["payment_method"] == payment_method
                        and p["payment_date"] == eff_date
                        and p["reference_number"] == reference_number
                        and p["notes"] == notes
                    ):
                        return {
                            "quotation_id": str(quotation_id),
                            "payment_id": p["id"],
                            "total_received": q["total_received"],
                            "outstanding_balance": q["outstanding_balance"],
                            "idempotent_replay": True,
                        }
                    raise HTTPException(
                        status_code=409,
                        detail="Idempotency key already used with different payment parameters.",
                    )
            outstanding = Decimal(q["outstanding_balance"])
            if amt > outstanding:
                raise HTTPException(status_code=422, detail="Payment exceeds outstanding balance.")
            new_rec = Decimal(q["total_received"]) + amt
            new_out = Decimal(q["grand_total"]) - new_rec
            q["total_received"] = f"{new_rec:.2f}"
            q["outstanding_balance"] = f"{new_out:.2f}"
            pid = str(uuid4())
            existing_list.insert(
                0,
                {
                    "id": pid,
                    "company_id": str(company_id),
                    "quotation_id": str(quotation_id),
                    "entry_type": "payment",
                    "reversed_payment_id": None,
                    "amount": f"{amt:.2f}",
                    "payment_date": payment_date or date.today().isoformat(),
                    "payment_category": payment_category,
                    "payment_method": payment_method,
                    "reference_number": reference_number,
                    "notes": notes,
                    "idempotency_key": idempotency_key,
                    "recorded_by": str(uid),
                    "created_at": datetime.now(timezone.utc).isoformat(),
                },
            )
            self._db.log(company_id, quotation_id, "payment_recorded", uid)
            return {
                "quotation_id": str(quotation_id),
                "payment_id": pid,
                "total_received": q["total_received"],
                "outstanding_balance": q["outstanding_balance"],
                "idempotent_replay": False,
            }

    async def reverse_quotation_payment_rpc(self, company_id: UUID, quotation_id: UUID, payment_id: UUID, idempotency_key: str, reason: str | None, access_token: str) -> dict[str, Any]:
        uid = self._uid(access_token)
        with self._db.lock:
            q = self._db.quotations.get(quotation_id)
            if not q or q["company_id"] != str(company_id):
                raise HTTPException(status_code=404, detail="Not found.")
            existing_list = self._db.payments.setdefault(quotation_id, [])
            for p in existing_list:
                if p["idempotency_key"] == idempotency_key:
                    if (
                        p["entry_type"] == "reversal"
                        and p["reversed_payment_id"] == str(payment_id)
                        and p["notes"] == reason
                    ):
                        return {
                            "quotation_id": str(quotation_id),
                            "reversal_id": p["id"],
                            "reversed_payment_id": str(payment_id),
                            "total_received": q["total_received"],
                            "outstanding_balance": q["outstanding_balance"],
                            "idempotent_replay": True,
                        }
                    raise HTTPException(
                        status_code=409,
                        detail="Idempotency key already used for a different payment entry.",
                    )
            target = next((p for p in existing_list if p["id"] == str(payment_id) and p["entry_type"] == "payment"), None)
            if not target:
                raise HTTPException(status_code=404, detail="Payment not found.")
            if any(p["reversed_payment_id"] == str(payment_id) for p in existing_list):
                raise HTTPException(status_code=409, detail="Payment already reversed.")
            amt = Decimal(target["amount"])
            new_rec = Decimal(q["total_received"]) - amt
            new_out = Decimal(q["grand_total"]) - new_rec
            q["total_received"] = f"{new_rec:.2f}"
            q["outstanding_balance"] = f"{new_out:.2f}"
            rid = str(uuid4())
            existing_list.insert(
                0,
                {
                    "id": rid,
                    "company_id": str(company_id),
                    "quotation_id": str(quotation_id),
                    "entry_type": "reversal",
                    "reversed_payment_id": str(payment_id),
                    "amount": f"{amt:.2f}",
                    "payment_date": date.today().isoformat(),
                    "payment_category": target["payment_category"],
                    "payment_method": target["payment_method"],
                    "reference_number": None,
                    "notes": reason,
                    "idempotency_key": idempotency_key,
                    "recorded_by": str(uid),
                    "created_at": datetime.now(timezone.utc).isoformat(),
                },
            )
            self._db.log(company_id, quotation_id, "payment_reversed", uid)
            return {
                "quotation_id": str(quotation_id),
                "reversal_id": rid,
                "reversed_payment_id": str(payment_id),
                "total_received": q["total_received"],
                "outstanding_balance": q["outstanding_balance"],
                "idempotent_replay": False,
            }

    async def list_quotation_activity(self, company_id: UUID, quotation_id: UUID, access_token: str) -> list[dict[str, Any]]:
        with self._db.lock:
            return list(self._db.activity.get(quotation_id, []))

    async def get_quotation_dashboard_metrics_rpc(self, company_id: UUID, access_token: str) -> dict[str, Any]:
        with self._db.lock:
            active_quotes = [
                q
                for q in self._db.quotations.values()
                if q["company_id"] == str(company_id) and q["is_active"] and q["status"] != "superseded"
            ]
            by_ccy: dict[str, dict[str, Any]] = {}
            for q in active_quotes:
                ccy = q["currency_code"]
                bucket = by_ccy.setdefault(
                    ccy,
                    {
                        "currency_code": ccy,
                        "quoted_count": 0,
                        "quoted_value": Decimal("0.00"),
                        "draft_value": Decimal("0.00"),
                        "accepted_count": 0,
                        "accepted_value": Decimal("0.00"),
                        "total_received": Decimal("0.00"),
                        "outstanding_balance": Decimal("0.00"),
                    },
                )
                gt = Decimal(q["grand_total"])
                rec = Decimal(q["total_received"])
                out = Decimal(q["outstanding_balance"])
                if q["status"] == "draft":
                    bucket["draft_value"] += gt
                if q["status"] in {"sent", "accepted", "rejected", "expired"}:
                    bucket["quoted_count"] += 1
                    bucket["quoted_value"] += gt
                if q["status"] == "accepted":
                    bucket["accepted_count"] += 1
                    bucket["accepted_value"] += gt
                bucket["total_received"] += rec
                if q["status"] in {"sent", "accepted"}:
                    bucket["outstanding_balance"] += out

            return {
                "business_date": date.today().isoformat(),
                "counts": {
                    "total_quotations": len(active_quotes),
                    "draft_count": sum(1 for q in active_quotes if q["status"] == "draft"),
                    "sent_count": sum(1 for q in active_quotes if q["status"] == "sent"),
                    "accepted_count": sum(1 for q in active_quotes if q["status"] == "accepted"),
                    "rejected_count": sum(1 for q in active_quotes if q["status"] == "rejected"),
                    "expired_count": sum(1 for q in active_quotes if q["status"] == "expired"),
                    "overdue_sent_count": 0,
                    "superseded_count": sum(1 for q in self._db.quotations.values() if q["company_id"] == str(company_id) and q["status"] == "superseded"),
                    "archived_count": sum(1 for q in self._db.quotations.values() if q["company_id"] == str(company_id) and not q["is_active"]),
                    "acceptance_rate_pct": None,
                },
                "currency_metrics": [
                    {k: f"{v:.2f}" if isinstance(v, Decimal) else v for k, v in b.items()}
                    for b in by_ccy.values()
                ],
                "monthly_trends": [],
                "recent_quotations": [],
                "recent_activity": [],
            }


def _client(db: FakeLifecycleDB, uid: UUID) -> TestClient:
    test_settings = Settings(
        _env_file=None,
        quotation_attestation_key_id=TEST_ATTESTATION_KEY_ID,
        quotation_attestation_secret=TEST_ATTESTATION_SECRET,
        quotation_attestation_ttl_seconds=300,
    )
    app = create_app(test_settings)
    fake = FakeLifecycleSupabaseClient(db)

    async def _user() -> AuthenticatedUser:
        return AuthenticatedUser(user_id=uid, email=f"{uid}@example.com", role="authenticated", access_token=f"{uid}:tok", claims={})

    app.dependency_overrides[get_settings] = lambda: test_settings
    app.dependency_overrides[get_current_user] = _user
    app.dependency_overrides[get_supabase_rest_client] = lambda: fake
    return TestClient(app)


def _draft_payload() -> dict[str, Any]:
    return {
        "customer_id": str(CUST_A),
        "title": "HT Substation Panel Installation",
        "quotation_date": "2026-12-15",
        "validity_date": "2027-01-14",
        "company_state": "Maharashtra",
        "place_of_supply_state": "Maharashtra",
        "gst_pricing_mode": "exclusive",
        "tax_mode": "auto",
        "discount_type": "none",
        "discount_value": "0.00",
        "requested_advance_type": "percentage",
        "requested_advance_value": "40.00",
        "internal_notes": "SECRET_COST_MARGIN_42_PERCENT",
        "sections": [],
        "items": [
            {
                "item_type": "material",
                "material_id": str(MAT_A),
                "name": "Polycab 4C 16sqmm Cable",
                "unit_name": "Meter",
                "unit_symbol": "m",
                "quantity": "10",
                "unit_price": "250.00",
                "discount_type": "none",
                "discount_value": "0.00",
                "tax_treatment": "taxable",
                "gst_rate": "18.00",
                "sort_order": 0,
            }
        ],
    }


def test_finalization_immutability_sha256_revisions_payments_and_rbac() -> None:
    db = FakeLifecycleDB()
    owner = _client(db, USER_OWNER)
    estimator = _client(db, USER_ESTIMATOR)
    viewer = _client(db, USER_VIEWER)
    outsider = _client(db, USER_OUTSIDER)

    h_a = {"X-Company-ID": str(COMPANY_A)}
    h_b = {"X-Company-ID": str(COMPANY_B)}

    # 1. Create draft with 40% requested advance (2500 + 18% GST = 2950 -> advance = 1180.00)
    created = owner.post("/api/v1/quotations", headers=h_a, json=_draft_payload())
    assert created.status_code == 201
    qid = created.json()["id"]
    assert Decimal(created.json()["grand_total"]) == Decimal("2950.00")
    assert Decimal(created.json()["requested_advance_amount"]) == Decimal("1180.00")

    # 2. Estimator can finalize & mark sent -> immutable PDF/DOCX artifacts frozen
    fin = estimator.post(
        f"/api/v1/quotations/{qid}/finalize",
        headers=h_a,
        json={"expected_version": 1},
    )
    assert fin.status_code == 200
    assert fin.json()["status"] == "sent"
    assert fin.json()["is_finalized"] is True

    snap = owner.get(f"/api/v1/quotations/{qid}/snapshot", headers=h_a)
    assert snap.status_code == 200
    pdf_hash_1 = snap.json()["pdf_sha256"]
    docx_hash_1 = snap.json()["docx_sha256"]

    pdf_1 = owner.get(f"/api/v1/quotations/{qid}/documents/pdf", headers=h_a)
    assert pdf_1.status_code == 200
    assert pdf_1.headers.get("X-Document-Snapshot") == "immutable"
    assert sha256_hex(pdf_1.content) == pdf_hash_1

    # 3. Mutate company branding & template -> finalized quote MUST still return bit-identical bytes & block ?template_id=
    db.companies[COMPANY_A]["name"] = "Rebranded Apex Corp"
    tpl_id = next(UUID(t["id"]) for t in db.templates.values() if t["company_id"] == str(COMPANY_A))
    db.templates[tpl_id]["document_title"] = "RENAMED TEMPLATE"
    pdf_2 = owner.get(f"/api/v1/quotations/{qid}/documents/pdf", headers=h_a)
    docx_2 = owner.get(f"/api/v1/quotations/{qid}/documents/docx", headers=h_a)
    assert sha256_hex(pdf_2.content) == pdf_hash_1
    assert sha256_hex(docx_2.content) == docx_hash_1
    assert owner.get(f"/api/v1/quotations/{qid}/documents/preview?template_id={tpl_id}", headers=h_a).status_code == 409

    # 4. Tampering check: corrupting storage object triggers 502 integrity error
    snap_path = next(iter(db.storage.keys()))
    assert snap_path.startswith("quotation-documents:")
    if snap_path.endswith(".pdf"):
        orig = db.storage[snap_path]
        db.storage[snap_path] = b"corrupted"
        assert owner.get(f"/api/v1/quotations/{qid}/documents/pdf", headers=h_a).status_code == 502
        db.storage[snap_path] = orig

    # 5. RBAC: Estimator cannot accept/reject (403); Owner accepts (200)
    assert estimator.post(
        f"/api/v1/quotations/{qid}/transition",
        headers=h_a,
        json={"target_status": "accepted", "expected_version": 2},
    ).status_code == 403
    acc = owner.post(
        f"/api/v1/quotations/{qid}/transition",
        headers=h_a,
        json={"target_status": "accepted", "expected_version": 2, "reason": "PO signed"},
    )
    assert acc.status_code == 200
    assert acc.json()["status"] == "accepted"

    # 6. Payments: estimator blocked (403), owner records advance with idempotency, balance updated, viewer hides payment notes
    assert estimator.post(
        f"/api/v1/quotations/{qid}/payments",
        headers=h_a,
        json={"amount": "1180.00", "payment_category": "advance", "payment_method": "upi", "idempotency_key": "k1"},
    ).status_code == 403
    p1 = owner.post(
        f"/api/v1/quotations/{qid}/payments",
        headers=h_a,
        json={
            "amount": "1180.00",
            "payment_category": "advance",
            "payment_method": "upi",
            "reference_number": "UTR-991",
            "notes": "SECRET_CASH_NOTE_DO_NOT_LEAK",
            "idempotency_key": "pay-idem-1",
        },
    )
    assert p1.status_code == 201
    assert p1.json()["outstanding_balance"] == "1770.00"
    replay = owner.post(
        f"/api/v1/quotations/{qid}/payments",
        headers=h_a,
        json={
            "amount": "1180.00",
            "payment_category": "advance",
            "payment_method": "upi",
            "reference_number": "UTR-991",
            "notes": "SECRET_CASH_NOTE_DO_NOT_LEAK",
            "idempotency_key": "pay-idem-1",
        },
    )
    assert replay.status_code == 201
    assert replay.json()["idempotent_replay"] is True

    # Reusing same idempotency_key with ANY changed parameter MUST fail 409 Conflict
    assert owner.post(
        f"/api/v1/quotations/{qid}/payments",
        headers=h_a,
        json={
            "amount": "1180.00",
            "payment_category": "balance",
            "payment_method": "upi",
            "reference_number": "UTR-991",
            "notes": "SECRET_CASH_NOTE_DO_NOT_LEAK",
            "idempotency_key": "pay-idem-1",
        },
    ).status_code == 409

    # Overpayment with 'balance' category hits authoritative balance check (422)
    overpay = owner.post(
        f"/api/v1/quotations/{qid}/payments",
        headers=h_a,
        json={"amount": "1770.01", "payment_category": "balance", "payment_method": "bank_transfer", "idempotency_key": "pay-over"},
    )
    assert overpay.status_code == 422
    assert "exceeds outstanding balance" in overpay.json()["detail"].lower()

    # Viewer sees ledger without confidential notes; balance statement excludes notes
    v_ledger = viewer.get(f"/api/v1/quotations/{qid}/payments", headers=h_a)
    assert v_ledger.status_code == 200
    assert "SECRET_CASH_NOTE_DO_NOT_LEAK" not in v_ledger.text

    bal_prev = viewer.get(f"/api/v1/quotations/{qid}/documents/balance-summary/preview", headers=h_a)
    assert bal_prev.status_code == 200
    assert "SECRET_CASH_NOTE_DO_NOT_LEAK" not in bal_prev.text
    assert bal_prev.json()["document"]["outstanding_balance"] == "1770.00"
    assert owner.get(f"/api/v1/quotations/{qid}/documents/balance-summary/pdf", headers=h_a).status_code == 200
    assert owner.get(f"/api/v1/quotations/{qid}/documents/balance-summary/docx", headers=h_a).status_code == 200

    # Payment reversal restores balance cleanly and rejects double reversal
    pid = p1.json()["payment_id"]
    rev = owner.post(
        f"/api/v1/quotations/{qid}/payments/{pid}/reverse",
        headers=h_a,
        json={"idempotency_key": "rev-1", "reason": "Cheque bounced"},
    )
    assert rev.status_code == 201
    assert rev.json()["outstanding_balance"] == "2950.00"
    assert owner.post(
        f"/api/v1/quotations/{qid}/payments/{pid}/reverse",
        headers=h_a,
        json={"idempotency_key": "rev-2"},
    ).status_code == 409

    # 7. Accepted quotation revision preserves accepted commitment while R2 starts cleanly at draft
    r2 = estimator.post(
        f"/api/v1/quotations/{qid}/revisions",
        headers=h_a,
        json={"expected_version": 3},
    )
    assert r2.status_code == 201
    assert r2.json()["revision_number"] == 2
    assert r2.json()["status"] == "draft"
    assert owner.get(f"/api/v1/quotations/{qid}", headers=h_a).json()["status"] == "accepted"

    # 8. Duplicate with catalogue rate refresh uses new selling price without leaking purchase price
    db.materials[MAT_A]["selling_price"] = "300.00"
    dup = estimator.post(
        f"/api/v1/quotations/{qid}/duplicate",
        headers=h_a,
        json={"refresh_catalogue_rates": True},
    )
    assert dup.status_code == 201
    assert Decimal(dup.json()["grand_total"]) == Decimal("3540.00")
    assert "purchase_price" not in dup.text

    # 9. Cross-tenant outsider isolation
    assert outsider.get(f"/api/v1/quotations/{qid}", headers=h_a).status_code == 403
    assert outsider.get(f"/api/v1/quotations/{qid}", headers=h_b).status_code == 404

    # 10. Dashboard metrics & date validation
    dash = owner.get("/api/v1/quotations/dashboard-metrics", headers=h_a)
    assert dash.status_code == 200
    assert dash.json()["counts"]["accepted_count"] == 1
    assert owner.get("/api/v1/quotations?date_from=2026-12-20&date_to=2026-12-01", headers=h_a).status_code == 422


def test_concurrent_overpayment_protection() -> None:
    db = FakeLifecycleDB()
    c1 = _client(db, USER_OWNER)
    c2 = _client(db, USER_ADMIN)
    h_a = {"X-Company-ID": str(COMPANY_A)}

    qid = c1.post("/api/v1/quotations", headers=h_a, json=_draft_payload()).json()["id"]
    c1.post(f"/api/v1/quotations/{qid}/finalize", headers=h_a, json={"expected_version": 1})

    def _pay(client: TestClient, idx: int) -> int:
        res = client.post(
            f"/api/v1/quotations/{qid}/payments",
            headers=h_a,
            json={
                "amount": "2000.00",
                "payment_category": "advance",
                "payment_method": "bank_transfer",
                "idempotency_key": f"race-{idx}",
            },
        )
        return res.status_code

    with ThreadPoolExecutor(max_workers=2) as pool:
        statuses = list(pool.map(lambda p: _pay(*p), [(c1, 1), (c2, 2)]))

    assert sorted(statuses) == [201, 422]
    detail = c1.get(f"/api/v1/quotations/{qid}", headers=h_a).json()
    assert Decimal(detail["total_received"]) == Decimal("2000.00")
    assert Decimal(detail["outstanding_balance"]) == Decimal("950.00")
