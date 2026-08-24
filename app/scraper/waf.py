"""Deteccao do desafio de bot (AWS WAF) apresentado pelo Portal da Transparencia.

O Portal e protegido por AWS WAF Bot Control. Apos um volume elevado de
requisicoes automatizadas em pouco tempo, ele passa a exibir uma pagina de
verificacao "Vamos confirmar que voce e humano" (captcha) em vez do conteudo
real. Por instrucao explicita do desafio, o robo NUNCA tenta resolver esse
desafio - apenas o detecta e reporta de forma clara via `PortalUnavailableError`.
"""

from __future__ import annotations

_WAF_MARKERS = (
    "Vamos confirmar que você é humano",
    "captcha-container",
    "captcha.awswaf.com",
)


def is_waf_challenge_html(html: str) -> bool:
    """True se o HTML corresponder a pagina de desafio anti-bot do AWS WAF."""
    return any(marker in html for marker in _WAF_MARKERS)
