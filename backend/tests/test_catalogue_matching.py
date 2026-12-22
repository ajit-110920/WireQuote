"""Comprehensive offline tests & synthetic matching evaluation for Milestone 4.3."""

from decimal import Decimal
import json
import math
import time
from typing import Any
from uuid import UUID, uuid4

from fastapi import HTTPException, status
from fastapi.testclient import TestClient
import pytest

from app.api.routes.ai import get_ai_provider
from app.core.config import Settings
from app.core.security import AuthenticatedUser, get_current_user
from app.main import create_app
from app.services.ai.base import AIProvider
from app.services.ai.models import (
    AIEmbeddingRequest,
    AIEmbeddingResponse,
    AIError,
    AIModelCapability,
    AIStructuredResponse,
    AITextRequest,
    AITextResponse,
    AITokenUsage,
)
from app.services.catalogue_matching import (
    classify_query_intent,
    compare_electrical_profiles,
    compute_catalogue_content_sha256,
    evaluate_unit_compatibility,
    extract_electrical_profile,
    normalize_catalogue_text,
)
from app.services.historical.chunking import l2_normalize_vector
from app.services.supabase_rest import get_supabase_rest_client

COMPANY_A = UUID("11111111-1111-1111-1111-111111111111")
COMPANY_B = UUID("22222222-2222-2222-2222-222222222222")
USER_OWNER = UUID("aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa")
USER_EST = UUID("bbbbbbbb-bbbb-bbbb-bbbb-bbbbbbbbbbbb")
USER_VIEWER = UUID("cccccccc-cccc-cccc-cccc-cccccccccccc")
USER_OUTSIDER = UUID("dddddddd-dddd-dddd-dddd-dddddddddddd")
AI_SECRET = "ai-usage-only-signing-secret-32chars-minimum!"


def _make_settings(**overrides: Any) -> Settings:
    defaults: dict[str, Any] = {
        "supabase_url": "https://example.supabase.co",
        "supabase_publishable_key": "sb_publishable_test_key",
        "ai_enabled": True,
        "ai_provider": "gemini",
        "gemini_api_key": "AIzaSyFakeSecretValueNeverLeak1234567890",
        "ai_generation_model": "gemini-4-hydrogen",
        "ai_embedding_model": "gemini-embedding-001",
        "ai_usage_attestation_key_id": "ai-v1",
        "ai_usage_attestation_secret": AI_SECRET,
    }
    defaults.update(overrides)
    return Settings(**defaults)


def _domain_vector(text: str, dims: int = 1536) -> list[float]:
    """Deterministic domain-aware synthetic semantic vector capturing synonyms & electrical categories."""
    low = normalize_catalogue_text(text)
    vec = [0.0] * dims
    buckets = {
        0: ("cable", "armoured", "xlpe", "sqmm", "polycab", "finolex", "copper", "aluminium"),
        1: ("mcb", "breaker", "circuit", "schneider", "havells", "legrand", "32", "63", "overload"),
        2: ("mccb", "molded", "moulded", "100", "250"),
        3: ("installation", "labour", "laying", "erection", "termination", "commissioning", "point", "wiring"),
        4: ("earthing", "grounding", "chemical", "electrode", "earth", "pit", "galvanized_iron"),
        5: ("conduit", "pipe", "pvc", "trunking", "casing"),
        6: ("distribution_board", "spn", "tpn", "enclosure", "box"),
        7: ("light", "led", "batten", "flood", "fixture", "illumination", "luminaires"),
        8: ("panel", "vcb", "ht", "low_tension", "high_tension", "switchgear"),
        9: ("4 c 16 sqmm", "16 sqmm", "4c 16"),
        10: ("4 c 25 sqmm", "25 sqmm", "4c 25"),
        11: ("2.5 sqmm",),
        12: ("1.5 sqmm",),
        13: ("copper", "wire", "building"),
        14: ("aluminium", "feeder"),
        15: ("single", "1_phase", "230"),
        16: ("three", "3_phase", "415"),
    }
    for idx, kws in buckets.items():
        for kw in kws:
            if kw in low:
                vec[idx] += 1.0
    if sum(abs(v) for v in vec) == 0.0:
        vec[17] = 1.0
    return l2_normalize_vector(vec)


class _FakeMatchingAIProvider(AIProvider):
    provider_name = "gemini"

    def __init__(self, *, fail_mode: str | None = None) -> None:
        self.fail_mode = fail_mode
        self.embed_calls = 0

    async def generate_text(self, request: AITextRequest) -> AITextResponse:  # pragma: no cover
        raise NotImplementedError

    async def generate_structured(
        self, request: AITextRequest, response_schema: type[Any]
    ) -> AIStructuredResponse[Any]:  # pragma: no cover
        raise NotImplementedError

    async def generate_embeddings(self, request: AIEmbeddingRequest) -> AIEmbeddingResponse:
        self.embed_calls += 1
        if self.fail_mode == "quota":
            raise AIError(category="quota_exhausted", message="429 Quota exceeded", http_status=429, retryable=False)
        if self.fail_mode == "network":
            raise AIError(category="network", message="Upstream unreachable", http_status=503, retryable=True)
        dims = request.output_dimensionality or 1536
        vecs = [_domain_vector(c, dims=dims) for c in request.contents]
        return AIEmbeddingResponse(
            embeddings=vecs,
            dimensions=dims,
            provider="gemini",
            model="gemini-embedding-001",
            duration_ms=5,
            usage=AITokenUsage(input_tokens=max(1, len(request.contents) * 6), total_tokens=max(1, len(request.contents) * 6)),
        )

    async def verify_models(
        self,
        *,
        generation_model: str,
        embedding_model: str,
    ) -> list[AIModelCapability]:
        return [
            AIModelCapability(model_name=generation_model, available=True, supports_generate_content=True),
            AIModelCapability(model_name=embedding_model, available=True, supports_embeddings=True),
        ]

    async def aclose(self) -> None:
        return None


