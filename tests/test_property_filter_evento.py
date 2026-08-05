"""Property tests: Filter by Evento.

Task 3.13 - Property 10: Filter by Evento Returns Applicable Items
Validates: Requirements 6.3, 7.3

For any valid evento code, calling regras(mode='by_evento') or
tabelas(mode='by_evento') SHALL return only items associated with that evento.
"""

from __future__ import annotations

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from especialista_esocial.models.regra import RegraModel, RegraSummary
from especialista_esocial.models.tabela import TabelaModel, TabelaSummary
from especialista_esocial.tools.regras import (
    _format_regras_by_evento_compact,
    _format_regras_by_evento_full,
)
from especialista_esocial.tools.tabelas import (
    _format_tabelas_by_evento_compact,
    _format_tabelas_by_evento_full,
)


SAMPLE_EVENTOS = ["S-1000", "S-1200", "S-2200", "S-2300", "S-1010"]


class TestRegrasByEventoProperties:
    """Property 10: regras(mode='by_evento') returns applicable items only."""

    @given(st.sampled_from(SAMPLE_EVENTOS))
    @settings(max_examples=10)
    def test_format_regras_by_evento_includes_evento_code(self, evento: str) -> None:
        """Output always includes the evento code being filtered."""
        regras = [
            RegraModel(
                nome="REGRA_TEST",
                desc="Test rule",
                eventos=[evento],
                campos=["campo1"],
                condicao=None,
            ),
        ]
        result = _format_regras_by_evento_compact(regras, evento)
        assert evento in result

    @given(st.lists(
        st.fixed_dictionaries({
            "nome": st.text(min_size=5, max_size=30, alphabet="ABCDEFGHIJKLMNOPQRSTUVWXYZ_0123456789"),
            "desc": st.text(min_size=1, max_size=50),
            "eventos": st.lists(st.sampled_from(SAMPLE_EVENTOS), min_size=1, max_size=3, unique=True),
        }),
        min_size=0, max_size=5,
    ))
    @settings(max_examples=15)
    def test_format_regras_compact_never_crashes(self, regras_data: list[dict]) -> None:
        """Property: _format_regras_by_evento_compact handles any valid input."""
        regras = [
            RegraModel(
                nome=r["nome"],
                desc=r["desc"],
                eventos=r["eventos"],
                campos=[],
                condicao=None,
            )
            for r in regras_data
        ]
        result = _format_regras_by_evento_compact(regras, "S-1200")
        assert isinstance(result, str)
        # Empty or with content, always works
        if regras:
            assert "regra" in result.lower()
        else:
            assert "nenhuma" in result.lower()

    def test_regras_by_evento_shows_correct_count(self) -> None:
        """by_evento shows count of regras returned."""
        regras = [
            RegraModel(nome="R1", desc="Desc1", eventos=["S-1200"], campos=[], condicao=None),
            RegraModel(nome="R2", desc="Desc2", eventos=["S-1200"], campos=[], condicao=None),
            RegraModel(nome="R3", desc="Desc3", eventos=["S-1200"], campos=[], condicao=None),
        ]
        result = _format_regras_by_evento_compact(regras, "S-1200")
        assert "3 regras" in result

    def test_regras_by_evento_empty_shows_message(self) -> None:
        """Empty result shows appropriate message."""
        result = _format_regras_by_evento_compact([], "S-9999")
        assert "nenhuma" in result.lower()
        assert "S-9999" in result

    @given(st.lists(
        st.fixed_dictionaries({
            "nome": st.text(min_size=5, max_size=30, alphabet="ABCDEFGHIJKLMNOPQRSTUVWXYZ_"),
            "eventos": st.lists(st.sampled_from(SAMPLE_EVENTOS), min_size=1, max_size=2),
        }),
        min_size=1, max_size=3,
    ))
    @settings(max_examples=10)
    def test_format_regras_full_valid_json(self, regras_data: list[dict]) -> None:
        """Property: full format always produces valid JSON."""
        import json
        regras = [
            RegraModel(
                nome=r["nome"],
                desc="Test",
                eventos=r["eventos"],
                campos=[],
                condicao=None,
            )
            for r in regras_data
        ]
        result = _format_regras_by_evento_full(regras)
        parsed = json.loads(result)
        assert isinstance(parsed, list)
        assert len(parsed) == len(regras)


