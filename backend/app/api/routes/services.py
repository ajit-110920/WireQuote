"""Multi-tenant Labour & Service catalogue API routes."""

import math
from typing import Any
from uuid import UUID

from fastapi import APIRouter, Depends, File, HTTPException, Query, UploadFile, status
from fastapi.responses import Response

from app.core.tenant import (
    TenantContext,
    get_tenant_context,
    require_company_admin,
    require_service_editor,
)
from app.schemas.material import (
    MaterialUnitCreateRequest,
    MaterialUnitResponse,
    MaterialUnitUpdateRequest,
)
from app.schemas.service import (
    BootstrapDefaultsResponse,
    ServiceAdminResponse,
    ServiceCategoryCreateRequest,
    ServiceCategoryResponse,
    ServiceCategoryUpdateRequest,
    ServiceCreateRequest,
    ServiceImportConfirmRequest,
    ServiceImportConfirmResponse,
    ServiceImportPreviewResponse,
    ServiceListResponse,
    ServicePublicResponse,
    ServiceResponseItem,
    ServiceSortField,
    ServiceStatusFilter,
    ServiceUpdateRequest,
    SortDirection,
)
from app.services.excel_common import MAX_IMPORT_FILE_BYTES, XLSX_MEDIA_TYPE
from app.services.service_excel import (
    build_service_import_template_bytes,
    build_services_export_bytes,
    parse_and_preview_services_xlsx,
)
from app.services.supabase_rest import SupabaseRestClient, get_supabase_rest_client

router = APIRouter(prefix="/services", tags=["services"])


def _is_cost_privileged(role: str) -> bool:
    return role in {"owner", "admin"}


def _serialize_service(
    row: dict[str, Any],
    *,
    include_cost_price: bool,
) -> ServiceResponseItem:
    cat_rel = row.get("service_categories")
    unit_rel = row.get("material_units")
    category_name = cat_rel.get("name") if isinstance(cat_rel, dict) else row.get("category_name")
    unit_name = unit_rel.get("name") if isinstance(unit_rel, dict) else row.get("unit_name")
    unit_symbol = unit_rel.get("symbol") if isinstance(unit_rel, dict) else row.get("unit_symbol")

    base_payload: dict[str, Any] = {
        "id": row["id"],
        "company_id": row["company_id"],
        "category_id": row.get("category_id"),
        "category_name": category_name,
        "unit_id": row.get("unit_id"),
        "unit_name": unit_name,
        "unit_symbol": unit_symbol,
        "name": row["name"],
        "service_code": row.get("service_code"),
        "description": row.get("description"),
        "selling_price": row.get("selling_price", "0.00"),
        "gst_rate": row.get("gst_rate", "18.00"),
        "sac_code": row.get("sac_code"),
        "is_active": row.get("is_active", True),
        "created_by": row["created_by"],
        "created_at": row["created_at"],
        "updated_at": row["updated_at"],
    }

    if include_cost_price:
        cost_rel = row.get("service_costs")
        cost_price: Any = row.get("cost_price")
        if isinstance(cost_rel, dict):
            cost_price = cost_rel.get("cost_price")
        elif isinstance(cost_rel, list) and cost_rel and isinstance(cost_rel[0], dict):
            cost_price = cost_rel[0].get("cost_price")
        return ServiceAdminResponse.model_validate(
            {**base_payload, "cost_price": cost_price}
        )

    return ServicePublicResponse.model_validate(base_payload)


def _reject_estimator_cost_mutation(role: str, fields_set: set[str]) -> None:
    if not _is_cost_privileged(role) and "cost_price" in fields_set:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Only company owners and admins can view or modify service internal costs.",
        )


# =============================================================================
# Optional Starter Service Categories & Shared Units
# =============================================================================


