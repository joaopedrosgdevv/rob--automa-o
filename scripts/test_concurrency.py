"""Demonstra execucoes CONCORRENTES do robo contra o Portal da Transparencia.

Dispara N consultas ao mesmo tempo (asyncio.gather), cada uma em seu proprio
BrowserContext isolado dentro do mesmo Browser compartilhado, e imprime no
terminal o horario de inicio/fim e a duracao de cada uma - suficiente para
demonstrar visualmente que elas se sobrepoem no tempo (paralelismo real, nao
sequencial).

Uso:
    python scripts/test_concurrency.py
    python scripts/test_concurrency.py --queries 4
"""

from __future__ import annotations

import argparse
import asyncio
import sys
import time
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.browser.manager import BrowserManager  # noqa: E402
from app.config.settings import get_settings  # noqa: E402
from app.models.domain import QueryResult  # noqa: E402
from app.schemas.query import QueryRequest  # noqa: E402
from app.services.query_service import run_query  # noqa: E402
from app.utils.logging import configure_logging  # noqa: E402

DEFAULT_QUERIES: list[QueryRequest] = [
    QueryRequest(nome="Silva"),
    QueryRequest(nome="Souza"),
    QueryRequest(cpf="111.444.777-35"),
    QueryRequest(nome="Oliveira", beneficiario_programa_social=True),
]


@dataclass
class RunRecord:
    label: str
    started_at: datetime
    finished_at: datetime
    duration_s: float
    status: str
    execution_id: str


async def _run_one(label: str, request: QueryRequest, *, settings, browser_manager) -> RunRecord:
    started_at = datetime.now()
    t0 = time.monotonic()
    print(f"[{started_at:%H:%M:%S.%f}] INICIOU  -> {label}")
    result: QueryResult = await run_query(
        request, settings=settings, browser_manager=browser_manager
    )
    finished_at = datetime.now()
    duration = time.monotonic() - t0
    print(
        f"[{finished_at:%H:%M:%S.%f}] TERMINOU -> {label} "
        f"(status={result.status}, duracao={duration:.2f}s)"
    )
    return RunRecord(
        label=label,
        started_at=started_at,
        finished_at=finished_at,
        duration_s=duration,
        status=result.status,
        execution_id=result.query.execution_id,
    )


async def _main() -> None:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument(
        "--queries",
        type=int,
        default=len(DEFAULT_QUERIES),
        help="Numero de consultas simultaneas",
    )
    args = parser.parse_args()

    settings = get_settings()
    configure_logging(settings.log_level, settings.resolved_log_dir())

    requests = (DEFAULT_QUERIES * ((args.queries // len(DEFAULT_QUERIES)) + 1))[: args.queries]

    manager = BrowserManager(settings)
    await manager.start()

    print("=" * 78)
    print(
        f"Disparando {len(requests)} consultas SIMULTANEAS "
        f"(max_concurrent_queries={settings.max_concurrent_queries})"
    )
    print("=" * 78)

    overall_start = time.monotonic()
    try:
        records = await asyncio.gather(
            *(
                _run_one(f"consulta-{i + 1}", req, settings=settings, browser_manager=manager)
                for i, req in enumerate(requests)
            )
        )
    finally:
        await manager.stop()
    overall_duration = time.monotonic() - overall_start

    print("=" * 78)
    print("RESUMO")
    print("=" * 78)
    for rec in records:
        print(
            f"  {rec.label:15s} status={rec.status:12s} duracao={rec.duration_s:6.2f}s "
            f"inicio={rec.started_at:%H:%M:%S.%f} fim={rec.finished_at:%H:%M:%S.%f} "
            f"execution_id={rec.execution_id}"
        )

    sequential_estimate = sum(r.duration_s for r in records)
    print("-" * 78)
    print(f"Duracao total (paralelo):        {overall_duration:6.2f}s")
    print(f"Soma das duracoes (se serial):   {sequential_estimate:6.2f}s")
    if overall_duration > 0:
        print(f"Ganho aproximado de paralelismo:  {sequential_estimate / overall_duration:5.2f}x")
    print("=" * 78)


if __name__ == "__main__":
    asyncio.run(_main())
