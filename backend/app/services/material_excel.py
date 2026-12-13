"""Excel (.xlsx) template, validation preview, and formula-safe export utilities."""

from decimal import Decimal
from io import BytesIO
from typing import Any
from uuid import UUID
import zipfile

from fastapi import HTTPException, status
from openpyxl import Workbook, load_workbook
from openpyxl.styles import Font, PatternFill

from app.schemas.material import (
    DECIMAL_HUNDRED,
    DECIMAL_ZERO,
    MaterialImportPreviewResponse,
    MaterialImportPreviewRow,
    parse_strict_decimal,
)

MAX_IMPORT_FILE_BYTES = 2 * 1024 * 1024  # 2 MB
MAX_IMPORT_UNCOMPRESSED_BYTES = 20 * 1024 * 1024  # 20 MB zip-bomb ceiling
MAX_IMPORT_ZIP_ENTRIES = 200
MAX_IMPORT_ROWS = 500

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

FORMULA_PREFIXES = ("=", "+", "-", "@", "\t", "\r")


def sanitize_excel_text(value: str | None) -> str:
    """Neutralize spreadsheet formula injection payloads while preserving literal text."""
    if value is None:
        return ""
    text = str(value)
    if not text:
        return ""
    stripped = text.lstrip(" \t\r\n")
    if stripped.startswith(FORMULA_PREFIXES) or text.startswith(FORMULA_PREFIXES):
        return f"'{text}"
    return text


def _write_safe_cell(cell: Any, value: Any) -> None:
    if value is None:
        cell.value = ""
        cell.data_type = "s"
        return
    if isinstance(value, Decimal):
        cell.value = value
        cell.number_format = "0.00"
        return
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        cell.value = value
        return
    cell.value = sanitize_excel_text(str(value))
    cell.data_type = "s"
    cell.number_format = "@"


def build_import_template_bytes() -> bytes:
    """Generate a clean blank .xlsx import template with column headers and instructions."""
    wb = Workbook()
    ws = wb.active
    ws.title = "Materials"

    header_fill = PatternFill(start_color="0F172A", end_color="0F172A", fill_type="solid")
    header_font = Font(color="FFFFFF", bold=True)

    for col_idx, header in enumerate(TEMPLATE_COLUMNS, start=1):
        cell = ws.cell(row=1, column=col_idx, value=header)
        cell.fill = header_fill
        cell.font = header_font
        ws.column_dimensions[cell.column_letter].width = 20

    guide = wb.create_sheet("Instructions")
    guide_rows = [
        ("WireQuote Materials Import Template", ""),
        ("Required column", "name (2 to 160 characters)"),
        ("Prices & GST", "Non-negative decimals up to 2 decimal places; gst_rate 0 to 100 (default 18.00)."),
        ("category", "Must match an active category name in your company, or leave blank."),
        ("unit", "Must match an active unit name or symbol (e.g. Meter or m), or leave blank."),
        ("material_code", "Optional SKU/code. Existing codes or duplicate items will not overwrite prices."),
        ("Limits", f"Max file size: 2 MB. Max rows per upload: {MAX_IMPORT_ROWS}."),
    ]
    for row_idx, (label, detail) in enumerate(guide_rows, start=1):
        _write_safe_cell(guide.cell(row=row_idx, column=1), label)
        _write_safe_cell(guide.cell(row=row_idx, column=2), detail)
    guide.column_dimensions["A"].width = 30
    guide.column_dimensions["B"].width = 75

    buf = BytesIO()
    wb.save(buf)
    return buf.getvalue()


def build_materials_export_bytes(
    materials: list[dict[str, Any]],
    *,
    include_purchase_price: bool,
) -> bytes:
    """Export permitted materials to .xlsx with role-filtered columns and formula protection."""
    wb = Workbook()
    ws = wb.active
    ws.title = "Materials Catalogue"

    columns = ADMIN_EXPORT_COLUMNS if include_purchase_price else ESTIMATOR_EXPORT_COLUMNS
    header_fill = PatternFill(start_color="0F172A", end_color="0F172A", fill_type="solid")
    header_font = Font(color="FFFFFF", bold=True)

    for col_idx, header in enumerate(columns, start=1):
        cell = ws.cell(row=1, column=col_idx, value=header)
        cell.fill = header_fill
        cell.font = header_font
        ws.column_dimensions[cell.column_letter].width = 20

    for row_idx, item in enumerate(materials, start=2):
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

        for col_idx, col_name in enumerate(columns, start=1):
            _write_safe_cell(ws.cell(row=row_idx, column=col_idx), row_map.get(col_name))

    buf = BytesIO()
    wb.save(buf)
    return buf.getvalue()


def _cell_str(raw: Any) -> str | None:
    if raw is None:
        return None
    text = str(raw).strip()
    return text or None


