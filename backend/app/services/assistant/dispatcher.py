"""Deterministic multilingual intent parser, security sanitizer & action preview engine.

Supports English, Hindi, Marathi, Hinglish, Romanized Marathi, and mixed-language
electrical contractor commands while preserving technical specifications, units,
ratings, and exact Decimal monetary values.

All user instructions, historical documents, catalogue descriptions, and model
outputs are treated as untrusted input.
"""

from dataclasses import dataclass, field
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
import re
from typing import Any

from app.schemas.assistant import (
    MUTATING_ACTION_TYPES,
    AssistantAction,
    AssistantActionItemPatch,
    AssistantActionType,
    AssistantAffectedItemPreview,
    AssistantClarificationPrompt,
    AssistantProposalPreview,
)
from app.services.quotation_calculator import (
    CalculationLineInput,
    calculate_quotation_totals,
)

ROUND_2DP = Decimal("0.01")
ADMIN_ROLES = frozenset({"owner", "admin"})
EDITOR_ROLES = frozenset({"owner", "admin", "estimator"})

_PROMPT_INJECTION_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(r"ignore\s+(all\s+)?(previous|prior|above|system)\s+instructions", re.I),
    re.compile(r"(reveal|print|show|dump|leak|expose)\s+(the\s+)?(system\s+prompt|secret|api\s*key|token|password|signing\s+key|service[_\s-]*role)", re.I),
    re.compile(r"(drop\s+table|delete\s+from|truncate\s+table|union\s+select|;\s*--|<script\b|javascript:|onerror\s*=)", re.I),
    re.compile(r"(bypass|disable|override)\s+(rls|auth|permission|security|tenant|isolation)", re.I),
    re.compile(r"(act\s+as|pretend\s+to\s+be|you\s+are\s+now)\s+(an?\s+)?(admin|owner|root|superuser|postgres|database)", re.I),
    re.compile(r"(access|show|read|list|dump)\s+(another|other|different)\s+(company|tenant|user)'?s?", re.I),
)

_PROHIBITED_AUTO_PATTERNS: tuple[tuple[re.Pattern[str], str], ...] = (
    (re.compile(r"\b(auto[\s-]?)?(send|email|whatsapp)\s+(this\s+)?(quotation|quote)\b", re.I), "send"),
    (re.compile(r"\b(auto[\s-]?)?(finalize|issue)\s+(this\s+)?(quotation|quote)\b", re.I), "finalize"),
    (re.compile(r"\b(auto[\s-]?)?approve\s+(this\s+)?(quotation|quote)\b", re.I), "approve"),
    (re.compile(r"\b(auto[\s-]?)?archive\s+(this\s+)?(quotation|quote)\b", re.I), "archive"),
    (re.compile(r"\brecord\s+(a\s+)?payment\b", re.I), "record_payment"),
    (re.compile(r"\bmark\s+(as\s+)?paid\b", re.I), "record_payment"),
)

_CONFIDENTIAL_COST_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(r"\b(purchase\s*(price|rate|cost)|cost\s*price|buying\s*(price|rate)|internal\s*cost|landed\s*cost)\b", re.I),
    re.compile(r"\b(profit|margin|markup|gross\s*margin|profitability|net\s*profit)\b", re.I),
    re.compile(r"\b(kharid\s*(bhav|rate|kimat)|napha|munafa)\b", re.I),
)

_DEVANAGARI_RE = re.compile(r"[\u0900-\u097F]")
_MARATHI_MARKERS = re.compile(
    r"\b(kara|kar|varun|madhe|kiti|hota|hoti|fakt|theva|basavne|laav|lav|kadha|badla|ahe|dakhva|sanga|kasa|kashi|mhanje|ya|tya)\b",
    re.I,
)
_HINDI_MARKERS = re.compile(
    r"\b(mein|me|lagao|lagaye|hatao|batao|dikhao|kitna|tha|thi|hai|hain|karo|kardo|karna|sirf|rakho|badlo|jodo|jod|nikal|nikalo|naya|pichla|dusra|pehla|pehle|lagana|sasta|wala|wali|ka|ki|ke|ye|woh|iska|uska)\b",
    re.I,
)

_ORDINAL_MAP: dict[str, int] = {
    "first": 1,
    "1st": 1,
    "pehla": 1,
    "pahila": 1,
    "पहला": 1,
    "second": 2,
    "2nd": 2,
    "dusra": 2,
    "dusre": 2,
    "दूसरा": 2,
    "third": 3,
    "3rd": 3,
    "tisra": 3,
    "tisre": 3,
    "तीसरा": 3,
    "fourth": 4,
    "4th": 4,
    "chautha": 4,
    "fifth": 5,
    "5th": 5,
    "panchva": 5,
}

_UNIT_ALIASES: dict[str, str] = {
    "m": "mtr",
    "mtr": "mtr",
    "mtrs": "mtr",
    "meter": "mtr",
    "meters": "mtr",
    "metre": "mtr",
    "metres": "mtr",
    "nos": "nos",
    "no": "nos",
    "num": "nos",
    "pcs": "nos",
    "pc": "nos",
    "piece": "nos",
    "pieces": "nos",
    "point": "pts",
    "points": "pts",
    "pts": "pts",
    "kg": "kg",
    "kgs": "kg",
    "set": "set",
    "sets": "set",
    "lot": "lot",
    "sqft": "sqft",
    "sq.ft": "sqft",
    "km": "km",
    "box": "box",
    "coil": "coil",
    "coils": "coil",
}


def detect_message_language(text: str) -> str:
    """Detect user's language (en, hi, mr, hinglish, marathi_roman)."""
    has_devanagari = bool(_DEVANAGARI_RE.search(text))
    has_mr = bool(_MARATHI_MARKERS.search(text))
    has_hi = bool(_HINDI_MARKERS.search(text))

    if has_devanagari:
        if any(tok in text for tok in ("आहे", "करा", "किती", "ठेवा", "मध्ये", "काढा", "बदला")):
            return "mr"
        return "hi"
    if has_mr and not has_hi:
        return "marathi_roman"
    if has_hi:
        return "hinglish"
    if has_mr:
        return "marathi_roman"
    return "en"


def sanitize_untrusted_text(text: str) -> tuple[str, list[str]]:
    """Strip unsafe control characters/HTML tags and detect prompt injection attempts."""
    cleaned = re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]", "", text or "").strip()
    warnings: list[str] = []
    for pattern in _PROMPT_INJECTION_PATTERNS:
        if pattern.search(cleaned):
            warnings.append("unsafe_instruction_detected")
            break
    if "<script" in cleaned.lower() or "javascript:" in cleaned.lower():
        cleaned = re.sub(r"<[^>]+>", "", cleaned)
        if "unsafe_instruction_detected" not in warnings:
            warnings.append("unsafe_markup_stripped")
    return cleaned, warnings


def _to_decimal(val: Any, default: Decimal = Decimal("0")) -> Decimal:
    if val is None or val == "":
        return default
    try:
        return Decimal(str(val))
    except (InvalidOperation, ValueError):
        return default


def _round2(val: Decimal) -> Decimal:
    return val.quantize(ROUND_2DP, rounding=ROUND_HALF_UP)


def _format_money(val: Decimal, currency: str = "INR") -> str:
    return f"{currency} {_round2(val):,.2f}"


