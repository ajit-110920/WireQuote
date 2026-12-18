"""Strict security validation for historical PDF and DOCX quotation uploads."""

from dataclasses import dataclass
import hashlib
from io import BytesIO
import posixpath
import re
import zipfile
from xml.etree import ElementTree as ET

from docx import Document as DocxDocument
from pypdf import PdfReader

from app.core.config import Settings

PDF_EXTENSION = "pdf"
DOCX_EXTENSION = "docx"

ALLOWED_MIME_BY_EXTENSION: dict[str, str] = {
    PDF_EXTENSION: "application/pdf",
    DOCX_EXTENSION: "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
}

_SAFE_FILENAME_RE = re.compile(r"[^A-Za-z0-9._-]+")
_SUSPICIOUS_PDF_ACTIONS: tuple[bytes, ...] = (b"/JavaScript", b"/JS", b"/Launch")


class HistoricalFileValidationError(ValueError):
    """Raised when an uploaded historical document fails safety or format validation."""

    def __init__(self, message: str, *, error_code: str = "invalid_historical_file") -> None:
        super().__init__(message)
        self.error_code = error_code


@dataclass(frozen=True, slots=True)
class ValidatedHistoricalFile:
    original_filename: str
    safe_filename: str
    file_extension: str
    mime_type: str
    file_size_bytes: int
    sha256_hash: str
    warnings: list[str]
    page_count_hint: int | None = None


def sanitize_historical_filename(raw_filename: str | None) -> str:
    """Normalize an uploaded filename to a safe basename without path traversal or control bytes."""
    candidate = (raw_filename or "").replace("\x00", "").strip()
    candidate = candidate.replace("\\", "/")
    basename = posixpath.basename(candidate).strip()
    if not basename or basename in {".", ".."}:
        return "historical-quotation.pdf"
    cleaned = _SAFE_FILENAME_RE.sub("_", basename).strip("._")
    if not cleaned:
        return "historical-quotation.pdf"
    return cleaned[:160]


def _validate_pdf_bytes(content: bytes) -> tuple[int, list[str]]:
    if b"%PDF-" not in content[:1024]:
        raise HistoricalFileValidationError(
            "Invalid PDF signature: file does not start with a %PDF- header.",
            error_code="malformed_pdf",
        )

    for marker in _SUSPICIOUS_PDF_ACTIONS:
        if marker in content:
            raise HistoricalFileValidationError(
                "PDF rejected because it contains active script or launch actions.",
                error_code="unsafe_pdf_active_content",
            )

    try:
        reader = PdfReader(BytesIO(content), strict=False)
    except Exception as exc:
        raise HistoricalFileValidationError(
            f"Malformed or unreadable PDF document: {exc}",
            error_code="malformed_pdf",
        ) from exc

    if reader.is_encrypted:
        raise HistoricalFileValidationError(
            "Encrypted or password-protected PDFs are not supported. Remove protection and re-upload.",
            error_code="encrypted_pdf",
        )

    try:
        page_count = len(reader.pages)
    except Exception as exc:
        raise HistoricalFileValidationError(
            f"Unable to read PDF pages: {exc}",
            error_code="malformed_pdf",
        ) from exc

    if page_count < 1:
        raise HistoricalFileValidationError(
            "PDF contains zero pages.",
            error_code="empty_pdf",
        )

    warnings: list[str] = []
    # Check non-failing URI / external references safely for audit visibility
    try:
        for page in reader.pages[: min(page_count, 10)]:
            annots = page.get("/Annots") or []
            if annots:
                for annot_ref in annots:
                    annot = annot_ref.get_object()
                    action = annot.get("/A") if isinstance(annot, dict) else None
                    if isinstance(action, dict) and action.get("/S") in ("/JavaScript", "/Launch"):
                        raise HistoricalFileValidationError(
                            "PDF annotation contains disallowed JavaScript/Launch action.",
                            error_code="unsafe_pdf_active_content",
                        )
    except HistoricalFileValidationError:
        raise
    except Exception:
        warnings.append("Partial PDF annotation metadata skipped during static safety check.")

    return page_count, warnings


