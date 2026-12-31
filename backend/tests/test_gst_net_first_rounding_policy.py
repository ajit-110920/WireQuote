"""Regression tests locking WireQuote's net-first GST rounding policy (Decision 1 / WQ-S01)."""

from decimal import Decimal
import pytest

from app.services.quotation_calculator import (
    CalculationLineInput,
    calculate_quotation_totals,
)


def test_wq_s01_inclusive_12_34_with_10pct_discount_follows_net_first_policy() -> None:
    """Documented net-first order: strip GST -> round net -> discount net -> recompute GST."""
    res = calculate_quotation_totals(
        [
            CalculationLineInput(
                index=0,
                name="Sample Inclusive Item",
                quantity=Decimal("1"),
                unit_price=Decimal("12.34"),
                discount_type="none",
                discount_value=Decimal("0"),
                tax_treatment="taxable",
                gst_rate=Decimal("18"),
            )
        ],
        gst_pricing_mode="inclusive",
        tax_mode="cgst_sgst",
        company_state="Maharashtra",
        place_of_supply_state="Maharashtra",
        quote_discount_type="percentage",
        quote_discount_value=Decimal("10"),
    )
    assert res.gross_subtotal == Decimal("10.46")
    assert res.quote_discount_amount == Decimal("1.05")
    assert res.taxable_amount == Decimal("9.41")
    assert res.tax_amount == Decimal("1.69")
    assert res.cgst_amount == Decimal("0.85")
    assert res.sgst_amount == Decimal("0.84")
    assert res.cgst_amount + res.sgst_amount == res.tax_amount
    assert res.grand_total == Decimal("11.10")


@pytest.mark.parametrize("tax_mode", ["cgst_sgst", "igst"])
def test_mixed_gst_rates_fractional_quantities_and_allocation_reconciliation(tax_mode: str) -> None:
    """Verify exact sum invariants across mixed GST rates, fractional qtys & discount allocation."""
    lines = [
        CalculationLineInput(0, "Copper Wire 2.5sqmm", Decimal("12.667"), Decimal("52.35"), "percentage", Decimal("2.5"), "taxable", Decimal("18")),
        CalculationLineInput(1, "LED Fixture 20W", Decimal("3.500"), Decimal("449.99"), "none", Decimal("0"), "taxable", Decimal("12")),
        CalculationLineInput(2, "Earthing Electrode", Decimal("0.125"), Decimal("2400.00"), "fixed", Decimal("10.00"), "taxable", Decimal("5")),
        CalculationLineInput(3, "Exempt Item", Decimal("2.000"), Decimal("100.00"), "none", Decimal("0"), "exempt", Decimal("0")),
        CalculationLineInput(4, "Zero-Rated Item", Decimal("1.000"), Decimal("150.00"), "none", Decimal("0"), "zero_rated", Decimal("0")),
    ]
    res = calculate_quotation_totals(
        lines,
        gst_pricing_mode="exclusive",
        tax_mode=tax_mode,  # type: ignore[arg-type]
        company_state="Maharashtra",
        place_of_supply_state="Maharashtra" if tax_mode == "cgst_sgst" else "Karnataka",
        quote_discount_type="percentage",
        quote_discount_value=Decimal("7.5"),
        requested_advance_type="percentage",
        requested_advance_value=Decimal("30"),
    )
    assert sum(it.line_quote_discount for it in res.items) == res.quote_discount_amount
    assert sum(it.line_taxable_amount for it in res.items) == res.taxable_amount
    assert sum(it.line_tax_amount for it in res.items) == res.tax_amount
    assert res.taxable_amount + res.tax_amount == res.grand_total
    if tax_mode == "cgst_sgst":
        assert res.cgst_amount + res.sgst_amount == res.tax_amount
        assert res.igst_amount == Decimal("0.00")
    else:
        assert res.igst_amount == res.tax_amount
        assert res.cgst_amount == Decimal("0.00")
        assert res.sgst_amount == Decimal("0.00")


def test_repeated_inclusive_lines_cumulative_rounding_invariant() -> None:
    """Repeated identical inclusive lines must reconcile header and line sums with zero drift."""
    lines = [
        CalculationLineInput(
            index=i,
            name="Repeated Switch",
            quantity=Decimal("1"),
            unit_price=Decimal("12.34"),
            discount_type="none",
            discount_value=Decimal("0"),
            tax_treatment="taxable",
            gst_rate=Decimal("18"),
        )
        for i in range(7)
    ]
    res = calculate_quotation_totals(
        lines,
        gst_pricing_mode="inclusive",
        tax_mode="cgst_sgst",
        company_state="Maharashtra",
        place_of_supply_state="Maharashtra",
        quote_discount_type="percentage",
        quote_discount_value=Decimal("10"),
    )
    assert sum(it.line_quote_discount for it in res.items) == res.quote_discount_amount
    assert sum(it.line_taxable_amount for it in res.items) == res.taxable_amount
    assert sum(it.line_tax_amount for it in res.items) == res.tax_amount
    assert res.cgst_amount + res.sgst_amount == res.tax_amount
    assert res.taxable_amount + res.tax_amount == res.grand_total
