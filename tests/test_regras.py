"""Tests for regras tool.

Req 6.1: mode="list" → todas regras com nome, descricao
Req 6.2: mode="get" → RegraModel completa (eventos, campos, condicao)
Req 6.3: mode="by_evento" → regras aplicáveis ao evento
Req 6.4: detail="compact" → prose, detail="full" → JSON
"""

import json

import pytest

from especialista_esocial.models.regra import RegraModel, RegraSummary
from especialista_esocial.tools.regras import (
    _format_list_compact,
    _format_list_full,
    _format_not_found,
    _format_regra_compact,
    _format_regra_full,
    _format_regras_by_evento_compact,
    _format_regras_by_evento_full,
)


@pytest.fixture
def sample_regra() -> RegraModel:
    """RegraModel para testes."""
    return RegraModel(
        nome="REGRA_VALIDA_CPF",
        desc="Valida CPF do trabalhador conforme dígitos verificadores",
        eventos=["S-1200", "S-2200", "S-2300"],
        campos=["cpfTrab", "cpfBenef"],
        condicao="cpfTrab != null",
    )


@pytest.fixture
def sample_regras_list() -> list[RegraSummary]:
    """Lista de RegraSummary para testes."""
    return [
        RegraSummary(nome="REGRA_VALIDA_CPF", desc="Valida CPF do trabalhador"),
        RegraSummary(nome="REGRA_EXISTE_INFO_EMPREGADOR", desc="Verifica se S-1000 foi enviado"),
        RegraSummary(nome="REGRA_AFASTAMENTO", desc="Valida afastamento do trabalhador"),
    ]


@pytest.fixture
def sample_regras_by_evento() -> list[RegraModel]:
    """Lista de RegraModel para by_evento."""
    return [
        RegraModel(
            nome="REGRA_VALIDA_CPF",
            desc="Valida CPF do trabalhador",
            eventos=["S-1200"],
            campos=["cpfTrab"],
            condicao=None,
        ),
        RegraModel(
            nome="REGRA_EXISTE_INFO_EMPREGADOR",
            desc="Verifica se S-1000 foi enviado",
            eventos=["S-1200", "S-2200"],
            campos=[],
            condicao="tpInsc = 1",
        ),
    ]


class TestFormatListCompact:
    """Req 6.1: Lista de regras (compact)."""

    def test_empty_list(self) -> None:
        result = _format_list_compact([])
        assert "Nenhuma regra" in result

    def test_shows_count(self, sample_regras_list: list[RegraSummary]) -> None:
        result = _format_list_compact(sample_regras_list)
        assert "3 regras" in result

    def test_shows_all_regras(self, sample_regras_list: list[RegraSummary]) -> None:
        result = _format_list_compact(sample_regras_list)
        for r in sample_regras_list:
            assert r.nome in result

    def test_hateoas_hints(self, sample_regras_list: list[RegraSummary]) -> None:
        result = _format_list_compact(sample_regras_list)
        assert "regras(mode='get'" in result
        assert "regras(mode='by_evento'" in result


class TestFormatListFull:
    """Req 6.4: Lista JSON completa."""

    def test_valid_json(self, sample_regras_list: list[RegraSummary]) -> None:
        result = _format_list_full(sample_regras_list)
        parsed = json.loads(result)
        assert isinstance(parsed, list)
        assert len(parsed) == 3

    def test_json_fields(self, sample_regras_list: list[RegraSummary]) -> None:
        result = _format_list_full(sample_regras_list)
        parsed = json.loads(result)
        for item in parsed:
            assert "nome" in item
            assert "desc" in item


