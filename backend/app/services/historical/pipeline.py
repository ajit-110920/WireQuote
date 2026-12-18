"""Durable PostgreSQL-backed background worker pipeline with delegated AI quota enforcement."""

import asyncio
from datetime import date
from decimal import Decimal
import hashlib
import logging
import time
from typing import Any
from uuid import UUID, uuid4

import anyio
import httpx2

from app.core.config import Settings
from app.services.ai.base import AIProvider
from app.services.ai.models import AIError
from app.services.historical.chunking import (
    build_historical_chunks,
    embed_historical_chunks,
)
from app.services.historical.extractor import (
    DocumentExtractionError,
    extract_document_content,
    extract_electrical_spec_tokens,
)
from app.services.historical.file_security import (
    HistoricalFileValidationError,
    validate_historical_upload,
)
from app.services.historical.structured_parser import (
    HistoricalExtractedItemPayload,
    HistoricalExtractionPayload,
    parse_historical_quotation,
)
from app.services.quotation_attestation import (
    build_ai_usage_begin_canonical_message,
    build_ai_usage_complete_canonical_message,
    build_worker_ai_begin_canonical_message,
    build_worker_ai_complete_canonical_message,
    build_worker_claim_canonical_message,
    build_worker_extract_canonical_message,
    build_worker_fail_canonical_message,
    build_worker_heartbeat_canonical_message,
    build_worker_index_canonical_message,
    sign_hmac_sha256_hex,
    validate_ai_signing_secret,
    validate_worker_signing_secret,
)
from app.services.supabase_rest import SupabaseRestClient

logger = logging.getLogger(__name__)


class WorkerLeaseLostError(RuntimeError):
    """Raised when the worker loses its active lease due to expiry or cancellation."""


class WorkerAuthSession:
    """Short-lived Supabase Auth password session for dedicated zero-membership worker user."""

    def __init__(self, settings: Settings) -> None:
        self._settings = settings
        self._access_token: str | None = None
        self._user_id: UUID | None = None
        self._expires_at: float = 0.0

    async def ensure_token(self) -> tuple[str, UUID]:
        now = time.monotonic()
        if self._access_token and self._user_id and self._expires_at > now + 120:
            return self._access_token, self._user_id

        base_url = self._settings.normalized_supabase_url
        pub_key = (self._settings.supabase_publishable_key or "").strip()
        email = (self._settings.worker_supabase_email or "").strip()
        password = (self._settings.worker_supabase_password or "").strip()
        if not (base_url and pub_key and email and password):
            raise RuntimeError("Worker Supabase credentials are not configured.")

        async with httpx2.AsyncClient(timeout=20.0) as client:
            resp = await client.post(
                f"{base_url}/auth/v1/token",
                params={"grant_type": "password"},
                headers={"apikey": pub_key, "Content-Type": "application/json"},
                json={"email": email, "password": password},
            )
            if resp.status_code != 200:
                raise RuntimeError(f"Worker authentication failed with HTTP {resp.status_code}.")
            data = resp.json()
            self._access_token = str(data["access_token"])
            self._user_id = UUID(str(data["user"]["id"]))
            ttl = max(60, int(data.get("expires_in") or 3600))
            self._expires_at = time.monotonic() + ttl
            return self._access_token, self._user_id


