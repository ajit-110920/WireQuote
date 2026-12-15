"""Indian and multi-currency amount-in-words conversion utilities."""

from decimal import Decimal, InvalidOperation, ROUND_HALF_UP

_ONES = [
    "Zero",
    "One",
    "Two",
    "Three",
    "Four",
    "Five",
    "Six",
    "Seven",
    "Eight",
    "Nine",
    "Ten",
    "Eleven",
    "Twelve",
    "Thirteen",
    "Fourteen",
    "Fifteen",
    "Sixteen",
    "Seventeen",
    "Eighteen",
    "Nineteen",
]

_TENS = [
    "",
    "",
    "Twenty",
    "Thirty",
    "Forty",
    "Fifty",
    "Sixty",
    "Seventy",
    "Eighty",
    "Ninety",
]

_CURRENCY_UNITS: dict[str, tuple[str, str, str, str, int]] = {
    # code: (major_singular, major_plural, minor_singular, minor_plural, decimal_places)
    "INR": ("Rupee", "Rupees", "Paisa", "Paise", 2),
    "USD": ("Dollar", "Dollars", "Cent", "Cents", 2),
    "EUR": ("Euro", "Euros", "Cent", "Cents", 2),
    "GBP": ("Pound", "Pounds", "Penny", "Pence", 2),
    "AUD": ("Australian Dollar", "Australian Dollars", "Cent", "Cents", 2),
    "CAD": ("Canadian Dollar", "Canadian Dollars", "Cent", "Cents", 2),
    "NZD": ("New Zealand Dollar", "New Zealand Dollars", "Cent", "Cents", 2),
    "SGD": ("Singapore Dollar", "Singapore Dollars", "Cent", "Cents", 2),
    "AED": ("Dirham", "Dirhams", "Fils", "Fils", 2),
    "JPY": ("Yen", "Yen", "Sen", "Sen", 0),
}

_MAX_SUPPORTED_AMOUNT = Decimal("999999999999.99")


def _two_digits_to_words(n: int) -> str:
    if n < 20:
        return _ONES[n]
    tens, ones = divmod(n, 10)
    if ones == 0:
        return _TENS[tens]
    return f"{_TENS[tens]}-{_ONES[ones]}"


def _three_digits_to_words(n: int) -> str:
    hundreds, remainder = divmod(n, 100)
    parts: list[str] = []
    if hundreds:
        parts.append(f"{_ONES[hundreds]} Hundred")
    if remainder:
        parts.append(_two_digits_to_words(remainder))
    return " ".join(parts)


def integer_to_indian_words(n: int) -> str:
    """Convert a non-negative integer into Indian numbering words (Crore/Lakh/Thousand)."""
    if n < 0:
        raise ValueError("Amount cannot be negative.")
    if n == 0:
        return "Zero"

    parts: list[str] = []

    crore, remainder = divmod(n, 10_000_000)
    if crore:
        # Support values >= 100 Crore recursively in Indian system
        crore_words = integer_to_indian_words(crore)
        parts.append(f"{crore_words} Crore")

    lakh, remainder = divmod(remainder, 100_000)
    if lakh:
        parts.append(f"{_two_digits_to_words(lakh)} Lakh")

    thousand, remainder = divmod(remainder, 1_000)
    if thousand:
        parts.append(f"{_two_digits_to_words(thousand)} Thousand")

    if remainder:
        parts.append(_three_digits_to_words(remainder))

    return " ".join(parts)


def integer_to_international_words(n: int) -> str:
    """Convert a non-negative integer into international words (Billion/Million/Thousand)."""
    if n < 0:
        raise ValueError("Amount cannot be negative.")
    if n == 0:
        return "Zero"

    scales = [
        (1_000_000_000_000, "Trillion"),
        (1_000_000_000, "Billion"),
        (1_000_000, "Million"),
        (1_000, "Thousand"),
    ]
    remainder = n
    parts: list[str] = []
    for divisor, label in scales:
        chunk, remainder = divmod(remainder, divisor)
        if chunk:
            parts.append(f"{_three_digits_to_words(chunk)} {label}")
    if remainder:
        parts.append(_three_digits_to_words(remainder))
    return " ".join(parts)


def amount_in_words(amount: Decimal | str | int, currency_code: str = "INR") -> str:
    """Convert a monetary amount into formatted words appropriate for the currency."""
    try:
        dec = amount if isinstance(amount, Decimal) else Decimal(str(amount).strip())
    except (InvalidOperation, ValueError) as exc:
        raise ValueError("Invalid monetary amount.") from exc

    if not dec.is_finite():
        raise ValueError("Amount must be finite.")
    if dec < Decimal("0"):
        raise ValueError("Amount cannot be negative.")
    if dec > _MAX_SUPPORTED_AMOUNT:
        raise ValueError("Amount exceeds supported quotation maximum.")

    code = (currency_code or "INR").strip().upper() or "INR"
    major_s, major_p, minor_s, minor_p, dp = _CURRENCY_UNITS.get(
        code, (code, code, "Cent", "Cents", 2)
    )

    quant = Decimal("1") if dp == 0 else Decimal("0.01")
    rounded = dec.quantize(quant, rounding=ROUND_HALF_UP)

    if dp == 0:
        major_val = int(rounded)
        minor_val = 0
    else:
        total_minor = int((rounded * 100).to_integral_value(rounding=ROUND_HALF_UP))
        major_val, minor_val = divmod(total_minor, 100)

    use_indian = code == "INR"
    to_words = integer_to_indian_words if use_indian else integer_to_international_words

    if use_indian:
        # Indian contractor standard puts currency before words:
        # "Rupees One Lakh Twenty-Five Thousand Four Hundred Fifty and Seventy-Five Paise Only"
        major_label = major_p if major_val == 0 else (major_s if major_val == 1 else major_p)
        major_words = f"{major_label} {to_words(major_val)}"
        if minor_val > 0:
            minor_label = minor_s if minor_val == 1 else minor_p
            return f"{major_words} and {to_words(minor_val)} {minor_label} Only"
        return f"{major_words} Only"

    major_label = major_s if major_val == 1 else major_p
    major_words = f"{to_words(major_val)} {major_label}"
    if minor_val > 0:
        minor_label = minor_s if minor_val == 1 else minor_p
        return f"{major_words} and {to_words(minor_val)} {minor_label} Only"
    return f"{major_words} Only"
