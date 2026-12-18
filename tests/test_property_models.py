"""Property tests: JSON Round-Trip Preservation.

Task 3.3 - Property 14: model_dump_json() → parse → objeto igual ao original.
Validates: Requirements 17.4
"""

from __future__ import annotations

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st
from pydantic import ValidationError as PydanticValidationError

from especialista_esocial.models import (
    CampoXSD,
    EnumModel,
    EventoSummary,
    RegraModel,
    SearchResult,
    TipoModel,
    ValidationError,
    ValidationResult,
)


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
def campo_xsd_strategy(draw: st.DrawFn) -> CampoXSD:
    """Generate random CampoXSD."""
    return CampoXSD(
        nome=draw(st.text(min_size=1, max_size=100).filter(lambda x: x.strip())),
        tipo=draw(st.sampled_from(["G", "E", "A", "CG", "CE", "CA"])),
        ocorrencia=draw(st.text(max_size=20)),
        obrig=draw(st.sampled_from(["Sim", "Não", ""])),
        parent=draw(st.text(max_size=100)),
        desc=draw(st.text(max_size=500)),
        validacao=draw(st.text(max_size=200)),
        valores=draw(st.lists(st.fixed_dictionaries({"valor": st.text(max_size=10), "desc": st.text(max_size=50)}), max_size=3)),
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


@st.composite
def search_result_strategy(draw: st.DrawFn) -> SearchResult:
    """Generate random SearchResult."""
    return SearchResult(
        modulo=draw(st.sampled_from(["eventos", "xsd", "regras", "tabelas", "enums", "mos"])),
        ref=draw(st.text(min_size=1, max_size=50).filter(lambda x: x.strip())),
        preview=draw(st.text(max_size=200)),
        score=draw(st.floats(min_value=0.0, max_value=1.0, allow_nan=False)),
    )


@st.composite
def validation_error_strategy(draw: st.DrawFn) -> ValidationError:
    """Generate random ValidationError."""
    return ValidationError(
        line=draw(st.integers(min_value=0, max_value=10000)),
        message=draw(st.text(min_size=1, max_size=200).filter(lambda x: x.strip())),
    )


@st.composite
def validation_result_strategy(draw: st.DrawFn) -> ValidationResult:
    """Generate random ValidationResult."""
    errors = draw(st.lists(validation_error_strategy(), max_size=5))
    return ValidationResult(
        is_valid=len(errors) == 0,
        errors=errors,
    )


@st.composite
def tipo_model_strategy(draw: st.DrawFn) -> TipoModel:
    """Generate random TipoModel."""
    return TipoModel(
        nome=draw(st.text(min_size=1, max_size=100).filter(lambda x: x.strip())),
        doc=draw(st.one_of(st.none(), st.text(max_size=200))),
        base_type=draw(st.one_of(st.none(), st.text(max_size=50))),
        pattern=draw(st.one_of(st.none(), st.text(max_size=100))),
        min_length=draw(st.one_of(st.none(), st.integers(min_value=0, max_value=1000))),
        max_length=draw(st.one_of(st.none(), st.integers(min_value=0, max_value=1000))),
        length=draw(st.one_of(st.none(), st.integers(min_value=0, max_value=1000))),
        enumerations=draw(st.lists(st.fixed_dictionaries({"valor": st.text(max_size=10)}), max_size=3)),
    )


@st.composite
def enum_model_strategy(draw: st.DrawFn) -> EnumModel:
    """Generate random EnumModel."""
    return EnumModel(
        nome=draw(st.text(min_size=1, max_size=100).filter(lambda x: x.strip())),
        desc=draw(st.one_of(st.none(), st.text(max_size=200))),
        fonte=draw(st.one_of(st.none(), st.text(max_size=100))),
        valores=draw(st.lists(st.fixed_dictionaries({"valor": st.text(max_size=10), "desc": st.text(max_size=50)}), max_size=5)),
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

    @given(campo_xsd_strategy())
    @settings(max_examples=50)
    def test_campo_xsd_roundtrip(self, original: CampoXSD) -> None:
        """CampoXSD survives JSON round-trip."""
        json_str = original.model_dump_json()
        parsed = CampoXSD.model_validate_json(json_str)
        assert parsed == original

    @given(regra_model_strategy())
    @settings(max_examples=50)
    def test_regra_model_roundtrip(self, original: RegraModel) -> None:
        """RegraModel survives JSON round-trip."""
        json_str = original.model_dump_json()
        parsed = RegraModel.model_validate_json(json_str)
        assert parsed == original

    @given(search_result_strategy())
    @settings(max_examples=50)
    def test_search_result_roundtrip(self, original: SearchResult) -> None:
        """SearchResult survives JSON round-trip."""
        json_str = original.model_dump_json()
        parsed = SearchResult.model_validate_json(json_str)
        assert parsed == original

    @given(validation_result_strategy())
    @settings(max_examples=50)
    def test_validation_result_roundtrip(self, original: ValidationResult) -> None:
        """ValidationResult survives JSON round-trip."""
        json_str = original.model_dump_json()
        parsed = ValidationResult.model_validate_json(json_str)
        assert parsed == original

    @given(tipo_model_strategy())
    @settings(max_examples=50)
    def test_tipo_model_roundtrip(self, original: TipoModel) -> None:
        """TipoModel survives JSON round-trip."""
        json_str = original.model_dump_json()
        parsed = TipoModel.model_validate_json(json_str)
        assert parsed == original

    @given(enum_model_strategy())
    @settings(max_examples=50)
    def test_enum_model_roundtrip(self, original: EnumModel) -> None:
        """EnumModel survives JSON round-trip."""
        json_str = original.model_dump_json()
        parsed = EnumModel.model_validate_json(json_str)
        assert parsed == original


class TestModelImmutability:
    """Verify models are immutable (frozen)."""

    def test_evento_summary_frozen(self) -> None:
        """EventoSummary is immutable."""
        model = EventoSummary(codigo="S-1200", desc="Test", status="ativo")
        with pytest.raises(PydanticValidationError):  # frozen model
            model.codigo = "S-1210"  # type: ignore

    def test_campo_xsd_frozen(self) -> None:
        """CampoXSD is immutable."""
        model = CampoXSD(
            nome="cpfTrab",
            tipo="E",
            ocorrencia="1-1",
            obrig="Sim",
            parent="trabalhador",
            desc="CPF do trabalhador",
            validacao="",
            valores=[],
        )
        with pytest.raises(PydanticValidationError):
            model.nome = "outro"  # type: ignore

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
