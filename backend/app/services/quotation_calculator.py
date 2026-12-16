"""Authoritative Decimal financial calculation & quotation numbering engine.

Calculation Order, Rounding & Tax Assumptions (WireQuote Milestone 3.4):
1. All monetary values use ``decimal.Decimal`` with ``ROUND_HALF_UP`` to ``0.01``
   (paise/cents); quantities support 3 decimal places (``0.001``).
2. Line Base & Item Discount (before quotation discount):
   - In ``exclusive`` pricing mode:
     ``line_gross = round2(quantity * unit_price)``
     ``line_item_discount = round2(line_gross * discount_value / 100)`` (percentage)
       or ``round2(discount_value)`` (fixed, rejected if ``> line_gross``).
     ``line_net_amount = line_gross - line_item_discount``.
   - In ``inclusive`` pricing mode (unit_price includes GST):
     Item discount applies on the inclusive line price first (or rejected if fixed
     discount exceeds inclusive line gross), then GST is stripped by dividing by
     ``(1 + effective_gst_rate / 100)``:
     ``line_net_amount = round2(net_inclusive / (1 + effective_gst_rate / 100))``
     ``line_gross = round2(gross_inclusive / (1 + effective_gst_rate / 100))``
     ``line_item_discount = line_gross - line_net_amount``.
3. Quotation-Level Discount Allocation:
   - Total quote discount ``quote_discount_amount`` is computed from
     ``net_before_quote_discount = sum(line_net_amount)`` (`percentage` or `fixed`,
     rejected if fixed > ``net_before_quote_discount``).
   - Because mixed GST rates (e.g., 18%, 12%, 5%, 0% / exempt / zero-rated) may
     coexist, ``quote_discount_amount`` is allocated proportionally across lines with
     positive ``line_net_amount`` (specifically taxable lines first when total
     taxable net >= quote_discount_amount so taxable bases absorb commercial rebates
     accurately; if the quote has only non-taxable items or quote discount exceeds
     taxable net, allocation spans all positive-net lines).
   - Remainder cents/paise from rounding individual line shares are distributed
     deterministically by largest fractional remainder (then original line order),
     never exceeding any line's ``line_net_amount``.
   - Invariant: ``sum(line_quote_discount) == quote_discount_amount``.
4. Line Tax & GST Split:
   - ``line_taxable_amount = line_net_amount - line_quote_discount``.
   - If ``tax_treatment`` is ``zero_rated`` or ``exempt``, ``gst_rate`` must be ``0``
     and ``line_tax_amount = 0.00``.
   - Otherwise ``line_tax_amount = round2(line_taxable_amount * gst_rate / 100)``.
   - ``line_total = line_taxable_amount + line_tax_amount``.
   - Summary totals: ``taxable_amount = sum(line_taxable_amount)``,
     ``tax_amount = sum(line_tax_amount)``, ``grand_total = taxable_amount + tax_amount``.
5. CGST / SGST vs IGST Place-of-Supply Treatment:
   - Explicitly selected ``cgst_sgst`` splits ``tax_amount`` into
     ``cgst = round2(tax_amount / 2)`` and ``sgst = tax_amount - cgst``
     (exact reconciliation, ``igst = 0.00``).
   - Explicitly selected ``igst`` sets ``igst = tax_amount`` (``cgst = sgst = 0.00``).
   - ``auto`` compares normalized ``company_state`` and ``place_of_supply_state``:
     equal -> ``cgst_sgst``; distinct -> ``igst``. If either state is absent,
     treatment remains ``unassigned`` without silently inferring or altering GST rates.
"""

from dataclasses import dataclass
from datetime import date
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from typing import Literal

from app.schemas.catalogue_common import DECIMAL_HUNDRED, DECIMAL_ZERO

ROUND_2DP = Decimal("0.01")
ROUND_3DP = Decimal("0.001")

DiscountType = Literal["none", "percentage", "fixed"]
TaxTreatment = Literal["taxable", "zero_rated", "exempt"]
GstPricingMode = Literal["exclusive", "inclusive"]
TaxMode = Literal["auto", "cgst_sgst", "igst"]
ResolvedTaxSupply = Literal["cgst_sgst", "igst", "unassigned"]
RequestedAdvanceType = Literal["none", "fixed", "percentage"]


def round2(value: Decimal) -> Decimal:
    """Round a Decimal using financial half-up to 2 decimal places."""
    return value.quantize(ROUND_2DP, rounding=ROUND_HALF_UP)


