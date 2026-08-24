"""Automacao da consulta de Pessoa Fisica no Portal da Transparencia.

Os seletores usados aqui foram validados inspecionando o DOM real do Portal
(ver scripts/explore_portal.py e scripts/_exploration/) e priorizam, nesta
ordem: papeis/rotulos acessiveis (`get_by_role`), ids estaveis do proprio
componente do Portal (ex.: `#termo`, `#countResultados`) e, por ultimo,
classes semanticas (`a.link-busca-nome`). Nenhuma logica depende de posicao
(x, y) ou indice puro de elementos genericos.
"""

from __future__ import annotations

import re
from collections.abc import AsyncIterator
from dataclasses import dataclass, field
from logging import LoggerAdapter

from playwright.async_api import Locator, Page, expect

from app.config.settings import Settings
from app.exceptions import NavigationError, PortalUnavailableError
from app.models.domain import BenefitDetail, PersonOverview
from app.scraper.waf import is_waf_challenge_html

SEARCH_PATH = "/pessoa-fisica/busca/lista"

_SEARCH_INPUT = "#termo"
_SEARCH_SUBMIT_ROLE_NAME = "Enviar dados do formulário de busca"
_REFINE_ACCORDION_ROLE_NAME = "Refine a Busca"
_SOCIAL_FILTER_CHECKBOX = "#beneficiarioProgramaSocial"
_REFINED_SUBMIT_BUTTON = "#btnConsultarPF"
_RESULT_LINKS = "#resultados a.link-busca-nome"
_COUNT_RESULTADOS = "#countResultados"
_INFO_TERMO_STRONG = "#infoTermo strong"

KNOWN_BENEFIT_PROGRAMS = ("Auxílio Brasil", "Auxílio Emergencial", "Bolsa Família")


@dataclass
class SearchOutcome:
    total_results: int
    echoed_term: str
    result_hrefs: list[str] = field(default_factory=list)
    raw_count_text: str = ""
    """Texto EXATO de `#countResultados` (ex.: "0", "10.000") - usado para
    distinguir com seguranca uma confirmacao inequivoca de "0 resultados"
    (texto literalmente "0") de qualquer outro estado, sem depender da
    conversao numerica (que trata "" e "0" da mesma forma)."""


