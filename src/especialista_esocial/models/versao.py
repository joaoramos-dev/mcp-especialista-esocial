"""Versões do leiaute models."""

from datetime import date

from pydantic import BaseModel, ConfigDict


class VersaoModel(BaseModel):
    """Versão do leiaute eSocial."""

    versao: str  # S-1.3
    data_vigencia: date | None
    changelog: dict | None

    model_config = ConfigDict(frozen=True)