def round3(value: Decimal) -> Decimal:
    """Round a Decimal quantity using half-up to 3 decimal places."""
    return value.quantize(ROUND_3DP, rounding=ROUND_HALF_UP)


@dataclass(frozen=True)
class CalculationLineInput:
    """Validated numeric inputs for a single quotation line item."""

    index: int
    name: str
    quantity: Decimal
    unit_price: Decimal
    discount_type: DiscountType
    discount_value: Decimal
    tax_treatment: TaxTreatment
    gst_rate: Decimal


@dataclass(frozen=True)
class CalculatedLineResult:
    """Authoritative computed values for one quotation line item."""

    index: int
    quantity: Decimal
    unit_price: Decimal
    discount_type: DiscountType
    discount_value: Decimal
    tax_treatment: TaxTreatment
    gst_rate: Decimal
    line_gross: Decimal
    line_item_discount: Decimal
    line_net_amount: Decimal
    line_quote_discount: Decimal
    line_taxable_amount: Decimal
    line_tax_amount: Decimal
    line_total: Decimal


@dataclass(frozen=True)
class QuotationCalculationResult:
    """Complete authoritative quotation financial summary and line breakdown."""

    gst_pricing_mode: GstPricingMode
    tax_mode: TaxMode
    resolved_tax_supply: ResolvedTaxSupply
    discount_type: DiscountType
    discount_value: Decimal
    gross_subtotal: Decimal
    item_discount_total: Decimal
    net_before_quote_discount: Decimal
    quote_discount_amount: Decimal
    taxable_amount: Decimal
    tax_amount: Decimal
    cgst_amount: Decimal
    sgst_amount: Decimal
    igst_amount: Decimal
    grand_total: Decimal
    requested_advance_type: RequestedAdvanceType = "none"
    requested_advance_value: Decimal = DECIMAL_ZERO
    requested_advance_amount: Decimal = DECIMAL_ZERO
    items: tuple[CalculatedLineResult, ...] = ()


def calculate_requested_advance(
    grand_total: Decimal,
    advance_type: RequestedAdvanceType,
    advance_value: Decimal,
) -> tuple[Decimal, Decimal]:
    """Authoritatively validate and calculate requested advance value and amount."""
    try:
        parsed_val = round2(advance_value)
    except (InvalidOperation, ValueError) as exc:
        raise ValueError("Invalid requested advance value.") from exc

    if parsed_val < DECIMAL_ZERO:
        raise ValueError("Requested advance value cannot be negative.")

    if advance_type == "none":
        return DECIMAL_ZERO, DECIMAL_ZERO

    if advance_type == "fixed":
        if parsed_val > grand_total:
            raise ValueError("Requested advance fixed amount cannot exceed quotation grand total.")
        return parsed_val, parsed_val

    if parsed_val > DECIMAL_HUNDRED:
        raise ValueError("Requested advance percentage cannot exceed 100%.")
    computed = round2((grand_total * parsed_val) / DECIMAL_HUNDRED)
    return parsed_val, computed


def resolve_tax_supply(
    tax_mode: TaxMode,
    company_state: str | None,
    place_of_supply_state: str | None,
) -> ResolvedTaxSupply:
    """Determine intra-state (CGST+SGST) vs inter-state (IGST) supply without guessing."""
    if tax_mode == "cgst_sgst":
        return "cgst_sgst"
    if tax_mode == "igst":
        return "igst"

    c_state = " ".join((company_state or "").strip().lower().split())
    p_state = " ".join((place_of_supply_state or "").strip().lower().split())
    if not c_state or not p_state:
        return "unassigned"
    return "cgst_sgst" if c_state == p_state else "igst"


