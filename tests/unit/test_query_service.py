"""Testes da camada de orquestracao (query_service), com o PortalScraper e a
captura de evidencia mockados - nunca abrem um navegador de verdade aqui.
Validam especificamente as mensagens EXATAS exigidas pelos 5 cenarios do
desafio.
"""

from __future__ import annotations

from contextlib import asynccontextmanager
from datetime import UTC, datetime
from unittest.mock import AsyncMock

import pytest

from app.config.settings import Settings
from app.models.domain import BenefitDetail, Evidence, PersonOverview, QueryStatus
from app.schemas.query import QueryRequest
from app.scraper.portal import SearchOutcome
from app.services import query_service as qs_module
from app.services.query_service import run_query


class _FakeBrowserManager:
    def __init__(self, page: object) -> None:
        self._page = page

    @asynccontextmanager
    async def new_page(self):
        yield self._page


@pytest.fixture
def settings() -> Settings:
    return Settings(_env_file=None)  # type: ignore[call-arg]


def _install_fake_scraper(monkeypatch, *, search_outcome: SearchOutcome, overview=None, benefits=None):
    fake_scraper = AsyncMock()
    fake_scraper.navigate_to_search = AsyncMock(return_value=None)
    fake_scraper.search = AsyncMock(return_value=search_outcome)
    fake_scraper.open_result = AsyncMock(return_value=None)
    fake_scraper.extract_overview = AsyncMock(return_value=overview or PersonOverview())
    fake_scraper.collect_benefits = AsyncMock(return_value=benefits or [])

    def _factory(page, settings, logger):  # noqa: ANN001, ARG001
        return fake_scraper

    monkeypatch.setattr(qs_module, "PortalScraper", _factory)
    return fake_scraper


@pytest.mark.asyncio
async def test_invalid_cpf_returns_invalid_input_without_touching_browser(settings, monkeypatch) -> None:
    browser_manager = _FakeBrowserManager(page=object())
    new_page_spy = AsyncMock()
    monkeypatch.setattr(browser_manager, "new_page", new_page_spy)

    request = QueryRequest(cpf="123")
    result = await run_query(request, settings=settings, browser_manager=browser_manager)

    assert result.status == QueryStatus.INVALID_INPUT.value
    assert result.error is not None
    assert "11 digitos" in result.error.message
    new_page_spy.assert_not_called()


@pytest.mark.asyncio
async def test_cpf_not_found_uses_exact_required_message(settings, monkeypatch) -> None:
    browser_manager = _FakeBrowserManager(page=object())
    _install_fake_scraper(
        monkeypatch, search_outcome=SearchOutcome(total_results=0, echoed_term="", result_hrefs=[])
    )

    request = QueryRequest(cpf="111.444.777-35")
    result = await run_query(request, settings=settings, browser_manager=browser_manager)

    assert result.status == QueryStatus.NOT_FOUND.value
    assert result.error is not None
    assert result.error.message == "Não foi possível retornar os dados no tempo de resposta solicitado"


@pytest.mark.asyncio
async def test_nis_not_found_uses_exact_required_message(settings, monkeypatch) -> None:
    browser_manager = _FakeBrowserManager(page=object())
    _install_fake_scraper(
        monkeypatch, search_outcome=SearchOutcome(total_results=0, echoed_term="", result_hrefs=[])
    )

    request = QueryRequest(nis="12345678900")
    result = await run_query(request, settings=settings, browser_manager=browser_manager)

    assert result.status == QueryStatus.NOT_FOUND.value
    assert result.error.message == "Não foi possível retornar os dados no tempo de resposta solicitado"


@pytest.mark.asyncio
async def test_name_not_found_uses_dynamic_zero_results_message(settings, monkeypatch) -> None:
    browser_manager = _FakeBrowserManager(page=object())
    _install_fake_scraper(
        monkeypatch,
        search_outcome=SearchOutcome(
            total_results=0, echoed_term="Xyzqwklzxcvnomeinexistente", result_hrefs=[]
        ),
    )

    request = QueryRequest(nome="Xyzqwklzxcvnomeinexistente")
    result = await run_query(request, settings=settings, browser_manager=browser_manager)

    assert result.status == QueryStatus.NOT_FOUND.value
    assert (
        result.error.message
        == "Foram encontrados 0 resultados para o termo Xyzqwklzxcvnomeinexistente"
    )


@pytest.mark.asyncio
async def test_successful_query_returns_person_benefits_and_evidence(settings, monkeypatch) -> None:
    browser_manager = _FakeBrowserManager(page=object())
    overview = PersonOverview(nome="FULANO DA SILVA", cpf_ou_nis_mascarado="***.111.222-**")
    benefits = [BenefitDetail(programa="Bolsa Família", resumo={"resumo_texto": "ativo"})]
    _install_fake_scraper(
        monkeypatch,
        search_outcome=SearchOutcome(
            total_results=1, echoed_term="Fulano", result_hrefs=["/busca/pessoa-fisica/1-fulano"]
        ),
        overview=overview,
        benefits=benefits,
    )

    fake_evidence = Evidence(
        file_path="evidence/x.png",
        file_name="x.png",
        captured_at=datetime.now(UTC),
        size_bytes=10,
        base64="QUJD",
    )
    monkeypatch.setattr(qs_module, "capture_evidence", AsyncMock(return_value=fake_evidence))

    request = QueryRequest(nome="Fulano")
    result = await run_query(request, settings=settings, browser_manager=browser_manager)

    assert result.status == QueryStatus.SUCCESS.value
    assert result.error is None
    assert result.person is not None
    assert result.person.nome == "FULANO DA SILVA"
    assert len(result.benefits) == 1
    assert result.evidence is not None
    assert result.evidence.base64 == "QUJD"
    assert result.query.duration_ms is not None
    assert result.query.duration_ms >= 0


@pytest.mark.asyncio
async def test_zero_results_does_not_capture_evidence(settings, monkeypatch) -> None:
    """Conforme a tabela de cenarios do desafio, apenas casos de sucesso exigem evidencia."""
    browser_manager = _FakeBrowserManager(page=object())
    _install_fake_scraper(
        monkeypatch, search_outcome=SearchOutcome(total_results=0, echoed_term="x", result_hrefs=[])
    )
    evidence_spy = AsyncMock()
    monkeypatch.setattr(qs_module, "capture_evidence", evidence_spy)

    request = QueryRequest(nome="Inexistente")
    result = await run_query(request, settings=settings, browser_manager=browser_manager)

    assert result.status == QueryStatus.NOT_FOUND.value
    assert result.evidence is None
    evidence_spy.assert_not_called()
