"""Native PDF/DOCX extraction, header/footer dedup, optional OCR fallback, and Indian numeric parsing."""

from dataclasses import dataclass, field
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from io import BytesIO
import logging
import re
import shutil
from typing import Any

from docx import Document as DocxDocument
import pdfplumber
from pypdf import PdfReader

from app.core.config import Settings

logger = logging.getLogger(__name__)

_NUMERIC_GROUP_RE = re.compile(r"[-+]?(?:\d{1,3}(?:,\d{2,3})+|\d+)(?:\.\d+)?")
_DATE_PATTERNS: tuple[tuple[re.Pattern[str], str], ...] = (
    (re.compile(r"\b(\d{4})-(\d{1,2})-(\d{1,2})\b"), "%Y-%m-%d"),
    (re.compile(r"\b(\d{1,2})[./-](\d{1,2})[./-](\d{4})\b"), "%d-%m-%Y"),
    (re.compile(r"\b(\d{1,2})[./-](\d{1,2})[./-](\d{2})\b"), "%d-%m-%y"),
)

_UNIT_ALIASES: dict[str, str] = {
    "no": "Nos",
    "nos": "Nos",
    "no.": "Nos",
    "nos.": "Nos",
    "pcs": "Nos",
    "pc": "Nos",
    "unit": "Nos",
    "units": "Nos",
    "each": "Nos",
    "mtr": "Mtr",
    "mtrs": "Mtr",
    "m": "Mtr",
    "meter": "Mtr",
    "meters": "Mtr",
    "metre": "Mtr",
    "metres": "Mtr",
    "rmt": "Rmt",
    "r.m": "Rmt",
    "rm": "Rmt",
    "set": "Set",
    "sets": "Set",
    "lot": "Lot",
    "lots": "Lot",
    "ls": "Lot",
    "l.s": "Lot",
    "l.s.": "Lot",
    "lump sum": "Lot",
    "lumpsum": "Lot",
    "box": "Box",
    "boxes": "Box",
    "kg": "Kg",
    "kgs": "Kg",
    "pkt": "Pkt",
    "pkts": "Pkt",
    "sqft": "Sq.ft",
    "sq.ft": "Sq.ft",
    "sq ft": "Sq.ft",
    "ft": "Ft",
    "point": "Point",
    "points": "Point",
    "pts": "Point",
    "job": "Job",
    "day": "Day",
    "days": "Day",
}

_SPEC_TOKEN_PATTERNS: tuple[re.Pattern[str], ...] = (
    # Core x size (e.g., 4C x 16 sq mm, 3.5C 95 sqmm)
    re.compile(r"\b(\d+(?:\.\d+)?)\s*(?:core|cores|c)\s*(?:x|\*)?\s*(\d+(?:\.\d+)?)\s*(?:sq\.?\s*mm|sqmm|mm2)\b", re.I),
    # Standalone core count or cross-section
    re.compile(r"\b(\d+(?:\.\d+)?)\s*(?:core|cores|c)\b", re.I),
    re.compile(r"\b(\d+(?:\.\d+)?)\s*(?:sq\.?\s*mm|sqmm|mm2)\b", re.I),
    # Current, voltage, breaking capacity, pole, IP rating
    re.compile(r"\b(\d+(?:\.\d+)?)\s*(a|amp|amps|ka|kv|v|kw|kva|hp|w|ma)\b", re.I),
    re.compile(r"\b([1-4])\s*(?:pole|poles|p)\b", re.I),
    re.compile(r"\b(ip\s*\d{2})\b", re.I),
    # Common electrical keywords/materials
    re.compile(r"\b(xlpe|pvc|frls|lszh|armoured|armored|unarmoured|copper|cu|aluminium|aluminum|al|mcb|mccb|rccb|rcbo|acb|vcb|db|ht|lt|panel|earthing|gi|chemical|conduit)\b", re.I),
    # Model/SKU-like codes with letters + digits
    re.compile(r"\b([A-Z]{1,6}[-/]?\d{2,6}[A-Z0-9-]{0,6})\b"),
)