def _build_synthetic_electrical_catalogue() -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """20+ realistic electrical contractor materials & services (Company A, zero purchase costs exposed)."""
    mat_specs = [
        ("CBL-4C16-CU", "4 Core 16 sq mm XLPE Armoured Cable", "Polycab", "PC-4C16", "4C x 16 sq mm Copper XLPE Armoured 1.1kV", "Cables", "Meter", "Mtr", "450.00", "18.00", "8544", True),
        ("CBL-4C25-AL", "4 Core 25 sq mm XLPE Armoured Cable", "Polycab", "PC-4C25A", "4C x 25 sq mm Aluminium XLPE Armoured 1.1kV", "Cables", "Meter", "Mtr", "390.00", "18.00", "8544", True),
        ("CBL-4C25-CU", "4 Core 25 sq mm Copper Armoured Cable", "Finolex", "FN-4C25C", "4C x 25 sq mm Copper XLPE Armoured 1.1kV", "Cables", "Meter", "Mtr", "680.00", "18.00", "8544", True),
        ("WIR-2.5-CU-PC", "2.5 sq mm FRLS Copper Flexible Wire", "Polycab", "FR-25", "2.5 sq mm Copper FRLS 1100V", "Wires", "Meter", "Mtr", "28.00", "18.00", "8544", True),
        ("WIR-2.5-CU-FN", "2.5 sq mm FRLS Copper Flexible Wire (Finolex)", "Finolex", "FN-25", "2.5 sq mm Copper FRLS 1100V", "Wires", "Meter", "Mtr", "27.50", "18.00", "8544", True),
        ("WIR-4.0-CU", "4 sq mm FRLS Copper Wire", "Polycab", "FR-40", "4 sq mm Copper FRLS 1100V", "Wires", "Meter", "Mtr", "44.00", "18.00", "8544", True),
        ("MCB-32A-SP-SC", "32A SP MCB C-Curve 10kA", "Schneider", "A9N32SP", "32A 1P C-curve 10kA MCB", "Switchgear", "Nos", "Nos", "385.00", "18.00", "8536", True),
        ("MCB-32A-SP-HV", "32A SP MCB C-Curve 10kA (Havells)", "Havells", "HV-32SP", "32A 1P C-curve 10kA MCB", "Switchgear", "Nos", "Nos", "340.00", "18.00", "8536", True),
        ("MCB-63A-TPN", "63A TPN MCB C-Curve 10kA", "Schneider", "A9N63TPN", "63A TPN Three-phase C-curve 10kA MCB", "Switchgear", "Nos", "Nos", "1650.00", "18.00", "8536", True),
        ("MCCB-100A-TP", "100A 3P MCCB 25kA", "Schneider", "NSX100F", "100A Three-phase 3P 25kA MCCB", "Switchgear", "Nos", "Nos", "6450.00", "18.00", "8536", True),
        ("RCCB-40A-DP", "40A DP 30mA RCCB", "Legrand", "LG-40DP", "40A 2P Single-phase 30mA RCCB", "Switchgear", "Nos", "Nos", "2450.00", "18.00", "8536", True),
        ("DB-12W-SPN", "12 Way SPN Distribution Board", "Legrand", "LG-12SPN", "12 Way Single-phase SPN Double Door DB IP43", "Enclosures", "Nos", "Nos", "2100.00", "18.00", "8537", True),
        ("DB-8W-TPN", "8 Way TPN Three-Phase Distribution Board", "Legrand", "LG-8TPN", "8 Way Three-phase TPN Double Door DB IP43", "Enclosures", "Nos", "Nos", "4950.00", "18.00", "8537", True),
        ("CND-25MM-PVC", "25mm Heavy Duty PVC Conduit Pipe", "Precision", "PR-25PVC", "25mm PVC Electrical Conduit", "Conduits", "Meter", "Mtr", "52.00", "18.00", "3917", True),
        ("EAR-CHEM-3M", "Chemical Earthing Electrode 3 Mtr", "Vishal", "VS-CHEM3", "Copper bonded GI Chemical Earthing Pit Kit", "Earthing", "Set", "Set", "4200.00", "18.00", "8535", True),
        ("LED-40W-PNL", "40W 2x2 LED Recessed Panel Light", "Philips", "PH-40PNL", "40W 6500K LED Luminaire", "Lighting", "Nos", "Nos", "1950.00", "18.00", "9405", True),
        # Intentionally archived item — must NEVER match unless archived included
        ("ARC-OLD-WIRE", "1.5 sq mm Vintage Copper Wire Archived", "Polycab", "OLD-15", "1.5 sq mm Copper Archived", "Wires", "Meter", "Mtr", "16.00", "18.00", "8544", False),
    ]
    materials = []
    for i, (code, name, brand, model, specs, cat, uname, usym, price, gst, hsn, active) in enumerate(mat_specs, 1):
        materials.append(
            {
                "id": UUID(f"00000001-0000-4000-8000-{i:012d}"),
                "company_id": COMPANY_A,
                "name": name,
                "material_code": code,
                "brand": brand,
                "model_number": model,
                "specifications": specs,
                "description": f"{name} ({brand})",
                "category_name": cat,
                "unit_id": UUID(f"00000003-0000-4000-8000-{i:012d}"),
                "unit_name": uname,
                "unit_symbol": usym,
                "selling_price": price,
                "gst_rate": gst,
                "hsn_code": hsn,
                "is_active": active,
                "purchase_price": "99999.00",  # Confidentiality trap: should NEVER leak through matching!
            }
        )

    srv_specs = [
        ("SRV-CBL-LAY", "Armoured Cable Laying & Termination Labour", "UG trench/tray cable laying, glanding and crimping", "Cabling Works", "Meter", "Mtr", "125.00", "18.00", "9954", True),
        ("SRV-MCB-FIX", "MCB / Switchgear Installation & Testing Labour", "Fixing, dressing and continuity testing of MCB/DB", "Switchgear Works", "Nos", "Nos", "180.00", "18.00", "9954", True),
        ("SRV-PT-WIR", "Light / Fan Point Wiring Labour", "Concealed PVC conduit point wiring installation", "Point Wiring", "Point", "Point", "450.00", "18.00", "9954", True),
        ("SRV-EAR-PIT", "Chemical Earthing Pit Excavation & Commissioning", "Earth pit installation, chemical backfilling and testing", "Earthing Works", "Job", "Job", "2200.00", "18.00", "9954", True),
    ]
    services = []
    for i, (code, name, desc, cat, uname, usym, price, gst, sac, active) in enumerate(srv_specs, 1):
        services.append(
            {
                "id": UUID(f"00000002-0000-4000-8000-{i:012d}"),
                "company_id": COMPANY_A,
                "name": name,
                "service_code": code,
                "description": desc,
                "category_name": cat,
                "unit_id": UUID(f"00000004-0000-4000-8000-{i:012d}"),
                "unit_name": uname,
                "unit_symbol": usym,
                "selling_price": price,
                "gst_rate": gst,
                "sac_code": sac,
                "is_active": active,
                "cost_price": "88888.00",  # Confidentiality trap: should NEVER leak!
            }
        )
    return materials, services


