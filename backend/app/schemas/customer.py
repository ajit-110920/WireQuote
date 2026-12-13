"""Pydantic request and response schemas for customer management."""

from datetime import datetime
import re
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator

CustomerType = Literal["individual", "business"]
CustomerStatusFilter = Literal["active", "archived", "all"]
CustomerSortField = Literal["name", "created_at", "updated_at", "customer_type"]
SortDirection = Literal["asc", "desc"]

EMAIL_PATTERN = re.compile(r"^[^\s@]+@[^\s@]+\.[^\s@]+$")


def _normalize_optional_text(value: str | None) -> str | None:
    if value is None:
        return None
    cleaned = value.strip()
    return cleaned or None


def _validate_optional_email(value: str | None) -> str | None:
    cleaned = _normalize_optional_text(value)
    if cleaned is not None and not EMAIL_PATTERN.match(cleaned):
        raise ValueError("Enter a valid email address.")
    return cleaned


class CustomerCreateRequest(BaseModel):
    """Payload to create a customer inside the active tenant company."""

    model_config = ConfigDict(extra="forbid")

    customer_type: CustomerType = "individual"
    name: str = Field(min_length=1, max_length=160)
    business_name: str | None = Field(default=None, max_length=160)
    contact_person: str | None = Field(default=None, max_length=160)
    email: str | None = Field(default=None, max_length=255)
    phone: str | None = Field(default=None, max_length=64)
    alternate_phone: str | None = Field(default=None, max_length=64)
    billing_address: str | None = Field(default=None, max_length=500)
    site_address: str | None = Field(default=None, max_length=500)
    city: str | None = Field(default=None, max_length=100)
    state: str | None = Field(default=None, max_length=100)
    postal_code: str | None = Field(default=None, max_length=32)
    country: str = Field(default="India", min_length=1, max_length=100)
    tax_id: str | None = Field(default=None, max_length=64)
    notes: str | None = Field(default=None, max_length=2000)

    @field_validator("name")
    @classmethod
    def validate_name(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("Customer name is required.")
        return cleaned

    @field_validator("country")
    @classmethod
    def validate_country(cls, value: str) -> str:
        cleaned = value.strip()
        return cleaned or "India"

    @field_validator(
        "business_name",
        "contact_person",
        "phone",
        "alternate_phone",
        "billing_address",
        "site_address",
        "city",
        "state",
        "postal_code",
        "tax_id",
        "notes",
    )
    @classmethod
    def strip_optional_fields(cls, value: str | None) -> str | None:
        return _normalize_optional_text(value)

    @field_validator("email")
    @classmethod
    def validate_email(cls, value: str | None) -> str | None:
        return _validate_optional_email(value)


class CustomerUpdateRequest(BaseModel):
    """Partial update payload for a customer record (archive/restore use dedicated routes)."""

    model_config = ConfigDict(extra="forbid")

    customer_type: CustomerType | None = None
    name: str | None = Field(default=None, min_length=1, max_length=160)
    business_name: str | None = Field(default=None, max_length=160)
    contact_person: str | None = Field(default=None, max_length=160)
    email: str | None = Field(default=None, max_length=255)
    phone: str | None = Field(default=None, max_length=64)
    alternate_phone: str | None = Field(default=None, max_length=64)
    billing_address: str | None = Field(default=None, max_length=500)
    site_address: str | None = Field(default=None, max_length=500)
    city: str | None = Field(default=None, max_length=100)
    state: str | None = Field(default=None, max_length=100)
    postal_code: str | None = Field(default=None, max_length=32)
    country: str | None = Field(default=None, min_length=1, max_length=100)
    tax_id: str | None = Field(default=None, max_length=64)
    notes: str | None = Field(default=None, max_length=2000)

    @field_validator("name", "country")
    @classmethod
    def validate_non_blank_when_set(cls, value: str | None) -> str | None:
        if value is None:
            return None
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("Value must not be blank.")
        return cleaned

    @field_validator(
        "business_name",
        "contact_person",
        "phone",
        "alternate_phone",
        "billing_address",
        "site_address",
        "city",
        "state",
        "postal_code",
        "tax_id",
        "notes",
    )
    @classmethod
    def strip_optional_fields(cls, value: str | None) -> str | None:
        return _normalize_optional_text(value)

    @field_validator("email")
    @classmethod
    def validate_email(cls, value: str | None) -> str | None:
        return _validate_optional_email(value)


class CustomerResponse(BaseModel):
    """Customer record returned by the WireQuote API."""

    id: UUID
    company_id: UUID
    customer_type: CustomerType
    name: str
    business_name: str | None = None
    contact_person: str | None = None
    email: str | None = None
    phone: str | None = None
    alternate_phone: str | None = None
    billing_address: str | None = None
    site_address: str | None = None
    city: str | None = None
    state: str | None = None
    postal_code: str | None = None
    country: str
    tax_id: str | None = None
    notes: str | None = None
    is_active: bool
    created_by: UUID
    created_at: datetime
    updated_at: datetime


class CustomerListResponse(BaseModel):
    """Paginated customer directory response."""

    items: list[CustomerResponse]
    total: int
    page: int
    page_size: int
    total_pages: int
