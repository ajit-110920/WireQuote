"""Orchestrator for WireQuote Conversational AI Assistant (Milestone 4.6).

Executes deterministic multilingual intent parsing first (zero wasted AI calls),
enriches historical rate lookup questions using authorized Milestone 4.5 evidence,
and optionally invokes ReliableAIExecutor structured Gemini interpretation only
when AI is enabled, configured, and requested for open-ended queries.
"""

from decimal import Decimal
import time
from typing import Any, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from app.core.config import Settings
from app.core.tenant import TenantContext
from app.schemas.assistant import (
    MUTATING_ACTION_TYPES,
    AssistantAction,
    AssistantActionItemPatch,
    AssistantAffectedItemPreview,
    AssistantClarificationPrompt,
    AssistantReferenceCard,
    OrchestrationMode,
)
from app.services.ai.base import AIProvider
from app.services.ai.executor import ReliableAIExecutor
from app.services.ai.models import AIError, AITextRequest
from app.services.assistant.dispatcher import (
    EDITOR_ROLES,
    DispatchResult,
    _apply_actions_to_simulation,
    _build_preview,
    parse_and_plan_turn,
    sanitize_untrusted_text,
)
from app.services.assistant.executor import FINALIZED_STATUSES
from app.services.supabase_rest import SupabaseRestClient

MAX_CONTEXT_MESSAGES = 8
MAX_CONTEXT_CHARS = 3500
MAX_AI_PROPOSED_ACTIONS = 10

_ALLOWED_AI_ACTION_TYPES = frozenset(
    {
        "add_items",
        "remove_items",
        "update_quantity",
        "update_rate",
        "apply_discount",
        "remove_discount",
        "update_advance",
        "update_validity",
        "update_payment_terms",
        "configure_gst",
    }
)


class _StructuredProposedAction(BaseModel):
    """Typed, individually validated action emitted by structured AI output."""

    model_config = ConfigDict(extra="forbid")

    action_type: str = Field(max_length=64)
    summary: str | None = Field(default=None, max_length=240)
    # Item fields (add_items, update_quantity, update_rate, remove_items)
    item_id: str | None = Field(default=None, max_length=120)
    item_name: str | None = Field(default=None, max_length=200)
    item_type: Literal["material", "service", "custom"] | None = None
    quantity: Decimal | None = None
    unit: str | None = Field(default=None, max_length=24)
    unit_price: Decimal | None = None
    gst_rate: Decimal | None = None
    section_title: str | None = Field(default=None, max_length=160)
    # Discount fields (apply_discount, remove_discount)
    discount_type: Literal["none", "percentage", "fixed"] | None = None
    discount_value: Decimal | None = None
    # Advance fields (update_advance)
    advance_type: Literal["none", "percentage", "fixed"] | None = None
    advance_value: Decimal | None = None
    # Commercial / GST fields (update_validity, update_payment_terms, configure_gst)
    validity_days: int | None = None
    payment_terms: str | None = Field(default=None, max_length=1000)
    gst_pricing_mode: Literal["exclusive", "inclusive"] | None = None
    tax_mode: Literal["auto", "cgst_sgst", "igst"] | None = None


class _StructuredIntentInterpretation(BaseModel):
    """Strict JSON schema returned by Gemini supporting single or compound actions."""

    model_config = ConfigDict(extra="forbid")

    intent: str = Field(max_length=64)
    reply: str = Field(max_length=1200)
    clarification_question: str | None = Field(default=None, max_length=400)
    clarification_options: list[str] = Field(default_factory=list, max_length=6)
    proposed_actions: list[_StructuredProposedAction] = Field(
        default_factory=list,
        max_length=MAX_AI_PROPOSED_ACTIONS,
    )
    # Backward-compatible legacy single-item fields (mapped to add_items if proposed_actions is empty)
    proposed_item_name: str | None = Field(default=None, max_length=200)
    proposed_quantity: Decimal | None = Field(default=None, gt=0)
    proposed_unit: str | None = Field(default=None, max_length=24)


