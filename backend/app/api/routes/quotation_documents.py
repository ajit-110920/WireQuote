"""Multi-tenant quotation document template configuration, preview, PDF & DOCX routes."""

import asyncio
from typing import Any
from uuid import UUID

import anyio
from fastapi import APIRouter, Depends, HTTPException, Query, Response, status

from app.core.tenant import (
    TenantContext,
    get_tenant_context,
    require_company_admin,
    require_quotation_editor,
)
from app.schemas.quotation import QuotationSummaryResponse
from app.schemas.quotation_document import (
    AssignQuotationTemplateRequest,
    QuotationDocumentPreviewResponse,
    QuotationDocumentTemplateCreateRequest,
    QuotationDocumentTemplateResponse,
    QuotationDocumentTemplateUpdateRequest,
    QuotationTemplateListResponse,
)
from app.services.quotation_document_data import (
    build_document_preview_response,
    prepare_quotation_document,
    safe_document_filename,
)
from app.services.quotation_docx import render_quotation_docx
from app.services.quotation_pdf import render_quotation_pdf
from app.services.supabase_rest import SupabaseRestClient, get_supabase_rest_client

router = APIRouter(tags=["quotation-documents"])

# Bound simultaneous CPU-bound document renders so burst requests cannot starve workers
_RENDER_SEMAPHORE = asyncio.Semaphore(8)


def _validate_asset_prefixes(
    company_id: UUID,
    letterhead_path: str | None,
    signature_path: str | None,
) -> None:
    prefix = f"{company_id}/"
    if letterhead_path is not None and not letterhead_path.startswith(f"{prefix}letterhead/"):
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="Letterhead storage path must belong to the active company.",
        )
    if signature_path is not None and not signature_path.startswith(f"{prefix}signature/"):
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="Signature storage path must belong to the active company.",
        )


def _serialize_decimal_fields(payload: dict[str, Any]) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for key, val in payload.items():
        if hasattr(val, "quantize"):
            out[key] = float(val)
        else:
            out[key] = val
    return out


@router.get("/quotation-templates", response_model=QuotationTemplateListResponse)
async def list_quotation_templates(
    include_archived: bool = Query(default=False),
    tenant: TenantContext = Depends(get_tenant_context),
    supabase: SupabaseRestClient = Depends(get_supabase_rest_client),
) -> QuotationTemplateListResponse:
    """List company quotation document templates, seeding starter templates if empty."""
    rows = await supabase.list_quotation_document_templates(
        company_id=tenant.company_id,
        access_token=tenant.user.access_token,
        include_archived=include_archived,
    )
    items = [QuotationDocumentTemplateResponse.model_validate(row) for row in rows]
    return QuotationTemplateListResponse(items=items, total=len(items))


@router.post(
    "/quotation-templates",
    response_model=QuotationDocumentTemplateResponse,
    status_code=status.HTTP_201_CREATED,
)
async def create_quotation_template(
    payload: QuotationDocumentTemplateCreateRequest,
    tenant: TenantContext = Depends(require_company_admin),
    supabase: SupabaseRestClient = Depends(get_supabase_rest_client),
) -> QuotationDocumentTemplateResponse:
    """Create a custom company quotation document template (owner/admin only)."""
    _validate_asset_prefixes(tenant.company_id, payload.letterhead_path, payload.signature_path)
    body = _serialize_decimal_fields(payload.model_dump())
    body.update(
        {
            "company_id": str(tenant.company_id),
            "is_active": True,
            "created_by": str(tenant.user.user_id),
            "updated_by": str(tenant.user.user_id),
        }
    )
    created = await supabase.create_quotation_document_template(
        payload=body,
        access_token=tenant.user.access_token,
    )
    return QuotationDocumentTemplateResponse.model_validate(created)


@router.patch(
    "/quotation-templates/{template_id}",
    response_model=QuotationDocumentTemplateResponse,
)
async def update_quotation_template(
    template_id: UUID,
    payload: QuotationDocumentTemplateUpdateRequest,
    tenant: TenantContext = Depends(require_company_admin),
    supabase: SupabaseRestClient = Depends(get_supabase_rest_client),
) -> QuotationDocumentTemplateResponse:
    """Update a company quotation document template (owner/admin only)."""
    updates = payload.model_dump(exclude_unset=True)
    if not updates:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="Provide at least one template field to update.",
        )
    _validate_asset_prefixes(
        tenant.company_id,
        updates.get("letterhead_path"),
        updates.get("signature_path"),
    )

    existing = await supabase.get_quotation_document_template(
        company_id=tenant.company_id,
        template_id=template_id,
        access_token=tenant.user.access_token,
    )
    if not existing:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Document template not found in the active company.",
        )

    if updates.get("is_active") is False and existing.get("is_default"):
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="Select another default template before archiving the active default template.",
        )

    serialized = _serialize_decimal_fields(updates)
    serialized["updated_by"] = str(tenant.user.user_id)

    updated = await supabase.update_quotation_document_template(
        company_id=tenant.company_id,
        template_id=template_id,
        updates=serialized,
        access_token=tenant.user.access_token,
    )
    if not updated:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Document template not found in the active company.",
        )
    return QuotationDocumentTemplateResponse.model_validate(updated)


