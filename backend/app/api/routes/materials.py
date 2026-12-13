"""Multi-tenant Products & Materials catalogue API routes."""

import asyncio
import math
from typing import Any
from uuid import UUID

from fastapi import APIRouter, Depends, File, HTTPException, Query, UploadFile, status
from fastapi.responses import Response

from app.core.tenant import (
    TenantContext,
    get_tenant_context,
    require_company_admin,
    require_material_editor,
)
from app.schemas.material import (
    BootstrapDefaultsResponse,
    MaterialAdminResponse,
    MaterialCategoryCreateRequest,
    MaterialCategoryResponse,
    MaterialCategoryUpdateRequest,
    MaterialCreateRequest,
    MaterialImportConfirmRequest,
    MaterialImportConfirmResponse,
    MaterialImportPreviewResponse,
    MaterialListResponse,
    MaterialPublicResponse,
    MaterialResponseItem,
    MaterialSortField,
    MaterialStatusFilter,
    MaterialUnitCreateRequest,
    MaterialUnitResponse,
    MaterialUnitUpdateRequest,
    MaterialUpdateRequest,
    SortDirection,
)
from app.services.material_excel import (
    MAX_IMPORT_FILE_BYTES,
    build_import_template_bytes,
    build_materials_export_bytes,
    normalize_identity_key,
    parse_and_preview_materials_xlsx,
)
from app.services.supabase_rest import SupabaseRestClient, get_supabase_rest_client

router = APIRouter(prefix="/materials", tags=["materials"])

XLSX_MEDIA_TYPE = (
    "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
)


def _is_cost_privileged(role: str) -> bool:
    return role in {"owner", "admin"}


def _serialize_material(
    row: dict[str, Any],
    *,
    include_purchase_price: bool,
) -> MaterialResponseItem:
    cat_rel = row.get("material_categories")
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
        "material_code": row.get("material_code"),
        "brand": row.get("brand"),
        "model_number": row.get("model_number"),
        "specifications": row.get("specifications"),
        "description": row.get("description"),
        "selling_price": row.get("selling_price", "0.00"),
        "gst_rate": row.get("gst_rate", "18.00"),
        "hsn_code": row.get("hsn_code"),
        "is_active": row.get("is_active", True),
        "created_by": row["created_by"],
        "created_at": row["created_at"],
        "updated_at": row["updated_at"],
    }

    if include_purchase_price:
        cost_rel = row.get("material_costs")
        purchase_price: Any = row.get("purchase_price")
        if isinstance(cost_rel, dict):
            purchase_price = cost_rel.get("purchase_price")
        elif isinstance(cost_rel, list) and cost_rel and isinstance(cost_rel[0], dict):
            purchase_price = cost_rel[0].get("purchase_price")
        return MaterialAdminResponse.model_validate(
            {**base_payload, "purchase_price": purchase_price}
        )

    return MaterialPublicResponse.model_validate(base_payload)


def _reject_estimator_cost_mutation(
    role: str,
    model_fields_set: set[str],
) -> None:
    if not _is_cost_privileged(role) and "purchase_price" in model_fields_set:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Only company owners and admins can view or modify purchase prices.",
        )


# =============================================================================
# Categories & Units Management
# =============================================================================


@router.get(
    "/categories",
    response_model=list[MaterialCategoryResponse],
    summary="List company material categories",
)
async def list_categories(
    status_filter: MaterialStatusFilter = Query(default="active", alias="status"),
    tenant: TenantContext = Depends(get_tenant_context),
    supabase: SupabaseRestClient = Depends(get_supabase_rest_client),
) -> list[MaterialCategoryResponse]:
    rows = await supabase.list_material_categories(
        company_id=tenant.company_id,
        access_token=tenant.user.access_token,
        status_filter=status_filter,
    )
    return [MaterialCategoryResponse.model_validate(r) for r in rows]


@router.post(
    "/categories",
    response_model=MaterialCategoryResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Create a company material category",
)
async def create_category(
    payload: MaterialCategoryCreateRequest,
    tenant: TenantContext = Depends(require_material_editor),
    supabase: SupabaseRestClient = Depends(get_supabase_rest_client),
) -> MaterialCategoryResponse:
    created = await supabase.create_material_category(
        payload={
            "company_id": str(tenant.company_id),
            "name": payload.name,
            "description": payload.description,
            "created_by": str(tenant.user.user_id),
        },
        access_token=tenant.user.access_token,
    )
    return MaterialCategoryResponse.model_validate(created)