def _match_quotation_item(
    quotation: dict[str, Any] | None,
    *,
    item_id: str | None,
    item_name: str | None,
) -> tuple[dict[str, Any] | None, bool]:
    """Resolve a target quotation item by ID or fuzzy name; returns (match, is_ambiguous)."""
    if not isinstance(quotation, dict):
        return None, False
    items = [it for it in (quotation.get("items") or []) if isinstance(it, dict)]
    if not items:
        return None, False
    if item_id:
        exact = next((it for it in items if str(it.get("id") or "") == item_id), None)
        if exact is not None:
            return exact, False
    if item_name:
        needle = item_name.strip().lower()
        exact_name = [it for it in items if str(it.get("name") or "").strip().lower() == needle]
        if len(exact_name) == 1:
            return exact_name[0], False
        if len(exact_name) > 1:
            return None, True
        tokens = [t for t in needle.split() if len(t) >= 2]
        if tokens:
            partial = [
                it for it in items
                if all(t in str(it.get("name") or "").lower() for t in tokens)
            ]
            if len(partial) == 1:
                return partial[0], False
            if len(partial) > 1:
                return None, True
            any_tok = [
                it for it in items
                if any(t in str(it.get("name") or "").lower() for t in tokens)
            ]
            if len(any_tok) == 1:
                return any_tok[0], False
            if len(any_tok) > 1:
                return None, True
    return None, False