class _FakeMatchingStore:
    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        self.memberships: dict[tuple[UUID, UUID], str] = {
            (COMPANY_A, USER_OWNER): "owner",
            (COMPANY_A, USER_EST): "estimator",
            (COMPANY_A, USER_VIEWER): "viewer",
        }
        mats_a, srvs_a = _build_synthetic_electrical_catalogue()
        self.materials: list[dict[str, Any]] = mats_a + [
            {
                "id": UUID("00000009-0000-4000-8000-000000000001"),
                "company_id": COMPANY_B,
                "name": "Tenant B Confidential 4C 16 sq mm Cable",
                "material_code": "TB-CBL-16",
                "brand": "Polycab",
                "specifications": "4C 16 sq mm",
                "unit_name": "Meter",
                "unit_symbol": "Mtr",
                "selling_price": "777.00",
                "gst_rate": "18.00",
                "is_active": True,
            }
        ]
        self.services: list[dict[str, Any]] = srvs_a
        self.embeddings: dict[tuple[UUID, str, UUID, str], dict[str, Any]] = {}
        self.historical_chunks: list[dict[str, Any]] = [
            {
                "chunk_id": str(uuid4()),
                "company_id": COMPANY_A,
                "document_id": "99999999-9999-4999-8999-000000000001",
                "document_title": "Approved Metro Sub-Station Quotation",
                "document_date": "2026-04-10",
                "source_reference": "WQ-HIST-APP-01",
                "source_locator": "Page 1, Table 1, Row 2",
                "normalized_content": "[material_item] Recessed Ceiling Illuminaire Fixture 40W LED 2x2 Office Troffer | Qty: 20 Nos | Unit Rate: INR 99999.00 | Amount: INR 1999980.00",
                "review_status": "approved",
                "is_active": True,
            },
            {
                "chunk_id": str(uuid4()),
                "company_id": COMPANY_A,
                "document_id": "99999999-9999-4999-8999-000000000002",
                "document_title": "Unreviewed Draft PDF Never Cite",
                "document_date": "2026-05-01",
                "source_reference": "WQ-UNREV-99",
                "source_locator": "Page 1",
                "normalized_content": "[material_item] SECRET UNREVIEWED 1.5 sq mm Copper Wire | Unit Rate: INR 12.00",
                "review_status": "unreviewed",
                "is_active": True,
            },
            {
                "chunk_id": str(uuid4()),
                "company_id": COMPANY_A,
                "document_id": "99999999-9999-4999-8999-000000000003",
                "document_title": "Rejected PDF Never Cite",
                "document_date": "2026-05-01",
                "source_reference": "WQ-REJ-99",
                "source_locator": "Page 1",
                "normalized_content": "[material_item] REJECTED 40W Panel Light",
                "review_status": "rejected",
                "is_active": True,
            },
        ]
        self.usage_calls = 0

    async def get_membership(self, company_id: UUID, user_id: UUID, access_token: str) -> dict[str, Any] | None:
        role = self.memberships.get((company_id, user_id))
        return {"company_id": str(company_id), "user_id": str(user_id), "role": role} if role else None

    async def list_user_memberships(self, user_id: UUID, access_token: str) -> list[dict[str, Any]]:
        return [
            {"company_id": str(cid), "user_id": str(uid), "role": role}
            for (cid, uid), role in self.memberships.items()
            if uid == user_id
        ]

    async def list_all_materials_for_company(
        self, company_id: UUID, access_token: str, *, include_purchase_price: bool = False, status_filter: str = "all"
    ) -> list[dict[str, Any]]:
        assert include_purchase_price is False, "Catalogue matching must NEVER request purchase_price!"
        out = []
        for m in self.materials:
            if m["company_id"] != company_id:
                continue
            if status_filter == "active" and not m["is_active"]:
                continue
            row = {k: v for k, v in m.items() if k != "purchase_price"}
            out.append(row)
        return out

    async def list_all_services_for_company(
        self, company_id: UUID, access_token: str, *, include_cost_price: bool = False, status_filter: str = "all"
    ) -> list[dict[str, Any]]:
        assert include_cost_price is False, "Catalogue matching must NEVER request service cost_price!"
        out = []
        for s in self.services:
            if s["company_id"] != company_id:
                continue
            if status_filter == "active" and not s["is_active"]:
                continue
            row = {k: v for k, v in s.items() if k != "cost_price"}
            out.append(row)
        return out

    async def list_catalogue_item_embeddings(
        self, *, company_id: UUID, embedding_config_version: str, access_token: str
    ) -> list[dict[str, Any]]:
        return [
            {
                "item_type": row["item_type"],
                "item_id": str(row["item_id"]),
                "content_sha256": row["content_sha256"],
                "embedding_config_version": row["embedding_config_version"],
            }
            for (cid, _it, _iid, ver), row in self.embeddings.items()
            if cid == company_id and ver == embedding_config_version
        ]

    async def upsert_catalogue_item_embeddings_rpc(
        self, *, company_id: UUID, items: list[dict[str, Any]], access_token: str
    ) -> int:
        count = 0
        for it in items:
            it_type = str(it["item_type"])
            it_id = UUID(str(it["item_id"]))
            ver = str(it.get("embedding_config_version") or self.settings.historical_embedding_config_version)
            vec = json.loads(str(it["embedding_text"]))
            self.embeddings[(company_id, it_type, it_id, ver)] = {
                "company_id": company_id,
                "item_type": it_type,
                "item_id": it_id,
                "content_sha256": it["content_sha256"],
                "embedding": vec,
                "embedding_config_version": ver,
            }
            count += 1
        return count

    async def search_catalogue_item_embeddings_rpc(
        self,
        *,
        company_id: UUID,
        query_embeddings: list[dict[str, Any]],
        embedding_config_version: str,
        include_archived: bool,
        limit_per_query: int,
        access_token: str,
    ) -> list[dict[str, Any]]:
        active_ids: set[tuple[str, UUID]] = set()
        for m in self.materials:
            if m["company_id"] == company_id and (include_archived or m["is_active"]):
                active_ids.add(("material", m["id"]))
        for s in self.services:
            if s["company_id"] == company_id and (include_archived or s["is_active"]):
                active_ids.add(("service", s["id"]))

        out: list[dict[str, Any]] = []
        for q in query_embeddings:
            q_idx = int(q["query_index"])
            q_vec = json.loads(str(q["embedding_text"]))
            scored_hits: list[tuple[float, str, UUID]] = []
            for (cid, it_type, it_id, ver), row in self.embeddings.items():
                if cid != company_id or ver != embedding_config_version:
                    continue
                if (it_type, it_id) not in active_ids:
                    continue
                sim = sum(float(a) * float(b) for a, b in zip(q_vec, row["embedding"]))
                scored_hits.append((sim, it_type, it_id))
            scored_hits.sort(key=lambda x: -x[0])
            for sim, it_type, it_id in scored_hits[:limit_per_query]:
                out.append(
                    {
                        "query_index": q_idx,
                        "item_type": it_type,
                        "item_id": str(it_id),
                        "vec_similarity": round(sim, 6),
                    }
                )
        return out

    async def hybrid_search_historical_chunks_rpc(
        self, *, company_id: UUID, review_statuses: list[str] | None, **kwargs: Any
    ) -> list[dict[str, Any]]:
        allowed = set(review_statuses or ["approved"])
        return [
            c
            for c in self.historical_chunks
            if c["company_id"] == company_id and c["is_active"] and c["review_status"] in allowed
        ]

    async def record_ai_usage_begin(self, **kwargs: Any) -> dict[str, Any]:
        self.usage_calls += 1
        return {"id": str(uuid4()), "status": "in_progress"}

    async def record_ai_usage_complete(self, **kwargs: Any) -> dict[str, Any]:
        return {"id": str(uuid4()), "status": kwargs.get("status", "succeeded")}

    def simulate_material_edit(self, material_id: UUID, *, new_name: str | None = None, is_active: bool | None = None) -> None:
        """Simulate DB trigger invalidation from migration 0022 when material is edited/archived."""
        for m in self.materials:
            if m["id"] == material_id:
                if new_name is not None:
                    m["name"] = new_name
                if is_active is not None:
                    m["is_active"] = is_active
                for k in [k for k in self.embeddings if k[1] == "material" and k[2] == material_id]:
                    del self.embeddings[k]


