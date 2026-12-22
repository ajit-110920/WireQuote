"""Deterministic-first, domain-aware, hybrid AI catalogue matching service (Milestone 4.3)."""

import asyncio
from dataclasses import dataclass
from decimal import Decimal
import difflib
import hashlib
import logging
import math
import re
import time
from typing import Any
from uuid import UUID

from fastapi import HTTPException

from app.core.config import Settings
from app.core.tenant import TenantContext
from app.schemas.catalogue_match import (
    CatalogueMatchBatchResponse,
    CatalogueMatchCandidate,
    CatalogueMatchItemResult,
    CatalogueMatchQueryItem,
    CatalogueMatchStatusResponse,
    CatalogueReindexResponse,
    HistoricalSupportNote,
)
from app.services.ai.base import AIProvider
from app.services.ai.executor import ReliableAIExecutor
from app.services.ai.models import AIEmbeddingRequest, AIError
from app.services.catalogue_matching.specs import (
    ElectricalSpecProfile,
    classify_query_intent,
    compare_electrical_profiles,
    evaluate_unit_compatibility,
    extract_electrical_profile,
    normalize_catalogue_text,
    tokenize_for_matching,
)
from app.services.historical.chunking import (
    format_pgvector_literal,
    l2_normalize_vector,
)
from app.services.historical.extractor import extract_electrical_spec_tokens
from app.services.supabase_rest import SupabaseRestClient

logger = logging.getLogger(__name__)

# Stripping monetary snippets keeps Milestone 4.3 strictly focused on item/spec matching (rate estimation stays in 4.5)
_RATE_SEGMENT_RE = re.compile(r"\|\s*(?:Unit Rate|Amount)\s*:[^|]+", re.I)
_INLINE_CURRENCY_RE = re.compile(r"(?:rs\.?|inr|₹)\s*[0-9,]+(?:\.\d{1,2})?", re.I)


@dataclass(slots=True)
class CatalogueRecord:
    item_id: UUID
    item_type: str  # 'material' | 'service'
    company_id: UUID
    code: str | None
    name: str
    brand: str | None
    model_number: str | None
    specifications: str | None
    description: str | None
    category_name: str | None
    unit_id: UUID | None
    unit_name: str | None
    unit_symbol: str | None
    hsn_sac_code: str | None
    selling_price: Decimal
    gst_rate: Decimal
    is_active: bool
    normalized_name: str
    name_tokens: tuple[str, ...]
    all_tokens: tuple[str, ...]
    spec_profile: ElectricalSpecProfile
    content_sha256: str


def build_catalogue_embedding_text(record: CatalogueRecord) -> str:
    """Build deterministic non-cost embedding text for a company material or service."""
    parts = [f"[{record.item_type}] {record.name}"]
    if record.code:
        parts.append(f"Code: {record.code}")
    if record.brand:
        parts.append(f"Brand: {record.brand}")
    if record.model_number:
        parts.append(f"Model: {record.model_number}")
    if record.specifications:
        parts.append(f"Specs: {record.specifications}")
    if record.description and record.description != record.specifications:
        parts.append(f"Description: {record.description}")
    if record.category_name:
        parts.append(f"Category: {record.category_name}")
    unit_label = record.unit_symbol or record.unit_name
    if unit_label:
        parts.append(f"Unit: {unit_label}")
    if record.hsn_sac_code:
        parts.append(f"Tax Code: {record.hsn_sac_code}")
    return " | ".join(parts)[:4000]