def _validate_structured_actions(
    parsed: _StructuredIntentInterpretation,
    *,
    role: str,
    quotation: dict[str, Any] | None,
) -> tuple[list[AssistantAction], list[AssistantAffectedItemPreview], list[str], list[str], AssistantClarificationPrompt | None]:
    """Validate every structured AI proposed action independently without silent drops.

    Never executes financial changes from free-text reply. Enforces allowlist,
    RBAC, finalized-quotation immutability, manual rate preservation, and
    completeness checks.
    """
    candidates = list(parsed.proposed_actions)
    if not candidates and parsed.proposed_item_name and parsed.proposed_quantity is not None:
        candidates.append(
            _StructuredProposedAction(
                action_type="add_items",
                item_name=parsed.proposed_item_name,
                quantity=parsed.proposed_quantity,
                unit=parsed.proposed_unit,
            )
        )

    validated: list[AssistantAction] = []
    affected: list[AssistantAffectedItemPreview] = []
    warnings: list[str] = []
    assumptions: list[str] = []
    clarification_reasons: list[str] = []
    is_finalized = (
        isinstance(quotation, dict)
        and str(quotation.get("status") or "").lower() in FINALIZED_STATUSES
    )
    can_edit = role in EDITOR_ROLES
    currency = str((quotation or {}).get("currency_code") or "INR")

    for idx, raw in enumerate(candidates, start=1):
        at = (raw.action_type or "").strip().lower()
        if at not in _ALLOWED_AI_ACTION_TYPES:
            warnings.append(
                f"Rejected unauthorized or unsupported action #{idx} ('{raw.action_type}'). Only allowlisted draft actions are permitted."
            )
            clarification_reasons.append(f"Action '{raw.action_type}' is not allowed or supported.")
            continue

        if at in MUTATING_ACTION_TYPES and not can_edit:
            warnings.append(
                f"Action #{idx} ('{at}') blocked: role '{role}' does not have permission to modify quotations."
            )
            clarification_reasons.append("You do not have permission to apply quotation changes.")
            continue

        if at in MUTATING_ACTION_TYPES and is_finalized:
            warnings.append(
                f"Action #{idx} ('{at}') blocked: finalized quotations are immutable. Create a new revision first."
            )
            clarification_reasons.append("This quotation is finalized and cannot be edited directly.")
            continue

        if at == "add_items":
            if not raw.item_name or not raw.item_name.strip():
                warnings.append(f"Action #{idx} (add_items) is incomplete: item name is missing.")
                clarification_reasons.append("Please specify the item name to add.")
                continue
            if raw.quantity is None or raw.quantity <= 0:
                warnings.append(f"Action #{idx} (add_items for '{raw.item_name}') is incomplete: quantity must be greater than 0.")
                clarification_reasons.append(f"Please confirm the quantity for '{raw.item_name}'.")
                continue
            if raw.unit_price is not None and raw.unit_price < 0:
                warnings.append(f"Action #{idx} (add_items for '{raw.item_name}') rejected: unit price cannot be negative.")
                clarification_reasons.append(f"Please enter a valid non-negative rate for '{raw.item_name}'.")
                continue
            if raw.gst_rate is not None and not (Decimal("0") <= raw.gst_rate <= Decimal("28")):
                warnings.append(f"Action #{idx} (add_items for '{raw.item_name}') rejected: GST rate must be between 0 and 28%.")
                clarification_reasons.append(f"Please confirm a valid GST rate (0–28%) for '{raw.item_name}'.")
                continue
            unit_sym = (raw.unit or "nos").strip() or "nos"
            effective_price = raw.unit_price if raw.unit_price is not None else Decimal("0")
            effective_gst = raw.gst_rate if raw.gst_rate is not None else Decimal("18")
            if raw.unit_price is None:
                msg = f"Rate for '{raw.item_name}' was not provided; left at 0.00 pending your confirmation."
                assumptions.append(msg)
                warnings.append(f"Action #{idx} (add_items for '{raw.item_name}') needs pricing confirmation before saving.")
                clarification_reasons.append(f"What unit selling rate ({currency}/{unit_sym}) should be used for '{raw.item_name}'?")
            validated.append(
                AssistantAction(
                    action_type="add_items",
                    summary=raw.summary or f"Add {raw.quantity} {unit_sym} of '{raw.item_name.strip()}'.",
                    requires_confirmation=True,
                    items=[
                        AssistantActionItemPatch(
                            item_type=raw.item_type or "custom",
                            name=raw.item_name.strip(),
                            quantity=raw.quantity,
                            unit_symbol=unit_sym,
                            unit_price=effective_price,
                            gst_rate=effective_gst,
                            section_title=raw.section_title,
                        )
                    ],
                )
            )
            affected.append(
                AssistantAffectedItemPreview(
                    name=raw.item_name.strip(),
                    field="add_item",
                    current_value="Not present",
                    proposed_value=f"{raw.quantity} {unit_sym} @ {effective_price:.2f}",
                )
            )
        elif at == "update_quantity":
            if raw.quantity is None or raw.quantity <= 0:
                warnings.append(f"Action #{idx} (update_quantity) is incomplete: quantity must be greater than 0.")
                clarification_reasons.append("Please specify a valid positive quantity.")
                continue
            matched, ambiguous = _match_quotation_item(quotation, item_id=raw.item_id, item_name=raw.item_name)
            if ambiguous:
                warnings.append(f"Action #{idx} (update_quantity) is ambiguous for '{raw.item_name}'.")
                clarification_reasons.append(f"Multiple items match '{raw.item_name}'. Please specify which item to update.")
                continue
            if matched is None:
                warnings.append(f"Action #{idx} (update_quantity) could not find matching item '{raw.item_name or raw.item_id or ''}'.")
                clarification_reasons.append(f"Could not locate '{raw.item_name or raw.item_id or 'item'}' in the active quotation.")
                continue
            tid = str(matched.get("id") or "")
            tname = str(matched.get("name") or "Item")
            old_qty = str(matched.get("quantity") or "")
            validated.append(
                AssistantAction(
                    action_type="update_quantity",
                    summary=raw.summary or f"Update quantity of '{tname}' from {old_qty} to {raw.quantity}.",
                    requires_confirmation=True,
                    target_item_ids=[tid],
                    items=[AssistantActionItemPatch(item_id=tid, name=tname, quantity=raw.quantity)],
                    current_value=old_qty,
                    proposed_value=str(raw.quantity),
                )
            )
            affected.append(
                AssistantAffectedItemPreview(
                    item_id=tid,
                    name=tname,
                    field="quantity",
                    current_value=old_qty,
                    proposed_value=str(raw.quantity),
                )
            )
        elif at == "update_rate":
            if raw.unit_price is None or raw.unit_price < 0:
                warnings.append(f"Action #{idx} (update_rate) is incomplete: non-negative unit price is required.")
                clarification_reasons.append("Please specify a valid non-negative rate.")
                continue
            matched, ambiguous = _match_quotation_item(quotation, item_id=raw.item_id, item_name=raw.item_name)
            if ambiguous or matched is None:
                warnings.append(f"Action #{idx} (update_rate) could not uniquely match '{raw.item_name or raw.item_id or ''}'.")
                clarification_reasons.append("Please specify which item's rate should be updated.")
                continue
            tid = str(matched.get("id") or "")
            tname = str(matched.get("name") or "Item")
            old_price = str(matched.get("unit_price") or "")
            is_manual = bool(matched.get("manually_set_rate"))
            if is_manual:
                warnings.append(f"'{tname}' has a manually set rate; confirmation will preserve manual rate protection unless overridden.")
            validated.append(
                AssistantAction(
                    action_type="update_rate",
                    summary=raw.summary or f"Update rate of '{tname}' from {old_price} to {raw.unit_price}.",
                    requires_confirmation=True,
                    target_item_ids=[tid],
                    items=[
                        AssistantActionItemPatch(
                            item_id=tid,
                            name=tname,
                            unit_price=raw.unit_price,
                            manually_set_rate=is_manual,
                        )
                    ],
                    current_value=old_price,
                    proposed_value=str(raw.unit_price),
                )
            )
            affected.append(
                AssistantAffectedItemPreview(
                    item_id=tid,
                    name=tname,
                    field="unit_price",
                    current_value=old_price,
                    proposed_value=str(raw.unit_price),
                )
            )
        elif at == "remove_items":
            matched, ambiguous = _match_quotation_item(quotation, item_id=raw.item_id, item_name=raw.item_name)
            if ambiguous or matched is None:
                warnings.append(f"Action #{idx} (remove_items) could not uniquely match '{raw.item_name or raw.item_id or ''}'.")
                clarification_reasons.append("Please specify which item should be removed.")
                continue
            tid = str(matched.get("id") or "")
            tname = str(matched.get("name") or "Item")
            validated.append(
                AssistantAction(
                    action_type="remove_items",
                    summary=raw.summary or f"Remove '{tname}' from quotation.",
                    requires_confirmation=True,
                    target_item_ids=[tid],
                )
            )
            affected.append(
                AssistantAffectedItemPreview(
                    item_id=tid,
                    name=tname,
                    field="remove_item",
                    current_value="Present",
                    proposed_value="Removed",
                )
            )
        elif at == "apply_discount":
            dtype = raw.discount_type
            dval = raw.discount_value
            if dtype not in ("percentage", "fixed") or dval is None or dval < 0:
                warnings.append(f"Action #{idx} (apply_discount) is invalid or incomplete.")
                clarification_reasons.append("Please specify discount type (percentage or fixed) and a valid non-negative value.")
                continue
            if dtype == "percentage" and dval > Decimal("100"):
                warnings.append(f"Action #{idx} (apply_discount) rejected: percentage discount cannot exceed 100%.")
                clarification_reasons.append("Please specify a percentage discount between 0 and 100.")
                continue
            old_disc = f"{(quotation or {}).get('discount_type') or 'none'}: {(quotation or {}).get('discount_value') or '0'}"
            new_disc = f"{dval}%" if dtype == "percentage" else f"{currency} {dval}"
            validated.append(
                AssistantAction(
                    action_type="apply_discount",
                    summary=raw.summary or f"Apply {new_disc} quotation discount.",
                    requires_confirmation=True,
                    discount_type=dtype,
                    discount_value=dval,
                    current_value=old_disc,
                    proposed_value=new_disc,
                )
            )
            affected.append(
                AssistantAffectedItemPreview(
                    name="Quotation Discount",
                    field="discount",
                    current_value=old_disc,
                    proposed_value=new_disc,
                )
            )
        elif at == "remove_discount":
            old_disc = f"{(quotation or {}).get('discount_type') or 'none'}: {(quotation or {}).get('discount_value') or '0'}"
            validated.append(
                AssistantAction(
                    action_type="remove_discount",
                    summary=raw.summary or "Remove quotation-level discount.",
                    requires_confirmation=True,
                    discount_type="none",
                    discount_value=Decimal("0"),
                    current_value=old_disc,
                    proposed_value="none",
                )
            )
            affected.append(
                AssistantAffectedItemPreview(
                    name="Quotation Discount",
                    field="discount",
                    current_value=old_disc,
                    proposed_value="none",
                )
            )
        elif at == "update_advance":
            atype = raw.advance_type
            aval = raw.advance_value
            if atype not in ("percentage", "fixed") or aval is None or aval < 0:
                warnings.append(f"Action #{idx} (update_advance) is invalid or incomplete.")
                clarification_reasons.append("Please specify advance type (percentage or fixed) and a valid non-negative value.")
                continue
            if atype == "percentage" and aval > Decimal("100"):
                warnings.append(f"Action #{idx} (update_advance) rejected: percentage advance cannot exceed 100%.")
                clarification_reasons.append("Please specify a percentage advance between 0 and 100.")
                continue
            new_adv = f"{aval}%" if atype == "percentage" else f"{currency} {aval}"
            validated.append(
                AssistantAction(
                    action_type="update_advance",
                    summary=raw.summary or f"Set requested advance to {new_adv}.",
                    requires_confirmation=True,
                    advance_type=atype,
                    advance_value=aval,
                    proposed_value=new_adv,
                )
            )
            affected.append(
                AssistantAffectedItemPreview(
                    name="Requested Advance",
                    field="requested_advance",
                    current_value=str((quotation or {}).get("requested_advance_value") or "0"),
                    proposed_value=new_adv,
                )
            )
        elif at == "update_validity":
            if raw.validity_days is None or not (1 <= raw.validity_days <= 365):
                warnings.append(f"Action #{idx} (update_validity) rejected: validity days must be between 1 and 365.")
                clarification_reasons.append("Please specify validity in days (1–365).")
                continue
            old_val = str((quotation or {}).get("validity_days") or 30)
            validated.append(
                AssistantAction(
                    action_type="update_validity",
                    summary=raw.summary or f"Change quotation validity to {raw.validity_days} days.",
                    requires_confirmation=True,
                    validity_days=raw.validity_days,
                    current_value=old_val,
                    proposed_value=f"{raw.validity_days} days",
                )
            )
            affected.append(
                AssistantAffectedItemPreview(
                    name="Quotation Validity",
                    field="validity_days",
                    current_value=f"{old_val} days",
                    proposed_value=f"{raw.validity_days} days",
                )
            )
        elif at == "update_payment_terms":
            if not raw.payment_terms or not raw.payment_terms.strip():
                warnings.append(f"Action #{idx} (update_payment_terms) is incomplete: payment terms text missing.")
                clarification_reasons.append("Please provide the payment terms text.")
                continue
            validated.append(
                AssistantAction(
                    action_type="update_payment_terms",
                    summary=raw.summary or "Update quotation payment terms.",
                    requires_confirmation=True,
                    payment_terms=raw.payment_terms.strip(),
                    proposed_value=raw.payment_terms.strip()[:120],
                )
            )
        elif at == "configure_gst":
            if raw.gst_pricing_mode is None and raw.tax_mode is None:
                warnings.append(f"Action #{idx} (configure_gst) is incomplete: specify gst_pricing_mode or tax_mode.")
                clarification_reasons.append("Please specify whether GST is exclusive/inclusive or CGST+SGST/IGST.")
                continue
            validated.append(
                AssistantAction(
                    action_type="configure_gst",
                    summary=raw.summary or "Update GST configuration.",
                    requires_confirmation=True,
                    gst_pricing_mode=raw.gst_pricing_mode,
                    tax_mode=raw.tax_mode,
                )
            )

    clarification: AssistantClarificationPrompt | None = None
    if clarification_reasons or parsed.clarification_question:
        question = parsed.clarification_question or " ".join(clarification_reasons)
        reason = "; ".join(clarification_reasons) if clarification_reasons else "Additional details required before saving."
        clarification = AssistantClarificationPrompt(
            question=question,
            reason=reason,
            options=list(parsed.clarification_options),
        )

    return validated, affected, warnings, assumptions, clarification