def _make_app_client(
    store: _FakeMatchingStore,
    *,
    user_id: UUID = USER_OWNER,
    provider: AIProvider | None = None,
    settings: Settings | None = None,
) -> TestClient:
    cfg = settings or store.settings
    app = create_app(settings=cfg)
    app.dependency_overrides[get_supabase_rest_client] = lambda: store
    app.dependency_overrides[get_current_user] = lambda: AuthenticatedUser(
        user_id=user_id, email="user@wirequote.test", role="authenticated", access_token="fake-jwt-token"
    )
    if provider is not None:
        app.dependency_overrides[get_ai_provider] = lambda: provider
    return TestClient(app)


# =============================================================================
# 1. Electrical Domain Specification & Conflict Unit Tests
# =============================================================================


def test_electrical_spec_parsing_equivalents_and_distinctions() -> None:
    p1 = extract_electrical_profile("2.5sqmm Polycab Copper Wire")
    p2 = extract_electrical_profile("2.5 sq mm Cu Flexible Wire")
    p3 = extract_electrical_profile("2.5 mm² Copper Cable")
    assert p1.cross_section_sqmm == Decimal("2.5")
    assert p2.cross_section_sqmm == Decimal("2.5")
    assert p3.cross_section_sqmm == Decimal("2.5")
    assert p1.conductor_material == p2.conductor_material == p3.conductor_material == "copper"

    p_15 = extract_electrical_profile("1.5 sq mm Copper Wire")
    cmp_sqmm = compare_electrical_profiles(p_15, p1)
    assert cmp_sqmm.has_hard_conflict is True
    assert any("Cross-section mismatch" in c for c in cmp_sqmm.conflicting_specs)

    p_4c16 = extract_electrical_profile("4C 16 sq mm XLPE Armoured Copper Cable")
    p_4c25 = extract_electrical_profile("4 Core 25 mm² XLPE Armoured Aluminium Cable")
    cmp_cable = compare_electrical_profiles(p_4c16, p_4c25)
    assert cmp_cable.has_hard_conflict is True
    assert len(cmp_cable.conflicting_specs) >= 2  # cross-section + conductor

    p_32a_mcb = extract_electrical_profile("32A SP MCB")
    p_63a_mcb = extract_electrical_profile("63A TPN MCB")
    p_100a_mccb = extract_electrical_profile("100A 3P MCCB")
    assert compare_electrical_profiles(p_32a_mcb, p_63a_mcb).has_hard_conflict is True
    assert compare_electrical_profiles(p_32a_mcb, p_100a_mccb).has_hard_conflict is True
    assert any("Device/item type mismatch" in c for c in compare_electrical_profiles(p_32a_mcb, p_100a_mccb).conflicting_specs)

    p_1ph = extract_electrical_profile("Single-phase DB")
    p_3ph = extract_electrical_profile("Three-phase DB")
    assert compare_electrical_profiles(p_1ph, p_3ph).has_hard_conflict is True


