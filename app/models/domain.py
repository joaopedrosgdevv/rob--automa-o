"""Modelos de dominio que representam o resultado de uma consulta ao Portal da Transparencia.

Os campos "fixos" (nome, cpf_ou_nis, situacao...) refletem os rotulos que o
proprio Portal exibe no painel "Panorama". Como o layout de uma pagina publica
pode ganhar/perder campos ao longo do tempo, tambem preservamos `raw_sections`:
um dump fiel (rotulo -> valor) de tudo que foi lido em cada secao da tela, para
nunca perder informacao nem inventar campos que o Portal nao forneceu.
"""

from __future__ import annotations

from datetime import datetime
from enum import StrEnum

from pydantic import BaseModel, ConfigDict, Field


class SearchType(StrEnum):
    CPF = "cpf"
    NIS = "nis"
    NOME = "nome"


class QueryStatus(StrEnum):
    SUCCESS = "success"
    NOT_FOUND = "not_found"
    INVALID_INPUT = "invalid_input"
    ERROR = "error"


class BenefitDetail(BaseModel):
    """Detalhes de um beneficio/programa social associado a pessoa consultada."""

    model_config = ConfigDict(use_enum_values=True)

    programa: str
    resumo: dict[str, str] = Field(
        default_factory=dict, description="Pares rotulo/valor exibidos no cartao do beneficio."
    )
    detalhes: dict[str, str] = Field(
        default_factory=dict,
        description="Pares rotulo/valor da tela de detalhamento do beneficio, se acessivel.",
    )
    parcelas: list[dict[str, str]] = Field(
        default_factory=list,
        description="Historico de parcelas/pagamentos, quando exibido pelo Portal.",
    )
    detalhes_acessiveis: bool = True
    observacao: str | None = None


class PersonOverview(BaseModel):
    """Dados extraidos da tela 'Pessoa Fisica - Panorama'."""

    nome: str | None = None
    cpf_ou_nis_mascarado: str | None = None
    identificadores: dict[str, str] = Field(default_factory=dict)
    raw_sections: dict[str, dict[str, str]] = Field(
        default_factory=dict,
        description="Dump fiel rotulo->valor de cada secao/cartao lido na pagina de panorama.",
    )
    programas_sociais_detectados: list[str] = Field(default_factory=list)


class Evidence(BaseModel):
    """Evidencia (screenshot) da consulta realizada."""

    file_path: str
    file_name: str
    captured_at: datetime
    width: int | None = None
    height: int | None = None
    size_bytes: int
    base64: str = Field(description="Conteudo da imagem PNG codificado em Base64.")
    mime_type: str = "image/png"


class QueryInfo(BaseModel):
    """Metadados sobre a consulta executada."""

    execution_id: str
    search_type: SearchType
    search_value: str
    social_program_filter: bool
    started_at: datetime
    finished_at: datetime | None = None
    duration_ms: int | None = None
    portal_url: str | None = None


class ErrorInfo(BaseModel):
    code: str
    message: str
    detail: str | None = None


class QueryResult(BaseModel):
    """Estrutura final retornada pelo robo (usada tanto pelo CLI/script quanto pela API)."""

    model_config = ConfigDict(use_enum_values=True)

    status: QueryStatus
    query: QueryInfo
    person: PersonOverview | None = None
    benefits: list[BenefitDetail] = Field(default_factory=list)
    evidence: Evidence | None = None
    error: ErrorInfo | None = None
