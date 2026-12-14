"""Shared secure Excel (.xlsx) workbook validation, formula protection, and cell helpers."""

from decimal import Decimal
from io import BytesIO
from typing import Any, Sequence
from uuid import UUID
import zipfile

from fastapi import HTTPException, status
from openpyxl import Workbook, load_workbook
from openpyxl.styles import Font, PatternFill

from app.schemas.catalogue_common import (
    DECIMAL_HUNDRED,
    DECIMAL_ZERO,
    parse_strict_decimal,
)

MAX_IMPORT_FILE_BYTES = 2 * 1024 * 1024  # 2 MB
MAX_IMPORT_UNCOMPRESSED_BYTES = 20 * 1024 * 1024  # 20 MB zip-bomb ceiling
MAX_IMPORT_ZIP_ENTRIES = 200
MAX_IMPORT_ROWS = 500

XLSX_MEDIA_TYPE = (
    "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
)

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


def write_safe_cell(cell: Any, value: Any) -> None:
    """Write a cell value safely with numeric Decimal formatting or formula-escaped text."""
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


def cell_str(raw: Any) -> str | None:
    """Convert cell value to a trimmed string or None if empty."""
    if raw is None:
        return None
    text = str(raw).strip()
    return text or None


def build_template_workbook_bytes(
    *,
    sheet_title: str,
    columns: Sequence[str],
    instructions: Sequence[tuple[str, str]],
) -> bytes:
    """Generate a clean blank .xlsx import template with headers and guidance sheet."""
    wb = Workbook()
    ws = wb.active
    ws.title = sheet_title

    header_fill = PatternFill(start_color="0F172A", end_color="0F172A", fill_type="solid")
    header_font = Font(color="FFFFFF", bold=True)

    for col_idx, header in enumerate(columns, start=1):
        cell = ws.cell(row=1, column=col_idx, value=header)
        cell.fill = header_fill
        cell.font = header_font
        ws.column_dimensions[cell.column_letter].width = 20

    guide = wb.create_sheet("Instructions")
    for row_idx, (label, detail) in enumerate(instructions, start=1):
        write_safe_cell(guide.cell(row=row_idx, column=1), label)
        write_safe_cell(guide.cell(row=row_idx, column=2), detail)
    guide.column_dimensions["A"].width = 30
    guide.column_dimensions["B"].width = 75

    buf = BytesIO()
    wb.save(buf)
    return buf.getvalue()


def build_export_workbook_bytes(
    *,
    sheet_title: str,
    columns: Sequence[str],
    row_maps: Sequence[dict[str, Any]],
) -> bytes:
    """Write normalized row maps into a formula-safe .xlsx workbook."""
    wb = Workbook()
    ws = wb.active
    ws.title = sheet_title

    header_fill = PatternFill(start_color="0F172A", end_color="0F172A", fill_type="solid")
    header_font = Font(color="FFFFFF", bold=True)

    for col_idx, header in enumerate(columns, start=1):
        cell = ws.cell(row=1, column=col_idx, value=header)
        cell.fill = header_fill
        cell.font = header_font
        ws.column_dimensions[cell.column_letter].width = 20

    for row_idx, row_map in enumerate(row_maps, start=2):
        for col_idx, col_name in enumerate(columns, start=1):
            write_safe_cell(ws.cell(row=row_idx, column=col_idx), row_map.get(col_name))

    buf = BytesIO()
    wb.save(buf)
    return buf.getvalue()


def _is_formula_cell(cell: Any) -> bool:
    if getattr(cell, "data_type", None) == "f":
        return True
    val = getattr(cell, "value", None)
    return isinstance(val, str) and val.lstrip().startswith("=")


def validate_and_load_xlsx_rows(
    *,
    file_name: str,
    file_bytes: bytes,
    allowed_columns: Sequence[str],
    empty_rows_detail: str,
) -> list[tuple[int, dict[str, Any]]]:
    """Validate uploaded .xlsx file safely (size, zip-bomb, formula cells, headers) and stream rows."""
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
        wb = load_workbook(BytesIO(file_bytes), read_only=True, data_only=False)
    except (zipfile.BadZipFile, OSError, ValueError) as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="Could not parse the uploaded .xlsx workbook.",
        ) from exc

    parsed_rows: list[tuple[int, dict[str, Any]]] = []
    try:
        ws = wb.active
        rows_iter = ws.iter_rows(values_only=False)
        try:
            header_cells = next(rows_iter)
        except StopIteration as exc:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail="The uploaded Excel sheet contains no header row.",
            ) from exc

        headers: list[str] = []
        seen_headers: set[str] = set()
        for col_idx, cell in enumerate(header_cells, start=1):
            if _is_formula_cell(cell):
                raise HTTPException(
                    status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                    detail=f"Excel formula cells are not permitted in uploaded workbooks (row 1, column {col_idx}).",
                )
            raw_h = cell.value
            normalized = str(raw_h).strip().lower() if raw_h is not None else ""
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

        unknown_headers = [h for h in headers if h and h not in allowed_columns]
        if unknown_headers:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail=f"Unrecognized columns: {', '.join(unknown_headers)}. Use the official import template.",
            )

        for row_num, row_cells in enumerate(rows_iter, start=2):
            for col_idx, cell in enumerate(row_cells, start=1):
                if _is_formula_cell(cell):
                    raise HTTPException(
                        status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                        detail=f"Excel formula cells are not permitted in uploaded workbooks (row {row_num}, column {col_idx}).",
                    )

            raw_values = [cell.value for cell in row_cells]
            if not any(v is not None and str(v).strip() != "" for v in raw_values):
                continue

            if len(parsed_rows) + 1 > MAX_IMPORT_ROWS:
                raise HTTPException(
                    status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                    detail=f"Import exceeds maximum limit of {MAX_IMPORT_ROWS} rows per file.",
                )

            row_dict = {
                headers[i]: raw_values[i] if i < len(raw_values) else None
                for i in range(len(headers))
                if headers[i]
            }
            parsed_rows.append((row_num, row_dict))
    finally:
        wb.close()

    if not parsed_rows:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=empty_rows_detail,
        )

    return parsed_rows


def build_category_unit_lookups(
    categories: list[dict[str, Any]],
    units: list[dict[str, Any]],
) -> tuple[dict[str, dict[str, Any]], dict[str, dict[str, Any]]]:
    """Build case-insensitive lookups for active categories and units."""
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
    return category_by_name, unit_lookup


def resolve_category_and_unit_cells(
    row_dict: dict[str, Any],
    category_by_name: dict[str, dict[str, Any]],
    unit_lookup: dict[str, dict[str, Any]],
    row_errors: list[str],
) -> tuple[UUID | None, str | None, UUID | None, str | None]:
    """Resolve optional category and unit cells against active company metadata."""
    cat_name_raw = cell_str(row_dict.get("category"))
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

    unit_raw = cell_str(row_dict.get("unit"))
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

    return cat_id, cat_resolved_name or cat_name_raw, unit_id, unit_resolved_name or unit_raw


def parse_catalogue_pricing_cells(
    row_dict: dict[str, Any],
    *,
    cost_field_name: str,
    row_errors: list[str],
) -> tuple[Decimal | None, Decimal | None, Decimal | None]:
    """Validate optional internal cost, selling_price, and gst_rate cells."""
    cost_dec: Decimal | None = None
    try:
        cost_dec = parse_strict_decimal(
            row_dict.get(cost_field_name),
            field_name=cost_field_name,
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

    return cost_dec, selling_dec, gst_dec
