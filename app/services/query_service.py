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
from app.models.domain import (
    ErrorInfo,
    PersonOverview,
    QueryInfo,
    QueryResult,
    QueryStatus,
    SearchType,
)
from app.schemas.query import QueryRequest
from app.scraper.portal import PortalScraper, SearchOutcome
from app.utils.evidence import capture_evidence
from app.utils.logging import get_execution_logger, mask_sensitive
from app.utils.matching import result_matches_query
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
        async with browser_manager.query_slot():
            # `context`/`page`/`scraper` da tentativa CORRENTE. Cada nova
            # tentativa de retry descarta a tentativa anterior por completo
            # (context.close()) e abre um BrowserContext 100% novo - cookies,
            # cache e local storage zerados. Bug real encontrado em producao:
            # reaproveitar o mesmo contexto entre tentativas fazia o Portal
            # devolver repetidamente a MESMA resposta generica/quebrada
            # (sob carga), porque algum estado do lado do cliente (cookie de
            # sessao, cache) persistia entre as tentativas.
            context = None
            page = None
            scraper: PortalScraper | None = None

            async def _fresh_attempt() -> tuple[SearchOutcome, PersonOverview | None]:
                """Abre um contexto NOVO e faz: navega, busca, abre o 1o resultado e
                confirma que ele corresponde ao termo buscado.

                Tres bugs reais encontrados em producao, todos sob carga (ex.:
                consultas concorrentes ou volume alto de requisicoes):

                1. O Portal pode devolver total_results > 0 e uma lista de
                   resultados aparentemente valida sem nunca ter aplicado o
                   filtro de busca de fato - sem WAF challenge, sem timeout,
                   sem qualquer sinal de erro (ex.: sempre a mesma pessoa
                   generica, tipo "A AI PIRAHA", para buscas diferentes).
                2. O Portal pode devolver total_results > 0 sem renderizar
                   NENHUM link de resultado - nem confirma "0 resultados" nem
                   entrega algo utilizavel; e um estado de renderizacao
                   quebrada, nao uma resposta valida.
                3. O Portal pode fechar a conexao com uma resposta truncada/
                   incompleta (pagina "quebrada", sem formulario utilizavel).

                Nenhum desses tres casos vira `not_found` (o Portal NUNCA
                confirmou "0 resultados" de forma inequivoca - isso so
                acontece quando `#countResultados` e literalmente "0") nem
                `success` (o conteudo nao corresponde ao que foi pesquisado
                ou nao pode nem ser lido). Todos viram `NavigationError`
                (retentavel), com um contexto 100% novo na proxima tentativa.
                """
                nonlocal context, page, scraper
                if context is not None:
                    await browser_manager.close_page(context, page)
                context, page = await browser_manager.open_fresh_page()
                scraper = PortalScraper(page, settings, logger)

                await scraper.navigate_to_search()
                outcome = await scraper.search(
                    validated_value, social_program_filter=request.beneficiario_programa_social
                )

                count_text = outcome.raw_count_text.strip()
                if count_text == "0":
                    # Unico sinal inequivoco de "0 resultados" reais: o
                    # proprio Portal confirmou explicitamente o texto "0".
                    return outcome, None

                if not outcome.result_hrefs:
                    raise NavigationError(
                        f"Portal reportou total_results={outcome.total_results} "
                        f"(texto bruto={count_text!r}), porem nenhum link de registro "
                        "foi renderizado - estado ambiguo, nao e uma confirmacao de "
                        "'0 resultados' nem um resultado utilizavel."
                    )

                await scraper.open_result(outcome.result_hrefs[0])
                overview = await scraper.extract_overview()
                if not result_matches_query(search_type, validated_value, overview):
                    logged_value = (
                        mask_sensitive(validated_value)
                        if search_type in (SearchType.CPF, SearchType.NIS)
                        else validated_value
                    )
                    raise NavigationError(
                        f"Registro aberto nao corresponde ao termo pesquisado "
                        f"(possivel resposta generica do Portal sob carga): "
                        f"tipo={search_type.value} buscado={logged_value!r} "
                        f"nome_obtido={overview.nome!r} "
                        f"identificadores_obtidos={overview.identificadores!r}"
                    )
                return outcome, overview

            try:
                outcome, person_overview = await with_retry(
                    _fresh_attempt, settings=settings, exceptions=(NavigationError,)
                )

                if person_overview is None:
                    logger.info("Portal confirmou 0 resultados para a consulta.")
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

                assert scraper is not None and page is not None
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
            finally:
                if context is not None and page is not None:
                    await browser_manager.close_page(context, page)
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