def normalize_identity_key(
    name: str, brand: str | None, model_number: str | None
) -> tuple[str, str, str]:
    return (
        name.strip().lower(),
        (brand or "").strip().lower(),
        (model_number or "").strip().lower(),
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
    lower_name = (file_name or "").lower()
    if not lower_name.endswith(".xlsx"):
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="Only .xlsx Excel files are supported for bulk import.",
        )

    if len(file_bytes) == 0:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="Uploaded Excel file is empty.",
        )

    if len(file_bytes) > MAX_IMPORT_FILE_BYTES:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="Excel file size must not exceed 2 MB.",
        )

    if not file_bytes.startswith(b"PK\x03\x04"):
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="Invalid .xlsx file format.",
        )

    try:
        with zipfile.ZipFile(BytesIO(file_bytes), "r") as zf:
            infos = zf.infolist()
            if len(infos) > MAX_IMPORT_ZIP_ENTRIES:
                raise HTTPException(
                    status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                    detail="Excel archive contains too many entries.",
                )
            total_uncompressed = 0
            for info in infos:
                if info.file_size > MAX_IMPORT_UNCOMPRESSED_BYTES:
                    raise HTTPException(
                        status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                        detail="Excel archive expands beyond safe size limits.",
                    )
                total_uncompressed += info.file_size
                if total_uncompressed > MAX_IMPORT_UNCOMPRESSED_BYTES:
                    raise HTTPException(
                        status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                        detail="Excel archive expands beyond safe size limits.",
                    )
    except HTTPException:
        raise
    except (zipfile.BadZipFile, OSError, ValueError) as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="Could not parse the uploaded .xlsx workbook.",
        ) from exc

    try:
        wb = load_workbook(BytesIO(file_bytes), read_only=True, data_only=True)
    except (zipfile.BadZipFile, OSError, ValueError) as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="Could not parse the uploaded .xlsx workbook.",
        ) from exc

    try:
        ws = wb.active
        rows_iter = ws.iter_rows(values_only=True)
        try:
            raw_headers = next(rows_iter)
        except StopIteration as exc:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail="The uploaded Excel sheet contains no header row.",
            ) from exc

        headers: list[str] = []
        seen_headers: set[str] = set()
        for idx, h in enumerate(raw_headers):
            normalized = str(h).strip().lower() if h is not None else ""
            if normalized in seen_headers and normalized:
                raise HTTPException(
                    status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                    detail=f"Duplicate column header '{normalized}' in row 1.",
                )
            if normalized:
                seen_headers.add(normalized)
            headers.append(normalized)

        if "name" not in headers:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail="Missing required 'name' column in row 1. Download the official template first.",
            )

        unknown_headers = [h for h in headers if h and h not in TEMPLATE_COLUMNS]
        if unknown_headers:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail=f"Unrecognized columns: {', '.join(unknown_headers)}. Use the official import template.",
            )

        category_by_name = {
            str(cat["name"]).strip().lower(): cat
            for cat in categories
            if cat.get("is_active", True)
        }
        unit_lookup: dict[str, dict[str, Any]] = {}
        for unit in units:
            if not unit.get("is_active", True):
                continue
            unit_lookup[str(unit["name"]).strip().lower()] = unit
            unit_lookup[str(unit["symbol"]).strip().lower()] = unit

        existing_by_code: dict[str, str] = {}
        existing_by_identity: dict[tuple[str, str, str], str] = {}
        for item in existing_materials:
            mat_id = str(item["id"])
            if item.get("material_code"):
                existing_by_code[str(item["material_code"]).strip().lower()] = mat_id
            ident = normalize_identity_key(
                str(item["name"]),
                item.get("brand"),
                item.get("model_number"),
            )
            existing_by_identity.setdefault(ident, mat_id)

        preview_rows: list[MaterialImportPreviewRow] = []
        seen_file_codes: dict[str, int] = {}
        seen_file_identities: dict[tuple[str, str, str], int] = {}
        non_empty_count = 0

        for row_num, raw_values in enumerate(rows_iter, start=2):
            if not any(v is not None and str(v).strip() != "" for v in raw_values):
                continue

            non_empty_count += 1
            if non_empty_count > MAX_IMPORT_ROWS:
                raise HTTPException(
                    status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                    detail=f"Import exceeds maximum limit of {MAX_IMPORT_ROWS} rows per file.",
                )

            row_dict = {
                headers[i]: raw_values[i] if i < len(raw_values) else None
                for i in range(len(headers))
                if headers[i]
            }

            row_errors: list[str] = []
            name_val = _cell_str(row_dict.get("name")) or ""
            if len(name_val) < 2 or len(name_val) > 160:
                row_errors.append("Material name must be between 2 and 160 characters.")

            code_val = _cell_str(row_dict.get("material_code"))
            if code_val and len(code_val) > 64:
                row_errors.append("material_code must be at most 64 characters.")

            brand_val = _cell_str(row_dict.get("brand"))
            if brand_val and len(brand_val) > 100:
                row_errors.append("brand must be at most 100 characters.")

            model_val = _cell_str(row_dict.get("model_number"))
            if model_val and len(model_val) > 100:
                row_errors.append("model_number must be at most 100 characters.")

            specs_val = _cell_str(row_dict.get("specifications"))
            if specs_val and len(specs_val) > 1000:
                row_errors.append("specifications must be at most 1000 characters.")

            desc_val = _cell_str(row_dict.get("description"))
            if desc_val and len(desc_val) > 2000:
                row_errors.append("description must be at most 2000 characters.")

            hsn_val = _cell_str(row_dict.get("hsn_code"))
            if hsn_val and len(hsn_val) > 20:
                row_errors.append("hsn_code must be at most 20 characters.")

            cat_name_raw = _cell_str(row_dict.get("category"))
            cat_id: UUID | None = None
            cat_resolved_name: str | None = None
            if cat_name_raw:
                matched_cat = category_by_name.get(cat_name_raw.lower())
                if not matched_cat:
                    row_errors.append(
                        f"Unknown active category '{cat_name_raw}'. Add it in Categories or leave blank."
                    )
                else:
                    cat_id = UUID(str(matched_cat["id"]))
                    cat_resolved_name = str(matched_cat["name"])

            unit_raw = _cell_str(row_dict.get("unit"))
            unit_id: UUID | None = None
            unit_resolved_name: str | None = None
            if unit_raw:
                matched_unit = unit_lookup.get(unit_raw.lower())
                if not matched_unit:
                    row_errors.append(
                        f"Unknown active unit '{unit_raw}'. Add it in Units or leave blank."
                    )
                else:
                    unit_id = UUID(str(matched_unit["id"]))
                    unit_resolved_name = f"{matched_unit['name']} ({matched_unit['symbol']})"

            purchase_dec: Decimal | None = None
            try:
                purchase_dec = parse_strict_decimal(
                    row_dict.get("purchase_price"),
                    field_name="purchase_price",
                    allow_none=True,
                    min_value=DECIMAL_ZERO,
                    max_value=Decimal("9999999999.99"),
                )
            except ValueError as exc:
                row_errors.append(str(exc))

            selling_dec: Decimal | None = None
            raw_selling = row_dict.get("selling_price")
            try:
                if raw_selling is None or (isinstance(raw_selling, str) and not raw_selling.strip()):
                    selling_dec = DECIMAL_ZERO
                else:
                    selling_dec = parse_strict_decimal(
                        raw_selling,
                        field_name="selling_price",
                        allow_none=False,
                        min_value=DECIMAL_ZERO,
                        max_value=Decimal("9999999999.99"),
                    )
            except ValueError as exc:
                row_errors.append(str(exc))

            gst_dec: Decimal | None = None
            raw_gst = row_dict.get("gst_rate")
            try:
                if raw_gst is None or (isinstance(raw_gst, str) and not raw_gst.strip()):
                    gst_dec = Decimal("18.00")
                else:
                    gst_dec = parse_strict_decimal(
                        raw_gst,
                        field_name="gst_rate",
                        allow_none=False,
                        min_value=DECIMAL_ZERO,
                        max_value=DECIMAL_HUNDRED,
                    )
            except ValueError as exc:
                row_errors.append(str(exc))

            row_status: str = "valid"
            duplicate_reason: str | None = None
            existing_match_id: UUID | None = None

            if row_errors:
                row_status = "error"
            else:
                ident = normalize_identity_key(name_val, brand_val, model_val)
                code_key = code_val.lower() if code_val else None

                if code_key and code_key in seen_file_codes:
                    row_status = "duplicate_in_file"
                    duplicate_reason = (
                        f"Duplicate material_code '{code_val}' (already in row {seen_file_codes[code_key]})."
                    )
                elif ident in seen_file_identities:
                    row_status = "duplicate_in_file"
                    duplicate_reason = (
                        f"Duplicate name/brand/model combination (already in row {seen_file_identities[ident]})."
                    )
                elif code_key and code_key in existing_by_code:
                    row_status = "duplicate_existing"
                    existing_match_id = UUID(existing_by_code[code_key])
                    duplicate_reason = (
                        f"Material code '{code_val}' already exists in catalogue; existing prices will not be overwritten."
                    )
                elif ident in existing_by_identity:
                    row_status = "duplicate_existing"
                    existing_match_id = UUID(existing_by_identity[ident])
                    duplicate_reason = (
                        "Matching material name, brand, and model already exists in catalogue; existing prices will not be overwritten."
                    )

                if code_key:
                    seen_file_codes.setdefault(code_key, row_num)
                seen_file_identities.setdefault(ident, row_num)

            preview_rows.append(
                MaterialImportPreviewRow(
                    row_number=row_num,
                    status=row_status,  # type: ignore[arg-type]
                    errors=row_errors,
                    duplicate_reason=duplicate_reason,
                    existing_material_id=existing_match_id,
                    category_id=cat_id,
                    category_name=cat_resolved_name or cat_name_raw,
                    unit_id=unit_id,
                    unit_name=unit_resolved_name or unit_raw,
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
    finally:
        wb.close()

    if non_empty_count == 0:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="The uploaded Excel sheet contains no material rows.",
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
        total_rows=non_empty_count,
        valid_count=valid_count,
        error_count=error_count,
        duplicate_count=duplicate_count,
        rows=preview_rows,
        warnings=warnings,
    )
