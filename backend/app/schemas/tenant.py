"""Pydantic schemas for authenticated user profiles, companies, and memberships."""

from datetime import datetime
from uuid import UUID
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from pydantic import BaseModel, Field, field_validator


class ProfileResponse(BaseModel):
    """User profile record returned from public.profiles."""

    id: UUID
    email: str
    full_name: str | None = None
    created_at: datetime | None = None
    updated_at: datetime | None = None


class CompanyResponse(BaseModel):
    """Tenant company record."""

    id: UUID
    name: str
    slug: str | None = None
    email: str | None = None
    phone: str | None = None
    address: str | None = None
    website: str | None = None
    tax_id: str | None = None
    currency_code: str
    default_tax_rate: float
    quote_prefix: str
    timezone: str = "Asia/Kolkata"
    terms_and_conditions: str | None = None
    logo_path: str | None = None
    created_by: UUID
    created_at: datetime
    updated_at: datetime
    current_role: str | None = None


class CompanyMembershipResponse(BaseModel):
    """Active company membership summary for a user."""

    id: UUID
    company_id: UUID
    role: str
    is_active: bool
    company: CompanyResponse | None = None


class AuthMeResponse(BaseModel):
    """Authenticated user identity, profile, and active company memberships."""

    user_id: UUID
    email: str | None = None
    role: str
    profile: ProfileResponse | None = None
    memberships: list[CompanyMembershipResponse] = Field(default_factory=list)


class CompanyCreateRequest(BaseModel):
    """Payload to onboard a new electrical contracting company."""

    name: str = Field(min_length=2, max_length=160)
    email: str | None = Field(default=None, max_length=255)
    phone: str | None = Field(default=None, max_length=64)
    address: str | None = Field(default=None, max_length=500)
    website: str | None = Field(default=None, max_length=255)
    tax_id: str | None = Field(default=None, max_length=64)
    currency_code: str = Field(default="USD", pattern=r"^[A-Za-z]{3}$")
    default_tax_rate: float = Field(default=0.0, ge=0.0, le=100.0)
    quote_prefix: str = Field(default="WQ-", min_length=1, max_length=16)
    terms_and_conditions: str | None = Field(default=None, max_length=5000)

    @field_validator("name", "quote_prefix")
    @classmethod
    def strip_required_strings(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("Value must not be blank.")
        return cleaned

    @field_validator("currency_code")
    @classmethod
    def normalize_currency(cls, value: str) -> str:
        return value.strip().upper()


class CompanyUpdateRequest(BaseModel):
    """Partial update payload for an existing company profile."""

    name: str | None = Field(default=None, min_length=2, max_length=160)
    email: str | None = Field(default=None, max_length=255)
    phone: str | None = Field(default=None, max_length=64)
    address: str | None = Field(default=None, max_length=500)
    website: str | None = Field(default=None, max_length=255)
    tax_id: str | None = Field(default=None, max_length=64)
    currency_code: str | None = Field(default=None, pattern=r"^[A-Za-z]{3}$")
    default_tax_rate: float | None = Field(default=None, ge=0.0, le=100.0)
    quote_prefix: str | None = Field(default=None, min_length=1, max_length=16)
    timezone: str | None = Field(default=None, min_length=1, max_length=100)
    terms_and_conditions: str | None = Field(default=None, max_length=5000)
    logo_path: str | None = Field(default=None, max_length=512)

    @field_validator("timezone")
    @classmethod
    def validate_timezone(cls, value: str | None) -> str | None:
        if value is None:
            return None
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("Timezone cannot be blank.")
        try:
            ZoneInfo(cleaned)
        except ZoneInfoNotFoundError as exc:
            raise ValueError(f"Unknown IANA timezone: {cleaned}") from exc
        return cleaned

    @field_validator("name", "quote_prefix")
    @classmethod
    def strip_non_empty_if_set(cls, value: str | None) -> str | None:
        if value is None:
            return None
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("Value must not be blank.")
        return cleaned

    @field_validator("currency_code")
    @classmethod
    def normalize_optional_currency(cls, value: str | None) -> str | None:
        if value is None:
            return None
        return value.strip().upper()