@router.post(
    "/bootstrap-defaults",
    response_model=BootstrapDefaultsResponse,
    summary="Initialize optional starter electrical service categories and shared units",
)
async def bootstrap_service_defaults(
    tenant: TenantContext = Depends(require_service_editor),
    supabase: SupabaseRestClient = Depends(get_supabase_rest_client),
) -> BootstrapDefaultsResponse:
    result = await supabase.bootstrap_service_defaults(
        company_id=tenant.company_id,
        access_token=tenant.user.access_token,
    )
    return BootstrapDefaultsResponse(
        categories_added=int(result.get("categories_added", 0)),
        units_added=int(result.get("units_added", 0)),
    )


# =============================================================================
# Service Category Management
# =============================================================================


@router.get(
    "/categories",
    response_model=list[ServiceCategoryResponse],
    summary="List company service categories",
)
async def list_service_categories(
    status_filter: ServiceStatusFilter = Query(default="active", alias="status"),
    tenant: TenantContext = Depends(get_tenant_context),
    supabase: SupabaseRestClient = Depends(get_supabase_rest_client),
) -> list[ServiceCategoryResponse]:
    rows = await supabase.list_service_categories(
        company_id=tenant.company_id,
        access_token=tenant.user.access_token,
        status_filter=status_filter,
    )
    return [ServiceCategoryResponse.model_validate(r) for r in rows]


@router.post(
    "/categories",
    response_model=ServiceCategoryResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Create a company service category",
)
async def create_service_category(
    payload: ServiceCategoryCreateRequest,
    tenant: TenantContext = Depends(require_service_editor),
    supabase: SupabaseRestClient = Depends(get_supabase_rest_client),
) -> ServiceCategoryResponse:
    created = await supabase.create_service_category(
        payload={
            "company_id": str(tenant.company_id),
            "name": payload.name,
            "description": payload.description,
            "created_by": str(tenant.user.user_id),
        },
        access_token=tenant.user.access_token,
    )
    return ServiceCategoryResponse.model_validate(created)


@router.patch(
    "/categories/{category_id}",
    response_model=ServiceCategoryResponse,
    summary="Update a company service category",
)
async def update_service_category(
    category_id: UUID,
    payload: ServiceCategoryUpdateRequest,
    tenant: TenantContext = Depends(require_service_editor),
    supabase: SupabaseRestClient = Depends(get_supabase_rest_client),
) -> ServiceCategoryResponse:
    updates = payload.model_dump(exclude_unset=True)
    if not updates:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="No category fields provided to update.",
        )
    updated = await supabase.update_service_category(
        company_id=tenant.company_id,
        category_id=category_id,
        updates=updates,
        access_token=tenant.user.access_token,
    )
    if not updated:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Category not found.")
    return ServiceCategoryResponse.model_validate(updated)


@router.post(
    "/categories/{category_id}/archive",
    response_model=ServiceCategoryResponse,
    summary="Archive a service category (owner/admin only)",
)
async def archive_service_category(
    category_id: UUID,
    tenant: TenantContext = Depends(require_company_admin),
    supabase: SupabaseRestClient = Depends(get_supabase_rest_client),
) -> ServiceCategoryResponse:
    updated = await supabase.update_service_category(
        company_id=tenant.company_id,
        category_id=category_id,
        updates={"is_active": False},
        access_token=tenant.user.access_token,
    )
    if not updated:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Category not found.")
    return ServiceCategoryResponse.model_validate(updated)


@router.post(
    "/categories/{category_id}/restore",
    response_model=ServiceCategoryResponse,
    summary="Restore an archived service category (owner/admin only)",
)
async def restore_service_category(
    category_id: UUID,
    tenant: TenantContext = Depends(require_company_admin),
    supabase: SupabaseRestClient = Depends(get_supabase_rest_client),
) -> ServiceCategoryResponse:
    updated = await supabase.update_service_category(
        company_id=tenant.company_id,
        category_id=category_id,
        updates={"is_active": True},
        access_token=tenant.user.access_token,
    )
    if not updated:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Category not found.")
    return ServiceCategoryResponse.model_validate(updated)


