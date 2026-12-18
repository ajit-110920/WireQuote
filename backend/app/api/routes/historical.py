"""Tenant-scoped API routes for Historical Document Intelligence (Milestone 4.2)."""

from datetime import date
import logging
from typing import Annotated
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, Response, UploadFile, status

from app.api.routes.ai import get_ai_provider
from app.core.config import Settings, get_settings
from app.core.tenant import TenantContext, get_tenant_context, require_company_admin, require_company_roles
from app.schemas.historical import (
    HistoricalBulkUploadItemResult,
    HistoricalBulkUploadResponse,
    HistoricalDocumentDetailResponse,
    HistoricalDocumentListResponse,
    HistoricalDocumentSummaryResponse,
    HistoricalProcessingJobResponse,
    HistoricalRetryRequest,
    HistoricalReviewDecisionRequest,
    HistoricalSaveReviewRequest,
    HistoricalSearchRequest,
    HistoricalSearchResponse,
)
from app.services.ai.base import AIProvider
from app.services.historical import (
    HistoricalFileValidationError,
    extract_electrical_spec_tokens,
    validate_historical_upload,
)
from app.services.historical.search import hybrid_search_historical
from app.services.supabase_rest import SupabaseRestClient, get_supabase_rest_client

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/historical-documents", tags=["historical-documents"])

_require_reviewer = require_company_roles("owner", "admin", "estimator")


async def _upload_single_historical_file(
    *,
    upload: UploadFile,
    title: str | None,
    document_date: date | None,
    source_reference: str | None,
    external_ai_authorized: bool,
    tenant: TenantContext,
    settings: Settings,
    supabase: SupabaseRestClient,
) -> HistoricalBulkUploadItemResult:
    raw_name = upload.filename or "historical-quotation.pdf"
    content = await upload.read()
    try:
        validated = validate_historical_upload(
            filename=raw_name,
            declared_content_type=upload.content_type,
            content=content,
            settings=settings,
        )
    except HistoricalFileValidationError as exc:
        return HistoricalBulkUploadItemResult(
            filename=raw_name,
            status="rejected",
            detail=str(exc),
            error_code=exc.error_code,
        )

    doc_id = uuid4()
    storage_path = f"{tenant.company_id}/historical/{doc_id}/original.{validated.file_extension}"
    resolved_title = (title or validated.safe_filename.rsplit(".", 1)[0] or "Historical Quotation").strip()[:240]

    await supabase.upload_storage_object(
        storage_path,
        content,
        validated.mime_type,
        tenant.user.access_token,
        bucket=settings.historical_storage_bucket,
    )

    try:
        created = await supabase.create_historical_document_with_job_rpc(
            company_id=tenant.company_id,
            document_id=doc_id,
            title=resolved_title,
            original_filename=validated.original_filename,
            safe_filename=validated.safe_filename,
            file_extension=validated.file_extension,
            mime_type=validated.mime_type,
            file_size_bytes=validated.file_size_bytes,
            sha256_hash=validated.sha256_hash,
            storage_path=storage_path,
            document_date=document_date.isoformat() if document_date else None,
            source_reference=source_reference,
            external_ai_authorized=external_ai_authorized,
            access_token=tenant.user.access_token,
        )
    except HTTPException as exc:
        # Never leave orphan uploaded storage artifacts on duplicate/quota failure
        try:
            await supabase.delete_storage_object(
                storage_path,
                tenant.user.access_token,
                bucket=settings.historical_storage_bucket,
            )
        except Exception as cleanup_exc:
            logger.warning("Failed orphan cleanup for %s: %s", storage_path, cleanup_exc)

        if exc.status_code == status.HTTP_409_CONFLICT:
            return HistoricalBulkUploadItemResult(
                filename=raw_name,
                status="duplicate",
                detail=str(exc.detail),
                error_code="duplicate_sha256",
            )
        if exc.status_code == status.HTTP_429_TOO_MANY_REQUESTS:
            raise
        return HistoricalBulkUploadItemResult(
            filename=raw_name,
            status="rejected",
            detail=str(exc.detail),
            error_code="registration_rejected",
        )

    return HistoricalBulkUploadItemResult(
        filename=raw_name,
        status="uploaded",
        document=HistoricalDocumentSummaryResponse.model_validate(created["document"]),
        job=HistoricalProcessingJobResponse.model_validate(created["job"]),
    )