@router.post(
    "/quotation-templates/{template_id}/set-default",
    response_model=QuotationDocumentTemplateResponse,
)
async def set_default_quotation_template(
    template_id: UUID,
    tenant: TenantContext = Depends(require_company_admin),
    supabase: SupabaseRestClient = Depends(get_supabase_rest_client),
) -> QuotationDocumentTemplateResponse:
    """Set the company's active default quotation document template atomically (owner/admin only)."""
    updated = await supabase.set_default_quotation_document_template(
        company_id=tenant.company_id,
        template_id=template_id,
        access_token=tenant.user.access_token,
    )
    return QuotationDocumentTemplateResponse.model_validate(updated)


@router.post(
    "/quotations/{quotation_id}/template",
    response_model=QuotationSummaryResponse,
)
async def assign_quotation_template(
    quotation_id: UUID,
    payload: AssignQuotationTemplateRequest,
    tenant: TenantContext = Depends(require_quotation_editor),
    supabase: SupabaseRestClient = Depends(get_supabase_rest_client),
) -> QuotationSummaryResponse:
    """Persist selected document template & version against an active quotation."""
    updated = await supabase.set_quotation_document_template(
        company_id=tenant.company_id,
        quotation_id=quotation_id,
        template_id=payload.template_id,
        access_token=tenant.user.access_token,
        expected_version=payload.expected_version,
    )
    if not updated:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Quotation or document template not found in the active company.",
        )
    return QuotationSummaryResponse.model_validate(updated)


@router.get(
    "/quotations/{quotation_id}/documents/preview",
    response_model=QuotationDocumentPreviewResponse,
)
async def preview_quotation_document(
    quotation_id: UUID,
    template_id: UUID | None = Query(default=None),
    tenant: TenantContext = Depends(get_tenant_context),
    supabase: SupabaseRestClient = Depends(get_supabase_rest_client),
) -> QuotationDocumentPreviewResponse:
    """Return structured customer-facing quotation preview without internal notes or costs."""
    doc_data, assets = await prepare_quotation_document(
        supabase=supabase,
        company_id=tenant.company_id,
        quotation_id=quotation_id,
        access_token=tenant.user.access_token,
        requested_template_id=template_id,
    )
    return build_document_preview_response(doc_data, assets)


@router.get("/quotations/{quotation_id}/documents/pdf")
async def download_quotation_pdf(
    quotation_id: UUID,
    template_id: UUID | None = Query(default=None),
    tenant: TenantContext = Depends(get_tenant_context),
    supabase: SupabaseRestClient = Depends(get_supabase_rest_client),
) -> Response:
    """Render and stream an A4/Letter branded PDF quotation from persisted authoritative totals."""
    doc_data, assets = await prepare_quotation_document(
        supabase=supabase,
        company_id=tenant.company_id,
        quotation_id=quotation_id,
        access_token=tenant.user.access_token,
        requested_template_id=template_id,
    )
    try:
        async with _RENDER_SEMAPHORE:
            pdf_bytes = await anyio.to_thread.run_sync(render_quotation_pdf, doc_data, assets)
    except Exception as exc:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Unable to generate quotation PDF document.",
        ) from exc

    filename = safe_document_filename(doc_data.quotation_number, "pdf")
    return Response(
        content=pdf_bytes,
        media_type="application/pdf",
        headers={
            "Content-Disposition": f'attachment; filename="{filename}"',
            "Cache-Control": "no-store",
        },
    )


@router.get("/quotations/{quotation_id}/documents/docx")
async def download_quotation_docx(
    quotation_id: UUID,
    template_id: UUID | None = Query(default=None),
    tenant: TenantContext = Depends(get_tenant_context),
    supabase: SupabaseRestClient = Depends(get_supabase_rest_client),
) -> Response:
    """Render and stream an editable Microsoft Word (.docx) quotation from persisted totals."""
    doc_data, assets = await prepare_quotation_document(
        supabase=supabase,
        company_id=tenant.company_id,
        quotation_id=quotation_id,
        access_token=tenant.user.access_token,
        requested_template_id=template_id,
    )
    try:
        async with _RENDER_SEMAPHORE:
            docx_bytes = await anyio.to_thread.run_sync(render_quotation_docx, doc_data, assets)
    except Exception as exc:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Unable to generate quotation Word document.",
        ) from exc

    filename = safe_document_filename(doc_data.quotation_number, "docx")
    return Response(
        content=docx_bytes,
        media_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        headers={
            "Content-Disposition": f'attachment; filename="{filename}"',
            "Cache-Control": "no-store",
        },
    )
