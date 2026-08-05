"""Tests for tool relacoes.

Req 10.1: mode="get" → predecessores e dependentes imediatos
Req 10.2: mode="chain" → cadeia completa (transitive closure)
Req 10.3: distinguir tipos de relação
"""

import json

import pytest

from especialista_esocial.models.relacao import RelacaoChain, RelacaoModel
from especialista_esocial.tools.relacoes import (
    _format_chain_compact,
    _format_chain_full,
    _format_get_compact,
    _format_get_full,
)


# --- Fixtures ---


@pytest.fixture
def sample_relacoes() -> list[RelacaoModel]:
    """Relações de exemplo para S-1200."""
    return [
        RelacaoModel(evento_origem="S-1000", evento_destino="S-1200", tipo="predecessor"),
        RelacaoModel(evento_origem="S-1010", evento_destino="S-1200", tipo="predecessor"),
        RelacaoModel(evento_origem="S-1200", evento_destino="S-1210", tipo="predecessor"),
    ]


@pytest.fixture
def sample_chain() -> RelacaoChain:
    """Chain de exemplo para S-1200."""
    return RelacaoChain(
        evento="S-1200",
        predecessores=["S-1000", "S-1010", "S-1005"],
        dependentes=["S-1210", "S-1220"],
    )


@pytest.fixture
def empty_chain() -> RelacaoChain:
    """Chain sem dependências."""
    return RelacaoChain(
        evento="S-1000",
        predecessores=[],
        dependentes=[],
    )


# --- Tests for _format_get_compact ---


class TestFormatGetCompact:
    """Tests for _format_get_compact."""

    def test_empty_list(self) -> None:
        """Lista vazia retorna mensagem apropriada."""
        result = _format_get_compact([], "S-9999")
        assert "Nenhuma relação encontrada" in result
        assert "S-9999" in result

    def test_shows_predecessores(self, sample_relacoes: list[RelacaoModel]) -> None:
        """Mostra predecessores corretamente."""
        result = _format_get_compact(sample_relacoes, "S-1200")
        assert "Predecessores" in result
        assert "S-1000" in result
        assert "S-1010" in result

    def test_shows_dependentes(self, sample_relacoes: list[RelacaoModel]) -> None:
        """Mostra dependentes corretamente."""
        result = _format_get_compact(sample_relacoes, "S-1200")
        assert "Dependentes" in result
        assert "S-1210" in result

    def test_hateoas_hints(self, sample_relacoes: list[RelacaoModel]) -> None:
        """Inclui HATEOAS hints."""
        result = _format_get_compact(sample_relacoes, "S-1200")
        assert "relacoes(mode='chain'" in result
        assert "eventos(mode='get'" in result


# --- Tests for _format_get_full ---


class TestFormatGetFull:
    """Tests for _format_get_full."""

    def test_valid_json(self, sample_relacoes: list[RelacaoModel]) -> None:
        """Retorna JSON válido."""
        result = _format_get_full(sample_relacoes)
        parsed = json.loads(result)
        assert isinstance(parsed, list)

    def test_json_fields(self, sample_relacoes: list[RelacaoModel]) -> None:
        """JSON contém campos esperados."""
        result = _format_get_full(sample_relacoes)
        parsed = json.loads(result)
        assert len(parsed) == 3
        assert parsed[0]["evento_origem"] == "S-1000"
        assert parsed[0]["evento_destino"] == "S-1200"
        assert parsed[0]["tipo"] == "predecessor"


# --- Tests for _format_chain_compact ---


class TestFormatChainCompact:
    """Tests for _format_chain_compact."""

    def test_shows_evento(self, sample_chain: RelacaoChain) -> None:
        """Mostra evento principal."""
        result = _format_chain_compact(sample_chain)
        assert "S-1200" in result

    def test_shows_predecessores(self, sample_chain: RelacaoChain) -> None:
        """Mostra todos predecessores da cadeia."""
        result = _format_chain_compact(sample_chain)
        assert "S-1000" in result
        assert "S-1010" in result
        assert "S-1005" in result

    def test_shows_dependentes(self, sample_chain: RelacaoChain) -> None:
        """Mostra todos dependentes da cadeia."""
        result = _format_chain_compact(sample_chain)
        assert "S-1210" in result
        assert "S-1220" in result

    def test_shows_count(self, sample_chain: RelacaoChain) -> None:
        """Mostra contagem de predecessores e dependentes."""
        result = _format_chain_compact(sample_chain)
        assert "(3)" in result  # 3 predecessores
        assert "(2)" in result  # 2 dependentes

    def test_empty_predecessores(self, empty_chain: RelacaoChain) -> None:
        """Mostra mensagem para evento raiz."""
        result = _format_chain_compact(empty_chain)
        assert "evento raiz" in result

    def test_empty_dependentes(self, empty_chain: RelacaoChain) -> None:
        """Mostra mensagem para evento folha."""
        result = _format_chain_compact(empty_chain)
        assert "evento folha" in result

    def test_hateoas_hints(self, sample_chain: RelacaoChain) -> None:
        """Inclui HATEOAS hints."""
        result = _format_chain_compact(sample_chain)
        assert "relacoes(mode='get'" in result


# --- Tests for _format_chain_full ---


class TestFormatChainFull:
    """Tests for _format_chain_full."""

    def test_valid_json(self, sample_chain: RelacaoChain) -> None:
        """Retorna JSON válido."""
        result = _format_chain_full(sample_chain)
        parsed = json.loads(result)
        assert isinstance(parsed, dict)

    def test_json_fields(self, sample_chain: RelacaoChain) -> None:
        """JSON contém campos esperados."""
        result = _format_chain_full(sample_chain)
        parsed = json.loads(result)
        assert parsed["evento"] == "S-1200"
        assert "S-1000" in parsed["predecessores"]
        assert "S-1210" in parsed["dependentes"]
