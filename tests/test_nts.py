"""Tests for nts tool.

Req 11.1: mode="list" → NTs com nome, titulo, data_publicacao
Req 11.2: mode="get" → conteúdo completo da NT
Req 11.3: mode="busca_secao" → busca FTS no conteúdo das NTs
"""

import json
from datetime import date

import pytest

from especialista_esocial.models.nt import NTModel, NTSummary
from especialista_esocial.tools.nts import (
    _format_busca_compact,
    _format_busca_full,
    _format_list_compact,
    _format_list_full,
    _format_nt_compact,
    _format_nt_full,
)


@pytest.fixture
def sample_nt_summary() -> NTSummary:
    """NTSummary para testes."""
    return NTSummary(
        nome="NT-01-2024",
        titulo="Nota Técnica sobre RRA",
        data_publicacao=date(2024, 3, 15),
    )


@pytest.fixture
def sample_nt_list() -> list[NTSummary]:
    """Lista de NTSummary para testes."""
    return [
        NTSummary(
            nome="NT-03-2024",
            titulo="Alterações no leiaute S-1.3",
            data_publicacao=date(2024, 6, 1),
        ),
        NTSummary(
            nome="NT-02-2024",
            titulo="Esclarecimentos sobre S-2240",
            data_publicacao=date(2024, 4, 20),
        ),
        NTSummary(
            nome="NT-01-2024",
            titulo="Nota Técnica sobre RRA",
            data_publicacao=date(2024, 3, 15),
        ),
    ]


@pytest.fixture
def sample_nt_model() -> NTModel:
    """NTModel completa para testes."""
    return NTModel(
        nome="NT-01-2024",
        titulo="Nota Técnica sobre RRA",
        data_publicacao=date(2024, 3, 15),
        conteudo={
            "secoes": [
                {"heading": "Introdução", "texto": "Esta NT esclarece..."},
                {"heading": "Alterações", "texto": "As seguintes mudanças..."},
                {"heading": "Vigência", "texto": "A partir de 01/04/2024..."},
            ]
        },
    )


@pytest.fixture
def sample_busca_result() -> list[NTModel]:
    """Resultado de busca NTs."""
    return [
        NTModel(
            nome="NT-01-2024",
            titulo="Nota Técnica sobre RRA",
            data_publicacao=date(2024, 3, 15),
            conteudo={"secoes": []},
        ),
        NTModel(
            nome="NT-02-2023",
            titulo="RRA - Esclarecimentos adicionais",
            data_publicacao=date(2023, 11, 10),
            conteudo={"secoes": []},
        ),
    ]


class TestFormatListCompact:
    """Req 11.1: Listagem de NTs com nome, titulo, data."""

    def test_empty_list(self) -> None:
        result = _format_list_compact([])
        assert "Nenhuma NT" in result

    def test_shows_count(self, sample_nt_list: list[NTSummary]) -> None:
        result = _format_list_compact(sample_nt_list)
        assert "3 Notas Técnicas" in result

    def test_shows_nome(self, sample_nt_list: list[NTSummary]) -> None:
        """Req 11.1: nome na listagem."""
        result = _format_list_compact(sample_nt_list)
        for nt in sample_nt_list:
            assert nt.nome in result

    def test_shows_titulo(self, sample_nt_list: list[NTSummary]) -> None:
        """Req 11.1: titulo na listagem."""
        result = _format_list_compact(sample_nt_list)
        for nt in sample_nt_list:
            if nt.titulo:
                assert nt.titulo in result

    def test_shows_data(self, sample_nt_list: list[NTSummary]) -> None:
        """Req 11.1: data_publicacao na listagem."""
        result = _format_list_compact(sample_nt_list)
        assert "01/06/2024" in result
        assert "20/04/2024" in result
        assert "15/03/2024" in result

    def test_handles_no_date(self) -> None:
        """Data None mostra s/d."""
        nt = NTSummary(nome="NT-X", titulo="Teste", data_publicacao=None)
        result = _format_list_compact([nt])
        assert "s/d" in result

    def test_hateoas_hints(self, sample_nt_list: list[NTSummary]) -> None:
        result = _format_list_compact(sample_nt_list)
        assert "nts(mode='get'" in result


