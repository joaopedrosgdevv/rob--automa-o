"""Configuracao de logging estruturado da aplicacao.

Cada execucao de consulta gera um `execution_id` que e propagado em todas as
mensagens de log daquela execucao (via LoggerAdapter), permitindo rastrear o
fluxo completo de uma consulta especifica mesmo com varias rodando em paralelo.
Nunca logamos CPF/NIS completos: apenas valores mascarados.
"""

from __future__ import annotations

import logging
import sys
from collections.abc import MutableMapping
from pathlib import Path
from typing import Any


def mask_sensitive(value: str, *, keep_start: int = 3, keep_end: int = 2) -> str:
    """Mascara um valor sensivel (CPF/NIS), mantendo poucos digitos nas pontas p/ diagnostico."""
    if not value:
        return value
    if len(value) <= keep_start + keep_end:
        return "*" * len(value)
    return f"{value[:keep_start]}{'*' * (len(value) - keep_start - keep_end)}{value[-keep_end:]}"


def configure_logging(level: str = "INFO", log_dir: Path | None = None) -> None:
    """Configura o logging raiz da aplicacao (idempotente)."""
    root = logging.getLogger()
    if getattr(root, "_robo_configured", False):
        return

    fmt = "%(asctime)s | %(levelname)-8s | %(name)s | %(message)s"
    formatter = logging.Formatter(fmt)

    handlers: list[logging.Handler] = []

    stream_handler = logging.StreamHandler(sys.stdout)
    stream_handler.setFormatter(formatter)
    handlers.append(stream_handler)

    if log_dir is not None:
        log_dir.mkdir(parents=True, exist_ok=True)
        file_handler = logging.FileHandler(log_dir / "robo.log", encoding="utf-8")
        file_handler.setFormatter(formatter)
        handlers.append(file_handler)

    root.setLevel(getattr(logging, level.upper(), logging.INFO))
    for h in handlers:
        root.addHandler(h)

    root._robo_configured = True  # type: ignore[attr-defined]


class _ExecutionLoggerAdapter(logging.LoggerAdapter):
    """Prefixa cada mensagem com o execution_id, sem depender de campos extras no Formatter."""

    def process(
        self, msg: object, kwargs: MutableMapping[str, Any]
    ) -> tuple[object, MutableMapping[str, Any]]:
        extra = self.extra or {}
        return f"[{extra.get('execution_id', '?')}] {msg}", kwargs


def get_execution_logger(name: str, execution_id: str) -> logging.LoggerAdapter:
    """Retorna um logger que prefixa toda mensagem com o `execution_id` da consulta."""
    logger = logging.getLogger(name)
    return _ExecutionLoggerAdapter(logger, {"execution_id": execution_id})