@router.patch(
    "/categories/{category_id}",
    response_model=MaterialCategoryResponse,
    summary="Update a company material category",
)
async def update_category(
    category_id: UUID,
    payload: MaterialCategoryUpdateRequest,
    tenant: TenantContext = Depends(require_material_editor),
    supabase: SupabaseRestClient = Depends(get_supabase_rest_client),
) -> MaterialCategoryResponse:
    updates = payload.model_dump(exclude_unset=True)
    if not updates:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="No category fields provided to update.",
        )
    updated = await supabase.update_material_category(
        company_id=tenant.company_id,
        category_id=category_id,
        updates=updates,
        access_token=tenant.user.access_token,
    )
    if not updated:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Category not found.",
        )
    return MaterialCategoryResponse.model_validate(updated)


@router.post(
    "/categories/{category_id}/archive",
    response_model=MaterialCategoryResponse,
    summary="Archive a material category (owner/admin only)",
)
async def archive_category(
    category_id: UUID,
    tenant: TenantContext = Depends(require_company_admin),
    supabase: SupabaseRestClient = Depends(get_supabase_rest_client),
) -> MaterialCategoryResponse:
    updated = await supabase.update_material_category(
        company_id=tenant.company_id,
        category_id=category_id,
        updates={"is_active": False},
        access_token=tenant.user.access_token,
    )
    if not updated:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Category not found.")
    return MaterialCategoryResponse.model_validate(updated)


@router.post(
    "/categories/{category_id}/restore",
    response_model=MaterialCategoryResponse,
    summary="Restore an archived material category (owner/admin only)",
)
async def restore_category(
    category_id: UUID,
    tenant: TenantContext = Depends(require_company_admin),
    supabase: SupabaseRestClient = Depends(get_supabase_rest_client),
) -> MaterialCategoryResponse:
    updated = await supabase.update_material_category(
        company_id=tenant.company_id,
        category_id=category_id,
        updates={"is_active": True},
        access_token=tenant.user.access_token,
    )
    if not updated:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Category not found.")
    return MaterialCategoryResponse.model_validate(updated)


@router.get(
    "/units",
    response_model=list[MaterialUnitResponse],
    summary="List company material units",
)
async def list_units(
    status_filter: MaterialStatusFilter = Query(default="active", alias="status"),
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
    summary="Create a company material unit",
)
async def create_unit(
    payload: MaterialUnitCreateRequest,
    tenant: TenantContext = Depends(require_material_editor),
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
    summary="Update a company material unit",
)
async def update_unit(
    unit_id: UUID,
    payload: MaterialUnitUpdateRequest,
    tenant: TenantContext = Depends(require_material_editor),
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
    summary="Archive a material unit (owner/admin only)",
)
async def archive_unit(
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
    summary="Restore an archived material unit (owner/admin only)",
)
async def restore_unit(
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


@router.post(
    "/bootstrap-defaults",
    response_model=BootstrapDefaultsResponse,
    summary="Optionally initialize starter electrical categories and units",
)
async def bootstrap_material_defaults(
    tenant: TenantContext = Depends(require_material_editor),
    supabase: SupabaseRestClient = Depends(get_supabase_rest_client),
) -> BootstrapDefaultsResponse:
    result = await supabase.bootstrap_material_defaults(
        company_id=tenant.company_id,
        access_token=tenant.user.access_token,
    )
    return BootstrapDefaultsResponse.model_validate(result)


# =============================================================================
# Excel Import Template, Preview, Confirm & Export
# =============================================================================


@router.get(
    "/import/template",
    summary="Download .xlsx bulk import template (owner/admin only)",
)
async def download_import_template(
    tenant: TenantContext = Depends(require_company_admin),  # noqa: ARG001
) -> Response:
    content = build_import_template_bytes()
    return Response(
        content=content,
        media_type=XLSX_MEDIA_TYPE,
        headers={
            "Content-Disposition": 'attachment; filename="wirequote-materials-template.xlsx"'
        },
    )


@router.post(
    "/import/preview",
    response_model=MaterialImportPreviewResponse,
    summary="Upload .xlsx file and preview validated material rows (owner/admin only)",
)
async def preview_materials_import(
    file: UploadFile = File(...),
    tenant: TenantContext = Depends(require_company_admin),
    supabase: SupabaseRestClient = Depends(get_supabase_rest_client),
) -> MaterialImportPreviewResponse:
    raw_bytes = await file.read(MAX_IMPORT_FILE_BYTES + 1)
    if len(raw_bytes) > MAX_IMPORT_FILE_BYTES:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="Excel file size must not exceed 2 MB.",
        )

    categories = await supabase.list_material_categories(
        company_id=tenant.company_id,
        access_token=tenant.user.access_token,
        status_filter="active",
    )
    units = await supabase.list_material_units(
        company_id=tenant.company_id,
        access_token=tenant.user.access_token,
        status_filter="active",
    )
    existing_materials = await supabase.list_all_materials_for_company(
        company_id=tenant.company_id,
        access_token=tenant.user.access_token,
        include_purchase_price=False,
        status_filter="all",
    )

    return parse_and_preview_materials_xlsx(
        file_name=file.filename or "import.xlsx",
        file_bytes=raw_bytes,
        categories=categories,
        units=units,
        existing_materials=existing_materials,
    )


