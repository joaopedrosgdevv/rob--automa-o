"""Politica de retry para falhas transitorias de navegacao (timeout, rede instavel,
respostas inconsistentes/genericas do Portal sob carga).

Erros logicos (pessoa nao encontrada COM confirmacao inequivoca do Portal,
entrada invalida) NUNCA devem passar por aqui - retry so faz sentido para
falhas de infraestrutura/rede/inconsistencia observada, nunca para
transformar uma resposta ja confirmada em outra coisa.

Usa backoff EXPONENCIAL (nao fixo): a inconsistencia observada em producao
(o Portal ocasionalmente devolve uma listagem generica/desatualizada, mesmo
com um BrowserContext 100% novo a cada tentativa - ver `query_service.py`)
se comporta como uma condicao de infraestrutura do lado do servidor
(provavel cluster com nos/cache divergentes), nao como um problema de estado
do cliente. Nesse cenario, esperar um pouco mais a cada nova tentativa da
uma chance real de a proxima requisicao ser atendida por um no/cache
diferente, em vez de bater sempre no mesmo estado degradado com um
intervalo curto e fixo.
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
    wait_exponential,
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
    """Executa `func` com retry limitado e backoff exponencial, aplicado somente
    a falhas transitorias (nunca a decisoes logicas ja confirmadas)."""
    retrying = AsyncRetrying(
        stop=stop_after_attempt(settings.retry_max_attempts),
        wait=wait_exponential(
            multiplier=settings.retry_backoff_seconds, min=settings.retry_backoff_seconds, max=15
        ),
        retry=retry_if_exception_type(exceptions),
        before_sleep=before_sleep_log(logger, logging.WARNING),
        reraise=True,
    )
    async for attempt in retrying:
        with attempt:
            return await func()
    raise RuntimeError("unreachable")  # pragma: no cover - AsyncRetrying sempre retorna ou levanta
