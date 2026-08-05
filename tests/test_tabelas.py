"""Tests for tabelas tool.

Req 7.1: mode="list" → todas tabelas com nome, descricao
Req 7.2: mode="get" → tabela com valores [{codigo, descricao}]
Req 7.3: mode="by_evento" → tabelas referenciadas pelo evento
Req 7.4: compact inclui count de valores
"""

import json

import pytest

from especialista_esocial.models.tabela import TabelaModel, TabelaSummary
from especialista_esocial.tools.tabelas import (
    _format_list_compact,
    _format_list_full,
    _format_not_found,
    _format_tabela_compact,
    _format_tabela_full,
    _format_tabelas_by_evento_compact,
    _format_tabelas_by_evento_full,
)


@pytest.fixture
def sample_tabela() -> TabelaModel:
    """TabelaModel para testes."""
    return TabelaModel(
        nome="Tabela-03",
        desc="Natureza das Rubricas da Folha de Pagamento",
        valores=[
            {"codigo": "1000", "descricao": "Salário, vencimento, soldo"},
            {"codigo": "1002", "descricao": "Descanso Semanal Remunerado"},
            {"codigo": "1003", "descricao": "Horas extras"},
        ],
        eventos=["S-1010", "S-1200"],
    )


@pytest.fixture
def sample_tabelas_list() -> list[TabelaSummary]:
    """Lista de TabelaSummary para testes."""
    return [
        TabelaSummary(nome="Tabela-01", desc="Categorias de Trabalhadores", count_valores=45),
        TabelaSummary(nome="Tabela-03", desc="Natureza das Rubricas", count_valores=250),
        TabelaSummary(nome="Tabela-06", desc="Países", count_valores=195),
    ]


@pytest.fixture
def sample_tabelas_by_evento() -> list[TabelaSummary]:
    """Lista de TabelaSummary para by_evento."""
    return [
        TabelaSummary(nome="Tabela-01", desc="Categorias de Trabalhadores", count_valores=45),
        TabelaSummary(nome="Tabela-03", desc="Natureza das Rubricas", count_valores=250),
    ]


class TestFormatListCompact:
    """Req 7.1: Lista de tabelas (compact)."""

    def test_empty_list(self) -> None:
        result = _format_list_compact([])
        assert "Nenhuma tabela" in result

    def test_shows_count(self, sample_tabelas_list: list[TabelaSummary]) -> None:
        result = _format_list_compact(sample_tabelas_list)
        assert "3 tabelas" in result

    def test_shows_all_tabelas(self, sample_tabelas_list: list[TabelaSummary]) -> None:
        result = _format_list_compact(sample_tabelas_list)
        for t in sample_tabelas_list:
            assert t.nome in result

    def test_shows_count_valores(self, sample_tabelas_list: list[TabelaSummary]) -> None:
        """Req 7.4: compact inclui count de valores."""
        result = _format_list_compact(sample_tabelas_list)
        assert "45 valores" in result
        assert "250 valores" in result
        assert "195 valores" in result

    def test_hateoas_hints(self, sample_tabelas_list: list[TabelaSummary]) -> None:
        result = _format_list_compact(sample_tabelas_list)
        assert "tabelas(mode='get'" in result
        assert "tabelas(mode='by_evento'" in result


class TestFormatListFull:
    """Req 7.4: Lista JSON completa."""

    def test_valid_json(self, sample_tabelas_list: list[TabelaSummary]) -> None:
        result = _format_list_full(sample_tabelas_list)
        parsed = json.loads(result)
        assert isinstance(parsed, list)
        assert len(parsed) == 3

    def test_json_fields(self, sample_tabelas_list: list[TabelaSummary]) -> None:
        result = _format_list_full(sample_tabelas_list)
        parsed = json.loads(result)
        for item in parsed:
            assert "nome" in item
            assert "desc" in item
            assert "count_valores" in item


