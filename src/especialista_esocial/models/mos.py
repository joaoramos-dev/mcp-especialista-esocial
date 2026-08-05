"""Manual de Orientação models."""

from pydantic import BaseModel, ConfigDict


class MosSecao(BaseModel):
    """Seção do Manual de Orientação do eSocial."""

    evento_codigo: str | None
    parte: str | None  # Parte 1, Anexo I
    heading: str
    conteudo: str
    ordem: int | None

    model_config = ConfigDict(frozen=True)
