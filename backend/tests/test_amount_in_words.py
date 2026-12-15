"""Comprehensive unit tests for Indian and multi-currency amount-in-words conversion."""

from decimal import Decimal
import pytest

from app.services.amount_in_words import (
    amount_in_words,
    integer_to_indian_words,
    integer_to_international_words,
)


def test_prompt_reference_example() -> None:
    assert (
        amount_in_words(Decimal("125450.75"), "INR")
        == "Rupees One Lakh Twenty-Five Thousand Four Hundred Fifty and Seventy-Five Paise Only"
    )


@pytest.mark.parametrize(
    ("value", "currency", "expected"),
    [
        (Decimal("0.00"), "INR", "Rupees Zero Only"),
        ("0", "INR", "Rupees Zero Only"),
        (Decimal("1.00"), "INR", "Rupee One Only"),
        (Decimal("1.01"), "INR", "Rupee One and One Paisa Only"),
        (Decimal("0.50"), "INR", "Rupees Zero and Fifty Paise Only"),
        (Decimal("999.99"), "INR", "Rupees Nine Hundred Ninety-Nine and Ninety-Nine Paise Only"),
        (Decimal("100000.00"), "INR", "Rupees One Lakh Only"),
        (Decimal("10000000.00"), "INR", "Rupees One Crore Only"),
        (
            Decimal("1234567890.25"),
            "INR",
            "Rupees One Hundred Twenty-Three Crore Forty-Five Lakh Sixty-Seven Thousand Eight Hundred Ninety and Twenty-Five Paise Only",
        ),
        (
            Decimal("99999999999.99"),
            "INR",
            "Rupees Nine Thousand Nine Hundred Ninety-Nine Crore Ninety-Nine Lakh Ninety-Nine Thousand Nine Hundred Ninety-Nine and Ninety-Nine Paise Only",
        ),
        # Half-up rounding edge check
        (Decimal("100.005"), "INR", "Rupees One Hundred and One Paisa Only"),
        # Multi-currency support
        (Decimal("2450.15"), "USD", "Two Thousand Four Hundred Fifty Dollars and Fifteen Cents Only"),
        (Decimal("1.01"), "GBP", "One Pound and One Penny Only"),
        (Decimal("1500"), "JPY", "One Thousand Five Hundred Yen Only"),
        (Decimal("500.00"), "EUR", "Five Hundred Euros Only"),
    ],
)
def test_amount_in_words_variants(value: Decimal | str, currency: str, expected: str) -> None:
    assert amount_in_words(value, currency) == expected


def test_amount_in_words_validation_errors() -> None:
    with pytest.raises(ValueError, match="negative"):
        amount_in_words(Decimal("-1.00"), "INR")

    with pytest.raises(ValueError, match="Invalid"):
        amount_in_words("not-a-number", "INR")

    with pytest.raises(ValueError, match="exceeds supported"):
        amount_in_words(Decimal("9999999999999.99"), "INR")

    with pytest.raises(ValueError, match="negative"):
        integer_to_indian_words(-5)

    with pytest.raises(ValueError, match="negative"):
        integer_to_international_words(-1)
