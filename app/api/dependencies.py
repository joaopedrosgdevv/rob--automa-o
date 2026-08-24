"""Dependencias compartilhadas da API (settings, browser manager, autenticacao simples)."""

from __future__ import annotations

from typing import Annotated

from fastapi import Depends, Header, HTTPException, status

from app.browser.manager import BrowserManager, get_browser_manager
from app.config.settings import Settings, get_settings


def settings_dependency() -> Settings:
    return get_settings()


def browser_manager_dependency() -> BrowserManager:
    return get_browser_manager()


async def verify_api_key(
    x_api_key: Annotated[str | None, Header()] = None,
    settings: Annotated[Settings, Depends(settings_dependency)] = None,  # type: ignore[assignment]
) -> None:
    """Valida a API key quando `API_KEY` estiver configurado no .env (protecao opcional)."""
    if not settings.api_key:
        return
    if x_api_key != settings.api_key:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED, detail="API key invalida ou ausente."
        )
