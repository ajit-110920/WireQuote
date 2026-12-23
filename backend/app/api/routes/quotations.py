"""Multi-tenant Quotation creation, calculation preview, numbering & draft API routes."""

from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
import math
from typing import Any, Literal
from uuid import UUID, uuid4, uuid5
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

import anyio
from fastapi import APIRouter, Depends, HTTPException, Query, status

from app.api.routes.ai import get_ai_provider
from app.api.routes.quotation_documents import MAX_FINALIZED_ARTIFACT_BYTES, _RENDER_SEMAPHORE
from app.core.config import Settings, get_settings
from app.core.tenant import (
    TenantContext,
    get_tenant_context,
    require_company_admin,
    require_quotation_editor,
)
from app.schemas.nl_quotation import (
    NLQuotationGenerateRequest,
    NLQuotationProposalResponse,
)
from app.services.ai.base import AIProvider
from app.services.nl_quotation import generate_nl_quotation_proposal
from app.services.quotation_attestation import (
    build_attempt_canonical_message,
    build_finalization_canonical_message,
    canonical_json_sha256,
    sign_hmac_sha256_hex,
    validate_signing_secret,
)
from app.schemas.quotation import (
    CatalogueStatusFilter,
    QuotationActivityEventResponse,
    QuotationActivityListResponse,
    QuotationCalculatedLineResponse,
    QuotationDashboardMetricsResponse,
    QuotationDetailItem,
    QuotationDetailResponse,
    QuotationDraftSaveRequest,
    QuotationDuplicateRequest,
    QuotationFinalizeRequest,
    QuotationItemInput,
    QuotationListResponse,
    QuotationNumberConfigResponse,
    QuotationNumberConfigUpdateRequest,
    QuotationPaymentEntryResponse,
    QuotationPaymentMutationResponse,
    QuotationPaymentsListResponse,
    QuotationPaymentViewerEntryResponse,
    QuotationPreviewRequest,
    QuotationPreviewResponse,
    QuotationRevisionCreateRequest,
    QuotationRevisionsListResponse,
    QuotationRevisionSummaryResponse,
    QuotationSectionInput,
    QuotationSortField,
    QuotationStatus,
    QuotationSummaryResponse,
    QuotationTransitionRequest,
    QuotationViewerDetailResponse,
    RecordPaymentRequest,
    ReversePaymentRequest,
    SortDirection,
)
from app.schemas.quotation_document import QuotationSnapshotSummaryResponse
from app.services.quotation_calculator import (
    CalculationLineInput,
    calculate_quotation_totals,
    compute_financial_year,
    format_quotation_number_preview,
)
from app.services.quotation_document_data import (
    DOCUMENT_GENERATOR_VERSION,
    prepare_quotation_document,
    sha256_hex,
)
from app.services.quotation_docx import render_quotation_docx
from app.services.quotation_pdf import render_quotation_pdf
from app.services.supabase_rest import SupabaseRestClient, get_supabase_rest_client

router = APIRouter(prefix="/quotations", tags=["quotations"])

EDITOR_ROLES = {"owner", "admin", "estimator"}


def _can_access_internal_notes(role: str) -> bool:
    return role in EDITOR_ROLES


def _build_calculation_lines(items: list[Any]) -> list[CalculationLineInput]:
    return [
        CalculationLineInput(
            index=idx,
            name=item.name,
            quantity=item.quantity,
            unit_price=item.unit_price,
            discount_type=item.discount_type,
            discount_value=item.discount_value,
            tax_treatment=item.tax_treatment,
            gst_rate=item.gst_rate,
        )
        for idx, item in enumerate(items)
    ]


def _run_authoritative_calculation(
    *,
    items: list[Any],
    gst_pricing_mode: Any,
    tax_mode: Any,
    company_state: str | None,
    place_of_supply_state: str | None,
    discount_type: Any,
    discount_value: Any,
    requested_advance_type: Any = "none",
    requested_advance_value: Any = 0,
):
    try:
        return calculate_quotation_totals(
            _build_calculation_lines(items),
            gst_pricing_mode=gst_pricing_mode,
            tax_mode=tax_mode,
            company_state=company_state,
            place_of_supply_state=place_of_supply_state,
            quote_discount_type=discount_type,
            quote_discount_value=discount_value,
            requested_advance_type=requested_advance_type,
            requested_advance_value=requested_advance_value,
        )
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=str(exc),
        ) from exc