# =============================================================================
# Shared Measurement Units Management (backed by public.material_units)
# =============================================================================


@router.get(
    "/units",
    response_model=list[MaterialUnitResponse],
    summary="List shared company measurement units",
)
async def list_service_units(
    status_filter: ServiceStatusFilter = Query(default="active", alias="status"),
    tenant: TenantContext = Depends(get_tenant_context),
    supabase: SupabaseRestClient = Depends(get_supabase_rest_client),
) -> list[MaterialUnitResponse]:
    rows = await supabase.list_material_units(
        company_id=tenant.company_id,
        access_token=tenant.user.access_token,
        status_filter=status_filter,
    )
    return [MaterialUnitResponse.model_validate(r) for r in rows]


@router.post(
    "/units",
    response_model=MaterialUnitResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Create a shared company measurement unit",
)
async def create_service_unit(
    payload: MaterialUnitCreateRequest,
    tenant: TenantContext = Depends(require_service_editor),
    supabase: SupabaseRestClient = Depends(get_supabase_rest_client),
) -> MaterialUnitResponse:
    created = await supabase.create_material_unit(
        payload={
            "company_id": str(tenant.company_id),
            "name": payload.name,
            "symbol": payload.symbol,
            "created_by": str(tenant.user.user_id),
        },
        access_token=tenant.user.access_token,
    )
    return MaterialUnitResponse.model_validate(created)


@router.patch(
    "/units/{unit_id}",
    response_model=MaterialUnitResponse,
    summary="Update a shared company measurement unit",
)
async def update_service_unit(
    unit_id: UUID,
    payload: MaterialUnitUpdateRequest,
    tenant: TenantContext = Depends(require_service_editor),
    supabase: SupabaseRestClient = Depends(get_supabase_rest_client),
) -> MaterialUnitResponse:
    updates = payload.model_dump(exclude_unset=True)
    if not updates:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="No unit fields provided to update.",
        )
    updated = await supabase.update_material_unit(
        company_id=tenant.company_id,
        unit_id=unit_id,
        updates=updates,
        access_token=tenant.user.access_token,
    )
    if not updated:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Unit not found.")
    return MaterialUnitResponse.model_validate(updated)


@router.post(
    "/units/{unit_id}/archive",
    response_model=MaterialUnitResponse,
    summary="Archive a shared unit (owner/admin only)",
)
async def archive_service_unit(
    unit_id: UUID,
    tenant: TenantContext = Depends(require_company_admin),
    supabase: SupabaseRestClient = Depends(get_supabase_rest_client),
) -> MaterialUnitResponse:
    updated = await supabase.update_material_unit(
        company_id=tenant.company_id,
        unit_id=unit_id,
        updates={"is_active": False},
        access_token=tenant.user.access_token,
    )
    if not updated:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Unit not found.")
    return MaterialUnitResponse.model_validate(updated)


@router.post(
    "/units/{unit_id}/restore",
    response_model=MaterialUnitResponse,
    summary="Restore an archived shared unit (owner/admin only)",
)
async def restore_service_unit(
    unit_id: UUID,
    tenant: TenantContext = Depends(require_company_admin),
    supabase: SupabaseRestClient = Depends(get_supabase_rest_client),
) -> MaterialUnitResponse:
    updated = await supabase.update_material_unit(
        company_id=tenant.company_id,
        unit_id=unit_id,
        updates={"is_active": True},
        access_token=tenant.user.access_token,
    )
    if not updated:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Unit not found.")
    return MaterialUnitResponse.model_validate(updated)


# =============================================================================
# Bulk Excel Import & Export
# =============================================================================


@router.get(
    "/import/template",
    summary="Download .xlsx service import template (owner/admin only)",
)
async def download_service_import_template(
    tenant: TenantContext = Depends(require_company_admin),  # noqa: ARG001
) -> Response:
    content = build_service_import_template_bytes()
    return Response(
        content=content,
        media_type=XLSX_MEDIA_TYPE,
        headers={
            "Content-Disposition": 'attachment; filename="wirequote-services-template.xlsx"'
        },
    )


