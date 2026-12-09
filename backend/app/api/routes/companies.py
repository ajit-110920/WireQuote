"""Multi-tenant company onboarding and profile management routes."""

from fastapi import APIRouter, Depends, HTTPException, status

from app.core.security import AuthenticatedUser, get_current_user
from app.core.tenant import TenantContext, get_tenant_context, require_company_admin
from app.schemas.tenant import (
    CompanyCreateRequest,
    CompanyResponse,
    CompanyUpdateRequest,
)
from app.services.supabase_rest import SupabaseRestClient, get_supabase_rest_client

router = APIRouter(prefix="/companies", tags=["companies"])


@router.post(
    "",
    response_model=CompanyResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Create a new company and assign caller as owner",
)
async def create_company(
    payload: CompanyCreateRequest,
    current_user: AuthenticatedUser = Depends(get_current_user),
    supabase: SupabaseRestClient = Depends(get_supabase_rest_client),
) -> CompanyResponse:
    """Atomically onboard a new company with the authenticated caller as owner."""
    rpc_payload = {
        "p_name": payload.name,
        "p_email": payload.email,
        "p_phone": payload.phone,
        "p_address": payload.address,
        "p_website": payload.website,
        "p_tax_id": payload.tax_id,
        "p_currency_code": payload.currency_code,
        "p_default_tax_rate": payload.default_tax_rate,
        "p_quote_prefix": payload.quote_prefix,
        "p_terms_and_conditions": payload.terms_and_conditions,
    }
    company_data = await supabase.create_company_with_owner(
        payload=rpc_payload,
        access_token=current_user.access_token,
    )
    return CompanyResponse.model_validate({**company_data, "current_role": "owner"})


@router.get(
    "/current",
    response_model=CompanyResponse,
    summary="Get active tenant company profile",
)
async def get_current_company(
    tenant: TenantContext = Depends(get_tenant_context),
    supabase: SupabaseRestClient = Depends(get_supabase_rest_client),
) -> CompanyResponse:
    """Return the active company profile for the verified tenant context."""
    company_data = await supabase.get_company(
        company_id=tenant.company_id,
        access_token=tenant.user.access_token,
    )
    if not company_data:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Company not found.",
        )
    return CompanyResponse.model_validate({**company_data, "current_role": tenant.role})


@router.patch(
    "/current",
    response_model=CompanyResponse,
    summary="Update active tenant company profile",
)
async def update_current_company(
    payload: CompanyUpdateRequest,
    tenant: TenantContext = Depends(require_company_admin),
    supabase: SupabaseRestClient = Depends(get_supabase_rest_client),
) -> CompanyResponse:
    """Update profile settings for the active company (owner/admin only)."""
    updates = payload.model_dump(exclude_unset=True)
    if not updates:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="No fields provided to update.",
        )

    if "logo_path" in updates and updates["logo_path"] is not None:
        cleaned_logo_path = updates["logo_path"].strip()
        if cleaned_logo_path == "":
            updates["logo_path"] = None
        else:
            expected_prefix = f"{tenant.company_id}/logo/"
            if ".." in cleaned_logo_path or not cleaned_logo_path.startswith(expected_prefix):
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail="logo_path must reside inside the active company's logo directory.",
                )
            updates["logo_path"] = cleaned_logo_path

    updated_company = await supabase.update_company(
        company_id=tenant.company_id,
        updates=updates,
        access_token=tenant.user.access_token,
    )
    return CompanyResponse.model_validate(
        {**updated_company, "current_role": tenant.role}
    )