async def _prepare_save_payload(
    *,
    payload: QuotationDraftSaveRequest,
    tenant: TenantContext,
    supabase: SupabaseRestClient,
    existing_quotation: dict[str, Any] | None = None,
) -> tuple[dict[str, Any], list[dict[str, Any]], list[dict[str, Any]]]:
    company = await supabase.get_company(
        company_id=tenant.company_id,
        access_token=tenant.user.access_token,
    )
    if not company:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Active company not found.",
        )

    customer = await supabase.get_customer(
        company_id=tenant.company_id,
        customer_id=payload.customer_id,
        access_token=tenant.user.access_token,
    )
    if not customer:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="Selected customer does not belong to the active company.",
        )

    preserve_existing_snapshot = (
        existing_quotation is not None
        and str(existing_quotation.get("customer_id")) == str(payload.customer_id)
        and not payload.refresh_customer_snapshot
    )
    snapshot_source_state = (
        existing_quotation.get("customer_state_snapshot")
        if preserve_existing_snapshot and existing_quotation is not None
        else customer.get("state")
    )

    calc = _run_authoritative_calculation(
        items=payload.items,
        gst_pricing_mode=payload.gst_pricing_mode,
        tax_mode=payload.tax_mode,
        company_state=payload.company_state,
        place_of_supply_state=payload.place_of_supply_state or snapshot_source_state,
        discount_type=payload.discount_type,
        discount_value=payload.discount_value,
        requested_advance_type=payload.requested_advance_type,
        requested_advance_value=payload.requested_advance_value,
    )

    # Map section ids / client_keys deterministically so items stay linked atomically
    section_rows: list[dict[str, Any]] = []
    valid_section_ids: set[UUID] = set()
    client_key_map: dict[str, UUID] = {}

    for order_idx, section in enumerate(payload.sections):
        sec_id = section.id or (
            uuid5(payload.client_request_id, f"section:{idx}")
            if payload.client_request_id is not None
            else uuid4()
        )
        valid_section_ids.add(sec_id)
        if section.client_key:
            client_key_map[section.client_key] = sec_id
        section_rows.append(
            {
                "id": str(sec_id),
                "title": section.title,
                "description": section.description,
                "sort_order": order_idx,
            }
        )

    item_rows: list[dict[str, Any]] = []
    for order_idx, (item_in, item_calc) in enumerate(zip(payload.items, calc.items, strict=True)):
        resolved_sec_id: UUID | None = None
        if item_in.section_id is not None:
            if item_in.section_id not in valid_section_ids:
                raise HTTPException(
                    status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                    detail=f"Item '{item_in.name}' references an unknown section.",
                )
            resolved_sec_id = item_in.section_id
        elif item_in.section_key is not None:
            resolved_sec_id = client_key_map.get(item_in.section_key)
            if resolved_sec_id is None:
                raise HTTPException(
                    status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                    detail=f"Item '{item_in.name}' references an unknown section key.",
                )

        # Verify catalogue foreign keys strictly stay within active company without ever loading secret costs
        if item_in.item_type == "material" and item_in.material_id is not None:
            mat = await supabase.get_material(
                company_id=tenant.company_id,
                material_id=item_in.material_id,
                access_token=tenant.user.access_token,
                include_purchase_price=False,
            )
            if not mat:
                raise HTTPException(
                    status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                    detail=f"Referenced material for '{item_in.name}' does not belong to the active company.",
                )
        elif item_in.item_type == "service" and item_in.service_id is not None:
            srv = await supabase.get_service(
                company_id=tenant.company_id,
                service_id=item_in.service_id,
                access_token=tenant.user.access_token,
                include_cost_price=False,
            )
            if not srv:
                raise HTTPException(
                    status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                    detail=f"Referenced service for '{item_in.name}' does not belong to the active company.",
                )

        item_rows.append(
            {
                "id": str(
                    item_in.id
                    or (
                        uuid5(payload.client_request_id, f"item:{order_idx}")
                        if payload.client_request_id is not None
                        else uuid4()
                    )
                ),
                "section_id": str(resolved_sec_id) if resolved_sec_id else None,
                "item_type": item_in.item_type,
                "material_id": str(item_in.material_id) if item_in.material_id else None,
                "service_id": str(item_in.service_id) if item_in.service_id else None,
                "item_code": item_in.item_code,
                "name": item_in.name,
                "description": item_in.description,
                "hsn_sac_code": item_in.hsn_sac_code,
                "unit_name": item_in.unit_name,
                "unit_symbol": item_in.unit_symbol,
                "quantity": str(item_calc.quantity),
                "unit_price": str(item_calc.unit_price),
                "discount_type": item_calc.discount_type,
                "discount_value": str(item_calc.discount_value),
                "tax_treatment": item_calc.tax_treatment,
                "gst_rate": str(item_calc.gst_rate),
                "line_gross": str(item_calc.line_gross),
                "line_item_discount": str(item_calc.line_item_discount),
                "line_net_amount": str(item_calc.line_net_amount),
                "line_quote_discount": str(item_calc.line_quote_discount),
                "line_taxable_amount": str(item_calc.line_taxable_amount),
                "line_tax_amount": str(item_calc.line_tax_amount),
                "line_total": str(item_calc.line_total),
                "sort_order": order_idx,
            }
        )

    effective_place_of_supply = payload.place_of_supply_state or snapshot_source_state

    snapshot_source = existing_quotation if preserve_existing_snapshot and existing_quotation is not None else customer

    def _snap(snap_key: str, cust_key: str, default: Any = None) -> Any:
        if preserve_existing_snapshot and existing_quotation is not None:
            return existing_quotation.get(snap_key, default)
        return snapshot_source.get(cust_key, default)

    header_payload = {
        "customer_id": str(payload.customer_id),
        "refresh_customer_snapshot": payload.refresh_customer_snapshot,
        "title": payload.title,
        "project_name": payload.project_name,
        "reference_number": payload.reference_number,
        "quotation_date": payload.quotation_date.isoformat(),
        "validity_date": payload.validity_date.isoformat() if payload.validity_date else None,
        "currency_code": str(company.get("currency_code") or "INR").upper(),
        "customer_type_snapshot": str(_snap("customer_type_snapshot", "customer_type", "individual") or "individual"),
        "customer_name_snapshot": str(_snap("customer_name_snapshot", "name", "") or ""),
        "customer_business_name_snapshot": _snap("customer_business_name_snapshot", "business_name"),
        "customer_contact_person_snapshot": _snap("customer_contact_person_snapshot", "contact_person"),
        "customer_email_snapshot": _snap("customer_email_snapshot", "email"),
        "customer_phone_snapshot": _snap("customer_phone_snapshot", "phone"),
        "customer_billing_address_snapshot": _snap("customer_billing_address_snapshot", "billing_address"),
        "customer_site_address_snapshot": _snap("customer_site_address_snapshot", "site_address"),
        "customer_city_snapshot": _snap("customer_city_snapshot", "city"),
        "customer_state_snapshot": _snap("customer_state_snapshot", "state"),
        "customer_postal_code_snapshot": _snap("customer_postal_code_snapshot", "postal_code"),
        "customer_country_snapshot": _snap("customer_country_snapshot", "country"),
        "customer_tax_id_snapshot": _snap("customer_tax_id_snapshot", "tax_id"),
        "company_state": payload.company_state,
        "place_of_supply_state": effective_place_of_supply,
        "gst_pricing_mode": calc.gst_pricing_mode,
        "tax_mode": calc.tax_mode,
        "resolved_tax_supply": calc.resolved_tax_supply,
        "discount_type": calc.discount_type,
        "discount_value": str(calc.discount_value),
        "gross_subtotal": str(calc.gross_subtotal),
        "item_discount_total": str(calc.item_discount_total),
        "net_before_quote_discount": str(calc.net_before_quote_discount),
        "quote_discount_amount": str(calc.quote_discount_amount),
        "taxable_amount": str(calc.taxable_amount),
        "tax_amount": str(calc.tax_amount),
        "cgst_amount": str(calc.cgst_amount),
        "sgst_amount": str(calc.sgst_amount),
        "igst_amount": str(calc.igst_amount),
        "grand_total": str(calc.grand_total),
        "requested_advance_type": calc.requested_advance_type,
        "requested_advance_value": str(calc.requested_advance_value),
        "requested_advance_amount": str(calc.requested_advance_amount),
        "payment_terms": payload.payment_terms,
        "terms_and_conditions": (
            payload.terms_and_conditions
            if payload.terms_and_conditions is not None
            else company.get("terms_and_conditions")
        ),
        "customer_notes": payload.customer_notes,
        "source_type": "manual",
    }

    return header_payload, section_rows, item_rows


async def _build_numbering_response(
    tenant: TenantContext,
    supabase: SupabaseRestClient,
) -> QuotationNumberConfigResponse:
    cfg = await supabase.get_quotation_number_config(
        company_id=tenant.company_id,
        access_token=tenant.user.access_token,
    )
    if cfg is None:
        company = await supabase.get_company(
            company_id=tenant.company_id,
            access_token=tenant.user.access_token,
        )
        prefix = str((company or {}).get("quote_prefix") or "WQ-")
        separator = "-"
        use_fy = True
        fy_format: Any = "YY-YY"
        padding = 4
        starting_number = 1
    else:
        prefix = str(cfg.get("prefix") or "WQ-")
        separator = str(cfg.get("separator") if cfg.get("separator") is not None else "-")
        use_fy = bool(cfg.get("use_financial_year", True))
        fy_format = cfg.get("financial_year_format") or "YY-YY"
        padding = int(cfg.get("sequence_padding", 4))
        starting_number = int(cfg.get("starting_number", 1))

    fy_key = compute_financial_year(date.today(), fy_format) if use_fy else "ALL"
    last_num = await supabase.get_quotation_number_sequence(
        company_id=tenant.company_id,
        financial_year_key=fy_key,
        access_token=tenant.user.access_token,
    )
    next_seq = max(last_num + 1, starting_number)
    preview = format_quotation_number_preview(
        prefix=prefix,
        separator=separator,
        use_financial_year=use_fy,
        financial_year_format=fy_format,
        sequence_padding=padding,
        sequence_number=next_seq,
        quote_date=date.today(),
    )

    return QuotationNumberConfigResponse(
        company_id=tenant.company_id,
        prefix=prefix,
        separator=separator,
        use_financial_year=use_fy,
        financial_year_format=fy_format,
        sequence_padding=padding,
        starting_number=starting_number,
        next_sequence_number=next_seq,
        next_number_preview=preview,
    )


