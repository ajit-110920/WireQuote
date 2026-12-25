"""User-JWT-forwarded client for Supabase PostgREST and RPC operations."""

import asyncio
from http.cookiejar import CookieJar
import re
from typing import Any
from urllib.parse import quote
from uuid import UUID
from weakref import WeakKeyDictionary

import httpx2
from fastapi import Depends, HTTPException, status

from app.core.config import Settings, get_settings


class _NullCookieJar(CookieJar):
    """Cookie jar that discards all cookies so pooled clients stay tenant-isolated."""

    def set_cookie(self, cookie: Any) -> None:  # noqa: ARG002
        return

    def extract_cookies(self, response: Any, request: Any) -> None:  # noqa: ARG002
        return

    def add_cookie_header(self, request: Any) -> None:  # noqa: ARG002
        return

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
                cookies=_NullCookieJar(),
                follow_redirects=False,
            )
            cls._loop_clients[loop] = client
        return client

    @classmethod
    async def aclose_all(cls) -> None:
        """Close pooled HTTP clients bound to the current loop and prune closed loops."""
        current_loop = asyncio.get_running_loop()
        for loop, client in list(cls._loop_clients.items()):
            if loop.is_closed():
                cls._loop_clients.pop(loop, None)
            elif loop is current_loop:
                cls._loop_clients.pop(loop, None)
                if not client.is_closed:
                    await client.aclose()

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
        if code == "42901":
            raise HTTPException(
                status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                detail=message,
            )
        if code == "40001":
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="This quotation was modified by another session. Reload before saving.",
            )
        if code == "P0002":
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=message,
            )
        if code in {"22023", "22P02", "23514"}:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail=message,
            )
        if code == "23503":
            lower_msg = message.lower()
            fk_detail = (
                message
                if any(word in lower_msg for word in ("customer", "quotation", "section", "material", "service"))
                else "Referenced category or unit does not belong to the active company."
            )
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail=fk_detail,
            )
        if code == "23505":
            lower_msg = message.lower()
            conflict_detail = (
                message
                if any(word in lower_msg for word in ("idempotency", "already been reversed"))
                else "A conflicting record already exists."
            )
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=conflict_detail,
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
                    "tax_id,currency_code,default_tax_rate,quote_prefix,timezone,"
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
                    "currency_code,default_tax_rate,quote_prefix,timezone,"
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

    # ------------------------------------------------------------------
    # Material Categories, Units, Materials & Protected Purchase Costs
    # ------------------------------------------------------------------

    @staticmethod
    def _material_select_clause(include_purchase_price: bool) -> str:
        base = (
            "id,company_id,category_id,unit_id,name,material_code,brand,"
            "model_number,specifications,description,selling_price,gst_rate,"
            "hsn_code,is_active,created_by,created_at,updated_at,"
            "material_categories(id,name),material_units(id,name,symbol)"
        )
        if include_purchase_price:
            return f"{base},material_costs(purchase_price)"
        return base

    async def list_material_categories(
        self,
        company_id: UUID,
        access_token: str,
        *,
        status_filter: str = "active",
    ) -> list[dict[str, Any]]:
        params: dict[str, str] = {
            "company_id": f"eq.{company_id}",
            "select": "id,company_id,name,description,is_active,created_by,created_at,updated_at",
            "order": "name.asc,id.asc",
        }
        if status_filter == "active":
            params["is_active"] = "eq.true"
        elif status_filter == "archived":
            params["is_active"] = "eq.false"
        rows = await self._request("GET", "/material_categories", access_token, params=params)
        return rows if isinstance(rows, list) else []

    async def create_material_category(
        self,
        payload: dict[str, Any],
        access_token: str,
    ) -> dict[str, Any]:
        rows = await self._request(
            "POST",
            "/material_categories",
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
            detail="Unexpected response while creating category.",
        )

    async def update_material_category(
        self,
        company_id: UUID,
        category_id: UUID,
        updates: dict[str, Any],
        access_token: str,
    ) -> dict[str, Any] | None:
        rows = await self._request(
            "PATCH",
            "/material_categories",
            access_token,
            params={"id": f"eq.{category_id}", "company_id": f"eq.{company_id}"},
            json_body=updates,
            extra_headers={"Prefer": "return=representation"},
        )
        if isinstance(rows, list) and rows:
            return rows[0]
        return None

    async def list_material_units(
        self,
        company_id: UUID,
        access_token: str,
        *,
        status_filter: str = "active",
    ) -> list[dict[str, Any]]:
        params: dict[str, str] = {
            "company_id": f"eq.{company_id}",
            "select": "id,company_id,name,symbol,is_active,created_by,created_at,updated_at",
            "order": "name.asc,id.asc",
        }
        if status_filter == "active":
            params["is_active"] = "eq.true"
        elif status_filter == "archived":
            params["is_active"] = "eq.false"
        rows = await self._request("GET", "/material_units", access_token, params=params)
        return rows if isinstance(rows, list) else []

    async def create_material_unit(
        self,
        payload: dict[str, Any],
        access_token: str,
    ) -> dict[str, Any]:
        rows = await self._request(
            "POST",
            "/material_units",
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
            detail="Unexpected response while creating unit.",
        )

    async def update_material_unit(
        self,
        company_id: UUID,
        unit_id: UUID,
        updates: dict[str, Any],
        access_token: str,
    ) -> dict[str, Any] | None:
        rows = await self._request(
            "PATCH",
            "/material_units",
            access_token,
            params={"id": f"eq.{unit_id}", "company_id": f"eq.{company_id}"},
            json_body=updates,
            extra_headers={"Prefer": "return=representation"},
        )
        if isinstance(rows, list) and rows:
            return rows[0]
        return None

    async def bootstrap_material_defaults(
        self,
        company_id: UUID,
        access_token: str,
    ) -> dict[str, Any]:
        result = await self._request(
            "POST",
            "/rpc/seed_default_material_catalog_metadata",
            access_token,
            json_body={"p_company_id": str(company_id)},
        )
        return result if isinstance(result, dict) else {"categories_added": 0, "units_added": 0}

    async def list_materials(
        self,
        company_id: UUID,
        access_token: str,
        *,
        page: int = 1,
        page_size: int = 20,
        search: str | None = None,
        category_id: UUID | None = None,
        brand: str | None = None,
        status_filter: str = "active",
        sort_by: str = "name",
        sort_dir: str = "asc",
        include_purchase_price: bool = False,
    ) -> tuple[list[dict[str, Any]], int]:
        params: dict[str, str] = {
            "company_id": f"eq.{company_id}",
            "select": self._material_select_clause(include_purchase_price),
            "limit": str(page_size),
            "offset": str((page - 1) * page_size),
            "order": f"{sort_by}.{sort_dir},id.asc",
        }
        if status_filter == "active":
            params["is_active"] = "eq.true"
        elif status_filter == "archived":
            params["is_active"] = "eq.false"

        if category_id is not None:
            params["category_id"] = f"eq.{category_id}"

        if brand is not None and brand.strip():
            params["brand"] = f"eq.{brand.strip()}"

        if search:
            safe_term = sanitize_postgrest_search(search)
            if safe_term:
                params["or"] = (
                    f"(name.ilike.*{safe_term}*,"
                    f"material_code.ilike.*{safe_term}*,"
                    f"brand.ilike.*{safe_term}*,"
                    f"model_number.ilike.*{safe_term}*,"
                    f"specifications.ilike.*{safe_term}*,"
                    f"description.ilike.*{safe_term}*,"
                    f"hsn_code.ilike.*{safe_term}*)"
                )

        rows, headers = await self._request_with_headers(
            "GET",
            "/materials",
            access_token,
            params=params,
            extra_headers={"Prefer": "count=exact"},
        )
        items = rows if isinstance(rows, list) else []
        total = _parse_total_from_content_range(headers.get("content-range"), len(items))
        return items, total

    async def list_all_materials_for_company(
        self,
        company_id: UUID,
        access_token: str,
        *,
        include_purchase_price: bool = False,
        status_filter: str = "all",
    ) -> list[dict[str, Any]]:
        params: dict[str, str] = {
            "company_id": f"eq.{company_id}",
            "select": self._material_select_clause(include_purchase_price),
            "order": "name.asc,id.asc",
            "limit": "5000",
        }
        if status_filter == "active":
            params["is_active"] = "eq.true"
        elif status_filter == "archived":
            params["is_active"] = "eq.false"
        rows = await self._request("GET", "/materials", access_token, params=params)
        return rows if isinstance(rows, list) else []

    async def list_material_brands(
        self,
        company_id: UUID,
        access_token: str,
    ) -> list[str]:
        rows = await self._request(
            "GET",
            "/materials",
            access_token,
            params={
                "company_id": f"eq.{company_id}",
                "brand": "not.is.null",
                "select": "brand",
                "limit": "2000",
            },
        )
        if not isinstance(rows, list):
            return []
        unique = {
            str(r["brand"]).strip()
            for r in rows
            if isinstance(r, dict) and isinstance(r.get("brand"), str) and r["brand"].strip()
        }
        return sorted(unique, key=str.lower)

    async def get_material(
        self,
        company_id: UUID,
        material_id: UUID,
        access_token: str,
        *,
        include_purchase_price: bool = False,
    ) -> dict[str, Any] | None:
        rows = await self._request(
            "GET",
            "/materials",
            access_token,
            params={
                "id": f"eq.{material_id}",
                "company_id": f"eq.{company_id}",
                "select": self._material_select_clause(include_purchase_price),
                "limit": "1",
            },
        )
        if isinstance(rows, list) and rows:
            return rows[0]
        return None

    async def upsert_material_cost(
        self,
        company_id: UUID,
        material_id: UUID,
        user_id: UUID,
        purchase_price: str | None,
        access_token: str,
    ) -> None:
        await self._request(
            "POST",
            "/material_costs",
            access_token,
            params={"on_conflict": "material_id"},
            json_body={
                "material_id": str(material_id),
                "company_id": str(company_id),
                "purchase_price": purchase_price,
                "updated_by": str(user_id),
            },
            extra_headers={"Prefer": "resolution=merge-duplicates,return=minimal"},
        )

    async def create_material(
        self,
        payload: dict[str, Any],
        access_token: str,
        *,
        purchase_price: str | None = None,
        include_purchase_price: bool = False,
    ) -> dict[str, Any]:
        rows = await self._request(
            "POST",
            "/materials",
            access_token,
            json_body=payload,
            extra_headers={"Prefer": "return=representation"},
        )
        created = rows[0] if isinstance(rows, list) and rows else rows
        if not isinstance(created, dict):
            raise HTTPException(
                status_code=status.HTTP_502_BAD_GATEWAY,
                detail="Unexpected response while creating material.",
            )
        material_id = UUID(str(created["id"]))
        company_id = UUID(str(created["company_id"]))
        created_by = UUID(str(created["created_by"]))

        if include_purchase_price and purchase_price is not None:
            await self.upsert_material_cost(
                company_id=company_id,
                material_id=material_id,
                user_id=created_by,
                purchase_price=purchase_price,
                access_token=access_token,
            )

        enriched = await self.get_material(
            company_id=company_id,
            material_id=material_id,
            access_token=access_token,
            include_purchase_price=include_purchase_price,
        )
        return enriched or created

    async def update_material(
        self,
        company_id: UUID,
        material_id: UUID,
        user_id: UUID,
        updates: dict[str, Any],
        access_token: str,
        *,
        update_purchase_price: bool = False,
        purchase_price: str | None = None,
        include_purchase_price: bool = False,
    ) -> dict[str, Any] | None:
        if updates:
            rows = await self._request(
                "PATCH",
                "/materials",
                access_token,
                params={"id": f"eq.{material_id}", "company_id": f"eq.{company_id}"},
                json_body=updates,
                extra_headers={"Prefer": "return=representation"},
            )
            if not (isinstance(rows, list) and rows):
                return None

        if update_purchase_price and include_purchase_price:
            await self.upsert_material_cost(
                company_id=company_id,
                material_id=material_id,
                user_id=user_id,
                purchase_price=purchase_price,
                access_token=access_token,
            )

        return await self.get_material(
            company_id=company_id,
            material_id=material_id,
            access_token=access_token,
            include_purchase_price=include_purchase_price,
        )

    async def import_materials_batch(
        self,
        company_id: UUID,
        rows: list[dict[str, Any]],
        access_token: str,
        *,
        skip_duplicates: bool = False,
    ) -> dict[str, Any]:
        result = await self._request(
            "POST",
            "/rpc/import_materials_batch",
            access_token,
            json_body={
                "p_company_id": str(company_id),
                "p_rows": rows,
                "p_skip_duplicates": skip_duplicates,
            },
        )
        return (
            result
            if isinstance(result, dict)
            else {"inserted_count": len(rows), "skipped_duplicate_count": 0}
        )


    @staticmethod
    def _service_select_clause(include_cost_price: bool) -> str:
        base = (
            "id,company_id,category_id,unit_id,name,service_code,description,"
            "selling_price,gst_rate,sac_code,is_active,created_by,created_at,updated_at,"
            "service_categories(id,name),material_units(id,name,symbol)"
        )
        if include_cost_price:
            return f"{base},service_costs(cost_price)"
        return base

    async def list_service_categories(
        self,
        company_id: UUID,
        access_token: str,
        *,
        status_filter: str = "active",
    ) -> list[dict[str, Any]]:
        params: dict[str, str] = {
            "company_id": f"eq.{company_id}",
            "select": "id,company_id,name,description,is_active,created_by,created_at,updated_at",
            "order": "name.asc,id.asc",
        }
        if status_filter == "active":
            params["is_active"] = "eq.true"
        elif status_filter == "archived":
            params["is_active"] = "eq.false"
        rows = await self._request("GET", "/service_categories", access_token, params=params)
        return rows if isinstance(rows, list) else []

    async def create_service_category(
        self,
        payload: dict[str, Any],
        access_token: str,
    ) -> dict[str, Any]:
        rows = await self._request(
            "POST",
            "/service_categories",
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
            detail="Unexpected response while creating service category.",
        )

    async def update_service_category(
        self,
        company_id: UUID,
        category_id: UUID,
        updates: dict[str, Any],
        access_token: str,
    ) -> dict[str, Any] | None:
        rows = await self._request(
            "PATCH",
            "/service_categories",
            access_token,
            params={"id": f"eq.{category_id}", "company_id": f"eq.{company_id}"},
            json_body=updates,
            extra_headers={"Prefer": "return=representation"},
        )
        if isinstance(rows, list) and rows:
            return rows[0]
        return None

    async def bootstrap_service_defaults(
        self,
        company_id: UUID,
        access_token: str,
    ) -> dict[str, Any]:
        result = await self._request(
            "POST",
            "/rpc/seed_default_service_catalog_metadata",
            access_token,
            json_body={"p_company_id": str(company_id)},
        )
        return result if isinstance(result, dict) else {"categories_added": 0, "units_added": 0}

    async def list_services(
        self,
        company_id: UUID,
        access_token: str,
        *,
        page: int = 1,
        page_size: int = 20,
        search: str | None = None,
        category_id: UUID | None = None,
        status_filter: str = "active",
        sort_by: str = "name",
        sort_dir: str = "asc",
        include_cost_price: bool = False,
    ) -> tuple[list[dict[str, Any]], int]:
        params: dict[str, str] = {
            "company_id": f"eq.{company_id}",
            "select": self._service_select_clause(include_cost_price),
            "limit": str(page_size),
            "offset": str((page - 1) * page_size),
            "order": f"{sort_by}.{sort_dir},id.asc",
        }
        if status_filter == "active":
            params["is_active"] = "eq.true"
        elif status_filter == "archived":
            params["is_active"] = "eq.false"

        if category_id is not None:
            params["category_id"] = f"eq.{category_id}"

        if search:
            safe_term = sanitize_postgrest_search(search)
            if safe_term:
                params["or"] = (
                    f"(name.ilike.*{safe_term}*,"
                    f"service_code.ilike.*{safe_term}*,"
                    f"description.ilike.*{safe_term}*,"
                    f"sac_code.ilike.*{safe_term}*)"
                )

        rows, headers = await self._request_with_headers(
            "GET",
            "/services",
            access_token,
            params=params,
            extra_headers={"Prefer": "count=exact"},
        )
        items = rows if isinstance(rows, list) else []
        total = _parse_total_from_content_range(headers.get("content-range"), len(items))
        return items, total

    async def list_all_services_for_company(
        self,
        company_id: UUID,
        access_token: str,
        *,
        include_cost_price: bool = False,
        status_filter: str = "all",
    ) -> list[dict[str, Any]]:
        params: dict[str, str] = {
            "company_id": f"eq.{company_id}",
            "select": self._service_select_clause(include_cost_price),
            "order": "name.asc,id.asc",
            "limit": "5000",
        }
        if status_filter == "active":
            params["is_active"] = "eq.true"
        elif status_filter == "archived":
            params["is_active"] = "eq.false"
        rows = await self._request("GET", "/services", access_token, params=params)
        return rows if isinstance(rows, list) else []

    async def get_service(
        self,
        company_id: UUID,
        service_id: UUID,
        access_token: str,
        *,
        include_cost_price: bool = False,
    ) -> dict[str, Any] | None:
        rows = await self._request(
            "GET",
            "/services",
            access_token,
            params={
                "id": f"eq.{service_id}",
                "company_id": f"eq.{company_id}",
                "select": self._service_select_clause(include_cost_price),
                "limit": "1",
            },
        )
        if isinstance(rows, list) and rows:
            return rows[0]
        return None

    async def upsert_service_cost(
        self,
        company_id: UUID,
        service_id: UUID,
        user_id: UUID,
        cost_price: str | None,
        access_token: str,
    ) -> None:
        await self._request(
            "POST",
            "/service_costs",
            access_token,
            params={"on_conflict": "service_id"},
            json_body={
                "service_id": str(service_id),
                "company_id": str(company_id),
                "cost_price": cost_price,
                "updated_by": str(user_id),
            },
            extra_headers={"Prefer": "resolution=merge-duplicates,return=minimal"},
        )

    async def create_service(
        self,
        payload: dict[str, Any],
        access_token: str,
        *,
        cost_price: str | None = None,
        include_cost_price: bool = False,
    ) -> dict[str, Any]:
        rows = await self._request(
            "POST",
            "/services",
            access_token,
            json_body=payload,
            extra_headers={"Prefer": "return=representation"},
        )
        created = rows[0] if isinstance(rows, list) and rows else rows
        if not isinstance(created, dict):
            raise HTTPException(
                status_code=status.HTTP_502_BAD_GATEWAY,
                detail="Unexpected response while creating service.",
            )
        service_id = UUID(str(created["id"]))
        company_id = UUID(str(created["company_id"]))
        created_by = UUID(str(created["created_by"]))

        if include_cost_price and cost_price is not None:
            await self.upsert_service_cost(
                company_id=company_id,
                service_id=service_id,
                user_id=created_by,
                cost_price=cost_price,
                access_token=access_token,
            )

        enriched = await self.get_service(
            company_id=company_id,
            service_id=service_id,
            access_token=access_token,
            include_cost_price=include_cost_price,
        )
        return enriched or created

    async def update_service(
        self,
        company_id: UUID,
        service_id: UUID,
        user_id: UUID,
        updates: dict[str, Any],
        access_token: str,
        *,
        update_cost_price: bool = False,
        cost_price: str | None = None,
        include_cost_price: bool = False,
    ) -> dict[str, Any] | None:
        if updates:
            rows = await self._request(
                "PATCH",
                "/services",
                access_token,
                params={"id": f"eq.{service_id}", "company_id": f"eq.{company_id}"},
                json_body=updates,
                extra_headers={"Prefer": "return=representation"},
            )
            if not (isinstance(rows, list) and rows):
                return None

        if update_cost_price and include_cost_price:
            await self.upsert_service_cost(
                company_id=company_id,
                service_id=service_id,
                user_id=user_id,
                cost_price=cost_price,
                access_token=access_token,
            )

        return await self.get_service(
            company_id=company_id,
            service_id=service_id,
            access_token=access_token,
            include_cost_price=include_cost_price,
        )

    async def import_services_batch(
        self,
        company_id: UUID,
        rows: list[dict[str, Any]],
        access_token: str,
        *,
        skip_duplicates: bool = False,
    ) -> dict[str, Any]:
        result = await self._request(
            "POST",
            "/rpc/import_services_batch",
            access_token,
            json_body={
                "p_company_id": str(company_id),
                "p_rows": rows,
                "p_skip_duplicates": skip_duplicates,
            },
        )
        return (
            result
            if isinstance(result, dict)
            else {"inserted_count": len(rows), "skipped_duplicate_count": 0}
        )

    @staticmethod
    def _quotation_select_clause(include_internal_notes: bool) -> str:
        base_cols = (
            "id,company_id,customer_id,quotation_number,financial_year,sequence_number,"
            "status,version,revision_number,root_quotation_id,parent_quotation_id,"
            "is_latest_revision,superseded_by_quotation_id,template_id,template_version,"
            "source_type,title,project_name,reference_number,"
            "quotation_date,validity_date,currency_code,"
            "customer_type_snapshot,customer_name_snapshot,customer_business_name_snapshot,"
            "customer_contact_person_snapshot,customer_email_snapshot,customer_phone_snapshot,"
            "customer_billing_address_snapshot,customer_site_address_snapshot,"
            "customer_city_snapshot,customer_state_snapshot,customer_postal_code_snapshot,"
            "customer_country_snapshot,customer_tax_id_snapshot,"
            "company_state,place_of_supply_state,gst_pricing_mode,tax_mode,resolved_tax_supply,"
            "discount_type,discount_value,gross_subtotal,item_discount_total,"
            "net_before_quote_discount,quote_discount_amount,taxable_amount,"
            "tax_amount,cgst_amount,sgst_amount,igst_amount,grand_total,"
            "requested_advance_type,requested_advance_value,requested_advance_amount,"
            "total_received,outstanding_balance,"
            "is_finalized,finalized_at,finalized_by,sent_at,accepted_at,rejected_at,expired_at,superseded_at,lifecycle_reason,"
            "payment_terms,terms_and_conditions,customer_notes,"
            "is_active,created_by,updated_by,created_at,updated_at"
        )
        if include_internal_notes:
            return f"{base_cols},quotation_internal_notes(notes)"
        return base_cols

    @staticmethod
    def _normalize_quotation_row(row: dict[str, Any], include_internal_notes: bool) -> dict[str, Any]:
        normalized = dict(row)
        notes_rel = normalized.pop("quotation_internal_notes", None)
        if include_internal_notes:
            if isinstance(notes_rel, dict):
                normalized["internal_notes"] = notes_rel.get("notes")
            elif isinstance(notes_rel, list) and notes_rel:
                normalized["internal_notes"] = notes_rel[0].get("notes")
            else:
                normalized.setdefault("internal_notes", None)
        return normalized

    async def get_quotation_number_config(
        self,
        company_id: UUID,
        access_token: str,
    ) -> dict[str, Any] | None:
        rows = await self._request(
            "GET",
            "/quotation_number_configs",
            access_token,
            params={
                "company_id": f"eq.{company_id}",
                "select": "company_id,prefix,separator,use_financial_year,financial_year_format,sequence_padding,starting_number",
                "limit": "1",
            },
        )
        if isinstance(rows, list) and rows:
            return rows[0]
        return None

    async def get_quotation_number_sequence(
        self,
        company_id: UUID,
        financial_year_key: str,
        access_token: str,
    ) -> int:
        rows = await self._request(
            "GET",
            "/quotation_number_sequences",
            access_token,
            params={
                "company_id": f"eq.{company_id}",
                "financial_year_key": f"eq.{financial_year_key}",
                "select": "last_number",
                "limit": "1",
            },
        )
        if isinstance(rows, list) and rows:
            return int(rows[0].get("last_number", 0))
        return 0

    async def upsert_quotation_number_config(
        self,
        payload: dict[str, Any],
        access_token: str,
    ) -> dict[str, Any]:
        rows = await self._request(
            "POST",
            "/quotation_number_configs",
            access_token,
            params={"on_conflict": "company_id"},
            json_body=payload,
            extra_headers={"Prefer": "resolution=merge-duplicates,return=representation"},
        )
        if isinstance(rows, list) and rows:
            return rows[0]
        if isinstance(rows, dict):
            return rows
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="Unexpected response while saving quotation numbering settings.",
        )

    async def list_quotations(
        self,
        company_id: UUID,
        access_token: str,
        *,
        page: int = 1,
        page_size: int = 20,
        search: str | None = None,
        status_filter: str = "active",
        quote_status: str | None = None,
        customer_id: UUID | None = None,
        date_from: str | None = None,
        date_to: str | None = None,
        revision_scope: str = "all",
        sort_by: str = "quotation_date",
        sort_dir: str = "desc",
    ) -> tuple[list[dict[str, Any]], int]:
        params: dict[str, str] = {
            "company_id": f"eq.{company_id}",
            "select": self._quotation_select_clause(False),
            "limit": str(page_size),
            "offset": str((page - 1) * page_size),
            "order": f"{sort_by}.{sort_dir},id.desc",
        }
        if status_filter == "active":
            params["is_active"] = "eq.true"
        elif status_filter == "archived":
            params["is_active"] = "eq.false"
        if quote_status:
            params["status"] = f"eq.{quote_status}"
        if customer_id is not None:
            params["customer_id"] = f"eq.{customer_id}"
        if revision_scope == "latest_only":
            params["is_latest_revision"] = "eq.true"
        date_filters: list[str] = []
        if date_from:
            date_filters.append(f"quotation_date.gte.{date_from}")
        if date_to:
            date_filters.append(f"quotation_date.lte.{date_to}")
        if len(date_filters) == 1:
            key, _, val = date_filters[0].partition(".")
            params[key] = val
        elif len(date_filters) == 2:
            params["and"] = f"({','.join(date_filters)})"
        if search:
            safe_term = sanitize_postgrest_search(search)
            if safe_term:
                params["or"] = (
                    f"(quotation_number.ilike.*{safe_term}*,"
                    f"title.ilike.*{safe_term}*,"
                    f"project_name.ilike.*{safe_term}*,"
                    f"customer_name_snapshot.ilike.*{safe_term}*,"
                    f"customer_business_name_snapshot.ilike.*{safe_term}*)"
                )

        rows, headers = await self._request_with_headers(
            "GET",
            "/quotations",
            access_token,
            params=params,
            extra_headers={"Prefer": "count=exact"},
        )
        items = rows if isinstance(rows, list) else []
        total = _parse_total_from_content_range(headers.get("content-range"), len(items))
        return items, total

    async def get_quotation_detail(
        self,
        company_id: UUID,
        quotation_id: UUID,
        access_token: str,
        *,
        include_internal_notes: bool = False,
    ) -> dict[str, Any] | None:
        rows = await self._request(
            "GET",
            "/quotations",
            access_token,
            params={
                "id": f"eq.{quotation_id}",
                "company_id": f"eq.{company_id}",
                "select": self._quotation_select_clause(include_internal_notes),
                "limit": "1",
            },
        )
        if not (isinstance(rows, list) and rows):
            return None
        header = self._normalize_quotation_row(rows[0], include_internal_notes)
        sections = await self._request(
            "GET",
            "/quotation_sections",
            access_token,
            params={
                "company_id": f"eq.{company_id}",
                "quotation_id": f"eq.{quotation_id}",
                "select": "id,company_id,quotation_id,title,description,sort_order",
                "order": "sort_order.asc,id.asc",
            },
        )
        items = await self._request(
            "GET",
            "/quotation_items",
            access_token,
            params={
                "company_id": f"eq.{company_id}",
                "quotation_id": f"eq.{quotation_id}",
                "select": (
                    "id,company_id,quotation_id,section_id,item_type,material_id,service_id,"
                    "item_code,name,description,hsn_sac_code,unit_name,unit_symbol,"
                    "quantity,unit_price,discount_type,discount_value,tax_treatment,gst_rate,"
                    "line_gross,line_item_discount,line_net_amount,line_quote_discount,"
                    "line_taxable_amount,line_tax_amount,line_total,sort_order"
                ),
                "order": "sort_order.asc,id.asc",
            },
        )
        header["sections"] = sections if isinstance(sections, list) else []
        header["items"] = items if isinstance(items, list) else []
        return header

    async def save_quotation_draft_rpc(
        self,
        company_id: UUID,
        quotation_id: UUID | None,
        expected_version: int | None,
        header: dict[str, Any],
        sections: list[dict[str, Any]],
        items: list[dict[str, Any]],
        internal_notes: str | None,
        access_token: str,
        client_request_id: UUID | None = None,
        payload_sha256: str | None = None,
    ) -> dict[str, Any]:
        if client_request_id is not None and payload_sha256 is not None:
            rpc_path = "/rpc/save_quotation_draft_idempotent"
            body: dict[str, Any] = {
                "p_company_id": str(company_id),
                "p_client_request_id": str(client_request_id),
                "p_payload_sha256": payload_sha256,
                "p_quotation_id": str(quotation_id) if quotation_id else None,
                "p_expected_version": expected_version,
                "p_header": header,
                "p_sections": sections,
                "p_items": items,
                "p_internal_notes": internal_notes,
            }
        else:
            rpc_path = "/rpc/save_quotation_draft"
            body = {
                "p_company_id": str(company_id),
                "p_quotation_id": str(quotation_id) if quotation_id else None,
                "p_expected_version": expected_version,
                "p_header": header,
                "p_sections": sections,
                "p_items": items,
                "p_internal_notes": internal_notes,
            }
        try:
            result = await self._request(
                "POST",
                rpc_path,
                access_token,
                json_body=body,
            )
        except HTTPException as exc:
            detail_str = str(exc.detail or "")
            if "IDEMPOTENCY_CONFLICT" in detail_str or "23505" in detail_str:
                raise HTTPException(
                    status_code=status.HTTP_409_CONFLICT,
                    detail="This request ID was already used with a different quotation payload.",
                ) from exc
            raise
        if isinstance(result, dict) and "id" in result:
            return result
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="Unexpected response while saving quotation draft.",
        )

    async def set_quotation_active_state(
        self,
        company_id: UUID,
        quotation_id: UUID,
        is_active: bool,
        access_token: str,
    ) -> dict[str, Any] | None:
        row = await self._request(
            "POST",
            "/rpc/set_quotation_active_state",
            access_token,
            json_body={
                "p_company_id": str(company_id),
                "p_quotation_id": str(quotation_id),
                "p_is_active": is_active,
            },
        )
        if isinstance(row, dict) and row.get("id"):
            return row
        return None

    async def download_storage_object(
        self,
        object_path: str,
        access_token: str,
        *,
        bucket: str = "company-assets",
        max_bytes: int = 2 * 1024 * 1024,
    ) -> bytes | None:
        """Download a private storage object using the caller's verified JWT."""
        base_url, publishable_key = self._ensure_configured()
        safe_path = quote(object_path.lstrip("/"), safe="/")
        url = f"{base_url}/storage/v1/object/authenticated/{quote(bucket, safe='')}/{safe_path}"
        headers = {
            "apikey": publishable_key,
            "Authorization": f"Bearer {access_token}",
        }
        client = self._get_shared_client()
        try:
            response = await client.request("GET", url, headers=headers)
            client.cookies.clear()
        except httpx2.HTTPError as exc:
            await self._discard_shared_client()
            raise HTTPException(
                status_code=status.HTTP_502_BAD_GATEWAY,
                detail="Unable to retrieve company branding asset.",
            ) from exc

        if response.status_code == status.HTTP_401_UNAUTHORIZED:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Authentication rejected while retrieving company branding asset.",
                headers={"WWW-Authenticate": "Bearer"},
            )
        if response.status_code == status.HTTP_403_FORBIDDEN:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="You do not have permission to access this company branding asset.",
            )
        if response.status_code in {status.HTTP_400_BAD_REQUEST, status.HTTP_404_NOT_FOUND}:
            return None
        if response.status_code >= 400:
            raise HTTPException(
                status_code=status.HTTP_502_BAD_GATEWAY,
                detail="Failed to retrieve company branding asset.",
            )

        raw = response.content
        if len(raw) > max_bytes:
            return None
        return raw

    _DOCUMENT_TEMPLATE_COLUMNS = (
        "id,company_id,name,layout_key,description,is_default,is_active,template_version,"
        "document_title,paper_size,primary_color,accent_color,"
        "margin_top_mm,margin_bottom_mm,margin_left_mm,margin_right_mm,"
        "use_company_logo,letterhead_path,signature_path,header_text,footer_text,"
        "signatory_label,signatory_name,show_customer_signature,customer_signatory_label,"
        "show_company_address,show_company_gstin,show_company_contact,"
        "show_hsn_sac,show_item_code,show_item_description,"
        "show_discount_column,show_gst_column,show_gst_breakup,show_amount_in_words,"
        "show_payment_terms,show_terms_and_conditions,show_customer_notes,"
        "show_signature_block,show_page_numbers,show_draft_watermark,show_advance_balance,"
        "default_payment_terms,default_terms_and_conditions,default_customer_notes,"
        "created_by,updated_by,created_at,updated_at"
    )

    async def list_quotation_document_templates(
        self,
        company_id: UUID,
        access_token: str,
        *,
        include_archived: bool = False,
    ) -> list[dict[str, Any]]:
        params: dict[str, str] = {
            "company_id": f"eq.{company_id}",
            "select": self._DOCUMENT_TEMPLATE_COLUMNS,
            "order": "is_active.desc,is_default.desc,name.asc",
        }
        if not include_archived:
            params["is_active"] = "eq.true"

        rows = await self._request(
            "GET",
            "/quotation_document_templates",
            access_token,
            params=params,
        )
        items = rows if isinstance(rows, list) else []
        if not items:
            seeded = await self._request(
                "POST",
                "/rpc/seed_default_quotation_document_templates",
                access_token,
                json_body={"p_company_id": str(company_id)},
            )
            if isinstance(seeded, list):
                items = [row for row in seeded if include_archived or row.get("is_active", True)]
        return items

    async def get_quotation_document_template(
        self,
        company_id: UUID,
        template_id: UUID,
        access_token: str,
    ) -> dict[str, Any] | None:
        rows = await self._request(
            "GET",
            "/quotation_document_templates",
            access_token,
            params={
                "company_id": f"eq.{company_id}",
                "id": f"eq.{template_id}",
                "select": self._DOCUMENT_TEMPLATE_COLUMNS,
                "limit": "1",
            },
        )
        if isinstance(rows, list) and rows:
            return rows[0]
        return None

    async def create_quotation_document_template(
        self,
        payload: dict[str, Any],
        access_token: str,
    ) -> dict[str, Any]:
        rows = await self._request(
            "POST",
            "/quotation_document_templates",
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
            detail="Unexpected response while creating document template.",
        )

    async def update_quotation_document_template(
        self,
        company_id: UUID,
        template_id: UUID,
        updates: dict[str, Any],
        access_token: str,
    ) -> dict[str, Any] | None:
        rows = await self._request(
            "PATCH",
            "/quotation_document_templates",
            access_token,
            params={
                "id": f"eq.{template_id}",
                "company_id": f"eq.{company_id}",
                "select": self._DOCUMENT_TEMPLATE_COLUMNS,
            },
            json_body=updates,
            extra_headers={"Prefer": "return=representation"},
        )
        if isinstance(rows, list) and rows:
            return rows[0]
        return None

    async def set_default_quotation_document_template(
        self,
        company_id: UUID,
        template_id: UUID,
        access_token: str,
    ) -> dict[str, Any]:
        result = await self._request(
            "POST",
            "/rpc/set_default_quotation_document_template",
            access_token,
            json_body={
                "p_company_id": str(company_id),
                "p_template_id": str(template_id),
            },
        )
        if isinstance(result, dict) and result.get("id"):
            return result
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="Unexpected response while updating default document template.",
        )

    async def set_quotation_document_template(
        self,
        company_id: UUID,
        quotation_id: UUID,
        template_id: UUID,
        access_token: str,
        *,
        expected_version: int,
    ) -> dict[str, Any] | None:
        result = await self._request(
            "POST",
            "/rpc/set_quotation_document_template",
            access_token,
            json_body={
                "p_company_id": str(company_id),
                "p_quotation_id": str(quotation_id),
                "p_template_id": str(template_id),
                "p_expected_version": expected_version,
            },
        )
        if isinstance(result, dict) and result.get("id"):
            return result
        return None

    async def upload_storage_object(
        self,
        object_path: str,
        payload_bytes: bytes,
        content_type: str,
        access_token: str,
        *,
        bucket: str = "company-assets",
    ) -> None:
        """Upload an immutable artifact once using the caller's verified JWT."""
        base_url, publishable_key = self._ensure_configured()
        safe_path = quote(object_path.lstrip("/"), safe="/")
        url = f"{base_url}/storage/v1/object/{quote(bucket, safe='')}/{safe_path}"
        headers = {
            "apikey": publishable_key,
            "Authorization": f"Bearer {access_token}",
            "Content-Type": content_type,
            "x-upsert": "false",
            "cache-control": "0",
        }
        client = self._get_shared_client()
        try:
            response = await client.request("POST", url, headers=headers, content=payload_bytes)
            client.cookies.clear()
        except httpx2.HTTPError as exc:
            await self._discard_shared_client()
            raise HTTPException(
                status_code=status.HTTP_502_BAD_GATEWAY,
                detail="Failed to store finalized quotation document artifact.",
            ) from exc

        if response.status_code == status.HTTP_401_UNAUTHORIZED:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Authentication rejected by storage policy.",
                headers={"WWW-Authenticate": "Bearer"},
            )
        if response.status_code == status.HTTP_403_FORBIDDEN:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Insufficient permission to upload finalized quotation document.",
            )
        if response.status_code >= 400:
            raise HTTPException(
                status_code=status.HTTP_502_BAD_GATEWAY,
                detail="Upstream storage rejected finalized document upload.",
            )

    async def delete_storage_object(
        self,
        object_path: str,
        access_token: str,
        *,
        bucket: str = "quotation-documents",
    ) -> None:
        """Delete an abandoned draft attempt object when permitted by strict Storage RLS."""
        base_url, publishable_key = self._ensure_configured()
        safe_path = quote(object_path.lstrip("/"), safe="/")
        url = f"{base_url}/storage/v1/object/{quote(bucket, safe='')}/{safe_path}"
        headers = {
            "apikey": publishable_key,
            "Authorization": f"Bearer {access_token}",
        }
        client = self._get_shared_client()
        try:
            response = await client.request("DELETE", url, headers=headers)
            client.cookies.clear()
        except httpx2.HTTPError as exc:
            await self._discard_shared_client()
            raise HTTPException(
                status_code=status.HTTP_502_BAD_GATEWAY,
                detail="Failed to remove abandoned quotation artifact.",
            ) from exc

        if response.status_code == status.HTTP_404_NOT_FOUND:
            return
        if response.status_code == status.HTTP_400_BAD_REQUEST:
            try:
                err_payload = response.json()
            except ValueError:
                err_payload = {}
            if isinstance(err_payload, dict):
                sc = str(err_payload.get("statusCode") or "")
                err_code = str(err_payload.get("error") or "").lower()
                err_msg = str(err_payload.get("message") or "").lower()
                if sc == "404" or "not_found" in err_code or "not found" in err_msg:
                    return
                if sc == "403" or "unauthorized" in err_code:
                    raise HTTPException(
                        status_code=status.HTTP_403_FORBIDDEN,
                        detail="Insufficient permission to delete storage artifact.",
                    )
        if response.status_code == status.HTTP_401_UNAUTHORIZED:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Authentication rejected by storage policy.",
                headers={"WWW-Authenticate": "Bearer"},
            )
        if response.status_code == status.HTTP_403_FORBIDDEN:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Insufficient permission to delete storage artifact.",
            )
        if response.status_code >= 400:
            raise HTTPException(
                status_code=status.HTTP_502_BAD_GATEWAY,
                detail="Upstream storage rejected abandoned artifact cleanup.",
            )

    async def transition_quotation_status_rpc(
        self,
        company_id: UUID,
        quotation_id: UUID,
        target_status: str,
        expected_version: int,
        reason: str | None,
        access_token: str,
    ) -> dict[str, Any]:
        row = await self._request(
            "POST",
            "/rpc/transition_quotation_status",
            access_token,
            json_body={
                "p_company_id": str(company_id),
                "p_quotation_id": str(quotation_id),
                "p_target_status": target_status,
                "p_expected_version": expected_version,
                "p_reason": reason,
            },
        )
        if isinstance(row, dict) and row.get("id"):
            return row
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="Unexpected response while transitioning quotation status.",
        )

    async def create_quotation_revision_rpc(
        self,
        company_id: UUID,
        quotation_id: UUID,
        expected_version: int,
        access_token: str,
    ) -> dict[str, Any]:
        result = await self._request(
            "POST",
            "/rpc/create_quotation_revision",
            access_token,
            json_body={
                "p_company_id": str(company_id),
                "p_quotation_id": str(quotation_id),
                "p_expected_version": expected_version,
            },
        )
        if isinstance(result, dict) and result.get("id"):
            return result
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="Unexpected response while creating quotation revision.",
        )

    async def list_quotation_revisions(
        self,
        company_id: UUID,
        root_quotation_id: UUID,
        access_token: str,
    ) -> list[dict[str, Any]]:
        rows = await self._request(
            "GET",
            "/quotations",
            access_token,
            params={
                "company_id": f"eq.{company_id}",
                "root_quotation_id": f"eq.{root_quotation_id}",
                "select": (
                    "id,quotation_number,revision_number,status,is_latest_revision,"
                    "is_finalized,is_active,grand_total,total_received,outstanding_balance,"
                    "currency_code,quotation_date,created_at,finalized_at"
                ),
                "order": "revision_number.desc",
            },
        )
        return rows if isinstance(rows, list) else []

    async def list_quotation_payments(
        self,
        company_id: UUID,
        quotation_id: UUID,
        access_token: str,
        *,
        include_notes: bool = True,
    ) -> list[dict[str, Any]]:
        cols = (
            "id,company_id,quotation_id,entry_type,reversed_payment_id,amount,payment_date,"
            "payment_category,payment_method,reference_number,recorded_by,created_at"
        )
        if include_notes:
            cols += ",note_entry:quotation_payment_notes(notes)"
        rows = await self._request(
            "GET",
            "/quotation_payments",
            access_token,
            params={
                "company_id": f"eq.{company_id}",
                "quotation_id": f"eq.{quotation_id}",
                "select": cols,
                "order": "payment_date.desc,created_at.desc,id.desc",
            },
        )
        if not isinstance(rows, list):
            return []
        normalized: list[dict[str, Any]] = []
        for raw in rows:
            if not isinstance(raw, dict):
                continue
            item = dict(raw)
            note_obj = item.pop("note_entry", None)
            if include_notes:
                if isinstance(note_obj, dict):
                    item["notes"] = note_obj.get("notes")
                elif isinstance(note_obj, list) and note_obj and isinstance(note_obj[0], dict):
                    item["notes"] = note_obj[0].get("notes")
                else:
                    item.setdefault("notes", None)
            else:
                item.pop("notes", None)
            normalized.append(item)
        return normalized

    async def record_quotation_payment_rpc(
        self,
        company_id: UUID,
        quotation_id: UUID,
        amount: str,
        payment_date: str | None,
        payment_category: str,
        payment_method: str,
        idempotency_key: str,
        reference_number: str | None,
        notes: str | None,
        access_token: str,
    ) -> dict[str, Any]:
        result = await self._request(
            "POST",
            "/rpc/record_quotation_payment",
            access_token,
            json_body={
                "p_company_id": str(company_id),
                "p_quotation_id": str(quotation_id),
                "p_amount": amount,
                "p_payment_date": payment_date,
                "p_payment_category": payment_category,
                "p_payment_method": payment_method,
                "p_idempotency_key": idempotency_key,
                "p_reference_number": reference_number,
                "p_notes": notes,
            },
        )
        if isinstance(result, dict) and "quotation_id" in result:
            return result
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="Unexpected response while recording quotation payment.",
        )

    async def reverse_quotation_payment_rpc(
        self,
        company_id: UUID,
        quotation_id: UUID,
        payment_id: UUID,
        idempotency_key: str,
        reason: str | None,
        access_token: str,
    ) -> dict[str, Any]:
        result = await self._request(
            "POST",
            "/rpc/reverse_quotation_payment",
            access_token,
            json_body={
                "p_company_id": str(company_id),
                "p_quotation_id": str(quotation_id),
                "p_payment_id": str(payment_id),
                "p_idempotency_key": idempotency_key,
                "p_reason": reason,
            },
        )
        if isinstance(result, dict) and "quotation_id" in result:
            return result
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="Unexpected response while reversing quotation payment.",
        )

    async def list_quotation_activity(
        self,
        company_id: UUID,
        quotation_id: UUID,
        access_token: str,
    ) -> list[dict[str, Any]]:
        rows = await self._request(
            "GET",
            "/quotation_activity_events",
            access_token,
            params={
                "company_id": f"eq.{company_id}",
                "quotation_id": f"eq.{quotation_id}",
                "select": "id,company_id,quotation_id,event_type,actor_user_id,metadata,created_at",
                "order": "created_at.desc,id.desc",
                "limit": "100",
            },
        )
        return rows if isinstance(rows, list) else []

    async def get_quotation_dashboard_metrics_rpc(
        self,
        company_id: UUID,
        access_token: str,
    ) -> dict[str, Any]:
        result = await self._request(
            "POST",
            "/rpc/get_quotation_dashboard_metrics",
            access_token,
            json_body={"p_company_id": str(company_id)},
        )
        if isinstance(result, dict) and "counts" in result:
            return result
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="Unexpected response while loading quotation dashboard metrics.",
        )

    async def begin_quotation_finalization_attempt_rpc(
        self,
        *,
        company_id: UUID,
        quotation_id: UUID,
        expected_version: int,
        attempt_id: UUID,
        pdf_storage_path: str,
        docx_storage_path: str,
        expires_at_epoch: int,
        key_id: str,
        attempt_hmac: str,
        access_token: str,
    ) -> dict[str, Any]:
        result = await self._request(
            "POST",
            "/rpc/begin_quotation_finalization_attempt",
            access_token,
            json_body={
                "p_company_id": str(company_id),
                "p_quotation_id": str(quotation_id),
                "p_expected_version": expected_version,
                "p_attempt_id": str(attempt_id),
                "p_pdf_storage_path": pdf_storage_path,
                "p_docx_storage_path": docx_storage_path,
                "p_expires_at_epoch": expires_at_epoch,
                "p_key_id": key_id,
                "p_attempt_hmac": attempt_hmac,
            },
        )
        if isinstance(result, dict) and result.get("attempt_id"):
            return result
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="Unexpected response while starting finalization attempt.",
        )

    async def abandon_quotation_finalization_attempt_rpc(
        self,
        *,
        company_id: UUID,
        quotation_id: UUID,
        attempt_id: UUID,
        status_value: str,
        access_token: str,
    ) -> dict[str, Any]:
        result = await self._request(
            "POST",
            "/rpc/abandon_quotation_finalization_attempt",
            access_token,
            json_body={
                "p_company_id": str(company_id),
                "p_quotation_id": str(quotation_id),
                "p_attempt_id": str(attempt_id),
                "p_status": status_value,
            },
        )
        return result if isinstance(result, dict) else {}

    # =========================================================================
    # Historical Document Intelligence (Milestone 4.2)
    # =========================================================================
    async def create_historical_document_with_job_rpc(
        self,
        *,
        company_id: UUID,
        document_id: UUID,
        title: str,
        original_filename: str,
        safe_filename: str,
        file_extension: str,
        mime_type: str,
        file_size_bytes: int,
        sha256_hash: str,
        storage_path: str,
        document_date: str | None,
        source_reference: str | None,
        external_ai_authorized: bool,
        access_token: str,
    ) -> dict[str, Any]:
        result = await self._request(
            "POST",
            "/rpc/create_historical_document_with_job",
            access_token,
            json_body={
                "p_company_id": str(company_id),
                "p_document_id": str(document_id),
                "p_title": title,
                "p_original_filename": original_filename,
                "p_safe_filename": safe_filename,
                "p_file_extension": file_extension,
                "p_mime_type": mime_type,
                "p_file_size_bytes": file_size_bytes,
                "p_sha256_hash": sha256_hash,
                "p_storage_path": storage_path,
                "p_document_date": document_date,
                "p_source_reference": source_reference,
                "p_external_ai_authorized": external_ai_authorized,
            },
        )
        if isinstance(result, dict) and "document" in result:
            return result
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="Unexpected response while registering historical document.",
        )

    async def list_historical_documents(
        self,
        *,
        company_id: UUID,
        access_token: str,
        search: str | None = None,
        processing_status: str | None = None,
        review_status: str | None = None,
        is_active: bool | None = True,
        page: int = 1,
        page_size: int = 20,
    ) -> tuple[list[dict[str, Any]], int]:
        offset = max(0, (page - 1) * page_size)
        params: dict[str, str] = {
            "company_id": f"eq.{company_id}",
            "select": (
                "id,company_id,title,original_filename,safe_filename,file_extension,mime_type,"
                "file_size_bytes,sha256_hash,document_date,source_reference,external_ai_authorized,"
                "processing_status,extraction_status,review_status,indexing_status,page_count,"
                "ocr_used,ocr_status,extraction_confidence,attempt_count,last_error_code,"
                "last_error_message,reviewed_by,reviewed_at,review_notes,is_active,version,"
                "created_at,updated_at"
            ),
            "order": "created_at.desc,id.desc",
            "limit": str(page_size),
            "offset": str(offset),
        }
        if is_active is not None:
            params["is_active"] = f"eq.{'true' if is_active else 'false'}"
        if processing_status:
            params["processing_status"] = f"eq.{processing_status}"
        if review_status:
            params["review_status"] = f"eq.{review_status}"
        if search:
            sanitized = "".join(
                ch for ch in search.strip() if ch not in {",", "(", ")", "*", "%", "\\", "\x00"}
            ).strip()
            if sanitized:
                params["or"] = f"(title.ilike.*{sanitized}*,source_reference.ilike.*{sanitized}*,original_filename.ilike.*{sanitized}*)"

        rows, headers = await self._request_with_headers(
            "GET",
            "/historical_documents",
            access_token,
            params=params,
            extra_headers={"Prefer": "count=exact"},
        )
        items = rows if isinstance(rows, list) else []
        total = len(items)
        content_range = headers.get("content-range") or headers.get("Content-Range")
        if content_range and "/" in content_range:
            tail = content_range.rsplit("/", 1)[-1].strip()
            if tail.isdigit():
                total = int(tail)
        return items, total

    async def get_historical_document_row(
        self,
        *,
        company_id: UUID,
        document_id: UUID,
        access_token: str,
    ) -> dict[str, Any] | None:
        rows = await self._request(
            "GET",
            "/historical_documents",
            access_token,
            params={
                "company_id": f"eq.{company_id}",
                "id": f"eq.{document_id}",
                "select": "*",
                "limit": "1",
            },
        )
        return rows[0] if isinstance(rows, list) and rows else None

    async def get_historical_document_detail(
        self,
        *,
        company_id: UUID,
        document_id: UUID,
        access_token: str,
    ) -> dict[str, Any] | None:
        doc = await self.get_historical_document_row(
            company_id=company_id,
            document_id=document_id,
            access_token=access_token,
        )
        if not doc:
            return None

        jobs = await self._request(
            "GET",
            "/historical_processing_jobs",
            access_token,
            params={
                "company_id": f"eq.{company_id}",
                "document_id": f"eq.{document_id}",
                "select": "*",
                "order": "created_at.desc",
                "limit": "1",
            },
        )
        extractions = await self._request(
            "GET",
            "/historical_quotation_extractions",
            access_token,
            params={
                "company_id": f"eq.{company_id}",
                "document_id": f"eq.{document_id}",
                "select": "*",
                "limit": "1",
            },
        )
        items = await self._request(
            "GET",
            "/historical_quotation_items",
            access_token,
            params={
                "company_id": f"eq.{company_id}",
                "document_id": f"eq.{document_id}",
                "select": "*",
                "order": "line_index.asc",
            },
        )
        _, chunk_headers = await self._request_with_headers(
            "GET",
            "/historical_document_chunks",
            access_token,
            params={
                "company_id": f"eq.{company_id}",
                "document_id": f"eq.{document_id}",
                "select": "id",
                "limit": "1",
            },
            extra_headers={"Prefer": "count=exact"},
        )
        chunk_count = 0
        cr = chunk_headers.get("content-range") or chunk_headers.get("Content-Range")
        if cr and "/" in cr and cr.rsplit("/", 1)[-1].strip().isdigit():
            chunk_count = int(cr.rsplit("/", 1)[-1].strip())

        return {
            "document": doc,
            "latest_job": jobs[0] if isinstance(jobs, list) and jobs else None,
            "extraction": extractions[0] if isinstance(extractions, list) and extractions else None,
            "items": items if isinstance(items, list) else [],
            "chunk_count": chunk_count,
        }

    async def retry_historical_document_job_rpc(
        self,
        *,
        company_id: UUID,
        document_id: UUID,
        stage: str,
        external_ai_authorized: bool | None,
        access_token: str,
    ) -> dict[str, Any]:
        result = await self._request(
            "POST",
            "/rpc/retry_historical_document_job",
            access_token,
            json_body={
                "p_company_id": str(company_id),
                "p_document_id": str(document_id),
                "p_stage": stage,
                "p_external_ai_authorized": external_ai_authorized,
            },
        )
        return result if isinstance(result, dict) else {}

    async def cancel_historical_document_job_rpc(
        self,
        *,
        company_id: UUID,
        document_id: UUID,
        access_token: str,
    ) -> dict[str, Any]:
        result = await self._request(
            "POST",
            "/rpc/cancel_historical_document_job",
            access_token,
            json_body={
                "p_company_id": str(company_id),
                "p_document_id": str(document_id),
            },
        )
        return result if isinstance(result, dict) else {}

    async def save_historical_extraction_review_rpc(
        self,
        *,
        company_id: UUID,
        document_id: UUID,
        expected_version: int,
        metadata: dict[str, Any],
        items: list[dict[str, Any]],
        review_notes: str | None,
        access_token: str,
    ) -> dict[str, Any]:
        result = await self._request(
            "POST",
            "/rpc/save_historical_extraction_review",
            access_token,
            json_body={
                "p_company_id": str(company_id),
                "p_document_id": str(document_id),
                "p_expected_version": expected_version,
                "p_metadata": metadata,
                "p_items": items,
                "p_review_notes": review_notes,
            },
        )
        return result if isinstance(result, dict) else {}

    async def approve_or_reject_historical_extraction_rpc(
        self,
        *,
        company_id: UUID,
        document_id: UUID,
        decision: str,
        expected_version: int,
        review_notes: str | None,
        access_token: str,
    ) -> dict[str, Any]:
        result = await self._request(
            "POST",
            "/rpc/approve_or_reject_historical_extraction",
            access_token,
            json_body={
                "p_company_id": str(company_id),
                "p_document_id": str(document_id),
                "p_decision": decision,
                "p_expected_version": expected_version,
                "p_review_notes": review_notes,
            },
        )
        return result if isinstance(result, dict) else {}

    async def set_historical_document_active_state_rpc(
        self,
        *,
        company_id: UUID,
        document_id: UUID,
        is_active: bool,
        access_token: str,
    ) -> dict[str, Any]:
        result = await self._request(
            "POST",
            "/rpc/set_historical_document_active_state",
            access_token,
            json_body={
                "p_company_id": str(company_id),
                "p_document_id": str(document_id),
                "p_is_active": is_active,
            },
        )
        return result if isinstance(result, dict) else {}

    async def delete_historical_document_rpc(
        self,
        *,
        company_id: UUID,
        document_id: UUID,
        access_token: str,
    ) -> dict[str, Any]:
        result = await self._request(
            "POST",
            "/rpc/delete_historical_document",
            access_token,
            json_body={
                "p_company_id": str(company_id),
                "p_document_id": str(document_id),
            },
        )
        return result if isinstance(result, dict) else {}

    async def hybrid_search_historical_chunks_rpc(
        self,
        *,
        company_id: UUID,
        query_text: str,
        exact_terms: list[str],
        query_embedding_text: str | None,
        embedding_config_version: str,
        date_from: str | None,
        date_to: str | None,
        chunk_types: list[str] | None,
        review_statuses: list[str] | None,
        limit: int,
        rrf_k: int,
        access_token: str,
    ) -> list[dict[str, Any]]:
        result = await self._request(
            "POST",
            "/rpc/hybrid_search_historical_chunks",
            access_token,
            json_body={
                "p_company_id": str(company_id),
                "p_query_text": query_text,
                "p_exact_terms": exact_terms,
                "p_query_embedding_text": query_embedding_text,
                "p_embedding_config_version": embedding_config_version,
                "p_date_from": date_from,
                "p_date_to": date_to,
                "p_chunk_types": chunk_types,
                "p_review_statuses": review_statuses,
                "p_limit": limit,
                "p_rrf_k": rrf_k,
            },
        )
        return result if isinstance(result, list) else []

    async def claim_historical_processing_job_rpc(
        self,
        *,
        worker_id: str,
        lease_seconds: int,
        per_tenant_limit: int,
        expires_at_epoch: int,
        key_id: str,
        attestation_hmac: str,
        worker_token: str,
    ) -> dict[str, Any] | None:
        result = await self._request(
            "POST",
            "/rpc/claim_historical_processing_job",
            worker_token,
            json_body={
                "p_worker_id": worker_id,
                "p_lease_seconds": lease_seconds,
                "p_per_tenant_limit": per_tenant_limit,
                "p_expires_at_epoch": expires_at_epoch,
                "p_key_id": key_id,
                "p_attestation_hmac": attestation_hmac,
            },
        )
        return result if isinstance(result, dict) and "job" in result else None

    async def heartbeat_historical_processing_job_rpc(
        self,
        *,
        job_id: UUID,
        worker_id: str,
        lease_seconds: int,
        progress_pct: int,
        progress_message: str,
        expires_at_epoch: int,
        key_id: str,
        attestation_hmac: str,
        worker_token: str,
    ) -> dict[str, Any]:
        result = await self._request(
            "POST",
            "/rpc/heartbeat_historical_processing_job",
            worker_token,
            json_body={
                "p_job_id": str(job_id),
                "p_worker_id": worker_id,
                "p_lease_seconds": lease_seconds,
                "p_progress_pct": progress_pct,
                "p_progress_message": progress_message,
                "p_expires_at_epoch": expires_at_epoch,
                "p_key_id": key_id,
                "p_attestation_hmac": attestation_hmac,
            },
        )
        return result if isinstance(result, dict) else {}

    async def persist_historical_extraction_result_rpc(
        self,
        *,
        job_id: UUID,
        worker_id: str,
        page_count: int,
        ocr_used: bool,
        ocr_status: str,
        extraction_confidence: float,
        extraction: dict[str, Any],
        items: list[dict[str, Any]],
        expires_at_epoch: int,
        key_id: str,
        attestation_hmac: str,
        worker_token: str,
    ) -> dict[str, Any]:
        result = await self._request(
            "POST",
            "/rpc/persist_historical_extraction_result",
            worker_token,
            json_body={
                "p_job_id": str(job_id),
                "p_worker_id": worker_id,
                "p_page_count": page_count,
                "p_ocr_used": ocr_used,
                "p_ocr_status": ocr_status,
                "p_extraction_confidence": extraction_confidence,
                "p_extraction": extraction,
                "p_items": items,
                "p_expires_at_epoch": expires_at_epoch,
                "p_key_id": key_id,
                "p_attestation_hmac": attestation_hmac,
            },
        )
        return result if isinstance(result, dict) else {}

    async def persist_historical_chunks_and_embeddings_rpc(
        self,
        *,
        job_id: UUID,
        worker_id: str,
        chunks: list[dict[str, Any]],
        expires_at_epoch: int,
        key_id: str,
        attestation_hmac: str,
        worker_token: str,
    ) -> dict[str, Any]:
        result = await self._request(
            "POST",
            "/rpc/persist_historical_chunks_and_embeddings",
            worker_token,
            json_body={
                "p_job_id": str(job_id),
                "p_worker_id": worker_id,
                "p_chunks": chunks,
                "p_expires_at_epoch": expires_at_epoch,
                "p_key_id": key_id,
                "p_attestation_hmac": attestation_hmac,
            },
        )
        return result if isinstance(result, dict) else {}

    async def fail_historical_processing_job_rpc(
        self,
        *,
        job_id: UUID,
        worker_id: str,
        error_code: str,
        error_message: str,
        retryable: bool,
        expires_at_epoch: int,
        key_id: str,
        attestation_hmac: str,
        worker_token: str,
    ) -> dict[str, Any]:
        result = await self._request(
            "POST",
            "/rpc/fail_historical_processing_job",
            worker_token,
            json_body={
                "p_job_id": str(job_id),
                "p_worker_id": worker_id,
                "p_error_code": error_code,
                "p_error_message": error_message,
                "p_retryable": retryable,
                "p_expires_at_epoch": expires_at_epoch,
                "p_key_id": key_id,
                "p_attestation_hmac": attestation_hmac,
            },
        )
        return result if isinstance(result, dict) else {}

    async def worker_record_ai_usage_begin_rpc(
        self,
        *,
        job_id: UUID,
        request_id: UUID,
        operation_type: str,
        provider: str,
        model: str,
        reserved_tokens: int,
        lease_seconds: int,
        expires_at_epoch: int,
        ai_key_id: str,
        ai_hmac: str,
        worker_key_id: str,
        worker_hmac: str,
        worker_token: str,
    ) -> dict[str, Any]:
        result = await self._request(
            "POST",
            "/rpc/worker_record_ai_usage_begin",
            worker_token,
            json_body={
                "p_job_id": str(job_id),
                "p_request_id": str(request_id),
                "p_operation_type": operation_type,
                "p_provider": provider,
                "p_model": model,
                "p_reserved_tokens": reserved_tokens,
                "p_lease_seconds": lease_seconds,
                "p_expires_at_epoch": expires_at_epoch,
                "p_ai_key_id": ai_key_id,
                "p_ai_attestation_hmac": ai_hmac,
                "p_worker_key_id": worker_key_id,
                "p_worker_attestation_hmac": worker_hmac,
            },
        )
        return result if isinstance(result, dict) else {}

    async def worker_record_ai_usage_complete_rpc(
        self,
        *,
        job_id: UUID,
        request_id: UUID,
        status_value: str,
        provider: str,
        model: str,
        input_tokens: int | None,
        output_tokens: int | None,
        total_tokens: int | None,
        estimated_cost_usd: Any,
        attempt_count: int,
        usage_is_partial: bool,
        duration_ms: int | None,
        error_category: str | None,
        expires_at_epoch: int,
        ai_key_id: str,
        ai_hmac: str,
        worker_key_id: str,
        worker_hmac: str,
        worker_token: str,
    ) -> dict[str, Any]:
        result = await self._request(
            "POST",
            "/rpc/worker_record_ai_usage_complete",
            worker_token,
            json_body={
                "p_job_id": str(job_id),
                "p_request_id": str(request_id),
                "p_status": status_value,
                "p_provider": provider,
                "p_model": model,
                "p_input_tokens": input_tokens,
                "p_output_tokens": output_tokens,
                "p_total_tokens": total_tokens,
                "p_estimated_cost_usd": (
                    f"{estimated_cost_usd:.6f}" if estimated_cost_usd is not None else None
                ),
                "p_attempt_count": attempt_count,
                "p_usage_is_partial": usage_is_partial,
                "p_duration_ms": duration_ms,
                "p_error_category": error_category,
                "p_expires_at_epoch": expires_at_epoch,
                "p_ai_key_id": ai_key_id,
                "p_ai_attestation_hmac": ai_hmac,
                "p_worker_key_id": worker_key_id,
                "p_worker_attestation_hmac": worker_hmac,
            },
        )
        return result if isinstance(result, dict) else {}

    async def list_cleanable_finalization_attempts_rpc(
        self,
        *,
        company_id: UUID,
        quotation_id: UUID,
        access_token: str,
    ) -> list[dict[str, Any]]:
        result = await self._request(
            "POST",
            "/rpc/list_cleanable_finalization_attempts",
            access_token,
            json_body={
                "p_company_id": str(company_id),
                "p_quotation_id": str(quotation_id),
            },
        )
        return result if isinstance(result, list) else []

    async def mark_finalization_attempt_cleaned_rpc(
        self,
        *,
        company_id: UUID,
        quotation_id: UUID,
        attempt_id: UUID,
        access_token: str,
    ) -> dict[str, Any]:
        result = await self._request(
            "POST",
            "/rpc/mark_finalization_attempt_cleaned",
            access_token,
            json_body={
                "p_company_id": str(company_id),
                "p_quotation_id": str(quotation_id),
                "p_attempt_id": str(attempt_id),
            },
        )
        return result if isinstance(result, dict) else {}

    # =========================================================================
    # Historical Document Intelligence (Milestone 4.2)
    # =========================================================================
    async def create_historical_document_with_job_rpc(
        self,
        *,
        company_id: UUID,
        document_id: UUID,
        title: str,
        original_filename: str,
        safe_filename: str,
        file_extension: str,
        mime_type: str,
        file_size_bytes: int,
        sha256_hash: str,
        storage_path: str,
        document_date: str | None,
        source_reference: str | None,
        external_ai_authorized: bool,
        access_token: str,
    ) -> dict[str, Any]:
        result = await self._request(
            "POST",
            "/rpc/create_historical_document_with_job",
            access_token,
            json_body={
                "p_company_id": str(company_id),
                "p_document_id": str(document_id),
                "p_title": title,
                "p_original_filename": original_filename,
                "p_safe_filename": safe_filename,
                "p_file_extension": file_extension,
                "p_mime_type": mime_type,
                "p_file_size_bytes": file_size_bytes,
                "p_sha256_hash": sha256_hash,
                "p_storage_path": storage_path,
                "p_document_date": document_date,
                "p_source_reference": source_reference,
                "p_external_ai_authorized": external_ai_authorized,
            },
        )
        if isinstance(result, dict) and "document" in result:
            return result
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="Unexpected response while registering historical document.",
        )

    async def list_historical_documents(
        self,
        *,
        company_id: UUID,
        access_token: str,
        search: str | None = None,
        processing_status: str | None = None,
        review_status: str | None = None,
        is_active: bool | None = True,
        page: int = 1,
        page_size: int = 20,
    ) -> tuple[list[dict[str, Any]], int]:
        offset = max(0, (page - 1) * page_size)
        params: dict[str, str] = {
            "company_id": f"eq.{company_id}",
            "select": (
                "id,company_id,title,original_filename,safe_filename,file_extension,mime_type,"
                "file_size_bytes,sha256_hash,document_date,source_reference,external_ai_authorized,"
                "processing_status,extraction_status,review_status,indexing_status,page_count,"
                "ocr_used,ocr_status,extraction_confidence,attempt_count,last_error_code,"
                "last_error_message,reviewed_by,reviewed_at,review_notes,is_active,version,"
                "created_at,updated_at"
            ),
            "order": "created_at.desc,id.desc",
            "limit": str(page_size),
            "offset": str(offset),
        }
        if is_active is not None:
            params["is_active"] = f"eq.{'true' if is_active else 'false'}"
        if processing_status:
            params["processing_status"] = f"eq.{processing_status}"
        if review_status:
            params["review_status"] = f"eq.{review_status}"
        if search:
            sanitized = "".join(
                ch for ch in search.strip() if ch not in {",", "(", ")", "*", "%", "\\", "\x00"}
            ).strip()
            if sanitized:
                params["or"] = f"(title.ilike.*{sanitized}*,source_reference.ilike.*{sanitized}*,original_filename.ilike.*{sanitized}*)"

        rows, headers = await self._request_with_headers(
            "GET",
            "/historical_documents",
            access_token,
            params=params,
            extra_headers={"Prefer": "count=exact"},
        )
        items = rows if isinstance(rows, list) else []
        total = len(items)
        content_range = headers.get("content-range") or headers.get("Content-Range")
        if content_range and "/" in content_range:
            tail = content_range.rsplit("/", 1)[-1].strip()
            if tail.isdigit():
                total = int(tail)
        return items, total

    async def get_historical_document_row(
        self,
        *,
        company_id: UUID,
        document_id: UUID,
        access_token: str,
    ) -> dict[str, Any] | None:
        rows = await self._request(
            "GET",
            "/historical_documents",
            access_token,
            params={
                "company_id": f"eq.{company_id}",
                "id": f"eq.{document_id}",
                "select": "*",
                "limit": "1",
            },
        )
        return rows[0] if isinstance(rows, list) and rows else None

    async def get_historical_document_detail(
        self,
        *,
        company_id: UUID,
        document_id: UUID,
        access_token: str,
    ) -> dict[str, Any] | None:
        doc = await self.get_historical_document_row(
            company_id=company_id,
            document_id=document_id,
            access_token=access_token,
        )
        if not doc:
            return None

        jobs = await self._request(
            "GET",
            "/historical_processing_jobs",
            access_token,
            params={
                "company_id": f"eq.{company_id}",
                "document_id": f"eq.{document_id}",
                "select": "*",
                "order": "created_at.desc",
                "limit": "1",
            },
        )
        extractions = await self._request(
            "GET",
            "/historical_quotation_extractions",
            access_token,
            params={
                "company_id": f"eq.{company_id}",
                "document_id": f"eq.{document_id}",
                "select": "*",
                "limit": "1",
            },
        )
        items = await self._request(
            "GET",
            "/historical_quotation_items",
            access_token,
            params={
                "company_id": f"eq.{company_id}",
                "document_id": f"eq.{document_id}",
                "select": "*",
                "order": "line_index.asc",
            },
        )
        _, chunk_headers = await self._request_with_headers(
            "GET",
            "/historical_document_chunks",
            access_token,
            params={
                "company_id": f"eq.{company_id}",
                "document_id": f"eq.{document_id}",
                "select": "id",
                "limit": "1",
            },
            extra_headers={"Prefer": "count=exact"},
        )
        chunk_count = 0
        cr = chunk_headers.get("content-range") or chunk_headers.get("Content-Range")
        if cr and "/" in cr and cr.rsplit("/", 1)[-1].strip().isdigit():
            chunk_count = int(cr.rsplit("/", 1)[-1].strip())

        return {
            "document": doc,
            "latest_job": jobs[0] if isinstance(jobs, list) and jobs else None,
            "extraction": extractions[0] if isinstance(extractions, list) and extractions else None,
            "items": items if isinstance(items, list) else [],
            "chunk_count": chunk_count,
        }

    async def retry_historical_document_job_rpc(
        self,
        *,
        company_id: UUID,
        document_id: UUID,
        stage: str,
        external_ai_authorized: bool | None,
        access_token: str,
    ) -> dict[str, Any]:
        result = await self._request(
            "POST",
            "/rpc/retry_historical_document_job",
            access_token,
            json_body={
                "p_company_id": str(company_id),
                "p_document_id": str(document_id),
                "p_stage": stage,
                "p_external_ai_authorized": external_ai_authorized,
            },
        )
        return result if isinstance(result, dict) else {}

    async def cancel_historical_document_job_rpc(
        self,
        *,
        company_id: UUID,
        document_id: UUID,
        access_token: str,
    ) -> dict[str, Any]:
        result = await self._request(
            "POST",
            "/rpc/cancel_historical_document_job",
            access_token,
            json_body={
                "p_company_id": str(company_id),
                "p_document_id": str(document_id),
            },
        )
        return result if isinstance(result, dict) else {}

    async def save_historical_extraction_review_rpc(
        self,
        *,
        company_id: UUID,
        document_id: UUID,
        expected_version: int,
        metadata: dict[str, Any],
        items: list[dict[str, Any]],
        review_notes: str | None,
        access_token: str,
    ) -> dict[str, Any]:
        result = await self._request(
            "POST",
            "/rpc/save_historical_extraction_review",
            access_token,
            json_body={
                "p_company_id": str(company_id),
                "p_document_id": str(document_id),
                "p_expected_version": expected_version,
                "p_metadata": metadata,
                "p_items": items,
                "p_review_notes": review_notes,
            },
        )
        return result if isinstance(result, dict) else {}

    async def approve_or_reject_historical_extraction_rpc(
        self,
        *,
        company_id: UUID,
        document_id: UUID,
        decision: str,
        expected_version: int,
        review_notes: str | None,
        access_token: str,
    ) -> dict[str, Any]:
        result = await self._request(
            "POST",
            "/rpc/approve_or_reject_historical_extraction",
            access_token,
            json_body={
                "p_company_id": str(company_id),
                "p_document_id": str(document_id),
                "p_decision": decision,
                "p_expected_version": expected_version,
                "p_review_notes": review_notes,
            },
        )
        return result if isinstance(result, dict) else {}

    async def set_historical_document_active_state_rpc(
        self,
        *,
        company_id: UUID,
        document_id: UUID,
        is_active: bool,
        access_token: str,
    ) -> dict[str, Any]:
        result = await self._request(
            "POST",
            "/rpc/set_historical_document_active_state",
            access_token,
            json_body={
                "p_company_id": str(company_id),
                "p_document_id": str(document_id),
                "p_is_active": is_active,
            },
        )
        return result if isinstance(result, dict) else {}

    async def delete_historical_document_rpc(
        self,
        *,
        company_id: UUID,
        document_id: UUID,
        access_token: str,
    ) -> dict[str, Any]:
        result = await self._request(
            "POST",
            "/rpc/delete_historical_document",
            access_token,
            json_body={
                "p_company_id": str(company_id),
                "p_document_id": str(document_id),
            },
        )
        return result if isinstance(result, dict) else {}

    async def hybrid_search_historical_chunks_rpc(
        self,
        *,
        company_id: UUID,
        query_text: str,
        exact_terms: list[str],
        query_embedding_text: str | None,
        embedding_config_version: str,
        date_from: str | None,
        date_to: str | None,
        chunk_types: list[str] | None,
        review_statuses: list[str] | None,
        limit: int,
        rrf_k: int,
        access_token: str,
    ) -> list[dict[str, Any]]:
        result = await self._request(
            "POST",
            "/rpc/hybrid_search_historical_chunks",
            access_token,
            json_body={
                "p_company_id": str(company_id),
                "p_query_text": query_text,
                "p_exact_terms": exact_terms,
                "p_query_embedding_text": query_embedding_text,
                "p_embedding_config_version": embedding_config_version,
                "p_date_from": date_from,
                "p_date_to": date_to,
                "p_chunk_types": chunk_types,
                "p_review_statuses": review_statuses,
                "p_limit": limit,
                "p_rrf_k": rrf_k,
            },
        )
        return result if isinstance(result, list) else []

    async def claim_historical_processing_job_rpc(
        self,
        *,
        worker_id: str,
        lease_seconds: int,
        per_tenant_limit: int,
        expires_at_epoch: int,
        key_id: str,
        attestation_hmac: str,
        worker_token: str,
    ) -> dict[str, Any] | None:
        result = await self._request(
            "POST",
            "/rpc/claim_historical_processing_job",
            worker_token,
            json_body={
                "p_worker_id": worker_id,
                "p_lease_seconds": lease_seconds,
                "p_per_tenant_limit": per_tenant_limit,
                "p_expires_at_epoch": expires_at_epoch,
                "p_key_id": key_id,
                "p_attestation_hmac": attestation_hmac,
            },
        )
        return result if isinstance(result, dict) and "job" in result else None

    async def heartbeat_historical_processing_job_rpc(
        self,
        *,
        job_id: UUID,
        worker_id: str,
        lease_seconds: int,
        progress_pct: int,
        progress_message: str,
        expires_at_epoch: int,
        key_id: str,
        attestation_hmac: str,
        worker_token: str,
    ) -> dict[str, Any]:
        result = await self._request(
            "POST",
            "/rpc/heartbeat_historical_processing_job",
            worker_token,
            json_body={
                "p_job_id": str(job_id),
                "p_worker_id": worker_id,
                "p_lease_seconds": lease_seconds,
                "p_progress_pct": progress_pct,
                "p_progress_message": progress_message,
                "p_expires_at_epoch": expires_at_epoch,
                "p_key_id": key_id,
                "p_attestation_hmac": attestation_hmac,
            },
        )
        return result if isinstance(result, dict) else {}

    async def persist_historical_extraction_result_rpc(
        self,
        *,
        job_id: UUID,
        worker_id: str,
        page_count: int,
        ocr_used: bool,
        ocr_status: str,
        extraction_confidence: float,
        extraction: dict[str, Any],
        items: list[dict[str, Any]],
        expires_at_epoch: int,
        key_id: str,
        attestation_hmac: str,
        worker_token: str,
    ) -> dict[str, Any]:
        result = await self._request(
            "POST",
            "/rpc/persist_historical_extraction_result",
            worker_token,
            json_body={
                "p_job_id": str(job_id),
                "p_worker_id": worker_id,
                "p_page_count": page_count,
                "p_ocr_used": ocr_used,
                "p_ocr_status": ocr_status,
                "p_extraction_confidence": extraction_confidence,
                "p_extraction": extraction,
                "p_items": items,
                "p_expires_at_epoch": expires_at_epoch,
                "p_key_id": key_id,
                "p_attestation_hmac": attestation_hmac,
            },
        )
        return result if isinstance(result, dict) else {}

    async def persist_historical_chunks_and_embeddings_rpc(
        self,
        *,
        job_id: UUID,
        worker_id: str,
        chunks: list[dict[str, Any]],
        expires_at_epoch: int,
        key_id: str,
        attestation_hmac: str,
        worker_token: str,
    ) -> dict[str, Any]:
        result = await self._request(
            "POST",
            "/rpc/persist_historical_chunks_and_embeddings",
            worker_token,
            json_body={
                "p_job_id": str(job_id),
                "p_worker_id": worker_id,
                "p_chunks": chunks,
                "p_expires_at_epoch": expires_at_epoch,
                "p_key_id": key_id,
                "p_attestation_hmac": attestation_hmac,
            },
        )
        return result if isinstance(result, dict) else {}

    async def fail_historical_processing_job_rpc(
        self,
        *,
        job_id: UUID,
        worker_id: str,
        error_code: str,
        error_message: str,
        retryable: bool,
        expires_at_epoch: int,
        key_id: str,
        attestation_hmac: str,
        worker_token: str,
    ) -> dict[str, Any]:
        result = await self._request(
            "POST",
            "/rpc/fail_historical_processing_job",
            worker_token,
            json_body={
                "p_job_id": str(job_id),
                "p_worker_id": worker_id,
                "p_error_code": error_code,
                "p_error_message": error_message,
                "p_retryable": retryable,
                "p_expires_at_epoch": expires_at_epoch,
                "p_key_id": key_id,
                "p_attestation_hmac": attestation_hmac,
            },
        )
        return result if isinstance(result, dict) else {}

    async def worker_record_ai_usage_begin_rpc(
        self,
        *,
        job_id: UUID,
        request_id: UUID,
        operation_type: str,
        provider: str,
        model: str,
        reserved_tokens: int,
        lease_seconds: int,
        expires_at_epoch: int,
        ai_key_id: str,
        ai_hmac: str,
        worker_key_id: str,
        worker_hmac: str,
        worker_token: str,
    ) -> dict[str, Any]:
        result = await self._request(
            "POST",
            "/rpc/worker_record_ai_usage_begin",
            worker_token,
            json_body={
                "p_job_id": str(job_id),
                "p_request_id": str(request_id),
                "p_operation_type": operation_type,
                "p_provider": provider,
                "p_model": model,
                "p_reserved_tokens": reserved_tokens,
                "p_lease_seconds": lease_seconds,
                "p_expires_at_epoch": expires_at_epoch,
                "p_ai_key_id": ai_key_id,
                "p_ai_attestation_hmac": ai_hmac,
                "p_worker_key_id": worker_key_id,
                "p_worker_attestation_hmac": worker_hmac,
            },
        )
        return result if isinstance(result, dict) else {}

    async def worker_record_ai_usage_complete_rpc(
        self,
        *,
        job_id: UUID,
        request_id: UUID,
        status_value: str,
        provider: str,
        model: str,
        input_tokens: int | None,
        output_tokens: int | None,
        total_tokens: int | None,
        estimated_cost_usd: Any,
        attempt_count: int,
        usage_is_partial: bool,
        duration_ms: int | None,
        error_category: str | None,
        expires_at_epoch: int,
        ai_key_id: str,
        ai_hmac: str,
        worker_key_id: str,
        worker_hmac: str,
        worker_token: str,
    ) -> dict[str, Any]:
        result = await self._request(
            "POST",
            "/rpc/worker_record_ai_usage_complete",
            worker_token,
            json_body={
                "p_job_id": str(job_id),
                "p_request_id": str(request_id),
                "p_status": status_value,
                "p_provider": provider,
                "p_model": model,
                "p_input_tokens": input_tokens,
                "p_output_tokens": output_tokens,
                "p_total_tokens": total_tokens,
                "p_estimated_cost_usd": (
                    f"{estimated_cost_usd:.6f}" if estimated_cost_usd is not None else None
                ),
                "p_attempt_count": attempt_count,
                "p_usage_is_partial": usage_is_partial,
                "p_duration_ms": duration_ms,
                "p_error_category": error_category,
                "p_expires_at_epoch": expires_at_epoch,
                "p_ai_key_id": ai_key_id,
                "p_ai_attestation_hmac": ai_hmac,
                "p_worker_key_id": worker_key_id,
                "p_worker_attestation_hmac": worker_hmac,
            },
        )
        return result if isinstance(result, dict) else {}

    async def finalize_and_issue_quotation_rpc(
        self,
        payload: dict[str, Any],
        access_token: str,
    ) -> dict[str, Any]:
        result = await self._request(
            "POST",
            "/rpc/finalize_and_issue_quotation",
            access_token,
            json_body=payload,
        )
        if isinstance(result, dict) and result.get("id"):
            return result
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="Unexpected response while finalizing quotation.",
        )

    async def get_quotation_document_snapshot(
        self,
        company_id: UUID,
        quotation_id: UUID,
        access_token: str,
    ) -> dict[str, Any] | None:
        rows = await self._request(
            "GET",
            "/quotation_document_snapshots",
            access_token,
            params={
                "company_id": f"eq.{company_id}",
                "quotation_id": f"eq.{quotation_id}",
                "select": (
                    "id,company_id,quotation_id,quotation_version,revision_number,quotation_number,"
                    "snapshot_payload,template_snapshot,company_snapshot,customer_snapshot,"
                    "advance_balance_snapshot,document_generator_version,"
                    "pdf_storage_path,pdf_sha256,pdf_size_bytes,"
                    "docx_storage_path,docx_sha256,docx_size_bytes,finalized_at,finalized_by"
                ),
                "limit": "1",
            },
        )
        if isinstance(rows, list) and rows:
            return rows[0]
        return None

    async def get_company_ai_usage_summary(
        self,
        *,
        company_id: UUID,
        access_token: str,
    ) -> dict[str, Any]:
        result = await self._request(
            "POST",
            "/rpc/get_company_ai_usage_summary",
            access_token,
            json_body={"p_company_id": str(company_id)},
        )
        if isinstance(result, dict):
            return result
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="Unexpected response while loading AI usage summary.",
        )

    async def upsert_company_ai_settings_rpc(
        self,
        *,
        company_id: UUID,
        is_ai_enabled: bool,
        monthly_request_limit: int,
        monthly_token_limit: int | None,
        max_concurrent_requests: int,
        access_token: str,
    ) -> dict[str, Any]:
        result = await self._request(
            "POST",
            "/rpc/upsert_company_ai_settings",
            access_token,
            json_body={
                "p_company_id": str(company_id),
                "p_is_ai_enabled": is_ai_enabled,
                "p_monthly_request_limit": monthly_request_limit,
                "p_monthly_token_limit": monthly_token_limit,
                "p_max_concurrent_requests": max_concurrent_requests,
            },
        )
        if isinstance(result, dict) and result.get("company_id"):
            return {
                "company_id": result["company_id"],
                "is_ai_enabled": result["is_ai_enabled"],
                "monthly_request_limit": result["monthly_request_limit"],
                "monthly_token_limit": result.get("monthly_token_limit"),
                "max_concurrent_requests": result["max_concurrent_requests"],
                "updated_at": result.get("updated_at"),
            }
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="Unexpected response while updating company AI settings.",
        )

    async def list_ai_usage_logs(
        self,
        *,
        company_id: UUID,
        access_token: str,
        limit: int = 25,
    ) -> list[dict[str, Any]]:
        rows = await self._request(
            "GET",
            "/ai_usage_logs",
            access_token,
            params={
                "company_id": f"eq.{company_id}",
                "select": (
                    "id,company_id,user_id,request_id,operation_type,provider,model,"
                    "reserved_tokens,input_tokens,output_tokens,total_tokens,estimated_cost_usd,"
                    "attempt_count,usage_is_partial,status,duration_ms,error_category,created_at,completed_at"
                ),
                "order": "created_at.desc",
                "limit": str(max(1, min(limit, 100))),
            },
        )
        return rows if isinstance(rows, list) else []

    async def record_ai_usage_begin(
        self,
        *,
        company_id: UUID,
        request_id: UUID,
        operation_type: str,
        provider: str,
        model: str,
        reserved_tokens: int,
        lease_seconds: int,
        expires_at_epoch: int,
        key_id: str,
        attestation_hmac: str,
        access_token: str,
    ) -> dict[str, Any]:
        result = await self._request(
            "POST",
            "/rpc/record_ai_usage_begin",
            access_token,
            json_body={
                "p_company_id": str(company_id),
                "p_request_id": str(request_id),
                "p_operation_type": operation_type,
                "p_provider": provider,
                "p_model": model,
                "p_reserved_tokens": reserved_tokens,
                "p_lease_seconds": lease_seconds,
                "p_expires_at_epoch": expires_at_epoch,
                "p_key_id": key_id,
                "p_attestation_hmac": attestation_hmac,
            },
        )
        if isinstance(result, dict) and result.get("id"):
            return result
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="Unexpected response while reserving AI usage slot.",
        )

    async def record_ai_usage_complete(
        self,
        *,
        company_id: UUID,
        request_id: UUID,
        status_value: str,
        provider: str,
        model: str,
        input_tokens: int | None,
        output_tokens: int | None,
        total_tokens: int | None,
        estimated_cost_usd: Any,
        attempt_count: int,
        usage_is_partial: bool,
        duration_ms: int | None,
        error_category: str | None,
        expires_at_epoch: int,
        key_id: str,
        attestation_hmac: str,
        access_token: str,
    ) -> dict[str, Any]:
        result = await self._request(
            "POST",
            "/rpc/record_ai_usage_complete",
            access_token,
            json_body={
                "p_company_id": str(company_id),
                "p_request_id": str(request_id),
                "p_status": status_value,
                "p_provider": provider,
                "p_model": model,
                "p_input_tokens": input_tokens,
                "p_output_tokens": output_tokens,
                "p_total_tokens": total_tokens,
                "p_estimated_cost_usd": (
                    f"{estimated_cost_usd:.6f}" if estimated_cost_usd is not None else None
                ),
                "p_attempt_count": attempt_count,
                "p_usage_is_partial": usage_is_partial,
                "p_duration_ms": duration_ms,
                "p_error_category": error_category,
                "p_expires_at_epoch": expires_at_epoch,
                "p_key_id": key_id,
                "p_attestation_hmac": attestation_hmac,
            },
        )
        return result if isinstance(result, dict) else {}

    # =========================================================================
    # Historical Document Intelligence (Milestone 4.2)
    # =========================================================================
    async def create_historical_document_with_job_rpc(
        self,
        *,
        company_id: UUID,
        document_id: UUID,
        title: str,
        original_filename: str,
        safe_filename: str,
        file_extension: str,
        mime_type: str,
        file_size_bytes: int,
        sha256_hash: str,
        storage_path: str,
        document_date: str | None,
        source_reference: str | None,
        external_ai_authorized: bool,
        access_token: str,
    ) -> dict[str, Any]:
        result = await self._request(
            "POST",
            "/rpc/create_historical_document_with_job",
            access_token,
            json_body={
                "p_company_id": str(company_id),
                "p_document_id": str(document_id),
                "p_title": title,
                "p_original_filename": original_filename,
                "p_safe_filename": safe_filename,
                "p_file_extension": file_extension,
                "p_mime_type": mime_type,
                "p_file_size_bytes": file_size_bytes,
                "p_sha256_hash": sha256_hash,
                "p_storage_path": storage_path,
                "p_document_date": document_date,
                "p_source_reference": source_reference,
                "p_external_ai_authorized": external_ai_authorized,
            },
        )
        if isinstance(result, dict) and "document" in result:
            return result
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="Unexpected response while registering historical document.",
        )

    async def list_historical_documents(
        self,
        *,
        company_id: UUID,
        access_token: str,
        search: str | None = None,
        processing_status: str | None = None,
        review_status: str | None = None,
        is_active: bool | None = True,
        page: int = 1,
        page_size: int = 20,
    ) -> tuple[list[dict[str, Any]], int]:
        offset = max(0, (page - 1) * page_size)
        params: dict[str, str] = {
            "company_id": f"eq.{company_id}",
            "select": (
                "id,company_id,title,original_filename,safe_filename,file_extension,mime_type,"
                "file_size_bytes,sha256_hash,document_date,source_reference,external_ai_authorized,"
                "processing_status,extraction_status,review_status,indexing_status,page_count,"
                "ocr_used,ocr_status,extraction_confidence,attempt_count,last_error_code,"
                "last_error_message,reviewed_by,reviewed_at,review_notes,is_active,version,"
                "created_at,updated_at"
            ),
            "order": "created_at.desc,id.desc",
            "limit": str(page_size),
            "offset": str(offset),
        }
        if is_active is not None:
            params["is_active"] = f"eq.{'true' if is_active else 'false'}"
        if processing_status:
            params["processing_status"] = f"eq.{processing_status}"
        if review_status:
            params["review_status"] = f"eq.{review_status}"
        if search:
            sanitized = "".join(
                ch for ch in search.strip() if ch not in {",", "(", ")", "*", "%", "\\", "\x00"}
            ).strip()
            if sanitized:
                params["or"] = f"(title.ilike.*{sanitized}*,source_reference.ilike.*{sanitized}*,original_filename.ilike.*{sanitized}*)"

        rows, headers = await self._request_with_headers(
            "GET",
            "/historical_documents",
            access_token,
            params=params,
            extra_headers={"Prefer": "count=exact"},
        )
        items = rows if isinstance(rows, list) else []
        total = len(items)
        content_range = headers.get("content-range") or headers.get("Content-Range")
        if content_range and "/" in content_range:
            tail = content_range.rsplit("/", 1)[-1].strip()
            if tail.isdigit():
                total = int(tail)
        return items, total

    async def get_historical_document_row(
        self,
        *,
        company_id: UUID,
        document_id: UUID,
        access_token: str,
    ) -> dict[str, Any] | None:
        rows = await self._request(
            "GET",
            "/historical_documents",
            access_token,
            params={
                "company_id": f"eq.{company_id}",
                "id": f"eq.{document_id}",
                "select": "*",
                "limit": "1",
            },
        )
        return rows[0] if isinstance(rows, list) and rows else None

    async def get_historical_document_detail(
        self,
        *,
        company_id: UUID,
        document_id: UUID,
        access_token: str,
    ) -> dict[str, Any] | None:
        doc = await self.get_historical_document_row(
            company_id=company_id,
            document_id=document_id,
            access_token=access_token,
        )
        if not doc:
            return None

        jobs = await self._request(
            "GET",
            "/historical_processing_jobs",
            access_token,
            params={
                "company_id": f"eq.{company_id}",
                "document_id": f"eq.{document_id}",
                "select": "*",
                "order": "created_at.desc",
                "limit": "1",
            },
        )
        extractions = await self._request(
            "GET",
            "/historical_quotation_extractions",
            access_token,
            params={
                "company_id": f"eq.{company_id}",
                "document_id": f"eq.{document_id}",
                "select": "*",
                "limit": "1",
            },
        )
        items = await self._request(
            "GET",
            "/historical_quotation_items",
            access_token,
            params={
                "company_id": f"eq.{company_id}",
                "document_id": f"eq.{document_id}",
                "select": "*",
                "order": "line_index.asc",
            },
        )
        _, chunk_headers = await self._request_with_headers(
            "GET",
            "/historical_document_chunks",
            access_token,
            params={
                "company_id": f"eq.{company_id}",
                "document_id": f"eq.{document_id}",
                "select": "id",
                "limit": "1",
            },
            extra_headers={"Prefer": "count=exact"},
        )
        chunk_count = 0
        cr = chunk_headers.get("content-range") or chunk_headers.get("Content-Range")
        if cr and "/" in cr and cr.rsplit("/", 1)[-1].strip().isdigit():
            chunk_count = int(cr.rsplit("/", 1)[-1].strip())

        return {
            "document": doc,
            "latest_job": jobs[0] if isinstance(jobs, list) and jobs else None,
            "extraction": extractions[0] if isinstance(extractions, list) and extractions else None,
            "items": items if isinstance(items, list) else [],
            "chunk_count": chunk_count,
        }

    async def retry_historical_document_job_rpc(
        self,
        *,
        company_id: UUID,
        document_id: UUID,
        stage: str,
        external_ai_authorized: bool | None,
        access_token: str,
    ) -> dict[str, Any]:
        result = await self._request(
            "POST",
            "/rpc/retry_historical_document_job",
            access_token,
            json_body={
                "p_company_id": str(company_id),
                "p_document_id": str(document_id),
                "p_stage": stage,
                "p_external_ai_authorized": external_ai_authorized,
            },
        )
        return result if isinstance(result, dict) else {}

    async def cancel_historical_document_job_rpc(
        self,
        *,
        company_id: UUID,
        document_id: UUID,
        access_token: str,
    ) -> dict[str, Any]:
        result = await self._request(
            "POST",
            "/rpc/cancel_historical_document_job",
            access_token,
            json_body={
                "p_company_id": str(company_id),
                "p_document_id": str(document_id),
            },
        )
        return result if isinstance(result, dict) else {}

    async def save_historical_extraction_review_rpc(
        self,
        *,
        company_id: UUID,
        document_id: UUID,
        expected_version: int,
        metadata: dict[str, Any],
        items: list[dict[str, Any]],
        review_notes: str | None,
        access_token: str,
    ) -> dict[str, Any]:
        result = await self._request(
            "POST",
            "/rpc/save_historical_extraction_review",
            access_token,
            json_body={
                "p_company_id": str(company_id),
                "p_document_id": str(document_id),
                "p_expected_version": expected_version,
                "p_metadata": metadata,
                "p_items": items,
                "p_review_notes": review_notes,
            },
        )
        return result if isinstance(result, dict) else {}

    async def approve_or_reject_historical_extraction_rpc(
        self,
        *,
        company_id: UUID,
        document_id: UUID,
        decision: str,
        expected_version: int,
        review_notes: str | None,
        access_token: str,
    ) -> dict[str, Any]:
        result = await self._request(
            "POST",
            "/rpc/approve_or_reject_historical_extraction",
            access_token,
            json_body={
                "p_company_id": str(company_id),
                "p_document_id": str(document_id),
                "p_decision": decision,
                "p_expected_version": expected_version,
                "p_review_notes": review_notes,
            },
        )
        return result if isinstance(result, dict) else {}

    async def set_historical_document_active_state_rpc(
        self,
        *,
        company_id: UUID,
        document_id: UUID,
        is_active: bool,
        access_token: str,
    ) -> dict[str, Any]:
        result = await self._request(
            "POST",
            "/rpc/set_historical_document_active_state",
            access_token,
            json_body={
                "p_company_id": str(company_id),
                "p_document_id": str(document_id),
                "p_is_active": is_active,
            },
        )
        return result if isinstance(result, dict) else {}

    async def delete_historical_document_rpc(
        self,
        *,
        company_id: UUID,
        document_id: UUID,
        access_token: str,
    ) -> dict[str, Any]:
        result = await self._request(
            "POST",
            "/rpc/delete_historical_document",
            access_token,
            json_body={
                "p_company_id": str(company_id),
                "p_document_id": str(document_id),
            },
        )
        return result if isinstance(result, dict) else {}

    async def hybrid_search_historical_chunks_rpc(
        self,
        *,
        company_id: UUID,
        query_text: str,
        exact_terms: list[str],
        query_embedding_text: str | None,
        embedding_config_version: str,
        date_from: str | None,
        date_to: str | None,
        chunk_types: list[str] | None,
        review_statuses: list[str] | None,
        limit: int,
        rrf_k: int,
        access_token: str,
    ) -> list[dict[str, Any]]:
        result = await self._request(
            "POST",
            "/rpc/hybrid_search_historical_chunks",
            access_token,
            json_body={
                "p_company_id": str(company_id),
                "p_query_text": query_text,
                "p_exact_terms": exact_terms,
                "p_query_embedding_text": query_embedding_text,
                "p_embedding_config_version": embedding_config_version,
                "p_date_from": date_from,
                "p_date_to": date_to,
                "p_chunk_types": chunk_types,
                "p_review_statuses": review_statuses,
                "p_limit": limit,
                "p_rrf_k": rrf_k,
            },
        )
        return result if isinstance(result, list) else []

    async def claim_historical_processing_job_rpc(
        self,
        *,
        worker_id: str,
        lease_seconds: int,
        per_tenant_limit: int,
        expires_at_epoch: int,
        key_id: str,
        attestation_hmac: str,
        worker_token: str,
    ) -> dict[str, Any] | None:
        result = await self._request(
            "POST",
            "/rpc/claim_historical_processing_job",
            worker_token,
            json_body={
                "p_worker_id": worker_id,
                "p_lease_seconds": lease_seconds,
                "p_per_tenant_limit": per_tenant_limit,
                "p_expires_at_epoch": expires_at_epoch,
                "p_key_id": key_id,
                "p_attestation_hmac": attestation_hmac,
            },
        )
        return result if isinstance(result, dict) and "job" in result else None

    async def heartbeat_historical_processing_job_rpc(
        self,
        *,
        job_id: UUID,
        worker_id: str,
        lease_seconds: int,
        progress_pct: int,
        progress_message: str,
        expires_at_epoch: int,
        key_id: str,
        attestation_hmac: str,
        worker_token: str,
    ) -> dict[str, Any]:
        result = await self._request(
            "POST",
            "/rpc/heartbeat_historical_processing_job",
            worker_token,
            json_body={
                "p_job_id": str(job_id),
                "p_worker_id": worker_id,
                "p_lease_seconds": lease_seconds,
                "p_progress_pct": progress_pct,
                "p_progress_message": progress_message,
                "p_expires_at_epoch": expires_at_epoch,
                "p_key_id": key_id,
                "p_attestation_hmac": attestation_hmac,
            },
        )
        return result if isinstance(result, dict) else {}

    async def persist_historical_extraction_result_rpc(
        self,
        *,
        job_id: UUID,
        worker_id: str,
        page_count: int,
        ocr_used: bool,
        ocr_status: str,
        extraction_confidence: float,
        extraction: dict[str, Any],
        items: list[dict[str, Any]],
        expires_at_epoch: int,
        key_id: str,
        attestation_hmac: str,
        worker_token: str,
    ) -> dict[str, Any]:
        result = await self._request(
            "POST",
            "/rpc/persist_historical_extraction_result",
            worker_token,
            json_body={
                "p_job_id": str(job_id),
                "p_worker_id": worker_id,
                "p_page_count": page_count,
                "p_ocr_used": ocr_used,
                "p_ocr_status": ocr_status,
                "p_extraction_confidence": extraction_confidence,
                "p_extraction": extraction,
                "p_items": items,
                "p_expires_at_epoch": expires_at_epoch,
                "p_key_id": key_id,
                "p_attestation_hmac": attestation_hmac,
            },
        )
        return result if isinstance(result, dict) else {}

    async def persist_historical_chunks_and_embeddings_rpc(
        self,
        *,
        job_id: UUID,
        worker_id: str,
        chunks: list[dict[str, Any]],
        expires_at_epoch: int,
        key_id: str,
        attestation_hmac: str,
        worker_token: str,
    ) -> dict[str, Any]:
        result = await self._request(
            "POST",
            "/rpc/persist_historical_chunks_and_embeddings",
            worker_token,
            json_body={
                "p_job_id": str(job_id),
                "p_worker_id": worker_id,
                "p_chunks": chunks,
                "p_expires_at_epoch": expires_at_epoch,
                "p_key_id": key_id,
                "p_attestation_hmac": attestation_hmac,
            },
        )
        return result if isinstance(result, dict) else {}

    async def fail_historical_processing_job_rpc(
        self,
        *,
        job_id: UUID,
        worker_id: str,
        error_code: str,
        error_message: str,
        retryable: bool,
        expires_at_epoch: int,
        key_id: str,
        attestation_hmac: str,
        worker_token: str,
    ) -> dict[str, Any]:
        result = await self._request(
            "POST",
            "/rpc/fail_historical_processing_job",
            worker_token,
            json_body={
                "p_job_id": str(job_id),
                "p_worker_id": worker_id,
                "p_error_code": error_code,
                "p_error_message": error_message,
                "p_retryable": retryable,
                "p_expires_at_epoch": expires_at_epoch,
                "p_key_id": key_id,
                "p_attestation_hmac": attestation_hmac,
            },
        )
        return result if isinstance(result, dict) else {}

    async def worker_record_ai_usage_begin_rpc(
        self,
        *,
        job_id: UUID,
        request_id: UUID,
        operation_type: str,
        provider: str,
        model: str,
        reserved_tokens: int,
        lease_seconds: int,
        expires_at_epoch: int,
        ai_key_id: str,
        ai_hmac: str,
        worker_key_id: str,
        worker_hmac: str,
        worker_token: str,
    ) -> dict[str, Any]:
        result = await self._request(
            "POST",
            "/rpc/worker_record_ai_usage_begin",
            worker_token,
            json_body={
                "p_job_id": str(job_id),
                "p_request_id": str(request_id),
                "p_operation_type": operation_type,
                "p_provider": provider,
                "p_model": model,
                "p_reserved_tokens": reserved_tokens,
                "p_lease_seconds": lease_seconds,
                "p_expires_at_epoch": expires_at_epoch,
                "p_ai_key_id": ai_key_id,
                "p_ai_attestation_hmac": ai_hmac,
                "p_worker_key_id": worker_key_id,
                "p_worker_attestation_hmac": worker_hmac,
            },
        )
        return result if isinstance(result, dict) else {}

    async def worker_record_ai_usage_complete_rpc(
        self,
        *,
        job_id: UUID,
        request_id: UUID,
        status_value: str,
        provider: str,
        model: str,
        input_tokens: int | None,
        output_tokens: int | None,
        total_tokens: int | None,
        estimated_cost_usd: Any,
        attempt_count: int,
        usage_is_partial: bool,
        duration_ms: int | None,
        error_category: str | None,
        expires_at_epoch: int,
        ai_key_id: str,
        ai_hmac: str,
        worker_key_id: str,
        worker_hmac: str,
        worker_token: str,
    ) -> dict[str, Any]:
        result = await self._request(
            "POST",
            "/rpc/worker_record_ai_usage_complete",
            worker_token,
            json_body={
                "p_job_id": str(job_id),
                "p_request_id": str(request_id),
                "p_status": status_value,
                "p_provider": provider,
                "p_model": model,
                "p_input_tokens": input_tokens,
                "p_output_tokens": output_tokens,
                "p_total_tokens": total_tokens,
                "p_estimated_cost_usd": (
                    f"{estimated_cost_usd:.6f}" if estimated_cost_usd is not None else None
                ),
                "p_attempt_count": attempt_count,
                "p_usage_is_partial": usage_is_partial,
                "p_duration_ms": duration_ms,
                "p_error_category": error_category,
                "p_expires_at_epoch": expires_at_epoch,
                "p_ai_key_id": ai_key_id,
                "p_ai_attestation_hmac": ai_hmac,
                "p_worker_key_id": worker_key_id,
                "p_worker_attestation_hmac": worker_hmac,
            },
        )
        return result if isinstance(result, dict) else {}

    async def list_catalogue_item_embeddings(
        self,
        *,
        company_id: UUID,
        embedding_config_version: str,
        access_token: str,
    ) -> list[dict[str, Any]]:
        rows = await self._request(
            "GET",
            "/catalogue_item_embeddings",
            access_token,
            params={
                "company_id": f"eq.{company_id}",
                "embedding_config_version": f"eq.{embedding_config_version}",
                "select": "item_type,item_id,content_sha256,embedding_config_version",
                "limit": "5000",
            },
        )
        return rows if isinstance(rows, list) else []

    async def upsert_catalogue_item_embeddings_rpc(
        self,
        *,
        company_id: UUID,
        items: list[dict[str, Any]],
        access_token: str,
    ) -> int:
        res = await self._request(
            "POST",
            "/rpc/upsert_catalogue_item_embeddings",
            access_token,
            json_body={
                "p_company_id": str(company_id),
                "p_items": items,
            },
        )
        return int(res or 0)

    async def search_catalogue_item_embeddings_rpc(
        self,
        *,
        company_id: UUID,
        query_embeddings: list[dict[str, Any]],
        embedding_config_version: str,
        include_archived: bool,
        limit_per_query: int,
        access_token: str,
    ) -> list[dict[str, Any]]:
        res = await self._request(
            "POST",
            "/rpc/search_catalogue_item_embeddings",
            access_token,
            json_body={
                "p_company_id": str(company_id),
                "p_query_embeddings": query_embeddings,
                "p_embedding_config_version": embedding_config_version,
                "p_include_archived": include_archived,
                "p_limit_per_query": limit_per_query,
            },
        )
        return res if isinstance(res, list) else []

    # ------------------------------------------------------------------
    # Milestone 4.5 — Intelligent Rate Suggestions (zero N+1, zero PII)
    # ------------------------------------------------------------------

    async def get_company_rate_settings(
        self,
        company_id: UUID,
        access_token: str,
    ) -> dict[str, Any] | None:
        rows = await self._request(
            "GET",
            "/company_rate_settings",
            access_token,
            params={
                "company_id": f"eq.{company_id}",
                "select": "company_id,target_gross_margin_pct,stale_evidence_days,updated_at",
                "limit": "1",
            },
        )
        if isinstance(rows, list) and rows:
            return rows[0]
        return None

    async def upsert_company_rate_settings(
        self,
        company_id: UUID,
        target_gross_margin_pct: Any,
        stale_evidence_days: int,
        access_token: str,
    ) -> dict[str, Any] | None:
        res = await self._request(
            "POST",
            "/rpc/upsert_company_rate_settings",
            access_token,
            json_body={
                "p_company_id": str(company_id),
                "p_target_gross_margin_pct": (
                    str(target_gross_margin_pct) if target_gross_margin_pct is not None else None
                ),
                "p_stale_evidence_days": stale_evidence_days,
            },
        )
        return res if isinstance(res, dict) else None

    async def record_rate_suggestion_feedback(
        self,
        company_id: UUID,
        quotation_id: UUID | None,
        item_type: str,
        catalogue_item_id: UUID | None,
        decision: str,
        suggested_rate: Any,
        chosen_rate: Any,
        currency_code: str,
        confidence_category: str,
        evidence_count: int,
        access_token: str,
    ) -> str:
        res = await self._request(
            "POST",
            "/rpc/record_rate_suggestion_feedback",
            access_token,
            json_body={
                "p_company_id": str(company_id),
                "p_quotation_id": str(quotation_id) if quotation_id else None,
                "p_item_type": item_type,
                "p_catalogue_item_id": str(catalogue_item_id) if catalogue_item_id else None,
                "p_decision": decision,
                "p_suggested_rate": str(suggested_rate) if suggested_rate is not None else None,
                "p_chosen_rate": str(chosen_rate) if chosen_rate is not None else None,
                "p_currency_code": currency_code,
                "p_confidence_category": confidence_category,
                "p_evidence_count": evidence_count,
            },
        )
        return str(res)

    async def list_rate_evidence_quotation_items(
        self,
        company_id: UUID,
        access_token: str,
        exclude_quotation_id: UUID | None = None,
    ) -> list[dict[str, Any]]:
        """Batch-fetch eligible quotation line items (non-draft, non-rejected, active, latest revision, zero PII)."""
        q_params: dict[str, str] = {
            "company_id": f"eq.{company_id}",
            "is_active": "eq.true",
            "is_latest_revision": "eq.true",
            "status": "in.(accepted,sent)",
            "select": (
                "id,quotation_number,status,quotation_date,currency_code,"
                "gst_pricing_mode,root_quotation_id,revision_number,is_active,"
                "is_latest_revision,quote_discount_amount,net_before_quote_discount"
            ),
            "order": "quotation_date.desc",
            "limit": "200",
        }
        if exclude_quotation_id is not None:
            q_params["id"] = f"neq.{exclude_quotation_id}"

        quotes = await self._request("GET", "/quotations", access_token, params=q_params)
        if not isinstance(quotes, list) or not quotes:
            return []

        q_map: dict[str, dict[str, Any]] = {}
        for q in quotes:
            if isinstance(q, dict) and q.get("id"):
                q_map[str(q["id"])] = q

        q_ids = ",".join(q_map.keys())
        items = await self._request(
            "GET",
            "/quotation_items",
            access_token,
            params={
                "company_id": f"eq.{company_id}",
                "quotation_id": f"in.({q_ids})",
                "select": (
                    "quotation_id,item_type,material_id,service_id,name,description,"
                    "unit_name,unit_symbol,quantity,unit_price,discount_type,"
                    "discount_value,gst_rate,line_taxable_amount"
                ),
                "limit": "2000",
            },
        )
        if not isinstance(items, list):
            return []

        out: list[dict[str, Any]] = []
        for it in items:
            if not isinstance(it, dict):
                continue
            q = q_map.get(str(it.get("quotation_id") or ""))
            if not q:
                continue
            net_before = q.get("net_before_quote_discount")
            q_disc = q.get("quote_discount_amount")
            ratio = None
            try:
                if net_before and q_disc and float(net_before) > 0 and float(q_disc) > 0:
                    ratio = str(float(q_disc) / float(net_before))
            except (TypeError, ValueError):
                ratio = None
            out.append(
                {
                    **it,
                    "quotation_number": q.get("quotation_number"),
                    "quotation_status": q.get("status"),
                    "quotation_date": q.get("quotation_date"),
                    "currency_code": q.get("currency_code"),
                    "gst_pricing_mode": q.get("gst_pricing_mode"),
                    "root_quotation_id": q.get("root_quotation_id"),
                    "revision_number": q.get("revision_number"),
                    "is_active": q.get("is_active"),
                    "is_latest_revision": q.get("is_latest_revision"),
                    "quote_discount_ratio": ratio,
                }
            )
        return out

    async def list_rate_evidence_historical_items(
        self,
        company_id: UUID,
        access_token: str,
    ) -> list[dict[str, Any]]:
        """Batch-fetch approved historical extraction items (zero customer PII, zero unapproved docs)."""
        docs = await self._request(
            "GET",
            "/historical_documents",
            access_token,
            params={
                "company_id": f"eq.{company_id}",
                "is_active": "eq.true",
                "review_status": "eq.approved",
                "select": "id,source_reference,document_date,review_status,is_active",
                "order": "document_date.desc.nullslast",
                "limit": "150",
            },
        )
        if not isinstance(docs, list) or not docs:
            return []

        doc_map = {str(d["id"]): d for d in docs if isinstance(d, dict) and d.get("id")}
        d_ids = ",".join(doc_map.keys())
        items = await self._request(
            "GET",
            "/historical_quotation_items",
            access_token,
            params={
                "company_id": f"eq.{company_id}",
                "document_id": f"in.({d_ids})",
                "select": (
                    "document_id,item_category,description,technical_specs,"
                    "unit_raw,unit_normalized,quantity_normalized,"
                    "unit_rate_normalized,currency_code,tax_rate_raw"
                ),
                "limit": "2000",
            },
        )
        if not isinstance(items, list):
            return []

        out: list[dict[str, Any]] = []
        for it in items:
            if not isinstance(it, dict):
                continue
            d = doc_map.get(str(it.get("document_id") or ""))
            if not d:
                continue
            out.append(
                {
                    **it,
                    "source_reference": d.get("source_reference"),
                    "document_date": d.get("document_date"),
                    "review_status": d.get("review_status"),
                    "doc_is_active": d.get("is_active"),
                }
            )
        return out

    # ── Milestone 4.6: Conversational AI Assistant ──────────────────────────

    async def list_assistant_conversations(
        self,
        *,
        company_id: UUID,
        access_token: str,
        page: int = 1,
        page_size: int = 20,
    ) -> tuple[list[dict[str, Any]], int]:
        offset = (page - 1) * page_size
        rows = await self._request(
            "GET",
            "/assistant_conversations",
            access_token,
            params={
                "company_id": f"eq.{company_id}",
                "is_archived": "eq.false",
                "order": "updated_at.desc",
                "limit": str(page_size),
                "offset": str(offset),
            },
        )
        items = rows if isinstance(rows, list) else []
        return items, len(items) if page == 1 and len(items) < page_size else offset + len(items)

    async def get_assistant_conversation(
        self,
        *,
        company_id: UUID,
        conversation_id: UUID,
        access_token: str,
    ) -> dict[str, Any] | None:
        rows = await self._request(
            "GET",
            "/assistant_conversations",
            access_token,
            params={
                "company_id": f"eq.{company_id}",
                "id": f"eq.{conversation_id}",
                "limit": "1",
            },
        )
        if isinstance(rows, list) and rows and isinstance(rows[0], dict):
            return rows[0]
        return None

    async def create_assistant_conversation(
        self,
        *,
        company_id: UUID,
        title: str,
        preferred_language: str,
        active_quotation_id: UUID | None,
        access_token: str,
    ) -> dict[str, Any] | None:
        res = await self._request(
            "POST",
            "/rpc/create_assistant_conversation",
            access_token,
            json_body={
                "p_company_id": str(company_id),
                "p_title": title,
                "p_preferred_language": preferred_language,
                "p_active_quotation_id": str(active_quotation_id) if active_quotation_id else None,
            },
        )
        return res if isinstance(res, dict) else None

    async def update_assistant_conversation(
        self,
        *,
        company_id: UUID,
        conversation_id: UUID,
        title: str | None,
        preferred_language: str | None,
        active_quotation_id: UUID | None,
        clear_active_quotation: bool,
        is_archived: bool | None,
        access_token: str,
    ) -> dict[str, Any] | None:
        res = await self._request(
            "POST",
            "/rpc/update_assistant_conversation",
            access_token,
            json_body={
                "p_company_id": str(company_id),
                "p_conversation_id": str(conversation_id),
                "p_title": title,
                "p_preferred_language": preferred_language,
                "p_active_quotation_id": str(active_quotation_id) if active_quotation_id else None,
                "p_clear_active_quotation": clear_active_quotation,
                "p_is_archived": is_archived,
            },
        )
        return res if isinstance(res, dict) else None

    async def delete_assistant_conversation(
        self,
        *,
        company_id: UUID,
        conversation_id: UUID,
        access_token: str,
    ) -> bool:
        res = await self._request(
            "POST",
            "/rpc/delete_assistant_conversation",
            access_token,
            json_body={
                "p_company_id": str(company_id),
                "p_conversation_id": str(conversation_id),
            },
        )
        return bool(res)

    async def list_assistant_messages(
        self,
        *,
        company_id: UUID,
        conversation_id: UUID,
        access_token: str,
        limit: int = 100,
    ) -> list[dict[str, Any]]:
        rows = await self._request(
            "GET",
            "/assistant_messages",
            access_token,
            params={
                "company_id": f"eq.{company_id}",
                "conversation_id": f"eq.{conversation_id}",
                "order": "created_at.asc",
                "limit": str(limit),
            },
        )
        return rows if isinstance(rows, list) else []

    async def get_pending_assistant_proposal(
        self,
        *,
        company_id: UUID,
        conversation_id: UUID,
        access_token: str,
    ) -> dict[str, Any] | None:
        rows = await self._request(
            "GET",
            "/assistant_action_proposals",
            access_token,
            params={
                "company_id": f"eq.{company_id}",
                "conversation_id": f"eq.{conversation_id}",
                "status": "in.(pending,saved,applied,undone)",
                "order": "created_at.desc",
                "limit": "1",
            },
        )
        if isinstance(rows, list) and rows and isinstance(rows[0], dict):
            return rows[0]
        return None

    async def get_assistant_proposal(
        self,
        *,
        company_id: UUID,
        proposal_id: UUID,
        access_token: str,
    ) -> dict[str, Any] | None:
        rows = await self._request(
            "GET",
            "/assistant_action_proposals",
            access_token,
            params={
                "company_id": f"eq.{company_id}",
                "id": f"eq.{proposal_id}",
                "limit": "1",
            },
        )
        if isinstance(rows, list) and rows and isinstance(rows[0], dict):
            return rows[0]
        return None

    async def append_assistant_turn(
        self,
        *,
        company_id: UUID,
        conversation_id: UUID,
        user_content: str,
        user_language: str | None,
        client_message_id: UUID | None,
        assistant_content: str,
        assistant_payload: dict[str, Any],
        orchestration_mode: str,
        context_state: dict[str, Any] | None,
        proposal_json: dict[str, Any] | None,
        access_token: str,
    ) -> dict[str, Any] | None:
        res = await self._request(
            "POST",
            "/rpc/append_assistant_turn",
            access_token,
            json_body={
                "p_company_id": str(company_id),
                "p_conversation_id": str(conversation_id),
                "p_user_content": user_content,
                "p_user_language": user_language,
                "p_client_message_id": str(client_message_id) if client_message_id else None,
                "p_assistant_content": assistant_content,
                "p_assistant_payload": assistant_payload,
                "p_orchestration_mode": orchestration_mode,
                "p_context_state": context_state,
                "p_proposal_json": proposal_json,
            },
        )
        return res if isinstance(res, dict) else None

    async def execute_assistant_proposal_atomic(
        self,
        *,
        company_id: UUID,
        proposal_id: UUID,
        client_action_id: UUID,
        operation: str,
        expected_quotation_version: int | None,
        new_header: dict[str, Any] | None,
        new_sections: list[dict[str, Any]] | None,
        new_items: list[dict[str, Any]] | None,
        action_types: list[str],
        access_token: str,
    ) -> dict[str, Any] | None:
        try:
            res = await self._request(
                "POST",
                "/rpc/execute_assistant_proposal_atomic",
                access_token,
                json_body={
                    "p_company_id": str(company_id),
                    "p_proposal_id": str(proposal_id),
                    "p_client_action_id": str(client_action_id),
                    "p_operation": operation,
                    "p_expected_quotation_version": expected_quotation_version,
                    "p_new_header": new_header,
                    "p_new_sections": new_sections,
                    "p_new_items": new_items,
                    "p_action_types": action_types,
                },
            )
        except HTTPException as exc:
            detail_str = str(exc.detail or "")
            if "IDEMPOTENCY_CONFLICT" in detail_str or "23505" in detail_str:
                raise HTTPException(
                    status_code=status.HTTP_409_CONFLICT,
                    detail="This client_action_id was already used with a different request payload.",
                ) from exc
            if "40001" in detail_str or "concurrently" in detail_str.lower() or "no longer pending" in detail_str.lower() or "modified after" in detail_str.lower():
                raise HTTPException(
                    status_code=status.HTTP_409_CONFLICT,
                    detail=detail_str,
                ) from exc
            raise
        return res if isinstance(res, dict) else None


def get_supabase_rest_client(
    settings: Settings = Depends(get_settings),
) -> SupabaseRestClient:
    """Dependency returning a user-JWT-forwarded Supabase REST client."""
    return SupabaseRestClient(settings=settings)
