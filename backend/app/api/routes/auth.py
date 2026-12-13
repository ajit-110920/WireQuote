"""Authenticated user identity and membership routes."""

import asyncio

from fastapi import APIRouter, Depends

from app.core.security import AuthenticatedUser, get_current_user
from app.schemas.tenant import (
    AuthMeResponse,
    CompanyMembershipResponse,
    CompanyResponse,
    ProfileResponse,
)
from app.services.supabase_rest import SupabaseRestClient, get_supabase_rest_client

router = APIRouter(prefix="/auth", tags=["auth"])


@router.get("/me", response_model=AuthMeResponse, summary="Get authenticated user details")
async def read_current_user_details(
    current_user: AuthenticatedUser = Depends(get_current_user),
    supabase: SupabaseRestClient = Depends(get_supabase_rest_client),
) -> AuthMeResponse:
    """Return verified user identity, profile, and active company memberships."""
    profile_data, raw_memberships = await asyncio.gather(
        supabase.get_profile(
            user_id=current_user.user_id,
            access_token=current_user.access_token,
        ),
        supabase.list_user_memberships(
            user_id=current_user.user_id,
            access_token=current_user.access_token,
        ),
    )

    memberships: list[CompanyMembershipResponse] = []
    for item in raw_memberships:
        company_data = item.get("companies")
        company = (
            CompanyResponse.model_validate(
                {**company_data, "current_role": item.get("role")}
            )
            if isinstance(company_data, dict)
            else None
        )
        memberships.append(
            CompanyMembershipResponse(
                id=item["id"],
                company_id=item["company_id"],
                role=item["role"],
                is_active=item["is_active"],
                company=company,
            )
        )

    profile = ProfileResponse.model_validate(profile_data) if profile_data else None
    resolved_email = profile.email if profile and profile.email else current_user.email

    return AuthMeResponse(
        user_id=current_user.user_id,
        email=resolved_email,
        role=current_user.role,
        profile=profile,
        memberships=memberships,
    )
