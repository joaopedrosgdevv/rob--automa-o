"""Factory da aplicacao FastAPI: lifespan do browser compartilhado, rotas e handlers de erro."""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI

from app.api.error_handlers import register_error_handlers
from app.api.routers import health, query
from app.browser.manager import get_browser_manager
from app.config.settings import get_settings
from app.utils.logging import configure_logging


def create_app() -> FastAPI:
    settings = get_settings()
    configure_logging(settings.log_level, settings.resolved_log_dir())

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        browser_manager = get_browser_manager()
        await browser_manager.start()
        try:
            yield
        finally:
            await browser_manager.stop()

    app = FastAPI(
        title=settings.api_title,
        description=(
            "API para execucao do robo de consulta de Pessoa Fisica no Portal da "
            "Transparencia (RPA com Playwright), com suporte a execucoes concorrentes."
        ),
        version="0.1.0",
        lifespan=lifespan,
    )

    register_error_handlers(app)
    app.include_router(health.router)
    app.include_router(query.router)

    return app


app = create_app()
