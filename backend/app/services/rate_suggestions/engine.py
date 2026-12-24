"""Deterministic, explainable Intelligent Rate Suggestion Engine (Milestone 4.5).

Uses zero external AI calls and strict tenant/role isolation.
Confidential purchase/service costs are fetched and attached ONLY for owner/admin roles.
"""

from datetime import date
from decimal import Decimal
import time
from typing import Any
from uuid import UUID

from app.core.tenant import TenantContext
from app.schemas.rate_suggestion import (
    RateConfidenceCategory,
    RateEvidenceItem,
    RateProfitabilityInfo,
    RateSuggestionBatchRequest,
    RateSuggestionBatchResponse,
    RateSuggestionQueryItem,
    RateSuggestionResult,
    RateTrendPoint,
    RejectedEvidenceNote,
)
from app.services.catalogue_matching.specs import (
    classify_query_intent,
    compare_electrical_profiles,
    extract_electrical_profile,
)
from app.services.rate_suggestions.normalizer import (
    canonical_unit_and_factor,
    compute_margin_and_markup,
    compute_target_margin_price,
    convert_rate_between_units,
    normalize_quotation_item_unit_rate,
    round_money,
    to_decimal,
)

ADMIN_ROLES = {"owner", "admin"}


def _median_decimal(values: list[Decimal]) -> Decimal:
    s = sorted(values)
    n = len(s)
    mid = n // 2
    if n % 2 == 1:
        return round_money(s[mid])
    return round_money((s[mid - 1] + s[mid]) / Decimal("2"))


def _weighted_median(pairs: list[tuple[Decimal, float]]) -> Decimal:
    if not pairs:
        return Decimal("0.00")
    ordered = sorted(pairs, key=lambda x: x[0])
    total_w = sum(max(0.0, w) for _, w in ordered)
    if total_w <= 0.0:
        return _median_decimal([v for v, _ in ordered])
    half = total_w / 2.0
    acc = 0.0
    for val, w in ordered:
        acc += max(0.0, w)
        if acc >= half:
            return round_money(val)
    return round_money(ordered[-1][0])


def _detect_mad_outliers(values: list[Decimal]) -> set[int]:
    """Return indices of extreme outliers using Median Absolute Deviation (MAD) when n >= 4."""
    if len(values) < 4:
        return set()
    med = _median_decimal(values)
    abs_devs = [abs(v - med) for v in values]
    mad = _median_decimal(abs_devs)
    outliers: set[int] = set()
    if mad == Decimal("0"):
        # Fallback: flag points >2.5x or <0.4x median when core cluster is identical
        if med > Decimal("0"):
            for idx, v in enumerate(values):
                ratio = v / med
                if ratio > Decimal("2.5") or ratio < Decimal("0.4"):
                    outliers.add(idx)
        return outliers
    threshold = mad * Decimal("3.5")
    for idx, v in enumerate(values):
        if abs(v - med) > threshold:
            outliers.add(idx)
    return outliers


def _recency_weight(ev_date: date | None, today: date, stale_days: int) -> tuple[float, bool]:
    if ev_date is None:
        return 0.45, True
    age_days = max(0, (today - ev_date).days)
    is_stale = age_days > stale_days
    # 180-day half-life exponential decay clamped to [0.15, 1.0]
    w = 0.5 ** (age_days / 180.0)
    return max(0.15, min(1.0, round(w, 4))), is_stale


def _quantity_weight(ev_qty: Decimal | None, req_qty: Decimal | None) -> float:
    if ev_qty is None or req_qty is None or ev_qty <= Decimal("0") or req_qty <= Decimal("0"):
        return 0.85
    ratio = float(ev_qty / req_qty)
    if 0.5 <= ratio <= 2.0:
        return 1.0
    if 0.2 <= ratio <= 5.0:
        return 0.8
    return 0.6


def _parse_iso_date(raw: Any) -> date | None:
    if raw is None:
        return None
    if isinstance(raw, date):
        return raw
    try:
        return date.fromisoformat(str(raw)[:10])
    except ValueError:
        return None


