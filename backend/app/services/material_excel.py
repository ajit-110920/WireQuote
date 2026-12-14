"""Excel (.xlsx) template, validation preview, and formula-safe export utilities for materials."""

from typing import Any
from uuid import UUID

from app.schemas.material import (
    MaterialImportPreviewResponse,
    MaterialImportPreviewRow,
    parse_strict_decimal,
)
from app.services.excel_common import (
    MAX_IMPORT_FILE_BYTES,
    MAX_IMPORT_ROWS,
    MAX_IMPORT_UNCOMPRESSED_BYTES,
    MAX_IMPORT_ZIP_ENTRIES,
    build_category_unit_lookups,
    build_export_workbook_bytes,
    build_template_workbook_bytes,
    cell_str,
    parse_catalogue_pricing_cells,
    resolve_category_and_unit_cells,
    sanitize_excel_text,
    validate_and_load_xlsx_rows,
)

__all__ = [
    "ADMIN_EXPORT_COLUMNS",
    "ESTIMATOR_EXPORT_COLUMNS",
    "MAX_IMPORT_FILE_BYTES",
    "MAX_IMPORT_ROWS",
    "MAX_IMPORT_UNCOMPRESSED_BYTES",
    "MAX_IMPORT_ZIP_ENTRIES",
    "TEMPLATE_COLUMNS",
    "build_import_template_bytes",
    "build_materials_export_bytes",
    "normalize_identity_key",
    "parse_and_preview_materials_xlsx",
    "sanitize_excel_text",
]

TEMPLATE_COLUMNS = [
    "name",
    "material_code",
    "category",
    "unit",
    "brand",
    "model_number",
    "specifications",
    "description",
    "purchase_price",
    "selling_price",
    "gst_rate",
    "hsn_code",
]

ADMIN_EXPORT_COLUMNS = [
    "name",
    "material_code",
    "category",
    "unit",
    "unit_symbol",
    "brand",
    "model_number",
    "specifications",
    "description",
    "purchase_price",
    "selling_price",
    "gst_rate",
    "hsn_code",
    "status",
]

ESTIMATOR_EXPORT_COLUMNS = [
    col for col in ADMIN_EXPORT_COLUMNS if col != "purchase_price"
]


def build_import_template_bytes() -> bytes:
    """Generate a clean blank .xlsx import template with column headers and instructions."""
    return build_template_workbook_bytes(
        sheet_title="Materials",
        columns=TEMPLATE_COLUMNS,
        instructions=[
            ("WireQuote Materials Import Template", ""),
            ("Required column", "name (2 to 160 characters)"),
            ("Prices & GST", "Non-negative decimals up to 2 decimal places; gst_rate 0 to 100 (default 18.00)."),
            ("category", "Must match an active category name in your company, or leave blank."),
            ("unit", "Must match an active unit name or symbol (e.g. Meter or m), or leave blank."),
            ("material_code", "Optional SKU/code. Existing codes or duplicate items will not overwrite prices."),
            ("Limits", f"Max file size: 2 MB. Max rows per upload: {MAX_IMPORT_ROWS}. Formula cells are rejected."),
        ],
    )


def build_materials_export_bytes(
    materials: list[dict[str, Any]],
    *,
    include_purchase_price: bool,
) -> bytes:
    """Export permitted materials to .xlsx with role-filtered columns and formula protection."""
    columns = ADMIN_EXPORT_COLUMNS if include_purchase_price else ESTIMATOR_EXPORT_COLUMNS
    row_maps: list[dict[str, Any]] = []
    for item in materials:
        row_map: dict[str, Any] = {
            "name": item.get("name"),
            "material_code": item.get("material_code"),
            "category": item.get("category_name"),
            "unit": item.get("unit_name"),
            "unit_symbol": item.get("unit_symbol"),
            "brand": item.get("brand"),
            "model_number": item.get("model_number"),
            "specifications": item.get("specifications"),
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
            "hsn_code": item.get("hsn_code"),
            "status": "Active" if item.get("is_active", True) else "Archived",
        }
        if include_purchase_price:
            row_map["purchase_price"] = (
                parse_strict_decimal(
                    item.get("purchase_price"),
                    field_name="purchase_price",
                    allow_none=True,
                )
                if item.get("purchase_price") is not None
                else None
            )
        row_maps.append(row_map)

    return build_export_workbook_bytes(
        sheet_title="Materials Catalogue",
        columns=columns,
        row_maps=row_maps,
    )


def normalize_identity_key(
    name: str,
    brand: str | None,
    model_number: str | None,
    specifications: str | None = None,
) -> tuple[str, str, str, str]:
    """Compute case-insensitive normalized material identity tuple."""
    return (
        name.strip().lower(),
        (brand or "").strip().lower(),
        (model_number or "").strip().lower(),
        (specifications or "").strip().lower(),
    )