def compute_catalogue_content_sha256(record_fields: dict[str, Any], item_type: str) -> str:
    """Compute canonical SHA-256 of non-cost catalogue fields to detect stale cached embeddings."""
    cat_rel = record_fields.get("material_categories") if item_type == "material" else record_fields.get("service_categories")
    unit_rel = record_fields.get("material_units")
    cat_name = cat_rel.get("name") if isinstance(cat_rel, dict) else record_fields.get("category_name")
    unit_name = unit_rel.get("name") if isinstance(unit_rel, dict) else record_fields.get("unit_name")
    unit_symbol = unit_rel.get("symbol") if isinstance(unit_rel, dict) else record_fields.get("unit_symbol")

    code = record_fields.get("material_code") if item_type == "material" else record_fields.get("service_code")
    hsn_sac = record_fields.get("hsn_code") if item_type == "material" else record_fields.get("sac_code")

    canonical = "|".join(
        [
            item_type,
            "1" if bool(record_fields.get("is_active", True)) else "0",
            str(record_fields.get("name") or "").strip(),
            str(code or "").strip(),
            str(record_fields.get("brand") or "").strip(),
            str(record_fields.get("model_number") or "").strip(),
            str(record_fields.get("specifications") or "").strip(),
            str(record_fields.get("description") or "").strip(),
            str(cat_name or "").strip(),
            str(unit_name or "").strip(),
            str(unit_symbol or "").strip(),
            str(hsn_sac or "").strip(),
        ]
    )
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def _build_catalogue_records(
    material_rows: list[dict[str, Any]],
    service_rows: list[dict[str, Any]],
    company_id: UUID,
) -> tuple[list[CatalogueRecord], set[str]]:
    known_brands: set[str] = set()
    for m in material_rows:
        b = str(m.get("brand") or "").strip()
        if b:
            known_brands.add(b.lower())

    records: list[CatalogueRecord] = []
    for row in material_rows:
        cat_rel = row.get("material_categories")
        unit_rel = row.get("material_units")
        cat_name = cat_rel.get("name") if isinstance(cat_rel, dict) else row.get("category_name")
        unit_name = unit_rel.get("name") if isinstance(unit_rel, dict) else row.get("unit_name")
        unit_symbol = unit_rel.get("symbol") if isinstance(unit_rel, dict) else row.get("unit_symbol")

        name = str(row.get("name") or "").strip()
        code = (str(row.get("material_code")).strip() if row.get("material_code") else None) or None
        brand = (str(row.get("brand")).strip() if row.get("brand") else None) or None
        model_number = (str(row.get("model_number")).strip() if row.get("model_number") else None) or None
        specs = (str(row.get("specifications")).strip() if row.get("specifications") else None) or None
        desc = (str(row.get("description")).strip() if row.get("description") else None) or None

        combined_text = " ".join(p for p in (name, brand, model_number, specs, desc, cat_name) if p)
        profile = extract_electrical_profile(
            combined_text,
            explicit_brand=brand,
            explicit_model=model_number,
            known_brands=known_brands,
        )
        norm_name = normalize_catalogue_text(name)
        name_toks = tuple(dict.fromkeys(tokenize_for_matching(name)))
        all_toks = tuple(dict.fromkeys(tokenize_for_matching(combined_text)))

        records.append(
            CatalogueRecord(
                item_id=UUID(str(row["id"])),
                item_type="material",
                company_id=company_id,
                code=code,
                name=name,
                brand=brand,
                model_number=model_number,
                specifications=specs,
                description=desc,
                category_name=str(cat_name).strip() if cat_name else None,
                unit_id=UUID(str(row["unit_id"])) if row.get("unit_id") else None,
                unit_name=str(unit_name).strip() if unit_name else None,
                unit_symbol=str(unit_symbol).strip() if unit_symbol else None,
                hsn_sac_code=str(row["hsn_code"]).strip() if row.get("hsn_code") else None,
                selling_price=Decimal(str(row.get("selling_price", "0.00"))).quantize(Decimal("0.01")),
                gst_rate=Decimal(str(row.get("gst_rate", "18.00"))).quantize(Decimal("0.01")),
                is_active=bool(row.get("is_active", True)),
                normalized_name=norm_name,
                name_tokens=name_toks,
                all_tokens=all_toks,
                spec_profile=profile,
                content_sha256=compute_catalogue_content_sha256(row, "material"),
            )
        )

    for row in service_rows:
        cat_rel = row.get("service_categories")
        unit_rel = row.get("material_units")
        cat_name = cat_rel.get("name") if isinstance(cat_rel, dict) else row.get("category_name")
        unit_name = unit_rel.get("name") if isinstance(unit_rel, dict) else row.get("unit_name")
        unit_symbol = unit_rel.get("symbol") if isinstance(unit_rel, dict) else row.get("unit_symbol")

        name = str(row.get("name") or "").strip()
        code = (str(row.get("service_code")).strip() if row.get("service_code") else None) or None
        desc = (str(row.get("description")).strip() if row.get("description") else None) or None

        combined_text = " ".join(p for p in (name, desc, cat_name) if p)
        profile = extract_electrical_profile(combined_text, known_brands=known_brands)
        norm_name = normalize_catalogue_text(name)
        name_toks = tuple(dict.fromkeys(tokenize_for_matching(name)))
        all_toks = tuple(dict.fromkeys(tokenize_for_matching(combined_text)))

        records.append(
            CatalogueRecord(
                item_id=UUID(str(row["id"])),
                item_type="service",
                company_id=company_id,
                code=code,
                name=name,
                brand=None,
                model_number=None,
                specifications=None,
                description=desc,
                category_name=str(cat_name).strip() if cat_name else None,
                unit_id=UUID(str(row["unit_id"])) if row.get("unit_id") else None,
                unit_name=str(unit_name).strip() if unit_name else None,
                unit_symbol=str(unit_symbol).strip() if unit_symbol else None,
                hsn_sac_code=str(row["sac_code"]).strip() if row.get("sac_code") else None,
                selling_price=Decimal(str(row.get("selling_price", "0.00"))).quantize(Decimal("0.01")),
                gst_rate=Decimal(str(row.get("gst_rate", "18.00"))).quantize(Decimal("0.01")),
                is_active=bool(row.get("is_active", True)),
                normalized_name=norm_name,
                name_tokens=name_toks,
                all_tokens=all_toks,
                spec_profile=profile,
                content_sha256=compute_catalogue_content_sha256(row, "service"),
            )
        )

    return records, known_brands


def _clean_code_for_compare(code: str | None) -> str:
    if not code:
        return ""
    return re.sub(r"[\s\-_/]+", "", code.strip().lower())


def _fuzzy_token_overlap(query_tokens: list[str], item_tokens: tuple[str, ...]) -> tuple[float, int]:
    """Compute fuzzy token coverage tolerating minor spelling mistakes (ratio >= 0.78)."""
    if not query_tokens or not item_tokens:
        return 0.0, 0
    total = 0.0
    strong_hits = 0
    item_set = set(item_tokens)
    for qt in query_tokens:
        if qt in item_set:
            total += 1.0
            strong_hits += 1
            continue
        if len(qt) < 3 or qt.isdigit():
            continue
        best_r = 0.0
        for it in item_tokens:
            if len(it) < 3:
                continue
            r = difflib.SequenceMatcher(None, qt, it).ratio()
            if r > best_r:
                best_r = r
        if best_r >= 0.78:
            total += best_r
            if best_r >= 0.85:
                strong_hits += 1
    return total / max(1, len(query_tokens)), strong_hits