@router.post(
    "/import/preview",
    response_model=ServiceImportPreviewResponse,
    summary="Upload .xlsx file and preview validated service rows (owner/admin only)",
)
async def preview_services_import(
    file: UploadFile = File(...),
    tenant: TenantContext = Depends(require_company_admin),
    supabase: SupabaseRestClient = Depends(get_supabase_rest_client),
) -> ServiceImportPreviewResponse:
    raw_bytes = await file.read(MAX_IMPORT_FILE_BYTES + 1)
    if len(raw_bytes) > MAX_IMPORT_FILE_BYTES:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="Excel file size must not exceed 2 MB.",
        )

    categories = await supabase.list_service_categories(
        company_id=tenant.company_id,
        access_token=tenant.user.access_token,
        status_filter="active",
    )
    units = await supabase.list_material_units(
        company_id=tenant.company_id,
        access_token=tenant.user.access_token,
        status_filter="active",
    )
    existing_services = await supabase.list_all_services_for_company(
        company_id=tenant.company_id,
        access_token=tenant.user.access_token,
        include_cost_price=False,
        status_filter="all",
    )

    return parse_and_preview_services_xlsx(
        file_name=file.filename or "services-import.xlsx",
        file_bytes=raw_bytes,
        categories=categories,
        units=units,
        existing_services=existing_services,
    )


@router.post(
    "/import/confirm",
    response_model=ServiceImportConfirmResponse,
    summary="Persist validated service import rows transactionally (owner/admin only)",
)
async def confirm_services_import(
    payload: ServiceImportConfirmRequest,
    tenant: TenantContext = Depends(require_company_admin),
    supabase: SupabaseRestClient = Depends(get_supabase_rest_client),
) -> ServiceImportConfirmResponse:
    categories = await supabase.list_service_categories(
        company_id=tenant.company_id,
        access_token=tenant.user.access_token,
        status_filter="active",
    )
    units = await supabase.list_material_units(
        company_id=tenant.company_id,
        access_token=tenant.user.access_token,
        status_filter="active",
    )

    valid_cat_ids = {str(c["id"]) for c in categories}
    valid_unit_ids = {str(u["id"]) for u in units}

    seen_codes: set[str] = set()
    seen_names: set[str] = set()
    rows_to_insert: list[dict[str, Any]] = []

    for row in payload.rows:
        if row.category_id is not None and str(row.category_id) not in valid_cat_ids:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail=f"Row {row.row_number}: category_id does not belong to active company service categories.",
            )
        if row.unit_id is not None and str(row.unit_id) not in valid_unit_ids:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail=f"Row {row.row_number}: unit_id does not belong to active company units.",
            )

        code_key = row.service_code.strip().lower() if row.service_code else None
        name_key = row.name.strip().lower()

        if (code_key and code_key in seen_codes) or name_key in seen_names:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail=f"Row {row.row_number}: duplicate item within import payload.",
            )

        seen_names.add(name_key)
        if code_key:
            seen_codes.add(code_key)

        rows_to_insert.append(
            {
                "category_id": str(row.category_id) if row.category_id else None,
                "unit_id": str(row.unit_id) if row.unit_id else None,
                "name": row.name.strip(),
                "service_code": row.service_code.strip() if row.service_code else None,
                "description": row.description.strip() if row.description else None,
                "cost_price": str(row.cost_price) if row.cost_price is not None else None,
                "selling_price": str(row.selling_price),
                "gst_rate": str(row.gst_rate),
                "sac_code": row.sac_code.strip() if row.sac_code else None,
            }
        )

    # Duplicate enforcement against existing records happens atomically in PostgreSQL
    # under pg_advisory_xact_lock + unique indexes inside import_services_batch().
    rpc_result = await supabase.import_services_batch(
        company_id=tenant.company_id,
        rows=rows_to_insert,
        access_token=tenant.user.access_token,
        skip_duplicates=payload.skip_duplicates,
    )
    return ServiceImportConfirmResponse(
        inserted_count=int(rpc_result.get("inserted_count", 0)),
        skipped_duplicate_count=int(rpc_result.get("skipped_duplicate_count", 0)),
    )