def _validate_docx_bytes(content: bytes, settings: Settings) -> list[str]:
    if not content.startswith(b"PK\x03\x04"):
        raise HistoricalFileValidationError(
            "Invalid DOCX signature: file is not a valid OOXML ZIP container.",
            error_code="malformed_docx",
        )

    warnings: list[str] = []
    try:
        with zipfile.ZipFile(BytesIO(content), "r") as zf:
            infos = zf.infolist()
            if len(infos) > settings.historical_max_docx_entries:
                raise HistoricalFileValidationError(
                    "DOCX archive exceeds safe OOXML entry limit.",
                    error_code="zip_bomb_rejected",
                )

            total_uncompressed = 0
            has_document_xml = False
            for info in infos:
                name_lower = info.filename.lower()
                if ".." in name_lower or name_lower.startswith("/") or name_lower.startswith("\\"):
                    raise HistoricalFileValidationError(
                        "DOCX archive contains unsafe entry paths.",
                        error_code="unsafe_docx_path",
                    )
                if "vbaproject" in name_lower or name_lower.endswith(".bin"):
                    raise HistoricalFileValidationError(
                        "Macro-enabled Word files (VBA) are not permitted.",
                        error_code="unsafe_docx_macro",
                    )
                if name_lower == "word/document.xml":
                    has_document_xml = True

                total_uncompressed += max(0, info.file_size)
                if total_uncompressed > settings.historical_max_docx_uncompressed_bytes:
                    raise HistoricalFileValidationError(
                        "DOCX uncompressed content exceeds safe ZIP bomb threshold.",
                        error_code="zip_bomb_rejected",
                    )
                if info.compress_size > 0:
                    ratio = info.file_size / info.compress_size
                    if ratio > settings.historical_max_docx_compression_ratio and info.file_size > 1_048_576:
                        raise HistoricalFileValidationError(
                            "DOCX compression ratio exceeds safe ZIP bomb limit.",
                            error_code="zip_bomb_rejected",
                        )

                # Inspect relationship files for external hyperlinks (kept inert & flagged)
                if name_lower.endswith(".rels") and info.file_size <= 512_000:
                    rels_bytes = zf.read(info.filename)
                    try:
                        root = ET.fromstring(rels_bytes)
                        for rel in root:
                            if rel.attrib.get("TargetMode") == "External":
                                warnings.append("External OOXML relationship detected; external links are never fetched.")
                                break
                    except ET.ParseError:
                        warnings.append("Unparseable OOXML relationship entry ignored.")

            if not has_document_xml:
                raise HistoricalFileValidationError(
                    "Invalid DOCX structure: missing word/document.xml.",
                    error_code="malformed_docx",
                )

        # Confirm python-docx opens cleanly without malformed XML errors
        DocxDocument(BytesIO(content))
    except HistoricalFileValidationError:
        raise
    except zipfile.BadZipFile as exc:
        raise HistoricalFileValidationError(
            f"Malformed or encrypted DOCX archive: {exc}",
            error_code="malformed_docx",
        ) from exc
    except Exception as exc:
        raise HistoricalFileValidationError(
            f"Unable to open DOCX document safely: {exc}",
            error_code="malformed_docx",
        ) from exc

    return list(dict.fromkeys(warnings))


def validate_historical_upload(
    *,
    filename: str | None,
    declared_content_type: str | None,
    content: bytes,
    settings: Settings,
) -> ValidatedHistoricalFile:
    """Validate uploaded PDF or DOCX bytes strictly before uploading to private Storage."""
    if not content:
        raise HistoricalFileValidationError("Uploaded file is empty.", error_code="empty_file")

    if len(content) > settings.historical_max_file_bytes:
        max_mb = settings.historical_max_file_bytes // (1024 * 1024)
        raise HistoricalFileValidationError(
            f"File exceeds maximum allowed size of {max_mb} MB.",
            error_code="file_too_large",
        )

    safe_name = sanitize_historical_filename(filename)
    ext = safe_name.rsplit(".", 1)[-1].lower() if "." in safe_name else ""
    if ext not in ALLOWED_MIME_BY_EXTENSION:
        raise HistoricalFileValidationError(
            "Only PDF (.pdf) and Word (.docx) historical quotation files are supported.",
            error_code="unsupported_file_type",
        )

    expected_mime = ALLOWED_MIME_BY_EXTENSION[ext]
    cleaned_mime = (declared_content_type or "").split(";", 1)[0].strip().lower()
    if cleaned_mime and cleaned_mime not in {expected_mime, "application/octet-stream"}:
        raise HistoricalFileValidationError(
            f"Declared MIME type '{cleaned_mime}' does not match '.{ext}' document.",
            error_code="mime_mismatch",
        )

    page_count_hint: int | None = None
    if ext == PDF_EXTENSION:
        page_count_hint, warnings = _validate_pdf_bytes(content)
    else:
        warnings = _validate_docx_bytes(content, settings)

    sha256_hash = hashlib.sha256(content).hexdigest()
    return ValidatedHistoricalFile(
        original_filename=(filename or safe_name).strip()[:255] or safe_name,
        safe_filename=safe_name,
        file_extension=ext,
        mime_type=expected_mime,
        file_size_bytes=len(content),
        sha256_hash=sha256_hash,
        warnings=warnings,
        page_count_hint=page_count_hint,
    )