def _build_historical_excerpt(raw_content: str) -> str:
    cleaned = _RATE_SEGMENT_RE.sub("", raw_content or "")
    cleaned = _INLINE_CURRENCY_RE.sub("[RATE_OMITTED]", cleaned).strip()
    cleaned = re.sub(r"\s+", " ", cleaned)
    return cleaned[:240]


@dataclass(slots=True)
class _ScoredCandidate:
    record: CatalogueRecord
    score: float
    signals: list[str]
    matched_specs: list[str]
    conflicting_specs: list[str]
    has_hard_conflict: bool
    has_technical_conflict: bool
    unit_compat: str
    unit_warning: str | None
    historical_hints: list[str]
    explanation: str


def _score_candidate(
    *,
    query_item: CatalogueMatchQueryItem,
    norm_query: str,
    query_tokens: list[str],
    query_profile: ElectricalSpecProfile,
    detected_intent: str,
    record: CatalogueRecord,
    semantic_similarity: float | None,
    historical_chunks: list[dict[str, Any]],
) -> _ScoredCandidate:
    signals: list[str] = []
    score = 0.0

    # 1. Exact code match or exact model match
    q_trimmed = query_item.raw_text.strip().lower()
    q_code_clean = _clean_code_for_compare(query_item.raw_text)
    rec_code_clean = _clean_code_for_compare(record.code)
    exact_code_only = False
    exact_code_hit = False
    if record.code and (q_trimmed == record.code.strip().lower() or (q_code_clean and q_code_clean == rec_code_clean)):
        exact_code_only = True
        exact_code_hit = True
        score += 0.96
        signals.append("exact_code")
    elif record.code and re.search(rf"\b{re.escape(record.code.strip().lower())}\b", q_trimmed):
        exact_code_hit = True
        score += 0.55
        signals.append("code_in_query")

    # 2. Exact / near-exact normalized name match
    exact_name_hit = False
    if norm_query and norm_query == record.normalized_name:
        exact_name_hit = True
        score = max(score, 0.92)
        signals.append("exact_normalized_name")

    # 3. Lexical + fuzzy token overlap (tolerates spelling mistakes & synonyms)
    cov_all, strong_hits = _fuzzy_token_overlap(query_tokens, record.all_tokens)
    cov_name, _ = _fuzzy_token_overlap(query_tokens, record.name_tokens)
    item_len_norm = len(set(query_tokens) & set(record.all_tokens)) / max(1, len(record.all_tokens))
    seq_ratio = difflib.SequenceMatcher(None, norm_query, record.normalized_name).ratio() if (norm_query and record.normalized_name) else 0.0

    lexical_score = (0.48 * cov_all) + (0.20 * cov_name) + (0.14 * item_len_norm) + (0.14 * seq_ratio)
    if exact_code_hit or exact_name_hit:
        score = max(score, lexical_score)
    else:
        score += lexical_score

    if cov_all >= 0.75:
        signals.append("strong_keyword_match")
    elif cov_all >= 0.35 or seq_ratio >= 0.62:
        signals.append("fuzzy_match")

    # 4. Electrical domain specs + conflict checks
    effective_query_profile = query_profile
    if exact_code_hit and record.code and query_profile.model_tokens:
        code_upper = record.code.strip().upper()
        sku_tokens = {re.sub(r"[^A-Z0-9]", "", part) for part in re.split(r"[\s\-_/]+", code_upper) if part}
        sku_tokens.add(re.sub(r"[^A-Z0-9]", "", code_upper))
        filtered_models = frozenset(
            mt for mt in query_profile.model_tokens if mt not in sku_tokens and not rec_code_clean.upper().startswith(mt)
        )
        if filtered_models != query_profile.model_tokens:
            effective_query_profile = ElectricalSpecProfile(
                core_count=query_profile.core_count,
                cross_section_sqmm=query_profile.cross_section_sqmm,
                current_rating_a=query_profile.current_rating_a,
                breaking_capacity_ka=query_profile.breaking_capacity_ka,
                voltage_v=query_profile.voltage_v,
                poles=query_profile.poles,
                device_family=query_profile.device_family,
                conductor_material=query_profile.conductor_material,
                insulation_armour=query_profile.insulation_armour,
                phase=query_profile.phase,
                curve=query_profile.curve,
                brand=query_profile.brand,
                model_tokens=filtered_models,
                spec_tokens=query_profile.spec_tokens,
            )

    spec_cmp = compare_electrical_profiles(effective_query_profile, record.spec_profile)
    if exact_code_only:
        spec_cmp.conflicting_specs = []
        spec_cmp.has_hard_conflict = False
        spec_cmp.penalty = 0.0
    score += spec_cmp.bonus
    if spec_cmp.matched_specs:
        signals.append("electrical_spec_match")

    # Track whether conflict is a physical/electrical incompatibility vs brand-only substitution
    tech_conflicts = [c for c in spec_cmp.conflicting_specs if not c.startswith("Brand mismatch:")]
    has_tech_conflict = bool(tech_conflicts) and spec_cmp.has_hard_conflict

    if spec_cmp.penalty > 0:
        score -= spec_cmp.penalty
        signals.append("spec_conflict")

    # 5. Material vs Service alignment (when intent is not combined)
    if query_item.preferred_item_type in {"material", "service"}:
        if record.item_type == query_item.preferred_item_type:
            score += 0.08
        else:
            score -= 0.25
    elif detected_intent == "material":
        if record.item_type == "material":
            score += 0.05
        else:
            score -= 0.16
    elif detected_intent == "service":
        if record.item_type == "service":
            score += 0.05
        else:
            score -= 0.16

    # 6. Unit compatibility check
    _, unit_compat, unit_warning = evaluate_unit_compatibility(
        query_item.unit,
        query_item.raw_text,
        record.unit_symbol,
        record.unit_name,
    )
    if unit_compat == "exact":
        score += 0.04
        signals.append("unit_exact")
    elif unit_compat == "compatible":
        score += 0.02
        signals.append("unit_compatible")
    elif unit_compat == "mismatch":
        score -= 0.08
        signals.append("unit_mismatch")

    # 7. Semantic AI vector similarity contribution (subordinate to spec guardrails)
    if semantic_similarity is not None and semantic_similarity > 0:
        clamped_sim = max(0.0, min(1.0, float(semantic_similarity)))
        score += 0.22 * clamped_sim
        if clamped_sim >= 0.45:
            signals.append("semantic_vector")

    # 8. Eligible APPROVED historical document support (bridging terminology ONLY, never altering price/specs)
    historical_hints: list[str] = []
    if historical_chunks:
        rec_tok_set = set(record.all_tokens)
        best_hist_overlap = 0.0
        best_excerpt = ""
        for chunk in historical_chunks:
            if chunk.get("review_status") != "approved":
                continue
            excerpt = _build_historical_excerpt(str(chunk.get("normalized_content") or ""))
            hist_toks = set(tokenize_for_matching(excerpt))
            if not hist_toks or not rec_tok_set:
                continue
            overlap = len(hist_toks & rec_tok_set) / max(1, min(len(hist_toks), len(rec_tok_set)))
            if overlap > best_hist_overlap:
                best_hist_overlap = overlap
                best_excerpt = excerpt
        if best_hist_overlap >= 0.40 and best_excerpt and not spec_cmp.has_hard_conflict:
            score += min(0.07, 0.09 * best_hist_overlap)
            signals.append("historical_approved_context")
            historical_hints.append(f"Corroborated by approved history: {best_excerpt[:140]}")

    # 9. Hard conflict confidence cap — incompatible specs can NEVER score as high confidence
    score = max(0.0, min(1.0, score))
    is_explicit_code_lookup = (
        " " not in q_trimmed
        and any(sep in q_trimmed for sep in ("-", "_", "/"))
        and not query_profile.cross_section_sqmm
        and not query_profile.current_rating_a
    )
    has_code_or_model_match = exact_code_hit or bool(query_profile.model_tokens & record.spec_profile.model_tokens)
    has_concrete_spec_match = any(
        s for s in spec_cmp.matched_specs if s not in {"CABLE", "MCB", "MCCB", "CONDUIT", "EARTHING", "PANEL", "LUMINAIRE", "SWITCH_SOCKET"}
    )
    if is_explicit_code_lookup and not has_code_or_model_match:
        score = min(score, 0.35)
    elif spec_cmp.has_hard_conflict:
        score = min(score, 0.54 if has_tech_conflict else 0.59)
    elif cov_all < 0.45 and not exact_code_hit and not exact_name_hit and not has_concrete_spec_match and (semantic_similarity or 0.0) < 0.78:
        score = min(score, 0.40)
    elif strong_hits == 0 and not exact_code_hit and not exact_name_hit and (semantic_similarity or 0.0) < 0.65:
        score = min(score, 0.58)

    score_rounded = round(score, 4)

    # Human-readable explanation assembly
    expl_parts: list[str] = []
    if exact_code_hit:
        expl_parts.append(f"Matched code '{record.code}'")
    elif exact_name_hit:
        expl_parts.append("Exact normalized catalogue name match")
    elif "semantic_vector" in signals and "strong_keyword_match" not in signals:
        expl_parts.append("Semantic AI similarity match")
    elif "fuzzy_match" in signals:
        expl_parts.append("Fuzzy keyword/abbreviation match")
    else:
        expl_parts.append("Keyword & specification comparison")

    if spec_cmp.matched_specs:
        expl_parts.append("Matched specs: " + ", ".join(spec_cmp.matched_specs[:5]))
    if spec_cmp.conflicting_specs:
        expl_parts.append("Conflicts: " + "; ".join(spec_cmp.conflicting_specs[:3]))
    if unit_warning:
        expl_parts.append(unit_warning)

    return _ScoredCandidate(
        record=record,
        score=score_rounded,
        signals=list(dict.fromkeys(signals)),
        matched_specs=spec_cmp.matched_specs,
        conflicting_specs=spec_cmp.conflicting_specs,
        has_hard_conflict=spec_cmp.has_hard_conflict,
        has_technical_conflict=has_tech_conflict,
        unit_compat=unit_compat,
        unit_warning=unit_warning,
        historical_hints=historical_hints,
        explanation=" • ".join(expl_parts),
    )