def test_unit_compatibility_and_classification() -> None:
    _, c_exact, _ = evaluate_unit_compatibility("meters", "Supply cable", "Mtr", "Meter")
    assert c_exact == "exact"
    _, c_compat, w_compat = evaluate_unit_compatibility("Rmt", "Cable", "Mtr", "Meter")
    assert c_compat == "compatible" and w_compat is not None
    _, c_mis, w_mis = evaluate_unit_compatibility("Nos", "Cable", "Mtr", "Meter")
    assert c_mis == "mismatch" and w_mis is not None

    assert classify_query_intent("Supply and installation of 4C 16 sq mm armoured cable") == "combined"
    assert classify_query_intent("Light point wiring labour charges") == "service"
    assert classify_query_intent("32A SP MCB C-curve") == "material"


# =============================================================================
# 2. Deterministic-First, RBAC, Confidentiality, History & Archive Tests
# =============================================================================


def test_exact_code_resolves_deterministically_with_zero_ai_calls() -> None:
    settings = _make_settings()
    store = _FakeMatchingStore(settings)
    provider = _FakeMatchingAIProvider()
    with _make_app_client(store, provider=provider) as client:
        resp = client.post(
            "/api/v1/catalogue/match",
            headers={"X-Company-ID": str(COMPANY_A)},
            json={"items": [{"raw_text": "CBL-4C16-CU"}], "use_semantic": True},
        )
    assert resp.status_code == 200
    body = resp.json()
    assert body["ai_requests_made"] == 0
    assert provider.embed_calls == 0
    assert body["semantic_search_used"] is False
    assert body["deterministic_resolved_count"] == 1
    res = body["results"][0]
    assert res["match_status"] == "matched"
    assert res["confidence_level"] == "high"
    assert res["requires_confirmation"] is False
    assert res["primary_candidate"]["code"] == "CBL-4C16-CU"
    assert Decimal(res["primary_candidate"]["selling_price"]) == Decimal("450.00")

    # Alphanumeric SKU codes whose prefixes look like model tokens (e.g. M43-CBL-4C16)
    # must also resolve with 0 AI calls even when the item carries a different manufacturer model_number
    store.materials[0]["material_code"] = "M43-CBL-4C16"
    with _make_app_client(store, provider=provider) as client:
        sku_resp = client.post(
            "/api/v1/catalogue/match",
            headers={"X-Company-ID": str(COMPANY_A)},
            json={"items": [{"raw_text": "M43-CBL-4C16"}], "use_semantic": True},
        )
    assert sku_resp.status_code == 200
    assert sku_resp.json()["ai_requests_made"] == 0
    assert sku_resp.json()["results"][0]["match_status"] == "matched"
    assert sku_resp.json()["results"][0]["primary_candidate"]["code"] == "M43-CBL-4C16"
    raw_dump = json.dumps(body)
    assert "purchase_price" not in raw_dump and "cost_price" not in raw_dump
    assert "99999" not in raw_dump and "88888" not in raw_dump


