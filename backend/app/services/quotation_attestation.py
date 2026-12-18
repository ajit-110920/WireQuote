"""Server-side canonical serialization & HMAC-SHA256 attestation for quotation finalization."""

from decimal import Decimal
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
    """Ensure a strong server-side quotation signing secret is configured without leaking its value."""
    cleaned = (secret or "").strip()
    if len(cleaned) < 32:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Quotation document attestation signing key is not configured on the server.",
        )
    return cleaned


def validate_ai_signing_secret(secret: str | None) -> str:
    """Ensure a dedicated server-side AI usage signing secret is configured independently."""
    cleaned = (secret or "").strip()
    if len(cleaned) < 32:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Dedicated AI usage attestation signing key is not configured on the server.",
        )
    return cleaned


def validate_worker_signing_secret(secret: str | None) -> str:
    """Ensure a dedicated server-side historical worker HMAC secret is configured."""
    cleaned = (secret or "").strip()
    if len(cleaned) < 32:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Dedicated historical worker attestation signing key is not configured on the server.",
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


def build_ai_usage_begin_canonical_message(
    *,
    key_id: str,
    company_id: UUID,
    user_id: UUID,
    request_id: UUID,
    operation_type: str,
    provider: str,
    model: str,
    reserved_tokens: int,
    lease_seconds: int,
    expires_at_epoch: int,
) -> str:
    """Canonical signing payload authorizing one tenant-scoped AI usage & token reservation."""
    return "\n".join(
        [
            "wirequote:ai-usage-begin:v2",
            key_id.strip(),
            str(company_id).lower(),
            str(user_id).lower(),
            str(request_id).lower(),
            operation_type,
            provider,
            model,
            str(reserved_tokens),
            str(lease_seconds),
            str(expires_at_epoch),
        ]
    )


def build_ai_usage_complete_canonical_message(
    *,
    key_id: str,
    company_id: UUID,
    user_id: UUID,
    request_id: UUID,
    status_value: str,
    provider: str,
    model: str,
    input_tokens: int | None,
    output_tokens: int | None,
    total_tokens: int | None,
    estimated_cost_usd: Decimal | None,
    attempt_count: int,
    usage_is_partial: bool,
    duration_ms: int | None,
    error_category: str | None,
    expires_at_epoch: int,
) -> str:
    """Canonical signing payload certifying settled tokens, attempts, partial flag, and outcome."""
    cost_str = (
        ""
        if estimated_cost_usd is None
        else f"{Decimal(estimated_cost_usd).quantize(Decimal('0.000001')):.6f}"
    )
    return "\n".join(
        [
            "wirequote:ai-usage-complete:v2",
            key_id.strip(),
            str(company_id).lower(),
            str(user_id).lower(),
            str(request_id).lower(),
            status_value,
            provider,
            model,
            "" if input_tokens is None else str(input_tokens),
            "" if output_tokens is None else str(output_tokens),
            "" if total_tokens is None else str(total_tokens),
            cost_str,
            str(attempt_count),
            "true" if usage_is_partial else "false",
            "" if duration_ms is None else str(duration_ms),
            error_category or "",
            str(expires_at_epoch),
        ]
    )


def build_worker_claim_canonical_message(
    *,
    key_id: str,
    worker_user_id: UUID,
    worker_id: str,
    lease_seconds: int,
    per_tenant_limit: int,
    expires_at_epoch: int,
) -> str:
    return "\n".join(
        [
            "wirequote:worker-claim:v1",
            key_id.strip(),
            str(worker_user_id).lower(),
            worker_id.strip(),
            str(lease_seconds),
            str(per_tenant_limit),
            str(expires_at_epoch),
        ]
    )


def build_worker_heartbeat_canonical_message(
    *,
    key_id: str,
    worker_user_id: UUID,
    job_id: UUID,
    worker_id: str,
    lease_seconds: int,
    progress_pct: int,
    expires_at_epoch: int,
) -> str:
    return "\n".join(
        [
            "wirequote:worker-heartbeat:v1",
            key_id.strip(),
            str(worker_user_id).lower(),
            str(job_id).lower(),
            worker_id.strip(),
            str(lease_seconds),
            str(progress_pct),
            str(expires_at_epoch),
        ]
    )


def build_worker_extract_canonical_message(
    *,
    key_id: str,
    worker_user_id: UUID,
    job_id: UUID,
    worker_id: str,
    expires_at_epoch: int,
) -> str:
    return "\n".join(
        [
            "wirequote:worker-extract:v1",
            key_id.strip(),
            str(worker_user_id).lower(),
            str(job_id).lower(),
            worker_id.strip(),
            str(expires_at_epoch),
        ]
    )


def build_worker_index_canonical_message(
    *,
    key_id: str,
    worker_user_id: UUID,
    job_id: UUID,
    worker_id: str,
    expires_at_epoch: int,
) -> str:
    return "\n".join(
        [
            "wirequote:worker-index:v1",
            key_id.strip(),
            str(worker_user_id).lower(),
            str(job_id).lower(),
            worker_id.strip(),
            str(expires_at_epoch),
        ]
    )


def build_worker_fail_canonical_message(
    *,
    key_id: str,
    worker_user_id: UUID,
    job_id: UUID,
    worker_id: str,
    error_code: str,
    retryable: bool,
    expires_at_epoch: int,
) -> str:
    return "\n".join(
        [
            "wirequote:worker-fail:v1",
            key_id.strip(),
            str(worker_user_id).lower(),
            str(job_id).lower(),
            worker_id.strip(),
            error_code,
            "true" if retryable else "false",
            str(expires_at_epoch),
        ]
    )


def build_worker_ai_begin_canonical_message(
    *,
    key_id: str,
    worker_user_id: UUID,
    job_id: UUID,
    company_id: UUID,
    request_id: UUID,
    expires_at_epoch: int,
) -> str:
    return "\n".join(
        [
            "wirequote:worker-ai-begin:v1",
            key_id.strip(),
            str(worker_user_id).lower(),
            str(job_id).lower(),
            str(company_id).lower(),
            str(request_id).lower(),
            str(expires_at_epoch),
        ]
    )


def build_worker_ai_complete_canonical_message(
    *,
    key_id: str,
    worker_user_id: UUID,
    job_id: UUID,
    company_id: UUID,
    request_id: UUID,
    expires_at_epoch: int,
) -> str:
    return "\n".join(
        [
            "wirequote:worker-ai-complete:v1",
            key_id.strip(),
            str(worker_user_id).lower(),
            str(job_id).lower(),
            str(company_id).lower(),
            str(request_id).lower(),
            str(expires_at_epoch),
        ]
    )
