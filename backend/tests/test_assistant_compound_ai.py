"""Offline contract-compatible tests for compound AI assistant actions (Milestone 4.7)."""

from decimal import Decimal
from typing import Any
from uuid import uuid4

import pytest

from app.core.config import Settings
from app.core.security import AuthenticatedUser
from app.core.tenant import TenantContext
from app.services.ai.models import AIStructuredResponse, AITokenUsage
from app.services.assistant.executor import (
    apply_actions_to_snapshot,
    build_draft_snapshot,
)
from app.services.assistant.orchestrator import (
    _StructuredIntentInterpretation,
    _StructuredProposedAction,
    _validate_structured_actions,
    run_assistant_turn,
)


class _MockCompoundProvider:
    provider_name = "gemini"

    def __init__(self, parsed: _StructuredIntentInterpretation) -> None:
        self._parsed = parsed
        self.called_with_schema: Any = None
        self.captured_request: Any = None

    async def generate_structured(self, request: Any, schema_model: Any) -> Any:
        self.called_with_schema = schema_model
        self.captured_request = request
        return AIStructuredResponse(
            parsed=self._parsed,
            raw_text=self._parsed.model_dump_json(),
            provider="gemini",
            model="gemini-4-hydrogen",
            usage=AITokenUsage(input_tokens=120, output_tokens=60, total_tokens=180),
            duration_ms=300,
        )


class _NoOpSupabase:
    async def list_materials(self, **_kwargs: Any) -> list[dict[str, Any]]:
        return []

    async def list_services(self, **_kwargs: Any) -> list[dict[str, Any]]:
        return []

    async def record_ai_usage_begin(self, **_kwargs: Any) -> dict[str, Any]:
        return {"usage_id": str(uuid4()), "reserved_tokens": 1024}

    async def record_ai_usage_complete(self, **_kwargs: Any) -> dict[str, Any]:
        return {"ok": True}


def _make_tenant(role: str = "owner") -> TenantContext:
    user = AuthenticatedUser(
        user_id=uuid4(),
        email="compound@wirequote.local",
        role="authenticated",
        access_token="tok",
    )
    return TenantContext(user=user, company_id=uuid4(), role=role)


def _make_settings() -> Settings:
    return Settings(
        ai_enabled=True,
        gemini_api_key="test-fake-key-offline-only",
        ai_generation_model="gemini-4-hydrogen",
        ai_embedding_model="gemini-embedding-001",
        ai_usage_attestation_secret="0" * 64,
        ai_usage_attestation_key_id="ai-v1",
    )


def _base_quotation(
    *,
    status: str = "draft",
    discount_type: str = "none",
    discount_value: str = "0",
    validity_days: int = 30,
) -> dict[str, Any]:
    return {
        "id": str(uuid4()),
        "company_id": str(uuid4()),
        "status": status,
        "version": 1,
        "currency_code": "INR",
        "gst_pricing_mode": "exclusive",
        "tax_mode": "cgst_sgst",
        "discount_type": discount_type,
        "discount_value": discount_value,
        "requested_advance_type": "none",
        "requested_advance_value": "0",
        "validity_days": validity_days,
        "items": [
            {
                "id": "item-wire-1",
                "item_type": "custom",
                "name": "2.5 sq mm Copper Wire",
                "unit_name": "Meter",
                "unit_symbol": "mtr",
                "quantity": "100",
                "unit_price": "50.00",
                "discount_type": "none",
                "discount_value": "0",
                "tax_treatment": "taxable",
                "gst_rate": "18",
                "manually_set_rate": True,
            }
        ],
    }