def _allocate_discount_proportionally(
    eligible_pairs: list[tuple[int, Decimal]],
    total_discount: Decimal,
) -> dict[int, Decimal]:
    """Allocate a total discount amount proportionally to exact paise/cents."""
    allocations: dict[int, Decimal] = {idx: DECIMAL_ZERO for idx, _ in eligible_pairs}
    if total_discount <= DECIMAL_ZERO or not eligible_pairs:
        return allocations

    total_base = sum((base for _, base in eligible_pairs), DECIMAL_ZERO)
    if total_base <= DECIMAL_ZERO:
        return allocations

    remainders: list[tuple[Decimal, int]] = []
    allocated_sum = DECIMAL_ZERO

    for idx, base in eligible_pairs:
        if base <= DECIMAL_ZERO:
            remainders.append((Decimal("-1"), idx))
            continue
        exact_share = (total_discount * base) / total_base
        # Truncate to 0.01 first so remainder distribution never overshoots total_discount
        cent_units = int((exact_share * DECIMAL_HUNDRED).to_integral_value(rounding="ROUND_FLOOR"))
        floored = (Decimal(cent_units) / DECIMAL_HUNDRED).quantize(ROUND_2DP)
        if floored > base:
            floored = base
        allocations[idx] = floored
        allocated_sum += floored
        remainders.append((exact_share - floored, idx))

    leftover_cents = int(((total_discount - allocated_sum) * DECIMAL_HUNDRED).to_integral_value(rounding=ROUND_HALF_UP))
    if leftover_cents > 0:
        # Sort by largest fractional remainder, break ties by lowest line index
        remainders.sort(key=lambda pair: (-pair[0], pair[1]))
        base_map = dict(eligible_pairs)
        guard = 0
        while leftover_cents > 0 and guard < len(remainders) * 3:
            progressed = False
            for _, idx in remainders:
                if leftover_cents == 0:
                    break
                if allocations[idx] + ROUND_2DP <= base_map[idx]:
                    allocations[idx] = (allocations[idx] + ROUND_2DP).quantize(ROUND_2DP)
                    leftover_cents -= 1
                    progressed = True
            if not progressed:
                break
            guard += 1

    return allocations


