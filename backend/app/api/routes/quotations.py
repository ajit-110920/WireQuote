"""Multi-tenant Quotation creation, calculation preview, numbering & draft API routes."""

from datetime import date
import math
from typing import Any
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, HTTPException, Query, status

from app.core.tenant import (
    TenantContext,
    get_tenant_context,
    require_company_admin,
    require_quotation_editor,
)
from app.schemas.quotation import (
    CatalogueStatusFilter,
    QuotationCalculatedLineResponse,
    QuotationDetailItem,
    QuotationDetailResponse,
    QuotationDraftSaveRequest,
    QuotationViewerDetailResponse,
    QuotationListResponse,
    QuotationNumberConfigResponse,
    QuotationNumberConfigUpdateRequest,
    QuotationPreviewRequest,
    QuotationPreviewResponse,
    QuotationSortField,
    QuotationStatus,
    QuotationSummaryResponse,
    SortDirection,
)
from app.services.quotation_calculator import (
    CalculationLineInput,
    calculate_quotation_totals,
    compute_financial_year,
    format_quotation_number_preview,
)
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
    )

    # Map section ids / client_keys deterministically so items stay linked atomically
    section_rows: list[dict[str, Any]] = []
    valid_section_ids: set[UUID] = set()
    client_key_map: dict[str, UUID] = {}

    for order_idx, section in enumerate(payload.sections):
        sec_id = section.id or uuid4()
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
                "id": str(item_in.id or uuid4()),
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
    )
    return QuotationPreviewResponse(
        gst_pricing_mode=calc.gst_pricing_mode,
        tax_mode=calc.tax_mode,
        resolved_tax_supply=calc.resolved_tax_supply,
        discount_type=calc.discount_type,
        discount_value=calc.discount_value,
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
    sort_by: QuotationSortField = Query(default="quotation_date"),
    sort_dir: SortDirection = Query(default="desc"),
    tenant: TenantContext = Depends(get_tenant_context),
    supabase: SupabaseRestClient = Depends(get_supabase_rest_client),
) -> QuotationListResponse:
    rows, total = await supabase.list_quotations(
        company_id=tenant.company_id,
        access_token=tenant.user.access_token,
        page=page,
        page_size=page_size,
        search=search,
        status_filter=status_filter,
        quote_status=quote_status,
        customer_id=customer_id,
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
