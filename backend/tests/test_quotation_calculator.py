"""Comprehensive unit tests for WireQuote Decimal quotation calculation & numbering engine."""

from datetime import date
from decimal import Decimal

import pytest

from app.services.quotation_calculator import (
    CalculationLineInput,
    calculate_quotation_totals,
    compute_financial_year,
    format_quotation_number_preview,
)


def _line(
    idx: int,
    name: str,
    qty: str,
    price: str,
    *,
    discount_type: str = "none",
    discount_value: str = "0.00",
    tax_treatment: str = "taxable",
    gst_rate: str = "18.00",
) -> CalculationLineInput:
    return CalculationLineInput(
        index=idx,
        name=name,
        quantity=Decimal(qty),
        unit_price=Decimal(price),
        discount_type=discount_type,  # type: ignore[arg-type]
        discount_value=Decimal(discount_value),
        tax_treatment=tax_treatment,  # type: ignore[arg-type]
        gst_rate=Decimal(gst_rate),
    )


def test_fractional_quantities_discounts_and_company_default_12_percent() -> None:
    """Verify exact Decimal half-up math with fractional metres and 12% default GST."""
    result = calculate_quotation_totals(
        [
            _line(0, "2.5sqmm Cable", "12.345", "19.99", gst_rate="12.00"),
            _line(
                1,
                "Conduit Installation",
                "4.500",
                "150.00",
                discount_type="percentage",
                discount_value="10.00",
                gst_rate="12.00",
            ),
        ],
        gst_pricing_mode="exclusive",
        tax_mode="auto",
        company_state="Maharashtra",
        place_of_supply_state="Maharashtra",
        quote_discount_type="none",
        quote_discount_value=Decimal("0.00"),
    )

    # Line 0: 12.345 * 19.99 = 246.77655 -> 246.78
    assert result.items[0].line_gross == Decimal("246.78")
    assert result.items[0].line_tax_amount == Decimal("29.61")
    # Line 1: 4.500 * 150 = 675.00, 10% disc = 67.50, net = 607.50, tax @12% = 72.90
    assert result.items[1].line_net_amount == Decimal("607.50")
    assert result.items[1].line_tax_amount == Decimal("72.90")

    assert result.gross_subtotal == Decimal("921.78")
    assert result.item_discount_total == Decimal("67.50")
    assert result.taxable_amount == Decimal("854.28")
    assert result.tax_amount == Decimal("102.51")
    assert result.resolved_tax_supply == "cgst_sgst"
    # Odd paise 102.51 splits cleanly: CGST 51.26 + SGST 51.25 = 102.51
    assert result.cgst_amount == Decimal("51.26")
    assert result.sgst_amount == Decimal("51.25")
    assert result.igst_amount == Decimal("0.00")
    assert result.grand_total == Decimal("956.79")


def test_mixed_gst_rates_proportional_quote_discount_with_paise_reconciliation() -> None:
    """Fixed quote discount allocates across taxable items with exact cent reconciliation."""
    result = calculate_quotation_totals(
        [
            _line(0, "Switchgear 18%", "1", "100.00", gst_rate="18.00"),
            _line(1, "Earthing Kit 5%", "1", "100.00", gst_rate="5.00"),
            _line(2, "Utility Fee Exempt", "1", "100.00", tax_treatment="exempt", gst_rate="0.00"),
        ],
        gst_pricing_mode="exclusive",
        tax_mode="igst",
        company_state="Maharashtra",
        place_of_supply_state="Karnataka",
        quote_discount_type="fixed",
        quote_discount_value=Decimal("20.01"),
    )

    # Exempt line stays 100.00; quote_discount 20.01 splits cleanly across two 100.00 taxable lines -> 10.01 & 10.00
    assert result.quote_discount_amount == Decimal("20.01")
    assert (
        result.items[0].line_quote_discount + result.items[1].line_quote_discount
        == Decimal("20.01")
    )
    assert result.items[2].line_quote_discount == Decimal("0.00")
    assert result.items[2].line_tax_amount == Decimal("0.00")
    assert result.taxable_amount == Decimal("279.99")
    assert result.tax_amount == Decimal("20.70")
    assert result.grand_total == Decimal("300.69")
    assert result.resolved_tax_supply == "igst"
    assert result.igst_amount == Decimal("20.70")
    assert result.cgst_amount == Decimal("0.00")