@router.get("", response_model=HistoricalDocumentListResponse)
async def list_historical_documents(
    search: str | None = Query(default=None, max_length=120),
    processing_status: str | None = Query(default=None),
    review_status: str | None = Query(default=None),
    status_filter: str = Query(default="active", alias="status", pattern="^(active|archived|all)$"),
    page: int = Query(default=1, ge=1, le=500),
    page_size: int = Query(default=20, ge=1, le=100),
    tenant: TenantContext = Depends(get_tenant_context),
    supabase: SupabaseRestClient = Depends(get_supabase_rest_client),
) -> HistoricalDocumentListResponse:
    is_active: bool | None = True if status_filter == "active" else (False if status_filter == "archived" else None)
    rows, total = await supabase.list_historical_documents(
        company_id=tenant.company_id,
        access_token=tenant.user.access_token,
        search=search,
        processing_status=processing_status,
        review_status=review_status,
        is_active=is_active,
        page=page,
        page_size=page_size,
    )
    return HistoricalDocumentListResponse(
        items=[HistoricalDocumentSummaryResponse.model_validate(r) for r in rows],
        total=total,
        page=page,
        page_size=page_size,
    )


@router.post("", status_code=status.HTTP_201_CREATED, response_model=HistoricalBulkUploadItemResult)
async def upload_single_historical_document(
    file: Annotated[UploadFile, File(...)],
    title: Annotated[str | None, Form()] = None,
    document_date: Annotated[date | None, Form()] = None,
    source_reference: Annotated[str | None, Form()] = None,
    external_ai_authorized: Annotated[bool, Form()] = False,
    tenant: TenantContext = Depends(require_company_admin),
    settings: Settings = Depends(get_settings),
    supabase: SupabaseRestClient = Depends(get_supabase_rest_client),
) -> HistoricalBulkUploadItemResult:
    result = await _upload_single_historical_file(
        upload=file,
        title=title,
        document_date=document_date,
        source_reference=source_reference,
        external_ai_authorized=external_ai_authorized,
        tenant=tenant,
        settings=settings,
        supabase=supabase,
    )
    if result.status == "duplicate":
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=result.detail)
    if result.status == "rejected":
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=result.detail)
    return result


@router.post("/bulk", response_model=HistoricalBulkUploadResponse)
async def upload_bulk_historical_documents(
    files: Annotated[list[UploadFile], File(...)],
    external_ai_authorized: Annotated[bool, Form()] = False,
    tenant: TenantContext = Depends(require_company_admin),
    settings: Settings = Depends(get_settings),
    supabase: SupabaseRestClient = Depends(get_supabase_rest_client),
) -> HistoricalBulkUploadResponse:
    if not files:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Select at least one PDF or DOCX file.")
    if len(files) > settings.historical_max_batch_files:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Bulk upload supports at most {settings.historical_max_batch_files} files per request.",
        )

    results: list[HistoricalBulkUploadItemResult] = []
    for f in files:
        item_res = await _upload_single_historical_file(
            upload=f,
            title=None,
            document_date=None,
            source_reference=None,
            external_ai_authorized=external_ai_authorized,
            tenant=tenant,
            settings=settings,
            supabase=supabase,
        )
        results.append(item_res)

    return HistoricalBulkUploadResponse(
        uploaded_count=sum(1 for r in results if r.status == "uploaded"),
        duplicate_count=sum(1 for r in results if r.status == "duplicate"),
        rejected_count=sum(1 for r in results if r.status == "rejected"),
        results=results,
    )