class TestFormatTabelaCompact:
    """Req 7.2: Tabela em prose compacta."""

    def test_shows_nome_desc(self, sample_tabela: TabelaModel) -> None:
        result = _format_tabela_compact(sample_tabela)
        assert sample_tabela.nome in result
        assert sample_tabela.desc in result

    def test_shows_eventos(self, sample_tabela: TabelaModel) -> None:
        result = _format_tabela_compact(sample_tabela)
        assert "Eventos:" in result
        for evt in sample_tabela.eventos:
            assert evt in result

    def test_shows_valores_count(self, sample_tabela: TabelaModel) -> None:
        result = _format_tabela_compact(sample_tabela)
        assert f"{len(sample_tabela.valores)} valores" in result

    def test_shows_valores(self, sample_tabela: TabelaModel) -> None:
        result = _format_tabela_compact(sample_tabela)
        for v in sample_tabela.valores:
            assert v["codigo"] in result
            assert v["descricao"] in result

    def test_hateoas_hints(self, sample_tabela: TabelaModel) -> None:
        result = _format_tabela_compact(sample_tabela)
        primeiro = sample_tabela.eventos[0]
        assert f"eventos(mode='get', evento='{primeiro}')" in result


class TestFormatTabelaFull:
    """Req 7.4: Tabela JSON completa."""

    def test_valid_json(self, sample_tabela: TabelaModel) -> None:
        result = _format_tabela_full(sample_tabela)
        parsed = json.loads(result)
        assert isinstance(parsed, dict)

    def test_json_fields(self, sample_tabela: TabelaModel) -> None:
        result = _format_tabela_full(sample_tabela)
        parsed = json.loads(result)
        assert parsed["nome"] == sample_tabela.nome
        assert parsed["desc"] == sample_tabela.desc
        assert parsed["valores"] == sample_tabela.valores
        assert parsed["eventos"] == sample_tabela.eventos


class TestFormatTabelasByEventoCompact:
    """Req 7.3: Tabelas por evento (compact)."""

    def test_empty_list(self) -> None:
        result = _format_tabelas_by_evento_compact([], "S-9999")
        assert "Nenhuma tabela" in result
        assert "S-9999" in result

    def test_shows_count(self, sample_tabelas_by_evento: list[TabelaSummary]) -> None:
        result = _format_tabelas_by_evento_compact(sample_tabelas_by_evento, "S-1200")
        assert "2 tabelas" in result
        assert "S-1200" in result

    def test_shows_tabelas(self, sample_tabelas_by_evento: list[TabelaSummary]) -> None:
        result = _format_tabelas_by_evento_compact(sample_tabelas_by_evento, "S-1200")
        for t in sample_tabelas_by_evento:
            assert t.nome in result

    def test_shows_count_valores(self, sample_tabelas_by_evento: list[TabelaSummary]) -> None:
        """Req 7.4: compact inclui count de valores."""
        result = _format_tabelas_by_evento_compact(sample_tabelas_by_evento, "S-1200")
        assert "45 valores" in result
        assert "250 valores" in result

    def test_hateoas_hint(self, sample_tabelas_by_evento: list[TabelaSummary]) -> None:
        result = _format_tabelas_by_evento_compact(sample_tabelas_by_evento, "S-1200")
        assert "tabelas(mode='get'" in result


class TestFormatTabelasByEventoFull:
    """Req 7.4: Tabelas por evento JSON completa."""

    def test_valid_json(self, sample_tabelas_by_evento: list[TabelaSummary]) -> None:
        result = _format_tabelas_by_evento_full(sample_tabelas_by_evento)
        parsed = json.loads(result)
        assert isinstance(parsed, list)
        assert len(parsed) == 2

    def test_json_fields(self, sample_tabelas_by_evento: list[TabelaSummary]) -> None:
        result = _format_tabelas_by_evento_full(sample_tabelas_by_evento)
        parsed = json.loads(result)
        for item in parsed:
            assert "nome" in item
            assert "desc" in item
            assert "count_valores" in item


class TestFormatNotFound:
    """Req 7.2: Erro com sugestões."""

    def test_shows_nome(self) -> None:
        result = _format_not_found("Tabela-99", [])
        assert "Tabela-99" in result
        assert "não encontrada" in result

    def test_shows_sugestoes(self) -> None:
        result = _format_not_found("Tabela-0", ["Tabela-01", "Tabela-03"])
        assert "Similares:" in result
        assert "Tabela-01" in result
        assert "Tabela-03" in result

    def test_hateoas_hint(self) -> None:
        result = _format_not_found("X", [])
        assert "tabelas(mode='list')" in result