def test_gst_inclusive_pricing_zero_rated_and_unassigned_place_of_supply() -> None:
    """Inclusive pricing extracts base GST without guessing missing place-of-supply state."""
    result = calculate_quotation_totals(
        [
            _line(0, "Panel Box Inc", "2", "118.00", gst_rate="18.00"),
            _line(1, "Export Cable", "1", "500.00", tax_treatment="zero_rated", gst_rate="0.00"),
        ],
        gst_pricing_mode="inclusive",
        tax_mode="auto",
        company_state=None,
        place_of_supply_state="Gujarat",
        quote_discount_type="percentage",
        quote_discount_value=Decimal("10.00"),
    )

    # Panel Box exclusive net: 236 / 1.18 = 200.00
    assert result.items[0].line_net_amount == Decimal("200.00")
    # Net before quote disc = 200 + 500 = 700, 10% quote disc = 70.00 (absorbed by taxable line 0)
    assert result.quote_discount_amount == Decimal("70.00")
    assert result.items[0].line_taxable_amount == Decimal("130.00")
    assert result.items[0].line_tax_amount == Decimal("23.40")
    assert result.items[1].line_taxable_amount == Decimal("500.00")
    assert result.items[1].line_tax_amount == Decimal("0.00")
    # Missing company_state -> does NOT silently invent CGST vs IGST split
    assert result.resolved_tax_supply == "unassigned"
    assert result.tax_amount == Decimal("23.40")
    assert result.cgst_amount == Decimal("0.00")
    assert result.igst_amount == Decimal("0.00")
    assert result.grand_total == Decimal("653.40")


def test_large_industrial_project_values_preserve_exact_precision() -> None:
    result = calculate_quotation_totals(
        [
            _line(
                0,
                "HT Transformer 2500kVA",
                "12.500",
                "1250000.55",
                discount_type="fixed",
                discount_value="50000.00",
                gst_rate="18.00",
            ),
        ],
        gst_pricing_mode="exclusive",
        tax_mode="igst",
        company_state="Maharashtra",
        place_of_supply_state="Delhi",
        quote_discount_type="percentage",
        quote_discount_value=Decimal("2.50"),
    )

    # 12.500 * 1250000.55 = 15625006.875 -> 15625006.88
    assert result.gross_subtotal == Decimal("15625006.88")
    assert result.item_discount_total == Decimal("50000.00")
    assert result.net_before_quote_discount == Decimal("15575006.88")
    assert result.quote_discount_amount == Decimal("389375.17")
    assert result.taxable_amount == Decimal("15185631.71")
    assert result.tax_amount == Decimal("2733413.71")
    assert result.grand_total == Decimal("17919045.42")


@pytest.mark.parametrize(
    "kwargs",
    [
        {"qty": "0", "price": "100.00"},
        {"qty": "-1.5", "price": "100.00"},
        {"qty": "1", "price": "-10.00"},
        {"qty": "1", "price": "50.00", "discount_type": "fixed", "discount_value": "50.01"},
        {"qty": "1", "price": "50.00", "discount_type": "percentage", "discount_value": "101.00"},
        {"qty": "1", "price": "50.00", "tax_treatment": "exempt", "gst_rate": "18.00"},
        {"qty": "1", "price": "50.00", "gst_rate": "105.00"},
    ],
)
def test_invalid_calculation_inputs_raise_value_error(kwargs: dict[str, str]) -> None:
    line = _line(
        0,
        "Invalid Test Line",
        kwargs.get("qty", "1"),
        kwargs.get("price", "10.00"),
        discount_type=kwargs.get("discount_type", "none"),
        discount_value=kwargs.get("discount_value", "0.00"),
        tax_treatment=kwargs.get("tax_treatment", "taxable"),
        gst_rate=kwargs.get("gst_rate", "18.00"),
    )
    with pytest.raises(ValueError):
        calculate_quotation_totals(
            [line],
            gst_pricing_mode="exclusive",
            tax_mode="auto",
            company_state="MH",
            place_of_supply_state="MH",
            quote_discount_type="none",
            quote_discount_value=Decimal("0.00"),
        )


