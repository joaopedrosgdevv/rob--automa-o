"""CLI para executar uma unica consulta ao Portal da Transparencia sem subir a API.

Exemplos:
    python scripts/run_query.py --cpf "111.444.777-35"
    python scripts/run_query.py --nis "12345678900"
    python scripts/run_query.py --nome "Fulano de Tal da Silva"
    python scripts/run_query.py --nome "Silva" --beneficiario-programa-social
    python scripts/run_query.py --nome "Fulano" --no-headless   # depuracao visual
"""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.browser.manager import BrowserManager  # noqa: E402
from app.config.settings import get_settings  # noqa: E402
from app.schemas.query import QueryRequest  # noqa: E402
from app.services.query_service import run_query  # noqa: E402
from app.utils.logging import configure_logging  # noqa: E402


def _parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--nome", help="Nome (completo ou parcial) da pessoa")
    group.add_argument("--cpf", help="CPF da pessoa")
    group.add_argument("--nis", help="NIS/PIS/PASEP da pessoa")
    parser.add_argument(
        "--beneficiario-programa-social",
        action="store_true",
        help="Aplica o filtro 'Beneficiário de Programa Social'",
    )
    parser.add_argument(
        "--no-headless",
        action="store_true",
        help="Abre o navegador com interface grafica (depuracao)",
    )
    return parser.parse_args()


async def _main() -> int:
    args = _parse_args()
    settings = get_settings()
    configure_logging(settings.log_level, settings.resolved_log_dir())

    if args.no_headless:
        settings.browser_headless = False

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

    print(json.dumps(result.model_dump(mode="json"), ensure_ascii=False, indent=2))
    return 0 if result.status in ("success", "not_found") else 1


if __name__ == "__main__":
    raise SystemExit(asyncio.run(_main()))
