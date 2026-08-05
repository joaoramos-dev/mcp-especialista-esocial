"""Sumário do sistema model."""

from pydantic import BaseModel, ConfigDict


class SumarioModel(BaseModel):
    """Overview compacto da base de conhecimento."""

    versao: str  # S-1.3
    total_eventos: int
    total_tabelas: int
    total_regras: int
    total_enums: int
    total_tipos: int

    model_config = ConfigDict(frozen=True)