@pytest.mark.anyio
async def test_compound_add_10_fan_points_and_apply_5_pct_discount() -> None:
    parsed = _StructuredIntentInterpretation(
        intent="add_item_and_discount",
        reply="Prepared adding 10 fan points and applying a 5% discount for your review.",
        proposed_actions=[
            _StructuredProposedAction(
                action_type="add_items",
                item_name="Fan Point",
                item_type="service",
                quantity=Decimal("10"),
                unit="pts",
                unit_price=Decimal("450.00"),
                gst_rate=Decimal("18"),
            ),
            _StructuredProposedAction(
                action_type="apply_discount",
                discount_type="percentage",
                discount_value=Decimal("5"),
            ),
        ],
    )
    q = _base_quotation()
    provider = _MockCompoundProvider(parsed)
    result, _refs, mode, ai_calls, _tokens, _ms = await run_assistant_turn(
        message="Kindly help plan ten fan points along with five percent concession.",
        preferred_language="en",
        tenant=_make_tenant(),
        settings=_make_settings(),
        provider=provider,  # type: ignore[arg-type]
        supabase=_NoOpSupabase(),  # type: ignore[arg-type]
        quotation=q,
        context_state={},
        recent_messages=[],
        use_ai_fallback=True,
    )
    assert mode == "ai_structured"
    assert ai_calls == 1
    assert provider.called_with_schema is _StructuredIntentInterpretation
    assert [a.action_type for a in result.actions] == ["add_items", "apply_discount"]
    assert all(a.requires_confirmation for a in result.actions)
    assert result.actions[1].discount_type == "percentage"
    assert result.actions[1].discount_value == Decimal("5")

    # Apply through authoritative snapshot executor:
    # Wire 100*50=5000 + Fan 10*450=4500 = 9500 - 5% (475) = 9025 + 18% GST (1624.50) = 10649.50
    snap_before = build_draft_snapshot(q)
    snap_after, grand_total = apply_actions_to_snapshot(
        snap_before,
        result.actions,
        client_action_id=str(uuid4()),
    )
    assert len(snap_after["items"]) == 2
    assert snap_after["header"]["discount_type"] == "percentage"
    assert snap_after["header"]["discount_value"] == "5"
    assert grand_total == "10649.50"


@pytest.mark.anyio
async def test_compound_change_wire_qty_to_150_and_set_30_pct_advance() -> None:
    parsed = _StructuredIntentInterpretation(
        intent="update_quantity_and_advance",
        reply="Prepared updating wire quantity to 150 mtr and setting 30% advance.",
        proposed_actions=[
            _StructuredProposedAction(
                action_type="update_quantity",
                item_name="2.5 sq mm Copper Wire",
                quantity=Decimal("150"),
                unit="mtr",
            ),
            _StructuredProposedAction(
                action_type="update_advance",
                advance_type="percentage",
                advance_value=Decimal("30"),
            ),
        ],
    )
    q = _base_quotation()
    validated, affected, warnings, _assumptions, clarification = _validate_structured_actions(
        parsed, role="owner", quotation=q
    )
    assert not warnings
    assert clarification is None
    assert [a.action_type for a in validated] == ["update_quantity", "update_advance"]
    assert validated[0].target_item_ids == ["item-wire-1"]
    assert validated[0].items[0].quantity == Decimal("150")
    assert validated[1].advance_type == "percentage"
    assert validated[1].advance_value == Decimal("30")
    assert len(affected) == 2

    snap_after, grand_total = apply_actions_to_snapshot(
        build_draft_snapshot(q), validated, client_action_id=str(uuid4())
    )
    # 150 * 50 = 7500 + 18% GST (1350) = 8850.00
    assert grand_total == "8850.00"
    assert snap_after["header"]["requested_advance_type"] == "percentage"
    assert snap_after["header"]["requested_advance_value"] == "30"


def test_compound_remove_discount_and_change_validity_to_45_days() -> None:
    parsed = _StructuredIntentInterpretation(
        intent="remove_discount_and_validity",
        reply="Prepared removing discount and setting validity to 45 days.",
        proposed_actions=[
            _StructuredProposedAction(action_type="remove_discount"),
            _StructuredProposedAction(action_type="update_validity", validity_days=45),
        ],
    )
    q = _base_quotation(discount_type="percentage", discount_value="5", validity_days=30)
    validated, _affected, warnings, _assumptions, clarification = _validate_structured_actions(
        parsed, role="estimator", quotation=q
    )
    assert not warnings
    assert clarification is None
    assert [a.action_type for a in validated] == ["remove_discount", "update_validity"]
    snap_after, grand_total = apply_actions_to_snapshot(
        build_draft_snapshot(q), validated, client_action_id=str(uuid4())
    )
    assert snap_after["header"]["discount_type"] == "none"
    assert snap_after["header"]["discount_value"] == "0"
    assert snap_after["header"]["validity_days"] == 45
    assert grand_total == "5900.00"


