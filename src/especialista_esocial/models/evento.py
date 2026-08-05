"""Evento eSocial models."""

from pydantic import BaseModel, ConfigDict


class EventoModel(BaseModel):
    """Ficha completa de evento eSocial."""

    codigo: str  # S-1200
    desc: str  # Remuneração de trabalhador...
    status: str  # Ativo S-1.3
    prerequisitos: list[str]
    regras: list[str]
    relacoes: dict[str, list[str]]  # predecessores, dependentes
    notas: list[dict]

    model_config = ConfigDict(frozen=True)


class EventoSummary(BaseModel):
    """Resumo de evento para listagem."""

    codigo: str
    desc: str
    status: str

    model_config = ConfigDict(frozen=True)
