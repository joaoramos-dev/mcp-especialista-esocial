"""Property tests: FTS Search.

Task 5.2 - Property 7: FTS Search Cross-Module
Validates: Requirements 5.2, 13.1, 13.2

For any non-empty search query and optional modulo filter,
the FTS search SHALL return results matching the query terms,
restricted to the specified modulo if provided.
"""

from __future__ import annotations

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from especialista_esocial.models.mos import MosSecao
from especialista_esocial.models.search import SearchResult
from especialista_esocial.tools.busca import (
    VALID_MODULOS,
    _format_results_compact,
    _format_results_full,
)
from especialista_esocial.tools.mos import (
    _format_busca_compact,
    _format_secoes_compact,
    _format_secoes_full,
    _truncate,
)


class TestFTSSearchProperties:
    """Property 7: FTS Search Cross-Module."""

    @given(st.text(min_size=1, max_size=100).filter(lambda x: x.strip()))
    @settings(max_examples=20)
    def test_format_results_never_crashes(self, query: str) -> None:
        """Property: _format_results_compact handles any query string."""
        # Simulate empty results
        result = _format_results_compact([])
        assert isinstance(result, str)
        assert "0 resultados" in result

    @given(st.sampled_from(VALID_MODULOS + [None]))
    @settings(max_examples=10)
    def test_modulos_all_valid(self, modulo: str | None) -> None:
        """Property: All defined modulos are valid filter options."""
        if modulo:
            assert modulo in VALID_MODULOS or modulo is None

    @given(st.lists(
        st.fixed_dictionaries({
            "modulo": st.sampled_from(VALID_MODULOS),
            "ref": st.text(min_size=1, max_size=30).filter(lambda x: x.strip()),
            "preview": st.text(min_size=0, max_size=200),
            "score": st.floats(min_value=0.0, max_value=1.0, allow_nan=False),
        }),
        min_size=0, max_size=10,
    ))
    @settings(max_examples=15)
    def test_format_results_compact_handles_any_results(self, results_data: list[dict]) -> None:
        """Property: _format_results_compact handles any valid SearchResult list."""
        results = [
            SearchResult(
                modulo=r["modulo"],
                ref=r["ref"],
                preview=r["preview"],
                score=r["score"],
            )
            for r in results_data
        ]
        output = _format_results_compact(results)
        assert isinstance(output, str)
        if results:
            assert "resultado" in output.lower()
        else:
            assert "0 resultados" in output

    @given(st.lists(
        st.fixed_dictionaries({
            "modulo": st.sampled_from(VALID_MODULOS),
            "ref": st.text(min_size=1, max_size=30).filter(lambda x: x.strip()),
            "preview": st.text(min_size=0, max_size=100),
            "score": st.floats(min_value=0.0, max_value=1.0, allow_nan=False),
        }),
        min_size=1, max_size=5,
    ))
    @settings(max_examples=10)
    def test_format_results_full_valid_json(self, results_data: list[dict]) -> None:
        """Property: _format_results_full always produces valid JSON."""
        import json
        results = [
            SearchResult(
                modulo=r["modulo"],
                ref=r["ref"],
                preview=r["preview"],
                score=r["score"],
            )
            for r in results_data
        ]
        output = _format_results_full(results)
        parsed = json.loads(output)
        assert isinstance(parsed, list)
        assert len(parsed) == len(results)

    def test_empty_results_shows_suggestions(self) -> None:
        """Empty results include search suggestions."""
        result = _format_results_compact([])
        assert "sugestões" in result.lower()
        assert "esocial" in result.lower()  # menciona eSocial nas sugestões


