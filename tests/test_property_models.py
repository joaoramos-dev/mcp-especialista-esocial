"""Property tests: JSON Round-Trip Preservation.

Task 3.3 - Property 14: model_dump_json() → parse → objeto igual ao original.
Validates: Requirements 17.4
"""

from __future__ import annotations

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st
from pydantic import ValidationError as PydanticValidationError

from especialista_esocial.models import EventoSummary, RegraModel


# Strategies for generating test data
@st.composite
def evento_summary_strategy(draw: st.DrawFn) -> EventoSummary:
    """Generate random EventoSummary."""
    return EventoSummary(
        codigo=draw(st.text(min_size=1, max_size=10).filter(lambda x: x.strip())),
        desc=draw(st.text(max_size=200)),
        status=draw(st.text(max_size=50)),
    )


@st.composite
def regra_model_strategy(draw: st.DrawFn) -> RegraModel:
    """Generate random RegraModel."""
    return RegraModel(
        nome=draw(st.text(min_size=1, max_size=100).filter(lambda x: x.strip())),
        desc=draw(st.text(max_size=500)),
        eventos=draw(st.lists(st.text(min_size=1, max_size=10), max_size=5)),
        campos=draw(st.lists(st.text(max_size=50), max_size=5)),
        condicao=draw(st.one_of(st.none(), st.text(max_size=200))),
    )


class TestJSONRoundTrip:
    """Property 14: JSON Round-Trip Preservation."""

    @given(evento_summary_strategy())
    @settings(max_examples=50)
    def test_evento_summary_roundtrip(self, original: EventoSummary) -> None:
        """EventoSummary survives JSON round-trip."""
        json_str = original.model_dump_json()
        parsed = EventoSummary.model_validate_json(json_str)
        assert parsed == original


    @given(regra_model_strategy())
    @settings(max_examples=50)
    def test_regra_model_roundtrip(self, original: RegraModel) -> None:
        """RegraModel survives JSON round-trip."""
        json_str = original.model_dump_json()
        parsed = RegraModel.model_validate_json(json_str)
        assert parsed == original






class TestModelImmutability:
    """Verify models are immutable (frozen)."""

    def test_evento_summary_frozen(self) -> None:
        """EventoSummary is immutable."""
        model = EventoSummary(codigo="S-1200", desc="Test", status="ativo")
        with pytest.raises(PydanticValidationError):  # frozen model
            model.codigo = "S-1210"  # type: ignore

    def test_regra_model_frozen(self) -> None:
        """RegraModel is immutable."""
        model = RegraModel(
            nome="REGRA_TESTE",
            desc="Descrição teste",
            eventos=["S-1200"],
            campos=["campo1"],
            condicao=None,
        )
        with pytest.raises(PydanticValidationError):
            model.nome = "OUTRA_REGRA"  # type: ignore
