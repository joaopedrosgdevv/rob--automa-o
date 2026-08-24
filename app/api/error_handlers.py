"""Handlers de excecao da API: converte excecoes de dominio em respostas HTTP consistentes."""

from __future__ import annotations

import logging

from fastapi import FastAPI, Request, status
from fastapi.responses import JSONResponse

from app.exceptions import InvalidInputError, PortalUnavailableError, RoboError

logger = logging.getLogger(__name__)

_STATUS_MAP: dict[type[RoboError], int] = {
    InvalidInputError: status.HTTP_422_UNPROCESSABLE_CONTENT,
    PortalUnavailableError: status.HTTP_503_SERVICE_UNAVAILABLE,
}


def register_error_handlers(app: FastAPI) -> None:
    @app.exception_handler(RoboError)
    async def _robo_error_handler(request: Request, exc: RoboError) -> JSONResponse:
        status_code = status.HTTP_500_INTERNAL_SERVER_ERROR
        for exc_type, mapped_status in _STATUS_MAP.items():
            if isinstance(exc, exc_type):
                status_code = mapped_status
                break
        logger.error("RoboError tratado na API: %s", exc, exc_info=status_code >= 500)
        return JSONResponse(
            status_code=status_code,
            content={
                "status": "error",
                "error": {"code": type(exc).__name__, "message": exc.user_message},
            },
        )

    @app.exception_handler(Exception)
    async def _unhandled_exception_handler(request: Request, exc: Exception) -> JSONResponse:
        logger.error("Erro nao tratado na API: %s", exc, exc_info=True)
        return JSONResponse(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            content={
                "status": "error",
                "error": {"code": "InternalServerError", "message": "Erro interno inesperado."},
            },
        )