def _confidence_from_candidate(cand: _ScoredCandidate) -> str:
    if cand.has_hard_conflict:
        return "low"
    if cand.unit_compat == "mismatch" and cand.score >= 0.62:
        return "medium"
    if cand.score >= 0.80:
        return "high"
    if cand.score >= 0.58:
        return "medium"
    return "low"


async def _fetch_catalogue_records_and_embedding_hashes(
    *,
    supabase: SupabaseRestClient,
    tenant: TenantContext,
    settings: Settings,
    include_archived: bool = False,
) -> tuple[list[CatalogueRecord], set[str], dict[tuple[str, str], str]]:
    status_filter = "all" if include_archived else "active"
    materials = await supabase.list_all_materials_for_company(
        tenant.company_id,
        tenant.user.access_token,
        include_purchase_price=False,
        status_filter=status_filter,
    )
    services = await supabase.list_all_services_for_company(
        tenant.company_id,
        tenant.user.access_token,
        include_cost_price=False,
        status_filter=status_filter,
    )
    records, known_brands = _build_catalogue_records(materials, services, tenant.company_id)

    emb_rows = await supabase.list_catalogue_item_embeddings(
        company_id=tenant.company_id,
        embedding_config_version=settings.historical_embedding_config_version,
        access_token=tenant.user.access_token,
    )
    emb_map: dict[tuple[str, str], str] = {}
    for row in emb_rows:
        it = str(row.get("item_type") or "")
        iid = str(row.get("item_id") or "")
        sha = str(row.get("content_sha256") or "")
        if it and iid and sha:
            emb_map[(it, iid)] = sha

    return records, known_brands, emb_map


