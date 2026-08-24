"""Testes de integracao da API FastAPI.

`run_query` e mockado aqui (nao abre navegador real) - o objetivo destes
testes e validar contrato HTTP, validacao de payload e concorrencia da API,
nao o scraping em si (isso e coberto pelos testes E2E). O transporte ASGI em
memoria nao dispara os eventos de lifespan, entao o BrowserManager real nunca
e iniciado nestes testes.
"""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime
from unittest.mock import AsyncMock

import httpx
import pytest

from app.api import routers as _routers_pkg  # noqa: F401  (garante pacote carregado)
from app.api.app import app
from app.api.routers import query as query_router
from app.models.domain import ErrorInfo, QueryInfo, QueryResult, QueryStatus, SearchType


def _make_success_result(nome: str = "FULANO DA SILVA") -> QueryResult:
    now = datetime.now(UTC)
    return QueryResult(
        status=QueryStatus.SUCCESS,
        query=QueryInfo(
            execution_id="exec-1",
            search_type=SearchType.NOME,
            search_value=nome,
            social_program_filter=False,
            started_at=now,
            finished_at=now,
            duration_ms=100,
        ),
    )


def _make_not_found_result(message: str) -> QueryResult:
    now = datetime.now(UTC)
    return QueryResult(
        status=QueryStatus.NOT_FOUND,
        query=QueryInfo(
            execution_id="exec-2",
            search_type=SearchType.CPF,
            search_value="11144477735",
            social_program_filter=False,
            started_at=now,
            finished_at=now,
            duration_ms=50,
        ),
        error=ErrorInfo(code="PersonNotFoundError", message=message),
    )


@pytest.fixture
async def client():
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as ac:
        yield ac


@pytest.mark.asyncio
async def test_health_endpoint_returns_ok(client: httpx.AsyncClient) -> None:
    resp = await client.get("/health")
    assert resp.status_code == 200
    body = resp.json()
    assert body["status"] == "ok"
    assert "portal_base_url" in body


@pytest.mark.asyncio
async def test_openapi_docs_are_available(client: httpx.AsyncClient) -> None:
    resp = await client.get("/openapi.json")
    assert resp.status_code == 200
    assert resp.json()["info"]["title"]

    docs_resp = await client.get("/docs")
    assert docs_resp.status_code == 200


@pytest.mark.asyncio
async def test_create_query_with_valid_payload_returns_success(
    client: httpx.AsyncClient, monkeypatch
) -> None:
    monkeypatch.setattr(query_router, "run_query", AsyncMock(return_value=_make_success_result()))

    resp = await client.post("/consultas", json={"nome": "Fulano de Tal"})

    assert resp.status_code == 200
    body = resp.json()
    assert body["status"] == "success"
    assert body["query"]["search_type"] == "nome"


@pytest.mark.asyncio
async def test_create_query_not_found_returns_exact_cpf_message(
    client: httpx.AsyncClient, monkeypatch
) -> None:
    expected = "Não foi possível retornar os dados no tempo de resposta solicitado"
    monkeypatch.setattr(
        query_router, "run_query", AsyncMock(return_value=_make_not_found_result(expected))
    )

    resp = await client.post("/consultas", json={"cpf": "111.444.777-35"})

    assert resp.status_code == 200
    body = resp.json()
    assert body["status"] == "not_found"
    assert body["error"]["message"] == expected


@pytest.mark.asyncio
async def test_create_query_with_empty_payload_is_unprocessable(client: httpx.AsyncClient) -> None:
    resp = await client.post("/consultas", json={})
    assert resp.status_code == 422


@pytest.mark.asyncio
async def test_create_query_with_multiple_identifiers_is_unprocessable(
    client: httpx.AsyncClient,
) -> None:
    resp = await client.post("/consultas", json={"nome": "Fulano", "cpf": "111.444.777-35"})
    assert resp.status_code == 422


@pytest.mark.asyncio
async def test_create_query_with_wrong_type_payload_is_unprocessable(client: httpx.AsyncClient) -> None:
    resp = await client.post("/consultas", json={"cpf": 12345})
    assert resp.status_code == 422


@pytest.mark.asyncio
async def test_create_query_invalid_cpf_format_returns_422_with_domain_error(
    client: httpx.AsyncClient, monkeypatch
) -> None:
    """CPF sintaticamente aceito pelo schema (string), mas invalido pelo dominio."""
    from app.services.query_service import run_query as real_run_query

    monkeypatch.setattr(query_router, "run_query", real_run_query)

    resp = await client.post("/consultas", json={"cpf": "123"})

    assert resp.status_code == 422
    body = resp.json()
    assert body["status"] == "invalid_input"
    assert "11 digitos" in body["error"]["message"]


@pytest.mark.asyncio
async def test_api_key_protection_when_configured(client: httpx.AsyncClient, monkeypatch) -> None:
    from app.api import dependencies as deps

    monkeypatch.setattr(deps.get_settings(), "api_key", "secret-key")
    monkeypatch.setattr(query_router, "run_query", AsyncMock(return_value=_make_success_result()))

    unauthorized = await client.post("/consultas", json={"nome": "Fulano de Tal"})
    assert unauthorized.status_code == 401

    authorized = await client.post(
        "/consultas", json={"nome": "Fulano de Tal"}, headers={"x-api-key": "secret-key"}
    )
    assert authorized.status_code == 200


@pytest.mark.asyncio
async def test_multiple_concurrent_requests_are_all_handled(
    client: httpx.AsyncClient, monkeypatch
) -> None:
    """A API nao pode quebrar, serializar ou misturar dados entre chamadas simultaneas.

    Cada resposta fake carrega um execution_id e um search_value proprios
    (derivados do nome recebido), para que possamos provar que cada
    requisicao concorrente recebeu de volta exatamente os SEUS proprios
    dados - nao os de outra requisicao que estava rodando ao mesmo tempo.
    """

    async def _fake_run_query(request, **kwargs):  # noqa: ANN001, ARG001
        await asyncio.sleep(0.05)
        result = _make_success_result(nome=request.nome or "N/A")
        result.query.execution_id = f"exec-{request.nome}"
        result.query.search_value = request.nome or ""
        return result

    monkeypatch.setattr(query_router, "run_query", _fake_run_query)

    names = [f"Pessoa Teste {i}" for i in range(5)]
    responses = await asyncio.gather(
        *(client.post("/consultas", json={"nome": name}) for name in names)
    )

    assert all(r.status_code == 200 for r in responses)
    bodies = [r.json() for r in responses]

    execution_ids = [b["query"]["execution_id"] for b in bodies]
    assert len(set(execution_ids)) == len(names), (
        f"Esperava {len(names)} execution_ids distintos, recebeu {execution_ids}"
    )

    returned_names = {b["query"]["search_value"] for b in bodies}
    assert returned_names == set(names), "Resposta de uma requisicao vazou/misturou com outra"

    for name in names:
        matching = [b for b in bodies if b["query"]["search_value"] == name]
        assert len(matching) == 1
        assert matching[0]["query"]["execution_id"] == f"exec-{name}"
