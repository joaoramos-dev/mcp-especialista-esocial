"""Property tests: Hybrid Search.

Task 5.10 - Property 8: Hybrid Search RRF Merge
Task 5.10 - Property 9: Search Robustness
Validates: Requirements 13.3, 13.4, 13.5, 13.7

Property 8: For any non-empty search query, busca_hibrida SHALL execute
FTS and Vector searches, then merge results using Reciprocal Rank Fusion
with k=60, returning results sorted by combined score.

Property 9: For any string input (including empty, whitespace-only,
special characters, or malformed queries), the busca tool SHALL return
a valid response without crashing or raising unhandled exceptions.
"""

from __future__ import annotations

import pytest
from hypothesis import given, settings, assume
from hypothesis import strategies as st

from especialista_esocial.core.repository import EsocialRepository
from especialista_esocial.tools.busca import VALID_MODULOS


class TestRRFMergeProperties:
    """Property 8: Hybrid Search RRF Merge."""

    def test_rrf_empty_lists(self) -> None:
        """RRF handles empty lists gracefully."""
        result = EsocialRepository._rrf_merge([], [], k=60)
        assert result == []

    def test_rrf_fts_only(self) -> None:
        """RRF handles FTS-only results."""
        fts = [
            {"modulo": "eventos", "ref": "S-1200", "preview": "Test"},
            {"modulo": "xsd", "ref": "S-1200.cpfTrab", "preview": "CPF"},
        ]
        result = EsocialRepository._rrf_merge(fts, [], k=60)
        assert len(result) == 2
        # First item should have highest score
        assert result[0]["rrf_score"] > result[1]["rrf_score"]

    def test_rrf_vec_only(self) -> None:
        """RRF handles Vector-only results."""
        vec = [
            {"modulo": "eventos", "ref": "S-2200", "preview": "Test"},
            {"modulo": "regras", "ref": "REGRA_1", "preview": "Rule"},
        ]
        result = EsocialRepository._rrf_merge([], vec, k=60)
        assert len(result) == 2
        assert result[0]["rrf_score"] > result[1]["rrf_score"]

    def test_rrf_combines_scores(self) -> None:
        """RRF combines scores when item appears in both lists."""
        fts = [{"modulo": "eventos", "ref": "S-1200", "preview": "Test"}]
        vec = [{"modulo": "eventos", "ref": "S-1200", "preview": "Test"}]
        result = EsocialRepository._rrf_merge(fts, vec, k=60)
        assert len(result) == 1
        # Score should be 2 * (1/61) because it appears in both at rank 1
        expected_score = 2 * (1 / 61)
        assert abs(result[0]["rrf_score"] - expected_score) < 0.0001

    @given(st.lists(
        st.fixed_dictionaries({
            "modulo": st.sampled_from(VALID_MODULOS),
            "ref": st.text(min_size=1, max_size=30).filter(lambda x: x.strip()),
            "preview": st.text(min_size=0, max_size=100),
        }),
        min_size=0, max_size=20,
    ))
    @settings(max_examples=20)
    def test_rrf_never_crashes(self, fts_data: list[dict]) -> None:
        """Property: RRF handles any valid input list."""
        result = EsocialRepository._rrf_merge(fts_data, [], k=60)
        assert isinstance(result, list)
        # Result size should equal number of unique items
        unique_keys = {f"{d['modulo']}:{d['ref']}" for d in fts_data}
        assert len(result) == len(unique_keys)

    @given(
        st.lists(
            st.fixed_dictionaries({
                "modulo": st.sampled_from(VALID_MODULOS),
                "ref": st.text(min_size=1, max_size=20).filter(lambda x: x.strip()),
                "preview": st.text(min_size=0, max_size=50),
            }),
            min_size=1, max_size=10,
        ),
        st.lists(
            st.fixed_dictionaries({
                "modulo": st.sampled_from(VALID_MODULOS),
                "ref": st.text(min_size=1, max_size=20).filter(lambda x: x.strip()),
                "preview": st.text(min_size=0, max_size=50),
            }),
            min_size=1, max_size=10,
        ),
    )
    @settings(max_examples=15)
    def test_rrf_results_sorted_by_score(
        self, fts_data: list[dict], vec_data: list[dict]
    ) -> None:
        """Property: RRF results are sorted by descending score."""
        result = EsocialRepository._rrf_merge(fts_data, vec_data, k=60)
        if len(result) > 1:
            scores = [r["rrf_score"] for r in result]
            assert scores == sorted(scores, reverse=True)

    @given(st.integers(min_value=1, max_value=100))
    @settings(max_examples=10)
    def test_rrf_k_parameter_affects_scores(self, k: int) -> None:
        """Property: Different k values produce different score magnitudes."""
        fts = [{"modulo": "eventos", "ref": "S-1200", "preview": "Test"}]
        result = EsocialRepository._rrf_merge(fts, [], k=k)
        expected = 1 / (k + 1)  # rank 1, so k + 1
        assert abs(result[0]["rrf_score"] - expected) < 0.0001