class PortalScraper:
    """Encapsula toda a interacao com o Portal da Transparencia para uma unica pagina/consulta."""

    def __init__(self, page: Page, settings: Settings, logger: LoggerAdapter) -> None:
        self._page = page
        self._settings = settings
        self._logger = logger

    async def _assert_not_waf_challenge(self, *, stage: str) -> None:
        html = await self._page.content()
        if is_waf_challenge_html(html):
            self._logger.error("Desafio anti-bot (AWS WAF) detectado na etapa '%s'", stage)
            raise PortalUnavailableError(
                f"Portal apresentou desafio anti-bot (AWS WAF) na etapa '{stage}'.",
                user_message=(
                    "O Portal da Transparência apresentou um desafio de verificação "
                    "anti-robô (CAPTCHA) e a consulta não pode prosseguir de forma "
                    "automatizada. Tente novamente mais tarde."
                ),
            )

    async def navigate_to_search(self) -> None:
        url = f"{self._settings.portal_base_url}{SEARCH_PATH}"
        self._logger.info("Navegando para a consulta de Pessoa Física: %s", url)
        try:
            await self._page.goto(url, wait_until="domcontentloaded")
        except Exception as exc:  # noqa: BLE001
            # NavigationError (nao PortalUnavailableError): esta e a falha
            # transitoria mais comum (timeout de rede na 1a navegacao) e
            # precisa ser do tipo que `with_retry` reconhece no chamador
            # (query_service.py), senao o retry configurado nunca dispara.
            raise NavigationError(f"Falha ao acessar o Portal em {url}: {exc}") from exc
        await self._assert_not_waf_challenge(stage="navegacao-busca")

        # Observado na pratica: sob rate-limiting/carga, o Portal por vezes
        # fecha a conexao com uma resposta truncada no meio do <head> (sem
        # <body> nenhum) - o Chromium ainda considera isso "carregado"
        # (domcontentloaded dispara normalmente), entao so percebemos o
        # problema tentando localizar o campo de busca. Detectar isso aqui,
        # de forma explicita, da um erro claro e retentavel em vez de um
        # timeout confuso mais tarde no preenchimento do formulario.
        try:
            await self._page.locator(_SEARCH_INPUT).wait_for(state="visible", timeout=15000)
        except Exception as exc:  # noqa: BLE001
            raise NavigationError(
                f"Campo de busca ({_SEARCH_INPUT}) nao ficou disponivel apos navegar para "
                f"{url} - possivel resposta incompleta/truncada do Portal sob rate-limiting."
            ) from exc

        await self._dismiss_cookie_banner()

    async def _dismiss_cookie_banner(self, *, wait_ms: int = 2500) -> None:
        """Fecha o banner de cookies (LGPD) quando presente, para nao obstruir a UI.

        O modal de cookies do Portal renderiza de forma assincrona (pode
        aparecer alguns instantes depois do `domcontentloaded`), entao este
        metodo espera ativamente por ele em vez de apenas checar uma unica
        vez - e e chamado em mais de um ponto do fluxo, pois o modal pode
        surgir bem depois da navegacao inicial (ex.: apos expandir uma secao
        da pagina). E idempotente: se nenhum botao aparecer a tempo, apenas
        segue em frente (a maioria das paginas nao exibe o modal de novo
        depois da primeira rejeicao no mesmo contexto).
        """
        button = self._page.get_by_role("button", name="Rejeitar cookies opcionais")
        try:
            await button.first.wait_for(state="visible", timeout=wait_ms)
        except Exception:  # noqa: BLE001
            return
        try:
            await button.first.click(timeout=2000)
        except Exception:  # noqa: BLE001
            self._logger.debug("Falha ao clicar no botao de cookies (ignorado).", exc_info=True)

    async def _ensure_refine_section_expanded(self) -> None:
        """Garante que a secao 'Refine a Busca' esteja expandida, de forma idempotente.

        O botao de "Refine a Busca" e um TOGGLE: clicar nele quando a secao
        ja esta aberta a fecha de novo. Isso importa porque `search()` roda
        dentro de um wrapper de retry (`with_retry`) que pode reexecutar esta
        funcao inteira do zero sobre a MESMA pagina - se a 1a tentativa ja
        tiver aberto a secao antes de falhar por outro motivo, um clique
        incondicional na 2a tentativa a fecharia de novo, escondendo o
        checkbox do filtro social e quebrando a consulta. Por isso checamos o
        estado atual antes de decidir se ha necessidade de clicar.
        """
        label = self._page.locator('label[for="beneficiarioProgramaSocial"]')
        if await label.is_visible():
            return

        await self._page.get_by_role("button", name=_REFINE_ACCORDION_ROLE_NAME).click()
        try:
            await label.wait_for(state="visible", timeout=5000)
            return
        except Exception:  # noqa: BLE001
            self._logger.debug(
                "Secao 'Refine a Busca' nao abriu no 1o clique; tentando novamente.",
                exc_info=True,
            )

        # Segunda tentativa: cobre tanto o caso de um clique perdido quanto o
        # caso (menos provavel) de o clique anterior ter fechado uma secao
        # que na verdade ja estava aberta.
        await self._page.get_by_role("button", name=_REFINE_ACCORDION_ROLE_NAME).click()
        try:
            await label.wait_for(state="visible", timeout=10000)
        except Exception as exc:  # noqa: BLE001
            # NavigationError (nao a excecao crua do Playwright): assim o
            # retry configurado ao redor de `search()` em query_service.py
            # reconhece esta falha como transitoria e tenta a consulta de
            # novo (com seguranca, ja que este metodo agora e idempotente).
            raise NavigationError(
                "Secao 'Refine a Busca' nao expandiu apos 2 tentativas de clique."
            ) from exc

    async def _check_social_filter_checkbox(self, checkbox: Locator) -> None:
        """Marca o checkbox 'Beneficiário de Programa Social' de forma robusta e idempotente.

        O componente de checkbox do gov.br Design System esconde o input
        nativo via CSS (`.br-checkbox input` fica com `visibility`/tamanho
        zerados) e desenha o quadrado visivel a partir do `<label>`
        associado - por isso a interacao correta e clicar no `<label>`, nao
        esperar o input ficar "visivel" nem tentar `.check()` diretamente
        nele (ambos falham por design, nao por bug de timing).

        Assim como o acordeao "Refine a Busca", o clique no `<label>` e um
        TOGGLE (marca/desmarca). Se esta funcao rodar de novo por causa de um
        retry em `search()` e o checkbox ja estiver marcado da tentativa
        anterior, clicar de novo o desmarcaria - por isso verificamos o
        estado atual primeiro e so clicamos se realmente for preciso.
        """
        if await checkbox.is_checked():
            return

        label = self._page.locator('label[for="beneficiarioProgramaSocial"]')
        await self._dismiss_cookie_banner(wait_ms=800)
        try:
            await label.click(timeout=5000)
        except Exception:  # noqa: BLE001
            self._logger.debug("Click no label falhou (overlay?); tentando com force=True.")
            await label.click(timeout=5000, force=True)

        if not await checkbox.is_checked():
            raise NavigationError(
                "Nao foi possivel marcar o filtro 'Beneficiário de Programa Social' "
                "(checkbox permaneceu desmarcado apos as tentativas de clique)."
            )

    async def search(self, search_value: str, *, social_program_filter: bool) -> SearchOutcome:
        self._logger.info(
            "Preenchendo busca (filtro social=%s)", social_program_filter
        )
        try:
            search_box = self._page.locator(_SEARCH_INPUT)
            await search_box.fill(search_value)

            if social_program_filter:
                await self._ensure_refine_section_expanded()
                checkbox = self._page.locator(_SOCIAL_FILTER_CHECKBOX)
                # O modal de cookies pode renderizar so agora (assincrono) e cobrir
                # os checkboxes recem-expandidos; garantimos que ja foi fechado.
                await self._dismiss_cookie_banner()
                await self._check_social_filter_checkbox(checkbox)
                await self._page.locator(_REFINED_SUBMIT_BUTTON).click()
            else:
                await self._page.get_by_role("button", name=_SEARCH_SUBMIT_ROLE_NAME).click()
        except NavigationError:
            raise
        except Exception as exc:  # noqa: BLE001
            # Qualquer falha aqui (campo nao encontrado, botao nao clicavel)
            # precisa virar NavigationError - senao a excecao crua do
            # Playwright escapa do wrapper de retry em query_service.py, que
            # so reconhece NavigationError como falha transitoria retentavel.
            await self._assert_not_waf_challenge(stage="preenchimento-busca")
            raise NavigationError(
                f"Falha ao preencher/submeter a busca por {search_value!r}: {exc}"
            ) from exc

        try:
            await expect(self._page.locator(_COUNT_RESULTADOS)).not_to_have_text(
                "", timeout=self._settings.browser_navigation_timeout_ms
            )
        except Exception as exc:  # noqa: BLE001
            await self._assert_not_waf_challenge(stage="busca-resultados")
            raise NavigationError(
                f"Timeout aguardando o resultado da busca por {search_value!r}: {exc}"
            ) from exc

        await self._assert_not_waf_challenge(stage="busca-resultados")

        raw_count_text = (await self._page.locator(_COUNT_RESULTADOS).text_content() or "").strip()
        total_results = int(re.sub(r"\D", "", raw_count_text) or "0")

        echoed_term = ""
        info_termo = self._page.locator(_INFO_TERMO_STRONG)
        if await info_termo.count() > 0:
            echoed_term = (await info_termo.text_content() or "").strip()

        # Usa `.all()` para obter um snapshot atomico dos elementos: a lista de
        # resultados pode ser re-renderizada pelo Portal logo apos o contador
        # ser atualizado, entao iterar por indice (`.nth(i)` num loop) e
        # sujeito a uma corrida em que um elemento some entre a leitura da
        # contagem e o acesso a esse indice.
        hrefs = await self._collect_result_hrefs()
        if raw_count_text != "0" and not hrefs:
            # Observado na pratica: a contagem as vezes atualiza um instante
            # antes da lista de links terminar de renderizar. Da uma segunda
            # chance breve (LOCAL, mesma pagina) antes de devolver o estado
            # como esta - a decisao de tratar isso como inconsistencia real
            # (e possivelmente refazer a busca com um contexto novo) fica a
            # cargo de quem chamou `search()`, nao deste metodo: aqui so
            # reportamos fielmente o que foi observado no DOM.
            self._logger.warning(
                "raw_count_text=%r mas nenhum link encontrado ainda; aguardando renderizacao.",
                raw_count_text,
            )
            try:
                await self._page.locator(_RESULT_LINKS).first.wait_for(
                    state="attached", timeout=5000
                )
            except Exception:  # noqa: BLE001
                self._logger.debug(
                    "Nenhum link de resultado apareceu dentro do tempo extra de espera.",
                    exc_info=True,
                )
            hrefs = await self._collect_result_hrefs()

        self._logger.info(
            "Busca concluida: raw_count_text=%r total_results=%s links=%s",
            raw_count_text,
            total_results,
            len(hrefs),
        )
        return SearchOutcome(
            total_results=total_results,
            echoed_term=echoed_term,
            result_hrefs=hrefs,
            raw_count_text=raw_count_text,
        )

    async def _collect_result_hrefs(self) -> list[str]:
        """Coleta os hrefs dos resultados via `.all()` (snapshot atomico dos elementos).

        Iterar por indice (`.nth(i)` num loop) e sujeito a corrida com o
        Portal re-renderizando a lista, entao preferimos capturar todos os
        Locators de uma vez.
        """
        hrefs: list[str] = []
        for link in await self._page.locator(_RESULT_LINKS).all():
            try:
                href = await link.get_attribute("href", timeout=3000)
            except Exception:  # noqa: BLE001
                self._logger.debug("Falha ao ler href de um resultado (ignorado).", exc_info=True)
                continue
            if href:
                hrefs.append(href)
        return hrefs

    async def open_result(self, href: str) -> None:
        url = href if href.startswith("http") else f"{self._settings.portal_base_url}{href}"
        self._logger.info("Abrindo registro: %s", url)
        try:
            await self._page.goto(url, wait_until="domcontentloaded")
        except Exception as exc:  # noqa: BLE001
            raise NavigationError(f"Falha ao navegar para o registro {url}: {exc}") from exc
        await self._assert_not_waf_challenge(stage="abertura-registro")
        await self._dismiss_cookie_banner()
        try:
            await self._page.locator("section.dados-tabelados").wait_for(
                state="visible", timeout=self._settings.browser_action_timeout_ms
            )
        except Exception as exc:  # noqa: BLE001
            # Mesmo caso de resposta truncada/incompleta descrito em
            # navigate_to_search: precisa virar NavigationError para o retry
            # em query_service.py reconhecer e tentar de novo.
            raise NavigationError(
                f"Painel da pessoa nao carregou apos abrir {url} - "
                "possivel resposta incompleta/truncada do Portal sob rate-limiting."
            ) from exc

    async def extract_overview(self) -> PersonOverview:
        overview = PersonOverview()

        summary_blocks = self._page.locator("section.dados-tabelados .row > div")
        block_count = await summary_blocks.count()
        for i in range(block_count):
            block = summary_blocks.nth(i)
            label_locator = block.locator("strong").first
            value_locator = block.locator("span").first
            if await label_locator.count() == 0 or await value_locator.count() == 0:
                continue
            label = (await label_locator.text_content() or "").strip()
            value = re.sub(r"\s+", " ", (await value_locator.text_content() or "")).strip()
            if not label:
                continue
            overview.identificadores[label] = value
            if label.lower() == "nome":
                overview.nome = value
            elif label.lower() == "cpf":
                overview.cpf_ou_nis_mascarado = value

        async for title, _content_locator, raw_text in self._iter_accordion_sections():
            overview.raw_sections[title] = {"conteudo": raw_text}
            overview.programas_sociais_detectados.extend(
                programa for programa in KNOWN_BENEFIT_PROGRAMS if programa in raw_text
            )

        return overview

    async def _iter_accordion_sections(self) -> AsyncIterator[tuple[str, Locator, str]]:
        """Itera as secoes do acordeao do panorama, uma a uma: (titulo, locator do conteudo, texto).

        O texto de cada secao e obtido via um seletor de id global
        (`#{controls_id}`), que e o metodo comprovadamente confiavel neste
        Portal para ler o conteudo de uma secao do `br-accordion` mesmo
        quando ela esta visualmente recolhida.
        """
        accordion_items = self._page.locator("#accordion1 > .item")
        item_count = await accordion_items.count()
        for i in range(item_count):
            item = accordion_items.nth(i)
            title_locator = item.locator(".title").first
            if await title_locator.count() == 0:
                continue
            title = (await title_locator.text_content() or "").strip()
            controls_id = await item.locator("button.header").first.get_attribute("aria-controls")
            if not controls_id:
                continue
            content_locator = self._page.locator(f"#{controls_id}")
            if await content_locator.count() == 0:
                continue
            raw_text = re.sub(r"\s+", " ", (await content_locator.inner_text()) or "").strip()
            yield title, content_locator, raw_text

    async def collect_benefits(self) -> list[BenefitDetail]:
        """Coleta detalhes de cada beneficio social (Auxílio Brasil/Emergencial, Bolsa Família).

        Nota: na pratica, o Portal nao agrupa os programas sociais numa unica
        secao dedicada do acordeao - um programa como "Auxílio Emergencial"
        pode aparecer dentro da secao geral "Recebimentos de recursos" (isso
        foi confirmado inspecionando um registro real). Por isso cada secao do
        acordeao e verificada individualmente (mesma leitura por id global
        usada em `extract_overview`), em vez de restringir a busca a uma unica
        secao cujo titulo mencione "beneficios".
        """
        benefits: list[BenefitDetail] = []
        async for _title, content_locator, raw_text in self._iter_accordion_sections():
            for programa in KNOWN_BENEFIT_PROGRAMS:
                if programa not in raw_text:
                    continue
                benefits.append(await self._collect_single_benefit(content_locator, programa))

        return benefits

    async def _collect_single_benefit(
        self, section_content: Locator, programa: str
    ) -> BenefitDetail:
        card = section_content.locator(f"text={programa}").first
        resumo: dict[str, str] = {}
        detalhes: dict[str, str] = {}
        detalhes_acessiveis = False
        observacao: str | None = None

        try:
            container = card.locator(
                "xpath=ancestor::*[self::div or self::li][1]"
            )
            resumo_text = re.sub(r"\s+", " ", (await container.inner_text()) or "").strip()
            resumo = {"resumo_texto": resumo_text}
        except Exception:  # noqa: BLE001
            self._logger.warning("Falha ao ler o resumo do beneficio %s", programa, exc_info=True)
            observacao = "Falha ao ler o card-resumo deste beneficio no panorama."

        detail_link = section_content.locator(
            f"xpath=.//*[contains(text(), '{programa}')]/following::a[1]"
        ).first
        try:
            if await detail_link.count() > 0:
                label = (await detail_link.text_content() or "").strip().lower()
                if any(k in label for k in ("detalh", "ver mais", "saiba mais")):
                    href = await detail_link.get_attribute("href")
                    if href:
                        detail_url = (
                            href
                            if href.startswith("http")
                            else f"{self._settings.portal_base_url}{href}"
                        )
                        detalhes = await self._extract_detail_page(detail_url)
                        detalhes_acessiveis = True
        except Exception:  # noqa: BLE001
            self._logger.warning(
                "Falha ao acessar detalhes do beneficio %s", programa, exc_info=True
            )
            observacao = (observacao or "") + " Falha ao acessar a pagina de detalhamento."

        return BenefitDetail(
            programa=programa,
            resumo=resumo,
            detalhes=detalhes,
            detalhes_acessiveis=detalhes_acessiveis,
            observacao=observacao,
        )

    async def _extract_detail_page(self, url: str) -> dict[str, str]:
        context = self._page.context
        detail_page = await context.new_page()
        try:
            await detail_page.goto(url, wait_until="domcontentloaded")
            html = await detail_page.content()
            if is_waf_challenge_html(html):
                raise PortalUnavailableError("WAF challenge na pagina de detalhe do beneficio.")
            content_locator = detail_page.locator("#main-content")
            if await content_locator.count() == 0:
                content_locator = detail_page.locator("body")
            text = re.sub(r"\s+", " ", (await content_locator.inner_text()) or "")
            return {"resumo_texto": text[:4000]}
        finally:
            await detail_page.close()
