"""Pure Decimal financial normalization & unit conversion for rate comparisons."""

from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from typing import Any

from app.services.historical.extractor import normalize_unit

MONEY_QUANT = Decimal("0.01")
PCT_QUANT = Decimal("0.01")

# Explicit safe unit conversion factors to canonical base unit (never guesses cross-dimension!)
_UNIT_CONVERSION_MAP: dict[str, tuple[str, Decimal]] = {
    "mtr": ("mtr", Decimal("1")),
    "meter": ("mtr", Decimal("1")),
    "meters": ("mtr", Decimal("1")),
    "metre": ("mtr", Decimal("1")),
    "metres": ("mtr", Decimal("1")),
    "m": ("mtr", Decimal("1")),
    "rmt": ("mtr", Decimal("1")),
    "rm": ("mtr", Decimal("1")),
    "km": ("mtr", Decimal("1000")),
    "cm": ("mtr", Decimal("0.01")),
    "ft": ("mtr", Decimal("0.3048")),
    "nos": ("nos", Decimal("1")),
    "no": ("nos", Decimal("1")),
    "pcs": ("nos", Decimal("1")),
    "pc": ("nos", Decimal("1")),
    "unit": ("nos", Decimal("1")),
    "units": ("nos", Decimal("1")),
    "each": ("nos", Decimal("1")),
    "ea": ("nos", Decimal("1")),
    "set": ("set", Decimal("1")),
    "sets": ("set", Decimal("1")),
    "pair": ("pair", Decimal("1")),
    "pairs": ("pair", Decimal("1")),
    "job": ("job", Decimal("1")),
    "jobs": ("job", Decimal("1")),
    "lot": ("lot", Decimal("1")),
    "ls": ("lot", Decimal("1")),
    "point": ("point", Decimal("1")),
    "points": ("point", Decimal("1")),
    "pt": ("point", Decimal("1")),
    "pts": ("point", Decimal("1")),
    "kg": ("kg", Decimal("1")),
    "kgs": ("kg", Decimal("1")),
    "g": ("kg", Decimal("0.001")),
    "gm": ("kg", Decimal("0.001")),
    "ton": ("kg", Decimal("1000")),
    "sqft": ("sqft", Decimal("1")),
    "sq.ft": ("sqft", Decimal("1")),
    "sqm": ("sqm", Decimal("1")),
    "sq.m": ("sqm", Decimal("1")),
    "coil": ("coil", Decimal("1")),
    "roll": ("roll", Decimal("1")),
    "box": ("box", Decimal("1")),
}


def to_decimal(val: Any) -> Decimal | None:
    if val is None or isinstance(val, bool):
        return None
    try:
        d = Decimal(str(val))
        return d if d.is_finite() else None
    except (InvalidOperation, ValueError, TypeError):
        return None


def round_money(val: Decimal) -> Decimal:
    return val.quantize(MONEY_QUANT, rounding=ROUND_HALF_UP)


def canonical_unit_and_factor(raw_unit: str | None) -> tuple[str | None, Decimal]:
    if not raw_unit or not raw_unit.strip():
        return None, Decimal("1")
    norm = normalize_unit(raw_unit) or raw_unit.strip().lower()
    key = norm.strip().lower().rstrip(".")
    if key in _UNIT_CONVERSION_MAP:
        return _UNIT_CONVERSION_MAP[key]
    return key, Decimal("1")


def convert_rate_between_units(
    unit_rate: Decimal,
    source_unit: str | None,
    target_unit: str | None,
) -> tuple[Decimal | None, str | None]:
    """Convert a per-source-unit rate into a per-target-unit rate ONLY across explicit compatible units.

    Example: INR 450,000 per km -> INR 450.00 per mtr.
    Incompatible units (e.g. mtr vs nos, kg vs mtr) return (None, reason).
    """
    src_base, src_factor = canonical_unit_and_factor(source_unit)
    tgt_base, tgt_factor = canonical_unit_and_factor(target_unit)
    if src_base is None or tgt_base is None:
        # Missing unit on one side: compare as-is only if caller allows; here allow with warning note
        return round_money(unit_rate), None
    if src_base != tgt_base:
        return None, f"Incompatible units: evidence is '{source_unit}', requested '{target_unit}'"
    # rate_per_base = unit_rate / src_factor; rate_per_target = rate_per_base * tgt_factor
    converted = (unit_rate / src_factor) * tgt_factor
    return round_money(converted), None


