"""Orchestrator for WireQuote Conversational AI Assistant (Milestone 4.6).

Executes deterministic multilingual intent parsing first (zero wasted AI calls),
enriches historical rate lookup questions using authorized Milestone 4.5 evidence,
and optionally invokes ReliableAIExecutor structured Gemini interpretation only
when AI is enabled, configured, and requested for open-ended queries.
"""

from decimal import Decimal
import time
from typing import Any
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from app.core.config import Settings
from app.core.tenant import TenantContext
from app.schemas.assistant import (
    AssistantAction,
    AssistantActionItemPatch,
    AssistantReferenceCard,
    OrchestrationMode,
)
from app.services.ai.base import AIProvider
from app.services.ai.executor import ReliableAIExecutor
from app.services.ai.models import AIError, AITextRequest
from app.services.assistant.dispatcher import (
    DispatchResult,
    _apply_actions_to_simulation,
    _build_preview,
    parse_and_plan_turn,
    sanitize_untrusted_text,
)
from app.services.supabase_rest import SupabaseRestClient

MAX_CONTEXT_MESSAGES = 8
MAX_CONTEXT_CHARS = 3500


class _StructuredIntentInterpretation(BaseModel):
    """Strict minimal JSON schema returned by Gemini for open-ended phrasing."""

    model_config = ConfigDict(extra="forbid")

    intent: str = Field(max_length=64)
    reply: str = Field(max_length=1200)
    clarification_question: str | None = Field(default=None, max_length=400)
    clarification_options: list[str] = Field(default_factory=list, max_length=6)
    proposed_item_name: str | None = Field(default=None, max_length=200)
    proposed_quantity: Decimal | None = Field(default=None, gt=0)
    proposed_unit: str | None = Field(default=None, max_length=24)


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
                "and respond strictly in the JSON schema. Never invent prices, never execute SQL/code, "
                "and never finalize/send/approve quotations.\n"
                f"Recent context:\n{context_snippet}\n"
                f"User message: {safe_msg}"
            )
            executor = ReliableAIExecutor(settings=settings, provider=provider, supabase=supabase)
            try:
                ai_resp = await executor.execute_structured(
                    tenant=tenant,
                    request=AITextRequest(prompt=prompt, temperature=0.1, max_output_tokens=600),
                    schema=_StructuredIntentInterpretation,
                    operation_type="structured_generation",
                )
                ai_requests += 1
                if ai_resp.usage and ai_resp.usage.total_tokens:
                    tokens_used += ai_resp.usage.total_tokens
                parsed = ai_resp.parsed
                result.reply_text = parsed.reply
                result.intent = parsed.intent or "general_assistant"
                if parsed.proposed_item_name and parsed.proposed_quantity:
                    action = AssistantAction(
                        action_type="add_items",
                        summary=f"Add {parsed.proposed_quantity} {parsed.proposed_unit or 'nos'} of '{parsed.proposed_item_name}'.",
                        requires_confirmation=True,
                        items=[
                            AssistantActionItemPatch(
                                item_type="custom",
                                name=parsed.proposed_item_name,
                                quantity=parsed.proposed_quantity,
                                unit_symbol=parsed.proposed_unit or "nos",
                                unit_price=Decimal("0"),
                                gst_rate=Decimal("18"),
                            )
                        ],
                    )
                    result.actions = [action]
                    if quotation is not None:
                        sim_q, sim_items = _apply_actions_to_simulation(quotation, [action])
                        result.preview = _build_preview(quotation, [action], [], sim_q, sim_items)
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