@router.get(
    "/numbering",
    response_model=QuotationNumberConfigResponse,
    summary="Get active company quotation numbering settings & next number preview",
)
async def get_quotation_numbering(
    tenant: TenantContext = Depends(get_tenant_context),
    supabase: SupabaseRestClient = Depends(get_supabase_rest_client),
) -> QuotationNumberConfigResponse:
    return await _build_numbering_response(tenant, supabase)


@router.patch(
    "/numbering",
    response_model=QuotationNumberConfigResponse,
    summary="Update company quotation numbering configuration (owner/admin only)",
)
async def update_quotation_numbering(
    payload: QuotationNumberConfigUpdateRequest,
    tenant: TenantContext = Depends(require_company_admin),
    supabase: SupabaseRestClient = Depends(get_supabase_rest_client),
) -> QuotationNumberConfigResponse:
    await supabase.upsert_quotation_number_config(
        payload={
            "company_id": str(tenant.company_id),
            "prefix": payload.prefix,
            "separator": payload.separator,
            "use_financial_year": payload.use_financial_year,
            "financial_year_format": payload.financial_year_format,
            "sequence_padding": payload.sequence_padding,
            "starting_number": payload.starting_number,
            "updated_by": str(tenant.user.user_id),
        },
        access_token=tenant.user.access_token,
    )
    return await _build_numbering_response(tenant, supabase)


@router.post(
    "/calculate",
    response_model=QuotationPreviewResponse,
    summary="Compute authoritative quotation totals & line tax breakdown",
)
async def calculate_quotation_preview(
    payload: QuotationPreviewRequest,
    _tenant: TenantContext = Depends(get_tenant_context),
) -> QuotationPreviewResponse:
    calc = _run_authoritative_calculation(
        items=payload.items,
        gst_pricing_mode=payload.gst_pricing_mode,
        tax_mode=payload.tax_mode,
        company_state=payload.company_state,
        place_of_supply_state=payload.place_of_supply_state,
        discount_type=payload.discount_type,
        discount_value=payload.discount_value,
        requested_advance_type=payload.requested_advance_type,
        requested_advance_value=payload.requested_advance_value,
    )
    return QuotationPreviewResponse(
        gst_pricing_mode=calc.gst_pricing_mode,
        tax_mode=calc.tax_mode,
        resolved_tax_supply=calc.resolved_tax_supply,
        discount_type=calc.discount_type,
        discount_value=calc.discount_value,
        requested_advance_type=calc.requested_advance_type,
        requested_advance_value=calc.requested_advance_value,
        requested_advance_amount=calc.requested_advance_amount,
        gross_subtotal=calc.gross_subtotal,
        item_discount_total=calc.item_discount_total,
        net_before_quote_discount=calc.net_before_quote_discount,
        quote_discount_amount=calc.quote_discount_amount,
        taxable_amount=calc.taxable_amount,
        tax_amount=calc.tax_amount,
        cgst_amount=calc.cgst_amount,
        sgst_amount=calc.sgst_amount,
        igst_amount=calc.igst_amount,
        grand_total=calc.grand_total,
        items=[
            QuotationCalculatedLineResponse(
                line_gross=line.line_gross,
                line_item_discount=line.line_item_discount,
                line_net_amount=line.line_net_amount,
                line_quote_discount=line.line_quote_discount,
                line_taxable_amount=line.line_taxable_amount,
                line_tax_amount=line.line_tax_amount,
                line_total=line.line_total,
            )
            for line in calc.items
        ],
    )


@router.get(
    "/dashboard-metrics",
    response_model=QuotationDashboardMetricsResponse,
    summary="Retrieve real multi-currency quotation & payment dashboard metrics",
)
async def get_quotation_dashboard_metrics(
    tenant: TenantContext = Depends(get_tenant_context),
    supabase: SupabaseRestClient = Depends(get_supabase_rest_client),
) -> QuotationDashboardMetricsResponse:
    metrics = await supabase.get_quotation_dashboard_metrics_rpc(
        company_id=tenant.company_id,
        access_token=tenant.user.access_token,
    )
    return QuotationDashboardMetricsResponse.model_validate(metrics)


@router.get(
    "",
    response_model=QuotationListResponse,
    summary="List tenant quotations with search, filters & pagination",
)
async def list_quotations(
    page: int = Query(default=1, ge=1, le=10000),
    page_size: int = Query(default=20, ge=1, le=100),
    search: str | None = Query(default=None, max_length=120),
    status_filter: CatalogueStatusFilter = Query(default="active", alias="status"),
    quote_status: QuotationStatus | None = Query(default=None),
    customer_id: UUID | None = Query(default=None),
    date_from: date | None = Query(default=None),
    date_to: date | None = Query(default=None),
    revision_scope: Literal["all", "latest_only"] = Query(default="all"),
    sort_by: QuotationSortField = Query(default="quotation_date"),
    sort_dir: SortDirection = Query(default="desc"),
    tenant: TenantContext = Depends(get_tenant_context),
    supabase: SupabaseRestClient = Depends(get_supabase_rest_client),
) -> QuotationListResponse:
    if date_from is not None and date_to is not None and date_from > date_to:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="date_from cannot be after date_to.",
        )
    rows, total = await supabase.list_quotations(
        company_id=tenant.company_id,
        access_token=tenant.user.access_token,
        page=page,
        page_size=page_size,
        search=search,
        status_filter=status_filter,
        quote_status=quote_status,
        customer_id=customer_id,
        date_from=date_from.isoformat() if date_from else None,
        date_to=date_to.isoformat() if date_to else None,
        revision_scope=revision_scope,
        sort_by=sort_by,
        sort_dir=sort_dir,
    )
    total_pages = max(1, math.ceil(total / page_size)) if total > 0 else 1
    return QuotationListResponse(
        items=[QuotationSummaryResponse.model_validate(row) for row in rows],
        total=total,
        page=page,
        page_size=page_size,
        total_pages=total_pages,
    )


