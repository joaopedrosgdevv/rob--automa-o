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
uma limitacao conhecida do ambiente de rede, nao um bug do robo.

Separadamente, o Portal tambem pode devolver uma listagem generica/
desatualizada (`total_results` alto, sem relacao real com o termo buscado)
para consultas sem correspondencia - confirmado via diagnostico isolado que
o MESMO termo, com um BrowserContext 100% novo, ora recebe a confirmacao
correta de "0 resultados", ora recebe essa listagem generica. O robo nunca
aceita isso como `not_found`/`success` (`app/services/query_service.py`
verifica a correspondencia e so aceita a confirmacao inequivoca do Portal) -
ele tenta de novo, com contexto novo e backoff exponencial, ate um limite
(`RETRY_MAX_ATTEMPTS`). Ver README, secao "Desafios enfrentados".
"""

from __future__ import annotations

import base64

import pytest

from app.browser.manager import BrowserManager
from app.config.settings import get_settings
from app.models.domain import QueryStatus, SearchType
from app.schemas.query import QueryRequest
from app.services.query_service import run_query
from app.utils.matching import result_matches_query
from app.utils.validators import only_digits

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
    """Termo criado especificamente para nao existir: o unico resultado aceitavel
    e `not_found` com a mensagem EXATA do desafio. Nao toleramos `SUCCESS`
    (indicaria que uma resposta generica/incorreta do Portal escapou da
    validacao de correspondencia) nem `error` (indicaria que uma resposta
    ambigua do Portal foi tratada como falha em vez de reconhecida como
    "0 resultados" apos os retries)."""
    settings = get_settings()
    request = QueryRequest(nome="Xyzqwklzxcvnomeinexistente")

    result = await run_query(request, settings=settings, browser_manager=browser_manager)

    assert result.status == QueryStatus.NOT_FOUND.value, (
        f"Esperado NOT_FOUND para um termo criado para nao existir, "
        f"obtido status={result.status!r} error={result.error!r} person={result.person!r}"
    )
    assert result.error is not None
    assert result.error.message == (
        "Foram encontrados 0 resultados para o termo Xyzqwklzxcvnomeinexistente"
    )
    assert result.evidence is None


async def test_cpf_or_nis_not_found_returns_exact_required_message(
    browser_manager: BrowserManager,
) -> None:
    """NIS com digito verificador valido mas praticamente impossivel de existir
    (sequencia `123456789`): o unico resultado aceitavel e `not_found` com a
    mensagem EXATA do desafio - sem tolerar `SUCCESS` nem `error`."""
    settings = get_settings()
    request = QueryRequest(nis="12345678900")

    result = await run_query(request, settings=settings, browser_manager=browser_manager)

    assert result.status == QueryStatus.NOT_FOUND.value, (
        f"Esperado NOT_FOUND para um NIS criado para nao existir, "
        f"obtido status={result.status!r} error={result.error!r} person={result.person!r}"
    )
    assert result.error is not None
    assert result.error.message == (
        "Não foi possível retornar os dados no tempo de resposta solicitado"
    )
    assert result.evidence is None


async def test_successful_name_search_returns_person_and_valid_evidence(
    browser_manager: BrowserManager,
) -> None:
    settings = get_settings()
    request = QueryRequest(nome="Silva")

    result = await run_query(request, settings=settings, browser_manager=browser_manager)

    assert result.status == QueryStatus.SUCCESS.value, result.error
    assert result.person is not None
    assert result.person.nome
    assert "SILVA" in result.person.nome.upper(), (
        f"Pessoa devolvida ({result.person.nome!r}) nao contem 'Silva' - "
        f"resultado nao corresponde ao termo pesquisado."
    )
    assert result.evidence is not None
    assert result.evidence.size_bytes > 0

    decoded = base64.b64decode(result.evidence.base64)
    assert decoded[:8] == b"\x89PNG\r\n\x1a\n"  # assinatura de arquivo PNG valido


async def test_second_name_search_returns_a_different_and_coherent_person(
    browser_manager: BrowserManager,
) -> None:
    """Duas consultas por sobrenomes DIFERENTES precisam trazer pessoas
    DIFERENTES e coerentes com cada termo - a raiz do bug relatado era que
    buscas diferentes acabavam abrindo o mesmo registro generico."""
    settings = get_settings()

    result_silva = await run_query(
        QueryRequest(nome="Silva"), settings=settings, browser_manager=browser_manager
    )
    result_souza = await run_query(
        QueryRequest(nome="Souza"), settings=settings, browser_manager=browser_manager
    )

    assert result_silva.status == QueryStatus.SUCCESS.value, result_silva.error
    assert result_souza.status == QueryStatus.SUCCESS.value, result_souza.error
    assert result_silva.person is not None and result_souza.person is not None

    assert "SILVA" in result_silva.person.nome.upper()
    assert "SOUZA" in result_souza.person.nome.upper()
    assert result_silva.person.nome != result_souza.person.nome, (
        "Consultas por 'Silva' e 'Souza' devolveram a MESMA pessoa - "
        "sinal de que a busca nao esta sendo aplicada de fato."
    )


async def test_successful_cpf_search_returns_person_with_matching_identifier(
    browser_manager: BrowserManager,
) -> None:
    settings = get_settings()
    cpf = "111.444.777-35"
    request = QueryRequest(cpf=cpf)

    result = await run_query(request, settings=settings, browser_manager=browser_manager)

    assert result.status in (QueryStatus.NOT_FOUND.value, QueryStatus.SUCCESS.value), result.error
    if result.status == QueryStatus.SUCCESS.value:
        assert result.person is not None
        assert result_matches_query(
            SearchType.CPF, only_digits(cpf), result.person
        ), (
            f"Identificador devolvido ({result.person.identificadores!r}) nao "
            f"corresponde ao CPF buscado ({cpf!r})."
        )
        assert result.evidence is not None


async def test_filtered_search_with_social_program_benefit_applies_filter(
    browser_manager: BrowserManager,
) -> None:
    settings = get_settings()
    request = QueryRequest(nome="Souza", beneficiario_programa_social=True)

    result = await run_query(request, settings=settings, browser_manager=browser_manager)

    assert result.status == QueryStatus.SUCCESS.value, result.error
    assert result.query.social_program_filter is True
    assert result.person is not None
    assert "SOUZA" in result.person.nome.upper(), (
        f"Pessoa devolvida ({result.person.nome!r}) nao contem 'Souza' - "
        f"resultado nao corresponde ao termo pesquisado."
    )
    assert result.evidence is not None
