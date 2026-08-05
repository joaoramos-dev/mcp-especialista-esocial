"""Relações entre eventos models."""

from pydantic import BaseModel, ConfigDict


class RelacaoModel(BaseModel):
    """Relação entre dois eventos."""

    evento_origem: str
    evento_destino: str
    tipo: str | None  # predecessor, dependente

    model_config = ConfigDict(frozen=True)


class RelacaoChain(BaseModel):
    """Cadeia completa de dependências (transitive closure)."""

    evento: str
    predecessores: list[str]
    dependentes: list[str]

    model_config = ConfigDict(frozen=True)