async def _sync_stale_catalogue_embeddings(
    *,
    records: list[CatalogueRecord],
    existing_hashes: dict[tuple[str, str], str],
    supabase: SupabaseRestClient,
    tenant: TenantContext,
    settings: Settings,
    provider: AIProvider | None,
    force_all: bool = False,
    batch_limit: int = 100,
) -> tuple[int, int, int, str | None]:
    """Incrementally embed unindexed/changed active catalogue items cleanly via ReliableAIExecutor."""
    if provider is None or not settings.is_ai_available:
        return 0, len(records), 0, "AI provider unavailable; skipped catalogue embedding sync."

    if tenant.role not in {"owner", "admin", "estimator"}:
        return 0, 0, 0, "Read-only role skipped embedding index writes."

    stale: list[CatalogueRecord] = []
    for rec in records:
        if not rec.is_active:
            continue
        cur_sha = existing_hashes.get((rec.item_type, str(rec.item_id)))
        if force_all or cur_sha != rec.content_sha256:
            stale.append(rec)

    if not stale:
        return 0, 0, 0, None

    target_items = stale[:batch_limit]
    remaining = max(0, len(stale) - len(target_items))
    executor = ReliableAIExecutor(settings=settings, provider=provider, supabase=supabase)

    indexed = 0
    ai_calls = 0
    chunk_size = 50
    for offset in range(0, len(target_items), chunk_size):
        chunk = target_items[offset : offset + chunk_size]
        texts = [build_catalogue_embedding_text(item) for item in chunk]
        try:
            emb_resp = await executor.generate_embeddings(
                tenant=tenant,
                request=AIEmbeddingRequest(
                    contents=texts,
                    output_dimensionality=settings.historical_embedding_dimensions,
                    task_type="RETRIEVAL_DOCUMENT",
                ),
            )
            ai_calls += 1
        except (AIError, HTTPException) as exc:
            detail = getattr(exc, "detail", None) or getattr(exc, "message", str(exc))
            return indexed, len(stale) - indexed, ai_calls, f"Catalogue embedding sync paused ({detail})."

        if len(emb_resp.embeddings) != len(chunk):
            return indexed, len(stale) - indexed, ai_calls, "Embedding count mismatch from AI provider."

        rpc_payload: list[dict[str, Any]] = []
        for rec, vec in zip(chunk, emb_resp.embeddings):
            normed = l2_normalize_vector(vec)
            rpc_payload.append(
                {
                    "item_type": rec.item_type,
                    "item_id": str(rec.item_id),
                    "content_sha256": rec.content_sha256,
                    "embedding_text": format_pgvector_literal(normed),
                    "embedding_model": emb_resp.model or settings.ai_embedding_model,
                    "embedding_config_version": settings.historical_embedding_config_version,
                    "task_type": "RETRIEVAL_DOCUMENT",
                }
            )
        written = await supabase.upsert_catalogue_item_embeddings_rpc(
            company_id=tenant.company_id,
            items=rpc_payload,
            access_token=tenant.user.access_token,
        )
        indexed += int(written)

    return indexed, remaining, ai_calls, None


async def get_catalogue_matching_status(
    *,
    supabase: SupabaseRestClient,
    tenant: TenantContext,
    settings: Settings,
) -> CatalogueMatchStatusResponse:
    records, _, emb_map = await _fetch_catalogue_records_and_embedding_hashes(
        supabase=supabase,
        tenant=tenant,
        settings=settings,
        include_archived=False,
    )
    active_materials = sum(1 for r in records if r.item_type == "material")
    active_services = sum(1 for r in records if r.item_type == "service")
    indexed_current = sum(
        1 for r in records if emb_map.get((r.item_type, str(r.item_id))) == r.content_sha256
    )
    return CatalogueMatchStatusResponse(
        company_id=tenant.company_id,
        active_materials_count=active_materials,
        active_services_count=active_services,
        total_active_catalogue_items=len(records),
        indexed_embeddings_count=indexed_current,
        stale_or_unindexed_count=max(0, len(records) - indexed_current),
        embedding_config_version=settings.historical_embedding_config_version,
        ai_enabled=settings.ai_enabled,
        ai_available=settings.is_ai_available,
    )


