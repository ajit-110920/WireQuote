"""Conservative AI token cost estimation using explicit verified model pricing only."""

from decimal import Decimal, ROUND_HALF_UP

# Published standard per-1M-token USD pricing for explicitly configured models.
# Unknown/unverified models return None so pricing is never fabricated.
_GEMINI_PRICING_PER_1M_USD: dict[str, tuple[Decimal, Decimal]] = {
    "gemini-embedding-001": (Decimal("0.15"), Decimal("0.00")),
}


def estimate_ai_cost_usd(
    *,
    provider: str,
    model: str,
    input_tokens: int | None,
    output_tokens: int | None,
) -> Decimal | None:
    """Return USD cost rounded to 6 decimals when reliable pricing and token counts exist."""
    if provider.strip().lower() != "gemini":
        return None
    if input_tokens is None:
        return None

    normalized_model = model.strip().lower()
    if normalized_model.startswith("models/"):
        normalized_model = normalized_model[len("models/") :]

    rates = _GEMINI_PRICING_PER_1M_USD.get(normalized_model)
    if rates is None:
        return None

    in_rate, out_rate = rates
    out_tok = output_tokens or 0
    if out_rate > Decimal("0") and output_tokens is None:
        return None

    total = (
        (Decimal(input_tokens) * in_rate / Decimal("1000000"))
        + (Decimal(out_tok) * out_rate / Decimal("1000000"))
    ).quantize(Decimal("0.000001"), rounding=ROUND_HALF_UP)
    return total
