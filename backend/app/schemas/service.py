"""Pydantic schemas for multi-tenant Labour & Service catalogue management."""

from datetime import datetime
from decimal import Decimal
from typing import Literal, Union
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.schemas.catalogue_common import (
    DECIMAL_HUNDRED,
    DECIMAL_ZERO,
    BootstrapDefaultsResponse,
    CatalogueCategoryCreateRequest,
    CatalogueCategoryResponse,
    CatalogueCategoryUpdateRequest,
    CatalogueStatusFilter,
    ImportRowStatus,
    SortDirection,
    clean_optional_text,
    parse_strict_decimal,
)

ServiceStatusFilter = CatalogueStatusFilter
ServiceSortField = Literal[
    "name",
    "selling_price",
    "created_at",
    "updated_at",
]

ServiceCategoryCreateRequest = CatalogueCategoryCreateRequest
ServiceCategoryUpdateRequest = CatalogueCategoryUpdateRequest
ServiceCategoryResponse = CatalogueCategoryResponse

__all__ = [
    "BootstrapDefaultsResponse",
    "ImportRowStatus",
    "ServiceAdminResponse",
    "ServiceCategoryCreateRequest",
    "ServiceCategoryResponse",
    "ServiceCategoryUpdateRequest",
    "ServiceCreateRequest",
    "ServiceImportConfirmRequest",
    "ServiceImportConfirmResponse",
    "ServiceImportPreviewResponse",
    "ServiceImportPreviewRow",
    "ServiceImportRowData",
    "ServiceListResponse",
    "ServicePublicResponse",
    "ServiceResponseItem",
    "ServiceSortField",
    "ServiceStatusFilter",
    "ServiceUpdateRequest",
    "SortDirection",
]


class ServiceCreateRequest(BaseModel):
    """Payload for creating a company-scoped labour/service item."""

    model_config = ConfigDict(extra="forbid")

    category_id: UUID | None = None
    unit_id: UUID | None = None
    name: str = Field(min_length=2, max_length=160)
    service_code: str | None = Field(default=None, max_length=64)
    description: str | None = Field(default=None, max_length=2000)
    cost_price: Decimal | None = None
    selling_price: Decimal = Decimal("0.00")
    gst_rate: Decimal = Decimal("18.00")
    sac_code: str | None = Field(default=None, max_length=20)

    @field_validator("name")
    @classmethod
    def validate_name(cls, value: str) -> str:
        cleaned = value.strip()
        if len(cleaned) < 2:
            raise ValueError("Service name must be at least 2 characters.")
        return cleaned

    @field_validator("service_code", "description", "sac_code")
    @classmethod
    def normalize_optional_fields(cls, value: str | None) -> str | None:
        return clean_optional_text(value)

    @field_validator("cost_price", mode="before")
    @classmethod
    def validate_cost_price(cls, value: object) -> Decimal | None:
        return parse_strict_decimal(
            value,
            field_name="cost_price",
            allow_none=True,
            min_value=DECIMAL_ZERO,
            max_value=Decimal("9999999999.99"),
        )

    @field_validator("selling_price", mode="before")
    @classmethod
    def validate_selling_price(cls, value: object) -> Decimal:
        parsed = parse_strict_decimal(
            value,
            field_name="selling_price",
            allow_none=False,
            min_value=DECIMAL_ZERO,
            max_value=Decimal("9999999999.99"),
        )
        assert parsed is not None
        return parsed

    @field_validator("gst_rate", mode="before")
    @classmethod
    def validate_gst_rate(cls, value: object) -> Decimal:
        parsed = parse_strict_decimal(
            value,
            field_name="gst_rate",
            allow_none=False,
            min_value=DECIMAL_ZERO,
            max_value=DECIMAL_HUNDRED,
        )
        assert parsed is not None
        return parsed


class ServiceUpdateRequest(BaseModel):
    """Payload for updating permitted labour/service fields."""

    model_config = ConfigDict(extra="forbid")

    category_id: UUID | None = None
    unit_id: UUID | None = None
    name: str | None = Field(default=None, min_length=2, max_length=160)
    service_code: str | None = Field(default=None, max_length=64)
    description: str | None = Field(default=None, max_length=2000)
    cost_price: Decimal | None = None
    selling_price: Decimal | None = None
    gst_rate: Decimal | None = None
    sac_code: str | None = Field(default=None, max_length=20)

    @field_validator("name")
    @classmethod
    def validate_name(cls, value: str | None) -> str | None:
        if value is None:
            return None
        cleaned = value.strip()
        if len(cleaned) < 2:
            raise ValueError("Service name must be at least 2 characters.")
        return cleaned

    @field_validator("service_code", "description", "sac_code")
    @classmethod
    def normalize_optional_fields(cls, value: str | None) -> str | None:
        return clean_optional_text(value)

    @field_validator("cost_price", mode="before")
    @classmethod
    def validate_cost_price(cls, value: object) -> Decimal | None:
        return parse_strict_decimal(
            value,
            field_name="cost_price",
            allow_none=True,
            min_value=DECIMAL_ZERO,
            max_value=Decimal("9999999999.99"),
        )

    @field_validator("selling_price", mode="before")
    @classmethod
    def validate_selling_price(cls, value: object) -> Decimal | None:
        return parse_strict_decimal(
            value,
            field_name="selling_price",
            allow_none=True,
            min_value=DECIMAL_ZERO,
            max_value=Decimal("9999999999.99"),
        )

    @field_validator("gst_rate", mode="before")
    @classmethod
    def validate_gst_rate(cls, value: object) -> Decimal | None:
        return parse_strict_decimal(
            value,
            field_name="gst_rate",
            allow_none=True,
            min_value=DECIMAL_ZERO,
            max_value=DECIMAL_HUNDRED,
        )