class DocumentExtractionError(Exception):
    """Raised when document extraction cannot recover usable text or OCR is unavailable."""

    def __init__(
        self,
        message: str,
        *,
        error_code: str = "extraction_failed",
        retryable: bool = False,
        ocr_status: str = "not_needed",
    ) -> None:
        super().__init__(message)
        self.error_code = error_code
        self.retryable = retryable
        self.ocr_status = ocr_status


@dataclass(slots=True)
class ExtractedTable:
    page_number: int
    table_index: int
    source_locator: str
    headers: list[str]
    rows: list[list[str]]


@dataclass(slots=True)
class ExtractedPage:
    page_number: int
    raw_text: str
    cleaned_text: str
    ocr_applied: bool = False
    warnings: list[str] = field(default_factory=list)


@dataclass(slots=True)
class ExtractedDocumentContent:
    file_extension: str
    page_count: int
    pages: list[ExtractedPage]
    tables: list[ExtractedTable]
    repeated_headers: list[str]
    repeated_footers: list[str]
    full_text: str
    ocr_used: bool
    ocr_status: str
    warnings: list[str]


def parse_indian_decimal(raw_value: str | None) -> Decimal | None:
    """Parse INR/Western formatted numeric values cleanly using Decimal without fabricating numbers."""
    if not raw_value:
        return None
    cleaned = raw_value.replace("\u20b9", "").replace("Rs.", "").replace("Rs", "").replace("INR", "")
    cleaned = cleaned.replace("/-", "").replace("only", "").strip()
    match = _NUMERIC_GROUP_RE.search(cleaned)
    if not match:
        return None
    token = match.group(0).replace(",", "")
    try:
        return Decimal(token)
    except InvalidOperation:
        return None


def parse_date_string(raw_value: str | None) -> date | None:
    """Parse common Indian quotation date formats safely, returning None when ambiguous or absent."""
    if not raw_value:
        return None
    cleaned = raw_value.strip()
    for regex, fmt in _DATE_PATTERNS:
        m = regex.search(cleaned)
        if not m:
            continue
        candidate = m.group(0).replace(".", "-").replace("/", "-")
        try:
            return datetime.strptime(candidate, fmt).date()
        except ValueError:
            continue
    return None


def normalize_unit(raw_unit: str | None) -> str | None:
    if not raw_unit:
        return None
    cleaned = re.sub(r"\s+", " ", raw_unit.strip()).lower()
    if not cleaned:
        return None
    return _UNIT_ALIASES.get(cleaned, raw_unit.strip()[:32])


def extract_electrical_spec_tokens(text: str | None) -> list[str]:
    """Extract normalized rating & spec tokens so exact electrical ratings never silently blur."""
    if not text:
        return []
    tokens: list[str] = []
    seen: set[str] = set()

    def _add(tok: str) -> None:
        norm = re.sub(r"\s+", "", tok.strip().lower())
        if norm and norm not in seen:
            seen.add(norm)
            tokens.append(norm)

    # First pattern: 4C x 16 sq mm -> emit '4c', '16sqmm', and composite '4c_16sqmm'
    for m in _SPEC_TOKEN_PATTERNS[0].finditer(text):
        cores, sqmm = m.group(1), m.group(2)
        _add(f"{cores}c")
        _add(f"{sqmm}sqmm")
        _add(f"{cores}c_{sqmm}sqmm")

    # Remaining specific patterns
    for pat in _SPEC_TOKEN_PATTERNS[1:]:
        for m in pat.finditer(text):
            if m.lastindex and m.lastindex >= 2:
                val, unit = m.group(1), m.group(2).lower()
                if unit in {"amp", "amps"}:
                    unit = "a"
                _add(f"{val}{unit}")
            else:
                grp = m.group(1)
                if pat is _SPEC_TOKEN_PATTERNS[3]:
                    _add(f"{grp}p")
                else:
                    _add(grp)

    return tokens


def _check_ocr_available(settings: Settings) -> tuple[bool, str]:
    if not settings.historical_ocr_enabled:
        return False, "disabled"
    tesseract_bin = shutil.which("tesseract")
    if not tesseract_bin:
        return False, "unavailable"
    try:
        import pytesseract  # noqa: F401
    except ImportError:
        return False, "unavailable"
    return True, "applied"