def _compute_confidence(
    evidence: list[RateEvidenceItem],
    *,
    has_catalogue_rate: bool,
    stale_count: int,
    outlier_count: int,
) -> RateConfidenceCategory:
    n = len(evidence)
    if n == 0 and not has_catalogue_rate:
        return "insufficient_evidence"
    if n == 0 and has_catalogue_rate:
        return "low"
    fresh_count = n - stale_count
    accepted_count = sum(1 for e in evidence if e.source_type == "accepted_quotation")
    high_sim_fresh = sum(1 for e in evidence if not e.is_stale and e.spec_similarity >= 0.80)
    # Check dispersion among non-outliers
    non_out = [e.normalized_unit_rate for e in evidence if not e.is_outlier]
    spread_ok = True
    if len(non_out) >= 2:
        med = _median_decimal(non_out)
        if med > Decimal("0") and (max(non_out) - min(non_out)) / med > Decimal("0.60"):
            spread_ok = False
    if (
        fresh_count >= 3
        and high_sim_fresh >= 2
        and accepted_count >= 1
        and spread_ok
        and outlier_count < n
    ):
        return "high"
    if (fresh_count >= 2 and spread_ok) or (accepted_count >= 1 and fresh_count >= 1):
        return "medium"
    return "low"


def _compute_single_item_suggestion(
    *,
    q_item: RateSuggestionQueryItem,
    is_admin: bool,
    today: date,
    stale_evidence_days: int,
    target_gross_margin_pct: Decimal | None,
    materials_by_id: dict[str, dict[str, Any]],
    services_by_id: dict[str, dict[str, Any]],
    live_evidence_rows: list[dict[str, Any]],
    hist_evidence_rows: list[dict[str, Any]],
) -> RateSuggestionResult:
    reasons: list[str] = []
    warnings: list[str] = []
    rejected: list[RejectedEvidenceNote] = []

    norm_req_unit, _ = canonical_unit_and_factor(q_item.unit)
    q_profile = extract_electrical_profile(q_item.description)

    # Resolve current catalogue reference rate & optional admin-only cost
    catalogue_rate: Decimal | None = None
    known_cost: Decimal | None = None
    cost_source: str | None = None
    cat_row: dict[str, Any] | None = None

    if q_item.catalogue_item_id is not None:
        cid_str = str(q_item.catalogue_item_id)
        if q_item.item_type == "material" and cid_str in materials_by_id:
            cat_row = materials_by_id[cid_str]
            catalogue_rate = to_decimal(cat_row.get("selling_price"))
            if is_admin:
                known_cost = to_decimal(cat_row.get("purchase_price"))
                cost_source = "material_purchase_price" if known_cost is not None else None
        elif q_item.item_type == "service" and cid_str in services_by_id:
            cat_row = services_by_id[cid_str]
            catalogue_rate = to_decimal(cat_row.get("selling_price"))
            if is_admin:
                known_cost = to_decimal(cat_row.get("cost_price"))
                cost_source = "service_cost_price" if known_cost is not None else None

    if catalogue_rate is not None:
        catalogue_rate = round_money(catalogue_rate)

    # Block automatic rate suggestion when scope (supply vs install vs combined) is unresolved!
    if not q_item.scope_confirmed or q_item.item_type == "combined":
        warnings.append(
            "Unresolved supply-versus-installation scope blocks automatic rate recommendation. Confirm scope before requesting rates."
        )
        return RateSuggestionResult(
            query_index=q_item.query_index,
            item_type=q_item.item_type,
            catalogue_item_id=q_item.catalogue_item_id,
            description=q_item.description,
            currency_code=q_item.currency_code,
            normalized_unit=norm_req_unit,
            catalogue_rate=catalogue_rate if q_item.item_type != "combined" else None,
            current_quotation_rate=q_item.current_rate,
            confidence_category="insufficient_evidence",
            scope_blocked=True,
            requires_manual_rate=True,
            warnings=warnings,
            profitability=None,
        )

    matched_evidence: list[RateEvidenceItem] = []

    def _evaluate_candidate(
        *,
        source_type: str,
        source_id: UUID,
        source_ref: str | None,
        ev_date: date | None,
        ev_desc: str,
        ev_item_type: str,
        ev_cat_id: str | None,
        ev_unit: str | None,
        ev_qty: Decimal | None,
        ev_currency: str,
        raw_rate: Decimal | None,
        line_taxable: Decimal | None,
        discount_type: str | None,
        discount_value: Decimal | None,
        gst_pricing_mode: str | None,
        gst_rate: Decimal | None,
        quote_discount_ratio: Decimal | None,
        status_weight: float,
        status_label: str,
    ) -> None:
        # 1. Currency compatibility (never guess FX!)
        if ev_currency.upper() != q_item.currency_code.upper():
            rejected.append(
                RejectedEvidenceNote(
                    source_type=source_type,
                    source_reference=source_ref,
                    reason=f"Currency mismatch: evidence is {ev_currency.upper()}, requested {q_item.currency_code.upper()}.",
                )
            )
            return

        # 2. Scope compatibility: NEVER mix material-only and labour/service-only or combined rates!
        if q_item.item_type == "material" and ev_item_type in {"service", "labour_service", "combined"}:
            rejected.append(
                RejectedEvidenceNote(
                    source_type=source_type,
                    source_reference=source_ref,
                    reason="Scope mismatch: service/labour or combined rate cannot inform material-only rate.",
                )
            )
            return
        if q_item.item_type == "service" and ev_item_type in {"material", "combined"}:
            rejected.append(
                RejectedEvidenceNote(
                    source_type=source_type,
                    source_reference=source_ref,
                    reason="Scope mismatch: material-only or combined rate cannot inform service/labour-only rate.",
                )
            )
            return

        # 3. Identity or electrical specification compatibility (reuses Milestone 4.3 specs.py)
        exact_id_match = (
            q_item.catalogue_item_id is not None
            and ev_cat_id is not None
            and str(q_item.catalogue_item_id) == ev_cat_id
        )
        if exact_id_match:
            spec_sim = 1.0
        else:
            ev_profile = extract_electrical_profile(ev_desc)
            comp = compare_electrical_profiles(q_profile, ev_profile)
            if comp.has_hard_conflict:
                rejected.append(
                    RejectedEvidenceNote(
                        source_type=source_type,
                        source_reference=source_ref,
                        reason=f"Incompatible specification: {'; '.join(comp.conflicting_specs[:2])}.",
                    )
                )
                return
            # Require meaningful lexical/spec similarity if not exact catalogue ID match
            q_tokens = {t for t in q_item.description.lower().split() if len(t) > 2}
            e_tokens = {t for t in ev_desc.lower().split() if len(t) > 2}
            overlap = (len(q_tokens & e_tokens) / max(1, len(q_tokens))) if q_tokens else 0.0
            spec_sim = round(min(0.95, 0.45 * overlap + 0.55 * (1.0 if comp.matched_specs else 0.0) + max(0.0, comp.bonus)), 3)
            if overlap < 0.35 and not comp.matched_specs:
                return
            if spec_sim < 0.50:
                return

            # Conductor safety: when query explicitly specifies copper or aluminium, require matching conductor in unlinked evidence
            if (
                q_profile.conductor_material is not None
                and ev_profile.conductor_material != q_profile.conductor_material
            ):
                rejected.append(
                    RejectedEvidenceNote(
                        source_type=source_type,
                        source_reference=source_ref,
                        reason=(
                            f"Conductor mismatch/unverified: requested {q_profile.conductor_material}, "
                            f"evidence is {ev_profile.conductor_material or 'unspecified'}."
                        ),
                    )
                )
                return

            # Extra safety guard: custom/unlinked items should not match across supply vs labour intent
            q_intent = classify_query_intent(q_item.description)
            ev_intent = classify_query_intent(ev_desc)
            if (q_item.item_type == "material" or q_intent == "material") and ev_intent == "service":
                rejected.append(
                    RejectedEvidenceNote(
                        source_type=source_type,
                        source_reference=source_ref,
                        reason="Scope mismatch: evidence text indicates labour/service work.",
                    )
                )
                return
            if q_item.item_type == "material" and q_intent == "service":
                rejected.append(
                    RejectedEvidenceNote(
                        source_type=source_type,
                        source_reference=source_ref,
                        reason="Scope mismatch: query requests labour/service work, not material supply.",
                    )
                )
                return
            if (q_item.item_type == "service" and q_intent == "material") or (
                q_item.item_type == "service" and ev_intent == "material"
            ):
                rejected.append(
                    RejectedEvidenceNote(
                        source_type=source_type,
                        source_reference=source_ref,
                        reason="Scope mismatch: material supply cannot inform labour/service-only rate.",
                    )
                )
                return

        # 4. Normalize financial unit rate (GST-exclusive net basis, zero double deduction)
        norm_rate, norm_notes = normalize_quotation_item_unit_rate(
            unit_price=raw_rate,
            quantity=ev_qty,
            line_taxable_amount=line_taxable,
            discount_type=discount_type,
            discount_value=discount_value,
            gst_pricing_mode=gst_pricing_mode,
            gst_rate=gst_rate,
            quote_discount_ratio=quote_discount_ratio,
        )
        if norm_rate is None or norm_rate <= Decimal("0"):
            rejected.append(
                RejectedEvidenceNote(
                    source_type=source_type,
                    source_reference=source_ref,
                    reason="Missing or non-positive unit rate.",
                )
            )
            return

        # 5. Explicit unit compatibility & safe conversion (e.g. km -> mtr)
        converted_rate, unit_err = convert_rate_between_units(norm_rate, ev_unit, q_item.unit)
        if converted_rate is None:
            rejected.append(
                RejectedEvidenceNote(
                    source_type=source_type,
                    source_reference=source_ref,
                    reason=unit_err or "Incompatible unit.",
                )
            )
            return

        rec_w, is_stale = _recency_weight(ev_date, today, stale_evidence_days)
        qty_w = _quantity_weight(ev_qty, q_item.quantity)
        total_w = round(status_weight * spec_sim * rec_w * qty_w, 4)

        matched_evidence.append(
            RateEvidenceItem(
                source_type=source_type,  # type: ignore[arg-type]
                source_id=source_id,
                source_reference=source_ref,
                evidence_date=ev_date,
                description=ev_desc[:160],
                unit=ev_unit,
                quantity=ev_qty,
                normalized_unit_rate=converted_rate,
                original_unit_rate=round_money(raw_rate) if raw_rate is not None else None,
                currency_code=ev_currency.upper(),
                status_reliability_label=status_label,
                spec_similarity=spec_sim,
                recency_weight=rec_w,
                total_weight=total_w,
                is_stale=is_stale,
                notes=norm_notes,
            )
        )

    # Evaluate eligible live WireQuote quotations
    for row in live_evidence_rows:
        st = row.get("quotation_status")
        if st == "accepted":
            s_type, s_w, s_lbl = "accepted_quotation", 1.0, "Accepted customer quotation"
        else:
            s_type, s_w, s_lbl = "issued_quotation", 0.65, "Issued/sent quotation (not yet accepted)"
        _evaluate_candidate(
            source_type=s_type,
            source_id=UUID(str(row["quotation_id"])),
            source_ref=row.get("quotation_number"),
            ev_date=_parse_iso_date(row.get("quotation_date")),
            ev_desc=str(row.get("name") or "") + " " + str(row.get("description") or ""),
            ev_item_type=str(row.get("item_type") or "custom"),
            ev_cat_id=str(row.get("material_id") or row.get("service_id") or "") or None,
            ev_unit=row.get("unit_symbol") or row.get("unit_name"),
            ev_qty=to_decimal(row.get("quantity")),
            ev_currency=str(row.get("currency_code") or "INR"),
            raw_rate=to_decimal(row.get("unit_price")),
            line_taxable=to_decimal(row.get("line_taxable_amount")),
            discount_type=row.get("discount_type"),
            discount_value=to_decimal(row.get("discount_value")),
            gst_pricing_mode=row.get("gst_pricing_mode"),
            gst_rate=to_decimal(row.get("gst_rate")),
            quote_discount_ratio=to_decimal(row.get("quote_discount_ratio")),
            status_weight=s_w,
            status_label=s_lbl,
        )

    # Evaluate approved historical document extractions (never unapproved, zero customer PII!)
    for hrow in hist_evidence_rows:
        ev_cat_raw = str(hrow.get("item_category") or "material")
        ev_it_type = "service" if ev_cat_raw == "labour_service" else ev_cat_raw
        _evaluate_candidate(
            source_type="approved_historical_doc",
            source_id=UUID(str(hrow["document_id"])),
            source_ref=hrow.get("source_reference"),
            ev_date=_parse_iso_date(hrow.get("document_date")),
            ev_desc=str(hrow.get("description") or "") + " " + str(hrow.get("technical_specs") or ""),
            ev_item_type=ev_it_type,
            ev_cat_id=None,
            ev_unit=hrow.get("unit_normalized") or hrow.get("unit_raw"),
            ev_qty=to_decimal(hrow.get("quantity_normalized")),
            ev_currency=str(hrow.get("currency_code") or "INR"),
            raw_rate=to_decimal(hrow.get("unit_rate_normalized")),
            line_taxable=None,
            discount_type=None,
            discount_value=None,
            gst_pricing_mode="exclusive",
            gst_rate=to_decimal(hrow.get("tax_rate_raw")),
            quote_discount_ratio=None,
            status_weight=0.50,
            status_label="Approved historical extraction (extraction verified, not customer acceptance)",
        )

    # MAD outlier detection & downweighting
    outlier_indices = _detect_mad_outliers([e.normalized_unit_rate for e in matched_evidence])
    for idx in outlier_indices:
        matched_evidence[idx].is_outlier = True
        matched_evidence[idx].total_weight = round(matched_evidence[idx].total_weight * 0.15, 4)

    matched_evidence.sort(
        key=lambda e: (e.evidence_date or date.min, e.total_weight),
        reverse=True,
    )

    ev_count = len(matched_evidence)
    acc_count = sum(1 for e in matched_evidence if e.source_type == "accepted_quotation")
    stale_count = sum(1 for e in matched_evidence if e.is_stale)
    out_count = len(outlier_indices)

    if out_count > 0:
        warnings.append(
            f"Detected {out_count} outlier historical rate(s); downweighted to prevent skewing recommendation."
        )
    if stale_count > 0 and stale_count == ev_count:
        warnings.append(
            f"All {stale_count} historical rate(s) are older than {stale_evidence_days} days; verify current market pricing."
        )

    hist_median: Decimal | None = None
    w_median: Decimal | None = None
    latest_rate: Decimal | None = None
    range_low: Decimal | None = None
    range_high: Decimal | None = None
    oldest_date: date | None = None
    latest_date: date | None = None
    price_movement_pct: Decimal | None = None
    cat_vs_hist_pct: Decimal | None = None
    trend_points: list[RateTrendPoint] = []

    if ev_count > 0:
        rates_all = [e.normalized_unit_rate for e in matched_evidence]
        non_outlier_rates = [e.normalized_unit_rate for e in matched_evidence if not e.is_outlier] or rates_all
        hist_median = _median_decimal(rates_all)
        w_median = _weighted_median([(e.normalized_unit_rate, e.total_weight) for e in matched_evidence])
        range_low = min(non_outlier_rates)
        range_high = max(non_outlier_rates)

        dated = sorted(
            [e for e in matched_evidence if e.evidence_date is not None],
            key=lambda x: x.evidence_date or date.min,
        )
        if dated:
            oldest_date = dated[0].evidence_date
            latest_date = dated[-1].evidence_date
            non_outlier_dated = [e for e in dated if not e.is_outlier]
            latest_rate = (non_outlier_dated[-1] if non_outlier_dated else dated[-1]).normalized_unit_rate
            trend_points = [
                RateTrendPoint(
                    evidence_date=e.evidence_date,  # type: ignore[arg-type]
                    normalized_unit_rate=e.normalized_unit_rate,
                    source_type=e.source_type,
                )
                for e in dated[-12:]
            ]
            if len(dated) >= 2 and dated[0].normalized_unit_rate > Decimal("0"):
                price_movement_pct = round_money(
                    ((dated[-1].normalized_unit_rate - dated[0].normalized_unit_rate) / dated[0].normalized_unit_rate)
                    * Decimal("100")
                )

    # Determine final suggested rate deterministically (NEVER invent when evidence is absent!)
    suggested_rate: Decimal | None = None
    requires_manual = False
    if w_median is not None:
        suggested_rate = w_median
        reasons.append(
            f"Weighted median of {ev_count} comparable rate(s) ({acc_count} accepted quotation(s))."
        )
        if catalogue_rate is not None and hist_median is not None and hist_median > Decimal("0"):
            cat_vs_hist_pct = round_money(((catalogue_rate - hist_median) / hist_median) * Decimal("100"))
            reasons.append(
                f"Catalogue selling price ({catalogue_rate:.2f}) differs by {cat_vs_hist_pct:+.2f}% vs historical median ({hist_median:.2f})."
            )
    elif catalogue_rate is not None:
        suggested_rate = catalogue_rate
        reasons.append("No comparable historical evidence found; using current company catalogue selling price.")
    else:
        requires_manual = True
        warnings.append("Insufficient evidence — no catalogue or compatible historical rates found. Please enter rate manually.")

    confidence = _compute_confidence(
        matched_evidence,
        has_catalogue_rate=catalogue_rate is not None,
        stale_count=stale_count,
        outlier_count=out_count,
    )

    # Owner/Admin ONLY confidential profitability block (strictly None for estimator/viewer!)
    profitability: RateProfitabilityInfo | None = None
    if is_admin and known_cost is not None and cost_source is not None:
        margin_pct: Decimal | None = None
        markup_pct: Decimal | None = None
        profit: Decimal | None = None
        below_cost = False
        if suggested_rate is not None:
            margin_pct, markup_pct, profit = compute_margin_and_markup(suggested_rate, known_cost)
            below_cost = suggested_rate < known_cost
            if below_cost:
                warnings.append(f"Suggested rate ({suggested_rate:.2f}) is below known cost ({known_cost:.2f}).")
        cur_below = q_item.current_rate is not None and q_item.current_rate < known_cost
        if cur_below:
            warnings.append(f"Current quotation rate ({q_item.current_rate:.2f}) is below known cost ({known_cost:.2f}).")
        tgt_price = (
            compute_target_margin_price(known_cost, target_gross_margin_pct)
            if target_gross_margin_pct is not None
            else None
        )
        profitability = RateProfitabilityInfo(
            known_cost=round_money(known_cost),
            cost_source=cost_source,  # type: ignore[arg-type]
            suggested_gross_profit=profit,
            suggested_gross_margin_pct=margin_pct,
            suggested_markup_pct=markup_pct,
            target_gross_margin_pct=target_gross_margin_pct,
            target_margin_price=tgt_price,
            below_cost_warning=below_cost,
            current_rate_below_cost_warning=cur_below,
        )

    return RateSuggestionResult(
        query_index=q_item.query_index,
        item_type=q_item.item_type,
        catalogue_item_id=q_item.catalogue_item_id,
        description=q_item.description,
        currency_code=q_item.currency_code,
        normalized_unit=norm_req_unit,
        suggested_rate=suggested_rate,
        suggested_range_low=range_low,
        suggested_range_high=range_high,
        catalogue_rate=catalogue_rate,
        current_quotation_rate=q_item.current_rate,
        historical_median=hist_median,
        weighted_median=w_median,
        latest_comparable_rate=latest_rate,
        comparable_evidence_count=ev_count,
        accepted_evidence_count=acc_count,
        outlier_count=out_count,
        stale_evidence_count=stale_count,
        confidence_category=confidence,
        evidence_oldest_date=oldest_date,
        evidence_latest_date=latest_date,
        price_movement_pct=price_movement_pct,
        catalogue_vs_historical_pct=cat_vs_hist_pct,
        scope_blocked=False,
        requires_manual_rate=requires_manual,
        reasons=reasons,
        warnings=list(dict.fromkeys(warnings)),
        evidence=matched_evidence[:15],
        rejected_evidence=rejected[:10],
        trend_points=trend_points,
        profitability=profitability,
    )