def test_financial_year_boundary_and_number_preview_formatting() -> None:
    assert compute_financial_year(date(2026, 3, 31), "YY-YY") == "25-26"
    assert compute_financial_year(date(2026, 4, 1), "YY-YY") == "26-27"
    assert compute_financial_year(date(2026, 12, 14), "YYYY-YY") == "2026-27"

    assert (
        format_quotation_number_preview(
            prefix="WQ-",
            separator="-",
            use_financial_year=True,
            financial_year_format="YY-YY",
            sequence_padding=4,
            sequence_number=1,
            quote_date=date(2026, 12, 14),
        )
        == "WQ-26-27-0001"
    )
    assert (
        format_quotation_number_preview(
            prefix="ELX",
            separator="/",
            use_financial_year=False,
            financial_year_format="YY-YY",
            sequence_padding=5,
            sequence_number=42,
        )
        == "ELX/00042"
    )


def _plpgsql_equivalent_calc(
    lines: list[CalculationLineInput],
    *,
    gst_pricing_mode: str,
    tax_mode: str,
    company_state: str | None,
    place_of_supply_state: str | None,
    discount_type: str,
    discount_value: Decimal,
) -> dict[str, Decimal | str]:
    """Exact mirror of PostgreSQL 0009 numeric PL/pgSQL formulas for parity assertions."""
    from decimal import ROUND_FLOOR, ROUND_HALF_UP

    def pg_round2(val: Decimal) -> Decimal:
        # PostgreSQL round(numeric, 2) for >=0 equals ROUND_HALF_UP
        return val.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)

    def pg_round3(val: Decimal) -> Decimal:
        return val.quantize(Decimal("0.001"), rounding=ROUND_HALF_UP)

    pre: list[dict[str, object]] = []
    gross_subtotal = Decimal("0.00")
    item_discount_total = Decimal("0.00")
    net_before_qdisc = Decimal("0.00")
    taxable_net_sum = Decimal("0.00")

    for ln in lines:
        q = pg_round3(ln.quantity)
        r = pg_round2(ln.unit_price)
        gst = Decimal("0.00") if ln.tax_treatment != "taxable" else pg_round2(ln.gst_rate)
        raw_ext = pg_round2(q * r)
        if ln.discount_type == "none":
            raw_disc = Decimal("0.00")
        elif ln.discount_type == "percentage":
            raw_disc = pg_round2((raw_ext * pg_round2(ln.discount_value)) / Decimal("100"))
        else:
            raw_disc = pg_round2(ln.discount_value)
        net_raw = raw_ext - raw_disc
        if gst_pricing_mode == "inclusive" and gst > Decimal("0.00"):
            divisor = Decimal("1") + (gst / Decimal("100"))
            l_gross = pg_round2(raw_ext / divisor)
            l_net = min(l_gross, pg_round2(net_raw / divisor))
            l_disc = l_gross - l_net
        else:
            l_gross = raw_ext
            l_disc = raw_disc
            l_net = net_raw

        gross_subtotal += l_gross
        item_discount_total += l_disc
        net_before_qdisc += l_net
        if ln.tax_treatment == "taxable" and l_net > 0:
            taxable_net_sum += l_net
        pre.append({"net": l_net, "gst": gst, "treatment": ln.tax_treatment, "pos": len(pre) + 1})

    qdisc_val = Decimal("0.00") if discount_type == "none" else pg_round2(discount_value)
    if discount_type == "none" or net_before_qdisc == Decimal("0.00"):
        qdisc_amt = Decimal("0.00")
    elif discount_type == "percentage":
        qdisc_amt = pg_round2((net_before_qdisc * qdisc_val) / Decimal("100"))
    else:
        qdisc_amt = qdisc_val

    use_taxable_only = taxable_net_sum > Decimal("0.00") and qdisc_amt <= taxable_net_sum
    eligible_sum = taxable_net_sum if use_taxable_only else net_before_qdisc

    allocs = [Decimal("0.00") for _ in pre]
    if qdisc_amt > Decimal("0.00") and eligible_sum > Decimal("0.00"):
        alloc_sum = Decimal("0.00")
        rems: list[tuple[Decimal, int]] = []
        for idx, row in enumerate(pre):
            net_v: Decimal = row["net"]  # type: ignore[assignment]
            if net_v > 0 and (not use_taxable_only or row["treatment"] == "taxable"):
                exact = (qdisc_amt * net_v) / eligible_sum
                fl = min(net_v, (exact * Decimal("100")).quantize(Decimal("1"), rounding=ROUND_FLOOR) / Decimal("100"))
                allocs[idx] = fl
                alloc_sum += fl
                rems.append((exact - fl, idx))
        leftover = int(((qdisc_amt - alloc_sum) * Decimal("100")).quantize(Decimal("1"), rounding=ROUND_HALF_UP))
        rems.sort(key=lambda x: (-x[0], x[1]))
        while leftover > 0:
            progressed = False
            for _, idx in rems:
                if leftover <= 0:
                    break
                if allocs[idx] + Decimal("0.01") <= pre[idx]["net"]:  # type: ignore[operator]
                    allocs[idx] += Decimal("0.01")
                    leftover -= 1
                    progressed = True
            if not progressed:
                break

    taxable_amount = Decimal("0.00")
    tax_amount = Decimal("0.00")
    for idx, row in enumerate(pre):
        l_taxable = row["net"] - allocs[idx]  # type: ignore[operator]
        l_tax = (
            Decimal("0.00")
            if row["treatment"] != "taxable" or row["gst"] == Decimal("0.00")
            else pg_round2((l_taxable * row["gst"]) / Decimal("100"))  # type: ignore[operator]
        )
        taxable_amount += l_taxable
        tax_amount += l_tax

    grand_total = taxable_amount + tax_amount
    norm_c = " ".join((company_state or "").strip().lower().split())
    norm_p = " ".join((place_of_supply_state or "").strip().lower().split())
    supply = (
        "cgst_sgst"
        if tax_mode == "cgst_sgst"
        else ("igst" if tax_mode == "igst" else ("cgst_sgst" if norm_c and norm_p and norm_c == norm_p else ("igst" if norm_c and norm_p else "unassigned")))
    )
    cgst = pg_round2(tax_amount / Decimal("2")) if supply == "cgst_sgst" else Decimal("0.00")
    sgst = tax_amount - cgst if supply == "cgst_sgst" else Decimal("0.00")
    igst = tax_amount if supply == "igst" else Decimal("0.00")
    return {
        "gross_subtotal": gross_subtotal,
        "item_discount_total": item_discount_total,
        "net_before_quote_discount": net_before_qdisc,
        "quote_discount_amount": qdisc_amt,
        "taxable_amount": taxable_amount,
        "tax_amount": tax_amount,
        "cgst_amount": cgst,
        "sgst_amount": sgst,
        "igst_amount": igst,
        "grand_total": grand_total,
        "resolved_tax_supply": supply,
    }


