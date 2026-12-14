"""User-JWT-forwarded client for Supabase PostgREST and RPC operations."""

import asyncio
from http.cookiejar import CookieJar
import re
from typing import Any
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
        if code in {"22023", "23514"}:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail=message,
            )
        if code == "23503":
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail="Referenced category or unit does not belong to the active company.",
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


def get_supabase_rest_client(
    settings: Settings = Depends(get_settings),
) -> SupabaseRestClient:
    """Dependency returning a user-JWT-forwarded Supabase REST client."""
    return SupabaseRestClient(settings=settings)
