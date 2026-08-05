"""Search result models."""

from pydantic import BaseModel, ConfigDict


class SearchResult(BaseModel):
    """Resultado de busca híbrida."""

    modulo: str  # xsd, eventos, mos, tabelas, enums
    ref: str  # S-1200.cpfTrab
    preview: str  # Truncated description
    score: float  # Combined FTS + vector score

    model_config = ConfigDict(frozen=True)