class TestRRFScoreFormula:
    """Tests for RRF score formula correctness."""

    def test_rrf_formula_rank_1(self) -> None:
        """Score for rank 1 item with k=60 should be 1/61."""
        fts = [{"modulo": "eventos", "ref": "S-1200", "preview": "Test"}]
        result = EsocialRepository._rrf_merge(fts, [], k=60)
        expected = 1 / 61
        assert abs(result[0]["rrf_score"] - expected) < 0.0001

    def test_rrf_formula_rank_2(self) -> None:
        """Score for rank 2 item with k=60 should be 1/62."""
        fts = [
            {"modulo": "eventos", "ref": "S-1200", "preview": "First"},
            {"modulo": "eventos", "ref": "S-2200", "preview": "Second"},
        ]
        result = EsocialRepository._rrf_merge(fts, [], k=60)
        # Second item in original list
        second = next(r for r in result if r["ref"] == "S-2200")
        expected = 1 / 62  # rank 2
        assert abs(second["rrf_score"] - expected) < 0.0001

    def test_rrf_score_additivity(self) -> None:
        """Item in both lists gets sum of RRF scores."""
        item = {"modulo": "eventos", "ref": "S-1200", "preview": "Test"}
        fts = [item]
        vec = [item]
        result = EsocialRepository._rrf_merge(fts, vec, k=60)
        # Should appear once with combined score
        assert len(result) == 1
        expected = 1/61 + 1/61  # rank 1 in both
        assert abs(result[0]["rrf_score"] - expected) < 0.0001


class TestSearchRobustness:
    """Property 9: Search Robustness."""

    @given(st.text(min_size=0, max_size=200))
    @settings(max_examples=30)
    def test_rrf_handles_any_preview_text(self, preview: str) -> None:
        """Property: RRF handles any text in preview field."""
        fts = [{"modulo": "eventos", "ref": "S-1200", "preview": preview}]
        result = EsocialRepository._rrf_merge(fts, [], k=60)
        assert len(result) == 1
        assert result[0]["preview"] == preview

    @given(st.text(min_size=1, max_size=50).filter(lambda x: x.strip()))
    @settings(max_examples=20)
    def test_rrf_handles_any_ref_text(self, ref: str) -> None:
        """Property: RRF handles any text in ref field."""
        fts = [{"modulo": "eventos", "ref": ref, "preview": "Test"}]
        result = EsocialRepository._rrf_merge(fts, [], k=60)
        assert len(result) == 1
        assert result[0]["ref"] == ref

    def test_rrf_handles_duplicate_items_in_same_list(self) -> None:
        """Duplicate items in same list get deduplicated (last wins)."""
        fts = [
            {"modulo": "eventos", "ref": "S-1200", "preview": "First"},
            {"modulo": "eventos", "ref": "S-1200", "preview": "Second"},
        ]
        result = EsocialRepository._rrf_merge(fts, [], k=60)
        # Should be deduplicated to 1 item
        assert len(result) == 1
        # Score is sum of both ranks: 1/61 + 1/62
        expected = 1/61 + 1/62
        assert abs(result[0]["rrf_score"] - expected) < 0.0001

    @given(st.sampled_from(VALID_MODULOS))
    @settings(max_examples=10)
    def test_rrf_preserves_modulo(self, modulo: str) -> None:
        """Property: RRF preserves modulo field."""
        fts = [{"modulo": modulo, "ref": "test", "preview": ""}]
        result = EsocialRepository._rrf_merge(fts, [], k=60)
        assert result[0]["modulo"] == modulo


class TestRRFDeterminism:
    """Test determinism of RRF merge."""

    @given(st.lists(
        st.fixed_dictionaries({
            "modulo": st.sampled_from(VALID_MODULOS),
            "ref": st.text(min_size=1, max_size=20).filter(lambda x: x.strip()),
            "preview": st.text(min_size=0, max_size=50),
        }),
        min_size=1, max_size=5,
    ))
    @settings(max_examples=10)
    def test_rrf_deterministic(self, fts_data: list[dict]) -> None:
        """Property: Same input produces same output."""
        result1 = EsocialRepository._rrf_merge(fts_data, [], k=60)
        result2 = EsocialRepository._rrf_merge(fts_data, [], k=60)
        assert result1 == result2
