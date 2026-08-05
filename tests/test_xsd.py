"""Tests for xsd tool.

Req 4.1: mode="get" → campos XSD do evento
Req 4.2: mode="campo" → busca campo por nome
Req 4.3: CampoXSD com campos obrigatórios
Req 4.4: detail="compact" → tree view
Req 4.5: detail="full" → JSON completo
"""

import json

import pytest

from especialista_esocial.models.xsd import CampoXSD
from especialista_esocial.tools.xsd import (
    _build_tree,
    _format_busca_compact,
    _format_busca_full,
    _format_campos_compact,
    _format_campos_full,
)


@pytest.fixture
def sample_campos() -> list[CampoXSD]:
    """Campos XSD de exemplo para testes."""
    return [
        CampoXSD(
            nome="evtRemun",
            tipo="G",
            ocorrencia="1..1",
            obrig="Sim",
            parent="",
            desc="Evento de remuneração",
            validacao="",
            valores=[],
        ),
        CampoXSD(
            nome="ideEvento",
            tipo="G",
            ocorrencia="1..1",
            obrig="Sim",
            parent="evtRemun",
            desc="Identificação do evento",
            validacao="",
            valores=[],
        ),
        CampoXSD(
            nome="indRetif",
            tipo="E",
            ocorrencia="1..1",
            obrig="Sim",
            parent="ideEvento",
            desc="Indicativo de retificação",
            validacao="",
            valores=[{"valor": "1", "desc": "Original"}, {"valor": "2", "desc": "Retificação"}],
        ),
        CampoXSD(
            nome="perApur",
            tipo="E",
            ocorrencia="1..1",
            obrig="Sim",
            parent="ideEvento",
            desc="Período de apuração",
            validacao="AAAA-MM",
            valores=[],
        ),
        CampoXSD(
            nome="ideEmpregador",
            tipo="G",
            ocorrencia="1..1",
            obrig="Sim",
            parent="evtRemun",
            desc="Empregador",
            validacao="",
            valores=[],
        ),
        CampoXSD(
            nome="tpInsc",
            tipo="E",
            ocorrencia="1..1",
            obrig="Sim",
            parent="ideEmpregador",
            desc="Tipo de inscrição",
            validacao="",
            valores=[{"valor": "1", "desc": "CNPJ"}],
        ),
    ]


@pytest.fixture
def sample_busca_results() -> list[tuple[str, CampoXSD]]:
    """Resultados de busca para testes."""
    return [
        (
            "S-1200",
            CampoXSD(
                nome="cpfTrab",
                tipo="E",
                ocorrencia="1..1",
                obrig="Sim",
                parent="ideTrabalhador",
                desc="CPF do trabalhador",
                validacao="11 dígitos",
                valores=[],
            ),
        ),
        (
            "S-2200",
            CampoXSD(
                nome="cpfTrab",
                tipo="E",
                ocorrencia="1..1",
                obrig="Sim",
                parent="trabalhador",
                desc="CPF do trabalhador",
                validacao="11 dígitos",
                valores=[],
            ),
        ),
    ]


class TestBuildTree:
    """Req 4.4: Tree view hierárquico."""

    def test_empty_list(self) -> None:
        result = _build_tree([])
        assert "Nenhum campo" in result

    def test_shows_root_campos(self, sample_campos: list[CampoXSD]) -> None:
        result = _build_tree(sample_campos)
        assert "evtRemun" in result

    def test_shows_hierarchy(self, sample_campos: list[CampoXSD]) -> None:
        result = _build_tree(sample_campos)
        lines = result.split("\n")
        # evtRemun deve estar no nível 0
        assert any("evtRemun" in line and not line.startswith("  ") for line in lines)
        # ideEvento deve estar indentado
        assert any("ideEvento" in line and line.startswith("  ") for line in lines)

    def test_shows_tipo_icons(self, sample_campos: list[CampoXSD]) -> None:
        result = _build_tree(sample_campos)
        assert "📁" in result  # Grupo
        assert "📄" in result  # Elemento

    def test_shows_obrigatorio(self, sample_campos: list[CampoXSD]) -> None:
        result = _build_tree(sample_campos)
        # Campos obrigatórios devem ter *
        assert "*" in result

    def test_shows_ocorrencia(self, sample_campos: list[CampoXSD]) -> None:
        result = _build_tree(sample_campos)
        assert "[1..1]" in result