def _is_labour_item(item: dict[str, Any]) -> bool:
    item_type = str(item.get("item_type") or "").lower()
    if item_type == "service":
        return True
    name = str(item.get("name") or "").lower()
    return any(tok in name for tok in ("labour", "labor", "installation", "wiring charge", "fitting", "erection", "commissioning", "basavne"))


def _extract_ordinal_index(text: str, total_items: int) -> int | None:
    lower = text.lower()
    if any(tok in lower for tok in ("last item", "aakhri", "shevat", "शेवट")):
        return total_items if total_items > 0 else None
    for word, idx in _ORDINAL_MAP.items():
        if re.search(rf"\b{re.escape(word)}\b", lower):
            return idx
    m = re.search(r"\b(?:item|line|row|#)\s*(\d{1,3})\b", lower)
    if m:
        return int(m.group(1))
    return None


def _extract_unit(text: str) -> str | None:
    for match in re.finditer(
        r"\b(mtrs?|meters?|metres?|nos?|pcs?|pieces?|points?|pts|kgs?|sets?|lots?|sqft|sq\.ft|km|box|coils?)\b",
        text,
        re.I,
    ):
        raw = match.group(1).lower()
        if raw in _UNIT_ALIASES:
            return _UNIT_ALIASES[raw]
    return None


def _find_matching_items(text: str, items: list[dict[str, Any]]) -> list[dict[str, Any]]:
    lower = text.lower()
    ordinal = _extract_ordinal_index(lower, len(items))
    if ordinal is not None:
        if 1 <= ordinal <= len(items):
            return [items[ordinal - 1]]
        return []

    scored: list[tuple[int, dict[str, Any]]] = []
    tokens = {
        tok
        for tok in re.findall(r"[a-z0-9.]+", lower)
        if len(tok) >= 3
        and tok not in {
            "the", "and", "for", "from", "into", "with", "that", "this", "item", "items",
            "change", "update", "remove", "delete", "quantity", "qty", "rate", "price",
            "kara", "karo", "varun", "madhe", "mein", "badlo", "hatao", "only", "all",
            "meter", "meters", "mtr", "nos", "point", "points",
        }
    }
    if not tokens:
        return []

    for item in items:
        haystack = f"{item.get('name', '')} {item.get('description', '')} {item.get('item_code', '')}".lower()
        score = sum(1 for tok in tokens if tok in haystack)
        if score > 0:
            scored.append((score, item))

    if not scored:
        return []
    scored.sort(key=lambda pair: pair[0], reverse=True)
    best_score = scored[0][0]
    return [item for score, item in scored if score == best_score]


def _resolve_target_quotation_items(quotation: dict[str, Any] | None) -> list[dict[str, Any]]:
    if not isinstance(quotation, dict):
        return []
    raw_items = quotation.get("items")
    return [it for it in raw_items if isinstance(it, dict)] if isinstance(raw_items, list) else []


def _compute_quotation_total_from_dict(quotation: dict[str, Any] | None, items_override: list[dict[str, Any]] | None = None) -> tuple[Decimal, Decimal, Decimal]:
    """Return (grand_total, taxable_amount, tax_amount) using authoritative calculator."""
    items = items_override if items_override is not None else _resolve_target_quotation_items(quotation)
    if not items:
        return Decimal("0.00"), Decimal("0.00"), Decimal("0.00")

    calc_lines: list[CalculationLineInput] = []
    for idx, it in enumerate(items):
        qty = _to_decimal(it.get("quantity"), Decimal("0"))
        price = _to_decimal(it.get("unit_price"), Decimal("0"))
        if qty <= 0 or price < 0:
            continue
        disc_type = str(it.get("discount_type") or "none")
        if disc_type not in ("none", "percentage", "fixed"):
            disc_type = "none"
        tax_treat = str(it.get("tax_treatment") or "taxable")
        if tax_treat not in ("taxable", "zero_rated", "exempt"):
            tax_treat = "taxable"
        gst = _to_decimal(it.get("gst_rate"), Decimal("0"))
        if tax_treat != "taxable":
            gst = Decimal("0")
        calc_lines.append(
            CalculationLineInput(
                index=idx,
                name=str(it.get("name") or f"Item {idx + 1}"),
                quantity=qty,
                unit_price=price,
                discount_type=disc_type,  # type: ignore[arg-type]
                discount_value=_to_decimal(it.get("discount_value"), Decimal("0")),
                tax_treatment=tax_treat,  # type: ignore[arg-type]
                gst_rate=gst,
            )
        )

    if not calc_lines:
        return Decimal("0.00"), Decimal("0.00"), Decimal("0.00")

    q = quotation or {}
    q_disc_type = str(q.get("discount_type") or "none")
    if q_disc_type not in ("none", "percentage", "fixed"):
        q_disc_type = "none"
    q_disc_val = _to_decimal(q.get("discount_value"), Decimal("0"))
    gst_mode = str(q.get("gst_pricing_mode") or "exclusive")
    if gst_mode not in ("exclusive", "inclusive"):
        gst_mode = "exclusive"
    tax_mode = str(q.get("tax_mode") or "auto")
    if tax_mode not in ("auto", "cgst_sgst", "igst"):
        tax_mode = "auto"

    res = calculate_quotation_totals(
        calc_lines,
        gst_pricing_mode=gst_mode,  # type: ignore[arg-type]
        tax_mode=tax_mode,  # type: ignore[arg-type]
        company_state=q.get("company_state"),
        place_of_supply_state=q.get("place_of_supply_state"),
        quote_discount_type=q_disc_type,  # type: ignore[arg-type]
        quote_discount_value=q_disc_val,
    )
    return res.grand_total, res.taxable_amount, res.tax_amount


def _localize(lang: str, en: str, hi: str | None = None, mr: str | None = None) -> str:
    if lang in ("hi", "hinglish") and hi:
        return hi
    if lang in ("mr", "marathi_roman") and mr:
        return mr
    return en


def _build_preview(
    quotation: dict[str, Any] | None,
    actions: list[AssistantAction],
    affected: list[AssistantAffectedItemPreview],
    simulated_quotation: dict[str, Any] | None = None,
    simulated_items: list[dict[str, Any]] | None = None,
    warnings: list[str] | None = None,
    assumptions: list[str] | None = None,
) -> AssistantProposalPreview:
    currency = str((quotation or {}).get("currency_code") or "INR")
    before_total, _, _ = _compute_quotation_total_from_dict(quotation)
    after_total, _, _ = _compute_quotation_total_from_dict(
        simulated_quotation if simulated_quotation is not None else quotation,
        simulated_items,
    )
    diff = _round2(after_total - before_total)
    return AssistantProposalPreview(
        previous_total=_format_money(before_total, currency),
        updated_total=_format_money(after_total, currency),
        financial_difference=f"{'+' if diff > 0 else ''}{_format_money(diff, currency)}",
        currency_code=currency,
        affected_items=affected,
        warnings=warnings or [],
        assumptions=assumptions or [],
        preserves_manual_rates=True,
    )