def _ocr_pdf_page(pdf_bytes: bytes, page_index: int) -> str:
    import pypdfium2
    import pytesseract

    doc = pypdfium2.PdfDocument(BytesIO(pdf_bytes))
    try:
        page = doc[page_index]
        bitmap = page.render(scale=2.0)
        pil_img = bitmap.to_pil()
        return (pytesseract.image_to_string(pil_img) or "").strip()
    finally:
        doc.close()


def _detect_repeated_headers_footers(raw_pages: list[str]) -> tuple[list[str], list[str], list[str]]:
    if len(raw_pages) < 2:
        return [], [], raw_pages

    first_lines: dict[str, int] = {}
    last_lines: dict[str, int] = {}
    split_pages: list[list[str]] = []

    for text in raw_pages:
        lines = [ln.strip() for ln in text.splitlines() if ln.strip()]
        split_pages.append(lines)
        if lines:
            first_lines[lines[0]] = first_lines.get(lines[0], 0) + 1
            if len(lines) > 1:
                last_lines[lines[-1]] = last_lines.get(lines[-1], 0) + 1

    threshold = max(2, (len(raw_pages) + 1) // 2)
    rep_headers = [ln for ln, cnt in first_lines.items() if cnt >= threshold and len(ln) <= 140]
    rep_footers = [ln for ln, cnt in last_lines.items() if cnt >= threshold and len(ln) <= 140]

    cleaned_pages: list[str] = []
    for lines in split_pages:
        filtered = list(lines)
        if filtered and filtered[0] in rep_headers:
            filtered = filtered[1:]
        if filtered and filtered[-1] in rep_footers:
            filtered = filtered[:-1]
        cleaned_pages.append("\n".join(filtered))

    return rep_headers, rep_footers, cleaned_pages


def _clean_table_cell(val: Any) -> str:
    if val is None:
        return ""
    return re.sub(r"\s+", " ", str(val)).strip()


def _extract_pdf_content(content: bytes, settings: Settings) -> ExtractedDocumentContent:
    warnings: list[str] = []
    ocr_ready, ocr_probe_status = _check_ocr_available(settings)

    raw_texts: list[str] = []
    tables: list[ExtractedTable] = []
    ocr_used = False
    ocr_status = "not_needed"
    scanned_pages: list[int] = []

    try:
        reader = PdfReader(BytesIO(content), strict=False)
        if reader.is_encrypted:
            raise DocumentExtractionError(
                "PDF is password-protected or encrypted.",
                error_code="encrypted_pdf",
                ocr_status="not_needed",
            )
    except DocumentExtractionError:
        raise
    except Exception as exc:
        raise DocumentExtractionError(
            f"Malformed PDF cannot be parsed: {exc}",
            error_code="malformed_pdf",
        ) from exc

    with pdfplumber.open(BytesIO(content)) as pdf:
        page_count = len(pdf.pages)
        if page_count == 0:
            raise DocumentExtractionError("PDF contains zero pages.", error_code="empty_pdf")

        for idx, page in enumerate(pdf.pages):
            page_no = idx + 1
            text = (page.extract_text() or "").strip()
            if len(re.sub(r"\s+", "", text)) < 15:
                scanned_pages.append(page_no)
                if ocr_ready:
                    try:
                        ocr_text = _ocr_pdf_page(content, idx)
                        if len(re.sub(r"\s+", "", ocr_text)) >= 10:
                            text = ocr_text
                            ocr_used = True
                            ocr_status = "applied"
                    except Exception as exc:
                        logger.warning("OCR fallback failed on PDF page %d: %s", page_no, exc)
                        warnings.append(f"Page {page_no} OCR fallback failed.")
                        ocr_status = "failed"
                else:
                    ocr_status = ocr_probe_status

            raw_texts.append(text)

            try:
                raw_tables = page.extract_tables() or []
            except Exception:
                raw_tables = []
            for t_idx, raw_table in enumerate(raw_tables):
                cleaned_rows = [
                    [_clean_table_cell(cell) for cell in row]
                    for row in raw_table
                    if row and any(_clean_table_cell(cell) for cell in row)
                ]
                if not cleaned_rows:
                    continue
                headers = cleaned_rows[0]
                data_rows = cleaned_rows[1:] if len(cleaned_rows) > 1 else []
                tables.append(
                    ExtractedTable(
                        page_number=page_no,
                        table_index=t_idx + 1,
                        source_locator=f"Page {page_no}, Table {t_idx + 1}",
                        headers=headers,
                        rows=data_rows,
                    )
                )

    if scanned_pages and not ocr_used:
        warnings.append(
            f"Pages {scanned_pages} appear scanned or image-only; OCR is {ocr_status}."
        )

    rep_headers, rep_footers, cleaned_texts = _detect_repeated_headers_footers(raw_texts)
    pages = [
        ExtractedPage(
            page_number=idx + 1,
            raw_text=raw_texts[idx],
            cleaned_text=cleaned_texts[idx],
            ocr_applied=ocr_used and ((idx + 1) in scanned_pages),
        )
        for idx in range(len(raw_texts))
    ]
    combined = "\n\n".join(
        f"--- Page {p.page_number} ---\n{p.cleaned_text}"
        for p in pages
        if p.cleaned_text.strip()
    ).strip()

    if not combined and not tables:
        if scanned_pages and not ocr_ready:
            raise DocumentExtractionError(
                f"Document appears scanned/image-only and OCR is {ocr_status}. Configure Tesseract OCR or upload text-based PDF/DOCX.",
                error_code="ocr_unavailable",
                ocr_status=ocr_status,
            )
        raise DocumentExtractionError(
            "No extractable text or table data found in PDF.",
            error_code="empty_extraction",
            ocr_status=ocr_status,
        )

    return ExtractedDocumentContent(
        file_extension="pdf",
        page_count=len(pages),
        pages=pages,
        tables=tables,
        repeated_headers=rep_headers,
        repeated_footers=rep_footers,
        full_text=combined,
        ocr_used=ocr_used,
        ocr_status=ocr_status,
        warnings=warnings,
    )


def _extract_docx_content(content: bytes) -> ExtractedDocumentContent:
    try:
        doc = DocxDocument(BytesIO(content))
    except Exception as exc:
        raise DocumentExtractionError(
            f"Unable to read DOCX content: {exc}",
            error_code="malformed_docx",
        ) from exc

    para_lines = [p.text.strip() for p in doc.paragraphs if p.text and p.text.strip()]
    tables: list[ExtractedTable] = []
    for t_idx, table in enumerate(doc.tables):
        cleaned_rows: list[list[str]] = []
        for row in table.rows:
            cells = [_clean_table_cell(c.text) for c in row.cells]
            if any(cells):
                cleaned_rows.append(cells)
        if not cleaned_rows:
            continue
        tables.append(
            ExtractedTable(
                page_number=1,
                table_index=t_idx + 1,
                source_locator=f"Document, Table {t_idx + 1}",
                headers=cleaned_rows[0],
                rows=cleaned_rows[1:] if len(cleaned_rows) > 1 else [],
            )
        )

    table_text_blocks: list[str] = []
    for t in tables:
        lines = [" | ".join(t.headers)] + [" | ".join(r) for r in t.rows]
        table_text_blocks.append(f"[{t.source_locator}]\n" + "\n".join(lines))

    full_text = "\n\n".join(
        block for block in ["\n".join(para_lines), "\n\n".join(table_text_blocks)] if block.strip()
    ).strip()

    if not full_text:
        raise DocumentExtractionError(
            "DOCX document contains no readable paragraphs or tables.",
            error_code="empty_extraction",
        )

    page = ExtractedPage(
        page_number=1,
        raw_text=full_text,
        cleaned_text=full_text,
        ocr_applied=False,
    )
    return ExtractedDocumentContent(
        file_extension="docx",
        page_count=1,
        pages=[page],
        tables=tables,
        repeated_headers=[],
        repeated_footers=[],
        full_text=full_text,
        ocr_used=False,
        ocr_status="not_needed",
        warnings=[],
    )


def extract_document_content(
    *,
    content: bytes,
    file_extension: str,
    settings: Settings,
) -> ExtractedDocumentContent:
    """Extract page text, tables, repeated headers/footers, and optional OCR fallback."""
    ext = file_extension.strip().lower()
    if ext == "pdf":
        return _extract_pdf_content(content, settings)
    if ext == "docx":
        return _extract_docx_content(content)
    raise DocumentExtractionError(
        f"Unsupported extension for extraction: {ext}",
        error_code="unsupported_file_type",
    )
