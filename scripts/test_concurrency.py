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
from app.models.domain import QueryResult, SearchType  # noqa: E402
from app.schemas.query import QueryRequest  # noqa: E402
from app.services.query_service import run_query  # noqa: E402
from app.utils.logging import configure_logging  # noqa: E402
from app.utils.matching import result_matches_query  # noqa: E402
from app.utils.validators import only_digits  # noqa: E402

DEFAULT_QUERIES: list[QueryRequest] = [
    QueryRequest(nome="Silva"),
    QueryRequest(nome="Souza"),
    QueryRequest(cpf="111.444.777-35"),
    QueryRequest(nome="Oliveira", beneficiario_programa_social=True),
]


@dataclass
class RunRecord:
    label: str
    search_type: SearchType
    search_value: str
    started_at: datetime
    finished_at: datetime
    duration_s: float
    status: str
    execution_id: str
    person_name: str | None
    coherent: bool | None  # None quando nao aplicavel (not_found/error)


async def _run_one(label: str, request: QueryRequest, *, settings, browser_manager) -> RunRecord:
    started_at = datetime.now()
    t0 = time.monotonic()
    search_type, search_value = (
        (SearchType.CPF, request.cpf)
        if request.cpf
        else (SearchType.NIS, request.nis)
        if request.nis
        else (SearchType.NOME, request.nome)
    )
    print(f"[{started_at:%H:%M:%S.%f}] INICIOU  -> {label} ({search_type.value}={search_value!r})")
    result: QueryResult = await run_query(
        request, settings=settings, browser_manager=browser_manager
    )
    finished_at = datetime.now()
    duration = time.monotonic() - t0

    coherent: bool | None = None
    if result.status == "success" and result.person is not None:
        compare_value = (
            only_digits(search_value) if search_type != SearchType.NOME else search_value
        )
        coherent = result_matches_query(search_type, compare_value, result.person)

    print(
        f"[{finished_at:%H:%M:%S.%f}] TERMINOU -> {label} "
        f"(status={result.status}, duracao={duration:.2f}s, "
        f"pessoa={result.person.nome if result.person else None!r}, "
        f"coerente={coherent})"
    )
    return RunRecord(
        label=label,
        search_type=search_type,
        search_value=search_value,
        started_at=started_at,
        finished_at=finished_at,
        duration_s=duration,
        status=result.status,
        execution_id=result.query.execution_id,
        person_name=result.person.nome if result.person else None,
        coherent=coherent,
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
            f"busca={rec.search_type.value}={rec.search_value!r} "
            f"pessoa={rec.person_name!r} coerente={rec.coherent}"
        )
        print(
            f"                  inicio={rec.started_at:%H:%M:%S.%f} "
            f"fim={rec.finished_at:%H:%M:%S.%f} execution_id={rec.execution_id}"
        )

    sequential_estimate = sum(r.duration_s for r in records)
    print("-" * 78)
    print(f"Duracao total (paralelo):        {overall_duration:6.2f}s")
    print(f"Soma das duracoes (se serial):   {sequential_estimate:6.2f}s")
    if overall_duration > 0:
        print(f"Ganho aproximado de paralelismo:  {sequential_estimate / overall_duration:5.2f}x")
    print("=" * 78)

    incoherent = [r for r in records if r.coherent is False]
    if incoherent:
        print()
        print("!" * 78)
        print(
            f"ALERTA: {len(incoherent)} resultado(s) 'success' NAO correspondem ao termo "
            "buscado (veja 'coerente=False' acima). Isso indicaria uma regressao do bug "
            "de resultado generico sob carga - a consulta NAO deveria ter marcado "
            "sucesso nesse caso."
        )
        print("!" * 78)
        raise SystemExit(1)

    print("Todas as consultas com status=success tiveram pessoa coerente com a busca.")


if __name__ == "__main__":
    asyncio.run(_main())
