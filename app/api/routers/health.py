from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends

from app.api.dependencies import settings_dependency
from app.config.settings import Settings
from app.schemas.query import HealthResponse

router = APIRouter(tags=["health"])


@router.get("/health", response_model=HealthResponse, summary="Verifica se a API esta operacional")
async def health(settings: Annotated[Settings, Depends(settings_dependency)]) -> HealthResponse:
    return HealthResponse(
        status="ok",
        portal_base_url=settings.portal_base_url,
        browser_engine=settings.browser_engine,
        headless=settings.browser_headless,
        max_concurrent_queries=settings.max_concurrent_queries,
    )