class _DelegatedWorkerAIGate:
    """Executes AI provider requests under BOTH worker HMAC and AI usage HMAC quota controls."""

    def __init__(
        self,
        *,
        settings: Settings,
        supabase: SupabaseRestClient,
        provider: AIProvider,
        worker_token: str,
        worker_user_id: UUID,
        job_id: UUID,
        company_id: UUID,
        requested_by: UUID,
    ) -> None:
        self._settings = settings
        self._supabase = supabase
        self._provider = provider
        self._worker_token = worker_token
        self._worker_user_id = worker_user_id
        self._job_id = job_id
        self._company_id = company_id
        self._requested_by = requested_by

    async def _run_with_quota(
        self,
        *,
        operation_type: str,
        model: str,
        reserved_tokens: int,
        fn: Any,
    ) -> Any:
        worker_secret = validate_worker_signing_secret(self._settings.normalized_historical_worker_secret)
        ai_secret = validate_ai_signing_secret(self._settings.ai_usage_attestation_secret)
        worker_key_id = self._settings.historical_worker_key_id.strip() or "worker-v1"
        ai_key_id = self._settings.ai_usage_attestation_key_id.strip() or "ai-v1"

        request_id = uuid4()
        exp = int(time.time()) + max(60, int(self._settings.ai_usage_attestation_ttl_seconds))
        lease_s = min(600, max(60, int(self._settings.ai_total_timeout_seconds) + 30))

        w_begin_msg = build_worker_ai_begin_canonical_message(
            key_id=worker_key_id,
            worker_user_id=self._worker_user_id,
            job_id=self._job_id,
            company_id=self._company_id,
            request_id=request_id,
            expires_at_epoch=exp,
        )
        ai_begin_msg = build_ai_usage_begin_canonical_message(
            key_id=ai_key_id,
            company_id=self._company_id,
            user_id=self._requested_by,
            request_id=request_id,
            operation_type=operation_type,
            provider=self._provider.provider_name,
            model=model,
            reserved_tokens=reserved_tokens,
            lease_seconds=lease_s,
            expires_at_epoch=exp,
        )
        await self._supabase.worker_record_ai_usage_begin_rpc(
            job_id=self._job_id,
            request_id=request_id,
            operation_type=operation_type,
            provider=self._provider.provider_name,
            model=model,
            reserved_tokens=reserved_tokens,
            lease_seconds=lease_s,
            expires_at_epoch=exp,
            ai_key_id=ai_key_id,
            ai_hmac=sign_hmac_sha256_hex(ai_secret, ai_begin_msg),
            worker_key_id=worker_key_id,
            worker_hmac=sign_hmac_sha256_hex(worker_secret, w_begin_msg),
            worker_token=self._worker_token,
        )

        started = time.perf_counter()
        status_val = "failed"
        in_tok: int | None = None
        out_tok: int | None = None
        tot_tok: int | None = None
        cost: Decimal | None = None
        is_partial = False
        err_cat: str | None = None

        try:
            result = await fn()
            usage = result.usage
            in_tok = usage.input_tokens
            out_tok = usage.output_tokens
            tot_tok = usage.total_tokens
            cost = usage.estimated_cost_usd
            is_partial = (in_tok is None and tot_tok is None)
            if is_partial:
                cost = None
            status_val = "succeeded"
            return result
        except AIError as exc:
            err_cat = exc.category
            is_partial = True
            status_val = "timed_out" if exc.category == "timeout" else "failed"
            raise
        except Exception:
            err_cat = "unexpected_provider_error"
            is_partial = True
            status_val = "failed"
            raise
        finally:
            dur_ms = max(0, int(round((time.perf_counter() - started) * 1000)))
            comp_exp = int(time.time()) + max(60, int(self._settings.ai_usage_attestation_ttl_seconds))
            w_comp_msg = build_worker_ai_complete_canonical_message(
                key_id=worker_key_id,
                worker_user_id=self._worker_user_id,
                job_id=self._job_id,
                company_id=self._company_id,
                request_id=request_id,
                expires_at_epoch=comp_exp,
            )
            ai_comp_msg = build_ai_usage_complete_canonical_message(
                key_id=ai_key_id,
                company_id=self._company_id,
                user_id=self._requested_by,
                request_id=request_id,
                status_value=status_val,
                provider=self._provider.provider_name,
                model=model,
                input_tokens=in_tok,
                output_tokens=out_tok,
                total_tokens=tot_tok,
                estimated_cost_usd=cost,
                attempt_count=1,
                usage_is_partial=is_partial,
                duration_ms=dur_ms,
                error_category=err_cat,
                expires_at_epoch=comp_exp,
            )
            await asyncio.shield(
                self._supabase.worker_record_ai_usage_complete_rpc(
                    job_id=self._job_id,
                    request_id=request_id,
                    status_value=status_val,
                    provider=self._provider.provider_name,
                    model=model,
                    input_tokens=in_tok,
                    output_tokens=out_tok,
                    total_tokens=tot_tok,
                    estimated_cost_usd=cost,
                    attempt_count=1,
                    usage_is_partial=is_partial,
                    duration_ms=dur_ms,
                    error_category=err_cat,
                    expires_at_epoch=comp_exp,
                    ai_key_id=ai_key_id,
                    ai_hmac=sign_hmac_sha256_hex(ai_secret, ai_comp_msg),
                    worker_key_id=worker_key_id,
                    worker_hmac=sign_hmac_sha256_hex(worker_secret, w_comp_msg),
                    worker_token=self._worker_token,
                )
            )

    async def call_structured(self, req: Any, schema_model: Any) -> Any:
        reserved = max(512, len(req.prompt) // 3 + int(req.max_output_tokens or 2048))
        model = req.model or self._settings.ai_generation_model
        return await self._run_with_quota(
            operation_type="structured_generation",
            model=model,
            reserved_tokens=reserved,
            fn=lambda: self._provider.generate_structured(req, schema_model),
        )

    async def call_embeddings(self, req: Any) -> Any:
        reserved = max(32, sum(max(1, len(c) // 3) for c in req.contents))
        model = req.model or self._settings.ai_embedding_model
        return await self._run_with_quota(
            operation_type="embedding",
            model=model,
            reserved_tokens=reserved,
            fn=lambda: self._provider.generate_embeddings(req),
        )


async def claim_next_job(
    *,
    supabase: SupabaseRestClient,
    settings: Settings,
    worker_token: str,
    worker_user_id: UUID,
    worker_id: str,
) -> dict[str, Any] | None:
    secret = validate_worker_signing_secret(settings.normalized_historical_worker_secret)
    key_id = settings.historical_worker_key_id.strip() or "worker-v1"
    exp = int(time.time()) + int(settings.historical_worker_attestation_ttl_seconds)
    msg = build_worker_claim_canonical_message(
        key_id=key_id,
        worker_user_id=worker_user_id,
        worker_id=worker_id,
        lease_seconds=settings.historical_worker_lease_seconds,
        per_tenant_limit=settings.historical_worker_per_tenant_limit,
        expires_at_epoch=exp,
    )
    return await supabase.claim_historical_processing_job_rpc(
        worker_id=worker_id,
        lease_seconds=settings.historical_worker_lease_seconds,
        per_tenant_limit=settings.historical_worker_per_tenant_limit,
        expires_at_epoch=exp,
        key_id=key_id,
        attestation_hmac=sign_hmac_sha256_hex(secret, msg),
        worker_token=worker_token,
    )


def _opt_decimal(val: Any, places: str | None = None) -> Decimal | None:
    if val is None or val == "":
        return None
    dec = Decimal(str(val))
    if places is not None:
        return dec.quantize(Decimal(places))
    return dec


def _extraction_payload_from_db_records(
    extraction_row: dict[str, Any],
    item_rows: list[dict[str, Any]],
) -> tuple[HistoricalExtractionPayload, list[UUID | None]]:
    """Reconstruct validated HistoricalExtractionPayload & item IDs from persisted DB rows."""
    raw_date = extraction_row.get("quotation_date_normalized")
    parsed_date = date.fromisoformat(str(raw_date)[:10]) if raw_date else None

    items: list[HistoricalExtractedItemPayload] = []
    item_ids: list[UUID | None] = []
    for row in item_rows:
        item_ids.append(UUID(str(row["id"])) if row.get("id") else None)
        desc = str(row.get("description") or "")
        brand = row.get("brand")
        model = row.get("model_number")
        specs = row.get("technical_specs")
        tokens = list(row.get("normalized_spec_tokens") or [])
        if not tokens:
            combined = " ".join(str(x) for x in (desc, brand, model, specs) if x)
            tokens = extract_electrical_spec_tokens(combined)
        items.append(
            HistoricalExtractedItemPayload(
                item_category=str(row.get("item_category") or "material"),
                description=desc,
                brand=brand,
                model_number=model,
                technical_specs=specs,
                normalized_spec_tokens=tokens,
                electrical_ratings=dict(row.get("electrical_ratings") or {}),
                quantity_raw=row.get("quantity_raw"),
                quantity_normalized=_opt_decimal(row.get("quantity_normalized")),
                unit_raw=row.get("unit_raw"),
                unit_normalized=row.get("unit_normalized"),
                unit_rate_raw=row.get("unit_rate_raw"),
                unit_rate_normalized=_opt_decimal(row.get("unit_rate_normalized"), "0.01"),
                line_amount_raw=row.get("line_amount_raw"),
                line_amount_normalized=_opt_decimal(row.get("line_amount_normalized"), "0.01"),
                currency_code=str(row.get("currency_code") or "INR"),
                tax_rate_raw=row.get("tax_rate_raw"),
                page_number=row.get("page_number"),
                table_index=row.get("table_index"),
                row_index=row.get("row_index"),
                source_locator=row.get("source_locator"),
                confidence=_opt_decimal(row.get("confidence")),
                provenance=str(row.get("provenance") or "human_corrected"),
                original_ai_snapshot=row.get("original_ai_snapshot"),
                needs_review=bool(row.get("needs_review", False)),
                missing_value_flags=list(row.get("missing_value_flags") or []),
            )
        )

    payload = HistoricalExtractionPayload(
        extraction_method=str(extraction_row.get("extraction_method") or "human_edited"),
        quotation_reference_raw=extraction_row.get("quotation_reference_raw"),
        quotation_date_raw=extraction_row.get("quotation_date_raw"),
        quotation_date_normalized=parsed_date,
        currency_raw=extraction_row.get("currency_raw"),
        currency_normalized=extraction_row.get("currency_normalized"),
        project_description=extraction_row.get("project_description"),
        customer_summary_redacted=extraction_row.get("customer_summary_redacted"),
        quoted_total_raw=extraction_row.get("quoted_total_raw"),
        quoted_total_normalized=_opt_decimal(extraction_row.get("quoted_total_normalized"), "0.01"),
        tax_info_raw=extraction_row.get("tax_info_raw"),
        tax_rate_normalized=_opt_decimal(extraction_row.get("tax_rate_normalized"), "0.01"),
        discounts_raw=extraction_row.get("discounts_raw"),
        requested_advance_raw=extraction_row.get("requested_advance_raw"),
        requested_advance_normalized=_opt_decimal(extraction_row.get("requested_advance_normalized"), "0.01"),
        payment_terms=extraction_row.get("payment_terms"),
        commercial_terms=list(extraction_row.get("commercial_terms") or []),
        source_locators=dict(extraction_row.get("source_locators") or {}),
        extraction_warnings=list(extraction_row.get("extraction_warnings") or []),
        financial_inconsistency_flagged=bool(extraction_row.get("financial_inconsistency_flagged", False)),
        financial_inconsistency_details=extraction_row.get("financial_inconsistency_details"),
        items=items,
    )
    return payload, item_ids


async def process_claimed_job(
    *,
    claimed: dict[str, Any],
    supabase: SupabaseRestClient,
    settings: Settings,
    provider: AIProvider | None,
    worker_token: str,
    worker_user_id: UUID,
    worker_id: str,
) -> None:
    """Process one claimed historical document job deterministically with heartbeat & failure recovery."""
    job = claimed["job"]
    doc = claimed["document"]
    job_id = UUID(str(job["id"]))
    company_id = UUID(str(job["company_id"]))
    requested_by = UUID(str(job["requested_by"]))
    stage = str(job.get("stage") or "full_pipeline")
    external_ai_authorized = bool(job.get("external_ai_authorized", False))

    secret = validate_worker_signing_secret(settings.normalized_historical_worker_secret)
    key_id = settings.historical_worker_key_id.strip() or "worker-v1"

    async def _heartbeat(pct: int, msg_text: str) -> None:
        exp = int(time.time()) + int(settings.historical_worker_attestation_ttl_seconds)
        hb_msg = build_worker_heartbeat_canonical_message(
            key_id=key_id,
            worker_user_id=worker_user_id,
            job_id=job_id,
            worker_id=worker_id,
            lease_seconds=settings.historical_worker_lease_seconds,
            progress_pct=pct,
            expires_at_epoch=exp,
        )
        try:
            await supabase.heartbeat_historical_processing_job_rpc(
                job_id=job_id,
                worker_id=worker_id,
                lease_seconds=settings.historical_worker_lease_seconds,
                progress_pct=pct,
                progress_message=msg_text,
                expires_at_epoch=exp,
                key_id=key_id,
                attestation_hmac=sign_hmac_sha256_hex(secret, hb_msg),
                worker_token=worker_token,
            )
        except Exception as exc:
            status_code = getattr(exc, "status_code", None)
            if status_code in (403, 409):
                raise WorkerLeaseLostError(
                    f"Worker heartbeat rejected (HTTP {status_code}): job cancelled or lease expired."
                ) from exc
            raise

    try:
        ai_gate: _DelegatedWorkerAIGate | None = None
        if external_ai_authorized and provider is not None and settings.is_ai_available:
            ai_gate = _DelegatedWorkerAIGate(
                settings=settings,
                supabase=supabase,
                provider=provider,
                worker_token=worker_token,
                worker_user_id=worker_user_id,
                job_id=job_id,
                company_id=company_id,
                requested_by=requested_by,
            )

        if stage == "indexing_only" and claimed.get("extraction"):
            parsed, item_ids = _extraction_payload_from_db_records(
                dict(claimed["extraction"]),
                list(claimed.get("items") or []),
            )
        else:
            raw_bytes = await supabase.download_storage_object(
                str(doc["storage_path"]),
                worker_token,
                bucket=settings.historical_storage_bucket,
                max_bytes=settings.historical_max_file_bytes,
            )
            if not raw_bytes:
                raise DocumentExtractionError(
                    "Historical source object could not be downloaded from private Storage.",
                    error_code="storage_object_missing",
                    retryable=False,
                )

            actual_sha = hashlib.sha256(raw_bytes).hexdigest()
            if actual_sha != str(doc["sha256_hash"]).lower():
                raise DocumentExtractionError(
                    "Downloaded artifact SHA-256 digest mismatch.",
                    error_code="sha256_integrity_mismatch",
                    retryable=False,
                )

            validate_historical_upload(
                filename=str(doc["safe_filename"]),
                declared_content_type=str(doc["mime_type"]),
                content=raw_bytes,
                settings=settings,
            )

            await _heartbeat(25, "Extracting document text and tables")
            extracted = await anyio.to_thread.run_sync(
                lambda: extract_document_content(
                    content=raw_bytes,
                    file_extension=str(doc["file_extension"]),
                    settings=settings,
                )
            )

            await _heartbeat(45, "Parsing structured quotation items")
            ai_warning: str | None = None
            try:
                parsed = await parse_historical_quotation(
                    doc=extracted,
                    external_ai_authorized=external_ai_authorized,
                    ai_structured_caller=ai_gate.call_structured if ai_gate is not None else None,
                )
            except Exception as exc:
                # Never lose deterministic extraction if AI quota/provider fails transiently
                ai_warning = f"AI structured extraction skipped/failed ({exc}); fell back to deterministic parsing."
                logger.warning("Job %s AI parsing fallback: %s", job_id, exc)
                parsed = await parse_historical_quotation(
                    doc=extracted,
                    external_ai_authorized=False,
                    ai_structured_caller=None,
                )
                parsed.extraction_warnings.append(ai_warning)

            exp_ext = int(time.time()) + int(settings.historical_worker_attestation_ttl_seconds)
            ext_msg = build_worker_extract_canonical_message(
                key_id=key_id,
                worker_user_id=worker_user_id,
                job_id=job_id,
                worker_id=worker_id,
                expires_at_epoch=exp_ext,
            )
            try:
                persisted = await supabase.persist_historical_extraction_result_rpc(
                    job_id=job_id,
                    worker_id=worker_id,
                    page_count=extracted.page_count,
                    ocr_used=extracted.ocr_used,
                    ocr_status=extracted.ocr_status,
                    extraction_confidence=float(parsed.extraction_confidence),
                    extraction=parsed.to_rpc_dict(),
                    items=[it.to_rpc_dict() for it in parsed.items],
                    expires_at_epoch=exp_ext,
                    key_id=key_id,
                    attestation_hmac=sign_hmac_sha256_hex(secret, ext_msg),
                    worker_token=worker_token,
                )
            except Exception as exc:
                status_code = getattr(exc, "status_code", None)
                if status_code in (403, 409):
                    raise WorkerLeaseLostError(
                        f"Extraction persistence rejected (HTTP {status_code}): job cancelled or lease lost."
                    ) from exc
                raise

            if stage == "extraction_only":
                return

            persisted_items = persisted.get("items") or []
            item_ids = [UUID(str(row["id"])) if row.get("id") else None for row in persisted_items]

        await _heartbeat(75, "Chunking document & generating retrieval vectors")
        chunks = build_historical_chunks(
            document_title=str(doc["title"]),
            extraction=parsed,
            persisted_item_ids=item_ids,
            embedding_model=settings.ai_embedding_model,
            embedding_dimensions=settings.historical_embedding_dimensions,
            embedding_config_version=settings.historical_embedding_config_version,
        )

        if ai_gate is not None:
            try:
                await embed_historical_chunks(
                    chunks=chunks,
                    embed_caller=ai_gate.call_embeddings,
                    output_dimensionality=settings.historical_embedding_dimensions,
                )
            except Exception as exc:
                logger.warning("Job %s embedding generation degraded to FTS/exact: %s", job_id, exc)
                # Continue persisting chunks without vector rows so FTS + exact search remain functional

        exp_idx = int(time.time()) + int(settings.historical_worker_attestation_ttl_seconds)
        idx_msg = build_worker_index_canonical_message(
            key_id=key_id,
            worker_user_id=worker_user_id,
            job_id=job_id,
            worker_id=worker_id,
            expires_at_epoch=exp_idx,
        )
        try:
            await supabase.persist_historical_chunks_and_embeddings_rpc(
                job_id=job_id,
                worker_id=worker_id,
                chunks=[c.to_rpc_dict() for c in chunks],
                expires_at_epoch=exp_idx,
                key_id=key_id,
                attestation_hmac=sign_hmac_sha256_hex(secret, idx_msg),
                worker_token=worker_token,
            )
        except Exception as exc:
            status_code = getattr(exc, "status_code", None)
            if status_code in (403, 409):
                raise WorkerLeaseLostError(
                    f"Chunk persistence rejected (HTTP {status_code}): job cancelled or lease lost."
                ) from exc
            raise
    except WorkerLeaseLostError as exc:
        # Abort cleanly without calling fail_historical_processing_job on a lost/cancelled lease
        logger.warning("Job %s aborted cleanly due to lease loss/cancellation: %s", job_id, exc)
        return
    except (DocumentExtractionError, HistoricalFileValidationError) as exc:
        await _report_job_failure(
            supabase=supabase,
            settings=settings,
            worker_token=worker_token,
            worker_user_id=worker_user_id,
            job_id=job_id,
            worker_id=worker_id,
            error_code=exc.error_code,
            error_message=str(exc),
            retryable=getattr(exc, "retryable", False),
        )
    except Exception as exc:
        retryable = isinstance(exc, AIError) and exc.retryable
        await _report_job_failure(
            supabase=supabase,
            settings=settings,
            worker_token=worker_token,
            worker_user_id=worker_user_id,
            job_id=job_id,
            worker_id=worker_id,
            error_code="worker_processing_failed",
            error_message=str(exc),
            retryable=retryable,
        )


async def _report_job_failure(
    *,
    supabase: SupabaseRestClient,
    settings: Settings,
    worker_token: str,
    worker_user_id: UUID,
    job_id: UUID,
    worker_id: str,
    error_code: str,
    error_message: str,
    retryable: bool,
) -> None:
    secret = validate_worker_signing_secret(settings.normalized_historical_worker_secret)
    key_id = settings.historical_worker_key_id.strip() or "worker-v1"
    exp = int(time.time()) + int(settings.historical_worker_attestation_ttl_seconds)
    msg = build_worker_fail_canonical_message(
        key_id=key_id,
        worker_user_id=worker_user_id,
        job_id=job_id,
        worker_id=worker_id,
        error_code=error_code,
        retryable=retryable,
        expires_at_epoch=exp,
    )
    try:
        await supabase.fail_historical_processing_job_rpc(
            job_id=job_id,
            worker_id=worker_id,
            error_code=error_code,
            error_message=error_message[:600],
            retryable=retryable,
            expires_at_epoch=exp,
            key_id=key_id,
            attestation_hmac=sign_hmac_sha256_hex(secret, msg),
            worker_token=worker_token,
        )
    except Exception as exc:
        if getattr(exc, "status_code", None) in (403, 409):
            logger.warning("Job %s failure report skipped after concurrent lease loss/cancel.", job_id)
            return
        raise