def build_bounded_context_snippet(messages: list[dict[str, Any]]) -> str:
    """Build a strictly bounded conversation snippet minimizing PII and tokens."""
    recent = messages[-MAX_CONTEXT_MESSAGES:]
    lines: list[str] = []
    total = 0
    for msg in reversed(recent):
        role = str(msg.get("role") or "user")
        content = str(msg.get("content") or "")[:400].replace("\n", " ")
        entry = f"{role}: {content}"
        if total + len(entry) > MAX_CONTEXT_CHARS:
            break
        lines.append(entry)
        total += len(entry)
    lines.reverse()
    return "\n".join(lines)


async def _enrich_historical_references(
    *,
    query: str,
    tenant: TenantContext,
    supabase: SupabaseRestClient,
) -> tuple[list[AssistantReferenceCard], list[dict[str, Any]]]:
    """Fetch authorized approved historical document items & current catalogue matches."""
    cards: list[AssistantReferenceCard] = []
    rate_refs: list[dict[str, Any]] = []
    tokens = [t.lower() for t in query.split() if len(t) >= 3 and t.lower() not in {"last", "quotation", "madhe", "rate", "kiti", "hota", "what", "was", "the", "previous", "comparable", "selling"}]
    try:
        hist_items = await supabase.list_approved_historical_rate_items(
            company_id=tenant.company_id,
            access_token=tenant.user.access_token,
        )
    except Exception:
        hist_items = []

    for it in hist_items[:200]:
        desc = str(it.get("description") or "")
        dl = desc.lower()
        if tokens and not any(tok in dl for tok in tokens):
            continue
        rate_val = it.get("unit_rate_normalized")
        if rate_val is None:
            continue
        cards.append(
            AssistantReferenceCard(
                source_type="approved_historical_doc",
                reference=str(it.get("source_reference") or "Approved Historical Quotation"),
                date=str(it.get("document_date") or "") or None,
                item_name=desc[:140],
                unit=str(it.get("unit_normalized") or it.get("unit_raw") or "") or None,
                rate=str(rate_val),
                currency_code=str(it.get("currency_code") or "INR"),
                eligibility="eligible",
                confidence="medium",
                explanation="From an approved historical extraction record (not customer acceptance).",
            )
        )
        rate_refs.append({"item_name": desc[:140], "rate": str(rate_val), "unit": str(it.get("unit_normalized") or "")})
        if len(cards) >= 5:
            break

    return cards, rate_refs


