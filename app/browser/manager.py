"""Gerenciamento do ciclo de vida do Playwright: um Browser compartilhado,
com um BrowserContext isolado por consulta (evitando estado compartilhado
inseguro entre execucoes concorrentes) e um semaforo limitando o numero
maximo de consultas simultaneas.
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from playwright.async_api import (
    Browser,
    BrowserContext,
    Page,
    Playwright,
    ViewportSize,
    async_playwright,
)

from app.config.settings import Settings, get_settings
from app.exceptions import BrowserLifecycleError

logger = logging.getLogger(__name__)

_DEFAULT_VIEWPORT: ViewportSize = {"width": 1440, "height": 900}
_DEFAULT_USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36"
)


class BrowserManager:
    """Fabrica/administra Browser + BrowserContexts do Playwright para a aplicacao inteira."""

    def __init__(self, settings: Settings | None = None) -> None:
        self._settings = settings or get_settings()
        self._playwright: Playwright | None = None
        self._browser: Browser | None = None
        self._semaphore = asyncio.Semaphore(self._settings.max_concurrent_queries)
        self._start_lock = asyncio.Lock()

    async def start(self) -> None:
        """Inicializa o Playwright e o Browser compartilhado (idempotente)."""
        async with self._start_lock:
            if self._browser is not None:
                return
            try:
                self._playwright = await async_playwright().start()
                engine = getattr(self._playwright, self._settings.browser_engine)
                self._browser = await engine.launch(
                    headless=self._settings.browser_headless,
                    args=["--disable-blink-features=AutomationControlled"],
                )
                logger.info(
                    "Browser %s iniciado (headless=%s)",
                    self._settings.browser_engine,
                    self._settings.browser_headless,
                )
            except Exception as exc:  # noqa: BLE001 - convertido em excecao de dominio
                await self._safe_shutdown()
                raise BrowserLifecycleError(f"Falha ao iniciar o navegador: {exc}") from exc

    async def stop(self) -> None:
        """Encerra o Browser e o Playwright, liberando todos os recursos."""
        await self._safe_shutdown()

    async def _safe_shutdown(self) -> None:
        if self._browser is not None:
            try:
                await self._browser.close()
            except Exception:  # noqa: BLE001
                logger.warning("Erro ao fechar o browser (ignorado no shutdown)", exc_info=True)
            self._browser = None
        if self._playwright is not None:
            try:
                await self._playwright.stop()
            except Exception:  # noqa: BLE001
                logger.warning("Erro ao parar o Playwright (ignorado no shutdown)", exc_info=True)
            self._playwright = None

    @asynccontextmanager
    async def query_slot(self) -> AsyncIterator[None]:
        """Reserva uma vaga de concorrencia (semaforo) para a duracao INTEIRA de uma
        consulta - inclusive atraves de multiplas tentativas de retry.

        Abrir/fechar varios `BrowserContext`s (um por tentativa) sequencialmente
        dentro de uma unica vaga nao aumenta a carga concorrente real no
        browser, entao o semaforo e adquirido uma unica vez aqui, e
        `open_fresh_page()`/`close_page()` sao usados livremente por dentro.
        """
        if self._browser is None:
            await self.start()
        async with self._semaphore:
            yield

    async def open_fresh_page(self) -> tuple[BrowserContext, Page]:
        """Abre um BrowserContext + Page NOVOS, sem nenhum estado de tentativas anteriores.

        Cada chamada cria um contexto com cookies/cache/local storage
        completamente zerados - importante para retries: reaproveitar o
        mesmo contexto entre tentativas corre o risco de carregar sempre a
        mesma resposta "presa" (cookie de sessao, cache do Portal etc.).
        Deve ser chamado dentro de `query_slot()`.
        """
        assert self._browser is not None, "chame start()/query_slot() antes de open_fresh_page()"
        context = await self._browser.new_context(
            viewport=_DEFAULT_VIEWPORT,
            user_agent=_DEFAULT_USER_AGENT,
            locale="pt-BR",
            timezone_id="America/Sao_Paulo",
        )
        context.set_default_navigation_timeout(self._settings.browser_navigation_timeout_ms)
        context.set_default_timeout(self._settings.browser_action_timeout_ms)
        page = await context.new_page()
        return context, page

    async def close_page(self, context: BrowserContext, page: Page) -> None:
        """Fecha a Page e o BrowserContext de uma tentativa (sucesso ou nao)."""
        try:
            await page.close()
        finally:
            await context.close()


_manager: BrowserManager | None = None


def get_browser_manager() -> BrowserManager:
    """Retorna a instancia singleton do BrowserManager usada pela API/CLI."""
    global _manager
    if _manager is None:
        _manager = BrowserManager()
    return _manager