def calculate_quotation_totals(
    lines: list[CalculationLineInput],
    *,
    gst_pricing_mode: GstPricingMode,
    tax_mode: TaxMode,
    company_state: str | None,
    place_of_supply_state: str | None,
    quote_discount_type: DiscountType,
    quote_discount_value: Decimal,
    requested_advance_type: RequestedAdvanceType = "none",
    requested_advance_value: Decimal = DECIMAL_ZERO,
) -> QuotationCalculationResult:
    """Compute authoritative quotation totals from line inputs and tax/discount rules."""
    resolved_supply = resolve_tax_supply(tax_mode, company_state, place_of_supply_state)

    try:
        q_disc_val = round2(quote_discount_value)
    except (InvalidOperation, ValueError) as exc:
        raise ValueError("Invalid quotation discount value.") from exc

    if q_disc_val < DECIMAL_ZERO:
        raise ValueError("Quotation discount value cannot be negative.")
    if quote_discount_type == "none":
        q_disc_val = DECIMAL_ZERO
    elif quote_discount_type == "percentage" and q_disc_val > DECIMAL_HUNDRED:
        raise ValueError("Quotation percentage discount cannot exceed 100%.")

    # Step 1 & 2: Compute pre-quote-discount line gross, item discount, and net base
    pre_lines: list[dict[str, object]] = []
    for line in lines:
        if line.quantity <= DECIMAL_ZERO:
            raise ValueError(f"Line {line.index + 1} ({line.name}): quantity must be greater than zero.")
        if line.unit_price < DECIMAL_ZERO:
            raise ValueError(f"Line {line.index + 1} ({line.name}): unit price cannot be negative.")
        if line.discount_value < DECIMAL_ZERO:
            raise ValueError(f"Line {line.index + 1} ({line.name}): discount cannot be negative.")
        if line.gst_rate < DECIMAL_ZERO or line.gst_rate > DECIMAL_HUNDRED:
            raise ValueError(f"Line {line.index + 1} ({line.name}): GST rate must be between 0 and 100.")
        if line.tax_treatment in ("zero_rated", "exempt") and line.gst_rate != DECIMAL_ZERO:
            raise ValueError(
                f"Line {line.index + 1} ({line.name}): zero-rated and exempt items must have 0% GST."
            )

        qty = round3(line.quantity)
        rate = round2(line.unit_price)
        disc_type = line.discount_type
        disc_val = DECIMAL_ZERO if disc_type == "none" else round2(line.discount_value)
        gst_rate = DECIMAL_ZERO if line.tax_treatment != "taxable" else round2(line.gst_rate)

        if disc_type == "percentage" and disc_val > DECIMAL_HUNDRED:
            raise ValueError(f"Line {line.index + 1} ({line.name}): item percentage discount cannot exceed 100%.")

        raw_extended = round2(qty * rate)
        if disc_type == "none":
            raw_disc = DECIMAL_ZERO
        elif disc_type == "percentage":
            raw_disc = round2((raw_extended * disc_val) / DECIMAL_HUNDRED)
        else:
            if disc_val > raw_extended:
                raise ValueError(
                    f"Line {line.index + 1} ({line.name}): fixed discount ({disc_val}) exceeds line amount ({raw_extended})."
                )
            raw_disc = disc_val

        net_raw = raw_extended - raw_disc

        if gst_pricing_mode == "inclusive" and gst_rate > DECIMAL_ZERO:
            divisor = Decimal("1") + (gst_rate / DECIMAL_HUNDRED)
            line_gross = round2(raw_extended / divisor)
            line_net = round2(net_raw / divisor)
            if line_net > line_gross:
                line_net = line_gross
            line_item_disc = (line_gross - line_net).quantize(ROUND_2DP)
        else:
            line_gross = raw_extended
            line_item_disc = raw_disc
            line_net = net_raw

        pre_lines.append(
            {
                "index": line.index,
                "quantity": qty,
                "unit_price": rate,
                "discount_type": disc_type,
                "discount_value": disc_val,
                "tax_treatment": line.tax_treatment,
                "gst_rate": gst_rate,
                "line_gross": line_gross,
                "line_item_discount": line_item_disc,
                "line_net": line_net,
            }
        )

    gross_subtotal = sum((row["line_gross"] for row in pre_lines), DECIMAL_ZERO)  # type: ignore[arg-type]
    item_discount_total = sum((row["line_item_discount"] for row in pre_lines), DECIMAL_ZERO)  # type: ignore[arg-type]
    net_before_quote_discount = sum((row["line_net"] for row in pre_lines), DECIMAL_ZERO)  # type: ignore[arg-type]

    # Step 3: Compute & allocate quotation-level discount across eligible items
    if quote_discount_type == "none" or net_before_quote_discount == DECIMAL_ZERO:
        quote_discount_amount = DECIMAL_ZERO
    elif quote_discount_type == "percentage":
        quote_discount_amount = round2((net_before_quote_discount * q_disc_val) / DECIMAL_HUNDRED)
    else:
        if q_disc_val > net_before_quote_discount:
            raise ValueError(
                f"Quotation fixed discount ({q_disc_val}) cannot exceed net subtotal ({net_before_quote_discount})."
            )
        quote_discount_amount = q_disc_val

    taxable_pairs = [
        (int(row["index"]), row["line_net"])  # type: ignore[misc]
        for row in pre_lines
        if row["tax_treatment"] == "taxable" and row["line_net"] > DECIMAL_ZERO  # type: ignore[operator]
    ]
    all_positive_pairs = [
        (int(row["index"]), row["line_net"])  # type: ignore[misc]
        for row in pre_lines
        if row["line_net"] > DECIMAL_ZERO  # type: ignore[operator]
    ]

    taxable_net_sum = sum((base for _, base in taxable_pairs), DECIMAL_ZERO)
    # Allocate strictly across taxable lines when they cover the quote discount;
    # otherwise allocate across all positive-net lines proportionally.
    eligible_pairs = (
        taxable_pairs
        if taxable_pairs and quote_discount_amount <= taxable_net_sum
        else all_positive_pairs
    )
    quote_disc_allocations = _allocate_discount_proportionally(eligible_pairs, quote_discount_amount)

    # Step 4: Final per-line taxable, tax & totals
    calculated_items: list[CalculatedLineResult] = []
    for row in pre_lines:
        idx = int(row["index"])  # type: ignore[arg-type]
        line_net: Decimal = row["line_net"]  # type: ignore[assignment]
        gst_rate: Decimal = row["gst_rate"]  # type: ignore[assignment]
        tax_treatment: TaxTreatment = row["tax_treatment"]  # type: ignore[assignment]

        line_quote_disc = quote_disc_allocations.get(idx, DECIMAL_ZERO)
        line_taxable = (line_net - line_quote_disc).quantize(ROUND_2DP)
        line_tax = (
            DECIMAL_ZERO
            if tax_treatment != "taxable" or gst_rate == DECIMAL_ZERO
            else round2((line_taxable * gst_rate) / DECIMAL_HUNDRED)
        )
        line_total = (line_taxable + line_tax).quantize(ROUND_2DP)

        calculated_items.append(
            CalculatedLineResult(
                index=idx,
                quantity=row["quantity"],  # type: ignore[arg-type]
                unit_price=row["unit_price"],  # type: ignore[arg-type]
                discount_type=row["discount_type"],  # type: ignore[arg-type]
                discount_value=row["discount_value"],  # type: ignore[arg-type]
                tax_treatment=tax_treatment,
                gst_rate=gst_rate,
                line_gross=row["line_gross"],  # type: ignore[arg-type]
                line_item_discount=row["line_item_discount"],  # type: ignore[arg-type]
                line_net_amount=line_net,
                line_quote_discount=line_quote_disc,
                line_taxable_amount=line_taxable,
                line_tax_amount=line_tax,
                line_total=line_total,
            )
        )

    taxable_amount = sum((item.line_taxable_amount for item in calculated_items), DECIMAL_ZERO).quantize(ROUND_2DP)
    tax_amount = sum((item.line_tax_amount for item in calculated_items), DECIMAL_ZERO).quantize(ROUND_2DP)
    grand_total = (taxable_amount + tax_amount).quantize(ROUND_2DP)

    # Step 5: Split CGST + SGST or IGST cleanly without penny mismatch
    if resolved_supply == "cgst_sgst":
        cgst_amount = round2(tax_amount / Decimal("2"))
        sgst_amount = (tax_amount - cgst_amount).quantize(ROUND_2DP)
        igst_amount = DECIMAL_ZERO
    elif resolved_supply == "igst":
        cgst_amount = DECIMAL_ZERO
        sgst_amount = DECIMAL_ZERO
        igst_amount = tax_amount
    else:
        cgst_amount = DECIMAL_ZERO
        sgst_amount = DECIMAL_ZERO
        igst_amount = DECIMAL_ZERO

    norm_adv_val, norm_adv_amount = calculate_requested_advance(
        grand_total,
        requested_advance_type,
        requested_advance_value,
    )

    return QuotationCalculationResult(
        gst_pricing_mode=gst_pricing_mode,
        tax_mode=tax_mode,
        resolved_tax_supply=resolved_supply,
        discount_type=quote_discount_type,
        discount_value=q_disc_val,
        gross_subtotal=round2(gross_subtotal),
        item_discount_total=round2(item_discount_total),
        net_before_quote_discount=round2(net_before_quote_discount),
        quote_discount_amount=round2(quote_discount_amount),
        taxable_amount=taxable_amount,
        tax_amount=tax_amount,
        cgst_amount=cgst_amount,
        sgst_amount=sgst_amount,
        igst_amount=igst_amount,
        grand_total=grand_total,
        requested_advance_type=requested_advance_type,
        requested_advance_value=norm_adv_val,
        requested_advance_amount=norm_adv_amount,
        items=tuple(calculated_items),
    )