@router.get(
    "/export",
    summary="Export permitted company services to .xlsx (owner/admin/estimator)",
)
async def export_services(
    status_filter: ServiceStatusFilter = Query(default="active", alias="status"),
    tenant: TenantContext = Depends(require_service_editor),
    supabase: SupabaseRestClient = Depends(get_supabase_rest_client),
) -> Response:
    include_cost = _is_cost_privileged(tenant.role)
    rows = await supabase.list_all_services_for_company(
        company_id=tenant.company_id,
        access_token=tenant.user.access_token,
        include_cost_price=include_cost,
        status_filter=status_filter,
    )
    serialized = [
        _serialize_service(r, include_cost_price=include_cost).model_dump()
        for r in rows
    ]
    workbook_bytes = build_services_export_bytes(
        serialized,
        include_cost_price=include_cost,
    )
    return Response(
        content=workbook_bytes,
        media_type=XLSX_MEDIA_TYPE,
        headers={
            "Content-Disposition": 'attachment; filename="wirequote-services-export.xlsx"'
        },
    )


# =============================================================================
# Labour & Services Catalogue CRUD & Archive/Restore
# =============================================================================


@router.get(
    "",
    response_model=ServiceListResponse,
    summary="List company services with search, filtering, sorting, and pagination",
)
async def list_services(
    page: int = Query(default=1, ge=1, le=1000),
    page_size: int = Query(default=20, ge=1, le=100),
    search: str | None = Query(default=None, max_length=120),
    category_id: UUID | None = Query(default=None),
    status_filter: ServiceStatusFilter = Query(default="active", alias="status"),
    sort_by: ServiceSortField = Query(default="name"),
    sort_dir: SortDirection = Query(default="asc"),
    tenant: TenantContext = Depends(get_tenant_context),
    supabase: SupabaseRestClient = Depends(get_supabase_rest_client),
) -> ServiceListResponse:
    include_cost = _is_cost_privileged(tenant.role)
    rows, total = await supabase.list_services(
        company_id=tenant.company_id,
        access_token=tenant.user.access_token,
        page=page,
        page_size=page_size,
        search=search,
        category_id=category_id,
        status_filter=status_filter,
        sort_by=sort_by,
        sort_dir=sort_dir,
        include_cost_price=include_cost,
    )
    total_pages = math.ceil(total / page_size) if total > 0 else 0
    return ServiceListResponse(
        items=[_serialize_service(r, include_cost_price=include_cost) for r in rows],
        total=total,
        page=page,
        page_size=page_size,
        total_pages=total_pages,
    )


@router.post(
    "",
    response_model=ServiceResponseItem,
    status_code=status.HTTP_201_CREATED,
    summary="Create a company service (role-restricted cost_price)",
)
async def create_service(
    payload: ServiceCreateRequest,
    tenant: TenantContext = Depends(require_service_editor),
    supabase: SupabaseRestClient = Depends(get_supabase_rest_client),
) -> ServiceResponseItem:
    _reject_estimator_cost_mutation(tenant.role, payload.model_fields_set)
    include_cost = _is_cost_privileged(tenant.role)

    insert_payload: dict[str, Any] = {
        "company_id": str(tenant.company_id),
        "category_id": str(payload.category_id) if payload.category_id else None,
        "unit_id": str(payload.unit_id) if payload.unit_id else None,
        "name": payload.name,
        "service_code": payload.service_code,
        "description": payload.description,
        "selling_price": str(payload.selling_price),
        "gst_rate": str(payload.gst_rate),
        "sac_code": payload.sac_code,
        "created_by": str(tenant.user.user_id),
    }

    created = await supabase.create_service(
        payload=insert_payload,
        access_token=tenant.user.access_token,
        cost_price=(
            str(payload.cost_price)
            if include_cost and payload.cost_price is not None
            else None
        ),
        include_cost_price=include_cost,
    )
    return _serialize_service(created, include_cost_price=include_cost)


