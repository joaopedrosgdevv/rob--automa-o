"""Politica de retry para falhas transitorias de navegacao (timeout, rede instavel).

Erros logicos (pessoa nao encontrada, entrada invalida) NUNCA devem passar por
aqui - retry so faz sentido para falhas de infraestrutura/rede, nunca para
transformar "0 resultados" em um loop.
"""

from __future__ import annotations

import logging
from collections.abc import Awaitable, Callable
from typing import TypeVar

from playwright.async_api import TimeoutError as PlaywrightTimeoutError
from tenacity import (
    AsyncRetrying,
    before_sleep_log,
    retry_if_exception_type,
    stop_after_attempt,
    wait_fixed,
)

from app.config.settings import Settings

logger = logging.getLogger(__name__)

T = TypeVar("T")

TRANSIENT_EXCEPTIONS = (PlaywrightTimeoutError, ConnectionError)


async def with_retry(
    func: Callable[[], Awaitable[T]],
    *,
    settings: Settings,
    exceptions: tuple[type[BaseException], ...] = TRANSIENT_EXCEPTIONS,
) -> T:
    """Executa `func` com retry limitado, aplicado somente a falhas transitorias."""
    retrying = AsyncRetrying(
        stop=stop_after_attempt(settings.retry_max_attempts),
        wait=wait_fixed(settings.retry_backoff_seconds),
        retry=retry_if_exception_type(exceptions),
        before_sleep=before_sleep_log(logger, logging.WARNING),
        reraise=True,
    )
    async for attempt in retrying:
        with attempt:
            return await func()
    raise RuntimeError("unreachable")  # pragma: no cover - AsyncRetrying sempre retorna ou levanta