def test_cost_confidentiality_and_cross_tenant_isolation() -> None:
    settings = _make_settings()
    store = _FakeMatchingStore(settings)
    provider = _FakeMatchingAIProvider()
    with _make_app_client(store, user_id=USER_EST, provider=provider) as est_client:
        ok = est_client.post(
            "/api/v1/catalogue/match",
            headers={"X-Company-ID": str(COMPANY_A)},
            json={"items": [{"raw_text": "Armoured Cable Laying Labour"}]},
        )
        assert ok.status_code == 200
        text_dump = ok.text
        assert "88888" not in text_dump and "cost_price" not in text_dump and "purchase_price" not in text_dump

        # Cross-tenant header rejected
        cross = est_client.post(
            "/api/v1/catalogue/match",
            headers={"X-Company-ID": str(COMPANY_B)},
            json={"items": [{"raw_text": "TB-CBL-16"}]},
        )
        assert cross.status_code == 403

    # Viewer cannot mutate/reindex catalogue embeddings, and outsider blocked everywhere
    with _make_app_client(store, user_id=USER_VIEWER, provider=provider) as viewer_client:
        assert (
            viewer_client.post("/api/v1/catalogue/match/reindex", headers={"X-Company-ID": str(COMPANY_A)}).status_code
            == 403
        )
        # Viewer still runs read-only deterministic match cleanly
        v_match = viewer_client.post(
            "/api/v1/catalogue/match",
            headers={"X-Company-ID": str(COMPANY_A)},
            json={"items": [{"raw_text": "MCB-63A-TPN"}]},
        )
        assert v_match.status_code == 200 and v_match.json()["results"][0]["primary_candidate"]["code"] == "MCB-63A-TPN"

    with _make_app_client(store, user_id=USER_OUTSIDER, provider=provider) as out_client:
        assert (
            out_client.get("/api/v1/catalogue/match/status", headers={"X-Company-ID": str(COMPANY_A)}).status_code
            == 403
        )


def test_historical_integration_only_approved_and_never_overrides_selling_price() -> None:
    settings = _make_settings()
    store = _FakeMatchingStore(settings)
    provider = _FakeMatchingAIProvider()
    with _make_app_client(store, provider=provider) as client:
        resp = client.post(
            "/api/v1/catalogue/match",
            headers={"X-Company-ID": str(COMPANY_A)},
            json={
                "items": [{"raw_text": "Recessed ceiling luminaire 40W office fixture"}],
                "use_semantic": True,
                "include_historical_context": True,
            },
        )
    assert resp.status_code == 200
    body = resp.json()
    res = body["results"][0]
    assert body["historical_context_used"] is True
    # Only APPROVED history cited; UNREVIEWED and REJECTED strictly excluded; monetary rate stripped!
    assert len(res["historical_evidence"]) == 1
    ev = res["historical_evidence"][0]
    assert ev["review_status"] == "approved"
    assert "99999" not in ev["excerpt"]
    assert "SECRET UNREVIEWED" not in resp.text
    assert "REJECTED" not in resp.text
    assert res["primary_candidate"]["code"] == "LED-40W-PNL"
    # Current catalogue selling price (1950.00) must remain authoritative!
    assert Decimal(res["primary_candidate"]["selling_price"]) == Decimal("1950.00")


