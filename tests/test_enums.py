"""Tests for enums tool.

Req 8.1: mode="list" → todos enums com nome, descricao
Req 8.2: mode="get" → enum com valores [{valor, desc}]
Req 8.3: mode="by_campo" → enum associado ao campo
Req 8.4: incluir fonte (XSD file)
"""

import json

import pytest

from especialista_esocial.models.xsd import EnumModel, EnumSummary
from especialista_esocial.tools.enums import (
    _format_campo_not_found,
    _format_enum_compact,
    _format_enum_full,
    _format_list_compact,
    _format_list_full,
    _format_not_found,
)


@pytest.fixture
def sample_enum() -> EnumModel:
    """EnumModel para testes."""
    return EnumModel(
        nome="tpInsc",
        desc="Tipo de Inscrição",
        fonte="evtAdmissao.xsd",
        valores=[
            {"valor": "1", "desc": "CNPJ"},
            {"valor": "2", "desc": "CPF"},
            {"valor": "3", "desc": "CAEPF"},
            {"valor": "4", "desc": "CNO"},
        ],
    )


@pytest.fixture
def sample_enums_list() -> list[EnumSummary]:
    """Lista de EnumSummary para testes."""
    return [
        EnumSummary(nome="tpInsc", desc="Tipo de Inscrição"),
        EnumSummary(nome="indMV", desc="Indicador de Múltiplos Vínculos"),
        EnumSummary(nome="codCateg", desc="Categoria do Trabalhador"),
    ]


class TestFormatListCompact:
    """Req 8.1: Lista de enums (compact)."""

    def test_empty_list(self) -> None:
        result = _format_list_compact([])
        assert "Nenhum enum" in result

    def test_shows_count(self, sample_enums_list: list[EnumSummary]) -> None:
        result = _format_list_compact(sample_enums_list)
        assert "3 enumerações" in result

    def test_shows_all_enums(self, sample_enums_list: list[EnumSummary]) -> None:
        result = _format_list_compact(sample_enums_list)
        for e in sample_enums_list:
            assert e.nome in result

    def test_hateoas_hints(self, sample_enums_list: list[EnumSummary]) -> None:
        result = _format_list_compact(sample_enums_list)
        assert "enums(mode='get'" in result
        assert "enums(mode='by_campo'" in result


class TestFormatListFull:
    """Req 8.1: Lista JSON completa."""

    def test_valid_json(self, sample_enums_list: list[EnumSummary]) -> None:
        result = _format_list_full(sample_enums_list)
        parsed = json.loads(result)
        assert isinstance(parsed, list)
        assert len(parsed) == 3

    def test_json_fields(self, sample_enums_list: list[EnumSummary]) -> None:
        result = _format_list_full(sample_enums_list)
        parsed = json.loads(result)
        for item in parsed:
            assert "nome" in item
            assert "desc" in item


class TestFormatEnumCompact:
    """Req 8.2: Enum em prose compacta."""

    def test_shows_nome_desc(self, sample_enum: EnumModel) -> None:
        result = _format_enum_compact(sample_enum)
        assert sample_enum.nome in result
        assert sample_enum.desc in result

    def test_shows_fonte(self, sample_enum: EnumModel) -> None:
        """Req 8.4: incluir fonte (XSD file)."""
        result = _format_enum_compact(sample_enum)
        assert "Fonte:" in result
        assert sample_enum.fonte in result

    def test_shows_valores_count(self, sample_enum: EnumModel) -> None:
        result = _format_enum_compact(sample_enum)
        assert f"{len(sample_enum.valores)} valores" in result

    def test_shows_valores(self, sample_enum: EnumModel) -> None:
        result = _format_enum_compact(sample_enum)
        for v in sample_enum.valores:
            assert v["valor"] in result
            assert v["desc"] in result

    def test_hateoas_hints(self, sample_enum: EnumModel) -> None:
        result = _format_enum_compact(sample_enum)
        assert "xsd(mode='campo'" in result


class TestFormatEnumFull:
    """Req 8.2: Enum JSON completo."""

    def test_valid_json(self, sample_enum: EnumModel) -> None:
        result = _format_enum_full(sample_enum)
        parsed = json.loads(result)
        assert isinstance(parsed, dict)

    def test_json_fields(self, sample_enum: EnumModel) -> None:
        """Req 8.4: incluir fonte."""
        result = _format_enum_full(sample_enum)
        parsed = json.loads(result)
        assert parsed["nome"] == sample_enum.nome
        assert parsed["desc"] == sample_enum.desc
        assert parsed["fonte"] == sample_enum.fonte
        assert parsed["valores"] == sample_enum.valores


class TestFormatNotFound:
    """Req 8.2: Erro com sugestões."""

    def test_shows_nome(self) -> None:
        result = _format_not_found("tpXXX", [])
        assert "tpXXX" in result
        assert "não encontrado" in result

    def test_shows_sugestoes(self) -> None:
        result = _format_not_found("tpX", ["tpInsc", "tpAmb"])
        assert "Similares:" in result
        assert "tpInsc" in result
        assert "tpAmb" in result

    def test_hateoas_hint(self) -> None:
        result = _format_not_found("X", [])
        assert "enums(mode='list')" in result


class TestFormatCampoNotFound:
    """Req 8.3: Erro campo sem enum."""

    def test_shows_campo(self) -> None:
        result = _format_campo_not_found("campoXXX")
        assert "campoXXX" in result
        assert "Nenhum enum" in result

    def test_hateoas_hints(self) -> None:
        result = _format_campo_not_found("campo")
        assert "enums(mode='list')" in result
        assert "xsd(mode='campo'" in result