@router.post(
    "",
    response_model=QuotationDetailResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Atomically create a draft quotation and allocate a quote number",
)
async def create_quotation_draft(
    payload: QuotationDraftSaveRequest,
    tenant: TenantContext = Depends(require_quotation_editor),
    supabase: SupabaseRestClient = Depends(get_supabase_rest_client),
) -> QuotationDetailResponse:
    header_payload, section_rows, item_rows = await _prepare_save_payload(
        payload=payload,
        tenant=tenant,
        supabase=supabase,
    )
    if payload.client_request_id is not None:
        payload_hash = canonical_json_sha256(
            {
                "header": header_payload,
                "sections": section_rows,
                "items": item_rows,
                "internal_notes": (payload.internal_notes or "").strip(),
            }
        )
        saved = await supabase.save_quotation_draft_rpc(
            company_id=tenant.company_id,
            quotation_id=None,
            expected_version=None,
            header=header_payload,
            sections=section_rows,
            items=item_rows,
            internal_notes=payload.internal_notes,
            access_token=tenant.user.access_token,
            client_request_id=payload.client_request_id,
            payload_sha256=payload_hash,
        )
    else:
        saved = await supabase.save_quotation_draft_rpc(
            company_id=tenant.company_id,
            quotation_id=None,
            expected_version=None,
            header=header_payload,
            sections=section_rows,
            items=item_rows,
            internal_notes=payload.internal_notes,
            access_token=tenant.user.access_token,
        )
    detail = await supabase.get_quotation_detail(
        company_id=tenant.company_id,
        quotation_id=UUID(str(saved["id"])),
        access_token=tenant.user.access_token,
        include_internal_notes=_can_access_internal_notes(tenant.role),
    )
    if not detail:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="Saved quotation could not be reloaded.",
        )
    return QuotationDetailResponse.model_validate(detail)


@router.post(
    "/nl-generate",
    response_model=NLQuotationProposalResponse,
    summary="Generate an editable, non-persisted quotation proposal from natural language requirements",
)
async def generate_quotation_from_natural_language(
    payload: NLQuotationGenerateRequest,
    tenant: TenantContext = Depends(require_quotation_editor),
    settings: Settings = Depends(get_settings),
    provider: AIProvider | None = Depends(get_ai_provider),
    supabase: SupabaseRestClient = Depends(get_supabase_rest_client),
) -> NLQuotationProposalResponse:
    return await generate_nl_quotation_proposal(
        request=payload,
        tenant=tenant,
        settings=settings,
        provider=provider,
        supabase=supabase,
    )


@router.get(
    "/{quotation_id}",
    response_model=QuotationDetailItem,
    summary="Retrieve full quotation draft with sections, items & snapshots",
)
async def get_quotation(
    quotation_id: UUID,
    tenant: TenantContext = Depends(get_tenant_context),
    supabase: SupabaseRestClient = Depends(get_supabase_rest_client),
) -> QuotationDetailItem:
    allow_internal = _can_access_internal_notes(tenant.role)
    detail = await supabase.get_quotation_detail(
        company_id=tenant.company_id,
        quotation_id=quotation_id,
        access_token=tenant.user.access_token,
        include_internal_notes=allow_internal,
    )
    if not detail:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Quotation not found.",
        )
    if allow_internal:
        return QuotationDetailResponse.model_validate(detail)
    return QuotationViewerDetailResponse.model_validate(detail)


async def _update_quotation_draft_impl(
    *,
    quotation_id: UUID,
    payload: QuotationDraftSaveRequest,
    tenant: TenantContext,
    supabase: SupabaseRestClient,
) -> QuotationDetailResponse:
    if payload.expected_version is None:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="expected_version is required when updating an existing quotation draft.",
        )

    existing_quote = await supabase.get_quotation_detail(
        company_id=tenant.company_id,
        quotation_id=quotation_id,
        access_token=tenant.user.access_token,
        include_internal_notes=False,
    )
    if not existing_quote:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Quotation not found.",
        )

    header_payload, section_rows, item_rows = await _prepare_save_payload(
        payload=payload,
        tenant=tenant,
        supabase=supabase,
        existing_quotation=existing_quote,
    )
    saved = await supabase.save_quotation_draft_rpc(
        company_id=tenant.company_id,
        quotation_id=quotation_id,
        expected_version=payload.expected_version,
        header=header_payload,
        sections=section_rows,
        items=item_rows,
        internal_notes=payload.internal_notes,
        access_token=tenant.user.access_token,
    )
    detail = await supabase.get_quotation_detail(
        company_id=tenant.company_id,
        quotation_id=UUID(str(saved["id"])),
        access_token=tenant.user.access_token,
        include_internal_notes=_can_access_internal_notes(tenant.role),
    )
    if not detail:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="Updated quotation could not be reloaded.",
        )
    return QuotationDetailResponse.model_validate(detail)


@router.put(
    "/{quotation_id}",
    response_model=QuotationDetailResponse,
    summary="Atomically replace & save a draft quotation with optimistic concurrency check",
)
async def put_quotation_draft(
    quotation_id: UUID,
    payload: QuotationDraftSaveRequest,
    tenant: TenantContext = Depends(require_quotation_editor),
    supabase: SupabaseRestClient = Depends(get_supabase_rest_client),
) -> QuotationDetailResponse:
    return await _update_quotation_draft_impl(
        quotation_id=quotation_id,
        payload=payload,
        tenant=tenant,
        supabase=supabase,
    )


@router.patch(
    "/{quotation_id}",
    response_model=QuotationDetailResponse,
    summary="Atomically update a draft quotation with optimistic concurrency check",
)
async def patch_quotation_draft(
    quotation_id: UUID,
    payload: QuotationDraftSaveRequest,
    tenant: TenantContext = Depends(require_quotation_editor),
    supabase: SupabaseRestClient = Depends(get_supabase_rest_client),
) -> QuotationDetailResponse:
    return await _update_quotation_draft_impl(
        quotation_id=quotation_id,
        payload=payload,
        tenant=tenant,
        supabase=supabase,
    )


@router.post(
    "/{quotation_id}/archive",
    response_model=QuotationSummaryResponse,
    summary="Archive a quotation (owner/admin only)",
)
async def archive_quotation(
    quotation_id: UUID,
    tenant: TenantContext = Depends(require_company_admin),
    supabase: SupabaseRestClient = Depends(get_supabase_rest_client),
) -> QuotationSummaryResponse:
    updated = await supabase.set_quotation_active_state(
        company_id=tenant.company_id,
        quotation_id=quotation_id,
        is_active=False,
        access_token=tenant.user.access_token,
    )
    if not updated:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Quotation not found.",
        )
    return QuotationSummaryResponse.model_validate(updated)


@router.post(
    "/{quotation_id}/restore",
    response_model=QuotationSummaryResponse,
    summary="Restore an archived quotation (owner/admin only)",
)
async def restore_quotation(
    quotation_id: UUID,
    tenant: TenantContext = Depends(require_company_admin),
    supabase: SupabaseRestClient = Depends(get_supabase_rest_client),
) -> QuotationSummaryResponse:
    updated = await supabase.set_quotation_active_state(
        company_id=tenant.company_id,
        quotation_id=quotation_id,
        is_active=True,
        access_token=tenant.user.access_token,
    )
    if not updated:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Quotation not found.",
        )
    return QuotationSummaryResponse.model_validate(updated)


