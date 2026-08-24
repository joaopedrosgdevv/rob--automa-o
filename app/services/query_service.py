"""Orquestra uma consulta completa: validacao de entrada, navegador, scraping,
evidencia (screenshot) e montagem do `QueryResult` final.

Este modulo NUNCA deixa uma excecao vazar para o chamador (API/CLI/script de
concorrencia): toda falha e convertida em um `QueryResult` com `status` e
`error` apropriados, mantendo o contrato de resposta sempre consistente.
"""

from __future__ import annotations

import time
from datetime import UTC, datetime
from uuid import uuid4

from app.browser.manager import BrowserManager
from app.config.settings import Settings
from app.exceptions import InvalidInputError, NavigationError, RoboError
from app.models.domain import ErrorInfo, QueryInfo, QueryResult, QueryStatus, SearchType
from app.schemas.query import QueryRequest
from app.scraper.portal import PortalScraper
from app.utils.evidence import capture_evidence
from app.utils.logging import get_execution_logger, mask_sensitive
from app.utils.retry import with_retry
from app.utils.validators import validate_cpf, validate_name, validate_nis

_CPF_NIS_NOT_FOUND_MESSAGE = "Não foi possível retornar os dados no tempo de resposta solicitado"


def _extract_search_param(request: QueryRequest) -> tuple[SearchType, str]:
    if request.cpf is not None:
        return SearchType.CPF, request.cpf
    if request.nis is not None:
        return SearchType.NIS, request.nis
    return SearchType.NOME, request.nome  # type: ignore[return-value]


def _validate(search_type: SearchType, raw_value: str) -> str:
    if search_type is SearchType.CPF:
        return validate_cpf(raw_value)
    if search_type is SearchType.NIS:
        return validate_nis(raw_value)
    return validate_name(raw_value)


async def run_query(
    request: QueryRequest, *, settings: Settings, browser_manager: BrowserManager
) -> QueryResult:
    execution_id = uuid4().hex
    started_at = datetime.now(UTC)
    search_type, raw_value = _extract_search_param(request)
    logger = get_execution_logger("app.services.query_service", execution_id)

    query_info = QueryInfo(
        execution_id=execution_id,
        search_type=search_type,
        search_value=raw_value,
        social_program_filter=request.beneficiario_programa_social,
        started_at=started_at,
        portal_url=settings.portal_base_url,
    )

    logger.info(
        "Iniciando consulta tipo=%s valor=%s filtro_social=%s",
        search_type.value,
        mask_sensitive(raw_value) if search_type in (SearchType.CPF, SearchType.NIS) else raw_value,
        request.beneficiario_programa_social,
    )

    try:
        validated_value = _validate(search_type, raw_value)
    except InvalidInputError as exc:
        logger.warning("Entrada invalida: %s", exc)
        return _finalize(
            query_info,
            status=QueryStatus.INVALID_INPUT,
            error=ErrorInfo(code="InvalidInputError", message=exc.user_message),
        )

    t0 = time.monotonic()
    try:
        async with browser_manager.new_page() as page:
            scraper = PortalScraper(page, settings, logger)

            await with_retry(
                scraper.navigate_to_search, settings=settings, exceptions=(NavigationError,)
            )

            outcome = await with_retry(
                lambda: scraper.search(
                    validated_value, social_program_filter=request.beneficiario_programa_social
                ),
                settings=settings,
                exceptions=(NavigationError,),
            )

            if outcome.total_results == 0:
                logger.info("Nenhum resultado encontrado para a consulta.")
                if search_type in (SearchType.CPF, SearchType.NIS):
                    message = _CPF_NIS_NOT_FOUND_MESSAGE
                else:
                    termo = outcome.echoed_term or raw_value
                    message = f"Foram encontrados 0 resultados para o termo {termo}"
                return _finalize(
                    query_info,
                    status=QueryStatus.NOT_FOUND,
                    error=ErrorInfo(code="PersonNotFoundError", message=message),
                )

            if not outcome.result_hrefs:
                raise NavigationError(
                    "Portal reportou resultados > 0, porem nenhum link de registro foi localizado."
                )

            await scraper.open_result(outcome.result_hrefs[0])
            person_overview = await scraper.extract_overview()
            benefits = await scraper.collect_benefits()
            evidence = await capture_evidence(
                page, evidence_dir=settings.resolved_evidence_dir(), execution_id=execution_id
            )

            logger.info(
                "Consulta concluida com sucesso: pessoa=%s beneficios=%s duracao_ms=%d",
                person_overview.nome,
                len(benefits),
                int((time.monotonic() - t0) * 1000),
            )
            return _finalize(
                query_info,
                status=QueryStatus.SUCCESS,
                person=person_overview,
                benefits=benefits,
                evidence=evidence,
            )
    except RoboError as exc:
        logger.error("Falha de dominio durante a consulta: %s", exc, exc_info=True)
        return _finalize(
            query_info,
            status=QueryStatus.ERROR,
            error=ErrorInfo(code=type(exc).__name__, message=exc.user_message, detail=str(exc)),
        )
    except Exception as exc:  # noqa: BLE001
        logger.exception("Erro inesperado durante a consulta")
        return _finalize(
            query_info,
            status=QueryStatus.ERROR,
            error=ErrorInfo(
                code="UnexpectedError",
                message="Erro inesperado durante a execução da consulta.",
                detail=str(exc),
            ),
        )


def _finalize(
    query_info: QueryInfo,
    *,
    status: QueryStatus,
    person=None,
    benefits=None,
    evidence=None,
    error: ErrorInfo | None = None,
) -> QueryResult:
    finished_at = datetime.now(UTC)
    query_info.finished_at = finished_at
    query_info.duration_ms = int((finished_at - query_info.started_at).total_seconds() * 1000)
    return QueryResult(
        status=status,
        query=query_info,
        person=person,
        benefits=benefits or [],
        evidence=evidence,
        error=error,
    )