def test_catalogue_archive_and_edit_invalidate_stale_matches() -> None:
    settings = _make_settings()
    store = _FakeMatchingStore(settings)
    provider = _FakeMatchingAIProvider()
    with _make_app_client(store, provider=provider) as client:
        # Archived item (1.5 sq mm Vintage) excluded cleanly by default
        arc = client.post(
            "/api/v1/catalogue/match",
            headers={"X-Company-ID": str(COMPANY_A)},
            json={"items": [{"raw_text": "ARC-OLD-WIRE"}]},
        )
        assert arc.status_code == 200
        assert arc.json()["results"][0]["match_status"] == "unmatched"
        assert arc.json()["catalogue_items_indexed"] == 20

        # Subsequent incremental reindex finds 0 stale items; force_all=True re-embeds all 20
        reidx = client.post("/api/v1/catalogue/match/reindex", headers={"X-Company-ID": str(COMPANY_A)})
        assert reidx.status_code == 200 and reidx.json()["indexed_count"] == 0
        assert reidx.json()["scanned_items"] == 20
        forced = client.post(
            "/api/v1/catalogue/match/reindex",
            headers={"X-Company-ID": str(COMPANY_A)},
            json={"force_all": True},
        )
        assert forced.status_code == 200 and forced.json()["indexed_count"] == 20

        target_id = UUID("00000001-0000-4000-8000-000000000014")  # 25mm PVC Conduit
        store.simulate_material_edit(target_id, is_active=False)
        status_after = client.get("/api/v1/catalogue/match/status", headers={"X-Company-ID": str(COMPANY_A)}).json()
        assert status_after["total_active_catalogue_items"] == 19
        assert status_after["indexed_embeddings_count"] == 19  # Wait: one deleted, 19 remaining indexed!

        match_after_arch = client.post(
            "/api/v1/catalogue/match",
            headers={"X-Company-ID": str(COMPANY_A)},
            json={"items": [{"raw_text": "CND-25MM-PVC"}]},
        )
        assert match_after_arch.json()["results"][0]["match_status"] == "unmatched"

        # Restore & verify stale_or_unindexed recovers cleanly
        store.simulate_material_edit(target_id, is_active=True)
        status_restored = client.get("/api/v1/catalogue/match/status", headers={"X-Company-ID": str(COMPANY_A)}).json()
        assert status_restored["stale_or_unindexed_count"] == 1


def test_ai_fallback_on_quota_exhaustion_or_disabled() -> None:
    settings_off = _make_settings(ai_enabled=False, gemini_api_key=None)
    store_off = _FakeMatchingStore(settings_off)
    with _make_app_client(store_off, provider=None, settings=settings_off) as client:
        r = client.post(
            "/api/v1/catalogue/match",
            headers={"X-Company-ID": str(COMPANY_A)},
            json={"items": [{"raw_text": "4C 16 sqmm Armord Copper Cabl"}, {"raw_text": "Earth pit installation"}]},
        )
    assert r.status_code == 200
    assert r.json()["semantic_search_used"] is False
    assert r.json()["ai_requests_made"] == 0
    assert r.json()["results"][0]["primary_candidate"]["code"] == "CBL-4C16-CU"
    assert r.json()["results"][1]["primary_candidate"]["code"] == "SRV-EAR-PIT"

    # Quota exhaustion mid-flight must cleanly degrade without HTTP 500
    settings_on = _make_settings()
    store_on = _FakeMatchingStore(settings_on)
    with _make_app_client(store_on, provider=_FakeMatchingAIProvider(fail_mode="quota"), settings=settings_on) as client:
        r2 = client.post(
            "/api/v1/catalogue/match",
            headers={"X-Company-ID": str(COMPANY_A)},
            json={"items": [{"raw_text": "Underground grounding chemical electrode system"}]},
        )
    assert r2.status_code == 200
    assert r2.json()["semantic_search_used"] is False
    assert "429" in (r2.json()["semantic_notice"] or "") or "deterministic" in (r2.json()["semantic_notice"] or "").lower()


# =============================================================================
# 3. Realistic Synthetic Electrical Catalogue Quality Evaluation Benchmark
# =============================================================================


