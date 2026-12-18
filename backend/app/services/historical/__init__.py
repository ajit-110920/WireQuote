"""Historical Document Intelligence package."""

from app.services.historical.chunking import (
    DEFAULT_EMBEDDING_CONFIG_VERSION,
    DEFAULT_EMBEDDING_DIMENSIONS,
    build_historical_chunks,
    embed_historical_chunks,
    l2_normalize_vector,
)
from app.services.historical.extractor import (
    DocumentExtractionError,
    ExtractedDocumentContent,
    extract_document_content,
    extract_electrical_spec_tokens,
    normalize_unit,
    parse_date_string,
    parse_indian_decimal,
)
from app.services.historical.file_security import (
    HistoricalFileValidationError,
    ValidatedHistoricalFile,
    sanitize_historical_filename,
    validate_historical_upload,
)
from app.services.historical.structured_parser import (
    HistoricalExtractedItemPayload,
    HistoricalExtractionPayload,
    extract_deterministic_quotation,
    parse_historical_quotation,
    redact_pii_for_ai,
)

__all__ = [
    "DEFAULT_EMBEDDING_CONFIG_VERSION",
    "DEFAULT_EMBEDDING_DIMENSIONS",
    "DocumentExtractionError",
    "ExtractedDocumentContent",
    "HistoricalExtractedItemPayload",
    "HistoricalExtractionPayload",
    "HistoricalFileValidationError",
    "ValidatedHistoricalFile",
    "build_historical_chunks",
    "embed_historical_chunks",
    "extract_deterministic_quotation",
    "extract_document_content",
    "extract_electrical_spec_tokens",
    "l2_normalize_vector",
    "normalize_unit",
    "parse_date_string",
    "parse_historical_quotation",
    "parse_indian_decimal",
    "redact_pii_for_ai",
    "sanitize_historical_filename",
    "validate_historical_upload",
]
