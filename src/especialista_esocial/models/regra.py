"""Regras de validação models."""

from pydantic import BaseModel, ConfigDict


class RegraModel(BaseModel):
    """Regra de validação eSocial."""

    nome: str  # REGRA_VALIDA_CPF
    desc: str
    eventos: list[str]  # [S-1200, S-2200]
    campos: list[str]
    condicao: str | None  # expressão lógica

    model_config = ConfigDict(frozen=True)


class RegraSummary(BaseModel):
    """Resumo de regra para listagem."""

    nome: str
    desc: str

    model_config = ConfigDict(frozen=True)