def test_synthetic_electrical_catalogue_matching_benchmark() -> None:
    """Measure Top-1, Recall@3, Recall@5, wrong high-confidence %, unmatched accuracy, latency & AI usage."""
    benchmark_cases = [
        # (query_text, expected_primary_code_or_None, expected_status_group, notes)
        ("CBL-4C16-CU", "CBL-4C16-CU", "matched", "exact code"),
        ("4 Core 16 sq mm XLPE Armoured Cable Polycab", "CBL-4C16-CU", "matched", "exact/normalized name"),
        ("4C 16 mm² Cu Armd XLPE Cabl", "CBL-4C16-CU", "matched", "unicode mm² + abbreviations + typo"),
        ("Schineder 32A SP MCB C-curve 10kA", "MCB-32A-SP-SC", "matched", "brand typo + rating"),
        ("2.5sqmm FRLS Coppr Flexible Wire Polycab", "WIR-2.5-CU-PC", "matched", "2.5sqmm compacted + typo"),
        ("40A DP RCCB Legrand", "RCCB-40A-DP", "matched", "abbreviated DP RCCB"),
        ("8 Way Three-phase TPN DB Legrand", "DB-8W-TPN", "matched", "three-phase DB"),
        ("Armoured cable trench laying and termination labour", "SRV-CBL-LAY", "matched", "service classification"),
        # Ambiguous cases (multiple brands share exact ratings -> must require confirmation)
        ("32A SP MCB", "MCB-32A-SP-SC", "ambiguous_either_brand", "Schneider vs Havells 32A SP MCB"),
        ("2.5 sq mm FRLS Copper Wire", "WIR-2.5-CU-PC", "ambiguous_either_brand", "Polycab vs Finolex 2.5 sq mm"),
        # Combined material + labour requirement
        ("Supply and installation of 4C 16 sq mm XLPE armoured cable", "CBL-4C16-CU", "combined", "must return material + companion service"),
        # Semantic / synonym description
        ("Recessed 40W ceiling office troffer fixture luminaire", "LED-40W-PNL", "matched_or_ambiguous", "semantic/historical lighting wording"),
        # Incompatible / missing items (must NOT yield incorrect high-confidence match!)
        ("1.5 sq mm FRLS Copper Wire Polycab", None, "unmatched", "1.5 sq mm incompatible with 2.5/4.0 sq mm"),
        ("4C 16 sq mm Aluminium Armoured Cable", None, "unmatched", "Aluminium vs Copper 4C 16 sq mm"),
        ("16A SP MCB C-curve", None, "unmatched", "16A vs 32A/63A MCB"),
        ("100A 3P ACB Drawout Breaker", None, "unmatched", "ACB incompatible with 100A 3P MCCB"),
        ("Three-phase 12 Way SPN Distribution Board", None, "unmatched", "Three-phase incompatible with 12W SPN single-phase DB"),
        ("500 kVA Oil Cooled Step Down Transformer", None, "unmatched", "completely absent item"),
    ]

    for mode_name, ai_enabled in (("offline_deterministic", False), ("hybrid_ai_semantic", True)):
        settings = _make_settings(ai_enabled=ai_enabled, gemini_api_key="AIzaFakeKey1234567890" if ai_enabled else None)
        store = _FakeMatchingStore(settings)
        provider = _FakeMatchingAIProvider() if ai_enabled else None

        with _make_app_client(store, provider=provider, settings=settings) as client:
            if ai_enabled:
                # Warm catalogue index cleanly prior to query benchmark (measuring incremental query latency & AI calls)
                assert client.post("/api/v1/catalogue/match/reindex", headers={"X-Company-ID": str(COMPANY_A)}).status_code == 200
                store_calls_before = store.usage_calls
                embed_calls_before = provider.embed_calls  # type: ignore[union-attr]
            else:
                store_calls_before = 0
                embed_calls_before = 0

            payload = {"items": [{"query_index": idx, "raw_text": q} for idx, (q, _, _, _) in enumerate(benchmark_cases)], "use_semantic": ai_enabled}
            resp = client.post("/api/v1/catalogue/match", headers={"X-Company-ID": str(COMPANY_A)}, json=payload)
            assert resp.status_code == 200
            data = resp.json()

        results = data["results"]
        assert len(results) == len(benchmark_cases)

        matchable_total = 0
        top1_hits = 0
        recall3_hits = 0
        recall5_hits = 0
        wrong_high_conf = 0
        unmatched_total = 0
        unmatched_detected = 0

        for res, (_q, expected_code, group, _notes) in zip(results, benchmark_cases):
            all_codes = ([res["primary_candidate"]["code"]] if res["primary_candidate"] else []) + [
                a["code"] for a in res["alternatives"]
            ]
            if group == "unmatched":
                unmatched_total += 1
                if res["match_status"] == "unmatched":
                    unmatched_detected += 1
                if res["confidence_level"] == "high":
                    wrong_high_conf += 1
            elif group == "ambiguous_either_brand":
                matchable_total += 1
                assert res["match_status"] == "ambiguous" and res["requires_confirmation"] is True
                valid_set = {"MCB-32A-SP-SC", "MCB-32A-SP-HV"} if "MCB" in expected_code else {"WIR-2.5-CU-PC", "WIR-2.5-CU-FN"}
                if res["primary_candidate"] and res["primary_candidate"]["code"] in valid_set:
                    top1_hits += 1
                if any(c in valid_set for c in all_codes[:3]):
                    recall3_hits += 1
                if any(c in valid_set for c in all_codes[:5]):
                    recall5_hits += 1
            elif group == "combined":
                matchable_total += 1
                assert res["detected_intent"] == "combined"
                assert res["combined_notice"] is not None
                assert any(
                    c["item_type"] == "service"
                    for c in ([res["primary_candidate"]] if res["primary_candidate"] else []) + res["alternatives"]
                )
                if res["primary_candidate"] and res["primary_candidate"]["code"] == expected_code:
                    top1_hits += 1
                if expected_code in all_codes[:3]:
                    recall3_hits += 1
                if expected_code in all_codes[:5]:
                    recall5_hits += 1
            else:
                matchable_total += 1
                if res["primary_candidate"] and res["primary_candidate"]["code"] == expected_code:
                    top1_hits += 1
                elif res["confidence_level"] == "high":
                    wrong_high_conf += 1
                if expected_code in all_codes[:3]:
                    recall3_hits += 1
                if expected_code in all_codes[:5]:
                    recall5_hits += 1

        top1_acc = top1_hits / matchable_total
        recall3 = recall3_hits / matchable_total
        recall5 = recall5_hits / matchable_total
        unmatched_acc = unmatched_detected / unmatched_total
        ai_calls_used = data["ai_requests_made"]

        print(
            f"[MATCH_EVAL mode={mode_name}] total={len(benchmark_cases)} "
            f"top1_acc={top1_acc:.3f} recall@3={recall3:.3f} recall@5={recall5:.3f} "
            f"wrong_high_conf={wrong_high_conf} unmatched_acc={unmatched_acc:.3f} "
            f"det_resolved={data['deterministic_resolved_count']} ai_requests={ai_calls_used} "
            f"latency_ms={data['latency_ms']:.2f}"
        )

        assert wrong_high_conf == 0
        assert unmatched_acc == 1.0
        assert recall3 == 1.0
        assert recall5 == 1.0
        if ai_enabled:
            assert top1_acc >= 0.90
            # Exact-resolved queries bypassed Gemini; remaining queries ran in 1 batched embed call!
            assert ai_calls_used == 1
        else:
            assert ai_calls_used == 0
            assert top1_acc >= 0.80
