"""Testes da camada de orquestracao (query_service), com o PortalScraper e a
captura de evidencia mockados - nunca abrem um navegador de verdade aqui.
Validam especificamente as mensagens EXATAS exigidas pelos 5 cenarios do
desafio, e que o robo NUNCA aceita uma resposta ambigua/generica do Portal
como `not_found` ou `success` sem evidencia inequivoca.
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
    """Imita a interface de `BrowserManager` usada por `run_query`: uma vaga de
    concorrencia (`query_slot`) e paginas/contextos NOVOS a cada chamada de
    `open_fresh_page()` - assim como o real, para que os testes cubram o
    comportamento de "contexto limpo a cada tentativa de retry"."""

    def __init__(self, page_factory=lambda: object()) -> None:
        self._page_factory = page_factory
        self.open_fresh_page_call_count = 0
        self.close_page_call_count = 0

    @asynccontextmanager
    async def query_slot(self):
        yield

    async def open_fresh_page(self):
        self.open_fresh_page_call_count += 1
        context = object()
        page = self._page_factory()
        return context, page

    async def close_page(self, context, page) -> None:  # noqa: ANN001, ARG002
        self.close_page_call_count += 1


@pytest.fixture
def settings() -> Settings:
    return Settings(_env_file=None)  # type: ignore[call-arg]


@pytest.fixture
def fast_retry_settings() -> Settings:
    """Settings com retry rapido, para testes que precisam esgotar tentativas sem ficar lentos."""
    return Settings(_env_file=None, retry_max_attempts=3, retry_backoff_seconds=0.01)  # type: ignore[call-arg]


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


def _install_fake_scraper_with_sequences(
    monkeypatch,
    *,
    search_outcome_sequence: list | None = None,
    search_outcome: SearchOutcome | None = None,
    overview_sequence: list | None = None,
    benefits=None,
):
    """Como `_install_fake_scraper`, mas `search`/`extract_overview` podem devolver um
    valor DIFERENTE a cada chamada, simulando tentativas sucessivas de retry
    (cada uma com um contexto novo) que observam estados diferentes do Portal -
    o cenario real do bug relatado."""
    fake_scraper = AsyncMock()
    fake_scraper.navigate_to_search = AsyncMock(return_value=None)
    if search_outcome_sequence is not None:
        fake_scraper.search = AsyncMock(side_effect=search_outcome_sequence)
    else:
        fake_scraper.search = AsyncMock(return_value=search_outcome)
    fake_scraper.open_result = AsyncMock(return_value=None)
    if overview_sequence is not None:
        fake_scraper.extract_overview = AsyncMock(side_effect=overview_sequence)
    else:
        fake_scraper.extract_overview = AsyncMock(return_value=PersonOverview())
    fake_scraper.collect_benefits = AsyncMock(return_value=benefits or [])

    def _factory(page, settings, logger):  # noqa: ANN001, ARG001
        return fake_scraper

    monkeypatch.setattr(qs_module, "PortalScraper", _factory)
    return fake_scraper


@pytest.mark.asyncio
async def test_invalid_cpf_returns_invalid_input_without_touching_browser(settings, monkeypatch) -> None:
    browser_manager = _FakeBrowserManager()
    query_slot_spy = AsyncMock()
    monkeypatch.setattr(browser_manager, "query_slot", query_slot_spy)

    request = QueryRequest(cpf="123")
    result = await run_query(request, settings=settings, browser_manager=browser_manager)

    assert result.status == QueryStatus.INVALID_INPUT.value
    assert result.error is not None
    assert "11 digitos" in result.error.message
    query_slot_spy.assert_not_called()


@pytest.mark.asyncio
async def test_cpf_not_found_uses_exact_required_message(settings, monkeypatch) -> None:
    """`not_found` so pode acontecer quando o Portal confirma o texto literal '0'."""
    browser_manager = _FakeBrowserManager()
    _install_fake_scraper(
        monkeypatch,
        search_outcome=SearchOutcome(
            total_results=0, echoed_term="", result_hrefs=[], raw_count_text="0"
        ),
    )

    request = QueryRequest(cpf="111.444.777-35")
    result = await run_query(request, settings=settings, browser_manager=browser_manager)

    assert result.status == QueryStatus.NOT_FOUND.value
    assert result.error is not None
    assert result.error.message == "Não foi possível retornar os dados no tempo de resposta solicitado"


@pytest.mark.asyncio
async def test_nis_not_found_uses_exact_required_message(settings, monkeypatch) -> None:
    browser_manager = _FakeBrowserManager()
    _install_fake_scraper(
        monkeypatch,
        search_outcome=SearchOutcome(
            total_results=0, echoed_term="", result_hrefs=[], raw_count_text="0"
        ),
    )

    request = QueryRequest(nis="12345678900")
    result = await run_query(request, settings=settings, browser_manager=browser_manager)

    assert result.status == QueryStatus.NOT_FOUND.value
    assert result.error.message == "Não foi possível retornar os dados no tempo de resposta solicitado"


@pytest.mark.asyncio
async def test_name_not_found_uses_dynamic_zero_results_message(settings, monkeypatch) -> None:
    browser_manager = _FakeBrowserManager()
    _install_fake_scraper(
        monkeypatch,
        search_outcome=SearchOutcome(
            total_results=0,
            echoed_term="Xyzqwklzxcvnomeinexistente",
            result_hrefs=[],
            raw_count_text="0",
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
    browser_manager = _FakeBrowserManager()
    overview = PersonOverview(nome="FULANO DA SILVA", cpf_ou_nis_mascarado="***.111.222-**")
    benefits = [BenefitDetail(programa="Bolsa Família", resumo={"resumo_texto": "ativo"})]
    _install_fake_scraper(
        monkeypatch,
        search_outcome=SearchOutcome(
            total_results=1,
            echoed_term="Fulano",
            result_hrefs=["/busca/pessoa-fisica/1-fulano"],
            raw_count_text="1",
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
    browser_manager = _FakeBrowserManager()
    _install_fake_scraper(
        monkeypatch,
        search_outcome=SearchOutcome(
            total_results=0, echoed_term="x", result_hrefs=[], raw_count_text="0"
        ),
    )
    evidence_spy = AsyncMock()
    monkeypatch.setattr(qs_module, "capture_evidence", evidence_spy)

    request = QueryRequest(nome="Inexistente")
    result = await run_query(request, settings=settings, browser_manager=browser_manager)

    assert result.status == QueryStatus.NOT_FOUND.value
    assert result.evidence is None
    evidence_spy.assert_not_called()


# ---------------------------------------------------------------------------
# Regressao do bug relatado em producao: consultas concorrentes por nomes/CPF
# DIFERENTES retornaram todas o MESMO registro generico (sem relacao com o
# termo pesquisado), com status="success" e nenhum sinal de erro. A causa
# raiz era dupla:
#   1. Nenhuma verificacao de que o registro aberto realmente correspondia
#      ao que foi buscado.
#   2. Retries reaproveitavam o MESMO contexto/pagina da tentativa anterior,
#      entao um estado "preso" do Portal nunca tinha chance real de mudar.
# Estes testes travam os dois comportamentos.
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_mismatched_result_is_not_accepted_as_success(
    fast_retry_settings, monkeypatch
) -> None:
    """Reproduz o bug relatado: o scraper "acha" um resultado, mas ele nao tem
    nenhuma relacao com o nome pesquisado (ex.: pessoa generica devolvida sob
    carga). Mesmo esgotando os retries, a consulta NUNCA pode terminar como
    "success" com a pessoa errada - deve terminar como erro explicito."""
    browser_manager = _FakeBrowserManager()
    unrelated_person = PersonOverview(nome="A AI PIRAHA", identificadores={"CPF": "***.569.542-**"})
    fake_scraper = _install_fake_scraper_with_sequences(
        monkeypatch,
        search_outcome=SearchOutcome(
            total_results=10000,
            echoed_term="Silva",
            result_hrefs=["/busca/pessoa-fisica/1-x"],
            raw_count_text="10.000",
        ),
        # todas as tentativas (ate esgotar o retry) devolvem a MESMA pessoa
        # sem relacao com a busca, exatamente como no bug relatado.
        overview_sequence=[unrelated_person] * fast_retry_settings.retry_max_attempts,
    )
    evidence_spy = AsyncMock()
    monkeypatch.setattr(qs_module, "capture_evidence", evidence_spy)

    request = QueryRequest(nome="Silva")
    result = await run_query(request, settings=fast_retry_settings, browser_manager=browser_manager)

    assert result.status != QueryStatus.SUCCESS.value, (
        "BUG: consulta por 'Silva' aceitou 'A AI PIRAHA' (pessoa sem relacao "
        "com a busca) como resultado valido."
    )
    assert result.status != QueryStatus.NOT_FOUND.value, (
        "BUG: uma resposta generica/ambigua do Portal (nao uma confirmacao real "
        "de '0 resultados') foi tratada como not_found sem evidencia suficiente."
    )
    assert result.status == QueryStatus.ERROR.value
    assert result.person is None
    evidence_spy.assert_not_called()
    # o scraper deve ter tentado novamente (nao aceitou o 1o resultado errado de primeira)
    assert fake_scraper.search.await_count == fast_retry_settings.retry_max_attempts
    # cada tentativa deve ter usado um CONTEXTO/PAGINA NOVOS (nao reaproveitados)
    assert browser_manager.open_fresh_page_call_count == fast_retry_settings.retry_max_attempts
    assert browser_manager.close_page_call_count == fast_retry_settings.retry_max_attempts


@pytest.mark.asyncio
async def test_mismatched_cpf_result_is_not_accepted_as_success(
    fast_retry_settings, monkeypatch
) -> None:
    """Mesma regressao, agora para busca por CPF (o outro caso do bug relatado)."""
    browser_manager = _FakeBrowserManager()
    unrelated_person = PersonOverview(nome="A AI PIRAHA", identificadores={"CPF": "***.569.542-**"})
    fake_scraper = _install_fake_scraper_with_sequences(
        monkeypatch,
        search_outcome=SearchOutcome(
            total_results=10000,
            echoed_term="",
            result_hrefs=["/busca/pessoa-fisica/1-x"],
            raw_count_text="10.000",
        ),
        overview_sequence=[unrelated_person] * fast_retry_settings.retry_max_attempts,
    )
    evidence_spy = AsyncMock()
    monkeypatch.setattr(qs_module, "capture_evidence", evidence_spy)

    request = QueryRequest(cpf="111.444.777-35")
    result = await run_query(request, settings=fast_retry_settings, browser_manager=browser_manager)

    assert result.status != QueryStatus.SUCCESS.value, (
        "BUG: consulta por CPF aceitou 'A AI PIRAHA' (pessoa sem relacao com "
        "o CPF buscado) como resultado valido."
    )
    assert result.status != QueryStatus.NOT_FOUND.value
    assert result.status == QueryStatus.ERROR.value
    assert result.person is None
    evidence_spy.assert_not_called()
    assert fake_scraper.search.await_count == fast_retry_settings.retry_max_attempts


@pytest.mark.asyncio
async def test_recovers_on_retry_after_one_mismatched_attempt(
    fast_retry_settings, monkeypatch
) -> None:
    """Se a 1a tentativa devolve o resultado generico errado mas uma tentativa
    seguinte devolve o registro correto, a consulta deve terminar com SUCESSO
    e com os dados da pessoa CORRETA - o retry deve efetivamente refazer a
    busca (nao reabrir o mesmo link errado)."""
    browser_manager = _FakeBrowserManager()
    wrong_person = PersonOverview(nome="A AI PIRAHA", identificadores={"CPF": "***.569.542-**"})
    correct_person = PersonOverview(
        nome="GISLAINE SILVA DA SILVA", identificadores={"CPF": "***.853.780-**"}
    )
    _install_fake_scraper_with_sequences(
        monkeypatch,
        search_outcome=SearchOutcome(
            total_results=10000,
            echoed_term="Silva",
            result_hrefs=["/busca/pessoa-fisica/1-x"],
            raw_count_text="10.000",
        ),
        overview_sequence=[wrong_person, correct_person],
    )
    monkeypatch.setattr(
        qs_module,
        "capture_evidence",
        AsyncMock(
            return_value=Evidence(
                file_path="e.png",
                file_name="e.png",
                captured_at=datetime.now(UTC),
                size_bytes=1,
                base64="QQ==",
            )
        ),
    )

    request = QueryRequest(nome="Silva")
    result = await run_query(request, settings=fast_retry_settings, browser_manager=browser_manager)

    assert result.status == QueryStatus.SUCCESS.value
    assert result.person is not None
    assert result.person.nome == "GISLAINE SILVA DA SILVA"
    # a 2a tentativa precisa ter usado um contexto NOVO, nao o da 1a
    assert browser_manager.open_fresh_page_call_count == 2
    # a 1a tentativa (errada) fecha ao ser descartada; a 2a (vencedora) fecha
    # no final da consulta (apos capturar evidencia) - as duas fecham, so nao
    # ao mesmo tempo.
    assert browser_manager.close_page_call_count == 2


@pytest.mark.asyncio
async def test_ambiguous_state_with_results_but_no_links_is_not_treated_as_not_found(
    fast_retry_settings, monkeypatch
) -> None:
    """Bug relatado: o Portal pode devolver total_results > 0 (ex.: '10.000')
    SEM renderizar nenhum link de resultado - isso NAO e uma confirmacao de
    '0 resultados' (o texto bruto nao e '0') nem um resultado utilizavel.
    Deve virar erro apos esgotar os retries, NUNCA `not_found` (que exige a
    confirmacao inequivoca do Portal) nem `success`."""
    browser_manager = _FakeBrowserManager()
    fake_scraper = _install_fake_scraper_with_sequences(
        monkeypatch,
        search_outcome=SearchOutcome(
            total_results=10000, echoed_term="Xyz", result_hrefs=[], raw_count_text="10.000"
        ),
        overview_sequence=[],
    )

    request = QueryRequest(nome="Xyzqwklzxcvnomeinexistente")
    result = await run_query(request, settings=fast_retry_settings, browser_manager=browser_manager)

    assert result.status != QueryStatus.NOT_FOUND.value, (
        "BUG: total_results=10000 sem links renderizados foi tratado como "
        "confirmacao de '0 resultados' sem evidencia suficiente."
    )
    assert result.status != QueryStatus.SUCCESS.value
    assert result.status == QueryStatus.ERROR.value
    # extract_overview nunca deveria ter sido chamado (nao ha link para abrir)
    fake_scraper.extract_overview.assert_not_called()
    assert fake_scraper.search.await_count == fast_retry_settings.retry_max_attempts


@pytest.mark.asyncio
async def test_genuine_zero_after_ambiguous_attempts_still_reports_not_found(
    fast_retry_settings, monkeypatch
) -> None:
    """Uma tentativa pode bater no estado ambiguo (10.000/sem links), mas se uma
    tentativa seguinte com contexto novo trouxer a confirmacao real de '0
    resultados' do Portal, a consulta deve terminar como `not_found` com a
    mensagem exata - o retry tem que conseguir chegar num estado limpo."""
    browser_manager = _FakeBrowserManager()
    _install_fake_scraper_with_sequences(
        monkeypatch,
        search_outcome_sequence=[
            SearchOutcome(
                total_results=10000, echoed_term="Xyz", result_hrefs=[], raw_count_text="10.000"
            ),
            SearchOutcome(
                total_results=0, echoed_term="Xyzqwklzxcvnomeinexistente", result_hrefs=[],
                raw_count_text="0",
            ),
        ],
    )

    request = QueryRequest(nome="Xyzqwklzxcvnomeinexistente")
    result = await run_query(request, settings=fast_retry_settings, browser_manager=browser_manager)

    assert result.status == QueryStatus.NOT_FOUND.value
    assert (
        result.error.message
        == "Foram encontrados 0 resultados para o termo Xyzqwklzxcvnomeinexistente"
    )