class ServicePublicResponse(BaseModel):
    """Service catalogue representation without confidential cost_price."""

    id: UUID
    company_id: UUID
    category_id: UUID | None = None
    category_name: str | None = None
    unit_id: UUID | None = None
    unit_name: str | None = None
    unit_symbol: str | None = None
    name: str
    service_code: str | None = None
    description: str | None = None
    selling_price: Decimal
    gst_rate: Decimal
    sac_code: str | None = None
    is_active: bool
    created_by: UUID
    created_at: datetime
    updated_at: datetime


class ServiceAdminResponse(ServicePublicResponse):
    """Service catalogue representation for owner and admin roles (includes cost)."""

    cost_price: Decimal | None = None


ServiceResponseItem = Union[ServiceAdminResponse, ServicePublicResponse]


class ServiceListResponse(BaseModel):
    """Paginated service catalogue list response."""

    items: list[ServiceResponseItem]
    total: int
    page: int
    page_size: int
    total_pages: int


class ServiceImportRowData(BaseModel):
    """Normalized candidate service row validated from an uploaded .xlsx file."""

    model_config = ConfigDict(extra="forbid")

    row_number: int = Field(ge=2)
    category_id: UUID | None = None
    category_name: str | None = None
    unit_id: UUID | None = None
    unit_name: str | None = None
    name: str = Field(min_length=2, max_length=160)
    service_code: str | None = Field(default=None, max_length=64)
    description: str | None = Field(default=None, max_length=2000)
    cost_price: Decimal | None = None
    selling_price: Decimal = Decimal("0.00")
    gst_rate: Decimal = Decimal("18.00")
    sac_code: str | None = Field(default=None, max_length=20)

    @field_validator("name")
    @classmethod
    def validate_name(cls, value: str) -> str:
        cleaned = value.strip()
        if len(cleaned) < 2:
            raise ValueError("Service name must be at least 2 characters.")
        return cleaned

    @field_validator("service_code", "description", "sac_code")
    @classmethod
    def normalize_optional_fields(cls, value: str | None) -> str | None:
        return clean_optional_text(value)

    @field_validator("cost_price", mode="before")
    @classmethod
    def validate_cost_price(cls, value: object) -> Decimal | None:
        return parse_strict_decimal(
            value,
            field_name="cost_price",
            allow_none=True,
            min_value=DECIMAL_ZERO,
            max_value=Decimal("9999999999.99"),
        )

    @field_validator("selling_price", mode="before")
    @classmethod
    def validate_selling_price(cls, value: object) -> Decimal:
        parsed = parse_strict_decimal(
            value,
            field_name="selling_price",
            allow_none=False,
            min_value=DECIMAL_ZERO,
            max_value=Decimal("9999999999.99"),
        )
        assert parsed is not None
        return parsed

    @field_validator("gst_rate", mode="before")
    @classmethod
    def validate_gst_rate(cls, value: object) -> Decimal:
        parsed = parse_strict_decimal(
            value,
            field_name="gst_rate",
            allow_none=False,
            min_value=DECIMAL_ZERO,
            max_value=DECIMAL_HUNDRED,
        )
        assert parsed is not None
        return parsed


class ServiceImportPreviewRow(BaseModel):
    """Per-row preview verdict before explicit user confirmation."""

    row_number: int
    status: ImportRowStatus
    errors: list[str] = Field(default_factory=list)
    duplicate_reason: str | None = None
    existing_service_id: UUID | None = None
    category_id: UUID | None = None
    category_name: str | None = None
    unit_id: UUID | None = None
    unit_name: str | None = None
    name: str = ""
    service_code: str | None = None
    description: str | None = None
    cost_price: Decimal | None = None
    selling_price: Decimal | None = None
    gst_rate: Decimal | None = None
    sac_code: str | None = None


class ServiceImportPreviewResponse(BaseModel):
    """Complete preview summary for an uploaded service Excel workbook."""

    file_name: str
    total_rows: int
    valid_count: int
    error_count: int
    duplicate_count: int
    rows: list[ServiceImportPreviewRow]
    warnings: list[str] = Field(default_factory=list)


class ServiceImportConfirmRequest(BaseModel):
    """Explicit confirmation payload to persist reviewed service rows transactionally."""

    model_config = ConfigDict(extra="forbid")

    rows: list[ServiceImportRowData] = Field(min_length=1, max_length=500)
    skip_duplicates: bool = False


class ServiceImportConfirmResponse(BaseModel):
    """Result summary after transactional service import."""

    inserted_count: int
    skipped_duplicate_count: int
