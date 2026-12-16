"""Server-side canonical serialization & HMAC-SHA256 attestation for quotation finalization."""

import hashlib
import hmac
import json
from typing import Any
from uuid import UUID

from fastapi import HTTPException, status


def canonical_json(value: Any) -> str:
    """Serialize JSON value deterministically matching PostgreSQL public._canonical_json_text()."""
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def canonical_json_sha256(value: Any) -> str:
    """Compute lowercase SHA-256 hex digest of deterministic canonical JSON."""
    return hashlib.sha256(canonical_json(value).encode("utf-8")).hexdigest()


def validate_signing_secret(secret: str | None) -> str:
    """Ensure a strong server-side signing secret is configured without leaking its value."""
    cleaned = (secret or "").strip()
    if len(cleaned) < 32:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Quotation document attestation signing key is not configured on the server.",
        )
    return cleaned


def sign_hmac_sha256_hex(secret: str, message: str) -> str:
    """Compute lowercase HMAC-SHA256 hex signature (RFC 2104)."""
    return hmac.new(
        secret.encode("utf-8"),
        message.encode("utf-8"),
        hashlib.sha256,
    ).hexdigest()


def verify_hmac_sha256_hex(secret: str, message: str, provided_hmac: str) -> bool:
    """Constant-time verification of a lowercase HMAC-SHA256 hex signature."""
    expected = sign_hmac_sha256_hex(secret, message)
    return hmac.compare_digest(expected, provided_hmac.strip().lower())


def build_attempt_canonical_message(
    *,
    key_id: str,
    company_id: UUID,
    quotation_id: UUID,
    expected_version: int,
    attempt_id: UUID,
    pdf_storage_path: str,
    docx_storage_path: str,
    expires_at_epoch: int,
) -> str:
    """Canonical signing payload authorizing creation of one bounded finalization attempt."""
    return "\n".join(
        [
            "wirequote:attempt:v1",
            key_id.strip(),
            str(company_id).lower(),
            str(quotation_id).lower(),
            str(expected_version),
            str(attempt_id).lower(),
            pdf_storage_path,
            docx_storage_path,
            str(expires_at_epoch),
        ]
    )


def build_finalization_canonical_message(
    *,
    key_id: str,
    company_id: UUID,
    quotation_id: UUID,
    expected_version: int,
    attempt_id: UUID,
    pdf_storage_path: str,
    docx_storage_path: str,
    pdf_sha256: str,
    docx_sha256: str,
    pdf_size_bytes: int,
    docx_size_bytes: int,
    snapshot_digest: str,
    template_branding_digest: str,
    expires_at_epoch: int,
) -> str:
    """Canonical signing payload binding artifacts, digests, metadata & expiration for issuance."""
    return "\n".join(
        [
            "wirequote:finalize:v1",
            key_id.strip(),
            str(company_id).lower(),
            str(quotation_id).lower(),
            str(expected_version),
            str(attempt_id).lower(),
            pdf_storage_path,
            docx_storage_path,
            pdf_sha256.lower(),
            docx_sha256.lower(),
            str(pdf_size_bytes),
            str(docx_size_bytes),
            snapshot_digest.lower(),
            template_branding_digest.lower(),
            str(expires_at_epoch),
        ]
    )
