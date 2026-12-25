"""FastAPI application entrypoint."""

from contextlib import asynccontextmanager
from typing import AsyncIterator

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.api.routes.ai import router as ai_router
from app.api.routes.assistant import router as assistant_router
from app.api.routes.auth import router as auth_router
from app.api.routes.catalogue_match import router as catalogue_match_router
from app.api.routes.companies import router as companies_router
from app.api.routes.customers import router as customers_router
from app.api.routes.health import router as health_router
from app.api.routes.historical import router as historical_router
from app.api.routes.materials import router as materials_router
from app.api.routes.quotation_documents import router as quotation_documents_router
from app.api.routes.quotations import router as quotations_router
from app.api.routes.rate_suggestions import router as rate_suggestions_router
from app.api.routes.services import router as services_router
from app.core.config import Settings, get_settings
from app.services.ai.gemini_provider import GeminiAIProvider
from app.services.supabase_rest import SupabaseRestClient


@asynccontextmanager
async def _lifespan(_app: FastAPI) -> AsyncIterator[None]:
    try:
        yield
    finally:
        await GeminiAIProvider.aclose_all()
        await SupabaseRestClient.aclose_all()


def create_app(settings: Settings | None = None) -> FastAPI:
    """Create and configure the WireQuote FastAPI application."""
    app_settings = settings or get_settings()

    application = FastAPI(
        title=app_settings.app_name,
        version=app_settings.app_version,
        lifespan=_lifespan,
    )
    if settings is not None:
        application.dependency_overrides[get_settings] = lambda: app_settings

    application.add_middleware(
        CORSMiddleware,
        allow_origins=app_settings.cors_origin_list,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    application.include_router(health_router)
    application.include_router(health_router, prefix=app_settings.api_v1_prefix)
    application.include_router(auth_router, prefix=app_settings.api_v1_prefix)
    application.include_router(ai_router, prefix=app_settings.api_v1_prefix)
    application.include_router(assistant_router, prefix=app_settings.api_v1_prefix)
    application.include_router(catalogue_match_router, prefix=app_settings.api_v1_prefix)
    application.include_router(companies_router, prefix=app_settings.api_v1_prefix)
    application.include_router(customers_router, prefix=app_settings.api_v1_prefix)
    application.include_router(historical_router, prefix=app_settings.api_v1_prefix)
    application.include_router(materials_router, prefix=app_settings.api_v1_prefix)
    application.include_router(quotations_router, prefix=app_settings.api_v1_prefix)
    application.include_router(quotation_documents_router, prefix=app_settings.api_v1_prefix)
    application.include_router(rate_suggestions_router, prefix=app_settings.api_v1_prefix)
    application.include_router(services_router, prefix=app_settings.api_v1_prefix)

    return application


app = create_app()