@pytest.mark.parametrize(
    "scenario",
    [
        {
            "name": "exclusive_mixed_tax_fixed_quote_discount_cgst",
            "lines": [
                _line(0, "Item A", "12.345", "19.99", gst_rate="18.00"),
                _line(1, "Item B", "3.250", "105.55", discount_type="fixed", discount_value="15.05", gst_rate="12.00"),
                _line(2, "Exempt", "1.000", "250.00", tax_treatment="exempt", gst_rate="0.00"),
            ],
            "gst_pricing_mode": "exclusive",
            "tax_mode": "auto",
            "company_state": "Maharashtra",
            "place_of_supply_state": "Maharashtra",
            "discount_type": "fixed",
            "discount_value": Decimal("33.37"),
        },
        {
            "name": "inclusive_mixed_gst_percentage_quote_discount_igst",
            "lines": [
                _line(0, "Switchboard Inc", "2.500", "1180.00", discount_type="percentage", discount_value="7.50", gst_rate="18.00"),
                _line(1, "Wiring Inc", "4.000", "560.00", gst_rate="12.00"),
                _line(2, "Zero Rated", "1.500", "300.00", tax_treatment="zero_rated", gst_rate="0.00"),
            ],
            "gst_pricing_mode": "inclusive",
            "tax_mode": "auto",
            "company_state": "Maharashtra",
            "place_of_supply_state": "Karnataka",
            "discount_type": "percentage",
            "discount_value": Decimal("5.50"),
        },
        {
            "name": "quote_discount_exceeding_taxable_falls_back_across_all_lines",
            "lines": [
                _line(0, "Taxable Small", "1.000", "50.00", gst_rate="18.00"),
                _line(1, "Exempt Large", "1.000", "500.00", tax_treatment="exempt", gst_rate="0.00"),
            ],
            "gst_pricing_mode": "exclusive",
            "tax_mode": "cgst_sgst",
            "company_state": None,
            "place_of_supply_state": None,
            "discount_type": "fixed",
            "discount_value": Decimal("110.00"),
        },
        {
            "name": "empty_items_zero_totals",
            "lines": [],
            "gst_pricing_mode": "exclusive",
            "tax_mode": "auto",
            "company_state": None,
            "place_of_supply_state": None,
            "discount_type": "none",
            "discount_value": Decimal("0.00"),
        },
        {
            "name": "half_up_dot_xx5_and_odd_paise_split",
            "lines": [
                _line(0, "Precision Probe", "0.500", "10.01", gst_rate="5.00"),
                _line(1, "Second Probe", "0.333", "33.35", gst_rate="28.00"),
            ],
            "gst_pricing_mode": "exclusive",
            "tax_mode": "cgst_sgst",
            "company_state": "Tamil Nadu",
            "place_of_supply_state": "Tamil Nadu",
            "discount_type": "percentage",
            "discount_value": Decimal("2.50"),
        },
    ],
)
def test_python_vs_postgresql_plpgsql_calculation_parity(scenario: dict) -> None:
    """Confirm Python calculation engine and 0009 PL/pgSQL formulas produce bit-exact results."""
    py_res = calculate_quotation_totals(
        scenario["lines"],
        gst_pricing_mode=scenario["gst_pricing_mode"],
        tax_mode=scenario["tax_mode"],
        company_state=scenario["company_state"],
        place_of_supply_state=scenario["place_of_supply_state"],
        quote_discount_type=scenario["discount_type"],
        quote_discount_value=scenario["discount_value"],
    )
    pg_res = _plpgsql_equivalent_calc(
        scenario["lines"],
        gst_pricing_mode=scenario["gst_pricing_mode"],
        tax_mode=scenario["tax_mode"],
        company_state=scenario["company_state"],
        place_of_supply_state=scenario["place_of_supply_state"],
        discount_type=scenario["discount_type"],
        discount_value=scenario["discount_value"],
    )

    assert py_res.gross_subtotal == pg_res["gross_subtotal"]
    assert py_res.item_discount_total == pg_res["item_discount_total"]
    assert py_res.net_before_quote_discount == pg_res["net_before_quote_discount"]
    assert py_res.quote_discount_amount == pg_res["quote_discount_amount"]
    assert py_res.taxable_amount == pg_res["taxable_amount"]
    assert py_res.tax_amount == pg_res["tax_amount"]
    assert py_res.cgst_amount == pg_res["cgst_amount"]
    assert py_res.sgst_amount == pg_res["sgst_amount"]
    assert py_res.igst_amount == pg_res["igst_amount"]
    assert py_res.grand_total == pg_res["grand_total"]
    assert py_res.resolved_tax_supply == pg_res["resolved_tax_supply"]

    # Header-vs-item reconciliation invariants
    assert py_res.net_before_quote_discount == py_res.gross_subtotal - py_res.item_discount_total
    assert py_res.taxable_amount == py_res.net_before_quote_discount - py_res.quote_discount_amount
    assert py_res.grand_total == py_res.taxable_amount + py_res.tax_amount
    assert sum((i.line_quote_discount for i in py_res.items), Decimal("0.00")) == py_res.quote_discount_amount
    assert sum((i.line_taxable_amount for i in py_res.items), Decimal("0.00")) == py_res.taxable_amount
    assert sum((i.line_tax_amount for i in py_res.items), Decimal("0.00")) == py_res.tax_amount


