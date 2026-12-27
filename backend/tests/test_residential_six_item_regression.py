"""Regression tests for the reported six-item residential wiring manual bug."""

from decimal import Decimal

from app.services.nl_quotation.parser import parse_nl_requirement_deterministically
from app.services.quotation_calculator import (
    CalculationLineInput,
    calculate_quotation_totals,
)

RESIDENTIAL_SIX_ITEM_PROMPT = """Customer: Patil Enterprises
Project: Residential Electrical Wiring

100 meter Polycab 2.5 sq mm copper wire
15 modular switches 6A
10 LED lights 20W
5 MCB 32A SP
8 fan point wiring labour
12 light point wiring labour

Apply 5% discount.
GST 18% extra.
30% advance payment.
Quotation valid for 30 days."""


def test_six_item_residential_prompt_produces_exactly_six_items_and_terms() -> None:
    draft = parse_nl_requirement_deterministically(RESIDENTIAL_SIX_ITEM_PROMPT)

    assert draft.customer_name_mentioned == "Patil Enterprises"
    assert draft.site_or_project_name == "Residential Electrical Wiring"
    assert draft.quote_discount_type == "percentage"
    assert draft.quote_discount_value == Decimal("5")
    assert draft.gst_pricing_mode == "exclusive"
    assert draft.requested_advance_type == "percentage"
    assert draft.requested_advance_value == Decimal("30")
    assert draft.validity_days == 30

    assert len(draft.items) == 6, [it.source_text for it in draft.items]
    assert [it.quantity for it in draft.items] == [
        Decimal("100"),
        Decimal("15"),
        Decimal("10"),
        Decimal("5"),
        Decimal("8"),
        Decimal("12"),
    ]
    # No commercial instruction line ever becomes a quotation item
    for it in draft.items:
        lower = it.description.lower()
        assert "discount" not in lower
        assert "advance" not in lower
        assert "gst" not in lower
        assert "valid for" not in lower
    # "12 light point wiring labour" must NOT become "point wiring labour light"
    assert "light point" in draft.items[5].description.lower()
    assert draft.items[5].description.lower() != "point wiring labour light"


def test_mixed_commercial_and_product_line_never_silently_dropped() -> None:
    draft = parse_nl_requirement_deterministically(
        "5 MCB 32A SP, GST 18% extra.\nApply 5% discount on switches\n30% advance payment for 12 fans"
    )
    assert len(draft.items) == 3


def test_six_item_residential_authoritative_totals_match_expected() -> None:
    lines = [
        CalculationLineInput(
            index=0,
            name="Polycab 2.5 sq mm copper wire",
            quantity=Decimal("100"),
            unit_price=Decimal("50"),
            discount_type="none",
            discount_value=Decimal("0"),
            tax_treatment="taxable",
            gst_rate=Decimal("18"),
        ),
        CalculationLineInput(
            index=1,
            name="6A modular switch",
            quantity=Decimal("15"),
            unit_price=Decimal("120"),
            discount_type="none",
            discount_value=Decimal("0"),
            tax_treatment="taxable",
            gst_rate=Decimal("18"),
        ),
        CalculationLineInput(
            index=2,
            name="20W LED light",
            quantity=Decimal("10"),
            unit_price=Decimal("450"),
            discount_type="none",
            discount_value=Decimal("0"),
            tax_treatment="taxable",
            gst_rate=Decimal("18"),
        ),
        CalculationLineInput(
            index=3,
            name="32A SP MCB",
            quantity=Decimal("5"),
            unit_price=Decimal("385"),
            discount_type="none",
            discount_value=Decimal("0"),
            tax_treatment="taxable",
            gst_rate=Decimal("18"),
        ),
        CalculationLineInput(
            index=4,
            name="Fan point wiring labour",
            quantity=Decimal("8"),
            unit_price=Decimal("450"),
            discount_type="none",
            discount_value=Decimal("0"),
            tax_treatment="taxable",
            gst_rate=Decimal("18"),
        ),
        CalculationLineInput(
            index=5,
            name="Light point wiring labour",
            quantity=Decimal("12"),
            unit_price=Decimal("350"),
            discount_type="none",
            discount_value=Decimal("0"),
            tax_treatment="taxable",
            gst_rate=Decimal("18"),
        ),
    ]
    res = calculate_quotation_totals(
        lines,
        gst_pricing_mode="exclusive",
        tax_mode="cgst_sgst",
        company_state="Maharashtra",
        place_of_supply_state="Maharashtra",
        quote_discount_type="percentage",
        quote_discount_value=Decimal("5"),
        requested_advance_type="percentage",
        requested_advance_value=Decimal("30"),
    )
    assert res.gross_subtotal == Decimal("21025.00")
    assert res.quote_discount_amount == Decimal("1051.25")
    assert res.taxable_amount == Decimal("19973.75")
    assert res.cgst_amount == Decimal("1797.64")
    assert res.sgst_amount == Decimal("1797.64")
    assert res.grand_total == Decimal("23569.03")
    assert res.requested_advance_amount == Decimal("7070.71")
    assert (res.grand_total - res.requested_advance_amount) == Decimal("16498.32")