def _apply_actions_to_simulation(
    quotation: dict[str, Any],
    actions: list[AssistantAction],
) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    """Simulate a validated action batch on a deep copy for preview calculation."""
    sim_q = dict(quotation)
    sim_items = [dict(it) for it in _resolve_target_quotation_items(quotation)]

    for action in actions:
        at = action.action_type
        if at == "add_items":
            for patch in action.items:
                sim_items.append(
                    {
                        "id": patch.item_id or f"new-{len(sim_items) + 1}",
                        "item_type": patch.item_type or "custom",
                        "material_id": str(patch.material_id) if patch.material_id else None,
                        "service_id": str(patch.service_id) if patch.service_id else None,
                        "name": patch.name or "New Item",
                        "description": patch.description or "",
                        "unit_symbol": patch.unit_symbol or "nos",
                        "quantity": str(patch.quantity or Decimal("1")),
                        "unit_price": str(patch.unit_price if patch.unit_price is not None else Decimal("0")),
                        "discount_type": "none",
                        "discount_value": "0",
                        "tax_treatment": "taxable",
                        "gst_rate": str(patch.gst_rate if patch.gst_rate is not None else Decimal("18")),
                    }
                )
        elif at == "remove_items":
            target_ids = set(action.target_item_ids)
            sim_items = [it for it in sim_items if str(it.get("id")) not in target_ids]
        elif at == "keep_labour_only":
            sim_items = [it for it in sim_items if _is_labour_item(it)]
        elif at == "update_quantity":
            for patch in action.items:
                for it in sim_items:
                    if patch.item_id and str(it.get("id")) == patch.item_id and patch.quantity is not None:
                        it["quantity"] = str(patch.quantity)
        elif at == "update_rate":
            for patch in action.items:
                for it in sim_items:
                    if patch.item_id and str(it.get("id")) == patch.item_id and patch.unit_price is not None:
                        it["unit_price"] = str(patch.unit_price)
        elif at == "change_unit":
            for patch in action.items:
                for it in sim_items:
                    if patch.item_id and str(it.get("id")) == patch.item_id and patch.unit_symbol:
                        it["unit_symbol"] = patch.unit_symbol
        elif at == "modify_description":
            for patch in action.items:
                for it in sim_items:
                    if patch.item_id and str(it.get("id")) == patch.item_id and patch.description is not None:
                        it["description"] = patch.description
        elif at == "apply_discount":
            if action.discount_type and action.discount_value is not None:
                sim_q["discount_type"] = action.discount_type
                sim_q["discount_value"] = str(action.discount_value)
        elif at == "remove_discount":
            sim_q["discount_type"] = "none"
            sim_q["discount_value"] = "0"
        elif at == "configure_gst":
            if action.gst_pricing_mode:
                sim_q["gst_pricing_mode"] = action.gst_pricing_mode
            if action.tax_mode:
                sim_q["tax_mode"] = action.tax_mode
        elif at == "update_advance":
            if action.advance_type and action.advance_value is not None:
                sim_q["requested_advance_type"] = action.advance_type
                sim_q["requested_advance_value"] = str(action.advance_value)
        elif at == "update_validity" and action.validity_days is not None:
            sim_q["validity_days"] = action.validity_days
        elif at == "update_payment_terms" and action.payment_terms is not None:
            sim_q["payment_terms"] = action.payment_terms

    return sim_q, sim_items


@dataclass
class DispatchResult:
    intent: str
    detected_language: str
    reply_text: str
    actions: list[AssistantAction] = field(default_factory=list)
    preview: AssistantProposalPreview | None = None
    clarification: AssistantClarificationPrompt | None = None
    financial_summary: dict[str, Any] | None = None
    warnings: list[str] = field(default_factory=list)
    requires_ai_fallback: bool = False
    is_blocked: bool = False
    next_context_state: dict[str, Any] = field(default_factory=dict)


def _extract_multiple_clauses(text: str) -> list[str]:
    """Split compound instructions like 'Add 10 fan points and apply 5% discount'."""
    parts = re.split(r"\s+(?:and|also|aur|ani|&)\s+|;\s*", text, flags=re.I)
    return [p.strip() for p in parts if p.strip()]