def _resolve_company_business_date(company_row: dict[str, Any] | None) -> date:
    tz_name = str((company_row or {}).get("timezone") or "Asia/Kolkata")
    try:
        tz = ZoneInfo(tz_name)
    except ZoneInfoNotFoundError:
        tz = timezone.utc
    return datetime.now(tz).date()


async def _cleanup_abandoned_finalization_artifacts(
    *,
    supabase: SupabaseRestClient,
    company_id: UUID,
    quotation_id: UUID,
    access_token: str,
) -> int:
    """Clean expired/failed draft finalization artifacts via Storage API & mark cleaned."""
    cleanable = await supabase.list_cleanable_finalization_attempts_rpc(
        company_id=company_id,
        quotation_id=quotation_id,
        access_token=access_token,
    )
    cleaned_count = 0
    for entry in cleanable:
        attempt_id_raw = entry.get("attempt_id")
        if not attempt_id_raw:
            continue
        attempt_uuid = UUID(str(attempt_id_raw))
        pdf_p = entry.get("pdf_storage_path")
        docx_p = entry.get("docx_storage_path")
        deleted_ok = True
        for path in (pdf_p, docx_p):
            if isinstance(path, str) and path:
                try:
                    await supabase.delete_storage_object(
                        object_path=path,
                        access_token=access_token,
                        bucket="quotation-documents",
                    )
                except HTTPException:
                    deleted_ok = False
        if deleted_ok:
            try:
                await supabase.mark_finalization_attempt_cleaned_rpc(
                    company_id=company_id,
                    quotation_id=quotation_id,
                    attempt_id=attempt_uuid,
                    access_token=access_token,
                )
                cleaned_count += 1
            except HTTPException:
                pass
    return cleaned_count


@router.post(
    "/{quotation_id}/finalize/cleanup",
    summary="Clean expired or failed draft finalization artifacts (owner/admin/estimator)",
)
async def cleanup_quotation_finalization_artifacts(
    quotation_id: UUID,
    tenant: TenantContext = Depends(require_quotation_editor),
    supabase: SupabaseRestClient = Depends(get_supabase_rest_client),
) -> dict[str, int]:
    cleaned = await _cleanup_abandoned_finalization_artifacts(
        supabase=supabase,
        company_id=tenant.company_id,
        quotation_id=quotation_id,
        access_token=tenant.user.access_token,
    )
    return {"cleaned_attempts": cleaned}