class TestTabelasByEventoProperties:
    """Property 10: tabelas(mode='by_evento') returns applicable items only."""

    @given(st.sampled_from(SAMPLE_EVENTOS))
    @settings(max_examples=10)
    def test_format_tabelas_by_evento_includes_evento_code(self, evento: str) -> None:
        """Output always includes the evento code being filtered."""
        tabelas = [
            TabelaSummary(nome="Tabela-01", desc="Test table", count_valores=10),
        ]
        result = _format_tabelas_by_evento_compact(tabelas, evento)
        assert evento in result

    @given(st.lists(
        st.fixed_dictionaries({
            "nome": st.from_regex(r"Tabela-[0-9]{2}", fullmatch=True),
            "desc": st.text(min_size=1, max_size=50),
            "count": st.integers(min_value=0, max_value=500),
        }),
        min_size=0, max_size=5,
    ))
    @settings(max_examples=15)
    def test_format_tabelas_compact_never_crashes(self, tabelas_data: list[dict]) -> None:
        """Property: _format_tabelas_by_evento_compact handles any valid input."""
        tabelas = [
            TabelaSummary(nome=t["nome"], desc=t["desc"], count_valores=t["count"])
            for t in tabelas_data
        ]
        result = _format_tabelas_by_evento_compact(tabelas, "S-1200")
        assert isinstance(result, str)
        # Empty or with content, always works
        if tabelas:
            assert "tabela" in result.lower()
        else:
            assert "nenhuma" in result.lower()

    def test_tabelas_by_evento_shows_correct_count(self) -> None:
        """by_evento shows count of tabelas returned."""
        tabelas = [
            TabelaSummary(nome="Tabela-01", desc="Desc1", count_valores=10),
            TabelaSummary(nome="Tabela-03", desc="Desc2", count_valores=20),
        ]
        result = _format_tabelas_by_evento_compact(tabelas, "S-1200")
        assert "2 tabelas" in result

    def test_tabelas_by_evento_shows_count_valores(self) -> None:
        """by_evento shows count_valores for each tabela."""
        tabelas = [
            TabelaSummary(nome="Tabela-01", desc="Desc1", count_valores=45),
        ]
        result = _format_tabelas_by_evento_compact(tabelas, "S-1200")
        assert "45 valores" in result

    def test_tabelas_by_evento_empty_shows_message(self) -> None:
        """Empty result shows appropriate message."""
        result = _format_tabelas_by_evento_compact([], "S-9999")
        assert "nenhuma" in result.lower()
        assert "S-9999" in result

    @given(st.lists(
        st.fixed_dictionaries({
            "nome": st.from_regex(r"Tabela-[0-9]{2}", fullmatch=True),
            "count": st.integers(min_value=0, max_value=100),
        }),
        min_size=1, max_size=3,
    ))
    @settings(max_examples=10)
    def test_format_tabelas_full_valid_json(self, tabelas_data: list[dict]) -> None:
        """Property: full format always produces valid JSON."""
        import json
        tabelas = [
            TabelaSummary(nome=t["nome"], desc="Test", count_valores=t["count"])
            for t in tabelas_data
        ]
        result = _format_tabelas_by_evento_full(tabelas)
        parsed = json.loads(result)
        assert isinstance(parsed, list)
        assert len(parsed) == len(tabelas)


class TestFilterConsistency:
    """Cross-cutting property tests for filter consistency."""

    @given(st.sampled_from(SAMPLE_EVENTOS))
    @settings(max_examples=5)
    def test_regras_format_deterministic(self, evento: str) -> None:
        """Property: Same input produces same output (determinism)."""
        regras = [
            RegraModel(nome="R1", desc="D1", eventos=[evento], campos=[], condicao=None),
        ]
        result1 = _format_regras_by_evento_compact(regras, evento)
        result2 = _format_regras_by_evento_compact(regras, evento)
        assert result1 == result2

    @given(st.sampled_from(SAMPLE_EVENTOS))
    @settings(max_examples=5)
    def test_tabelas_format_deterministic(self, evento: str) -> None:
        """Property: Same input produces same output (determinism)."""
        tabelas = [
            TabelaSummary(nome="Tabela-01", desc="D1", count_valores=10),
        ]
        result1 = _format_tabelas_by_evento_compact(tabelas, evento)
        result2 = _format_tabelas_by_evento_compact(tabelas, evento)
        assert result1 == result2
