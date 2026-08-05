"""Tabelas de domínio models."""

from pydantic import BaseModel, ConfigDict


class TabelaModel(BaseModel):
    """Tabela de domínio eSocial."""

    nome: str  # Tabela-03
    desc: str | None
    valores: list[dict]  # [{codigo, descricao}, ...]
    eventos: list[str]

    model_config = ConfigDict(frozen=True)


class TabelaSummary(BaseModel):
    """Resumo de tabela para listagem."""

    nome: str
    desc: str | None
    count_valores: int = 0  # Req 7.4: inclui count em compact mode

    model_config = ConfigDict(frozen=True)
