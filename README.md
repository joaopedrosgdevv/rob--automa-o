# Robô de Consulta — Portal da Transparência

Robô RPA em Python/Playwright que consulta o [Portal da Transparência](https://portaldatransparencia.gov.br/) do Governo Federal por **Nome, CPF ou NIS**, extrai o painel "Pessoa Física — Panorama da relação da pessoa com o Governo Federal", coleta detalhes de benefícios sociais (Auxílio Brasil, Auxílio Emergencial, Bolsa Família) e devolve tudo — incluindo uma evidência (screenshot) em Base64 — em um JSON estruturado. Inclui API FastAPI, suporte a execuções concorrentes e integração opcional com Google Drive/Sheets.

> Desenvolvido para o **Desafio Full Stack Developer — Python (RPA e Hiperautomação)** da mostQI.

## Índice

- [Arquitetura](#arquitetura)
- [Tecnologias](#tecnologias)
- [Estrutura de pastas](#estrutura-de-pastas)
- [Instalação](#instalação)
- [Configuração (.env)](#configuração-env)
- [Como executar o robô (CLI)](#como-executar-o-robô-cli)
- [Como executar a API](#como-executar-a-api)
- [Exemplos de request/response](#exemplos-de-requestresponse)
- [Concorrência](#concorrência)
- [Testes](#testes)
- [Qualidade de código](#qualidade-de-código-lintmypy)
- [Docker](#docker)
- [Parte 2 — Google Drive / Sheets (bônus)](#parte-2--google-drive--sheets-bônus)
- [Decisões técnicas](#decisões-técnicas)
- [Desafios enfrentados](#desafios-enfrentados)
- [Limitações conhecidas](#limitações-conhecidas)

## Arquitetura

```
Cliente (CLI / HTTP)
        │
        ▼
 app/services/query_service.py   ── orquestra: valida → abre página → raspa → evidência → monta JSON
        │
        ├── app/utils/validators.py     (CPF/NIS/nome — antes de abrir o navegador)
        ├── app/browser/manager.py      (1 Browser compartilhado, 1 BrowserContext por consulta)
        ├── app/scraper/portal.py       (navegação, busca, parsing do panorama, benefícios)
        ├── app/scraper/waf.py          (detecção do desafio anti-bot do Portal)
        ├── app/utils/evidence.py       (screenshot → PNG → Base64, com validação round-trip)
        └── app/models/domain.py        (QueryResult — contrato único de resposta)

app/api/                          FastAPI (Swagger em /docs), reaproveita query_service
app/services/google_integration.py  Parte 2 — Google Drive/Sheets (OAuth 2.0)
scripts/                          CLI, demo de concorrência, export Google
tests/{unit,integration,e2e}      pytest (mocks) + pytest (API) + pytest real contra o Portal
```

Cada consulta roda em seu próprio `BrowserContext` (não reaproveita cookies/estado entre consultas), sobre um único `Browser` Chromium compartilhado — leve o suficiente para várias consultas concorrentes sem pagar o custo de subir um processo de browser por consulta. Um `asyncio.Semaphore` (`MAX_CONCURRENT_QUERIES`) limita quantas rodam ao mesmo tempo.

## Tecnologias

- **Python 3.13** com tipagem estática (`mypy`)
- **Playwright** (assíncrono) — navegador real, seletores por role/label/id estáveis
- **FastAPI** + **Pydantic v2** — API, validação de request/response, Swagger/OpenAPI automático
- **pytest** + **pytest-asyncio** — testes unitários, de integração (API) e E2E reais
- **Ruff** + **mypy** — lint e checagem de tipos
- **tenacity** — retries limitados para falhas transitórias de navegação
- **google-api-python-client** + **google-auth-oauthlib** — Parte 2 (bônus)

## Estrutura de pastas

```
app/
  api/            FastAPI: app.py, routers/ (health, consultas), dependencies, error_handlers
  browser/        Ciclo de vida do Playwright (BrowserManager)
  config/         Settings (pydantic-settings, lê .env)
  exceptions/     Exceções de dominio (RoboError e subclasses)
  models/         Modelos de domínio (QueryResult, PersonOverview, BenefitDetail, Evidence...)
  schemas/        Request/Response da API (QueryRequest, QueryResponse)
  scraper/        Automação do Portal (portal.py) + detecção de WAF (waf.py)
  services/       Orquestração (query_service.py) + integração Google (google_integration.py)
  utils/          Validadores, evidência/Base64, logging, retry
scripts/
  run_query.py           CLI para 1 consulta
  test_concurrency.py    Demonstração de N consultas simultâneas
  export_to_google.py    Consulta + envia ao Drive/Sheets (Parte 2)
  explore_portal*.py     Scripts exploratórios usados para mapear o DOM real do Portal (ver "Desafios enfrentados")
tests/
  unit/           Mocks — CPF/NIS, Base64, WAF, orquestração, Google
  integration/    API FastAPI (transporte ASGI em memória, sem browser real)
  e2e/            Testes reais contra o Portal (marcados `e2e`, não rodam no `pytest` padrão)
integrations/     Documentação do fluxo de hiperautomação (Parte 2)
evidence/         Screenshots gerados em runtime (gitignored)
data/, logs/      Saída em runtime (gitignored)
```

## Instalação

```bash
# 1. Criar e ativar o virtualenv
python -m venv .venv
# Windows:
.venv\Scripts\activate
# Linux/Mac:
source .venv/bin/activate

# 2. Instalar o projeto e as dependências de dev
pip install -e ".[dev]"

# 3. Instalar o navegador do Playwright (Chromium)
playwright install chromium
```

## Configuração (.env)

```bash
cp .env.example .env
```

Nenhum segredo fica no código: tudo vem de variáveis de ambiente (ver `.env.example` para a lista completa e comentada). Principais:

| Variável | Padrão | Descrição |
| --- | --- | --- |
| `BROWSER_HEADLESS` | `true` | Modo headless (obrigatório em produção) |
| `MAX_CONCURRENT_QUERIES` | `3` | Limite de consultas simultâneas (semáforo) |
| `RETRY_MAX_ATTEMPTS` / `RETRY_BACKOFF_SECONDS` | `7` / `2` | Retries (backoff exponencial, teto 15s) para falhas transitórias/respostas ambíguas |
| `EVIDENCE_DIR` | `evidence` | Onde os screenshots são salvos |
| `API_KEY` | vazio | Se definido, exige header `x-api-key` na API |
| `GOOGLE_OAUTH_CLIENT_SECRET_FILE` | `credentials/client_secret.json` | Parte 2 (bônus) |

## Como executar o robô (CLI)

```bash
python scripts/run_query.py --cpf "111.444.777-35"
python scripts/run_query.py --nis "12345678900"
python scripts/run_query.py --nome "Fulano de Tal da Silva"
python scripts/run_query.py --nome "Silva" --beneficiario-programa-social
python scripts/run_query.py --nome "Fulano" --no-headless   # depuração visual
```

Imprime o `QueryResult` completo em JSON no stdout (o mesmo formato retornado pela API) e o código de saída é `0` para `success`/`not_found`, `1` para `invalid_input`/`error`.

## Como executar a API

```bash
uvicorn app.api.app:app --reload
```

- Swagger UI: <http://127.0.0.1:8000/docs>
- OpenAPI JSON: <http://127.0.0.1:8000/openapi.json>
- Health check: `GET /health`
- Consulta: `POST /consultas`

O `BrowserManager` (Playwright) é iniciado uma única vez no `lifespan` da aplicação e encerrado no shutdown — todas as requisições concorrentes reaproveitam o mesmo `Browser`, cada uma com seu próprio `BrowserContext` isolado.

## Exemplos de request/response

**Request — sucesso (nome + filtro social):**

```bash
curl -X POST http://127.0.0.1:8000/consultas \
  -H "Content-Type: application/json" \
  -d '{"nome": "Souza", "beneficiario_programa_social": true}'
```

**Response (200, truncado):**

```json
{
  "status": "success",
  "query": {
    "execution_id": "ba7a...",
    "search_type": "nome",
    "search_value": "Souza",
    "social_program_filter": true,
    "started_at": "2026-08-24T12:19:55Z",
    "finished_at": "2026-08-24T12:20:22Z",
    "duration_ms": 27013
  },
  "person": {
    "nome": "FULANA DE TAL DA SILVA",
    "cpf_ou_nis_mascarado": "***.123.456-**",
    "identificadores": { "Nome": "...", "CPF": "...", "Localidade": "..." },
    "raw_sections": { "Recebimentos de recursos": { "conteudo": "..." } },
    "programas_sociais_detectados": ["Auxílio Brasil", "Auxílio Emergencial", "Bolsa Família"]
  },
  "benefits": [
    { "programa": "Auxílio Brasil", "resumo": {"resumo_texto": "..."}, "detalhes": {"resumo_texto": "..."}, "detalhes_acessiveis": true },
    { "programa": "Auxílio Emergencial", "resumo": {"...":"..."}, "detalhes_acessiveis": true },
    { "programa": "Bolsa Família", "resumo": {"...":"..."}, "detalhes_acessiveis": true }
  ],
  "evidence": { "file_name": "ba7a...png", "width": 1440, "height": 1564, "size_bytes": 146447, "base64": "iVBORw0KG..." },
  "error": null
}
```

**Response — nome inexistente (200, `status="not_found"`):**

```json
{
  "status": "not_found",
  "person": null, "benefits": [], "evidence": null,
  "error": { "code": "PersonNotFoundError", "message": "Foram encontrados 0 resultados para o termo Xyzqwklzxcvnomeinexistente" }
}
```

**Response — CPF/NIS inexistente (200, `status="not_found"`):**

```json
{
  "error": { "code": "PersonNotFoundError", "message": "Não foi possível retornar os dados no tempo de resposta solicitado" }
}
```

**Response — entrada inválida (422):**

```json
{ "status": "invalid_input", "error": { "code": "InvalidInputError", "message": "Parametro 'cpf' invalido: deve conter 11 digitos." } }
```

O código HTTP reflete o `status`: `200` para `success`/`not_found`, `422` para `invalid_input`, `502` para `error` (falha de infraestrutura/Portal) — mas o corpo **sempre** segue o mesmo formato, então o cliente nunca precisa de dois parsers diferentes.

## Concorrência

```bash
python scripts/test_concurrency.py --queries 3
```

Dispara N consultas reais simultaneamente (cada uma em seu `BrowserContext`) e imprime início/fim/duração de cada uma, mais o ganho de paralelismo. Execução real registrada neste ambiente:

```
consulta-1  status=success  duracao=24.17s  inicio=09:31:23.445965  fim=09:31:47.615607
consulta-2  status=success  duracao=27.06s  inicio=09:31:23.463619  fim=09:31:50.520522
consulta-3  status=success  duracao=25.31s  inicio=09:31:23.474960  fim=09:31:48.780360
Duracao total (paralelo):        27.42s
Soma das duracoes (se serial):   76.53s
Ganho aproximado de paralelismo:  2.79x
```

As três iniciaram em uma janela de 30 ms uma da outra e rodaram sobrepostas — prova de paralelismo real, não sequencial.

## Testes

```bash
pytest                 # unit + integration (rápidos, sem rede) — 75 testes
pytest -m e2e -v       # E2E reais contra o Portal (rede) — 7 testes
pytest -m "" -v        # tudo junto — 82 testes
```

- **Unit** (`tests/unit/`): validadores de CPF/NIS/nome, captura/Base64 de evidência (com PNG sintético, incluindo round-trip), detecção de WAF (contra HTML real capturado do Portal), correspondência busca→resultado (`matching.py` — nome por substring, identificador mascarado por dígitos revelados), orquestração de consulta (`query_service`, com o scraper mockado — valida as mensagens EXATAS dos 5 cenários **e rejeita resultados que não correspondem à busca, com retry e sem sucesso silencioso**), integração Google (config, nomeação de arquivo e resolução de caminho relativo), idempotência das interações do scraper com toggles (acordeão/checkbox) sob retry.
- **Integration** (`tests/integration/`): API FastAPI via transporte ASGI em memória (sem subir servidor nem navegador) — health, Swagger, payload válido/vazio/tipo errado/múltiplos identificadores, proteção por API key, **5 requisições concorrentes na própria API com verificação de que cada resposta contém exatamente os dados da SUA requisição** (sem vazamento/mistura entre chamadas simultâneas).
- **E2E** (`tests/e2e/`): roda o robô de verdade contra `portaldatransparencia.gov.br` — headless, valida as mensagens exatas de sucesso/erro, o PNG do screenshot (assinatura de arquivo válida), o filtro de benefício social, **duas buscas por nomes diferentes confirmando que trazem pessoas diferentes e coerentes**, e que o identificador de uma busca por CPF corresponde ao CPF pesquisado.

## Qualidade de código (lint/mypy)

```bash
ruff check app/ tests/ scripts/
mypy app/
```

Ambos limpos (`All checks passed!` / `Success: no issues found`).

## Docker

```bash
docker compose up --build
```

Usa a imagem oficial `mcr.microsoft.com/playwright/python` (já traz o Chromium e as dependências de sistema). **Não foi possível testar a build neste ambiente** (Docker não está instalado na máquina de desenvolvimento usada) — ver [Limitações conhecidas](#limitações-conhecidas).

## Parte 2 — Google Drive / Sheets (bônus)

```bash
python scripts/export_to_google.py --nome "Fulano de Tal"
```

Executa a consulta e, se `credentials/client_secret.json` existir, envia o JSON ao Google Drive (`{execution_id}_{data_hora}.json`) e registra uma linha no Google Sheets (identificador, nome, CPF, data/hora, link do Drive) via OAuth 2.0. **Sem credenciais**, cai automaticamente para salvar o JSON localmente em `data/` com a mesma convenção de nome, avisando exatamente o que falta configurar — nunca inventa um link de Drive.

### Configurar Google Drive/Sheets

1. Crie um projeto no [Google Cloud Console](https://console.cloud.google.com/), habilite as APIs **Google Drive API** e **Google Sheets API**.
2. Em "Credenciais", crie um **OAuth Client ID** do tipo **Desktop app**, baixe o JSON e salve em `credentials/client_secret.json` (caminho configurável via `GOOGLE_OAUTH_CLIENT_SECRET_FILE`).
3. Crie uma planilha no Google Sheets, copie o ID (da URL) para `GOOGLE_SHEETS_SPREADSHEET_ID`, e o nome da aba para `GOOGLE_SHEETS_WORKSHEET_NAME` (padrão `Consultas`).
4. (Opcional) crie uma pasta no Drive e copie o ID para `GOOGLE_DRIVE_FOLDER_ID`.
5. Rode `python scripts/export_to_google.py --nome "..."` — na primeira execução, abre o navegador para você autorizar a própria conta Google (fluxo OAuth 2.0 padrão); o token fica salvo em `credentials/token.json` (gitignored) para as próximas execuções.

**Esta etapa depende de credenciais que só o dono da conta Google pode fornecer** — todo o código, schema e fallback local foram implementados e testados (`tests/unit/test_google_integration.py`); o que não pôde ser testado neste ambiente é a chamada real às APIs do Google (exige uma conta/projeto Google Cloud).

### Activepieces / Make.com / Zapier

Ver [`integrations/README.md`](integrations/README.md) para o passo a passo completo de como montar o mesmo fluxo (Webhook → API → Google Drive → Google Sheets) em uma plataforma no-code, com a justificativa de por que a Opção A (script local, testável) é a entrega principal.

## Decisões técnicas

- **Um `Browser` compartilhado + um `BrowserContext` por consulta** (em vez de um `Browser` por consulta): contexts são leves e totalmente isolados (cookies, storage, cache), o suficiente para concorrência segura sem o custo de subir N processos de browser.
- **`QueryResult` único para CLI, API e testes**: mesmo contrato de dados em todo lugar — o código HTTP muda (`200`/`422`/`502`), o corpo não. Evita dois formatos de erro diferentes.
- **`run_query` nunca propaga exceção**: toda falha (validação, navegação, WAF, timeout) é convertida em `QueryResult` com `status`/`error` — quem chama nunca precisa de try/except.
- **Mensagens de erro exigidas pelo desafio são literais, não geradas por heurística**: "Não foi possível retornar os dados..." é fixo para CPF/NIS não encontrado; "Foram encontrados 0 resultados para o termo X" é montado a partir do termo realmente ecoado pelo Portal (`#infoTermo`), não do input bruto — evidência de fidelidade aos dados reais.
- **Seletores semânticos, não posicionais**: `get_by_role`, ids estáveis do próprio Portal (`#termo`, `#countResultados`, `#beneficiarioProgramaSocial`) e classes semânticas (`a.link-busca-nome`) — todos mapeados inspecionando o DOM real (ver `scripts/explore_portal.py`).
- **`raw_sections` além dos campos fixos**: o panorama do Portal tem seções que variam por pessoa (nem todo mundo tem "Sanções vigentes", por exemplo); em vez de modelar um schema rígido que inventaria campos vazios, cada seção do acordeão é capturada fielmente como texto, e só então os programas sociais conhecidos são detectados dentro desse texto.
- **Beneficiários sociais são buscados em TODAS as seções do painel, não em uma seção "Benefícios" dedicada** — descoberto via teste real (ver "Desafios enfrentados"): o Portal lista "Auxílio Emergencial" dentro da seção geral "Recebimentos de recursos", não em uma seção própria.
- **Validação de entrada 100% antes de abrir o navegador**: CPF/NIS validados pelo dígito verificador oficial (módulo 11); entrada inválida nunca gasta o custo de um browser/context.
- **Nunca aceitar "sucesso" sem confirmar que o resultado corresponde à busca** (`app/utils/matching.py`): o Portal pode devolver `total_results > 0` sem o filtro ter sido de fato aplicado. Depois de abrir o primeiro resultado, o robô compara o nome (Nome) ou os dígitos revelados no identificador mascarado (CPF/NIS) contra o que foi pesquisado; se não bater, trata como falha transitória e refaz a busca — nunca devolve a pessoa errada disfarçada de sucesso.
- **`pyproject.toml` único** como fonte de dependências/config (sem `requirements.txt` duplicado).

## Desafios enfrentados

1. **AWS WAF Bot Control**: o Portal está atrás de um WAF que, após um volume alto de requisições automatizadas em pouco tempo, substitui a página real por um desafio "Vamos confirmar que você é humano" (CAPTCHA). O robô **detecta esse estado** (`app/scraper/waf.py`, testado contra o HTML real capturado do desafio) e reporta um erro claro (`PortalUnavailableError`) em vez de travar ou tentar contornar o CAPTCHA — conforme instruído. Na prática, isso pausou o desenvolvimento por período de espera algumas vezes; a mitigação foi espaçar as chamadas e reaproveitar um fluxo de navegação realista (passar pela busca de verdade em vez de pular direto para URLs profundas).
2. **Checkbox de filtro social "invisível" por design**: o componente de checkbox do gov.br Design System esconde o `<input>` nativo via CSS e desenha o quadrado a partir do `<label>` associado — `locator.check()` no input falha (não por bug de timing, mas por design). Corrigido clicando no `<label>` associado, com fallback `force=True`.
3. **Banner de cookies assíncrono**: o modal de consentimento de cookies pode renderizar alguns instantes *depois* do carregamento inicial da página, reaparecendo sobre elementos que só ficam visíveis depois de interações (como expandir "Refine a Busca") — mesmo já tendo sido "fechado" antes. Corrigido esperando ativamente pelo botão de rejeitar cookies em mais de um ponto do fluxo, em vez de checar sua presença uma única vez.
4. **Corrida entre contador de resultados e lista renderizada**: em alguns casos o Portal atualiza `#countResultados` (>0) um instante antes de terminar de renderizar os links dos resultados, causando uma leitura inconsistente. Corrigido com uma segunda espera + nova tentativa antes de declarar falha, e a coleta de links passou a usar um snapshot atômico (`locator.all()`) em vez de indexação (`nth(i)`) suscetível à mesma corrida.
5. **[Crítico] Resultado sem relação com o termo buscado, aceito como "sucesso"**: relatado pelo usuário depois de um teste manual de concorrência (3 consultas simultâneas por "Silva", "Souza" e um CPF, todas devolvendo a MESMA pessoa, sem relação com nenhum dos termos). Investigando, confirmei que o Portal pode devolver `total_results > 0` e uma listagem aparentemente válida sem o filtro de busca realmente ter sido aplicado (sob carga/volume alto de requisições) — sem CAPTCHA, sem timeout, sem qualquer sinal de erro. O robô **não validava** que o registro aberto correspondia ao termo pesquisado, então aceitava isso como sucesso. Corrigido com `app/utils/matching.py`: depois de abrir o primeiro resultado, o nome (busca por Nome) ou os dígitos revelados do identificador mascarado (busca por CPF/NIS) são comparados contra o que foi realmente pesquisado; se não bater, a consulta é tratada como falha transitória e refeita do zero (retry), nunca aceita como sucesso com a pessoa errada. Os testes anteriores (57/57 passando) não pegavam isso porque nenhum verificava a correspondência busca→resultado — corrigido com testes de regressão dedicados (`tests/unit/test_matching.py`, `tests/unit/test_query_service.py::test_mismatched_*`), que eu verifiquei que FALHAM se a validação for removida (não são falsos positivos).
6. **Respostas truncadas do Portal sob volume alto de requisições**: também encontrado investigando o item acima — em determinados momentos o Portal fecha a conexão no meio do `<head>` da página (sem `<body>` nenhum), e o Chromium interpreta isso como "carregado" (`domcontentloaded` dispara normalmente), causando um timeout confuso mais tarde ao tentar preencher o campo de busca. Corrigido detectando isso explicitamente logo após a navegação (espera dedicada pelo campo `#termo` e pelo painel da pessoa), convertendo em erro claro e retentável em vez de deixar uma exceção crua escapar do mecanismo de retry.
7. **Retry não era idempotente para a busca filtrada**: `search()` roda dentro de um `with_retry`, que pode reexecutar a função inteira sobre a MESMA página caso a 1ª tentativa falhe por outro motivo depois de já ter aberto a seção "Refine a Busca" e marcado o checkbox. Como o botão de abrir a seção e o clique no checkbox são ambos *toggles*, uma 2ª tentativa incondicional desfazia o que a 1ª já tinha feito, quebrando a consulta de forma intermitente. Corrigido tornando as duas interações idempotentes: cada uma agora checa o estado atual (`is_visible()`/`is_checked()`) antes de decidir se precisa clicar. Coberto por teste unitário dedicado (`tests/unit/test_portal_scraper_idempotency.py`).
8. **[Crítico, 2ª rodada] Retry reaproveitava o mesmo `BrowserContext`, e "not_found" podia mascarar uma resposta ambígua**: revisando o item 5, percebi dois problemas adicionais. Primeiro: o retry só refazia a navegação/busca na MESMA página/contexto - se o estado "preso" fosse causado por cookie/cache do lado do cliente, reusar o contexto nunca daria uma chance real de melhorar. Corrigido: `BrowserManager` ganhou `open_fresh_page()`/`close_page()`, e cada tentativa de retry agora abre um `BrowserContext` **totalmente novo** (cookies/cache/local storage zerados), descartando o anterior. Segundo, e mais importante: `total_results` sozinho não é confiável para decidir "0 resultados" (buscas legítimas por sobrenomes comuns TAMBÉM mostram exatamente `"10.000"`, o mesmo valor da listagem genérica) - corrigido para só aceitar `not_found` quando o texto bruto de `#countResultados` é literalmente `"0"` (confirmação inequívoca do Portal); qualquer outro estado sem resultado utilizável vira erro retentável, nunca um `not_found` inventado.
9. **A inconsistência do item 8 é real e às vezes persiste mesmo com contexto novo**: um diagnóstico isolado provou que o MESMO termo, com contexto 100% limpo, pode receber em execuções diferentes ora `"0"` (correto), ora a listagem genérica - confirmando que não é estado do cliente, é inconsistência do backend do Portal (provável cluster com nós/cache divergentes) que se intensifica sob volume alto de testes consecutivos. Não há como "consertar" isso via código de forma determinística; a mitigação é estatística: `with_retry` passou a usar backoff exponencial (`RETRY_MAX_ATTEMPTS=7`, teto de 15s) em vez de intervalo fixo, dando mais chances de a próxima tentativa cair num nó/cache saudável do Portal.

Todos os itens acima foram encontrados executando o robô de verdade contra o Portal (não em teoria) e corrigidos com testes automatizados cobrindo o comportamento corrigido sempre que possível (unit) e revalidados ao vivo (E2E) — incluindo três rodadas de auditoria/revisão independente feitas depois da primeira versão funcional, que rodaram tudo de novo do zero e ainda encontraram e corrigiram ajustes adicionais (itens 5 a 9 desta lista vieram delas). Os testes E2E dos dois cenários de "não encontrado" (`tests/e2e/test_live_portal.py`) exigem **exatamente** `not_found` com a mensagem exata do desafio - não toleram `SUCCESS` nem `error` como alternativa aceitável.

## Limitações conhecidas

- **Docker**: Dockerfile/compose escritos e revisados, mas a build não pôde ser executada neste ambiente (Docker Desktop não instalado na máquina usada para o desenvolvimento).
- **Google Drive/Sheets real**: código, schema e fallback local testados; a chamada real às APIs do Google depende de credenciais OAuth de uma conta que só o candidato possui — não configurada neste ambiente (ver seção acima).
- **`parcelas` de benefício não são parseadas em linhas estruturadas**: a página de detalhe de cada benefício (ex.: Auxílio Emergencial) mostra uma tabela de parcelas (mês, UF, município, valor...); o texto completo dessa tabela é capturado fielmente em `detalhes.resumo_texto`, mas não foi quebrado em uma lista de objetos (`parcelas: []` fica vazio). Ampliação natural caso o formato exato da tabela seja confirmado como estável entre diferentes beneficiários.
- **Testes E2E dependem de dados reais do Portal**: nomes/CPFs usados nos exemplos (Silva, Souza, o CPF de teste) foram os que retornaram resultados reais durante o desenvolvimento; como a base de dados do Portal muda ao longo do tempo, um resultado específico (ex. quais benefícios uma pessoa tem) pode variar em execuções futuras — os testes validam o *comportamento* (status, formato, mensagens exatas), não um resultado fixo.
- **O Portal ocasionalmente devolve uma resposta genérica/inconsistente para consultas sem correspondência real**: confirmado com um diagnóstico isolado (mesmo termo, `BrowserContext` totalmente novo a cada tentativa) que o mesmo termo pode receber, em execuções diferentes, ora a confirmação correta de "0 resultados" (`#countResultados` literalmente `"0"`), ora uma listagem genérica (`total_results` alto, sem relação com o termo, às vezes até sem nenhum link renderizado). Não é um problema de cookie/sessão do lado do robô (contexto novo não elimina) nem algo que o código deveria "resolver" silenciosamente — é uma inconsistência real do backend do Portal (provável cluster com nós/cache divergentes). O robô **nunca** aceita esse estado como `not_found` ou `success`: só aceita `not_found` quando o Portal confirma o texto exato `"0"`, e só aceita `success` quando o registro aberto realmente corresponde ao termo buscado. Qualquer outro estado é tratado como falha transitória e tentado de novo, com contexto novo e backoff exponencial (`RETRY_MAX_ATTEMPTS=7`, teto de 15s por espera). Em uso normal, isso converge rapidamente (1ª tentativa, poucos segundos); sob volume muito alto de testes consecutivos, pode levar mais tentativas — mas o formato da resposta final é sempre correto: os cinco cenários do desafio, incluindo os dois de "não encontrado", foram confirmados com a mensagem exata em execuções reais, isoladas e em conjunto com a suíte E2E completa.