@router.post(
    "/{quotation_id}/finalize",
    response_model=QuotationDetailResponse,
    summary="Finalize draft quotation into immutable sent snapshot & freeze PDF/DOCX artifacts",
)
async def finalize_quotation(
    quotation_id: UUID,
    payload: QuotationFinalizeRequest,
    tenant: TenantContext = Depends(require_quotation_editor),
    supabase: SupabaseRestClient = Depends(get_supabase_rest_client),
    settings: Settings = Depends(get_settings),
) -> QuotationDetailResponse:
    signing_secret = validate_signing_secret(settings.quotation_attestation_secret)
    key_id = (settings.quotation_attestation_key_id or "v1").strip() or "v1"
    ttl_seconds = max(60, min(int(settings.quotation_attestation_ttl_seconds or 300), 900))
    existing = await supabase.get_quotation_detail(
        company_id=tenant.company_id,
        quotation_id=quotation_id,
        access_token=tenant.user.access_token,
        include_internal_notes=False,
    )
    if not existing:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Quotation not found.",
        )
    if not existing.get("is_active"):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Archived quotations cannot be finalized.",
        )
    if existing.get("is_finalized") or existing.get("status") != "draft":
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Only unfinalized draft quotations can be finalized.",
        )

    effective_version = int(existing.get("version") or 0)
    if effective_version != payload.expected_version:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Quotation concurrency conflict; reload the latest version before finalizing.",
        )

    requested_template_id = payload.template_id
    if requested_template_id is not None and str(requested_template_id) != str(
        existing.get("template_id") or ""
    ):
        assigned = await supabase.set_quotation_document_template(
            company_id=tenant.company_id,
            quotation_id=quotation_id,
            template_id=requested_template_id,
            access_token=tenant.user.access_token,
            expected_version=effective_version,
        )
        if not assigned:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Quotation or document template not found in the active company.",
            )
        effective_version = int(assigned["version"])

    company_row = await supabase.get_company(
        company_id=tenant.company_id,
        access_token=tenant.user.access_token,
    )
    if not company_row:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Active company not found.",
        )

    doc_data, assets = await prepare_quotation_document(
        supabase=supabase,
        company_id=tenant.company_id,
        quotation_id=quotation_id,
        access_token=tenant.user.access_token,
        requested_template_id=None,
    )
    finalized_now = datetime.now(timezone.utc)
    frozen_doc = doc_data.model_copy(
        update={
            "status": "sent",
            "is_draft": False,
            "is_finalized": True,
            "document_mode": "finalized_snapshot",
            "finalized_at": finalized_now,
            "version": effective_version + 1,
        }
    )

    try:
        await _cleanup_abandoned_finalization_artifacts(
            supabase=supabase,
            company_id=tenant.company_id,
            quotation_id=quotation_id,
            access_token=tenant.user.access_token,
        )
    except HTTPException:
        # Best-effort sweep before creating a fresh bounded attempt
        pass

    try:
        async with _RENDER_SEMAPHORE:
            pdf_bytes = await anyio.to_thread.run_sync(render_quotation_pdf, frozen_doc, assets)
            docx_bytes = await anyio.to_thread.run_sync(render_quotation_docx, frozen_doc, assets)
    except Exception as exc:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Unable to render immutable PDF and DOCX artifacts for finalization.",
        ) from exc

    attempt_id = uuid4()
    expires_at_epoch = int(datetime.now(timezone.utc).timestamp()) + ttl_seconds
    base_prefix = f"{tenant.company_id}/quotations/{quotation_id}/final/{attempt_id}"
    pdf_path = f"{base_prefix}/quotation.pdf"
    docx_path = f"{base_prefix}/quotation.docx"

    attempt_msg = build_attempt_canonical_message(
        key_id=key_id,
        company_id=tenant.company_id,
        quotation_id=quotation_id,
        expected_version=effective_version,
        attempt_id=attempt_id,
        pdf_storage_path=pdf_path,
        docx_storage_path=docx_path,
        expires_at_epoch=expires_at_epoch,
    )
    attempt_hmac = sign_hmac_sha256_hex(signing_secret, attempt_msg)

    await supabase.begin_quotation_finalization_attempt_rpc(
        company_id=tenant.company_id,
        quotation_id=quotation_id,
        expected_version=effective_version,
        attempt_id=attempt_id,
        pdf_storage_path=pdf_path,
        docx_storage_path=docx_path,
        expires_at_epoch=expires_at_epoch,
        key_id=key_id,
        attempt_hmac=attempt_hmac,
        access_token=tenant.user.access_token,
    )

    snapshot_payload = frozen_doc.model_dump(mode="json")
    template_snapshot = frozen_doc.template.model_dump(mode="json")
    company_snapshot = {
        **frozen_doc.company.model_dump(mode="json"),
        "logo_path": company_row.get("logo_path"),
    }
    customer_snapshot = frozen_doc.customer.model_dump(mode="json")
    advance_balance_snapshot = {
        "currency_code": frozen_doc.currency_code,
        "grand_total": str(frozen_doc.grand_total),
        "requested_advance_type": frozen_doc.requested_advance_type,
        "requested_advance_value": str(frozen_doc.requested_advance_value),
        "requested_advance_amount": str(frozen_doc.requested_advance_amount),
        "total_received": str(frozen_doc.total_received),
        "outstanding_balance": str(frozen_doc.outstanding_balance),
    }

    pdf_sha = sha256_hex(pdf_bytes)
    docx_sha = sha256_hex(docx_bytes)
    snapshot_digest = canonical_json_sha256(snapshot_payload)
    template_branding_digest = canonical_json_sha256(
        {"company": company_snapshot, "template": template_snapshot}
    )

    try:
        await supabase.upload_storage_object(
            object_path=pdf_path,
            payload_bytes=pdf_bytes,
            content_type="application/pdf",
            access_token=tenant.user.access_token,
            bucket="quotation-documents",
        )
        await supabase.upload_storage_object(
            object_path=docx_path,
            payload_bytes=docx_bytes,
            content_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
            access_token=tenant.user.access_token,
            bucket="quotation-documents",
        )

        # Verify actual uploaded storage bytes match backend-attested hashes before issuing
        uploaded_pdf = await supabase.download_storage_object(
            pdf_path,
            tenant.user.access_token,
            bucket="quotation-documents",
            max_bytes=MAX_FINALIZED_ARTIFACT_BYTES,
        )
        uploaded_docx = await supabase.download_storage_object(
            docx_path,
            tenant.user.access_token,
            bucket="quotation-documents",
            max_bytes=MAX_FINALIZED_ARTIFACT_BYTES,
        )
        if (
            uploaded_pdf is None
            or uploaded_docx is None
            or len(uploaded_pdf) != len(pdf_bytes)
            or len(uploaded_docx) != len(docx_bytes)
            or sha256_hex(uploaded_pdf) != pdf_sha
            or sha256_hex(uploaded_docx) != docx_sha
        ):
            raise HTTPException(
                status_code=status.HTTP_502_BAD_GATEWAY,
                detail="Uploaded finalized artifact bytes failed post-upload integrity check.",
            )

        final_msg = build_finalization_canonical_message(
            key_id=key_id,
            company_id=tenant.company_id,
            quotation_id=quotation_id,
            expected_version=effective_version,
            attempt_id=attempt_id,
            pdf_storage_path=pdf_path,
            docx_storage_path=docx_path,
            pdf_sha256=pdf_sha,
            docx_sha256=docx_sha,
            pdf_size_bytes=len(pdf_bytes),
            docx_size_bytes=len(docx_bytes),
            snapshot_digest=snapshot_digest,
            template_branding_digest=template_branding_digest,
            expires_at_epoch=expires_at_epoch,
        )
        attestation_hmac = sign_hmac_sha256_hex(signing_secret, final_msg)

        await supabase.finalize_and_issue_quotation_rpc(
            payload={
                "p_company_id": str(tenant.company_id),
                "p_quotation_id": str(quotation_id),
                "p_expected_version": effective_version,
                "p_attempt_id": str(attempt_id),
                "p_expires_at_epoch": expires_at_epoch,
                "p_key_id": key_id,
                "p_snapshot_digest": snapshot_digest,
                "p_template_branding_digest": template_branding_digest,
                "p_attestation_hmac": attestation_hmac,
                "p_snapshot_payload": snapshot_payload,
                "p_template_snapshot": template_snapshot,
                "p_company_snapshot": company_snapshot,
                "p_customer_snapshot": customer_snapshot,
                "p_advance_balance_snapshot": advance_balance_snapshot,
                "p_document_generator_version": DOCUMENT_GENERATOR_VERSION,
                "p_pdf_storage_path": pdf_path,
                "p_pdf_sha256": pdf_sha,
                "p_pdf_size_bytes": len(pdf_bytes),
                "p_docx_storage_path": docx_path,
                "p_docx_sha256": docx_sha,
                "p_docx_size_bytes": len(docx_bytes),
            },
            access_token=tenant.user.access_token,
        )
    except Exception:
        try:
            await supabase.abandon_quotation_finalization_attempt_rpc(
                company_id=tenant.company_id,
                quotation_id=quotation_id,
                attempt_id=attempt_id,
                status_value="failed",
                access_token=tenant.user.access_token,
            )
            deleted_ok = True
            for orphan_path in (pdf_path, docx_path):
                try:
                    await supabase.delete_storage_object(
                        object_path=orphan_path,
                        access_token=tenant.user.access_token,
                        bucket="quotation-documents",
                    )
                except HTTPException:
                    deleted_ok = False
            if deleted_ok:
                await supabase.mark_finalization_attempt_cleaned_rpc(
                    company_id=tenant.company_id,
                    quotation_id=quotation_id,
                    attempt_id=attempt_id,
                    access_token=tenant.user.access_token,
                )
        except HTTPException:
            pass
        raise

    detail = await supabase.get_quotation_detail(
        company_id=tenant.company_id,
        quotation_id=quotation_id,
        access_token=tenant.user.access_token,
        include_internal_notes=True,
    )
    if not detail:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="Finalized quotation could not be reloaded.",
        )
    return QuotationDetailResponse.model_validate(detail)


@router.post(
    "/{quotation_id}/transition",
    response_model=QuotationDetailItem,
    summary="Atomically transition quotation lifecycle status with role & concurrency enforcement",
)
async def transition_quotation_status(
    quotation_id: UUID,
    payload: QuotationTransitionRequest,
    tenant: TenantContext = Depends(require_quotation_editor),
    supabase: SupabaseRestClient = Depends(get_supabase_rest_client),
) -> QuotationDetailItem:
    if payload.target_status in {"accepted", "rejected"} and tenant.role not in {"owner", "admin"}:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Only company owners and admins may mark quotations accepted or rejected.",
        )

    await supabase.transition_quotation_status_rpc(
        company_id=tenant.company_id,
        quotation_id=quotation_id,
        target_status=payload.target_status,
        expected_version=payload.expected_version,
        reason=payload.reason,
        access_token=tenant.user.access_token,
    )
    detail = await supabase.get_quotation_detail(
        company_id=tenant.company_id,
        quotation_id=quotation_id,
        access_token=tenant.user.access_token,
        include_internal_notes=_can_access_internal_notes(tenant.role),
    )
    if not detail:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="Updated quotation could not be reloaded.",
        )
    return QuotationDetailResponse.model_validate(detail)


