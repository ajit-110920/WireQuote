"""Excel (.xlsx) template, validation preview, and formula-safe export utilities for services."""

from typing import Any
from uuid import UUID

from app.schemas.service import (
    ServiceImportPreviewResponse,
    ServiceImportPreviewRow,
)
from app.schemas.catalogue_common import parse_strict_decimal
from app.services.excel_common import (
    MAX_IMPORT_ROWS,
    build_category_unit_lookups,
    build_export_workbook_bytes,
    build_template_workbook_bytes,
    cell_str,
    parse_catalogue_pricing_cells,
    resolve_category_and_unit_cells,
    validate_and_load_xlsx_rows,
)

SERVICE_TEMPLATE_COLUMNS = [
    "name",
    "service_code",
    "category",
    "unit",
    "description",
    "cost_price",
    "selling_price",
    "gst_rate",
    "sac_code",
]

SERVICE_ADMIN_EXPORT_COLUMNS = [
    "name",
    "service_code",
    "category",
    "unit",
    "unit_symbol",
    "description",
    "cost_price",
    "selling_price",
    "gst_rate",
    "sac_code",
    "status",
]

SERVICE_ESTIMATOR_EXPORT_COLUMNS = [
    col for col in SERVICE_ADMIN_EXPORT_COLUMNS if col != "cost_price"
]


def build_service_import_template_bytes() -> bytes:
    """Generate a clean blank .xlsx import template for Labour & Services."""
    return build_template_workbook_bytes(
        sheet_title="Services",
        columns=SERVICE_TEMPLATE_COLUMNS,
        instructions=[
            ("WireQuote Labour & Services Import Template", ""),
            ("Required column", "name (2 to 160 characters; must be unique per company)"),
            ("Rates & GST", "Non-negative decimals up to 2 decimal places; gst_rate 0 to 100 (default 18.00)."),
            ("category", "Must match an active service category in your company, or leave blank."),
            ("unit", "Must match an active unit name or symbol (e.g. Point or pt), or leave blank."),
            ("service_code", "Optional service code. Existing codes or duplicate service names never overwrite rates."),
            ("Limits", f"Max file size: 2 MB. Max rows per upload: {MAX_IMPORT_ROWS}. Formula cells are rejected."),
        ],
    )


def build_services_export_bytes(
    services: list[dict[str, Any]],
    *,
    include_cost_price: bool,
) -> bytes:
    """Export permitted services to .xlsx with role-filtered columns and formula protection."""
    columns = (
        SERVICE_ADMIN_EXPORT_COLUMNS
        if include_cost_price
        else SERVICE_ESTIMATOR_EXPORT_COLUMNS
    )
    row_maps: list[dict[str, Any]] = []
    for item in services:
        row_map: dict[str, Any] = {
            "name": item.get("name"),
            "service_code": item.get("service_code"),
            "category": item.get("category_name"),
            "unit": item.get("unit_name"),
            "unit_symbol": item.get("unit_symbol"),
            "description": item.get("description"),
            "selling_price": parse_strict_decimal(
                item.get("selling_price", "0.00"),
                field_name="selling_price",
                allow_none=False,
            ),
            "gst_rate": parse_strict_decimal(
                item.get("gst_rate", "18.00"),
                field_name="gst_rate",
                allow_none=False,
            ),
            "sac_code": item.get("sac_code"),
            "status": "Active" if item.get("is_active", True) else "Archived",
        }
        if include_cost_price:
            row_map["cost_price"] = (
                parse_strict_decimal(
                    item.get("cost_price"),
                    field_name="cost_price",
                    allow_none=True,
                )
                if item.get("cost_price") is not None
                else None
            )
        row_maps.append(row_map)

    return build_export_workbook_bytes(
        sheet_title="Labour & Services Catalogue",
        columns=columns,
        row_maps=row_maps,
    )


