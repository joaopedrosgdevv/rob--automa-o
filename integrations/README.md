# Parte 2 — Hiperautomação (Google Drive + Google Sheets)

Este diretório documenta o fluxo de hiperautomação pedido no desafio: acionar
a API do robô, salvar o JSON resultante no Google Drive e registrar os
metadados da consulta no Google Sheets.

Duas formas de executar esse fluxo estão disponíveis neste projeto:

## Opção A — Script local (`scripts/export_to_google.py`)

Já implementado e testável localmente sem depender de nenhuma plataforma
externa. Ele chama `run_query` diretamente (equivalente a chamar a API) e, se
as credenciais do Google estiverem configuradas, envia o JSON ao Drive e
registra a linha no Sheets. Caso contrário, grava o JSON localmente em
`data/` usando a mesma convenção de nome exigida (`IDENTIFICADOR_UNICO_DATA_HORA.json`)
e avisa exatamente o que falta configurar. Veja o README principal, seção
"Configuração Google Drive/Sheets".

## Opção B — Activepieces / Make.com / Zapier

Plataforma escolhida para este projeto: **Activepieces** (free tier, self-host
ou cloud), por ser open-source, ter action nativa de Google Drive/Sheets com
OAuth e permitir versionar o flow como JSON.

Passo a passo para reconstruir o flow (nenhuma automação foi criada dentro de
uma conta de terceiros neste ambiente de desenvolvimento — isso depende de
credenciais/contas que só o dono do projeto possui):

1. **Trigger** — "Webhook" (ou "Schedule", se preferir consultas periódicas).
   Corpo esperado, igual ao `QueryRequest` da API:
   ```json
   { "nome": "Fulano de Tal", "beneficiario_programa_social": false }
   ```

2. **HTTP Request** — `POST {PUBLIC_API_BASE_URL}/consultas`
   - Header `Content-Type: application/json`
   - Header `x-api-key: {{API_KEY}}` (se `API_KEY` estiver configurado na API)
   - Body: o payload recebido do trigger, repassado sem alteração.
   - A resposta é o `QueryResult` completo (ver `app/schemas/query.py`).

3. **Code / Data Mapper** — monta o nome do arquivo:
   `{{response.query.execution_id}}_{{now | date: 'YYYYMMDD_HHmmss'}}.json`

4. **Google Drive — Create File** (conexão OAuth 2.0 da própria conta Google
   do usuário, configurada no Activepieces)
   - Nome: o nome montado no passo anterior.
   - Conteúdo: o JSON completo da resposta (`response` serializado).
   - Pasta de destino: opcional (`GOOGLE_DRIVE_FOLDER_ID`).

5. **Google Sheets — Insert Row** (mesma conexão OAuth)
   - Planilha: `GOOGLE_SHEETS_SPREADSHEET_ID` / aba `Consultas`.
   - Colunas, na ordem: `identificador_unico`, `nome`, `cpf`, `data_hora`, `link_drive`.
   - Valores:
     - `identificador_unico` = `{{response.query.execution_id}}`
     - `nome` = `{{response.person.nome}}`
     - `cpf` = `{{response.query.search_value}}` (quando `search_type == "cpf"`)
     - `data_hora` = `{{response.query.finished_at}}`
     - `link_drive` = `{{drive_step.webViewLink}}`

### Segurança

- A conexão com Google no Activepieces usa **OAuth 2.0** nativo da
  plataforma (o usuário autoriza a própria conta Google; nenhum
  client secret/token é digitado manualmente no flow).
- A API key da nossa API (`API_KEY`) e a URL pública (`PUBLIC_API_BASE_URL`)
  ficam nas variáveis de ambiente do Activepieces, nunca hard-coded no flow.

### Por que não um blueprint JSON pronto para importar

O schema de exportação de flows do Activepieces é específico da versão da
plataforma e da conta (inclui IDs internos de conexão que não existem fora do
workspace de quem criou o flow). Publicar um JSON "pronto" sem testá-lo contra
uma instância real correria o risco de ser um blueprint que não importa ou
que finge funcionar sem nunca ter sido executado - o que o próprio desafio
pede para evitar. Por isso a entrega aqui é o passo a passo acima (suficiente
para reconstruir o flow em minutos) e a Opção A, que É testável e testada
localmente.
