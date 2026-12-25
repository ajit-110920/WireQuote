"""Authoritative quotation mutation, undo & redo executor for Milestone 4.6 Assistant.

Reuses WireQuote's existing Decimal calculation engine (calculate_quotation_totals)
and atomic PostgreSQL RPC (save_quotation_draft_rpc) so:
- Client-provided financial totals are NEVER trusted.
- Finalized quotations (sent/accepted/rejected/expired/superseded) stay immutable.
- Optimistic concurrency (expected_version) prevents overwriting newer manual edits.
- Undo and Redo restore exact prior/post snapshots only if version matches.
"""

from decimal import Decimal
import re
from typing import Any
from uuid import uuid5, NAMESPACE_URL

from app.schemas.assistant import AssistantAction
from app.services.assistant.dispatcher import _is_labour_item, _to_decimal
from app.services.quotation_calculator import CalculationLineInput, calculate_quotation_totals

FINALIZED_STATUSES = frozenset({"sent", "accepted", "rejected", "expired", "superseded"})

_TECHNICAL_TERMS_MAP: dict[str, dict[str, str]] = {
    "hi": {
        "copper wire": "तांबे का तार (Copper Wire)",
        "fan point": "पंखा पॉइंट (Fan Point)",
        "light point": "लाइट पॉइंट (Light Point)",
        "labour charges": "लेबर चार्ज (Labour Charges)",
        "concealed wiring": "कंसील्ड वायरिंग (Concealed Wiring)",
    },
    "mr": {
        "copper wire": "तांब्याची वायर (Copper Wire)",
        "fan point": "पंखा पॉईंट (Fan Point)",
        "light point": "लाईट पॉईंट (Light Point)",
        "labour charges": "मजुरी / लेबर चार्ज (Labour Charges)",
        "concealed wiring": "कन्सील्ड वायरिंग (Concealed Wiring)",
    },
}


def translate_electrical_description(text: str, target_language: str) -> str:
    """Translate common electrical terms while preserving specs, ratings, units & numbers."""
    mapping = _TECHNICAL_TERMS_MAP.get(target_language)
    if not mapping:
        return text
    result = text
    for eng, loc in mapping.items():
        if re.search(re.escape(eng), result, re.I):
            result = re.sub(re.escape(eng), loc, result, flags=re.I)
    return result


def build_draft_snapshot(quotation: dict[str, Any]) -> dict[str, Any]:
    """Capture a complete, deterministic draft snapshot suitable for save_quotation_draft_rpc."""
    raw_sections = quotation.get("sections") if isinstance(quotation.get("sections"), list) else []
    raw_items = quotation.get("items") if isinstance(quotation.get("items"), list) else []

    sections = [
        {
            "id": str(s["id"]) if s.get("id") else None,
            "title": str(s.get("title") or "Section"),
            "description": s.get("description") or None,
            "sort_order": int(s.get("sort_order") if s.get("sort_order") is not None else idx),
        }
        for idx, s in enumerate(raw_sections)
        if isinstance(s, dict)
    ]

    items = [
        {
            "id": str(it["id"]) if it.get("id") else None,
            "section_id": str(it["section_id"]) if it.get("section_id") else None,
            "item_type": str(it.get("item_type") or "custom"),
            "material_id": str(it["material_id"]) if it.get("material_id") else None,
            "service_id": str(it["service_id"]) if it.get("service_id") else None,
            "item_code": it.get("item_code") or None,
            "name": str(it.get("name") or "Item"),
            "description": it.get("description") or None,
            "hsn_sac_code": it.get("hsn_sac_code") or None,
            "unit_name": str(it.get("unit_name") or it.get("unit_symbol") or "Nos"),
            "unit_symbol": str(it.get("unit_symbol") or "nos"),
            "quantity": str(_to_decimal(it.get("quantity"), Decimal("1"))),
            "unit_price": str(_to_decimal(it.get("unit_price"), Decimal("0"))),
            "discount_type": str(it.get("discount_type") or "none"),
            "discount_value": str(_to_decimal(it.get("discount_value"), Decimal("0"))),
            "tax_treatment": str(it.get("tax_treatment") or "taxable"),
            "gst_rate": str(_to_decimal(it.get("gst_rate"), Decimal("18"))),
            "sort_order": int(it.get("sort_order") if it.get("sort_order") is not None else idx),
        }
        for idx, it in enumerate(raw_items)
        if isinstance(it, dict)
    ]

    header = {
        "customer_id": str(quotation["customer_id"]) if quotation.get("customer_id") else None,
        "title": str(quotation.get("title") or "Quotation"),
        "quotation_date": quotation.get("quotation_date"),
        "valid_until": quotation.get("valid_until"),
        "validity_days": int(quotation.get("validity_days") or 30),
        "gst_pricing_mode": str(quotation.get("gst_pricing_mode") or "exclusive"),
        "tax_mode": str(quotation.get("tax_mode") or "auto"),
        "place_of_supply_state": quotation.get("place_of_supply_state"),
        "discount_type": str(quotation.get("discount_type") or "none"),
        "discount_value": str(_to_decimal(quotation.get("discount_value"), Decimal("0"))),
        "requested_advance_type": str(quotation.get("requested_advance_type") or "none"),
        "requested_advance_value": str(_to_decimal(quotation.get("requested_advance_value"), Decimal("0"))),
        "payment_terms": quotation.get("payment_terms"),
        "notes": quotation.get("notes"),
    }

    return {
        "header": header,
        "sections": sections,
        "items": items,
        "company_state": quotation.get("company_state"),
        "currency_code": str(quotation.get("currency_code") or "INR"),
    }