@router.post("/search", response_model=HistoricalSearchResponse)
async def search_historical_knowledge_base(
    payload: HistoricalSearchRequest,
    tenant: TenantContext = Depends(get_tenant_context),
    settings: Settings = Depends(get_settings),
    supabase: SupabaseRestClient = Depends(get_supabase_rest_client),
    provider: AIProvider = Depends(get_ai_provider),
) -> HistoricalSearchResponse:
    result = await hybrid_search_historical(
        supabase=supabase,
        tenant=tenant,
        settings=settings,
        provider=provider,
        query_text=payload.query,
        use_semantic=payload.use_semantic,
        date_from=payload.date_from.isoformat() if payload.date_from else None,
        date_to=payload.date_to.isoformat() if payload.date_to else None,
        chunk_types=payload.chunk_types,
        review_statuses=list(payload.review_statuses) if payload.review_statuses else None,
        limit=payload.limit,
    )
    return HistoricalSearchResponse.model_validate(result)


@router.get("/{document_id}", response_model=HistoricalDocumentDetailResponse)
async def get_historical_document_detail(
    document_id: UUID,
    tenant: TenantContext = Depends(get_tenant_context),
    supabase: SupabaseRestClient = Depends(get_supabase_rest_client),
) -> HistoricalDocumentDetailResponse:
    detail = await supabase.get_historical_document_detail(
        company_id=tenant.company_id,
        document_id=document_id,
        access_token=tenant.user.access_token,
    )
    if not detail:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Historical document not found.")
    return HistoricalDocumentDetailResponse.model_validate(detail)


@router.get("/{document_id}/file")
async def download_historical_document_file(
    document_id: UUID,
    tenant: TenantContext = Depends(get_tenant_context),
    settings: Settings = Depends(get_settings),
    supabase: SupabaseRestClient = Depends(get_supabase_rest_client),
) -> Response:
    doc = await supabase.get_historical_document_row(
        company_id=tenant.company_id,
        document_id=document_id,
        access_token=tenant.user.access_token,
    )
    if not doc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Historical document not found.")

    blob = await supabase.download_storage_object(
        str(doc["storage_path"]),
        tenant.user.access_token,
        bucket=settings.historical_storage_bucket,
        max_bytes=settings.historical_max_file_bytes,
    )
    if not blob:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Historical source artifact could not be found in private storage.",
        )

    safe_filename = str(doc.get("safe_filename") or f"historical-{document_id}.{doc['file_extension']}")
    disposition = "inline" if doc.get("file_extension") == "pdf" else "attachment"
    return Response(
        content=blob,
        media_type=str(doc["mime_type"]),
        headers={
            "Content-Disposition": f'{disposition}; filename="{safe_filename}"',
            "X-Content-Type-Options": "nosniff",
            "Cache-Control": "no-store",
        },
    )


@router.post("/{document_id}/retry", response_model=HistoricalBulkUploadItemResult)
async def retry_historical_document_processing(
    document_id: UUID,
    payload: HistoricalRetryRequest | None = None,
    tenant: TenantContext = Depends(require_company_admin),
    supabase: SupabaseRestClient = Depends(get_supabase_rest_client),
) -> HistoricalBulkUploadItemResult:
    req = payload or HistoricalRetryRequest()
    res = await supabase.retry_historical_document_job_rpc(
        company_id=tenant.company_id,
        document_id=document_id,
        stage=req.stage,
        external_ai_authorized=req.external_ai_authorized,
        access_token=tenant.user.access_token,
    )
    doc = HistoricalDocumentSummaryResponse.model_validate(res["document"])
    job = HistoricalProcessingJobResponse.model_validate(res["job"])
    return HistoricalBulkUploadItemResult(
        filename=doc.safe_filename,
        status="uploaded",
        document=doc,
        job=job,
    )


@router.post("/{document_id}/cancel")
async def cancel_historical_document_processing(
    document_id: UUID,
    tenant: TenantContext = Depends(require_company_admin),
    supabase: SupabaseRestClient = Depends(get_supabase_rest_client),
) -> dict[str, object]:
    res = await supabase.cancel_historical_document_job_rpc(
        company_id=tenant.company_id,
        document_id=document_id,
        access_token=tenant.user.access_token,
    )
    return {
        "document": HistoricalDocumentSummaryResponse.model_validate(res["document"]),
        "job": HistoricalProcessingJobResponse.model_validate(res["job"]),
    }


