"""Excecoes de dominio da aplicacao.

Cada excecao carrega um `user_message` estavel (usado na resposta JSON final)
separado da mensagem tecnica de log, para que possamos reproduzir literalmente
as mensagens exigidas pelo desafio sem acoplar isso ao texto de debug.
"""

from __future__ import annotations


class RoboError(Exception):
    """Base para todas as excecoes de dominio do robo."""

    def __init__(self, message: str, *, user_message: str | None = None) -> None:
        super().__init__(message)
        self.user_message = user_message or message


class InvalidInputError(RoboError):
    """Entrada invalida detectada antes de abrir o navegador (falha de validacao)."""


class PortalUnavailableError(RoboError):
    """O Portal da Transparencia esta indisponivel, com timeout ou fora do ar."""


class NavigationError(RoboError):
    """Falha inesperada durante a navegacao (elemento nao encontrado, redirecionamento etc)."""


class ScreenshotError(RoboError):
    """Falha ao capturar, salvar ou converter a evidencia de tela."""


class BrowserLifecycleError(RoboError):
    """Falha ao iniciar/encerrar o navegador ou o contexto do Playwright."""
