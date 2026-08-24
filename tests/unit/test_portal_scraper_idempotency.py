"""Regressao para o bug encontrado na auditoria final: `search()` roda dentro
de um `with_retry` que pode reexecutar a funcao inteira sobre a MESMA pagina.
Os botoes "Refine a Busca" e o checkbox de filtro social sao TOGGLES - um
clique incondicional numa 2a tentativa desfaria o trabalho da 1a. Estes
testes verificam que ambas as interacoes sao idempotentes (nao clicam de novo
quando o estado desejado ja foi atingido), usando um fake de Page/Locator do
Playwright (sem rede, sem navegador real).
"""

from __future__ import annotations

from unittest.mock import AsyncMock, MagicMock

import pytest

from app.config.settings import Settings
from app.scraper.portal import PortalScraper


def _make_locator(*, visible: bool = False, checked: bool = False) -> MagicMock:
    locator = MagicMock()
    locator.is_visible = AsyncMock(return_value=visible)
    locator.is_checked = AsyncMock(return_value=checked)
    locator.click = AsyncMock()
    locator.wait_for = AsyncMock()
    locator.first = locator  # Playwright real: `.first` retorna um Locator equivalente
    return locator


@pytest.fixture
def settings() -> Settings:
    return Settings(_env_file=None)  # type: ignore[call-arg]


@pytest.mark.asyncio
async def test_ensure_refine_section_expanded_skips_click_when_already_visible(settings) -> None:
    label = _make_locator(visible=True)
    page = MagicMock()
    page.locator = MagicMock(return_value=label)
    page.get_by_role = MagicMock()

    scraper = PortalScraper(page, settings, MagicMock())
    await scraper._ensure_refine_section_expanded()

    page.get_by_role.assert_not_called()
    label.click.assert_not_called()


@pytest.mark.asyncio
async def test_ensure_refine_section_expanded_clicks_once_when_hidden(settings) -> None:
    label = _make_locator(visible=False)
    toggle_button = MagicMock()
    toggle_button.click = AsyncMock()
    page = MagicMock()
    page.locator = MagicMock(return_value=label)
    page.get_by_role = MagicMock(return_value=toggle_button)

    scraper = PortalScraper(page, settings, MagicMock())
    await scraper._ensure_refine_section_expanded()

    toggle_button.click.assert_awaited_once()
    label.wait_for.assert_awaited_once_with(state="visible", timeout=5000)


@pytest.mark.asyncio
async def test_check_social_filter_checkbox_skips_click_when_already_checked(settings) -> None:
    checkbox = _make_locator(checked=True)
    page = MagicMock()
    page.locator = MagicMock(return_value=MagicMock())  # label locator, nao deve ser usado

    scraper = PortalScraper(page, settings, MagicMock())
    await scraper._check_social_filter_checkbox(checkbox)

    # `checkbox.is_checked()` foi chamado (guarda de idempotencia), mas nada
    # mais no fluxo de clique deveria ter sido acionado.
    checkbox.is_checked.assert_awaited()


@pytest.mark.asyncio
async def test_check_social_filter_checkbox_clicks_label_when_unchecked(settings) -> None:
    checkbox = _make_locator(checked=False)
    label = _make_locator()
    page = MagicMock()
    page.locator = MagicMock(return_value=label)
    page.get_by_role = MagicMock(return_value=_make_locator())

    scraper = PortalScraper(page, settings, MagicMock())

    async def _mark_checked_after_click(*args, **kwargs):  # noqa: ANN002, ANN003, ARG001
        checkbox.is_checked = AsyncMock(return_value=True)

    label.click.side_effect = _mark_checked_after_click

    await scraper._check_social_filter_checkbox(checkbox)

    label.click.assert_awaited_once()