class TestFormatRegraCompact:
    """Req 6.2: Regra em prose compacta."""

    def test_shows_nome_desc(self, sample_regra: RegraModel) -> None:
        result = _format_regra_compact(sample_regra)
        assert sample_regra.nome in result
        assert sample_regra.desc in result

    def test_shows_eventos(self, sample_regra: RegraModel) -> None:
        result = _format_regra_compact(sample_regra)
        assert "Eventos:" in result
        for evt in sample_regra.eventos:
            assert evt in result

    def test_shows_campos(self, sample_regra: RegraModel) -> None:
        result = _format_regra_compact(sample_regra)
        assert "Campos:" in result
        for campo in sample_regra.campos:
            assert campo in result

    def test_shows_condicao(self, sample_regra: RegraModel) -> None:
        result = _format_regra_compact(sample_regra)
        assert "Condição:" in result
        assert sample_regra.condicao in result

    def test_hateoas_hints(self, sample_regra: RegraModel) -> None:
        result = _format_regra_compact(sample_regra)
        primeiro = sample_regra.eventos[0]
        assert f"eventos(mode='get', evento='{primeiro}')" in result
        assert f"xsd(mode='get', evento='{primeiro}')" in result


class TestFormatRegraFull:
    """Req 6.4: Regra JSON completa."""

    def test_valid_json(self, sample_regra: RegraModel) -> None:
        result = _format_regra_full(sample_regra)
        parsed = json.loads(result)
        assert isinstance(parsed, dict)

    def test_json_fields(self, sample_regra: RegraModel) -> None:
        result = _format_regra_full(sample_regra)
        parsed = json.loads(result)
        assert parsed["nome"] == sample_regra.nome
        assert parsed["desc"] == sample_regra.desc
        assert parsed["eventos"] == sample_regra.eventos
        assert parsed["campos"] == sample_regra.campos
        assert parsed["condicao"] == sample_regra.condicao


class TestFormatRegrasByEventoCompact:
    """Req 6.3: Regras por evento (compact)."""

    def test_empty_list(self) -> None:
        result = _format_regras_by_evento_compact([], "S-9999")
        assert "Nenhuma regra" in result
        assert "S-9999" in result

    def test_shows_count(self, sample_regras_by_evento: list[RegraModel]) -> None:
        result = _format_regras_by_evento_compact(sample_regras_by_evento, "S-1200")
        assert "2 regras" in result
        assert "S-1200" in result

    def test_shows_regras(self, sample_regras_by_evento: list[RegraModel]) -> None:
        result = _format_regras_by_evento_compact(sample_regras_by_evento, "S-1200")
        for r in sample_regras_by_evento:
            assert r.nome in result

    def test_hateoas_hint(self, sample_regras_by_evento: list[RegraModel]) -> None:
        result = _format_regras_by_evento_compact(sample_regras_by_evento, "S-1200")
        assert "regras(mode='get'" in result


class TestFormatRegrasByEventoFull:
    """Req 6.4: Regras por evento JSON completa."""

    def test_valid_json(self, sample_regras_by_evento: list[RegraModel]) -> None:
        result = _format_regras_by_evento_full(sample_regras_by_evento)
        parsed = json.loads(result)
        assert isinstance(parsed, list)
        assert len(parsed) == 2

    def test_json_fields(self, sample_regras_by_evento: list[RegraModel]) -> None:
        result = _format_regras_by_evento_full(sample_regras_by_evento)
        parsed = json.loads(result)
        for item in parsed:
            assert "nome" in item
            assert "desc" in item
            assert "eventos" in item
            assert "campos" in item
            assert "condicao" in item


class TestFormatNotFound:
    """Req 6.2: Erro com sugestões."""

    def test_shows_nome(self) -> None:
        result = _format_not_found("REGRA_X", [])
        assert "REGRA_X" in result
        assert "não encontrada" in result

    def test_shows_sugestoes(self) -> None:
        result = _format_not_found("REGRA_VALID", ["REGRA_VALIDA_CPF", "REGRA_VALIDA_NIS"])
        assert "Similares:" in result
        assert "REGRA_VALIDA_CPF" in result
        assert "REGRA_VALIDA_NIS" in result

    def test_hateoas_hint(self) -> None:
        result = _format_not_found("X", [])
        assert "regras(mode='list')" in result
