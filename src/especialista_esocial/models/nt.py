"""Notas Técnicas models."""

from datetime import date

from pydantic import BaseModel, ConfigDict


class NTModel(BaseModel):
    """Nota Técnica eSocial."""

    nome: str  # NT-01-2024
    titulo: str | None
    data_publicacao: date | None
    conteudo: dict | None  # {secoes: [...]}

    model_config = ConfigDict(frozen=True)


class NTSummary(BaseModel):
    """Resumo de NT para listagem."""

    nome: str
    titulo: str | None
    data_publicacao: date | None

    model_config = ConfigDict(frozen=True)
