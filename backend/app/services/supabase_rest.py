"""User-JWT-forwarded client for Supabase PostgREST and RPC operations."""

from typing import Any
from uuid import UUID

import httpx2
from fastapi import Depends, HTTPException, status

from app.core.config import Settings, get_settings


class SupabaseRestClient:
    """Calls Supabase REST and RPC endpoints using the caller's verified JWT."""

    def __init__(self, settings: Settings) -> None:
        self._base_url = settings.normalized_supabase_url
        self._publishable_key = (
            settings.supabase_publishable_key.strip()
            if settings.supabase_publishable_key
            else None
        )

    def _ensure_configured(self) -> tuple[str, str]:
        if not self._base_url or not self._publishable_key:
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail="Supabase service is not configured.",
            )
        return self._base_url, self._publishable_key

    def _headers(self, access_token: str, extra: dict[str, str] | None = None) -> dict[str, str]:
        _, publishable_key = self._ensure_configured()
        headers = {
            "apikey": publishable_key,
            "Authorization": f"Bearer {access_token}",
            "Accept": "application/json",
            "Content-Type": "application/json",
        }
        if extra:
            headers.update(extra)
        return headers

    async def _request(
        self,
        method: str,
        path: str,
        access_token: str,
        *,
        params: dict[str, str] | None = None,
        json_body: dict[str, Any] | None = None,
        extra_headers: dict[str, str] | None = None,
    ) -> Any:
        base_url, _ = self._ensure_configured()
        url = f"{base_url}/rest/v1{path}"

        try:
            async with httpx2.AsyncClient(timeout=10.0) as client:
                response = await client.request(
                    method=method,
                    url=url,
                    headers=self._headers(access_token, extra_headers),
                    params=params,
                    json=json_body,
                )
        except httpx2.HTTPError as exc:
            raise HTTPException(
                status_code=status.HTTP_502_BAD_GATEWAY,
                detail="Unable to reach database service.",
            ) from exc

        if response.status_code >= 400:
            self._raise_mapped_error(response)

        if not response.content:
            return None
        return response.json()

    @staticmethod
    def _raise_mapped_error(response: httpx2.Response) -> None:
        code = None
        message = "Database request failed."
        try:
            payload = response.json()
            if isinstance(payload, dict):
                code = payload.get("code")
                if isinstance(payload.get("message"), str) and payload["message"]:
                    message = payload["message"]
        except ValueError:
            pass

        if response.status_code == status.HTTP_401_UNAUTHORIZED:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Authentication rejected by database policy.",
                headers={"WWW-Authenticate": "Bearer"},
            )
        if response.status_code == status.HTTP_403_FORBIDDEN or code == "42501":
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="You do not have permission to perform this action.",
            )
        if code in {"22023", "23514"}:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail=message,
            )
        if code == "23505":
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="A conflicting record already exists.",
            )
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="Upstream database request failed.",
        )

    async def get_profile(
        self,
        user_id: UUID,
        access_token: str,
    ) -> dict[str, Any] | None:
        rows = await self._request(
            "GET",
            "/profiles",
            access_token,
            params={
                "id": f"eq.{user_id}",
                "select": "id,email,full_name,created_at,updated_at",
                "limit": "1",
            },
        )
        if isinstance(rows, list) and rows:
            return rows[0]
        return None

    async def list_user_memberships(
        self,
        user_id: UUID,
        access_token: str,
    ) -> list[dict[str, Any]]:
        rows = await self._request(
            "GET",
            "/company_members",
            access_token,
            params={
                "user_id": f"eq.{user_id}",
                "is_active": "eq.true",
                "select": (
                    "id,company_id,role,is_active,created_at,"
                    "companies(id,name,slug,email,phone,address,website,"
                    "tax_id,currency_code,default_tax_rate,quote_prefix,"
                    "terms_and_conditions,logo_path,created_by,created_at,updated_at)"
                ),
                "order": "created_at.asc",
            },
        )
        return rows if isinstance(rows, list) else []

    async def get_membership(
        self,
        company_id: UUID,
        user_id: UUID,
        access_token: str,
    ) -> dict[str, Any] | None:
        rows = await self._request(
            "GET",
            "/company_members",
            access_token,
            params={
                "company_id": f"eq.{company_id}",
                "user_id": f"eq.{user_id}",
                "is_active": "eq.true",
                "select": "id,company_id,user_id,role,is_active",
                "limit": "1",
            },
        )
        if isinstance(rows, list) and rows:
            return rows[0]
        return None

    async def create_company_with_owner(
        self,
        payload: dict[str, Any],
        access_token: str,
    ) -> dict[str, Any]:
        result = await self._request(
            "POST",
            "/rpc/create_company_with_owner",
            access_token,
            json_body=payload,
        )
        if isinstance(result, list) and result:
            return result[0]
        if isinstance(result, dict):
            return result
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="Unexpected response from company onboarding.",
        )

    async def get_company(
        self,
        company_id: UUID,
        access_token: str,
    ) -> dict[str, Any] | None:
        rows = await self._request(
            "GET",
            "/companies",
            access_token,
            params={
                "id": f"eq.{company_id}",
                "select": (
                    "id,name,slug,email,phone,address,website,tax_id,"
                    "currency_code,default_tax_rate,quote_prefix,"
                    "terms_and_conditions,logo_path,created_by,created_at,updated_at"
                ),
                "limit": "1",
            },
        )
        if isinstance(rows, list) and rows:
            return rows[0]
        return None

    async def update_company(
        self,
        company_id: UUID,
        updates: dict[str, Any],
        access_token: str,
    ) -> dict[str, Any]:
        rows = await self._request(
            "PATCH",
            "/companies",
            access_token,
            params={"id": f"eq.{company_id}"},
            json_body=updates,
            extra_headers={"Prefer": "return=representation"},
        )
        if isinstance(rows, list) and rows:
            return rows[0]
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Unable to update company profile.",
        )


def get_supabase_rest_client(
    settings: Settings = Depends(get_settings),
) -> SupabaseRestClient:
    """Dependency returning a user-JWT-forwarded Supabase REST client."""
    return SupabaseRestClient(settings=settings)