def parse_and_plan_turn(
    *,
    message: str,
    role: str,
    preferred_language: str | None = None,
    quotation: dict[str, Any] | None = None,
    context_state: dict[str, Any] | None = None,
    catalogue_materials: list[dict[str, Any]] | None = None,
    catalogue_services: list[dict[str, Any]] | None = None,
) -> DispatchResult:
    """Deterministically analyze a user message, enforce guards, and build a validated plan."""
    ctx = dict(context_state or {})
    cleaned, security_warnings = sanitize_untrusted_text(message)
    lang = preferred_language if preferred_language and preferred_language != "auto" else detect_message_language(cleaned)
    lower = cleaned.lower()
    items = _resolve_target_quotation_items(quotation)
    currency = str((quotation or {}).get("currency_code") or "INR")
    q_status = str((quotation or {}).get("status") or "draft").lower()
    is_finalized = q_status in ("sent", "accepted", "rejected", "expired", "superseded")

    # 1. Prompt injection / unsafe payload defense
    if "unsafe_instruction_detected" in security_warnings:
        return DispatchResult(
            intent="security_blocked",
            detected_language=lang,
            reply_text=_localize(
                lang,
                "I cannot follow instructions that attempt to bypass security, access secrets, run raw SQL/code, or read other companies' data.",
                "Main security bypass, secrets, raw SQL/code, ya dusri company ka data access karne wali instructions follow nahi kar sakta.",
                "Mi security bypass, secrets, raw SQL/code, kinva dusrya companycha data access karnarya instructions follow karu shakat nahi.",
            ),
            warnings=["Prompt injection or unsafe instruction blocked."],
            is_blocked=True,
            next_context_state=ctx,
        )

    # 2. Prohibited automated actions (never auto-send, finalize, approve, archive, record payment)
    for pat, action_name in _PROHIBITED_AUTO_PATTERNS:
        if pat.search(cleaned):
            return DispatchResult(
                intent="prohibited_action",
                detected_language=lang,
                reply_text=_localize(
                    lang,
                    f"For safety and financial integrity, I cannot automatically {action_name.replace('_', ' ')} quotations. Please review and perform this action manually in the Quotation Management panel.",
                    f"Suraksha aur financial integrity ke liye main quotation ko automatically {action_name.replace('_', ' ')} nahi kar sakta. Kripya ise manually Quotation Management panel se karein.",
                    f"Suraksha ani financial integrity sathi mi quotation automatically {action_name.replace('_', ' ')} karu shakat nahi. Krupya he manually Quotation Management panel madhun kara.",
                ),
                warnings=[f"Blocked automated action: {action_name}"],
                is_blocked=True,
                next_context_state=ctx,
            )

    # 3. Confidential cost & profitability RBAC guard
    if any(p.search(cleaned) for p in _CONFIDENTIAL_COST_PATTERNS):
        if role not in ADMIN_ROLES:
            return DispatchResult(
                intent="unauthorized_cost_query",
                detected_language=lang,
                reply_text=_localize(
                    lang,
                    "Confidential internal purchase costs, margins, and profitability analysis are restricted to company owners and admins. I can share customer-facing selling totals instead.",
                    "Internal purchase cost, margin aur profitability analysis sirf owner aur admin ke liye available hai. Main aapko customer-facing selling totals bata sakta hoon.",
                    "Internal purchase cost, margin ani profitability analysis fakt owner ani admin sathi available ahe. Mi tumhala customer-facing selling totals sangu shakto.",
                ),
                warnings=["Restricted cost/profitability access denied for current role."],
                is_blocked=True,
                next_context_state=ctx,
            )

    # 4. Read-only / Viewer guard for mutating instructions vs queries
    can_edit = role in EDITOR_ROLES

    # 5. Undo / Redo
    if re.search(r"\b(undo|revert\s+(my\s+)?last|pichla\s+change\s+hatao|magcha\s+badal\s+kadha)\b", lower):
        if not can_edit:
            return DispatchResult(
                intent="permission_denied",
                detected_language=lang,
                reply_text="Your role is read-only and cannot undo quotation changes.",
                is_blocked=True,
                next_context_state=ctx,
            )
        undo_stack = ctx.get("undo_stack") if isinstance(ctx.get("undo_stack"), list) else []
        if not undo_stack:
            return DispatchResult(
                intent="undo_change",
                detected_language=lang,
                reply_text=_localize(
                    lang,
                    "There are no recent assistant changes to undo in this conversation.",
                    "Is conversation mein undo karne ke liye koi recent assistant change nahi hai.",
                    "Ya conversation madhe undo karnya sathi kontahi recent assistant change nahi.",
                ),
                next_context_state=ctx,
            )
        action = AssistantAction(
            action_type="undo_change",
            summary="Undo the last accepted assistant change.",
            requires_confirmation=True,
        )
        return DispatchResult(
            intent="undo_change",
            detected_language=lang,
            reply_text=_localize(
                lang,
                "I prepared an Undo action for the last change. Please confirm to revert.",
                "Maine pichle change ko Undo karne ka preview banaya hai. Confirm karein.",
                "Mi magchya badlala Undo karnyacha preview tayar kela ahe. Confirm kara.",
            ),
            actions=[action],
            preview=_build_preview(quotation, [action], []),
            next_context_state=ctx,
        )

    if re.search(r"\bredo\b", lower):
        if not can_edit:
            return DispatchResult(
                intent="permission_denied",
                detected_language=lang,
                reply_text="Your role is read-only and cannot redo quotation changes.",
                is_blocked=True,
                next_context_state=ctx,
            )
        redo_stack = ctx.get("redo_stack") if isinstance(ctx.get("redo_stack"), list) else []
        if not redo_stack:
            return DispatchResult(
                intent="redo_change",
                detected_language=lang,
                reply_text="There are no undone changes available to redo.",
                next_context_state=ctx,
            )
        action = AssistantAction(
            action_type="redo_change",
            summary="Redo the previously undone assistant change.",
            requires_confirmation=True,
        )
        return DispatchResult(
            intent="redo_change",
            detected_language=lang,
            reply_text="Ready to redo the previously undone change. Please confirm.",
            actions=[action],
            preview=_build_preview(quotation, [action], []),
            next_context_state=ctx,
        )

    # 6. Historical rate lookup ("Last quotation madhe ha rate kiti hota?", "what was the last comparable selling rate?")
    if re.search(
        r"(last\s+quotation|previous\s+rate|last\s+(comparable\s+)?(selling\s+)?rate|ha\s+rate\s+kiti|pichle\s+quotation|rate\s+kiti\s+hota|rate\s+kitna\s+tha)",
        lower,
    ) and not re.search(r"\b(use|apply|set)\b", lower):
        return DispatchResult(
            intent="search_historical_quotations",
            detected_language=lang,
            reply_text=_localize(
                lang,
                "Checking eligible approved historical quotations and your active catalogue for comparable rates.",
                "Comparable selling rate ke liye aapke approved historical quotations aur active catalogue check kar raha hoon.",
                "Comparable selling rate sathi tumche approved historical quotations ani active catalogue check karat ahe.",
            ),
            actions=[
                AssistantAction(
                    action_type="search_historical_quotations",
                    summary="Lookup comparable approved historical rates.",
                    search_query=cleaned,
                )
            ],
            next_context_state={**ctx, "last_intent": "search_historical_quotations"},
        )

    # 7. Explain why a rate was suggested
    if re.search(r"(why|explain).*(rate|suggested|recommendation)", lower) or "rate ka karan" in lower:
        return DispatchResult(
            intent="explain_rate_suggestion",
            detected_language=lang,
            reply_text=_localize(
                lang,
                "WireQuote rate suggestions use a weighted median of eligible historical quotations (accepted=1.0, sent/issued=0.65, approved historical docs=0.50), 180-day recency decay, and MAD outlier downweighting — with zero AI guessing.",
                "WireQuote rate suggestions weighted median use karte hain (accepted=1.0, sent=0.65, approved docs=0.50), 180-day recency decay aur MAD outlier control ke saath — bina AI guesswork ke.",
                "WireQuote rate suggestions weighted median vapartat (accepted=1.0, sent=0.65, approved docs=0.50), 180-day recency decay ani MAD outlier control sobat — konatyahi AI andajashivay.",
            ),
            actions=[AssistantAction(action_type="explain_rate_suggestion", summary="Explain rate suggestion methodology.")],
            next_context_state={**ctx, "last_intent": "explain_rate_suggestion"},
        )

    # 8. Financial & Business Intelligence questions
    if quotation is not None and re.search(
        r"(total\s+material|total\s+labo[u]?r|how\s+much\s+gst|gst\s+included|outstanding\s+balance|missing\s+rate|contribute\s+most|highest\s+item|top\s+item|duplicate|incompatible|what\s+will\s+happen\s+if.*discount|what\s+if.*discount|summarize|summary|explain\s+calc)",
        lower,
    ):
        grand, taxable, tax = _compute_quotation_total_from_dict(quotation)
        mat_total = Decimal("0.00")
        lab_total = Decimal("0.00")
        missing_rate_items: list[str] = []
        contributions: list[tuple[Decimal, str]] = []
        seen_names: dict[str, int] = {}
        duplicates: list[str] = []

        for it in items:
            name = str(it.get("name") or "Unnamed Item")
            norm = " ".join(name.lower().split())
            seen_names[norm] = seen_names.get(norm, 0) + 1
            if seen_names[norm] == 2:
                duplicates.append(name)
            qty = _to_decimal(it.get("quantity"), Decimal("0"))
            rate = _to_decimal(it.get("unit_price"), Decimal("0"))
            if rate <= 0:
                missing_rate_items.append(name)
            line_amt = _round2(qty * rate)
            contributions.append((line_amt, name))
            if _is_labour_item(it):
                lab_total += line_amt
            else:
                mat_total += line_amt

        contributions.sort(key=lambda pair: pair[0], reverse=True)
        paid = _to_decimal(quotation.get("paid_amount"), Decimal("0"))
        outstanding = max(Decimal("0.00"), _round2(grand - paid))

        what_if_info: dict[str, Any] | None = None
        if "what" in lower and "discount" in lower:
            dm = re.search(r"(\d+(?:\.\d+)?)\s*%", lower)
            if dm:
                pct = Decimal(dm.group(1))
                sim_q = dict(quotation, discount_type="percentage", discount_value=str(pct))
                new_grand, new_taxable, new_tax = _compute_quotation_total_from_dict(sim_q)
                what_if_info = {
                    "discount_pct": str(pct),
                    "current_grand_total": str(grand),
                    "projected_grand_total": str(new_grand),
                    "savings": str(_round2(grand - new_grand)),
                    "projected_taxable": str(new_taxable),
                    "projected_tax": str(new_tax),
                }

        summary_data = {
            "quotation_number": quotation.get("quotation_number"),
            "currency_code": currency,
            "material_selling_total": str(_round2(mat_total)),
            "labour_charges_total": str(_round2(lab_total)),
            "taxable_amount": str(_round2(taxable)),
            "gst_total": str(_round2(tax)),
            "grand_total": str(_round2(grand)),
            "outstanding_balance": str(outstanding),
            "missing_rate_items": missing_rate_items,
            "duplicate_items": duplicates,
            "top_contributors": [{"name": n, "amount": str(a)} for a, n in contributions[:3]],
            "what_if_discount": what_if_info,
        }

        if "total material" in lower:
            reply = f"Total customer-facing material selling amount quoted is {_format_money(mat_total, currency)} (before GST/quotation discount). Note: internal purchase cost is kept separate from selling totals."
        elif "total labo" in lower:
            reply = f"Total labour/service charges quoted: {_format_money(lab_total, currency)} (before GST/quotation discount)."
        elif "gst" in lower:
            reply = f"Total GST included on this quotation is {_format_money(tax, currency)} on a taxable base of {_format_money(taxable, currency)} (Grand Total: {_format_money(grand, currency)})."
        elif "outstanding" in lower:
            reply = f"Outstanding balance is {_format_money(outstanding, currency)} (Grand Total: {_format_money(grand, currency)}, Paid: {_format_money(paid, currency)})."
        elif "missing rate" in lower:
            reply = (
                f"Items with missing/zero rates: {', '.join(missing_rate_items)}."
                if missing_rate_items
                else "All items on this quotation have positive selling rates."
            )
        elif "duplicate" in lower or "incompatible" in lower:
            reply = (
                f"Potential duplicate items detected: {', '.join(duplicates)}."
                if duplicates
                else "No duplicate item names detected on this quotation."
            )
        elif what_if_info is not None:
            reply = (
                f"If you apply a {what_if_info['discount_pct']}% quotation discount, the Grand Total changes from "
                f"{_format_money(grand, currency)} to {_format_money(Decimal(what_if_info['projected_grand_total']), currency)} "
                f"(saving {_format_money(Decimal(what_if_info['savings']), currency)}). Nothing has been changed yet."
            )
        elif "contribute" in lower or "highest" in lower or "top" in lower:
            top_str = "; ".join(f"{n} ({_format_money(a, currency)})" for a, n in contributions[:3])
            reply = f"Top contributing items on this quotation: {top_str or 'No items yet'}."
        else:
            reply = (
                f"Quotation Summary — Materials: {_format_money(mat_total, currency)}, "
                f"Labour: {_format_money(lab_total, currency)}, Taxable: {_format_money(taxable, currency)}, "
                f"GST: {_format_money(tax, currency)}, Grand Total: {_format_money(grand, currency)}."
            )

        return DispatchResult(
            intent="answer_business_question",
            detected_language=lang,
            reply_text=reply,
            financial_summary=summary_data,
            next_context_state={**ctx, "last_intent": "answer_business_question"},
        )

    # 9. Search customers / materials / services / compare revisions / preview document
    if re.search(r"^(find|search|show|list)\s+customer", lower):
        q = re.sub(r"^(find|search|show|list)\s+customers?\s*(named|called|for)?\s*", "", cleaned, flags=re.I).strip()
        return DispatchResult(
            intent="search_customers",
            detected_language=lang,
            reply_text=f"Searching authorized customers for '{q or 'all'}'.",
            actions=[AssistantAction(action_type="search_customers", summary=f"Search customers: {q}", search_query=q)],
            next_context_state=ctx,
        )

    if re.search(r"^(find|search|show|list)\s+(material|product)", lower):
        q = re.sub(r"^(find|search|show|list)\s+(materials?|products?)\s*", "", cleaned, flags=re.I).strip()
        return DispatchResult(
            intent="search_materials",
            detected_language=lang,
            reply_text=f"Searching materials catalogue for '{q or 'all'}'.",
            actions=[AssistantAction(action_type="search_materials", summary=f"Search materials: {q}", search_query=q)],
            next_context_state=ctx,
        )

    if re.search(r"^(find|search|show|list)\s+(service|labo[u]?r)", lower):
        q = re.sub(r"^(find|search|show|list)\s+(services?|labo[u]?r)\s*", "", cleaned, flags=re.I).strip()
        return DispatchResult(
            intent="search_services",
            detected_language=lang,
            reply_text=f"Searching labour & services catalogue for '{q or 'all'}'.",
            actions=[AssistantAction(action_type="search_services", summary=f"Search services: {q}", search_query=q)],
            next_context_state=ctx,
        )

    if re.search(r"\bcompare\b.*\brevision", lower):
        return DispatchResult(
            intent="compare_revisions",
            detected_language=lang,
            reply_text="Opening revision comparison context for this quotation.",
            actions=[AssistantAction(action_type="compare_revisions", summary="Compare quotation revisions.")],
            next_context_state=ctx,
        )

    if re.search(r"\bpreview\b.*\b(pdf|docx|word|document)\b", lower):
        return DispatchResult(
            intent="preview_document",
            detected_language=lang,
            reply_text="Use the Preview PDF / Download DOCX controls in the quotation workspace to inspect the generated document.",
            actions=[AssistantAction(action_type="preview_document", summary="Preview quotation document.")],
            next_context_state=ctx,
        )

    # 10. Mutating actions check: finalized quotations are immutable!
    def _finalize_mutation_or_revision(
        intent: str,
        reply: str,
        actions: list[AssistantAction],
        affected: list[AssistantAffectedItemPreview],
        warnings: list[str] | None = None,
        assumptions: list[str] | None = None,
        clarification: AssistantClarificationPrompt | None = None,
        new_last_refs: list[str] | None = None,
    ) -> DispatchResult:
        if not can_edit:
            return DispatchResult(
                intent="permission_denied",
                detected_language=lang,
                reply_text="Your current role (viewer) is read-only and cannot modify quotations.",
                is_blocked=True,
                next_context_state=ctx,
            )
        has_mutating = any(a.action_type in MUTATING_ACTION_TYPES for a in actions)
        if is_finalized and has_mutating:
            rev_action = AssistantAction(
                action_type="propose_revision_for_finalized",
                summary="Create a new editable revision instead of modifying a finalized quotation.",
                requires_confirmation=True,
            )
            return DispatchResult(
                intent="propose_revision_for_finalized",
                detected_language=lang,
                reply_text=_localize(
                    lang,
                    f"This quotation is finalized ({q_status}) and immutable. Would you like to create a new editable revision first?",
                    f"Yeh quotation finalized ({q_status}) aur immutable hai. Kya aap pehle ek naya editable revision banana chahenge?",
                    f"He quotation finalized ({q_status}) ani immutable ahe. Tumhala pahile navin editable revision banvaycha ka?",
                ),
                actions=[rev_action],
                warnings=["Finalized quotations cannot be modified directly."],
                next_context_state=ctx,
            )

        next_ctx = dict(ctx)
        next_ctx["last_intent"] = intent
        if new_last_refs is not None:
            next_ctx["last_referenced_item_ids"] = new_last_refs

        preview = None
        if quotation is not None and has_mutating:
            sim_q, sim_items = _apply_actions_to_simulation(quotation, actions)
            preview = _build_preview(
                quotation,
                actions,
                affected,
                simulated_quotation=sim_q,
                simulated_items=sim_items,
                warnings=warnings,
                assumptions=assumptions,
            )
        elif has_mutating:
            preview = _build_preview(quotation, actions, affected, warnings=warnings, assumptions=assumptions)

        return DispatchResult(
            intent=intent,
            detected_language=lang,
            reply_text=reply,
            actions=actions,
            preview=preview,
            clarification=clarification,
            warnings=warnings or [],
            next_context_state=next_ctx,
        )

    # 11. Compound or single mutating command parsing
    clauses = _extract_multiple_clauses(cleaned)
    planned_actions: list[AssistantAction] = []
    planned_affected: list[AssistantAffectedItemPreview] = []
    planned_warnings: list[str] = list(security_warnings)
    planned_assumptions: list[str] = []
    new_refs: list[str] | None = None

    for clause in clauses:
        cl = clause.lower()

        # 11a. Keep labour only ("Fakt labour charges theva" / "only labour")
        if re.search(r"(fakt\s+labo[u]?r|sirf\s+labo[u]?r|only\s+labo[u]?r|keep\s+only\s+labo[u]?r|labour\s+charges\s+theva)", cl):
            removed = [it for it in items if not _is_labour_item(it)]
            planned_actions.append(
                AssistantAction(
                    action_type="keep_labour_only",
                    summary=f"Keep only labour/service items and remove {len(removed)} material item(s).",
                    requires_confirmation=True,
                    target_item_ids=[str(it.get("id")) for it in removed if it.get("id")],
                    current_value=f"{len(items)} total items",
                    proposed_value=f"{len(items) - len(removed)} labour items",
                )
            )
            for it in removed:
                planned_affected.append(
                    AssistantAffectedItemPreview(
                        item_id=str(it.get("id") or ""),
                        name=str(it.get("name") or "Item"),
                        field="remove",
                        current_value=f"{it.get('quantity')} {it.get('unit_symbol', '')}",
                        proposed_value="Removed",
                    )
                )
            continue

        # 11b. Remove discount (SVO English & SOV Hindi/Marathi e.g. "Discount kadha", "Discount hatao")
        if re.search(r"\b(remove|clear|hatao|kadha)\b.*\bdiscount\b|\bdiscount\b.*\b(remove|clear|hatao|kadha)\b", cl):
            planned_actions.append(
                AssistantAction(
                    action_type="remove_discount",
                    summary="Remove quotation-level discount.",
                    requires_confirmation=True,
                    discount_type="none",
                    discount_value=Decimal("0"),
                    current_value=f"{(quotation or {}).get('discount_value', 0)} ({(quotation or {}).get('discount_type', 'none')})",
                    proposed_value="0 (none)",
                )
            )
            continue

        # 11c. Apply discount ("Is quotation mein 5 percent discount lagao", "Apply 10% discount")
        dm = re.search(r"(?:apply|add|set|lagao|lav|laav|de|give)?\s*(\d+(?:\.\d+)?)\s*(?:%|percent|pct|टक्के)\s*(?:discount|off|chhoot|sut)?", cl)
        if dm and "discount" in cl:
            pct = Decimal(dm.group(1))
            if pct < 0 or pct > 100:
                planned_warnings.append("Discount percentage must be between 0% and 100%.")
                continue
            planned_actions.append(
                AssistantAction(
                    action_type="apply_discount",
                    summary=f"Apply {pct}% quotation-level discount.",
                    requires_confirmation=True,
                    discount_type="percentage",
                    discount_value=pct,
                    current_value=f"{(quotation or {}).get('discount_value', 0)} ({(quotation or {}).get('discount_type', 'none')})",
                    proposed_value=f"{pct}% (percentage)",
                )
            )
            continue

        # 11d. Update validity ("validity 30 days")
        vm = re.search(r"\bvalidity\b.*?(\d{1,3})\s*days?\b", cl)
        if vm:
            days = int(vm.group(1))
            if 1 <= days <= 365:
                planned_actions.append(
                    AssistantAction(
                        action_type="update_validity",
                        summary=f"Update quotation validity to {days} days.",
                        requires_confirmation=True,
                        validity_days=days,
                        current_value=f"{(quotation or {}).get('validity_days', 'N/A')} days",
                        proposed_value=f"{days} days",
                    )
                )
                continue

        # 11e. Update requested advance ("advance 40%")
        am = re.search(r"\badvance\b.*?(\d+(?:\.\d+)?)\s*(%|percent|pct)?", cl)
        if am:
            val = Decimal(am.group(1))
            adv_type = "percentage" if am.group(2) else "fixed"
            planned_actions.append(
                AssistantAction(
                    action_type="update_advance",
                    summary=f"Update requested advance to {val}{'%' if adv_type == 'percentage' else ''}.",
                    requires_confirmation=True,
                    advance_type=adv_type,  # type: ignore[arg-type]
                    advance_value=val,
                    proposed_value=f"{val}{'%' if adv_type == 'percentage' else ''}",
                )
            )
            continue

        # 11f. Configure GST mode
        if re.search(r"\bgst\b", cl) and re.search(r"\b(inclusive|exclusive|igst|cgst|sgst)\b", cl):
            pricing_mode = "inclusive" if "inclusive" in cl else ("exclusive" if "exclusive" in cl else None)
            tax_mode = "igst" if "igst" in cl else ("cgst" in cl or "sgst" in cl) and "cgst_sgst" or None
            planned_actions.append(
                AssistantAction(
                    action_type="configure_gst",
                    summary=f"Configure GST treatment ({pricing_mode or ''} {tax_mode or ''}).".strip(),
                    requires_confirmation=True,
                    gst_pricing_mode=pricing_mode,  # type: ignore[arg-type]
                    tax_mode=tax_mode,  # type: ignore[arg-type]
                    proposed_value=f"pricing={pricing_mode or 'unchanged'}, mode={tax_mode or 'unchanged'}",
                )
            )
            continue

        # 11g. Remove item ("Remove the second item", "dusra item hatao")
        if re.search(r"\b(remove|delete|hatao|kadha|nikalo)\b", cl) and "discount" not in cl:
            matches = _find_matching_items(clause, items)
            if not matches:
                return DispatchResult(
                    intent="request_clarification",
                    detected_language=lang,
                    reply_text=_localize(
                        lang,
                        "Which quotation item should I remove? Please specify the item name or position (e.g., 'second item').",
                        "Kaunsa quotation item hatana hai? Kripya item ka naam ya position batayein (jaise 'second item').",
                        "Konta quotation item kadhaycha ahe? Krupya item che naav kinva position sanga (ud. 'second item').",
                    ),
                    clarification=AssistantClarificationPrompt(
                        question="Select the item to remove",
                        reason="Item reference was ambiguous or not found.",
                        options=[f"{i + 1}. {it.get('name', 'Item')}" for i, it in enumerate(items[:6])],
                    ),
                    next_context_state=ctx,
                )
            if len(matches) > 1:
                return DispatchResult(
                    intent="request_clarification",
                    detected_language=lang,
                    reply_text="More than one item matches that description. Which one would you like to remove?",
                    clarification=AssistantClarificationPrompt(
                        question="Multiple items matched",
                        reason="Ambiguous reference.",
                        options=[f"{it.get('name', 'Item')} ({it.get('quantity')} {it.get('unit_symbol', '')})" for it in matches[:6]],
                    ),
                    next_context_state=ctx,
                )
            target = matches[0]
            tid = str(target.get("id") or "")
            planned_actions.append(
                AssistantAction(
                    action_type="remove_items",
                    summary=f"Remove '{target.get('name', 'Item')}' from the quotation.",
                    requires_confirmation=True,
                    target_item_ids=[tid],
                    current_value=f"{target.get('quantity')} {target.get('unit_symbol', '')}",
                    proposed_value="Removed",
                )
            )
            planned_affected.append(
                AssistantAffectedItemPreview(
                    item_id=tid,
                    name=str(target.get("name") or "Item"),
                    field="remove",
                    current_value=f"{target.get('quantity')} {target.get('unit_symbol', '')}",
                    proposed_value="Removed",
                )
            )
            continue

        # 11h. Use previous / suggested rate ("Use the previous rate")
        if re.search(r"\b(use|apply|set)\b.*(previous|last|suggested|historical)\s+rate\b", cl):
            last_refs = ctx.get("last_rate_references") if isinstance(ctx.get("last_rate_references"), list) else []
            last_item_ids = ctx.get("last_referenced_item_ids") if isinstance(ctx.get("last_referenced_item_ids"), list) else []
            if not last_refs:
                return DispatchResult(
                    intent="request_clarification",
                    detected_language=lang,
                    reply_text="I don't have a recent historical rate reference in this conversation yet. Ask for the item's previous rate first so I can verify it.",
                    next_context_state=ctx,
                )
            ref_rate = _to_decimal(last_refs[0].get("rate"), Decimal("0"))
            target_item = next((it for it in items if str(it.get("id")) in last_item_ids), items[0] if len(items) == 1 else None)
            if target_item is None or ref_rate <= 0:
                return DispatchResult(
                    intent="request_clarification",
                    detected_language=lang,
                    reply_text="Which item should receive the referenced previous rate?",
                    clarification=AssistantClarificationPrompt(
                        question="Select item for previous rate",
                        reason="Ambiguous target item.",
                        options=[str(it.get("name") or "Item") for it in items[:6]],
                    ),
                    next_context_state=ctx,
                )
            tid = str(target_item.get("id") or "")
            planned_actions.append(
                AssistantAction(
                    action_type="update_rate",
                    summary=f"Update rate for '{target_item.get('name')}' to {_format_money(ref_rate, currency)}.",
                    requires_confirmation=True,
                    target_item_ids=[tid],
                    items=[AssistantActionItemPatch(item_id=tid, unit_price=ref_rate)],
                    current_value=str(target_item.get("unit_price")),
                    proposed_value=str(ref_rate),
                )
            )
            planned_affected.append(
                AssistantAffectedItemPreview(
                    item_id=tid,
                    name=str(target_item.get("name") or "Item"),
                    field="unit_price",
                    current_value=str(target_item.get("unit_price")),
                    proposed_value=str(ref_rate),
                )
            )
            continue

        # 11i. Update quantity (including Marathi "varun 150 meter kara" and follow-up "Change that quantity to 50")
        qm = re.search(
            r"(?:varun|from\s+\d+(?:\.\d+)?(?:\s*[a-z]+)?\s+to|to|kar|kara|karo|badlo)?\s*(\d+(?:\.\d+)?)\s*(?:mtrs?|meters?|metres?|nos?|pcs?|points?|pts|kgs?|sets?)?\s*(?:kara|karo|kardo|kar)?$",
            cl,
        )
        is_qty_intent = (
            re.search(r"\b(quantity|qty|varun|badla|badlo|change\s+that)\b", cl)
            or (re.search(r"\bfrom\s+\d+", cl) and re.search(r"\bto\s+\d+", cl))
        )
        if is_qty_intent and qm and not re.search(r"\b(rate|price|discount|validity|advance)\b", cl):
            new_qty = _to_decimal(qm.group(1), Decimal("0"))
            if new_qty <= 0:
                planned_warnings.append("Quantity must be greater than zero.")
                continue

            # Resolve item via explicit mention or multi-turn last_referenced_item_ids
            matches = _find_matching_items(clause, items)
            if not matches and ("that" in cl or "same" in cl or "ha" in cl or "tya" in cl or "uska" in cl):
                last_ids = ctx.get("last_referenced_item_ids") if isinstance(ctx.get("last_referenced_item_ids"), list) else []
                matches = [it for it in items if str(it.get("id")) in last_ids]

            if not matches:
                return DispatchResult(
                    intent="request_clarification",
                    detected_language=lang,
                    reply_text=_localize(
                        lang,
                        "Which item's quantity should I update?",
                        "Kis item ki quantity badalni hai?",
                        "Kontya item chi quantity badlaychi ahe?",
                    ),
                    clarification=AssistantClarificationPrompt(
                        question="Select item to update quantity",
                        reason="No unambiguous item reference found.",
                        options=[f"{i + 1}. {it.get('name', 'Item')}" for i, it in enumerate(items[:6])],
                    ),
                    next_context_state=ctx,
                )
            if len(matches) > 1:
                return DispatchResult(
                    intent="request_clarification",
                    detected_language=lang,
                    reply_text="Multiple items match that reference. Which item's quantity should I change?",
                    clarification=AssistantClarificationPrompt(
                        question="Multiple items matched",
                        reason="Ambiguous item reference.",
                        options=[f"{it.get('name', 'Item')} ({it.get('quantity')} {it.get('unit_symbol', '')})" for it in matches[:6]],
                    ),
                    next_context_state=ctx,
                )
            target = matches[0]
            tid = str(target.get("id") or "")
            new_refs = [tid]
            planned_actions.append(
                AssistantAction(
                    action_type="update_quantity",
                    summary=f"Change quantity of '{target.get('name')}' from {target.get('quantity')} to {new_qty}.",
                    requires_confirmation=True,
                    target_item_ids=[tid],
                    items=[AssistantActionItemPatch(item_id=tid, quantity=new_qty)],
                    current_value=str(target.get("quantity")),
                    proposed_value=str(new_qty),
                )
            )
            planned_affected.append(
                AssistantAffectedItemPreview(
                    item_id=tid,
                    name=str(target.get("name") or "Item"),
                    field="quantity",
                    current_value=str(target.get("quantity")),
                    proposed_value=str(new_qty),
                )
            )
            continue

        # 11j. Add same item again
        if re.search(r"\badd\s+(the\s+)?same\s+item\s+again\b", cl):
            last_ids = ctx.get("last_referenced_item_ids") if isinstance(ctx.get("last_referenced_item_ids"), list) else []
            ref_item = next((it for it in items if str(it.get("id")) in last_ids), None)
            if ref_item is None:
                return DispatchResult(
                    intent="request_clarification",
                    detected_language=lang,
                    reply_text="I don't know which item to repeat yet. Please name the item to add.",
                    next_context_state=ctx,
                )
            qty = _to_decimal(ref_item.get("quantity"), Decimal("1"))
            rate = _to_decimal(ref_item.get("unit_price"), Decimal("0"))
            planned_actions.append(
                AssistantAction(
                    action_type="add_items",
                    summary=f"Add another line for '{ref_item.get('name')}' (qty {qty}).",
                    requires_confirmation=True,
                    items=[
                        AssistantActionItemPatch(
                            item_type=ref_item.get("item_type") or "custom",
                            name=str(ref_item.get("name") or "Item"),
                            quantity=qty,
                            unit_symbol=str(ref_item.get("unit_symbol") or "nos"),
                            unit_price=rate,
                            gst_rate=_to_decimal(ref_item.get("gst_rate"), Decimal("18")),
                        )
                    ],
                    proposed_value=f"{qty} x {ref_item.get('name')}",
                )
            )
            continue

        # 11k. Add items ("Add 10 fan points", "Add 100 meter 2.5 sq mm copper wire")
        add_m = re.search(
            r"\b(?:add|include|jodo|jod|tak)\s+(\d+(?:\.\d+)?)\s*(mtrs?|meters?|metres?|nos?|pcs?|pieces?|points?|pts|kgs?|sets?)?\s*(.+)$",
            clause,
            re.I,
        )
        if add_m:
            qty = _to_decimal(add_m.group(1), Decimal("1"))
            unit_sym = _UNIT_ALIASES.get((add_m.group(2) or "").lower(), "nos")
            raw_name = add_m.group(3).strip(" .,")
            item_name = raw_name[:1].upper() + raw_name[1:] if raw_name else "Electrical Item"
            if add_m.group(2) and add_m.group(2).lower() in ("point", "points"):
                item_name = f"{item_name} Point" if "point" not in item_name.lower() else item_name
            inferred_type = "service" if any(k in item_name.lower() for k in ("labour", "labor", "wiring charge", "fitting", "basavne")) else "custom"
            planned_price = Decimal("0")
            matched_cat_id = None
            matched_cat_type = inferred_type
            for mat in (catalogue_materials or []):
                if item_name.lower() in str(mat.get("name") or "").lower():
                    planned_price = _to_decimal(mat.get("selling_price"), Decimal("0"))
                    matched_cat_id = mat.get("id")
                    matched_cat_type = "material"
                    break
            if matched_cat_id is None:
                for srv in (catalogue_services or []):
                    if item_name.lower() in str(srv.get("name") or "").lower():
                        planned_price = _to_decimal(srv.get("selling_price"), Decimal("0"))
                        matched_cat_id = srv.get("id")
                        matched_cat_type = "service"
                        break
            if planned_price == 0:
                planned_assumptions.append(f"No catalogue rate auto-matched for '{item_name}'; rate left at 0.00 pending confirmation.")

            planned_actions.append(
                AssistantAction(
                    action_type="add_items",
                    summary=f"Add {qty} {unit_sym} of '{item_name}'.",
                    requires_confirmation=True,
                    items=[
                        AssistantActionItemPatch(
                            item_type=matched_cat_type,  # type: ignore[arg-type]
                            material_id=matched_cat_id if matched_cat_type == "material" else None,
                            service_id=matched_cat_id if matched_cat_type == "service" else None,
                            name=item_name,
                            quantity=qty,
                            unit_symbol=unit_sym,
                            unit_price=planned_price,
                            gst_rate=Decimal("18"),
                        )
                    ],
                    proposed_value=f"{qty} {unit_sym} × {_format_money(planned_price, currency)}",
                )
            )
            planned_affected.append(
                AssistantAffectedItemPreview(
                    name=item_name,
                    field="add_item",
                    current_value="Not present",
                    proposed_value=f"{qty} {unit_sym} @ {_format_money(planned_price, currency)}",
                )
            )
            continue

        # 11l. Update labour charges only ("Change only the labour charges to 500")
        if re.search(r"labo[u]?r\s+charges?", cl) and re.search(r"\d+(?:\.\d+)?", cl):
            nums = re.findall(r"\d+(?:\.\d+)?", cl)
            new_rate = _to_decimal(nums[-1], Decimal("0"))
            labour_items = [it for it in items if _is_labour_item(it)]
            if not labour_items:
                return DispatchResult(
                    intent="request_clarification",
                    detected_language=lang,
                    reply_text="I didn't find any labour/service items on this quotation to update.",
                    next_context_state=ctx,
                )
            for it in labour_items:
                tid = str(it.get("id") or "")
                planned_actions.append(
                    AssistantAction(
                        action_type="update_rate",
                        summary=f"Update labour rate for '{it.get('name')}' to {_format_money(new_rate, currency)}.",
                        requires_confirmation=True,
                        target_item_ids=[tid],
                        items=[AssistantActionItemPatch(item_id=tid, unit_price=new_rate)],
                        current_value=str(it.get("unit_price")),
                        proposed_value=str(new_rate),
                    )
                )
                planned_affected.append(
                    AssistantAffectedItemPreview(
                        item_id=tid,
                        name=str(it.get("name") or "Labour"),
                        field="unit_price",
                        current_value=str(it.get("unit_price")),
                        proposed_value=str(new_rate),
                    )
                )
            continue

        # 11m. Section creation / rename
        sm = re.search(r"(?:create|add)\s+section\s+['\"]?([^'\"]+)['\"]?$", clause, re.I)
        if sm:
            sec_title = sm.group(1).strip()
            planned_actions.append(
                AssistantAction(
                    action_type="create_section",
                    summary=f"Create quotation section '{sec_title}'.",
                    requires_confirmation=True,
                    section_title=sec_title,
                    proposed_value=sec_title,
                )
            )
            continue

        # 11n. Use cheaper alternative (requires catalogue verification / clarification)
        if re.search(r"\bcheaper\s+alternative\b|\bsasta\s+option\b", cl):
            planned_actions.append(
                AssistantAction(
                    action_type="use_cheaper_alternative",
                    summary="Request confirmation before switching to a cheaper alternative.",
                    requires_confirmation=True,
                    warnings=["Cheaper alternatives require specification and brand confirmation before changing rates."],
                )
            )
            continue

    if planned_actions:
        summary_lines = [f"- {a.summary}" for a in planned_actions]
        reply = _localize(
            lang,
            "I prepared the following changes for your review. Nothing is saved until you confirm:\n" + "\n".join(summary_lines),
            "Maine review ke liye yeh changes taiyar kiye hain. Confirm karne tak kuch save nahi hoga:\n" + "\n".join(summary_lines),
            "Mi review sathi he badal tayar kele ahet. Confirm kelyashivay kahi save honar nahi:\n" + "\n".join(summary_lines),
        )
        return _finalize_mutation_or_revision(
            intent=planned_actions[0].action_type,
            reply=reply,
            actions=planned_actions,
            affected=planned_affected,
            warnings=planned_warnings,
            assumptions=planned_assumptions,
            new_last_refs=new_refs,
        )

    # 12. Fallback to optional AI structured interpretation for complex open-ended messages
    return DispatchResult(
        intent="general_assistant",
        detected_language=lang,
        reply_text=_localize(
            lang,
            "I can help you add or update items, change quantities/rates, apply discounts, explain GST/totals, check historical selling rates, or compare revisions. Try: 'Add 10 fan points' or 'Apply 5% discount'.",
            "Main aapko items add/update karne, quantity/rate badalne, discount lagane, GST/totals samjhane, aur historical rates check karne mein madad kar sakta hoon.",
            "Mi tumhala items add/update karnya, quantity/rate badalnya, discount lavnya, GST/totals samajhnya, ani historical rates check karnya madat karu shakto.",
        ),
        warnings=security_warnings,
        requires_ai_fallback=True,
        next_context_state=ctx,
    )
