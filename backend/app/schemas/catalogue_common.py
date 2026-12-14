"""Shared Pydantic schemas and strict Decimal parsing helpers for WireQuote catalogues."""

from datetime import datetime
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator

CatalogueStatusFilter = Literal["active", "archived", "all"]
SortDirection = Literal["asc", "desc"]
ImportRowStatus = Literal[
    "valid",
    "error",
    "duplicate_in_file",
    "duplicate_existing",
]

DECIMAL_ZERO = Decimal("0.00")
DECIMAL_HUNDRED = Decimal("100.00")
DECIMAL_QUANT = Decimal("0.01")


def clean_optional_text(value: str | None) -> str | None:
    """Trim whitespace and convert blank strings to None."""
    if value is None:
        return None
    cleaned = value.strip()
    return cleaned or None


def parse_strict_decimal(
    value: object,
    *,
    field_name: str,
    allow_none: bool = False,
    min_value: Decimal = DECIMAL_ZERO,
    max_value: Decimal | None = None,
) -> Decimal | None:
    """Parse monetary/rate input as quantized Decimal without binary float drift."""
    if value is None or (isinstance(value, str) and not value.strip()):
        if allow_none:
            return None
        raise ValueError(f"{field_name} is required.")

    if isinstance(value, bool):
        raise ValueError(f"{field_name} must be a valid decimal number.")

    try:
        dec = value if isinstance(value, Decimal) else Decimal(str(value).strip())
    except (InvalidOperation, ValueError) as exc:
        raise ValueError(f"{field_name} must be a valid decimal number.") from exc

    if not dec.is_finite():
        raise ValueError(f"{field_name} must be a finite decimal number.")

    if dec < min_value:
        raise ValueError(f"{field_name} cannot be less than {min_value}.")

    if max_value is not None and dec > max_value:
        raise ValueError(f"{field_name} cannot exceed {max_value}.")

    return dec.quantize(DECIMAL_QUANT, rounding=ROUND_HALF_UP)


class CatalogueCategoryCreateRequest(BaseModel):
    """Payload to create a company-scoped catalogue category."""

    model_config = ConfigDict(extra="forbid")

    name: str = Field(min_length=1, max_length=80)
    description: str | None = Field(default=None, max_length=400)

    @field_validator("name")
    @classmethod
    def validate_name(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("Category name cannot be blank.")
        return cleaned

    @field_validator("description")
    @classmethod
    def normalize_description(cls, value: str | None) -> str | None:
        return clean_optional_text(value)


class CatalogueCategoryUpdateRequest(BaseModel):
    """Payload to update an existing company-scoped catalogue category."""

    model_config = ConfigDict(extra="forbid")

    name: str | None = Field(default=None, min_length=1, max_length=80)
    description: str | None = Field(default=None, max_length=400)

    @field_validator("name")
    @classmethod
    def validate_name(cls, value: str | None) -> str | None:
        if value is None:
            return None
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("Category name cannot be blank.")
        return cleaned

    @field_validator("description")
    @classmethod
    def normalize_description(cls, value: str | None) -> str | None:
        return clean_optional_text(value)


class CatalogueCategoryResponse(BaseModel):
    """Serialized catalogue category record."""

    id: UUID
    company_id: UUID
    name: str
    description: str | None = None
    is_active: bool
    created_by: UUID
    created_at: datetime
    updated_at: datetime


class BootstrapDefaultsResponse(BaseModel):
    """Counts inserted when initializing starter catalogue categories and units."""

    categories_added: int
    units_added: int
