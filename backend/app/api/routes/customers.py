"""Multi-tenant customer management endpoints."""

import math
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, status

from app.core.tenant import (
    TenantContext,
    get_tenant_context,
    require_company_admin,
    require_customer_editor,
)
from app.schemas.customer import (
    CustomerCreateRequest,
    CustomerListResponse,
    CustomerResponse,
    CustomerSortField,
    CustomerStatusFilter,
    CustomerType,
    CustomerUpdateRequest,
    SortDirection,
)
from app.services.supabase_rest import SupabaseRestClient, get_supabase_rest_client

router = APIRouter(prefix="/customers", tags=["customers"])


@router.get(
    "",
    response_model=CustomerListResponse,
    summary="List customers for active company with search, filtering, and pagination",
)
async def list_customers(
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
    search: str | None = Query(default=None, max_length=100),
    status_filter: CustomerStatusFilter = Query(default="active", alias="status"),
    customer_type: CustomerType | None = Query(default=None),
    sort_by: CustomerSortField = Query(default="name"),
    sort_dir: SortDirection = Query(default="asc"),
    tenant: TenantContext = Depends(get_tenant_context),
    supabase: SupabaseRestClient = Depends(get_supabase_rest_client),
) -> CustomerListResponse:
    """List customers scoped strictly to the active verified company."""
    items, total = await supabase.list_customers(
        company_id=tenant.company_id,
        access_token=tenant.user.access_token,
        page=page,
        page_size=page_size,
        search=search,
        status_filter=status_filter,
        customer_type=customer_type,
        sort_by=sort_by,
        sort_dir=sort_dir,
    )
    total_pages = math.ceil(total / page_size) if total > 0 else 0
    return CustomerListResponse(
        items=[CustomerResponse.model_validate(row) for row in items],
        total=total,
        page=page,
        page_size=page_size,
        total_pages=total_pages,
    )


@router.post(
    "",
    response_model=CustomerResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Create a customer in the active company",
)
async def create_customer(
    payload: CustomerCreateRequest,
    tenant: TenantContext = Depends(require_customer_editor),
    supabase: SupabaseRestClient = Depends(get_supabase_rest_client),
) -> CustomerResponse:
    """Create a customer deriving company_id and created_by from verified context."""
    db_payload = {
        **payload.model_dump(),
        "company_id": str(tenant.company_id),
        "created_by": str(tenant.user.user_id),
        "is_active": True,
    }
    created = await supabase.create_customer(
        payload=db_payload,
        access_token=tenant.user.access_token,
    )
    return CustomerResponse.model_validate(created)


@router.get(
    "/{customer_id}",
    response_model=CustomerResponse,
    summary="Get customer details in the active company",
)
async def get_customer(
    customer_id: UUID,
    tenant: TenantContext = Depends(get_tenant_context),
    supabase: SupabaseRestClient = Depends(get_supabase_rest_client),
) -> CustomerResponse:
    """Return a single customer belonging to the active verified company."""
    customer = await supabase.get_customer(
        company_id=tenant.company_id,
        customer_id=customer_id,
        access_token=tenant.user.access_token,
    )
    if not customer:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Customer not found.",
        )
    return CustomerResponse.model_validate(customer)


@router.patch(
    "/{customer_id}",
    response_model=CustomerResponse,
    summary="Update customer details in the active company",
)
async def update_customer(
    customer_id: UUID,
    payload: CustomerUpdateRequest,
    tenant: TenantContext = Depends(require_customer_editor),
    supabase: SupabaseRestClient = Depends(get_supabase_rest_client),
) -> CustomerResponse:
    """Update a customer (owner, admin, and estimator)."""
    updates = payload.model_dump(exclude_unset=True)
    if not updates:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="No fields provided to update.",
        )

    updated = await supabase.update_customer(
        company_id=tenant.company_id,
        customer_id=customer_id,
        updates=updates,
        access_token=tenant.user.access_token,
    )
    if not updated:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Customer not found.",
        )
    return CustomerResponse.model_validate(updated)


@router.post(
    "/{customer_id}/archive",
    response_model=CustomerResponse,
    summary="Archive a customer (owner/admin only)",
)
async def archive_customer(
    customer_id: UUID,
    tenant: TenantContext = Depends(require_company_admin),
    supabase: SupabaseRestClient = Depends(get_supabase_rest_client),
) -> CustomerResponse:
    """Archive a customer by setting is_active=False (owner/admin only)."""
    updated = await supabase.update_customer(
        company_id=tenant.company_id,
        customer_id=customer_id,
        updates={"is_active": False},
        access_token=tenant.user.access_token,
    )
    if not updated:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Customer not found.",
        )
    return CustomerResponse.model_validate(updated)


@router.post(
    "/{customer_id}/restore",
    response_model=CustomerResponse,
    summary="Restore an archived customer (owner/admin only)",
)
async def restore_customer(
    customer_id: UUID,
    tenant: TenantContext = Depends(require_company_admin),
    supabase: SupabaseRestClient = Depends(get_supabase_rest_client),
) -> CustomerResponse:
    """Restore an archived customer by setting is_active=True (owner/admin only)."""
    updated = await supabase.update_customer(
        company_id=tenant.company_id,
        customer_id=customer_id,
        updates={"is_active": True},
        access_token=tenant.user.access_token,
    )
    if not updated:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Customer not found.",
        )
    return CustomerResponse.model_validate(updated)