@router.get(
    "/{quotation_id}/revisions",
    response_model=QuotationRevisionsListResponse,
    summary="List all revisions belonging to this quotation family",
)
async def list_quotation_revisions(
    quotation_id: UUID,
    tenant: TenantContext = Depends(get_tenant_context),
    supabase: SupabaseRestClient = Depends(get_supabase_rest_client),
) -> QuotationRevisionsListResponse:
    existing = await supabase.get_quotation_detail(
        company_id=tenant.company_id,
        quotation_id=quotation_id,
        access_token=tenant.user.access_token,
        include_internal_notes=False,
    )
    if not existing:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Quotation not found.",
        )
    root_id = UUID(str(existing.get("root_quotation_id") or quotation_id))
    rows = await supabase.list_quotation_revisions(
        company_id=tenant.company_id,
        root_quotation_id=root_id,
        access_token=tenant.user.access_token,
    )
    return QuotationRevisionsListResponse(
        root_quotation_id=root_id,
        items=[QuotationRevisionSummaryResponse.model_validate(r) for r in rows],
    )


@router.post(
    "/{quotation_id}/revisions",
    response_model=QuotationDetailResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Create a new editable draft revision from the latest issued quotation",
)
async def create_quotation_revision(
    quotation_id: UUID,
    payload: QuotationRevisionCreateRequest,
    tenant: TenantContext = Depends(require_quotation_editor),
    supabase: SupabaseRestClient = Depends(get_supabase_rest_client),
) -> QuotationDetailResponse:
    created = await supabase.create_quotation_revision_rpc(
        company_id=tenant.company_id,
        quotation_id=quotation_id,
        expected_version=payload.expected_version,
        access_token=tenant.user.access_token,
    )
    detail = await supabase.get_quotation_detail(
        company_id=tenant.company_id,
        quotation_id=UUID(str(created["id"])),
        access_token=tenant.user.access_token,
        include_internal_notes=True,
    )
    if not detail:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="Created quotation revision could not be reloaded.",
        )
    return QuotationDetailResponse.model_validate(detail)


@router.post(
    "/{quotation_id}/duplicate",
    response_model=QuotationDetailResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Duplicate an existing quotation into a fresh draft with a newly allocated quote number",
)
async def duplicate_quotation(
    quotation_id: UUID,
    payload: QuotationDuplicateRequest,
    tenant: TenantContext = Depends(require_quotation_editor),
    supabase: SupabaseRestClient = Depends(get_supabase_rest_client),
) -> QuotationDetailResponse:
    source = await supabase.get_quotation_detail(
        company_id=tenant.company_id,
        quotation_id=quotation_id,
        access_token=tenant.user.access_token,
        include_internal_notes=True,
    )
    if not source:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Source quotation not found.",
        )

    company_row = await supabase.get_company(
        company_id=tenant.company_id,
        access_token=tenant.user.access_token,
    )
    target_customer_id = payload.customer_id or UUID(str(source["customer_id"]))
    fresh_quote_date = _resolve_company_business_date(company_row)

    fresh_validity_date: date | None = None
    src_date_raw = source.get("quotation_date")
    src_val_raw = source.get("validity_date")
    if src_date_raw and src_val_raw:
        src_q_date = date.fromisoformat(str(src_date_raw))
        src_v_date = date.fromisoformat(str(src_val_raw))
        delta_days = max(0, (src_v_date - src_q_date).days)
        fresh_validity_date = fresh_quote_date + timedelta(days=delta_days)

    section_key_by_old_id: dict[str, str] = {}
    new_sections: list[QuotationSectionInput] = []
    for idx, sec in enumerate(source.get("sections") or []):
        sec_key = f"dup-sec-{idx}"
        section_key_by_old_id[str(sec["id"])] = sec_key
        new_sections.append(
            QuotationSectionInput(
                client_key=sec_key,
                title=str(sec["title"]),
                description=sec.get("description"),
            )
        )

    new_items: list[QuotationItemInput] = []
    for item in source.get("items") or []:
        old_sec_id = item.get("section_id")
        sec_key = section_key_by_old_id.get(str(old_sec_id)) if old_sec_id else None
        unit_price = Decimal(str(item["unit_price"]))
        gst_rate = Decimal(str(item["gst_rate"]))
        hsn_sac_code = item.get("hsn_sac_code")
        unit_name = str(item["unit_name"])
        unit_symbol = item.get("unit_symbol")

        if payload.refresh_catalogue_rates:
            if item.get("item_type") == "material" and item.get("material_id"):
                mat = await supabase.get_material(
                    company_id=tenant.company_id,
                    material_id=UUID(str(item["material_id"])),
                    access_token=tenant.user.access_token,
                    include_purchase_price=False,
                )
                if mat and mat.get("is_active") is not False:
                    unit_price = Decimal(str(mat["selling_price"]))
                    gst_rate = Decimal(str(mat["gst_rate"]))
                    hsn_sac_code = mat.get("hsn_code") or hsn_sac_code
                    unit_obj = mat.get("unit")
                    if isinstance(unit_obj, dict) and unit_obj.get("name"):
                        unit_name = str(unit_obj["name"])
                        unit_symbol = unit_obj.get("symbol")
            elif item.get("item_type") == "service" and item.get("service_id"):
                srv = await supabase.get_service(
                    company_id=tenant.company_id,
                    service_id=UUID(str(item["service_id"])),
                    access_token=tenant.user.access_token,
                    include_cost_price=False,
                )
                if srv and srv.get("is_active") is not False:
                    unit_price = Decimal(str(srv["selling_price"]))
                    gst_rate = Decimal(str(srv["gst_rate"]))
                    hsn_sac_code = srv.get("sac_code") or hsn_sac_code
                    unit_obj = srv.get("unit")
                    if isinstance(unit_obj, dict) and unit_obj.get("name"):
                        unit_name = str(unit_obj["name"])
                        unit_symbol = unit_obj.get("symbol")

        new_items.append(
            QuotationItemInput(
                section_key=sec_key,
                item_type=item["item_type"],
                material_id=UUID(str(item["material_id"])) if item.get("material_id") else None,
                service_id=UUID(str(item["service_id"])) if item.get("service_id") else None,
                item_code=item.get("item_code"),
                name=str(item["name"]),
                description=item.get("description"),
                hsn_sac_code=hsn_sac_code,
                unit_name=unit_name,
                unit_symbol=unit_symbol,
                quantity=Decimal(str(item["quantity"])),
                unit_price=unit_price,
                discount_type=item["discount_type"],
                discount_value=Decimal(str(item["discount_value"])),
                tax_treatment=item["tax_treatment"],
                gst_rate=gst_rate,
            )
        )

    draft_req = QuotationDraftSaveRequest(
        customer_id=target_customer_id,
        title=payload.title or f"{source['title']} (Copy)",
        project_name=payload.project_name if payload.project_name is not None else source.get("project_name"),
        reference_number=(
            payload.reference_number
            if payload.reference_number is not None
            else source.get("reference_number")
        ),
        quotation_date=fresh_quote_date,
        validity_date=fresh_validity_date,
        company_state=source.get("company_state"),
        place_of_supply_state=(
            None
            if payload.customer_id and str(payload.customer_id) != str(source["customer_id"])
            else source.get("place_of_supply_state")
        ),
        gst_pricing_mode=source["gst_pricing_mode"],
        tax_mode=source["tax_mode"],
        discount_type=source["discount_type"],
        discount_value=Decimal(str(source["discount_value"])),
        requested_advance_type=source.get("requested_advance_type") or "none",
        requested_advance_value=Decimal(str(source.get("requested_advance_value") or "0")),
        payment_terms=source.get("payment_terms"),
        terms_and_conditions=source.get("terms_and_conditions"),
        customer_notes=source.get("customer_notes"),
        internal_notes=source.get("internal_notes"),
        sections=new_sections,
        items=new_items,
    )

    header_payload, section_rows, item_rows = await _prepare_save_payload(
        payload=draft_req,
        tenant=tenant,
        supabase=supabase,
    )
    header_payload["duplicated_from_quotation_id"] = str(quotation_id)

    saved = await supabase.save_quotation_draft_rpc(
        company_id=tenant.company_id,
        quotation_id=None,
        expected_version=None,
        header=header_payload,
        sections=section_rows,
        items=item_rows,
        internal_notes=draft_req.internal_notes,
        access_token=tenant.user.access_token,
    )

    new_quotation_id = UUID(str(saved["id"]))
    if source.get("template_id"):
        try:
            await supabase.set_quotation_document_template(
                company_id=tenant.company_id,
                quotation_id=new_quotation_id,
                template_id=UUID(str(source["template_id"])),
                access_token=tenant.user.access_token,
                expected_version=int(saved["version"]),
            )
        except HTTPException:
            # Template might have been archived since original quotation was saved
            pass

    detail = await supabase.get_quotation_detail(
        company_id=tenant.company_id,
        quotation_id=new_quotation_id,
        access_token=tenant.user.access_token,
        include_internal_notes=True,
    )
    if not detail:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="Duplicated quotation could not be reloaded.",
        )
    return QuotationDetailResponse.model_validate(detail)