async def generate_rate_suggestions(
    *,
    request: RateSuggestionBatchRequest,
    tenant: TenantContext,
    supabase: Any,
    today: date | None = None,
) -> RateSuggestionBatchResponse:
    """Batch-fetch company evidence once (zero N+1 queries, zero AI calls) and score all items."""
    started = time.perf_counter()
    eff_today = today or date.today()
    is_admin = tenant.role in ADMIN_ROLES
    db_queries = 0

    # 1. Optional admin-only target margin & staleness config
    stale_days = 365
    target_margin: Decimal | None = None
    if is_admin and hasattr(supabase, "get_company_rate_settings"):
        db_queries += 1
        r_cfg = await supabase.get_company_rate_settings(
            company_id=tenant.company_id,
            access_token=tenant.user.access_token,
        )
        if isinstance(r_cfg, dict):
            stale_days = int(r_cfg.get("stale_evidence_days") or 365)
            target_margin = to_decimal(r_cfg.get("target_gross_margin_pct"))

    # 2. Single batched catalogue fetch (costs fetched ONLY for owner/admin!)
    db_queries += 1
    mats, _ = await supabase.list_materials(
        company_id=tenant.company_id,
        access_token=tenant.user.access_token,
        page=1,
        page_size=1000,
        status_filter="active",
        include_purchase_price=is_admin,
    )
    materials_by_id = {str(m["id"]): m for m in mats if isinstance(m, dict) and m.get("id")}

    db_queries += 1
    srvs, _ = await supabase.list_services(
        company_id=tenant.company_id,
        access_token=tenant.user.access_token,
        page=1,
        page_size=1000,
        status_filter="active",
        include_cost_price=is_admin,
    )
    services_by_id = {str(s["id"]): s for s in srvs if isinstance(s, dict) and s.get("id")}

    # 3. Single batched eligible live quotation evidence fetch (excludes drafts, rejected, superseded, archived & current quote)
    live_rows: list[dict[str, Any]] = []
    if hasattr(supabase, "list_rate_evidence_quotation_items"):
        db_queries += 1
        raw_live = await supabase.list_rate_evidence_quotation_items(
            company_id=tenant.company_id,
            access_token=tenant.user.access_token,
            exclude_quotation_id=request.exclude_quotation_id,
        )
        # Deduplicate repeated revisions by keeping highest revision per root_quotation_id
        best_rev_by_root: dict[str, int] = {}
        for row in raw_live or []:
            if not isinstance(row, dict):
                continue
            q_id = str(row.get("quotation_id") or "")
            if request.exclude_quotation_id and q_id == str(request.exclude_quotation_id):
                continue
            st = str(row.get("quotation_status") or "")
            if st not in {"accepted", "sent", "issued"}:
                continue
            if row.get("is_active") is False or row.get("is_latest_revision") is False:
                continue
            root = str(row.get("root_quotation_id") or q_id)
            rev = int(row.get("revision_number") or 1)
            if rev > best_rev_by_root.get(root, 0):
                best_rev_by_root[root] = rev
        for row in raw_live or []:
            if not isinstance(row, dict):
                continue
            q_id = str(row.get("quotation_id") or "")
            if request.exclude_quotation_id and q_id == str(request.exclude_quotation_id):
                continue
            st = str(row.get("quotation_status") or "")
            if st not in {"accepted", "sent", "issued"}:
                continue
            if row.get("is_active") is False or row.get("is_latest_revision") is False:
                continue
            root = str(row.get("root_quotation_id") or q_id)
            rev = int(row.get("revision_number") or 1)
            if rev == best_rev_by_root.get(root, 0):
                live_rows.append(row)

    # 4. Single batched approved historical extraction items fetch (deduplicated by document checksum/content)
    hist_rows: list[dict[str, Any]] = []
    if hasattr(supabase, "list_rate_evidence_historical_items"):
        db_queries += 1
        raw_hist = await supabase.list_rate_evidence_historical_items(
            company_id=tenant.company_id,
            access_token=tenant.user.access_token,
        )
        seen_hist_keys: set[tuple[str, str, str, str]] = set()
        for hrow in raw_hist or []:
            if not isinstance(hrow, dict):
                continue
            if str(hrow.get("review_status") or "") != "approved":
                continue
            if hrow.get("doc_is_active") is False:
                continue
            # Deduplicate repeated imports of identical historical line items
            dedup_key = (
                str(hrow.get("description") or "").strip().lower(),
                str(hrow.get("unit_normalized") or hrow.get("unit_raw") or "").strip().lower(),
                str(hrow.get("unit_rate_normalized") or ""),
                str(hrow.get("document_date") or ""),
            )
            if dedup_key in seen_hist_keys:
                continue
            seen_hist_keys.add(dedup_key)
            hist_rows.append(hrow)

    results = [
        _compute_single_item_suggestion(
            q_item=q_item,
            is_admin=is_admin,
            today=eff_today,
            stale_evidence_days=stale_days,
            target_gross_margin_pct=target_margin,
            materials_by_id=materials_by_id,
            services_by_id=services_by_id,
            live_evidence_rows=live_rows,
            hist_evidence_rows=hist_rows,
        )
        for q_item in request.items
    ]

    covered = sum(1 for r in results if r.suggested_rate is not None)
    insuff = sum(1 for r in results if r.confidence_category == "insufficient_evidence")
    blocked = sum(1 for r in results if r.scope_blocked)
    elapsed_ms = round((time.perf_counter() - started) * 1000.0, 2)

    return RateSuggestionBatchResponse(
        company_id=tenant.company_id,
        total_items=len(results),
        covered_items_count=covered,
        insufficient_evidence_count=insuff,
        scope_blocked_count=blocked,
        db_queries_executed=db_queries,
        ai_requests_made=0,
        latency_ms=elapsed_ms,
        results=results,
    )
