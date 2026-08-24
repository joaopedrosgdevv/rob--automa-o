"""Schemas Pydantic de request/response da API (camada HTTP)."""

from __future__ import annotations

from pydantic import BaseModel, Field, field_validator, model_validator

from app.models.domain import QueryResult


class QueryRequest(BaseModel):
    """Payload de entrada para iniciar uma consulta.

    Exatamente um entre `nome`, `cpf` ou `nis` deve ser informado.
    """

    nome: str | None = Field(default=None, description="Nome (completo ou parcial) da pessoa.")
    cpf: str | None = Field(default=None, description="CPF da pessoa, com ou sem mascara.")
    nis: str | None = Field(default=None, description="NIS/PIS/PASEP da pessoa.")
    beneficiario_programa_social: bool = Field(
        default=False,
        description="Aplica o filtro 'Beneficiário de Programa Social' na busca.",
    )

    @field_validator("nome", "cpf", "nis")
    @classmethod
    def _blank_to_none(cls, v: str | None) -> str | None:
        if v is not None and not v.strip():
            return None
        return v

    @model_validator(mode="after")
    def _exactly_one_identifier(self) -> QueryRequest:
        provided = [name for name in ("nome", "cpf", "nis") if getattr(self, name) is not None]
        if len(provided) == 0:
            raise ValueError("Informe um dos parametros: 'nome', 'cpf' ou 'nis'.")
        if len(provided) > 1:
            raise ValueError(
                f"Informe apenas um parametro de busca por vez, recebido: {', '.join(provided)}."
            )
        return self

    model_config = {
        "json_schema_extra": {
            "examples": [
                {"cpf": "123.456.789-09", "beneficiario_programa_social": False},
                {"nis": "12345678900", "beneficiario_programa_social": False},
                {"nome": "Fulano de Tal da Silva", "beneficiario_programa_social": False},
                {"nome": "Silva", "beneficiario_programa_social": True},
            ]
        }
    }


class QueryResponse(QueryResult):
    """Resposta da API - reaproveita a estrutura de dominio `QueryResult`."""


class HealthResponse(BaseModel):
    status: str = "ok"
    portal_base_url: str
    browser_engine: str
    headless: bool
    max_concurrent_queries: int
