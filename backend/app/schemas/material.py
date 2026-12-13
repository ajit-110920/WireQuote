"""Pydantic schemas for multi-tenant Products & Materials catalogue management."""

from datetime import datetime
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from typing import Literal, Union
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator

MaterialStatusFilter = Literal["active", "archived", "all"]
MaterialSortField = Literal[
    "name",
    "selling_price",
    "brand",
    "created_at",
    "updated_at",
]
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


def _clean_optional_text(value: str | None) -> str | None:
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


class MaterialCategoryCreateRequest(BaseModel):
    """Payload to create a company-scoped material category."""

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
        return _clean_optional_text(value)


class MaterialCategoryUpdateRequest(BaseModel):
    """Payload to update an existing company-scoped material category."""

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
        return _clean_optional_text(value)


class MaterialCategoryResponse(BaseModel):
    """Serialized material category record."""

    id: UUID
    company_id: UUID
    name: str
    description: str | None = None
    is_active: bool
    created_by: UUID
    created_at: datetime
    updated_at: datetime


class MaterialUnitCreateRequest(BaseModel):
    """Payload to create a company-scoped unit of measure."""

    model_config = ConfigDict(extra="forbid")

    name: str = Field(min_length=1, max_length=50)
    symbol: str = Field(min_length=1, max_length=20)

    @field_validator("name", "symbol")
    @classmethod
    def validate_non_blank(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("Value cannot be blank.")
        return cleaned


class MaterialUnitUpdateRequest(BaseModel):
    """Payload to update an existing unit of measure."""

    model_config = ConfigDict(extra="forbid")

    name: str | None = Field(default=None, min_length=1, max_length=50)
    symbol: str | None = Field(default=None, min_length=1, max_length=20)

    @field_validator("name", "symbol")
    @classmethod
    def validate_optional_non_blank(cls, value: str | None) -> str | None:
        if value is None:
            return None
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("Value cannot be blank.")
        return cleaned


class MaterialUnitResponse(BaseModel):
    """Serialized material unit record."""

    id: UUID
    company_id: UUID
    name: str
    symbol: str
    is_active: bool
    created_by: UUID
    created_at: datetime
    updated_at: datetime


class BootstrapDefaultsResponse(BaseModel):
    """Counts inserted when initializing starter electrical categories and units."""

    categories_added: int
    units_added: int


class MaterialCreateRequest(BaseModel):
    """Payload for creating a company-scoped material."""

    model_config = ConfigDict(extra="forbid")

    category_id: UUID | None = None
    unit_id: UUID | None = None
    name: str = Field(min_length=2, max_length=160)
    material_code: str | None = Field(default=None, max_length=64)
    brand: str | None = Field(default=None, max_length=100)
    model_number: str | None = Field(default=None, max_length=100)
    specifications: str | None = Field(default=None, max_length=1000)
    description: str | None = Field(default=None, max_length=2000)
    purchase_price: Decimal | None = None
    selling_price: Decimal = Decimal("0.00")
    gst_rate: Decimal = Decimal("18.00")
    hsn_code: str | None = Field(default=None, max_length=20)

    @field_validator("name")
    @classmethod
    def validate_name(cls, value: str) -> str:
        cleaned = value.strip()
        if len(cleaned) < 2:
            raise ValueError("Material name must be at least 2 characters.")
        return cleaned

    @field_validator(
        "material_code",
        "brand",
        "model_number",
        "specifications",
        "description",
        "hsn_code",
    )
    @classmethod
    def normalize_optional_fields(cls, value: str | None) -> str | None:
        return _clean_optional_text(value)

    @field_validator("purchase_price", mode="before")
    @classmethod
    def validate_purchase_price(cls, value: object) -> Decimal | None:
        return parse_strict_decimal(
            value,
            field_name="purchase_price",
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


class MaterialUpdateRequest(BaseModel):
    """Payload for updating permitted material fields."""

    model_config = ConfigDict(extra="forbid")

    category_id: UUID | None = None
    unit_id: UUID | None = None
    name: str | None = Field(default=None, min_length=2, max_length=160)
    material_code: str | None = Field(default=None, max_length=64)
    brand: str | None = Field(default=None, max_length=100)
    model_number: str | None = Field(default=None, max_length=100)
    specifications: str | None = Field(default=None, max_length=1000)
    description: str | None = Field(default=None, max_length=2000)
    purchase_price: Decimal | None = None
    selling_price: Decimal | None = None
    gst_rate: Decimal | None = None
    hsn_code: str | None = Field(default=None, max_length=20)

    @field_validator("name")
    @classmethod
    def validate_name(cls, value: str | None) -> str | None:
        if value is None:
            return None
        cleaned = value.strip()
        if len(cleaned) < 2:
            raise ValueError("Material name must be at least 2 characters.")
        return cleaned

    @field_validator(
        "material_code",
        "brand",
        "model_number",
        "specifications",
        "description",
        "hsn_code",
    )
    @classmethod
    def normalize_optional_fields(cls, value: str | None) -> str | None:
        return _clean_optional_text(value)

    @field_validator("purchase_price", mode="before")
    @classmethod
    def validate_purchase_price(cls, value: object) -> Decimal | None:
        return parse_strict_decimal(
            value,
            field_name="purchase_price",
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


class MaterialPublicResponse(BaseModel):
    """Material catalogue representation for estimator and viewer roles (cost excluded)."""

    id: UUID
    company_id: UUID
    category_id: UUID | None = None
    category_name: str | None = None
    unit_id: UUID | None = None
    unit_name: str | None = None
    unit_symbol: str | None = None
    name: str
    material_code: str | None = None
    brand: str | None = None
    model_number: str | None = None
    specifications: str | None = None
    description: str | None = None
    selling_price: Decimal
    gst_rate: Decimal
    hsn_code: str | None = None
    is_active: bool
    created_by: UUID
    created_at: datetime
    updated_at: datetime


class MaterialAdminResponse(MaterialPublicResponse):
    """Material catalogue representation for owner and admin roles (includes cost)."""

    purchase_price: Decimal | None = None


MaterialResponseItem = Union[MaterialAdminResponse, MaterialPublicResponse]


class MaterialListResponse(BaseModel):
    """Paginated material list response."""

    items: list[MaterialResponseItem]
    total: int
    page: int
    page_size: int
    total_pages: int
    available_brands: list[str] = Field(default_factory=list)


class MaterialImportRowData(BaseModel):
    """Normalized candidate material row validated from an uploaded .xlsx file."""

    model_config = ConfigDict(extra="forbid")

    row_number: int = Field(ge=2)
    category_id: UUID | None = None
    category_name: str | None = None
    unit_id: UUID | None = None
    unit_name: str | None = None
    name: str = Field(min_length=2, max_length=160)
    material_code: str | None = Field(default=None, max_length=64)
    brand: str | None = Field(default=None, max_length=100)
    model_number: str | None = Field(default=None, max_length=100)
    specifications: str | None = Field(default=None, max_length=1000)
    description: str | None = Field(default=None, max_length=2000)
    purchase_price: Decimal | None = None
    selling_price: Decimal = Decimal("0.00")
    gst_rate: Decimal = Decimal("18.00")
    hsn_code: str | None = Field(default=None, max_length=20)

    @field_validator("purchase_price", mode="before")
    @classmethod
    def validate_purchase_price(cls, value: object) -> Decimal | None:
        return parse_strict_decimal(
            value,
            field_name="purchase_price",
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


class MaterialImportPreviewRow(BaseModel):
    """Per-row preview verdict before explicit user confirmation."""

    row_number: int
    status: ImportRowStatus
    errors: list[str] = Field(default_factory=list)
    duplicate_reason: str | None = None
    existing_material_id: UUID | None = None
    category_id: UUID | None = None
    category_name: str | None = None
    unit_id: UUID | None = None
    unit_name: str | None = None
    name: str = ""
    material_code: str | None = None
    brand: str | None = None
    model_number: str | None = None
    specifications: str | None = None
    description: str | None = None
    purchase_price: Decimal | None = None
    selling_price: Decimal | None = None
    gst_rate: Decimal | None = None
    hsn_code: str | None = None


class MaterialImportPreviewResponse(BaseModel):
    """Complete preview summary for an uploaded Excel workbook."""

    file_name: str
    total_rows: int
    valid_count: int
    error_count: int
    duplicate_count: int
    rows: list[MaterialImportPreviewRow]
    warnings: list[str] = Field(default_factory=list)


class MaterialImportConfirmRequest(BaseModel):
    """Explicit confirmation payload to persist reviewed Excel rows transactionally."""

    model_config = ConfigDict(extra="forbid")

    rows: list[MaterialImportRowData] = Field(min_length=1, max_length=500)
    skip_duplicates: bool = False


class MaterialImportConfirmResponse(BaseModel):
    """Result summary after transactional material import."""

    inserted_count: int
    skipped_duplicate_count: int