def parse_and_preview_services_xlsx(
    *,
    file_name: str,
    file_bytes: bytes,
    categories: list[dict[str, Any]],
    units: list[dict[str, Any]],
    existing_services: list[dict[str, Any]],
) -> ServiceImportPreviewResponse:
    """Validate uploaded .xlsx service file, resolve categories/units, and detect duplicates."""
    raw_rows = validate_and_load_xlsx_rows(
        file_name=file_name,
        file_bytes=file_bytes,
        allowed_columns=SERVICE_TEMPLATE_COLUMNS,
        empty_rows_detail="The uploaded Excel sheet contains no service rows.",
    )
    category_by_name, unit_lookup = build_category_unit_lookups(categories, units)

    existing_by_code: dict[str, str] = {}
    existing_by_name: dict[str, str] = {}
    for item in existing_services:
        srv_id = str(item["id"])
        if item.get("service_code"):
            existing_by_code[str(item["service_code"]).strip().lower()] = srv_id
        existing_by_name.setdefault(str(item["name"]).strip().lower(), srv_id)

    preview_rows: list[ServiceImportPreviewRow] = []
    seen_file_codes: dict[str, int] = {}
    seen_file_names: dict[str, int] = {}

    for row_num, row_dict in raw_rows:
        row_errors: list[str] = []
        name_val = cell_str(row_dict.get("name")) or ""
        if len(name_val) < 2 or len(name_val) > 160:
            row_errors.append("Service name must be between 2 and 160 characters.")

        code_val = cell_str(row_dict.get("service_code"))
        if code_val and len(code_val) > 64:
            row_errors.append("service_code must be at most 64 characters.")

        desc_val = cell_str(row_dict.get("description"))
        if desc_val and len(desc_val) > 2000:
            row_errors.append("description must be at most 2000 characters.")

        sac_val = cell_str(row_dict.get("sac_code"))
        if sac_val and len(sac_val) > 20:
            row_errors.append("sac_code must be at most 20 characters.")

        cat_id, cat_label, unit_id, unit_label = resolve_category_and_unit_cells(
            row_dict, category_by_name, unit_lookup, row_errors
        )
        cost_dec, selling_dec, gst_dec = parse_catalogue_pricing_cells(
            row_dict, cost_field_name="cost_price", row_errors=row_errors
        )

        row_status: str = "valid"
        duplicate_reason: str | None = None
        existing_match_id: UUID | None = None

        if row_errors:
            row_status = "error"
        else:
            name_key = name_val.strip().lower()
            code_key = code_val.lower() if code_val else None

            if code_key and code_key in seen_file_codes:
                row_status = "duplicate_in_file"
                duplicate_reason = (
                    f"Duplicate service_code '{code_val}' (already in row {seen_file_codes[code_key]})."
                )
            elif name_key in seen_file_names:
                row_status = "duplicate_in_file"
                duplicate_reason = (
                    f"Duplicate service name '{name_val}' (already in row {seen_file_names[name_key]})."
                )
            elif code_key and code_key in existing_by_code:
                row_status = "duplicate_existing"
                existing_match_id = UUID(existing_by_code[code_key])
                duplicate_reason = (
                    f"Service code '{code_val}' already exists in catalogue; existing rates will not be overwritten."
                )
            elif name_key in existing_by_name:
                row_status = "duplicate_existing"
                existing_match_id = UUID(existing_by_name[name_key])
                duplicate_reason = (
                    f"Service '{name_val}' already exists in catalogue; existing rates will not be overwritten."
                )

            if code_key:
                seen_file_codes.setdefault(code_key, row_num)
            seen_file_names.setdefault(name_key, row_num)

        preview_rows.append(
            ServiceImportPreviewRow(
                row_number=row_num,
                status=row_status,  # type: ignore[arg-type]
                errors=row_errors,
                duplicate_reason=duplicate_reason,
                existing_service_id=existing_match_id,
                category_id=cat_id,
                category_name=cat_label,
                unit_id=unit_id,
                unit_name=unit_label,
                name=name_val,
                service_code=code_val,
                description=desc_val,
                cost_price=cost_dec,
                selling_price=selling_dec,
                gst_rate=gst_dec,
                sac_code=sac_val,
            )
        )

    valid_count = sum(1 for r in preview_rows if r.status == "valid")
    error_count = sum(1 for r in preview_rows if r.status == "error")
    duplicate_count = sum(
        1 for r in preview_rows if r.status in {"duplicate_in_file", "duplicate_existing"}
    )
    warnings: list[str] = []
    if duplicate_count > 0:
        warnings.append(
            "Duplicate rows were detected. Existing service rates are never overwritten silently."
        )

    return ServiceImportPreviewResponse(
        file_name=file_name,
        total_rows=len(raw_rows),
        valid_count=valid_count,
        error_count=error_count,
        duplicate_count=duplicate_count,
        rows=preview_rows,
        warnings=warnings,
    )
