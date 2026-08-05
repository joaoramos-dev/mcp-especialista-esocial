"""Tests for eventos tool.

Req 3.1: mode="list" → todos eventos (codigo, desc, status)
Req 3.2: mode="get" → EventoModel completo
Req 3.3: evento inválido → erro com sugestões
Req 3.4: detail="compact" → prose
Req 3.5: detail="full" → JSON
Req 3.6: HATEOAS hints
"""

import json

import pytest

from especialista_esocial.models.evento import EventoModel, EventoSummary
from especialista_esocial.tools.eventos import (
    _format_evento_compact,
    _format_evento_full,
    _format_list_compact,
    _format_list_full,
    _format_not_found,
)


@pytest.fixture
def sample_evento() -> EventoModel:
    """EventoModel para testes."""
    return EventoModel(
        codigo="S-1200",
        desc="Remuneração de trabalhador vinculado ao RGPS",
        status="Ativo S-1.3",
        prerequisitos=["S-1000", "S-1010", "S-1005"],
        regras=["REGRA_VALIDA_CPF", "REGRA_EXISTE_INFO_EMPREGADOR"],
        relacoes={
            "predecessores": ["S-2200", "S-2300"],
            "dependentes": ["S-1210"],
        },
        notas=[{"nt": "NT-01-2024", "desc": "Alteração de prazo"}],
    )


@pytest.fixture
def sample_eventos_list() -> list[EventoSummary]:
    """Lista de EventoSummary para testes."""
    return [
        EventoSummary(codigo="S-1000", desc="Informações do Empregador", status="Ativo S-1.3"),
        EventoSummary(codigo="S-1200", desc="Remuneração de trabalhador", status="Ativo S-1.3"),
        EventoSummary(codigo="S-2200", desc="Cadastramento Inicial do Vínculo", status="Ativo S-1.3"),
    ]


class TestFormatListCompact:
    """Req 3.1: Lista de eventos (compact)."""

    def test_empty_list(self) -> None:
        result = _format_list_compact([])
        assert "Nenhum evento" in result

    def test_shows_count(self, sample_eventos_list: list[EventoSummary]) -> None:
        result = _format_list_compact(sample_eventos_list)
        assert "3 eventos" in result

    def test_shows_all_eventos(self, sample_eventos_list: list[EventoSummary]) -> None:
        result = _format_list_compact(sample_eventos_list)
        for evt in sample_eventos_list:
            assert evt.codigo in result
            assert evt.desc in result

    def test_hateoas_hints(self, sample_eventos_list: list[EventoSummary]) -> None:
        """Req 3.6: HATEOAS hints."""
        result = _format_list_compact(sample_eventos_list)
        assert "eventos(mode='get'" in result
        assert "xsd(mode='get'" in result


class TestFormatListFull:
    """Req 3.5: Lista JSON completa."""

    def test_valid_json(self, sample_eventos_list: list[EventoSummary]) -> None:
        result = _format_list_full(sample_eventos_list)
        parsed = json.loads(result)
        assert isinstance(parsed, list)
        assert len(parsed) == 3

    def test_json_fields(self, sample_eventos_list: list[EventoSummary]) -> None:
        result = _format_list_full(sample_eventos_list)
        parsed = json.loads(result)
        for item in parsed:
            assert "codigo" in item
            assert "desc" in item
            assert "status" in item


class TestFormatEventoCompact:
    """Req 3.4: Evento em prose compacta."""

    def test_shows_codigo_desc(self, sample_evento: EventoModel) -> None:
        result = _format_evento_compact(sample_evento)
        assert sample_evento.codigo in result
        assert sample_evento.desc in result

    def test_shows_status(self, sample_evento: EventoModel) -> None:
        result = _format_evento_compact(sample_evento)
        assert sample_evento.status in result

    def test_shows_prerequisitos(self, sample_evento: EventoModel) -> None:
        result = _format_evento_compact(sample_evento)
        assert "Pré-requisitos:" in result
        for prereq in sample_evento.prerequisitos:
            assert prereq in result

    def test_shows_regras_count(self, sample_evento: EventoModel) -> None:
        result = _format_evento_compact(sample_evento)
        assert "Regras: 2" in result

    def test_shows_relacoes(self, sample_evento: EventoModel) -> None:
        result = _format_evento_compact(sample_evento)
        assert "Predecessores:" in result
        assert "Dependentes:" in result

    def test_hateoas_hints(self, sample_evento: EventoModel) -> None:
        """Req 3.6: HATEOAS hints."""
        result = _format_evento_compact(sample_evento)
        assert f"xsd(mode='get', evento='{sample_evento.codigo}')" in result
        assert f"regras(mode='by_evento', evento='{sample_evento.codigo}')" in result
        assert f"relacoes(mode='chain', evento='{sample_evento.codigo}')" in result


class TestFormatEventoFull:
    """Req 3.5: Evento JSON completo."""

    def test_valid_json(self, sample_evento: EventoModel) -> None:
        result = _format_evento_full(sample_evento)
        parsed = json.loads(result)
        assert isinstance(parsed, dict)

    def test_json_fields(self, sample_evento: EventoModel) -> None:
        result = _format_evento_full(sample_evento)
        parsed = json.loads(result)
        assert parsed["codigo"] == sample_evento.codigo
        assert parsed["desc"] == sample_evento.desc
        assert parsed["prerequisitos"] == sample_evento.prerequisitos
        assert parsed["regras"] == sample_evento.regras
        assert parsed["relacoes"] == sample_evento.relacoes


class TestFormatNotFound:
    """Req 3.3: Erro com sugestões."""

    def test_shows_codigo(self) -> None:
        result = _format_not_found("S-9999", [])
        assert "S-9999" in result
        assert "não encontrado" in result

    def test_shows_sugestoes(self) -> None:
        result = _format_not_found("S-120", ["S-1200", "S-1210"])
        assert "Similares:" in result
        assert "S-1200" in result
        assert "S-1210" in result

    def test_hateoas_hint(self) -> None:
        result = _format_not_found("X", [])
        assert "eventos(mode='list')" in result