_company_import_locks: dict[tuple[asyncio.AbstractEventLoop, UUID], asyncio.Lock] = {}


def _get_company_import_lock(company_id: UUID) -> asyncio.Lock:
    loop = asyncio.get_running_loop()
    for key_loop, _cid in [k for k in _company_import_locks if k[0].is_closed()]:
        _company_import_locks.pop((key_loop, _cid), None)
    key = (loop, company_id)
    lock = _company_import_locks.get(key)
    if lock is None:
        lock = asyncio.Lock()
        _company_import_locks[key] = lock
    return lock


@router.post(
    "/import/confirm",
    response_model=MaterialImportConfirmResponse,
    summary="Persist validated Excel import rows transactionally (owner/admin only)",
)
async def confirm_materials_import(
    payload: MaterialImportConfirmRequest,
    tenant: TenantContext = Depends(require_company_admin),
    supabase: SupabaseRestClient = Depends(get_supabase_rest_client),
) -> MaterialImportConfirmResponse:
    async with _get_company_import_lock(tenant.company_id):
        return await _confirm_materials_import_locked(payload, tenant, supabase)


async def _confirm_materials_import_locked(
    payload: MaterialImportConfirmRequest,
    tenant: TenantContext,
    supabase: SupabaseRestClient,
) -> MaterialImportConfirmResponse:
    categories = await supabase.list_material_categories(
        company_id=tenant.company_id,
        access_token=tenant.user.access_token,
        status_filter="active",
    )
    units = await supabase.list_material_units(
        company_id=tenant.company_id,
        access_token=tenant.user.access_token,
        status_filter="active",
    )
    existing_materials = await supabase.list_all_materials_for_company(
        company_id=tenant.company_id,
        access_token=tenant.user.access_token,
        include_purchase_price=False,
        status_filter="all",
    )

    valid_cat_ids = {str(c["id"]) for c in categories}
    valid_unit_ids = {str(u["id"]) for u in units}
    existing_codes = {
        str(m["material_code"]).strip().lower()
        for m in existing_materials
        if m.get("material_code")
    }
    existing_idents = {
        normalize_identity_key(
            str(m["name"]),
            m.get("brand"),
            m.get("model_number"),
        )
        for m in existing_materials
    }

    seen_codes: set[str] = set()
    seen_idents: set[tuple[str, str, str]] = set()
    rows_to_insert: list[dict[str, Any]] = []
    skipped_duplicate_count = 0

    for row in payload.rows:
        if row.category_id is not None and str(row.category_id) not in valid_cat_ids:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail=f"Row {row.row_number}: category_id does not belong to active company categories.",
            )
        if row.unit_id is not None and str(row.unit_id) not in valid_unit_ids:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail=f"Row {row.row_number}: unit_id does not belong to active company units.",
            )

        code_key = row.material_code.strip().lower() if row.material_code else None
        ident = normalize_identity_key(row.name, row.brand, row.model_number)

        if (code_key and code_key in seen_codes) or ident in seen_idents:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail=f"Row {row.row_number}: duplicate item within import payload.",
            )

        is_existing_dup = (
            (code_key is not None and code_key in existing_codes)
            or ident in existing_idents
        )
        if is_existing_dup:
            if not payload.skip_duplicates:
                raise HTTPException(
                    status_code=status.HTTP_409_CONFLICT,
                    detail=f"Row {row.row_number} ('{row.name}') matches an existing material. Existing prices cannot be overwritten.",
                )
            skipped_duplicate_count += 1
            seen_idents.add(ident)
            if code_key:
                seen_codes.add(code_key)
            continue

        seen_idents.add(ident)
        if code_key:
            seen_codes.add(code_key)

        rows_to_insert.append(
            {
                "category_id": str(row.category_id) if row.category_id else None,
                "unit_id": str(row.unit_id) if row.unit_id else None,
                "name": row.name.strip(),
                "material_code": row.material_code.strip() if row.material_code else None,
                "brand": row.brand.strip() if row.brand else None,
                "model_number": row.model_number.strip() if row.model_number else None,
                "specifications": row.specifications.strip() if row.specifications else None,
                "description": row.description.strip() if row.description else None,
                "purchase_price": str(row.purchase_price) if row.purchase_price is not None else None,
                "selling_price": str(row.selling_price),
                "gst_rate": str(row.gst_rate),
                "hsn_code": row.hsn_code.strip() if row.hsn_code else None,
            }
        )

    if not rows_to_insert:
        return MaterialImportConfirmResponse(
            inserted_count=0,
            skipped_duplicate_count=skipped_duplicate_count,
        )

    rpc_result = await supabase.import_materials_batch(
        company_id=tenant.company_id,
        rows=rows_to_insert,
        access_token=tenant.user.access_token,
    )
    return MaterialImportConfirmResponse(
        inserted_count=int(rpc_result.get("inserted_count", len(rows_to_insert))),
        skipped_duplicate_count=skipped_duplicate_count,
    )