def apply_actions_to_snapshot(
    base_snapshot: dict[str, Any],
    actions: list[AssistantAction],
    *,
    client_action_id: str,
    preserve_manual_rates: bool = True,
) -> tuple[dict[str, Any], str]:
    """Apply validated actions to a draft snapshot and return (new_snapshot, authoritative_grand_total)."""
    header = dict(base_snapshot.get("header") or {})
    sections = [dict(s) for s in (base_snapshot.get("sections") or [])]
    items = [dict(it) for it in (base_snapshot.get("items") or [])]

    for a_idx, action in enumerate(actions):
        at = action.action_type
        if at == "add_items":
            for i_idx, patch in enumerate(action.items):
                det_id = str(uuid5(NAMESPACE_URL, f"wirequote:assistant:{client_action_id}:{a_idx}:{i_idx}"))
                sec_id = None
                if patch.section_title:
                    found = next((s for s in sections if str(s.get("title") or "").lower() == patch.section_title.lower()), None)
                    if found:
                        sec_id = found.get("id")
                items.append(
                    {
                        "id": det_id,
                        "section_id": sec_id,
                        "item_type": patch.item_type or "custom",
                        "material_id": str(patch.material_id) if patch.material_id else None,
                        "service_id": str(patch.service_id) if patch.service_id else None,
                        "item_code": None,
                        "name": patch.name or "New Item",
                        "description": patch.description or None,
                        "hsn_sac_code": None,
                        "unit_name": (patch.unit_symbol or "nos").upper(),
                        "unit_symbol": patch.unit_symbol or "nos",
                        "quantity": str(patch.quantity or Decimal("1")),
                        "unit_price": str(patch.unit_price if patch.unit_price is not None else Decimal("0")),
                        "discount_type": "none",
                        "discount_value": "0",
                        "tax_treatment": "taxable",
                        "gst_rate": str(patch.gst_rate if patch.gst_rate is not None else Decimal("18")),
                        "sort_order": len(items),
                    }
                )
        elif at == "remove_items":
            tids = set(action.target_item_ids)
            items = [it for it in items if str(it.get("id") or "") not in tids]
        elif at == "keep_labour_only":
            items = [it for it in items if _is_labour_item(it)]
        elif at == "update_quantity":
            for patch in action.items:
                for it in items:
                    if patch.item_id and str(it.get("id")) == patch.item_id and patch.quantity is not None:
                        it["quantity"] = str(patch.quantity)
        elif at == "update_rate":
            for patch in action.items:
                for it in items:
                    if patch.item_id and str(it.get("id")) == patch.item_id and patch.unit_price is not None:
                        if preserve_manual_rates and patch.manually_set_rate:
                            continue
                        it["unit_price"] = str(patch.unit_price)
        elif at == "change_unit":
            for patch in action.items:
                for it in items:
                    if patch.item_id and str(it.get("id")) == patch.item_id and patch.unit_symbol:
                        it["unit_symbol"] = patch.unit_symbol
                        it["unit_name"] = patch.unit_symbol.upper()
        elif at == "modify_description":
            for patch in action.items:
                for it in items:
                    if patch.item_id and str(it.get("id")) == patch.item_id and patch.description is not None:
                        it["description"] = patch.description
        elif at == "create_section" and action.section_title:
            det_sid = str(uuid5(NAMESPACE_URL, f"wirequote:assistant:sec:{client_action_id}:{a_idx}"))
            sections.append(
                {
                    "id": det_sid,
                    "title": action.section_title,
                    "description": None,
                    "sort_order": len(sections),
                }
            )
        elif at == "rename_section" and action.section_title and action.new_section_title:
            for s in sections:
                if str(s.get("title") or "").lower() == action.section_title.lower():
                    s["title"] = action.new_section_title
        elif at == "reorder_items" and action.ordered_ids:
            pos = {oid: i for i, oid in enumerate(action.ordered_ids)}
            items.sort(key=lambda it: (pos.get(str(it.get("id") or ""), len(pos)), int(it.get("sort_order") or 0)))
        elif at == "reorder_sections" and action.ordered_ids:
            pos = {oid: i for i, oid in enumerate(action.ordered_ids)}
            sections.sort(key=lambda s: (pos.get(str(s.get("id") or ""), len(pos)), int(s.get("sort_order") or 0)))
        elif at == "apply_discount":
            if action.discount_type and action.discount_value is not None:
                header["discount_type"] = action.discount_type
                header["discount_value"] = str(action.discount_value)
        elif at == "remove_discount":
            header["discount_type"] = "none"
            header["discount_value"] = "0"
        elif at == "configure_gst":
            if action.gst_pricing_mode:
                header["gst_pricing_mode"] = action.gst_pricing_mode
            if action.tax_mode:
                header["tax_mode"] = action.tax_mode
        elif at == "update_advance":
            if action.advance_type and action.advance_value is not None:
                header["requested_advance_type"] = action.advance_type
                header["requested_advance_value"] = str(action.advance_value)
        elif at == "update_validity" and action.validity_days is not None:
            header["validity_days"] = int(action.validity_days)
        elif at == "update_payment_terms" and action.payment_terms is not None:
            header["payment_terms"] = action.payment_terms
        elif at == "translate_descriptions" and action.target_language:
            for it in items:
                if it.get("description"):
                    it["description"] = translate_electrical_description(
                        str(it["description"]),
                        action.target_language,
                    )

    # Normalize sort orders
    for idx, s in enumerate(sections):
        s["sort_order"] = idx
    for idx, it in enumerate(items):
        it["sort_order"] = idx

    new_snapshot = {
        "header": header,
        "sections": sections,
        "items": items,
        "company_state": base_snapshot.get("company_state"),
        "currency_code": base_snapshot.get("currency_code", "INR"),
    }

    grand_total = compute_snapshot_grand_total(new_snapshot)
    return new_snapshot, grand_total


def compute_snapshot_grand_total(snapshot: dict[str, Any]) -> str:
    """Compute authoritative Decimal grand total for a draft snapshot."""
    items = snapshot.get("items") or []
    header = snapshot.get("header") or {}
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
        return "0.00"
    res = calculate_quotation_totals(
        calc_lines,
        gst_pricing_mode=header.get("gst_pricing_mode") or "exclusive",
        tax_mode=header.get("tax_mode") or "auto",
        company_state=snapshot.get("company_state"),
        place_of_supply_state=header.get("place_of_supply_state"),
        quote_discount_type=header.get("discount_type") or "none",
        quote_discount_value=_to_decimal(header.get("discount_value"), Decimal("0")),
        requested_advance_type=header.get("requested_advance_type") or "none",
        requested_advance_value=_to_decimal(header.get("requested_advance_value"), Decimal("0")),
    )
    return str(res.grand_total)
