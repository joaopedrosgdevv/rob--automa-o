from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, Response, status

from app.api.dependencies import browser_manager_dependency, settings_dependency, verify_api_key
from app.browser.manager import BrowserManager
from app.config.settings import Settings
from app.models.domain import QueryStatus
from app.schemas.query import QueryRequest, QueryResponse
from app.services.query_service import run_query

router = APIRouter(prefix="/consultas", tags=["consultas"], dependencies=[Depends(verify_api_key)])

_HTTP_STATUS_BY_QUERY_STATUS = {
    QueryStatus.SUCCESS.value: status.HTTP_200_OK,
    QueryStatus.NOT_FOUND.value: status.HTTP_200_OK,
    QueryStatus.INVALID_INPUT.value: status.HTTP_422_UNPROCESSABLE_CONTENT,
    QueryStatus.ERROR.value: status.HTTP_502_BAD_GATEWAY,
}


@router.post(
    "",
    response_model=QueryResponse,
    summary="Executa uma consulta de Pessoa Fisica no Portal da Transparencia",
    description=(
        "Recebe nome, CPF ou NIS (exatamente um deles) e retorna os dados do "
        "'Panorama' da pessoa, beneficios sociais associados e a evidencia "
        "(screenshot em Base64) da consulta realizada. O corpo da resposta "
        "sempre segue o mesmo formato (`status`, `query`, `person`, `benefits`, "
        "`evidence`, `error`); o codigo HTTP reflete o `status` retornado."
    ),
)
async def create_query(
    payload: QueryRequest,
    response: Response,
    settings: Annotated[Settings, Depends(settings_dependency)],
    browser_manager: Annotated[BrowserManager, Depends(browser_manager_dependency)],
) -> QueryResponse:
    result = await run_query(payload, settings=settings, browser_manager=browser_manager)
    response.status_code = _HTTP_STATUS_BY_QUERY_STATUS[result.status]
    return QueryResponse(**result.model_dump())