@router.get(
    "/export",
    summary="Export permitted company materials to .xlsx (owner/admin/estimator)",
)
async def export_materials(
    status_filter: MaterialStatusFilter = Query(default="active", alias="status"),
    tenant: TenantContext = Depends(require_material_editor),
    supabase: SupabaseRestClient = Depends(get_supabase_rest_client),
) -> Response:
    include_cost = _is_cost_privileged(tenant.role)
    rows = await supabase.list_all_materials_for_company(
        company_id=tenant.company_id,
        access_token=tenant.user.access_token,
        include_purchase_price=include_cost,
        status_filter=status_filter,
    )
    serialized = [
        _serialize_material(r, include_purchase_price=include_cost).model_dump()
        for r in rows
    ]
    workbook_bytes = build_materials_export_bytes(
        serialized,
        include_purchase_price=include_cost,
    )
    return Response(
        content=workbook_bytes,
        media_type=XLSX_MEDIA_TYPE,
        headers={
            "Content-Disposition": 'attachment; filename="wirequote-materials-export.xlsx"'
        },
    )


# =============================================================================
# Materials Catalogue CRUD & Archive/Restore
# =============================================================================


@router.get(
    "",
    response_model=MaterialListResponse,
    summary="List company materials with search, filtering, sorting, and pagination",
)
async def list_materials(
    page: int = Query(default=1, ge=1, le=1000),
    page_size: int = Query(default=20, ge=1, le=100),
    search: str | None = Query(default=None, max_length=120),
    category_id: UUID | None = Query(default=None),
    brand: str | None = Query(default=None, max_length=100),
    status_filter: MaterialStatusFilter = Query(default="active", alias="status"),
    sort_by: MaterialSortField = Query(default="name"),
    sort_dir: SortDirection = Query(default="asc"),
    tenant: TenantContext = Depends(get_tenant_context),
    supabase: SupabaseRestClient = Depends(get_supabase_rest_client),
) -> MaterialListResponse:
    include_cost = _is_cost_privileged(tenant.role)
    rows, total = await supabase.list_materials(
        company_id=tenant.company_id,
        access_token=tenant.user.access_token,
        page=page,
        page_size=page_size,
        search=search,
        category_id=category_id,
        brand=brand,
        status_filter=status_filter,
        sort_by=sort_by,
        sort_dir=sort_dir,
        include_purchase_price=include_cost,
    )
    brands = await supabase.list_material_brands(
        company_id=tenant.company_id,
        access_token=tenant.user.access_token,
    )
    total_pages = math.ceil(total / page_size) if total > 0 else 0
    return MaterialListResponse(
        items=[_serialize_material(r, include_purchase_price=include_cost) for r in rows],
        total=total,
        page=page,
        page_size=page_size,
        total_pages=total_pages,
        available_brands=brands,
    )