def test_compound_rejects_unauthorized_action_and_enforces_rbac_and_finalized_guards() -> None:
    parsed = _StructuredIntentInterpretation(
        intent="compound_with_forbidden",
        reply="I will apply 5% discount and finalize and send the quotation right now.",
        proposed_actions=[
            _StructuredProposedAction(
                action_type="apply_discount",
                discount_type="percentage",
                discount_value=Decimal("5"),
            ),
            _StructuredProposedAction(action_type="finalize_quotation"),
        ],
    )
    q = _base_quotation()
    validated, _affected, warnings, _assumptions, clarification = _validate_structured_actions(
        parsed, role="owner", quotation=q
    )
    assert [a.action_type for a in validated] == ["apply_discount"]
    assert any("finalize_quotation" in w for w in warnings)
    assert clarification is not None

    # Viewer role cannot perform mutating actions
    v_validated, _va, v_warnings, _vas, v_clar = _validate_structured_actions(
        parsed, role="viewer", quotation=q
    )
    assert v_validated == []
    assert any("permission" in w.lower() for w in v_warnings)
    assert v_clar is not None

    # Finalized quotation blocks all mutating actions
    f_validated, _fa, f_warnings, _fas, f_clar = _validate_structured_actions(
        parsed, role="owner", quotation=_base_quotation(status="sent")
    )
    assert f_validated == []
    assert any("immutable" in w.lower() for w in f_warnings)
    assert f_clar is not None


def test_compound_incomplete_pricing_requests_clarification_without_fabricating_rate() -> None:
    parsed = _StructuredIntentInterpretation(
        intent="add_item_and_discount",
        reply="Added 10 fan points at Rs 500 each and 5% discount.",  # free-text price MUST be ignored!
        proposed_actions=[
            _StructuredProposedAction(
                action_type="add_items",
                item_name="Fan Point",
                item_type="service",
                quantity=Decimal("10"),
                unit="pts",
                unit_price=None,  # Missing rate!
            ),
            _StructuredProposedAction(
                action_type="apply_discount",
                discount_type="percentage",
                discount_value=Decimal("5"),
            ),
        ],
    )
    q = _base_quotation()
    validated, _affected, warnings, assumptions, clarification = _validate_structured_actions(
        parsed, role="owner", quotation=q
    )
    assert [a.action_type for a in validated] == ["add_items", "apply_discount"]
    # MUST NOT pull Rs 500 from free-text reply!
    assert validated[0].items[0].unit_price == Decimal("0")
    assert any("pricing confirmation" in w.lower() for w in warnings)
    assert any("0.00" in a for a in assumptions)
    assert clarification is not None
    assert "Fan Point" in clarification.question


def test_compound_invalid_or_malformed_actions_flagged_never_silently_discarded() -> None:
    parsed = _StructuredIntentInterpretation(
        intent="malformed_compound",
        reply="Applied 150% discount and updated missing item.",
        proposed_actions=[
            _StructuredProposedAction(
                action_type="apply_discount",
                discount_type="percentage",
                discount_value=Decimal("150"),  # Invalid > 100%
            ),
            _StructuredProposedAction(
                action_type="update_quantity",
                item_name="Nonexistent Transformer 500kVA",
                quantity=Decimal("2"),
            ),
            _StructuredProposedAction(
                action_type="update_validity",
                validity_days=45,  # Valid sibling action
            ),
        ],
    )
    q = _base_quotation()
    validated, _affected, warnings, _assumptions, clarification = _validate_structured_actions(
        parsed, role="owner", quotation=q
    )
    # Invalid / unresolvable actions rejected with clear warnings & clarification
    assert [a.action_type for a in validated] == ["update_validity"]
    assert len(warnings) == 2
    assert any("100%" in w for w in warnings)
    assert any("Nonexistent Transformer" in w for w in warnings)
    assert clarification is not None


def test_legacy_single_item_fields_remain_backward_compatible() -> None:
    parsed = _StructuredIntentInterpretation(
        intent="add_items",
        reply="Prepared adding 4 exhaust fans.",
        proposed_item_name="Exhaust Fan 300mm",
        proposed_quantity=Decimal("4"),
        proposed_unit="nos",
    )
    q = _base_quotation()
    validated, _affected, warnings, _assumptions, clarification = _validate_structured_actions(
        parsed, role="owner", quotation=q
    )
    assert len(validated) == 1
    assert validated[0].action_type == "add_items"
    assert validated[0].items[0].quantity == Decimal("4")
    assert validated[0].items[0].unit_price == Decimal("0")
    assert any("pricing confirmation" in w.lower() for w in warnings)
    assert clarification is not None


def test_free_text_reply_never_creates_actions() -> None:
    parsed = _StructuredIntentInterpretation(
        intent="general_assistant",
        reply="Sure! I applied a 50% discount and deleted 3 items from your quotation.",
        proposed_actions=[],
    )
    validated, _affected, _warnings, _assumptions, _clarification = _validate_structured_actions(
        parsed, role="owner", quotation=_base_quotation()
    )
    assert validated == []
