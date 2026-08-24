"""Executa uma consulta e (Parte 2 - Bonus) envia o resultado para o Google Drive
e registra os metadados no Google Sheets, conforme pedido pelo desafio.

Se as credenciais OAuth do Google (`GOOGLE_OAUTH_CLIENT_SECRET_FILE`) nao
estiverem configuradas, o script cai automaticamente para um export local em
disco (mesma convencao de nome `{IDENTIFICADOR_UNICO}_{DATA_HORA}.json`), sem
inventar links de Drive - deixando claro no console qual etapa depende de
credenciais que so o dono do projeto pode fornecer.

Uso:
    python scripts/export_to_google.py --nome "Fulano de Tal"
    python scripts/export_to_google.py --cpf "111.444.777-35"
"""

from __future__ import annotations

import argparse
import asyncio
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.browser.manager import BrowserManager  # noqa: E402
from app.config.settings import get_settings  # noqa: E402
from app.schemas.query import QueryRequest  # noqa: E402
from app.services import google_integration as gi  # noqa: E402
from app.services.query_service import run_query  # noqa: E402
from app.utils.logging import configure_logging  # noqa: E402


def _parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--nome")
    group.add_argument("--cpf")
    group.add_argument("--nis")
    parser.add_argument("--beneficiario-programa-social", action="store_true")
    return parser.parse_args()


async def _main() -> int:
    args = _parse_args()
    settings = get_settings()
    configure_logging(settings.log_level, settings.resolved_log_dir())

    request = QueryRequest(
        nome=args.nome,
        cpf=args.cpf,
        nis=args.nis,
        beneficiario_programa_social=args.beneficiario_programa_social,
    )

    manager = BrowserManager(settings)
    await manager.start()
    try:
        result = await run_query(request, settings=settings, browser_manager=manager)
    finally:
        await manager.stop()

    identifier = result.query.execution_id
    print(f"Consulta finalizada com status={result.status} (execution_id={identifier})")

    if not gi.is_configured(settings):
        data_dir = settings.resolved_evidence_dir().parent / "data"
        local_path = gi.export_result_to_json_file(
            result, directory=data_dir, identifier=identifier
        )
        print(
            "\n[AVISO] Credenciais OAuth do Google nao configuradas "
            f"({settings.google_oauth_client_secret_file} nao encontrado).\n"
            f"O JSON foi salvo localmente em: {local_path}\n"
            "Para habilitar o envio real ao Google Drive/Sheets, siga o README "
            "(secao 'Configuracao Google Drive/Sheets') e rode este script novamente."
        )
        return 0

    upload = gi.upload_json_to_drive(result, settings=settings, identifier=identifier)
    print(f"JSON enviado ao Google Drive: {upload.file_name} (id={upload.file_id})")
    print(f"Link: {upload.web_view_link}")

    gi.append_row_to_sheet(
        result, settings=settings, identifier=identifier, drive_link=upload.web_view_link
    )
    print("Linha registrada no Google Sheets com sucesso.")
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(_main()))