async def run_assistant_turn(
    *,
    message: str,
    preferred_language: str | None,
    tenant: TenantContext,
    settings: Settings,
    provider: AIProvider | None,
    supabase: SupabaseRestClient,
    quotation: dict[str, Any] | None,
    context_state: dict[str, Any],
    recent_messages: list[dict[str, Any]],
    use_ai_fallback: bool = False,
) -> tuple[DispatchResult, list[AssistantReferenceCard], OrchestrationMode, int, int, float]:
    """Run one conversational assistant turn with deterministic-first orchestration."""
    started = time.perf_counter()
    ai_requests = 0
    tokens_used = 0
    references: list[AssistantReferenceCard] = []
    mode: OrchestrationMode = "deterministic"

    # Load lightweight catalogue names only when adding items (never costs/purchase prices!)
    catalogue_materials: list[dict[str, Any]] = []
    catalogue_services: list[dict[str, Any]] = []
    lower = message.lower()
    if any(tok in lower for tok in ("add ", "jodo", "jod", "include ", "material", "service", "cheaper")):
        try:
            mat_rows = await supabase.list_materials(
                company_id=tenant.company_id,
                access_token=tenant.user.access_token,
                include_purchase_price=False,
                limit=50,
            )
            catalogue_materials = mat_rows if isinstance(mat_rows, list) else []
        except Exception:
            catalogue_materials = []
        try:
            srv_rows = await supabase.list_services(
                company_id=tenant.company_id,
                access_token=tenant.user.access_token,
                include_cost_price=False,
                limit=50,
            )
            catalogue_services = srv_rows if isinstance(srv_rows, list) else []
        except Exception:
            catalogue_services = []

    result = parse_and_plan_turn(
        message=message,
        role=tenant.role,
        preferred_language=preferred_language,
        quotation=quotation,
        context_state=context_state,
        catalogue_materials=catalogue_materials,
        catalogue_services=catalogue_services,
    )

    # Enrich historical rate lookup with real authorized references
    if result.intent == "search_historical_quotations":
        references, rate_refs = await _enrich_historical_references(
            query=message,
            tenant=tenant,
            supabase=supabase,
        )
        if references:
            top = references[0]
            result.reply_text = (
                f"Found {len(references)} comparable approved historical reference(s). "
                f"Most recent: {top.item_name} at {top.currency_code} {top.rate}/{top.unit or 'unit'} "
                f"({top.reference}{', ' + top.date if top.date else ''})."
            )
            result.next_context_state = {**result.next_context_state, "last_rate_references": rate_refs}
        else:
            result.reply_text = (
                "No compatible approved historical rate references were found for that item. "
                "I will not invent a rate — please check your catalogue or enter a rate manually."
            )

    # Optional structured Gemini interpretation only when requested & deterministic couldn't classify
    if result.requires_ai_fallback and use_ai_fallback and not result.is_blocked:
        if settings.ai_enabled and settings.is_ai_provider_configured and provider is not None:
            safe_msg, _ = sanitize_untrusted_text(message)
            context_snippet = build_bounded_context_snippet(recent_messages)
            # NEVER send secrets, internal costs, purchase prices, or unnecessary customer PII to Gemini
            prompt = (
                "You are WireQuote's electrical contractor quotation assistant. "
                "Interpret the user's message (English/Hindi/Marathi/Hinglish/Roman Marathi) "
                "and respond strictly in the JSON schema. For single or compound instructions, "
                "emit every requested change as a typed entry in proposed_actions using only: "
                "add_items, remove_items, update_quantity, update_rate, apply_discount, "
                "remove_discount, update_advance, update_validity, update_payment_terms, configure_gst. "
                "Never put actionable discounts or edits only in reply text. "
                "Never invent prices, never execute SQL/code, "
                "and never finalize/send/approve quotations.\n"
                f"Recent context:\n{context_snippet}\n"
                f"User message: {safe_msg}"
            )
            executor = ReliableAIExecutor(settings=settings, provider=provider, supabase=supabase)
            try:
                ai_resp = await executor.generate_structured(
                    tenant=tenant,
                    request=AITextRequest(
                        prompt=prompt,
                        temperature=0.1,
                        max_output_tokens=min(2048, settings.ai_max_output_tokens),
                        thinking_level="low",
                    ),
                    schema_model=_StructuredIntentInterpretation,
                    operation_type="structured_generation",
                )
                ai_requests += 1
                if ai_resp.usage and ai_resp.usage.total_tokens:
                    tokens_used += ai_resp.usage.total_tokens
                parsed = ai_resp.parsed
                result.reply_text = parsed.reply
                result.intent = parsed.intent or "general_assistant"
                validated_actions, affected, act_warnings, act_assumptions, clarification = (
                    _validate_structured_actions(
                        parsed,
                        role=tenant.role,
                        quotation=quotation,
                    )
                )
                result.actions = validated_actions
                result.warnings.extend(act_warnings)
                if clarification is not None:
                    result.clarification = clarification
                if validated_actions and quotation is not None:
                    sim_q, sim_items = _apply_actions_to_simulation(quotation, validated_actions)
                    result.preview = _build_preview(
                        quotation,
                        validated_actions,
                        affected,
                        sim_q,
                        sim_items,
                        warnings=act_warnings,
                        assumptions=act_assumptions,
                    )
                mode = "ai_structured"
            except AIError:
                mode = "fallback_deterministic"
                result.warnings.append("AI provider temporarily unavailable; using deterministic assistant mode.")
        else:
            mode = "fallback_deterministic"

    latency_ms = round((time.perf_counter() - started) * 1000, 2)
    return result, references, mode, ai_requests, tokens_used, latency_ms