def normalize_quotation_item_unit_rate(
    *,
    unit_price: Decimal | None,
    quantity: Decimal | None,
    line_taxable_amount: Decimal | None,
    discount_type: str | None,
    discount_value: Decimal | None,
    gst_pricing_mode: str | None,
    gst_rate: Decimal | None,
    quote_discount_ratio: Decimal | None = None,
) -> tuple[Decimal | None, list[str]]:
    """Normalize a historical quotation line to a common net GST-exclusive unit selling rate.

    Prefers authoritative `line_taxable_amount / quantity` whenever available on WireQuote
    quotation_items so item discounts, pro-rata quote discounts, and GST-inclusive extraction
    are NEVER double-deducted.
    """
    notes: list[str] = []
    if quantity is None or quantity <= Decimal("0"):
        return None, ["Missing or non-positive quantity."]

    # Authoritative path: WireQuote quotation_items already store exact post-discount GST-exclusive line_taxable_amount
    if line_taxable_amount is not None and line_taxable_amount >= Decimal("0"):
        net_unit = line_taxable_amount / quantity
        if gst_pricing_mode == "inclusive":
            notes.append("Normalized from GST-inclusive line using authoritative taxable amount.")
        if discount_type and discount_type != "none" and (discount_value or Decimal("0")) > Decimal("0"):
            notes.append("Net of item-level discount.")
        if quote_discount_ratio and quote_discount_ratio > Decimal("0"):
            notes.append("Net of pro-rata quotation discount.")
        return round_money(net_unit), notes

    # Fallback path (e.g. historical extracted item without persisted line_taxable_amount)
    if unit_price is None or unit_price < Decimal("0"):
        return None, ["Missing or invalid unit rate."]

    eff_rate = unit_price
    if gst_pricing_mode == "inclusive" and gst_rate is not None and gst_rate > Decimal("0"):
        eff_rate = eff_rate / (Decimal("1") + gst_rate / Decimal("100"))
        notes.append(f"Removed {gst_rate}% inclusive GST to normalize to exclusive basis.")

    if discount_type == "percentage" and discount_value is not None and discount_value > Decimal("0"):
        if discount_value >= Decimal("100"):
            return None, ["Item discount >= 100% yields non-positive net rate."]
        eff_rate = eff_rate * (Decimal("1") - discount_value / Decimal("100"))
        notes.append(f"Net of {discount_value}% item discount.")
    elif discount_type == "fixed" and discount_value is not None and discount_value > Decimal("0"):
        disc_per_unit = discount_value / quantity
        eff_rate = max(Decimal("0"), eff_rate - disc_per_unit)
        notes.append("Net of fixed item discount.")

    if quote_discount_ratio is not None and Decimal("0") < quote_discount_ratio < Decimal("1"):
        eff_rate = eff_rate * (Decimal("1") - quote_discount_ratio)
        notes.append("Net of pro-rata quotation discount.")

    return round_money(eff_rate), notes


def compute_margin_and_markup(
    selling_price: Decimal,
    cost: Decimal,
) -> tuple[Decimal | None, Decimal | None, Decimal]:
    """Return (gross_margin_pct, markup_pct, gross_profit) keeping margin and markup strictly distinct."""
    profit = round_money(selling_price - cost)
    margin_pct = (
        round_money((profit / selling_price) * Decimal("100"))
        if selling_price > Decimal("0")
        else None
    )
    markup_pct = (
        round_money((profit / cost) * Decimal("100"))
        if cost > Decimal("0")
        else None
    )
    return margin_pct, markup_pct, profit


def compute_target_margin_price(cost: Decimal, target_margin_pct: Decimal) -> Decimal | None:
    """Selling price achieving target gross margin: P = cost / (1 - margin/100)."""
    if cost < Decimal("0") or target_margin_pct < Decimal("0") or target_margin_pct >= Decimal("100"):
        return None
    denom = Decimal("1") - (target_margin_pct / Decimal("100"))
    if denom <= Decimal("0"):
        return None
    return round_money(cost / denom)
