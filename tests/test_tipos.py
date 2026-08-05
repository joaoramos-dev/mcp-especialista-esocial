"""Tests for tipos tool.

Req 9.1: mode="list" → todos tipos com nome, base_type
Req 9.2: mode="get" → tipo completo (doc, pattern, min/max_length, enumerations)
"""

import json

import pytest

from especialista_esocial.models.xsd import TipoModel, TipoSummary
from especialista_esocial.tools.tipos import (
    _format_list_compact,
    _format_list_full,
    _format_not_found,
    _format_tipo_compact,
    _format_tipo_full,
)


@pytest.fixture
def sample_tipo() -> TipoModel:
    """TipoModel para testes."""
    return TipoModel(
        nome="TS_cpfTrab",
        doc="CPF do trabalhador",
        base_type="xs:string",
        pattern=r"[0-9]{11}",
        min_length=11,
        max_length=11,
        length=None,
        enumerations=[],
    )


@pytest.fixture
def sample_tipo_with_enum() -> TipoModel:
    """TipoModel com enumerações."""
    return TipoModel(
        nome="TS_sim_nao",
        doc="Indicador Sim/Não",
        base_type="xs:string",
        pattern=None,
        min_length=None,
        max_length=None,
        length=1,
        enumerations=[
            {"value": "S", "doc": "Sim"},
            {"value": "N", "doc": "Não"},
        ],
    )


@pytest.fixture
def sample_tipos_list() -> list[TipoSummary]:
    """Lista de TipoSummary para testes."""
    return [
        TipoSummary(nome="TS_cpfTrab", base_type="xs:string"),
        TipoSummary(nome="TS_cnpj", base_type="xs:string"),
        TipoSummary(nome="T_ideEvento", base_type="xs:ID"),
    ]


class TestFormatListCompact:
    """Req 9.1: Lista de tipos (compact)."""

    def test_empty_list(self) -> None:
        result = _format_list_compact([])
        assert "Nenhum tipo" in result

    def test_shows_count(self, sample_tipos_list: list[TipoSummary]) -> None:
        result = _format_list_compact(sample_tipos_list)
        assert "3 tipos" in result

    def test_shows_all_tipos(self, sample_tipos_list: list[TipoSummary]) -> None:
        result = _format_list_compact(sample_tipos_list)
        for t in sample_tipos_list:
            assert t.nome in result

    def test_shows_base_type(self, sample_tipos_list: list[TipoSummary]) -> None:
        result = _format_list_compact(sample_tipos_list)
        assert "xs:string" in result
        assert "xs:ID" in result

    def test_hateoas_hints(self, sample_tipos_list: list[TipoSummary]) -> None:
        result = _format_list_compact(sample_tipos_list)
        assert "tipos(mode='get'" in result


class TestFormatListFull:
    """Req 9.1: Lista JSON completa."""

    def test_valid_json(self, sample_tipos_list: list[TipoSummary]) -> None:
        result = _format_list_full(sample_tipos_list)
        parsed = json.loads(result)
        assert isinstance(parsed, list)
        assert len(parsed) == 3

    def test_json_fields(self, sample_tipos_list: list[TipoSummary]) -> None:
        result = _format_list_full(sample_tipos_list)
        parsed = json.loads(result)
        for item in parsed:
            assert "nome" in item
            assert "base_type" in item


class TestFormatTipoCompact:
    """Req 9.2: Tipo em prose compacta."""

    def test_shows_nome(self, sample_tipo: TipoModel) -> None:
        result = _format_tipo_compact(sample_tipo)
        assert sample_tipo.nome in result

    def test_shows_base_type(self, sample_tipo: TipoModel) -> None:
        result = _format_tipo_compact(sample_tipo)
        assert "Base:" in result
        assert sample_tipo.base_type in result

    def test_shows_doc(self, sample_tipo: TipoModel) -> None:
        result = _format_tipo_compact(sample_tipo)
        assert "Doc:" in result
        assert sample_tipo.doc in result

    def test_shows_pattern(self, sample_tipo: TipoModel) -> None:
        result = _format_tipo_compact(sample_tipo)
        assert "Pattern:" in result
        assert sample_tipo.pattern in result

    def test_shows_size_constraints(self, sample_tipo: TipoModel) -> None:
        result = _format_tipo_compact(sample_tipo)
        assert "Tamanho:" in result
        assert "min=11" in result
        assert "max=11" in result

    def test_shows_length(self, sample_tipo_with_enum: TipoModel) -> None:
        result = _format_tipo_compact(sample_tipo_with_enum)
        assert "length=1" in result

    def test_shows_enumerations(self, sample_tipo_with_enum: TipoModel) -> None:
        result = _format_tipo_compact(sample_tipo_with_enum)
        assert "2 valores" in result
        assert "S: Sim" in result
        assert "N: Não" in result

    def test_hateoas_hints(self, sample_tipo: TipoModel) -> None:
        result = _format_tipo_compact(sample_tipo)
        assert "xsd(mode='campo'" in result


class TestFormatTipoFull:
    """Req 9.2: Tipo JSON completo."""

    def test_valid_json(self, sample_tipo: TipoModel) -> None:
        result = _format_tipo_full(sample_tipo)
        parsed = json.loads(result)
        assert isinstance(parsed, dict)

    def test_json_fields(self, sample_tipo: TipoModel) -> None:
        result = _format_tipo_full(sample_tipo)
        parsed = json.loads(result)
        assert parsed["nome"] == sample_tipo.nome
        assert parsed["doc"] == sample_tipo.doc
        assert parsed["base_type"] == sample_tipo.base_type
        assert parsed["pattern"] == sample_tipo.pattern
        assert parsed["min_length"] == sample_tipo.min_length
        assert parsed["max_length"] == sample_tipo.max_length


class TestFormatNotFound:
    """Req 9.2: Erro com sugestões."""

    def test_shows_nome(self) -> None:
        result = _format_not_found("TS_XXX", [])
        assert "TS_XXX" in result
        assert "não encontrado" in result

    def test_shows_sugestoes(self) -> None:
        result = _format_not_found("TS_cpf", ["TS_cpfTrab", "TS_cpfDep"])
        assert "Similares:" in result
        assert "TS_cpfTrab" in result
        assert "TS_cpfDep" in result

    def test_hateoas_hint(self) -> None:
        result = _format_not_found("X", [])
        assert "tipos(mode='list')" in result