def extract_action_types(actions: list[dict[str, Any]]) -> list[str]:
    return [str(a.get("action_type") or "unknown") for a in actions if isinstance(a, dict)]


def apply_accepted_actions_to_draft_payload(
    quotation: dict[str, Any],
    actions: list[dict[str, Any]],
) -> tuple[dict[str, Any], dict[str, Any]]:
    """Apply validated actions to a quotation dict to build an authoritative save payload + undo snapshot."""
    parsed_actions = [AssistantAction.model_validate(a) for a in actions]
    sim_q, sim_items = _apply_actions_to_simulation(quotation, parsed_actions)

    undo_snapshot = {
        "quotation_id": str(quotation.get("id")),
        "items": [
            {
                "id": it.get("id"),
                "item_type": it.get("item_type"),
                "name": it.get("name"),
                "quantity": str(it.get("quantity")),
                "unit_price": str(it.get("unit_price")),
                "unit_symbol": it.get("unit_symbol"),
            }
            for it in (quotation.get("items") or [])
            if isinstance(it, dict)
        ],
        "discount_type": quotation.get("discount_type"),
        "discount_value": str(quotation.get("discount_value") or "0"),
    }

    payload = {
        "customer_id": quotation.get("customer_id"),
        "title": quotation.get("title") or "Quotation",
        "quotation_date": quotation.get("quotation_date"),
        "valid_until": quotation.get("valid_until"),
        "validity_days": sim_q.get("validity_days") or quotation.get("validity_days") or 30,
        "gst_pricing_mode": sim_q.get("gst_pricing_mode") or "exclusive",
        "tax_mode": sim_q.get("tax_mode") or "auto",
        "place_of_supply_state": quotation.get("place_of_supply_state"),
        "discount_type": sim_q.get("discount_type") or "none",
        "discount_value": str(sim_q.get("discount_value") or "0"),
        "requested_advance_type": sim_q.get("requested_advance_type") or "none",
        "requested_advance_value": str(sim_q.get("requested_advance_value") or "0"),
        "payment_terms": sim_q.get("payment_terms") or quotation.get("payment_terms"),
        "expected_version": quotation.get("version"),
        "items": sim_items,
    }
    return payload, undo_snapshot


def validate_quotation_belongs_to_company(quotation: dict[str, Any] | None, company_id: UUID) -> bool:
    if not isinstance(quotation, dict):
        return False
    return str(quotation.get("company_id") or "") == str(company_id)
