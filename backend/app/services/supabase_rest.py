"""User-JWT-forwarded client for Supabase PostgREST and RPC operations."""

import asyncio
import re
from typing import Any
from uuid import UUID
from weakref import WeakKeyDictionary

import httpx2
from fastapi import Depends, HTTPException, status

from app.core.config import Settings, get_settings

CUSTOMER_SELECT_COLUMNS = (
    "id,company_id,customer_type,name,business_name,contact_person,"
    "email,phone,alternate_phone,billing_address,site_address,city,state,"
    "postal_code,country,tax_id,notes,is_active,created_by,created_at,updated_at"
)


def sanitize_postgrest_search(raw_search: str) -> str:
    """Strip PostgREST filter delimiters and escape LIKE wildcards safely."""
    stripped = re.sub(r'[(),*"\\]', " ", raw_search.strip())
    collapsed = re.sub(r"\s+", " ", stripped).strip()[:100]
    if not collapsed:
        return ""
    return collapsed.replace("%", r"\%").replace("_", r"\_")


def _parse_total_from_content_range(
    content_range: str | None,
    fallback_count: int,
) -> int:
    if not content_range or "/" not in content_range:
        return fallback_count
    total_part = content_range.rsplit("/", 1)[-1].strip()
    if total_part.isdigit():
        return int(total_part)
    return fallback_count


class SupabaseRestClient:
    """Calls Supabase REST and RPC endpoints using the caller's verified JWT."""

    _loop_clients: WeakKeyDictionary[asyncio.AbstractEventLoop, httpx2.AsyncClient] = (
        WeakKeyDictionary()
    )

    def __init__(self, settings: Settings) -> None:
        self._base_url = settings.normalized_supabase_url
        self._publishable_key = (
            settings.supabase_publishable_key.strip()
            if settings.supabase_publishable_key
            else None
        )

    @classmethod
    def _get_shared_client(cls) -> httpx2.AsyncClient:
        loop = asyncio.get_running_loop()
        client = cls._loop_clients.get(loop)
        if client is None or client.is_closed:
            client = httpx2.AsyncClient(
                timeout=httpx2.Timeout(45.0, connect=30.0),
                transport=httpx2.AsyncHTTPTransport(retries=2),
            )
            cls._loop_clients[loop] = client
        return client

    @classmethod
    async def _discard_shared_client(cls) -> None:
        loop = asyncio.get_running_loop()
        client = cls._loop_clients.pop(loop, None)
        if client is not None and not client.is_closed:
            await client.aclose()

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

    async def _request_with_headers(
        self,
        method: str,
        path: str,
        access_token: str,
        *,
        params: dict[str, str] | None = None,
        json_body: dict[str, Any] | None = None,
        extra_headers: dict[str, str] | None = None,
    ) -> tuple[Any, httpx2.Headers]:
        base_url, _ = self._ensure_configured()
        url = f"{base_url}/rest/v1{path}"
        max_attempts = 3 if method.upper() == "GET" else 1
        response: httpx2.Response | None = None

        for attempt in range(max_attempts):
            client = self._get_shared_client()
            try:
                response = await client.request(
                    method=method,
                    url=url,
                    headers=self._headers(access_token, extra_headers),
                    params=params,
                    json=json_body,
                )
                client.cookies.clear()
                break
            except httpx2.HTTPError as exc:
                await self._discard_shared_client()
                if attempt + 1 >= max_attempts:
                    raise HTTPException(
                        status_code=status.HTTP_502_BAD_GATEWAY,
                        detail="Unable to reach database service.",
                    ) from exc
                await asyncio.sleep(0.5 * (attempt + 1))

        assert response is not None

        if response.status_code >= 400:
            self._raise_mapped_error(response)

        if not response.content:
            return None, response.headers
        return response.json(), response.headers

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
        data, _ = await self._request_with_headers(
            method,
            path,
            access_token,
            params=params,
            json_body=json_body,
            extra_headers=extra_headers,
        )
        return data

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

    async def list_customers(
        self,
        company_id: UUID,
        access_token: str,
        *,
        page: int = 1,
        page_size: int = 20,
        search: str | None = None,
        status_filter: str = "active",
        customer_type: str | None = None,
        sort_by: str = "name",
        sort_dir: str = "asc",
    ) -> tuple[list[dict[str, Any]], int]:
        params: dict[str, str] = {
            "company_id": f"eq.{company_id}",
            "select": CUSTOMER_SELECT_COLUMNS,
            "limit": str(page_size),
            "offset": str((page - 1) * page_size),
            "order": f"{sort_by}.{sort_dir},id.asc",
        }
        if status_filter == "active":
            params["is_active"] = "eq.true"
        elif status_filter == "archived":
            params["is_active"] = "eq.false"

        if customer_type in {"individual", "business"}:
            params["customer_type"] = f"eq.{customer_type}"

        if search:
            safe_term = sanitize_postgrest_search(search)
            if safe_term:
                params["or"] = (
                    f"(name.ilike.*{safe_term}*,"
                    f"business_name.ilike.*{safe_term}*,"
                    f"email.ilike.*{safe_term}*,"
                    f"phone.ilike.*{safe_term}*)"
                )

        rows, headers = await self._request_with_headers(
            "GET",
            "/customers",
            access_token,
            params=params,
            extra_headers={"Prefer": "count=exact"},
        )
        items = rows if isinstance(rows, list) else []
        total = _parse_total_from_content_range(
            headers.get("content-range"),
            len(items),
        )
        return items, total

    async def get_customer(
        self,
        company_id: UUID,
        customer_id: UUID,
        access_token: str,
    ) -> dict[str, Any] | None:
        rows = await self._request(
            "GET",
            "/customers",
            access_token,
            params={
                "id": f"eq.{customer_id}",
                "company_id": f"eq.{company_id}",
                "select": CUSTOMER_SELECT_COLUMNS,
                "limit": "1",
            },
        )
        if isinstance(rows, list) and rows:
            return rows[0]
        return None

    async def create_customer(
        self,
        payload: dict[str, Any],
        access_token: str,
    ) -> dict[str, Any]:
        rows = await self._request(
            "POST",
            "/customers",
            access_token,
            json_body=payload,
            extra_headers={"Prefer": "return=representation"},
        )
        if isinstance(rows, list) and rows:
            return rows[0]
        if isinstance(rows, dict):
            return rows
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="Unexpected response while creating customer.",
        )

    async def update_customer(
        self,
        company_id: UUID,
        customer_id: UUID,
        updates: dict[str, Any],
        access_token: str,
    ) -> dict[str, Any] | None:
        rows = await self._request(
            "PATCH",
            "/customers",
            access_token,
            params={
                "id": f"eq.{customer_id}",
                "company_id": f"eq.{company_id}",
            },
            json_body=updates,
            extra_headers={"Prefer": "return=representation"},
        )
        if isinstance(rows, list) and rows:
            return rows[0]
        return None


def get_supabase_rest_client(
    settings: Settings = Depends(get_settings),
) -> SupabaseRestClient:
    """Dependency returning a user-JWT-forwarded Supabase REST client."""
    return SupabaseRestClient(settings=settings)
