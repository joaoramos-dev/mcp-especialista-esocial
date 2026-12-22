"""Pydantic data models."""

from especialista_esocial.models.evento import EventoModel, EventoSummary
from especialista_esocial.models.regra import RegraModel, RegraSummary
from especialista_esocial.models.relacao import RelacaoChain, RelacaoModel
from especialista_esocial.models.tabela import TabelaModel, TabelaSummary
from especialista_esocial.models.validation import ValidationError, ValidationResult
from especialista_esocial.models.versao import VersaoModel
from especialista_esocial.models.xsd import (
    CampoXSD,
    EnumModel,
    EnumSummary,
    TipoModel,
    TipoSummary,
)

__all__ = [
    # Evento
    "EventoModel",
    "EventoSummary",
    # XSD
    "CampoXSD",
    "TipoModel",
    "TipoSummary",
    "EnumModel",
    "EnumSummary",
    # Regra
    "RegraModel",
    "RegraSummary",
    # Tabela
    "TabelaModel",
    "TabelaSummary",
    # Relação
    "RelacaoModel",
    "RelacaoChain",
    # Versão
    "VersaoModel",
    # Validation
    "ValidationError",
    "ValidationResult",
]