class TestFormatListFull:
    """Req 11.1: Listagem JSON completa."""

    def test_valid_json(self, sample_nt_list: list[NTSummary]) -> None:
        result = _format_list_full(sample_nt_list)
        parsed = json.loads(result)
        assert isinstance(parsed, list)
        assert len(parsed) == 3

    def test_json_fields(self, sample_nt_list: list[NTSummary]) -> None:
        """Req 11.1: nome, titulo, data_publicacao."""
        result = _format_list_full(sample_nt_list)
        parsed = json.loads(result)
        for item in parsed:
            assert "nome" in item
            assert "titulo" in item
            assert "data_publicacao" in item


class TestFormatNtCompact:
    """Req 11.2: NT completa em modo compact."""

    def test_shows_nome(self, sample_nt_model: NTModel) -> None:
        result = _format_nt_compact(sample_nt_model)
        assert sample_nt_model.nome in result

    def test_shows_titulo(self, sample_nt_model: NTModel) -> None:
        result = _format_nt_compact(sample_nt_model)
        assert sample_nt_model.titulo in result

    def test_shows_data(self, sample_nt_model: NTModel) -> None:
        result = _format_nt_compact(sample_nt_model)
        assert "15/03/2024" in result

    def test_shows_secoes_count(self, sample_nt_model: NTModel) -> None:
        result = _format_nt_compact(sample_nt_model)
        assert "3 seções" in result

    def test_shows_secoes_headings(self, sample_nt_model: NTModel) -> None:
        result = _format_nt_compact(sample_nt_model)
        assert "Introdução" in result
        assert "Alterações" in result
        assert "Vigência" in result

    def test_hateoas_hints(self, sample_nt_model: NTModel) -> None:
        result = _format_nt_compact(sample_nt_model)
        assert "nts(mode='get'" in result
        assert "detail='full'" in result

    def test_handles_no_conteudo(self) -> None:
        nt = NTModel(
            nome="NT-X",
            titulo="Teste",
            data_publicacao=date(2024, 1, 1),
            conteudo=None,
        )
        result = _format_nt_compact(nt)
        assert "NT-X" in result
        assert "seções" not in result


class TestFormatNtFull:
    """Req 11.2: NT completa JSON."""

    def test_valid_json(self, sample_nt_model: NTModel) -> None:
        result = _format_nt_full(sample_nt_model)
        parsed = json.loads(result)
        assert isinstance(parsed, dict)

    def test_json_fields(self, sample_nt_model: NTModel) -> None:
        """Req 11.2: conteúdo completo."""
        result = _format_nt_full(sample_nt_model)
        parsed = json.loads(result)
        assert parsed["nome"] == sample_nt_model.nome
        assert parsed["titulo"] == sample_nt_model.titulo
        assert parsed["data_publicacao"] == "2024-03-15"
        assert "conteudo" in parsed
        assert len(parsed["conteudo"]["secoes"]) == 3


class TestFormatBuscaCompact:
    """Req 11.3: Busca FTS em NTs."""

    def test_empty_result(self) -> None:
        result = _format_busca_compact([], query="xyz")
        assert "Nenhum resultado" in result
        assert "xyz" in result

    def test_shows_count(self, sample_busca_result: list[NTModel]) -> None:
        result = _format_busca_compact(sample_busca_result, query="RRA")
        assert "2 resultados" in result
        assert "RRA" in result

    def test_shows_nome(self, sample_busca_result: list[NTModel]) -> None:
        result = _format_busca_compact(sample_busca_result, query="RRA")
        for nt in sample_busca_result:
            assert nt.nome in result

    def test_shows_titulo(self, sample_busca_result: list[NTModel]) -> None:
        result = _format_busca_compact(sample_busca_result, query="RRA")
        for nt in sample_busca_result:
            if nt.titulo:
                assert nt.titulo in result

    def test_hateoas_hints(self, sample_busca_result: list[NTModel]) -> None:
        result = _format_busca_compact(sample_busca_result, query="RRA")
        assert "nts(mode='get'" in result


class TestFormatBuscaFull:
    """Req 11.3: Busca FTS JSON completa."""

    def test_valid_json(self, sample_busca_result: list[NTModel]) -> None:
        result = _format_busca_full(sample_busca_result)
        parsed = json.loads(result)
        assert isinstance(parsed, list)
        assert len(parsed) == 2

    def test_json_fields(self, sample_busca_result: list[NTModel]) -> None:
        result = _format_busca_full(sample_busca_result)
        parsed = json.loads(result)
        for item in parsed:
            assert "nome" in item
            assert "titulo" in item
            assert "data_publicacao" in item
            assert "conteudo" in item