async def reindex_catalogue_embeddings(
    *,
    supabase: SupabaseRestClient,
    tenant: TenantContext,
    settings: Settings,
    provider: AIProvider | None,
    batch_limit: int = 100,
    force_all: bool = False,
) -> CatalogueReindexResponse:
    records, _, emb_map = await _fetch_catalogue_records_and_embedding_hashes(
        supabase=supabase,
        tenant=tenant,
        settings=settings,
        include_archived=False,
    )
    indexed, remaining, ai_calls, notice = await _sync_stale_catalogue_embeddings(
        records=records,
        existing_hashes=emb_map,
        supabase=supabase,
        tenant=tenant,
        settings=settings,
        provider=provider,
        force_all=force_all,
        batch_limit=batch_limit,
    )
    return CatalogueReindexResponse(
        company_id=tenant.company_id,
        scanned_items=len(records),
        indexed_count=indexed,
        remaining_unindexed=remaining,
        ai_requests_made=ai_calls,
        notice=notice,
    )


async def match_catalogue_requirements(
    *,
    supabase: SupabaseRestClient,
    tenant: TenantContext,
    settings: Settings,
    provider: AIProvider | None,
    items: list[CatalogueMatchQueryItem],
    use_semantic: bool = True,
    include_historical_context: bool = True,
    max_candidates: int = 5,
) -> CatalogueMatchBatchResponse:
    """Run deterministic-first, electrical-spec-guarded, AI+history hybrid batch matching."""
    started = time.perf_counter()

    records, known_brands, emb_map = await _fetch_catalogue_records_and_embedding_hashes(
        supabase=supabase,
        tenant=tenant,
        settings=settings,
        include_archived=False,
    )

    # Pre-parse all query items cleanly once
    parsed_queries: list[dict[str, Any]] = []
    for idx, q in enumerate(items):
        q_idx = q.query_index if len(items) > 1 or q.query_index != 0 else idx
        intent = classify_query_intent(q.raw_text, q.preferred_item_type)
        norm_q = normalize_catalogue_text(q.raw_text)
        q_tokens = list(dict.fromkeys(tokenize_for_matching(q.raw_text)))
        q_profile = extract_electrical_profile(
            q.raw_text,
            explicit_brand=q.preferred_brand,
            known_brands=known_brands,
        )
        parsed_unit, _, _ = evaluate_unit_compatibility(q.unit, q.raw_text, None, None)
        parsed_queries.append(
            {
                "query_item": q,
                "query_index": q_idx,
                "intent": intent,
                "norm_q": norm_q,
                "q_tokens": q_tokens,
                "q_profile": q_profile,
                "parsed_unit": parsed_unit,
            }
        )

    # Stage 1 & 2: Pure deterministic pass FIRST (zero AI API calls)
    deterministic_resolved_count = 0
    semantic_needed_positions: list[int] = []

    for pos, pq in enumerate(parsed_queries):
        q_item: CatalogueMatchQueryItem = pq["query_item"]
        det_scores = [
            _score_candidate(
                query_item=q_item,
                norm_query=pq["norm_q"],
                query_tokens=pq["q_tokens"],
                query_profile=pq["q_profile"],
                detected_intent=pq["intent"],
                record=rec,
                semantic_similarity=None,
                historical_chunks=[],
            )
            for rec in records
        ]
        det_scores.sort(key=lambda c: (-c.score, c.record.item_type, c.record.name.lower()))
        pq["det_scores"] = det_scores

        top1 = det_scores[0] if det_scores else None
        top2 = det_scores[1] if len(det_scores) > 1 else None
        is_clear_high = bool(
            top1
            and not top1.has_hard_conflict
            and top1.unit_compat != "mismatch"
            and top1.score >= 0.84
            and pq["intent"] != "combined"
            and (top2 is None or (top1.score - top2.score >= 0.10))
        )
        pq["det_clear"] = is_clear_high
        if is_clear_high:
            deterministic_resolved_count += 1
        elif records:
            semantic_needed_positions.append(pos)

    # Stage 3: Eligible APPROVED historical context (for unresolved queries only; strictly non-rate terminology support)
    historical_context_used = False
    historical_by_pos: dict[int, list[dict[str, Any]]] = {}
    if include_historical_context and semantic_needed_positions:
        target_positions = semantic_needed_positions[:15]

        async def _lookup_history(pos: int) -> tuple[int, list[dict[str, Any]]]:
            raw_text = parsed_queries[pos]["query_item"].raw_text
            spec_toks = extract_electrical_spec_tokens(raw_text)
            try:
                rows = await supabase.hybrid_search_historical_chunks_rpc(
                    company_id=tenant.company_id,
                    query_text=raw_text[:200],
                    exact_terms=spec_toks,
                    query_embedding_text=None,
                    embedding_config_version=settings.historical_embedding_config_version,
                    date_from=None,
                    date_to=None,
                    chunk_types=["material_item", "labour_service_item", "quotation_overview"],
                    review_statuses=["approved"],
                    limit=4,
                    rrf_k=60,
                    access_token=tenant.user.access_token,
                )
                return pos, rows if isinstance(rows, list) else []
            except Exception as exc:
                logger.info("Historical context lookup skipped for query: %s", exc)
                return pos, []

        looked_up = await asyncio.gather(*(_lookup_history(p) for p in target_positions))
        for pos, hist_rows in looked_up:
            approved_rows = [
                r for r in hist_rows if isinstance(r, dict) and r.get("review_status") == "approved"
            ]
            if approved_rows:
                historical_context_used = True
                historical_by_pos[pos] = approved_rows

    # Stage 4: Semantic vector retrieval via Gemini + pgvector (only for queries NOT resolved deterministically)
    semantic_search_used = False
    semantic_notice: str | None = None
    ai_requests_made = 0
    catalogue_items_indexed = 0
    semantic_sim_by_pos: dict[int, dict[tuple[str, UUID], float]] = {}

    if not use_semantic:
        if semantic_needed_positions:
            semantic_notice = "Semantic AI matching disabled for request; showing deterministic & electrical spec matches."
    elif not semantic_needed_positions:
        semantic_notice = "All items resolved cleanly via deterministic matching (zero AI calls required)."
    elif provider is None or not settings.is_ai_available:
        semantic_notice = "AI semantic matching unavailable (AI disabled or unconfigured); showing deterministic & electrical spec matches."
    else:
        indexed_now, _, sync_calls, sync_notice = await _sync_stale_catalogue_embeddings(
            records=records,
            existing_hashes=emb_map,
            supabase=supabase,
            tenant=tenant,
            settings=settings,
            provider=provider,
            force_all=False,
            batch_limit=100,
        )
        catalogue_items_indexed += indexed_now
        ai_requests_made += sync_calls
        if sync_notice and not indexed_now:
            semantic_notice = sync_notice

        if tenant.role in {"owner", "admin", "estimator"} or any(emb_map.values()):
            try:
                executor = ReliableAIExecutor(settings=settings, provider=provider, supabase=supabase)
                query_texts = [parsed_queries[p]["query_item"].raw_text for p in semantic_needed_positions]
                emb_resp = await executor.generate_embeddings(
                    tenant=tenant,
                    request=AIEmbeddingRequest(
                        contents=query_texts,
                        output_dimensionality=settings.historical_embedding_dimensions,
                        task_type="RETRIEVAL_QUERY",
                    ),
                )
                ai_requests_made += 1
                if len(emb_resp.embeddings) == len(semantic_needed_positions):
                    rpc_queries = []
                    for batch_idx, pos in enumerate(semantic_needed_positions):
                        vec = l2_normalize_vector(emb_resp.embeddings[batch_idx])
                        rpc_queries.append(
                            {
                                "query_index": pos,
                                "embedding_text": format_pgvector_literal(vec),
                            }
                        )
                    vec_hits = await supabase.search_catalogue_item_embeddings_rpc(
                        company_id=tenant.company_id,
                        query_embeddings=rpc_queries,
                        embedding_config_version=settings.historical_embedding_config_version,
                        include_archived=False,
                        limit_per_query=max(10, max_candidates * 3),
                        access_token=tenant.user.access_token,
                    )
                    semantic_search_used = True
                    for hit in vec_hits:
                        p_idx = int(hit["query_index"])
                        key = (str(hit["item_type"]), UUID(str(hit["item_id"])))
                        semantic_sim_by_pos.setdefault(p_idx, {})[key] = float(hit["vec_similarity"])
            except (AIError, HTTPException) as exc:
                detail = getattr(exc, "detail", None) or getattr(exc, "message", str(exc))
                semantic_notice = (
                    f"AI semantic matching fell back to deterministic mode ({detail})."
                )
                logger.info("Semantic catalogue matching fallback triggered: %s", detail)

    # Stage 5: Final Hybrid Ranking, Guardrails, Ambiguity & Response Construction
    matched_count = 0
    ambiguous_count = 0
    unmatched_count = 0
    results: list[CatalogueMatchItemResult] = []

    for pos, pq in enumerate(parsed_queries):
        q_item: CatalogueMatchQueryItem = pq["query_item"]
        q_idx: int = pq["query_index"]
        intent: str = pq["intent"]
        q_profile: ElectricalSpecProfile = pq["q_profile"]
        hist_rows = historical_by_pos.get(pos, [])
        sim_map = semantic_sim_by_pos.get(pos, {})

        if pq["det_clear"]:
            scored = pq["det_scores"]
        else:
            scored = [
                _score_candidate(
                    query_item=q_item,
                    norm_query=pq["norm_q"],
                    query_tokens=pq["q_tokens"],
                    query_profile=q_profile,
                    detected_intent=intent,
                    record=rec,
                    semantic_similarity=sim_map.get((rec.item_type, rec.item_id)),
                    historical_chunks=hist_rows,
                )
                for rec in records
            ]
            scored.sort(key=lambda c: (-c.score, c.record.item_type, c.record.name.lower()))

        # Filter relevant candidates (score >= 0.25) up to max_candidates, ensuring combined intent surfaces companion item
        relevant = [c for c in scored if c.score >= 0.25][:max_candidates]
        if intent == "combined" and relevant:
            present_types = {c.record.item_type for c in relevant}
            if "material" in present_types and "service" not in present_types:
                best_srv = next((c for c in scored if c.record.item_type == "service" and c.score >= 0.28), None)
                if best_srv:
                    relevant = (relevant[: max(1, max_candidates - 1)] + [best_srv])[:max_candidates]
            elif "service" in present_types and "material" not in present_types:
                best_mat = next((c for c in scored if c.record.item_type == "material" and c.score >= 0.28), None)
                if best_mat:
                    relevant = (relevant[: max(1, max_candidates - 1)] + [best_mat])[:max_candidates]

        def _to_candidate_dto(c: _ScoredCandidate) -> CatalogueMatchCandidate:
            r = c.record
            return CatalogueMatchCandidate(
                item_id=r.item_id,
                item_type=r.item_type,  # type: ignore[arg-type]
                code=r.code,
                name=r.name,
                brand=r.brand,
                model_number=r.model_number,
                specifications=r.specifications,
                description=r.description,
                category_name=r.category_name,
                unit_id=r.unit_id,
                unit_name=r.unit_name,
                unit_symbol=r.unit_symbol,
                hsn_sac_code=r.hsn_sac_code,
                selling_price=r.selling_price,
                gst_rate=r.gst_rate,
                is_active=r.is_active,
                score=c.score,
                confidence_level=_confidence_from_candidate(c),  # type: ignore[arg-type]
                matched_signals=c.signals,
                explanation=c.explanation,
                matched_specs=c.matched_specs,
                conflicting_specs=c.conflicting_specs,
                unit_compatibility=c.unit_compat,  # type: ignore[arg-type]
                unit_warning=c.unit_warning,
                historical_hints=c.historical_hints,
            )

        hist_notes: list[HistoricalSupportNote] = []
        for h in hist_rows[:2]:
            hist_notes.append(
                HistoricalSupportNote(
                    document_id=UUID(str(h["document_id"])),
                    document_title=str(h.get("document_title") or "Approved Historical Quote"),
                    document_date=str(h["document_date"]) if h.get("document_date") else None,
                    source_reference=str(h["source_reference"]) if h.get("source_reference") else None,
                    source_locator=str(h.get("source_locator") or "Historical record"),
                    excerpt=_build_historical_excerpt(str(h.get("normalized_content") or "")),
                    review_status="approved",
                )
            )

        warnings: list[str] = []
        combined_notice: str | None = None
        if intent == "combined":
            combined_notice = (
                "Combined supply & installation requirement detected. Review both material and labour/service candidates."
            )

        top1 = relevant[0] if relevant else None
        top2 = relevant[1] if len(relevant) > 1 else None

        # Determine final status & confirmation gate
        if not records or top1 is None or top1.score < 0.42:
            match_status = "unmatched"
            conf_level = "none"
            requires_confirmation = True
            primary_dto = None
            alt_dtos = [_to_candidate_dto(c) for c in relevant]
            unmatched_count += 1
            explanation = (
                "No sufficiently similar active catalogue item was found. Use manual search or keep as a custom item."
            )
            if top1 is not None and top1.conflicting_specs:
                warnings.extend(top1.conflicting_specs)
        elif top1.has_technical_conflict:
            # Explicit electrical incompatibility (1.5 vs 2.5 sq mm, 32A vs 63A, MCB vs MCCB, copper vs aluminium, phase, etc.)
            # MUST NOT pretend to be a matched primary catalogue item! Surface nearest candidates strictly as low-confidence alternatives.
            match_status = "unmatched"
            conf_level = "none"
            requires_confirmation = True
            primary_dto = None
            alt_dtos = [_to_candidate_dto(c) for c in relevant]
            unmatched_count += 1
            warnings.extend(top1.conflicting_specs)
            explanation = (
                f"Closest catalogue candidate '{top1.record.name}' has incompatible specifications; manual review required."
            )
        elif (
            top1.has_hard_conflict
            or (top2 is not None and not top2.has_hard_conflict and top2.score >= 0.52 and (top1.score - top2.score) < 0.08)
            or top1.score < 0.80
            or top1.unit_compat == "mismatch"
            or intent == "combined"
        ):
            match_status = "ambiguous"
            conf_level = _confidence_from_candidate(top1)
            requires_confirmation = True
            primary_dto = _to_candidate_dto(top1)
            alt_dtos = [_to_candidate_dto(c) for c in relevant[1:]]
            ambiguous_count += 1
            if top1.conflicting_specs:
                warnings.extend(top1.conflicting_specs)
            if top1.unit_warning:
                warnings.append(top1.unit_warning)
            if top2 is not None and (top1.score - top2.score) < 0.08:
                warnings.append("Multiple close catalogue candidates found — please confirm selection.")
            explanation = top1.explanation
        else:
            match_status = "matched"
            conf_level = "high"
            requires_confirmation = False
            primary_dto = _to_candidate_dto(top1)
            alt_dtos = [_to_candidate_dto(c) for c in relevant[1:]]
            matched_count += 1
            explanation = top1.explanation

        results.append(
            CatalogueMatchItemResult(
                query_index=q_idx,
                raw_text=q_item.raw_text,
                detected_intent=intent,  # type: ignore[arg-type]
                parsed_unit=pq["parsed_unit"],
                parsed_specs=q_profile.to_summary_dict(),
                match_status=match_status,  # type: ignore[arg-type]
                confidence_level=conf_level,  # type: ignore[arg-type]
                requires_confirmation=requires_confirmation,
                primary_candidate=primary_dto,
                alternatives=alt_dtos,
                combined_notice=combined_notice,
                historical_evidence=hist_notes,
                warnings=list(dict.fromkeys(warnings)),
                explanation=explanation,
            )
        )

    elapsed_ms = round((time.perf_counter() - started) * 1000.0, 2)
    return CatalogueMatchBatchResponse(
        company_id=tenant.company_id,
        total_queries=len(items),
        matched_count=matched_count,
        ambiguous_count=ambiguous_count,
        unmatched_count=unmatched_count,
        deterministic_resolved_count=deterministic_resolved_count,
        semantic_search_used=semantic_search_used,
        semantic_notice=semantic_notice,
        historical_context_used=historical_context_used,
        ai_requests_made=ai_requests_made,
        catalogue_items_indexed=catalogue_items_indexed,
        latency_ms=elapsed_ms,
        results=results,
    )
