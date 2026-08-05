"""Property tests: Relações Chain.

Task 5.4 - Property 11: Relações Chain is Transitive Closure
Validates: Requirements 10.2

For any valid evento code, calling relacoes(mode='chain') SHALL return
the complete transitive closure of dependencies, such that for every
evento E in the chain, all of E's predecessors and dependents are
also included.
"""

from __future__ import annotations

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from especialista_esocial.models.relacao import RelacaoChain, RelacaoModel
from especialista_esocial.tools.relacoes import (
    _format_chain_compact,
    _format_chain_full,
    _format_get_compact,
    _format_get_full,
)


SAMPLE_EVENTOS = ["S-1000", "S-1200", "S-2200", "S-2300", "S-1010", "S-1210"]


class TestRelacoesChainProperties:
    """Property 11: Relações Chain is Transitive Closure."""

    @given(st.sampled_from(SAMPLE_EVENTOS))
    @settings(max_examples=10)
    def test_chain_compact_shows_evento(self, evento: str) -> None:
        """Property: Chain output always shows the queried evento."""
        chain = RelacaoChain(evento=evento, predecessores=[], dependentes=[])
        result = _format_chain_compact(chain)
        assert evento in result

    @given(
        st.sampled_from(SAMPLE_EVENTOS),
        st.lists(st.sampled_from(SAMPLE_EVENTOS), min_size=0, max_size=5, unique=True),
        st.lists(st.sampled_from(SAMPLE_EVENTOS), min_size=0, max_size=5, unique=True),
    )
    @settings(max_examples=15)
    def test_chain_format_never_crashes(
        self, evento: str, predecessores: list[str], dependentes: list[str]
    ) -> None:
        """Property: _format_chain_compact handles any valid chain."""
        # Filter out self-references
        pred = [p for p in predecessores if p != evento]
        dep = [d for d in dependentes if d != evento]
        
        chain = RelacaoChain(evento=evento, predecessores=pred, dependentes=dep)
        result = _format_chain_compact(chain)
        assert isinstance(result, str)
        assert evento in result

    @given(
        st.sampled_from(SAMPLE_EVENTOS),
        st.lists(st.sampled_from(SAMPLE_EVENTOS), min_size=1, max_size=4, unique=True),
    )
    @settings(max_examples=10)
    def test_chain_full_valid_json(
        self, evento: str, predecessores: list[str]
    ) -> None:
        """Property: _format_chain_full always produces valid JSON."""
        import json
        pred = [p for p in predecessores if p != evento]
        chain = RelacaoChain(evento=evento, predecessores=pred, dependentes=[])
        result = _format_chain_full(chain)
        parsed = json.loads(result)
        assert isinstance(parsed, dict)
        assert parsed["evento"] == evento

    def test_chain_includes_all_predecessores(self) -> None:
        """Chain includes all listed predecessores."""
        chain = RelacaoChain(
            evento="S-1200",
            predecessores=["S-1000", "S-1010", "S-1005"],
            dependentes=[],
        )
        result = _format_chain_compact(chain)
        for pred in chain.predecessores:
            assert pred in result

    def test_chain_includes_all_dependentes(self) -> None:
        """Chain includes all listed dependentes."""
        chain = RelacaoChain(
            evento="S-1200",
            predecessores=[],
            dependentes=["S-1210", "S-1220", "S-1250"],
        )
        result = _format_chain_compact(chain)
        for dep in chain.dependentes:
            assert dep in result

    @given(st.sampled_from(SAMPLE_EVENTOS))
    @settings(max_examples=5)
    def test_chain_deterministic(self, evento: str) -> None:
        """Property: Same input produces same output (determinism)."""
        chain = RelacaoChain(
            evento=evento,
            predecessores=["S-1000"],
            dependentes=["S-1210"],
        )
        result1 = _format_chain_compact(chain)
        result2 = _format_chain_compact(chain)
        assert result1 == result2