def test_requested_advance_calculation_and_postgresql_parity() -> None:
    """Validate requested advance (none, percentage, fixed) Decimal arithmetic and bounds."""
    from decimal import ROUND_HALF_UP
    from app.services.quotation_calculator import calculate_requested_advance

    lines = [_line(0, "MCCB Feeder Panel", "2", "12500.00", gst_rate="18.00")]
    calc_pct = calculate_quotation_totals(
        lines,
        gst_pricing_mode="exclusive",
        tax_mode="cgst_sgst",
        company_state="MH",
        place_of_supply_state="MH",
        quote_discount_type="none",
        quote_discount_value=Decimal("0"),
        requested_advance_type="percentage",
        requested_advance_value=Decimal("40.00"),
    )
    assert calc_pct.grand_total == Decimal("29500.00")
    assert calc_pct.requested_advance_amount == Decimal("11800.00")

    # Fractional percentage parity with PostgreSQL round(grand_total * pct / 100.0, 2)
    calc_odd = calculate_quotation_totals(
        [_line(0, "Termination Kit", "1", "1001.00", gst_rate="18.00")],
        gst_pricing_mode="exclusive",
        tax_mode="igst",
        company_state="MH",
        place_of_supply_state="GJ",
        quote_discount_type="none",
        quote_discount_value=Decimal("0"),
        requested_advance_type="percentage",
        requested_advance_value=Decimal("33.33"),
    )
    pg_adv = (calc_odd.grand_total * Decimal("33.33") / Decimal("100")).quantize(
        Decimal("0.01"), rounding=ROUND_HALF_UP
    )
    assert calc_odd.requested_advance_amount == pg_adv

    # Fixed advance capped cleanly against grand_total
    _, fixed_ok = calculate_requested_advance(
        grand_total=Decimal("5000.00"),
        advance_type="fixed",
        advance_value=Decimal("5000.00"),
    )
    assert fixed_ok == Decimal("5000.00")

    with pytest.raises(ValueError, match="exceed"):
        calculate_requested_advance(
            grand_total=Decimal("5000.00"),
            advance_type="fixed",
            advance_value=Decimal("5000.01"),
        )
    with pytest.raises(ValueError, match="100%"):
        calculate_requested_advance(
            grand_total=Decimal("5000.00"),
            advance_type="percentage",
            advance_value=Decimal("100.01"),
        )
    assert (
        calculate_requested_advance(
            grand_total=Decimal("5000.00"),
            advance_type="none",
            advance_value=Decimal("0"),
        )[1]
        == Decimal("0.00")
    )