def compute_financial_year(quote_date: date, fmt: Literal["YY-YY", "YYYY-YY"] = "YY-YY") -> str:
    """Compute Indian Apr-Mar financial year string matching SQL compute_quotation_financial_year."""
    start_year = quote_date.year if quote_date.month >= 4 else quote_date.year - 1
    end_year = start_year + 1
    if fmt == "YYYY-YY":
        return f"{start_year}-{end_year % 100:02d}"
    return f"{start_year % 100:02d}-{end_year % 100:02d}"


def format_quotation_number_preview(
    *,
    prefix: str,
    separator: str,
    use_financial_year: bool,
    financial_year_format: Literal["YY-YY", "YYYY-YY"],
    sequence_padding: int,
    sequence_number: int,
    quote_date: date | None = None,
) -> str:
    """Preview formatted quotation number using the same delimiter logic as PostgreSQL."""
    cleaned_prefix = prefix.strip() or "WQ-"
    padded = str(sequence_number).zfill(max(2, min(8, sequence_padding)))
    sep = separator or ""

    joiner = sep if sep else ("" if cleaned_prefix[-1] in ("-", "/", "_") else "-")
    if cleaned_prefix[-1] in ("-", "/", "_") and sep and cleaned_prefix[-1] == sep[0]:
        joiner = sep[1:]

    if use_financial_year:
        fy = compute_financial_year(quote_date or date.today(), financial_year_format)
        tail_sep = sep or "-"
        return f"{cleaned_prefix}{joiner}{fy}{tail_sep}{padded}"
    return f"{cleaned_prefix}{joiner}{padded}"