class TestFormatCamposCompact:
    """Req 4.4: Campos em formato compacto."""

    def test_shows_evento(self, sample_campos: list[CampoXSD]) -> None:
        result = _format_campos_compact("S-1200", sample_campos)
        assert "[S-1200]" in result

    def test_shows_count(self, sample_campos: list[CampoXSD]) -> None:
        result = _format_campos_compact("S-1200", sample_campos)
        assert "6 campos" in result

    def test_shows_legenda(self, sample_campos: list[CampoXSD]) -> None:
        result = _format_campos_compact("S-1200", sample_campos)
        assert "Legenda:" in result
        assert "Grupo" in result
        assert "Elemento" in result

    def test_hateoas_hints(self, sample_campos: list[CampoXSD]) -> None:
        result = _format_campos_compact("S-1200", sample_campos)
        assert "xsd(mode='get', evento='S-1200', detail='full')" in result
        assert "xsd(mode='campo', campo=" in result


class TestFormatCamposFull:
    """Req 4.5: Campos em JSON completo."""

    def test_valid_json(self, sample_campos: list[CampoXSD]) -> None:
        result = _format_campos_full(sample_campos)
        parsed = json.loads(result)
        assert isinstance(parsed, list)
        assert len(parsed) == 6

    def test_json_fields(self, sample_campos: list[CampoXSD]) -> None:
        result = _format_campos_full(sample_campos)
        parsed = json.loads(result)
        for item in parsed:
            assert "nome" in item
            assert "tipo" in item
            assert "ocorrencia" in item
            assert "obrig" in item
            assert "parent" in item
            assert "desc" in item


class TestFormatBuscaCompact:
    """Req 4.2: Busca campo em formato compacto."""

    def test_empty_results(self) -> None:
        result = _format_busca_compact([])
        assert "Nenhum campo" in result

    def test_shows_count(self, sample_busca_results: list[tuple[str, CampoXSD]]) -> None:
        result = _format_busca_compact(sample_busca_results)
        assert "2 campos" in result
        assert "2 eventos" in result

    def test_groups_by_evento(self, sample_busca_results: list[tuple[str, CampoXSD]]) -> None:
        result = _format_busca_compact(sample_busca_results)
        assert "[S-1200]" in result
        assert "[S-2200]" in result

    def test_shows_parent_info(self, sample_busca_results: list[tuple[str, CampoXSD]]) -> None:
        result = _format_busca_compact(sample_busca_results)
        assert "(em ideTrabalhador)" in result
        assert "(em trabalhador)" in result

    def test_hateoas_hint(self, sample_busca_results: list[tuple[str, CampoXSD]]) -> None:
        result = _format_busca_compact(sample_busca_results)
        assert "xsd(mode='get', evento=" in result


class TestFormatBuscaFull:
    """Req 4.5: Busca em JSON completo."""

    def test_valid_json(self, sample_busca_results: list[tuple[str, CampoXSD]]) -> None:
        result = _format_busca_full(sample_busca_results)
        parsed = json.loads(result)
        assert isinstance(parsed, list)
        assert len(parsed) == 2

    def test_includes_evento(self, sample_busca_results: list[tuple[str, CampoXSD]]) -> None:
        result = _format_busca_full(sample_busca_results)
        parsed = json.loads(result)
        assert parsed[0]["evento"] == "S-1200"
        assert parsed[1]["evento"] == "S-2200"

    def test_includes_campo_fields(self, sample_busca_results: list[tuple[str, CampoXSD]]) -> None:
        result = _format_busca_full(sample_busca_results)
        parsed = json.loads(result)
        for item in parsed:
            assert "nome" in item
            assert "tipo" in item
            assert "parent" in item
