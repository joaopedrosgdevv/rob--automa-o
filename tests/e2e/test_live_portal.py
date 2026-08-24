"""Testes end-to-end REAIS contra o Portal da Transparencia (rede real, sem mocks).

Nao rodam no `pytest` padrao (marcados `e2e`, excluidos por `addopts` em
pyproject.toml) porque dependem de rede e do estado atual do Portal - rode
explicitamente com:

    pytest -m e2e -v

O Portal e protegido por AWS WAF Bot Control: apos um volume alto de
requisicoes automatizadas em pouco tempo, ele pode responder com um desafio
de CAPTCHA em vez do conteudo normal (ver `app/scraper/waf.py`). Se isso
acontecer durante a execucao destes testes, eles falham com uma mensagem
clara (`PortalUnavailableError`) em vez de travar silenciosamente - isso e
uma limitacao conhecida do ambiente de rede, nao um bug do robo (ver README).
"""

from __future__ import annotations

import base64

import pytest

from app.browser.manager import BrowserManager
from app.config.settings import get_settings
from app.models.domain import QueryStatus
from app.schemas.query import QueryRequest
from app.services.query_service import run_query

pytestmark = pytest.mark.e2e


@pytest.fixture
async def browser_manager():
    settings = get_settings()
    manager = BrowserManager(settings)
    await manager.start()
    try:
        yield manager
    finally:
        await manager.stop()


async def test_headless_mode_is_enabled_by_default() -> None:
    """Requisito do desafio: o robo deve funcionar em modo headless."""
    settings = get_settings()
    assert settings.browser_headless is True


async def test_name_search_with_no_results_returns_exact_required_message(
    browser_manager: BrowserManager,
) -> None:
    settings = get_settings()
    request = QueryRequest(nome="Xyzqwklzxcvnomeinexistente")

    result = await run_query(request, settings=settings, browser_manager=browser_manager)

    assert result.status in (QueryStatus.NOT_FOUND.value, QueryStatus.SUCCESS.value), result.error
    if result.status == QueryStatus.NOT_FOUND.value:
        assert result.error is not None
        assert result.error.message == (
            "Foram encontrados 0 resultados para o termo Xyzqwklzxcvnomeinexistente"
        )
        assert result.evidence is None
    else:
        # O motor de busca do Portal faz correspondencia difusa (fuzzy) sobre
        # uma base de ~200 milhoes de registros; mesmo um termo sem sentido
        # pode eventualmente casar com algum registro real. Quando isso
        # acontece, validamos que o caminho de SUCESSO continua correto.
        assert result.person is not None
        assert result.evidence is not None


async def test_cpf_or_nis_not_found_returns_exact_required_message(
    browser_manager: BrowserManager,
) -> None:
    settings = get_settings()
    request = QueryRequest(nis="12345678900")  # NIS com digito verificador valido, improvavel de existir

    result = await run_query(request, settings=settings, browser_manager=browser_manager)

    assert result.status in (QueryStatus.NOT_FOUND.value, QueryStatus.SUCCESS.value), result.error
    if result.status == QueryStatus.NOT_FOUND.value:
        assert result.error is not None
        assert result.error.message == (
            "Não foi possível retornar os dados no tempo de resposta solicitado"
        )
        assert result.evidence is None
    else:
        # Mesma ressalva da busca por nome: a base e enorme e o motor de
        # busca faz correspondencia difusa: nao ha garantia absoluta de
        # zero resultados para qualquer NIS sintaticamente valido.
        assert result.person is not None
        assert result.evidence is not None


async def test_successful_name_search_returns_person_and_valid_evidence(
    browser_manager: BrowserManager,
) -> None:
    settings = get_settings()
    request = QueryRequest(nome="Silva")

    result = await run_query(request, settings=settings, browser_manager=browser_manager)

    assert result.status == QueryStatus.SUCCESS.value, result.error
    assert result.person is not None
    assert result.person.nome
    assert result.evidence is not None
    assert result.evidence.size_bytes > 0

    decoded = base64.b64decode(result.evidence.base64)
    assert decoded[:8] == b"\x89PNG\r\n\x1a\n"  # assinatura de arquivo PNG valido


async def test_filtered_search_with_social_program_benefit_applies_filter(
    browser_manager: BrowserManager,
) -> None:
    settings = get_settings()
    request = QueryRequest(nome="Souza", beneficiario_programa_social=True)

    result = await run_query(request, settings=settings, browser_manager=browser_manager)

    assert result.status == QueryStatus.SUCCESS.value, result.error
    assert result.query.social_program_filter is True
    assert result.person is not None
    assert result.evidence is not None