@router.get(
    "/{quotation_id}/payments",
    response_model=QuotationPaymentsListResponse,
    summary="List quotation payment & reversal ledger entries plus authoritative balance summary",
)
async def list_quotation_payments(
    quotation_id: UUID,
    tenant: TenantContext = Depends(get_tenant_context),
    supabase: SupabaseRestClient = Depends(get_supabase_rest_client),
) -> QuotationPaymentsListResponse:
    existing = await supabase.get_quotation_detail(
        company_id=tenant.company_id,
        quotation_id=quotation_id,
        access_token=tenant.user.access_token,
        include_internal_notes=False,
    )
    if not existing:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Quotation not found.",
        )

    include_notes = _can_access_internal_notes(tenant.role)
    rows = await supabase.list_quotation_payments(
        company_id=tenant.company_id,
        quotation_id=quotation_id,
        access_token=tenant.user.access_token,
        include_notes=include_notes,
    )
    model_cls = (
        QuotationPaymentEntryResponse if include_notes else QuotationPaymentViewerEntryResponse
    )
    return QuotationPaymentsListResponse(
        quotation_id=quotation_id,
        grand_total=Decimal(str(existing["grand_total"])),
        requested_advance_amount=Decimal(str(existing.get("requested_advance_amount") or "0.00")),
        total_received=Decimal(str(existing.get("total_received") or "0.00")),
        outstanding_balance=Decimal(
            str(existing.get("outstanding_balance", existing["grand_total"]))
        ),
        items=[model_cls.model_validate(row) for row in rows],
    )


@router.post(
    "/{quotation_id}/payments",
    response_model=QuotationPaymentMutationResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Record an advance or balance payment receipt against an active quotation (owner/admin only)",
)
async def record_quotation_payment(
    quotation_id: UUID,
    payload: RecordPaymentRequest,
    tenant: TenantContext = Depends(require_company_admin),
    supabase: SupabaseRestClient = Depends(get_supabase_rest_client),
) -> QuotationPaymentMutationResponse:
    result = await supabase.record_quotation_payment_rpc(
        company_id=tenant.company_id,
        quotation_id=quotation_id,
        amount=str(payload.amount),
        payment_date=payload.payment_date.isoformat() if payload.payment_date else None,
        payment_category=payload.payment_category,
        payment_method=payload.payment_method,
        idempotency_key=payload.idempotency_key,
        reference_number=payload.reference_number,
        notes=payload.notes,
        access_token=tenant.user.access_token,
    )
    return QuotationPaymentMutationResponse.model_validate(result)


@router.post(
    "/{quotation_id}/payments/{payment_id}/reverse",
    response_model=QuotationPaymentMutationResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Reverse a previously recorded quotation payment receipt via offsetting ledger entry (owner/admin only)",
)
async def reverse_quotation_payment(
    quotation_id: UUID,
    payment_id: UUID,
    payload: ReversePaymentRequest,
    tenant: TenantContext = Depends(require_company_admin),
    supabase: SupabaseRestClient = Depends(get_supabase_rest_client),
) -> QuotationPaymentMutationResponse:
    result = await supabase.reverse_quotation_payment_rpc(
        company_id=tenant.company_id,
        quotation_id=quotation_id,
        payment_id=payment_id,
        idempotency_key=payload.idempotency_key,
        reason=payload.reason,
        access_token=tenant.user.access_token,
    )
    return QuotationPaymentMutationResponse.model_validate(result)


@router.get(
    "/{quotation_id}/activity",
    response_model=QuotationActivityListResponse,
    summary="Retrieve append-only quotation lifecycle, revision & payment audit trail",
)
async def list_quotation_activity(
    quotation_id: UUID,
    tenant: TenantContext = Depends(get_tenant_context),
    supabase: SupabaseRestClient = Depends(get_supabase_rest_client),
) -> QuotationActivityListResponse:
    existing = await supabase.get_quotation_detail(
        company_id=tenant.company_id,
        quotation_id=quotation_id,
        access_token=tenant.user.access_token,
        include_internal_notes=False,
    )
    if not existing:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Quotation not found.",
        )
    rows = await supabase.list_quotation_activity(
        company_id=tenant.company_id,
        quotation_id=quotation_id,
        access_token=tenant.user.access_token,
    )
    items = [QuotationActivityEventResponse.model_validate(row) for row in rows]
    return QuotationActivityListResponse(items=items, total=len(items))


@router.get(
    "/{quotation_id}/snapshot",
    response_model=QuotationSnapshotSummaryResponse,
    summary="Retrieve immutable finalized snapshot metadata & SHA-256 checksums",
)
async def get_quotation_snapshot(
    quotation_id: UUID,
    tenant: TenantContext = Depends(get_tenant_context),
    supabase: SupabaseRestClient = Depends(get_supabase_rest_client),
) -> QuotationSnapshotSummaryResponse:
    snapshot = await supabase.get_quotation_document_snapshot(
        company_id=tenant.company_id,
        quotation_id=quotation_id,
        access_token=tenant.user.access_token,
    )
    if not snapshot:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="No finalized document snapshot exists for this quotation.",
        )
    return QuotationSnapshotSummaryResponse.model_validate(snapshot)