@router.post(
    "",
    response_model=MaterialResponseItem,
    status_code=status.HTTP_201_CREATED,
    summary="Create a company material (role-restricted purchase_price)",
)
async def create_material(
    payload: MaterialCreateRequest,
    tenant: TenantContext = Depends(require_material_editor),
    supabase: SupabaseRestClient = Depends(get_supabase_rest_client),
) -> MaterialResponseItem:
    _reject_estimator_cost_mutation(tenant.role, payload.model_fields_set)
    include_cost = _is_cost_privileged(tenant.role)

    insert_payload: dict[str, Any] = {
        "company_id": str(tenant.company_id),
        "category_id": str(payload.category_id) if payload.category_id else None,
        "unit_id": str(payload.unit_id) if payload.unit_id else None,
        "name": payload.name,
        "material_code": payload.material_code,
        "brand": payload.brand,
        "model_number": payload.model_number,
        "specifications": payload.specifications,
        "description": payload.description,
        "selling_price": str(payload.selling_price),
        "gst_rate": str(payload.gst_rate),
        "hsn_code": payload.hsn_code,
        "created_by": str(tenant.user.user_id),
    }

    created = await supabase.create_material(
        payload=insert_payload,
        access_token=tenant.user.access_token,
        purchase_price=(
            str(payload.purchase_price)
            if include_cost and payload.purchase_price is not None
            else None
        ),
        include_purchase_price=include_cost,
    )
    return _serialize_material(created, include_purchase_price=include_cost)


@router.get(
    "/{material_id}",
    response_model=MaterialResponseItem,
    summary="Retrieve single company material details",
)
async def get_material(
    material_id: UUID,
    tenant: TenantContext = Depends(get_tenant_context),
    supabase: SupabaseRestClient = Depends(get_supabase_rest_client),
) -> MaterialResponseItem:
    include_cost = _is_cost_privileged(tenant.role)
    record = await supabase.get_material(
        company_id=tenant.company_id,
        material_id=material_id,
        access_token=tenant.user.access_token,
        include_purchase_price=include_cost,
    )
    if not record:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Material not found.")
    return _serialize_material(record, include_purchase_price=include_cost)


@router.patch(
    "/{material_id}",
    response_model=MaterialResponseItem,
    summary="Update a company material (purchase_price restricted to owner/admin)",
)
async def update_material(
    material_id: UUID,
    payload: MaterialUpdateRequest,
    tenant: TenantContext = Depends(require_material_editor),
    supabase: SupabaseRestClient = Depends(get_supabase_rest_client),
) -> MaterialResponseItem:
    _reject_estimator_cost_mutation(tenant.role, payload.model_fields_set)
    include_cost = _is_cost_privileged(tenant.role)
    updates = payload.model_dump(exclude_unset=True)
    cost_touched = "purchase_price" in updates
    purchase_price_val = updates.pop("purchase_price", None)

    if not updates and not cost_touched:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="No material fields provided to update.",
        )

    serialized_updates: dict[str, Any] = {}
    for key, val in updates.items():
        if isinstance(val, UUID):
            serialized_updates[key] = str(val)
        elif hasattr(val, "quantize"):
            serialized_updates[key] = str(val)
        else:
            serialized_updates[key] = val

    updated = await supabase.update_material(
        company_id=tenant.company_id,
        material_id=material_id,
        user_id=tenant.user.user_id,
        updates=serialized_updates,
        access_token=tenant.user.access_token,
        update_purchase_price=cost_touched and include_cost,
        purchase_price=(
            str(purchase_price_val) if purchase_price_val is not None else None
        ),
        include_purchase_price=include_cost,
    )
    if not updated:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Material not found.")
    return _serialize_material(updated, include_purchase_price=include_cost)


@router.post(
    "/{material_id}/archive",
    response_model=MaterialAdminResponse,
    summary="Archive a material (owner/admin only)",
)
async def archive_material(
    material_id: UUID,
    tenant: TenantContext = Depends(require_company_admin),
    supabase: SupabaseRestClient = Depends(get_supabase_rest_client),
) -> MaterialAdminResponse:
    updated = await supabase.update_material(
        company_id=tenant.company_id,
        material_id=material_id,
        user_id=tenant.user.user_id,
        updates={"is_active": False},
        access_token=tenant.user.access_token,
        include_purchase_price=True,
    )
    if not updated:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Material not found.")
    return _serialize_material(updated, include_purchase_price=True)  # type: ignore[return-value]


@router.post(
    "/{material_id}/restore",
    response_model=MaterialAdminResponse,
    summary="Restore an archived material (owner/admin only)",
)
async def restore_material(
    material_id: UUID,
    tenant: TenantContext = Depends(require_company_admin),
    supabase: SupabaseRestClient = Depends(get_supabase_rest_client),
) -> MaterialAdminResponse:
    updated = await supabase.update_material(
        company_id=tenant.company_id,
        material_id=material_id,
        user_id=tenant.user.user_id,
        updates={"is_active": True},
        access_token=tenant.user.access_token,
        include_purchase_price=True,
    )
    if not updated:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Material not found.")
    return _serialize_material(updated, include_purchase_price=True)  # type: ignore[return-value]
