"""Multi-tenant context resolution and role-based access control dependencies."""

from typing import Callable
from uuid import UUID

from fastapi import Depends, Header, HTTPException, status
from pydantic import BaseModel

from app.core.security import AuthenticatedUser, get_current_user
from app.services.supabase_rest import SupabaseRestClient, get_supabase_rest_client


class TenantContext(BaseModel):
    """Verified active tenant membership for the current request."""

    user: AuthenticatedUser
    company_id: UUID
    role: str


async def get_tenant_context(
    current_user: AuthenticatedUser = Depends(get_current_user),
    x_company_id: str | None = Header(default=None, alias="X-Company-ID"),
    supabase: SupabaseRestClient = Depends(get_supabase_rest_client),
) -> TenantContext:
    """Resolve and verify active company membership for the authenticated caller."""
    if x_company_id is not None and x_company_id.strip():
        try:
            company_id = UUID(x_company_id.strip())
        except ValueError as exc:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Invalid X-Company-ID header format.",
            ) from exc

        membership = await supabase.get_membership(
            company_id=company_id,
            user_id=current_user.user_id,
            access_token=current_user.access_token,
        )
        if not membership:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="You do not have access to the requested company.",
            )

        return TenantContext(
            user=current_user,
            company_id=company_id,
            role=str(membership["role"]),
        )

    memberships = await supabase.list_user_memberships(
        user_id=current_user.user_id,
        access_token=current_user.access_token,
    )
    if not memberships:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="No active company membership found.",
        )
    if len(memberships) > 1:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="X-Company-ID header is required when belonging to multiple companies.",
        )

    only_membership = memberships[0]
    return TenantContext(
        user=current_user,
        company_id=UUID(str(only_membership["company_id"])),
        role=str(only_membership["role"]),
    )


def require_company_roles(*allowed_roles: str) -> Callable[..., TenantContext]:
    """Build a FastAPI dependency requiring one of the specified company roles."""
    allowed = set(allowed_roles)

    def _role_guard(
        tenant: TenantContext = Depends(get_tenant_context),
    ) -> TenantContext:
        if tenant.role not in allowed:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Insufficient company permissions for this action.",
            )
        return tenant

    return _role_guard


require_company_admin = require_company_roles("owner", "admin")
require_customer_editor = require_company_roles("owner", "admin", "estimator")
require_material_editor = require_company_roles("owner", "admin", "estimator")
require_service_editor = require_company_roles("owner", "admin", "estimator")
require_quotation_editor = require_company_roles("owner", "admin", "estimator")