@router.put("/{document_id}/review", response_model=HistoricalDocumentSummaryResponse)
async def save_historical_extraction_review(
    document_id: UUID,
    payload: HistoricalSaveReviewRequest,
    tenant: TenantContext = Depends(_require_reviewer),
    supabase: SupabaseRestClient = Depends(get_supabase_rest_client),
) -> HistoricalDocumentSummaryResponse:
    items_payload = []
    for it in payload.items:
        dumped = it.model_dump(mode="json")
        combined = " ".join(p for p in (it.description, it.brand, it.model_number, it.technical_specs) if p)
        dumped["normalized_spec_tokens"] = extract_electrical_spec_tokens(combined)
        items_payload.append(dumped)

    updated = await supabase.save_historical_extraction_review_rpc(
        company_id=tenant.company_id,
        document_id=document_id,
        expected_version=payload.expected_version,
        metadata=payload.metadata.model_dump(mode="json", exclude_none=True),
        items=items_payload,
        review_notes=payload.review_notes,
        access_token=tenant.user.access_token,
    )
    return HistoricalDocumentSummaryResponse.model_validate(updated)


@router.post("/{document_id}/decision", response_model=HistoricalDocumentSummaryResponse)
async def approve_or_reject_historical_document(
    document_id: UUID,
    payload: HistoricalReviewDecisionRequest,
    tenant: TenantContext = Depends(require_company_admin),
    supabase: SupabaseRestClient = Depends(get_supabase_rest_client),
) -> HistoricalDocumentSummaryResponse:
    updated = await supabase.approve_or_reject_historical_extraction_rpc(
        company_id=tenant.company_id,
        document_id=document_id,
        decision=payload.decision,
        expected_version=payload.expected_version,
        review_notes=payload.review_notes,
        access_token=tenant.user.access_token,
    )
    return HistoricalDocumentSummaryResponse.model_validate(updated)


@router.post("/{document_id}/archive", response_model=HistoricalDocumentSummaryResponse)
async def archive_historical_document(
    document_id: UUID,
    tenant: TenantContext = Depends(require_company_admin),
    supabase: SupabaseRestClient = Depends(get_supabase_rest_client),
) -> HistoricalDocumentSummaryResponse:
    updated = await supabase.set_historical_document_active_state_rpc(
        company_id=tenant.company_id,
        document_id=document_id,
        is_active=False,
        access_token=tenant.user.access_token,
    )
    return HistoricalDocumentSummaryResponse.model_validate(updated)


@router.post("/{document_id}/restore", response_model=HistoricalDocumentSummaryResponse)
async def restore_historical_document(
    document_id: UUID,
    tenant: TenantContext = Depends(require_company_admin),
    supabase: SupabaseRestClient = Depends(get_supabase_rest_client),
) -> HistoricalDocumentSummaryResponse:
    updated = await supabase.set_historical_document_active_state_rpc(
        company_id=tenant.company_id,
        document_id=document_id,
        is_active=True,
        access_token=tenant.user.access_token,
    )
    return HistoricalDocumentSummaryResponse.model_validate(updated)


@router.delete("/{document_id}")
async def delete_historical_document_permanently(
    document_id: UUID,
    confirm: bool = Query(default=False),
    tenant: TenantContext = Depends(require_company_admin),
    settings: Settings = Depends(get_settings),
    supabase: SupabaseRestClient = Depends(get_supabase_rest_client),
) -> dict[str, object]:
    if not confirm:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Permanent historical document deletion requires explicit confirm=true.",
        )
    deleted = await supabase.delete_historical_document_rpc(
        company_id=tenant.company_id,
        document_id=document_id,
        access_token=tenant.user.access_token,
    )
    storage_path = str(deleted.get("storage_path") or "")
    storage_cleaned = False
    if storage_path:
        try:
            await supabase.delete_storage_object(
                storage_path,
                tenant.user.access_token,
                bucket=settings.historical_storage_bucket,
            )
            storage_cleaned = True
        except Exception as exc:
            logger.warning("Storage cleanup warning after historical delete (%s): %s", storage_path, exc)
    return {"deleted_id": str(document_id), "storage_cleaned": storage_cleaned}