@router.get(
    "/{service_id}",
    response_model=ServiceResponseItem,
    summary="Retrieve single company service details",
)
async def get_service(
    service_id: UUID,
    tenant: TenantContext = Depends(get_tenant_context),
    supabase: SupabaseRestClient = Depends(get_supabase_rest_client),
) -> ServiceResponseItem:
    include_cost = _is_cost_privileged(tenant.role)
    record = await supabase.get_service(
        company_id=tenant.company_id,
        service_id=service_id,
        access_token=tenant.user.access_token,
        include_cost_price=include_cost,
    )
    if not record:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Service not found.")
    return _serialize_service(record, include_cost_price=include_cost)


@router.patch(
    "/{service_id}",
    response_model=ServiceResponseItem,
    summary="Update a company service (cost_price restricted to owner/admin)",
)
async def update_service(
    service_id: UUID,
    payload: ServiceUpdateRequest,
    tenant: TenantContext = Depends(require_service_editor),
    supabase: SupabaseRestClient = Depends(get_supabase_rest_client),
) -> ServiceResponseItem:
    _reject_estimator_cost_mutation(tenant.role, payload.model_fields_set)
    include_cost = _is_cost_privileged(tenant.role)
    updates = payload.model_dump(exclude_unset=True)
    cost_touched = "cost_price" in updates
    cost_price_val = updates.pop("cost_price", None)

    if not updates and not cost_touched:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="No service fields provided to update.",
        )

    serialized_updates: dict[str, Any] = {}
    for key, val in updates.items():
        if isinstance(val, UUID) or hasattr(val, "quantize"):
            serialized_updates[key] = str(val)
        else:
            serialized_updates[key] = val

    updated = await supabase.update_service(
        company_id=tenant.company_id,
        service_id=service_id,
        user_id=tenant.user.user_id,
        updates=serialized_updates,
        access_token=tenant.user.access_token,
        update_cost_price=cost_touched and include_cost,
        cost_price=(str(cost_price_val) if cost_price_val is not None else None),
        include_cost_price=include_cost,
    )
    if not updated:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Service not found.")
    return _serialize_service(updated, include_cost_price=include_cost)


@router.post(
    "/{service_id}/archive",
    response_model=ServiceAdminResponse,
    summary="Archive a service (owner/admin only)",
)
async def archive_service(
    service_id: UUID,
    tenant: TenantContext = Depends(require_company_admin),
    supabase: SupabaseRestClient = Depends(get_supabase_rest_client),
) -> ServiceAdminResponse:
    updated = await supabase.update_service(
        company_id=tenant.company_id,
        service_id=service_id,
        user_id=tenant.user.user_id,
        updates={"is_active": False},
        access_token=tenant.user.access_token,
        include_cost_price=True,
    )
    if not updated:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Service not found.")
    return _serialize_service(updated, include_cost_price=True)  # type: ignore[return-value]


@router.post(
    "/{service_id}/restore",
    response_model=ServiceAdminResponse,
    summary="Restore an archived service (owner/admin only)",
)
async def restore_service(
    service_id: UUID,
    tenant: TenantContext = Depends(require_company_admin),
    supabase: SupabaseRestClient = Depends(get_supabase_rest_client),
) -> ServiceAdminResponse:
    updated = await supabase.update_service(
        company_id=tenant.company_id,
        service_id=service_id,
        user_id=tenant.user.user_id,
        updates={"is_active": True},
        access_token=tenant.user.access_token,
        include_cost_price=True,
    )
    if not updated:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Service not found.")
    return _serialize_service(updated, include_cost_price=True)  # type: ignore[return-value]