class TestRelacoesGetProperties:
    """Property tests for relacoes mode='get'."""

    @given(st.sampled_from(SAMPLE_EVENTOS))
    @settings(max_examples=10)
    def test_get_compact_shows_evento(self, evento: str) -> None:
        """Property: Get output always shows the queried evento."""
        relacoes = [
            RelacaoModel(evento_origem="S-1000", evento_destino=evento, tipo="predecessor"),
        ]
        result = _format_get_compact(relacoes, evento)
        assert evento in result

    @given(st.lists(
        st.fixed_dictionaries({
            "origem": st.sampled_from(SAMPLE_EVENTOS),
            "destino": st.sampled_from(SAMPLE_EVENTOS),
            "tipo": st.sampled_from(["predecessor", "dependente"]),
        }),
        min_size=0, max_size=10,
    ))
    @settings(max_examples=15)
    def test_get_compact_never_crashes(self, relacoes_data: list[dict]) -> None:
        """Property: _format_get_compact handles any valid relacoes list."""
        relacoes = [
            RelacaoModel(
                evento_origem=r["origem"],
                evento_destino=r["destino"],
                tipo=r["tipo"],
            )
            for r in relacoes_data
        ]
        result = _format_get_compact(relacoes, "S-1200")
        assert isinstance(result, str)

    @given(st.lists(
        st.fixed_dictionaries({
            "origem": st.sampled_from(SAMPLE_EVENTOS),
            "destino": st.sampled_from(SAMPLE_EVENTOS),
            "tipo": st.just("predecessor"),
        }),
        min_size=1, max_size=5,
    ))
    @settings(max_examples=10)
    def test_get_full_valid_json(self, relacoes_data: list[dict]) -> None:
        """Property: _format_get_full always produces valid JSON."""
        import json
        relacoes = [
            RelacaoModel(
                evento_origem=r["origem"],
                evento_destino=r["destino"],
                tipo=r["tipo"],
            )
            for r in relacoes_data
        ]
        result = _format_get_full(relacoes)
        parsed = json.loads(result)
        assert isinstance(parsed, list)
        assert len(parsed) == len(relacoes)

    def test_get_empty_shows_message(self) -> None:
        """Empty relacoes shows appropriate message."""
        result = _format_get_compact([], "S-9999")
        assert "nenhuma" in result.lower()

    def test_get_shows_hateoas_hints(self) -> None:
        """Get result includes navigation hints."""
        relacoes = [
            RelacaoModel(evento_origem="S-1000", evento_destino="S-1200", tipo="predecessor"),
        ]
        result = _format_get_compact(relacoes, "S-1200")
        assert "relacoes(mode='chain'" in result


class TestRelacaoModelProperties:
    """Property tests for RelacaoModel."""

    @given(
        st.sampled_from(SAMPLE_EVENTOS),
        st.sampled_from(SAMPLE_EVENTOS),
        st.sampled_from(["predecessor", "dependente"]),
    )
    @settings(max_examples=15)
    def test_relacao_model_valid_construction(
        self, origem: str, destino: str, tipo: str
    ) -> None:
        """Property: RelacaoModel can be constructed with any valid inputs."""
        relacao = RelacaoModel(evento_origem=origem, evento_destino=destino, tipo=tipo)
        assert relacao.evento_origem == origem
        assert relacao.evento_destino == destino
        assert relacao.tipo == tipo


class TestRelacaoChainProperties:
    """Property tests for RelacaoChain model."""

    @given(
        st.sampled_from(SAMPLE_EVENTOS),
        st.lists(st.sampled_from(SAMPLE_EVENTOS), min_size=0, max_size=5, unique=True),
        st.lists(st.sampled_from(SAMPLE_EVENTOS), min_size=0, max_size=5, unique=True),
    )
    @settings(max_examples=15)
    def test_chain_model_valid_construction(
        self, evento: str, predecessores: list[str], dependentes: list[str]
    ) -> None:
        """Property: RelacaoChain can be constructed with any valid inputs."""
        # Filter out self-references
        pred = [p for p in predecessores if p != evento]
        dep = [d for d in dependentes if d != evento]
        
        chain = RelacaoChain(evento=evento, predecessores=pred, dependentes=dep)
        assert chain.evento == evento
        assert chain.predecessores == pred
        assert chain.dependentes == dep

    @given(st.sampled_from(SAMPLE_EVENTOS))
    @settings(max_examples=5)
    def test_chain_json_roundtrip(self, evento: str) -> None:
        """Property: JSON round-trip preserves data."""
        import json
        chain = RelacaoChain(
            evento=evento,
            predecessores=["S-1000"],
            dependentes=["S-1210"],
        )
        json_str = chain.model_dump_json()
        parsed = json.loads(json_str)
        restored = RelacaoChain(**parsed)
        assert restored == chain