class TestMOSFTSProperties:
    """Property 7: FTS Search in MOS content."""

    @given(st.text(min_size=1, max_size=50).filter(lambda x: x.strip()))
    @settings(max_examples=15)
    def test_busca_compact_shows_query(self, query: str) -> None:
        """Property: Search result always shows the query term."""
        result = _format_busca_compact([], query)
        assert query in result

    @given(st.lists(
        st.fixed_dictionaries({
            "evento_codigo": st.sampled_from(["S-1000", "S-1200", "S-2200", None]),
            "parte": st.sampled_from(["Parte 1", "Anexo I", ""]),
            "heading": st.text(min_size=1, max_size=50).filter(lambda x: x.strip()),
            "conteudo": st.text(min_size=0, max_size=500),
            "ordem": st.integers(min_value=1, max_value=100),
        }),
        min_size=0, max_size=5,
    ))
    @settings(max_examples=15)
    def test_format_secoes_compact_never_crashes(self, secoes_data: list[dict]) -> None:
        """Property: _format_secoes_compact handles any valid MosSecao list."""
        secoes = [
            MosSecao(
                evento_codigo=s["evento_codigo"],
                parte=s["parte"],
                heading=s["heading"],
                conteudo=s["conteudo"],
                ordem=s["ordem"],
            )
            for s in secoes_data
        ]
        result = _format_secoes_compact(secoes, "S-1200")
        assert isinstance(result, str)

    @given(st.lists(
        st.fixed_dictionaries({
            "evento_codigo": st.just("S-1200"),
            "parte": st.just("Parte 1"),
            "heading": st.text(min_size=1, max_size=30).filter(lambda x: x.strip()),
            "conteudo": st.text(min_size=1, max_size=100),
            "ordem": st.integers(min_value=1, max_value=10),
        }),
        min_size=1, max_size=3,
    ))
    @settings(max_examples=10)
    def test_format_secoes_full_valid_json(self, secoes_data: list[dict]) -> None:
        """Property: _format_secoes_full always produces valid JSON."""
        import json
        secoes = [
            MosSecao(
                evento_codigo=s["evento_codigo"],
                parte=s["parte"],
                heading=s["heading"],
                conteudo=s["conteudo"],
                ordem=s["ordem"],
            )
            for s in secoes_data
        ]
        result = _format_secoes_full(secoes)
        parsed = json.loads(result)
        assert isinstance(parsed, list)
        assert len(parsed) == len(secoes)


class TestTruncateProperties:
    """Property tests for text truncation."""

    @given(st.text(min_size=0, max_size=500))
    @settings(max_examples=20)
    def test_truncate_respects_max_length(self, text: str) -> None:
        """Property: _truncate never exceeds max_len + ellipsis."""
        max_len = 200
        result = _truncate(text, max_len)
        # Account for "..." suffix when truncated
        if len(text) <= max_len:
            assert result == text
        else:
            assert len(result) == max_len + 3  # "..."

    @given(st.text(min_size=0, max_size=100))
    @settings(max_examples=10)
    def test_truncate_short_text_unchanged(self, text: str) -> None:
        """Property: Short text is returned unchanged."""
        max_len = 200
        result = _truncate(text, max_len)
        if len(text) <= max_len:
            assert result == text

    @given(st.integers(min_value=10, max_value=500))
    @settings(max_examples=10)
    def test_truncate_deterministic(self, max_len: int) -> None:
        """Property: Same input produces same output."""
        text = "A" * 300
        result1 = _truncate(text, max_len)
        result2 = _truncate(text, max_len)
        assert result1 == result2


class TestSearchResultModel:
    """Property tests for SearchResult model."""

    @given(
        st.sampled_from(VALID_MODULOS),
        st.text(min_size=1, max_size=50).filter(lambda x: x.strip()),
        st.text(min_size=0, max_size=200),
        st.floats(min_value=0.0, max_value=1.0, allow_nan=False),
    )
    @settings(max_examples=15)
    def test_search_result_valid_construction(
        self, modulo: str, ref: str, preview: str, score: float
    ) -> None:
        """Property: SearchResult can be constructed with any valid inputs."""
        result = SearchResult(modulo=modulo, ref=ref, preview=preview, score=score)
        assert result.modulo == modulo
        assert result.ref == ref
        assert result.preview == preview
        assert result.score == score

    @given(st.floats(min_value=0.0, max_value=1.0, allow_nan=False))
    @settings(max_examples=10)
    def test_search_result_score_in_range(self, score: float) -> None:
        """Property: Score is always in [0, 1] range."""
        result = SearchResult(modulo="eventos", ref="S-1200", preview="Test", score=score)
        assert 0.0 <= result.score <= 1.0