def parse_and_preview_materials_xlsx(
    *,
    file_name: str,
    file_bytes: bytes,
    categories: list[dict[str, Any]],
    units: list[dict[str, Any]],
    existing_materials: list[dict[str, Any]],
) -> MaterialImportPreviewResponse:
    """Validate uploaded .xlsx file, map categories/units, and detect duplicates."""
    raw_rows = validate_and_load_xlsx_rows(
        file_name=file_name,
        file_bytes=file_bytes,
        allowed_columns=TEMPLATE_COLUMNS,
        empty_rows_detail="The uploaded Excel sheet contains no material rows.",
    )
    category_by_name, unit_lookup = build_category_unit_lookups(categories, units)

    existing_by_code: dict[str, str] = {}
    existing_uncoded_by_identity: dict[tuple[str, str, str, str], str] = {}
    for item in existing_materials:
        mat_id = str(item["id"])
        raw_code = str(item["material_code"]).strip() if item.get("material_code") else ""
        if raw_code:
            existing_by_code[raw_code.lower()] = mat_id
        else:
            ident = normalize_identity_key(
                str(item["name"]),
                item.get("brand"),
                item.get("model_number"),
                item.get("specifications"),
            )
            existing_uncoded_by_identity.setdefault(ident, mat_id)

    preview_rows: list[MaterialImportPreviewRow] = []
    seen_file_codes: dict[str, int] = {}
    seen_file_identities: dict[tuple[str, str, str, str], int] = {}

    for row_num, row_dict in raw_rows:
        row_errors: list[str] = []
        name_val = cell_str(row_dict.get("name")) or ""
        if len(name_val) < 2 or len(name_val) > 160:
            row_errors.append("Material name must be between 2 and 160 characters.")

        code_val = cell_str(row_dict.get("material_code"))
        if code_val and len(code_val) > 64:
            row_errors.append("material_code must be at most 64 characters.")

        brand_val = cell_str(row_dict.get("brand"))
        if brand_val and len(brand_val) > 100:
            row_errors.append("brand must be at most 100 characters.")

        model_val = cell_str(row_dict.get("model_number"))
        if model_val and len(model_val) > 100:
            row_errors.append("model_number must be at most 100 characters.")

        specs_val = cell_str(row_dict.get("specifications"))
        if specs_val and len(specs_val) > 1000:
            row_errors.append("specifications must be at most 1000 characters.")

        desc_val = cell_str(row_dict.get("description"))
        if desc_val and len(desc_val) > 2000:
            row_errors.append("description must be at most 2000 characters.")

        hsn_val = cell_str(row_dict.get("hsn_code"))
        if hsn_val and len(hsn_val) > 20:
            row_errors.append("hsn_code must be at most 20 characters.")

        cat_id, cat_label, unit_id, unit_label = resolve_category_and_unit_cells(
            row_dict, category_by_name, unit_lookup, row_errors
        )
        purchase_dec, selling_dec, gst_dec = parse_catalogue_pricing_cells(
            row_dict, cost_field_name="purchase_price", row_errors=row_errors
        )

        row_status: str = "valid"
        duplicate_reason: str | None = None
        existing_match_id: UUID | None = None

        if row_errors:
            row_status = "error"
        else:
            ident = normalize_identity_key(name_val, brand_val, model_val, specs_val)
            code_key = code_val.lower() if code_val else None

            if code_key:
                if code_key in seen_file_codes:
                    row_status = "duplicate_in_file"
                    duplicate_reason = (
                        f"Duplicate material_code '{code_val}' (already in row {seen_file_codes[code_key]})."
                    )
                elif code_key in existing_by_code:
                    row_status = "duplicate_existing"
                    existing_match_id = UUID(existing_by_code[code_key])
                    duplicate_reason = (
                        f"Material code '{code_val}' already exists in catalogue; existing prices will not be overwritten."
                    )
                seen_file_codes.setdefault(code_key, row_num)
            else:
                if ident in seen_file_identities:
                    row_status = "duplicate_in_file"
                    duplicate_reason = (
                        f"Duplicate uncoded name/brand/model/specifications combination (already in row {seen_file_identities[ident]})."
                    )
                elif ident in existing_uncoded_by_identity:
                    row_status = "duplicate_existing"
                    existing_match_id = UUID(existing_uncoded_by_identity[ident])
                    duplicate_reason = (
                        "Matching uncoded material (name, brand, model, and specifications) already exists in catalogue; existing prices will not be overwritten."
                    )
                seen_file_identities.setdefault(ident, row_num)

        preview_rows.append(
            MaterialImportPreviewRow(
                row_number=row_num,
                status=row_status,  # type: ignore[arg-type]
                errors=row_errors,
                duplicate_reason=duplicate_reason,
                existing_material_id=existing_match_id,
                category_id=cat_id,
                category_name=cat_label,
                unit_id=unit_id,
                unit_name=unit_label,
                name=name_val,
                material_code=code_val,
                brand=brand_val,
                model_number=model_val,
                specifications=specs_val,
                description=desc_val,
                purchase_price=purchase_dec,
                selling_price=selling_dec,
                gst_rate=gst_dec,
                hsn_code=hsn_val,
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
            "Duplicate rows were detected. Existing material prices are never overwritten silently."
        )

    return MaterialImportPreviewResponse(
        file_name=file_name,
        total_rows=len(raw_rows),
        valid_count=valid_count,
        error_count=error_count,
        duplicate_count=duplicate_count,
        rows=preview_rows,
        warnings=warnings,
    )
