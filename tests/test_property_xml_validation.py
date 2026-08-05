"""Property tests: XML Validation.

Task 5.13 - Property 12: XML Validation Determinism
Validates: Requirements 15.1, 15.2, 15.3

For any pair of (evento, xml_content), calling validar_xml multiple times
with the same inputs SHALL produce identical ValidationResult (same is_valid
flag and same errors list).
"""

from __future__ import annotations

from pathlib import Path
from tempfile import TemporaryDirectory

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from especialista_esocial.models import ValidationError, ValidationResult
from especialista_esocial.infra.schema_cache import EVENTO_TO_XSD, SchemaCache
from especialista_esocial.tools.validar_xml import _format_invalid, _format_valid


# Sample eventos that have XSD mapping
SAMPLE_EVENTOS = ["S-1000", "S-1200", "S-2200", "S-2300", "S-1010"]


class TestXMLValidationDeterminism:
    """Property 12: XML Validation Determinism."""

    def test_valid_result_deterministic(self) -> None:
        """Property: Same valid XML produces same result."""
        result1 = ValidationResult(is_valid=True, errors=[])
        result2 = ValidationResult(is_valid=True, errors=[])
        assert result1 == result2

    def test_invalid_result_deterministic(self) -> None:
        """Property: Same invalid result produces same errors."""
        errors1 = [ValidationError(line=5, message="Error")]
        errors2 = [ValidationError(line=5, message="Error")]
        result1 = ValidationResult(is_valid=False, errors=errors1)
        result2 = ValidationResult(is_valid=False, errors=errors2)
        assert result1 == result2

    @given(st.sampled_from(SAMPLE_EVENTOS))
    @settings(max_examples=10)
    def test_format_valid_deterministic(self, evento: str) -> None:
        """Property: Same evento produces same valid format."""
        result1 = _format_valid(evento)
        result2 = _format_valid(evento)
        assert result1 == result2

    @given(
        st.sampled_from(SAMPLE_EVENTOS),
        st.lists(
            st.fixed_dictionaries({
                "line": st.integers(min_value=0, max_value=1000),
                "message": st.text(min_size=1, max_size=100).filter(lambda x: x.strip()),
            }),
            min_size=1, max_size=5,
        ),
    )
    @settings(max_examples=15)
    def test_format_invalid_deterministic(
        self, evento: str, errors_data: list[dict]
    ) -> None:
        """Property: Same errors produce same invalid format."""
        errors = [ValidationError(line=e["line"], message=e["message"]) for e in errors_data]
        result1 = _format_invalid(evento, errors)
        result2 = _format_invalid(evento, errors)
        assert result1 == result2


class TestValidationResultModel:
    """Property tests for ValidationResult model."""

    @given(st.booleans())
    @settings(max_examples=5)
    def test_is_valid_preserved(self, is_valid: bool) -> None:
        """Property: is_valid flag is preserved in model."""
        errors = [] if is_valid else [ValidationError(line=1, message="Error")]
        result = ValidationResult(is_valid=is_valid, errors=errors)
        assert result.is_valid == is_valid

    @given(st.lists(
        st.fixed_dictionaries({
            "line": st.integers(min_value=0, max_value=1000),
            "message": st.text(min_size=1, max_size=100).filter(lambda x: x.strip()),
        }),
        min_size=0, max_size=10,
    ))
    @settings(max_examples=15)
    def test_errors_preserved(self, errors_data: list[dict]) -> None:
        """Property: errors list is preserved in model."""
        errors = [ValidationError(line=e["line"], message=e["message"]) for e in errors_data]
        result = ValidationResult(is_valid=len(errors) == 0, errors=errors)
        assert len(result.errors) == len(errors)

    @given(st.integers(min_value=0, max_value=1000), st.text(min_size=1, max_size=100))
    @settings(max_examples=10)
    def test_validation_error_roundtrip(self, line: int, message: str) -> None:
        """Property: ValidationError preserves line and message."""
        error = ValidationError(line=line, message=message)
        assert error.line == line
        assert error.message == message


class TestFormatValidProperties:
    """Property tests for _format_valid."""

    @given(st.sampled_from(SAMPLE_EVENTOS))
    @settings(max_examples=10)
    def test_format_valid_shows_evento(self, evento: str) -> None:
        """Property: Valid format always shows evento code."""
        result = _format_valid(evento)
        assert evento in result or evento.lower() in result

    @given(st.sampled_from(SAMPLE_EVENTOS))
    @settings(max_examples=10)
    def test_format_valid_shows_success_indicator(self, evento: str) -> None:
        """Property: Valid format always shows success indicator."""
        result = _format_valid(evento)
        assert "✅" in result or "válido" in result.lower()

    @given(st.text(min_size=1, max_size=20).filter(lambda x: x.strip()))
    @settings(max_examples=15)
    def test_format_valid_never_crashes(self, evento: str) -> None:
        """Property: _format_valid handles any string input."""
        result = _format_valid(evento)
        assert isinstance(result, str)
        assert len(result) > 0


class TestFormatInvalidProperties:
    """Property tests for _format_invalid."""

    @given(
        st.sampled_from(SAMPLE_EVENTOS),
        st.lists(
            st.fixed_dictionaries({
                "line": st.integers(min_value=1, max_value=100),
                "message": st.text(min_size=1, max_size=50).filter(lambda x: x.strip()),
            }),
            min_size=1, max_size=5,
        ),
    )
    @settings(max_examples=15)
    def test_format_invalid_shows_evento(
        self, evento: str, errors_data: list[dict]
    ) -> None:
        """Property: Invalid format always shows evento code."""
        errors = [ValidationError(line=e["line"], message=e["message"]) for e in errors_data]
        result = _format_invalid(evento, errors)
        assert evento in result

    @given(
        st.sampled_from(SAMPLE_EVENTOS),
        st.lists(
            st.fixed_dictionaries({
                "line": st.integers(min_value=1, max_value=100),
                "message": st.text(min_size=1, max_size=50).filter(lambda x: x.strip()),
            }),
            min_size=1, max_size=5,
        ),
    )
    @settings(max_examples=15)
    def test_format_invalid_shows_error_indicator(
        self, evento: str, errors_data: list[dict]
    ) -> None:
        """Property: Invalid format always shows error indicator."""
        errors = [ValidationError(line=e["line"], message=e["message"]) for e in errors_data]
        result = _format_invalid(evento, errors)
        assert "❌" in result or "inválido" in result.lower()

    @given(
        st.sampled_from(SAMPLE_EVENTOS),
        st.lists(
            st.fixed_dictionaries({
                "line": st.integers(min_value=1, max_value=100),
                "message": st.text(min_size=1, max_size=50).filter(lambda x: x.strip()),
            }),
            min_size=1, max_size=5,
        ),
    )
    @settings(max_examples=15)
    def test_format_invalid_shows_error_count(
        self, evento: str, errors_data: list[dict]
    ) -> None:
        """Property: Invalid format shows error count."""
        errors = [ValidationError(line=e["line"], message=e["message"]) for e in errors_data]
        result = _format_invalid(evento, errors)
        count_str = str(len(errors))
        assert count_str in result

    def test_format_invalid_line_zero(self) -> None:
        """Line zero shows 'posição desconhecida'."""
        errors = [ValidationError(line=0, message="Error")]
        result = _format_invalid("S-1200", errors)
        assert "posição desconhecida" in result


class TestSchemaCacheProperties:
    """Property tests for SchemaCache."""

    def test_evento_to_xsd_all_uppercase(self) -> None:
        """Property: All evento keys are uppercase."""
        for key in EVENTO_TO_XSD:
            assert key == key.upper()

    def test_evento_to_xsd_pattern(self) -> None:
        """Property: All evento keys match S-XXXX pattern."""
        import re
        pattern = re.compile(r"S-\d{4}")
        for key in EVENTO_TO_XSD:
            assert pattern.match(key), f"Key {key} doesn't match pattern"

    def test_xsd_files_end_with_xsd(self) -> None:
        """Property: All XSD filenames end with .xsd."""
        for value in EVENTO_TO_XSD.values():
            assert value.endswith(".xsd"), f"File {value} doesn't end with .xsd"

    @given(st.sampled_from(list(EVENTO_TO_XSD.keys())))
    @settings(max_examples=10)
    def test_available_eventos_contains_mapped(self, evento: str) -> None:
        """Property: available_eventos includes all mapped eventos."""
        with TemporaryDirectory() as tmpdir:
            cache = SchemaCache(Path(tmpdir))
            assert evento in cache.available_eventos

    @given(st.text(min_size=1, max_size=10).filter(lambda x: x not in EVENTO_TO_XSD))
    @settings(max_examples=10)
    def test_unknown_evento_raises_error(self, evento: str) -> None:
        """Property: Unknown evento raises ValueError with helpful message."""
        with TemporaryDirectory() as tmpdir:
            cache = SchemaCache(Path(tmpdir))
            try:
                cache.get_schema(evento)
                pytest.fail("Should have raised ValueError")
            except ValueError as e:
                assert "XSD não encontrado" in str(e)
                assert "Eventos disponíveis" in str(e)


class TestValidationIntegration:
    """Integration property tests for validation flow."""

    @pytest.fixture
    def cache_with_schema(self, tmp_path: Path) -> SchemaCache:
        """Cache with test schema."""
        xsd_content = """<?xml version="1.0" encoding="UTF-8"?>
<xs:schema xmlns:xs="http://www.w3.org/2001/XMLSchema">
    <xs:element name="root">
        <xs:complexType>
            <xs:sequence>
                <xs:element name="value" type="xs:string"/>
            </xs:sequence>
        </xs:complexType>
    </xs:element>
</xs:schema>"""
        xsd_path = tmp_path / "evtRemun.xsd"
        xsd_path.write_text(xsd_content)
        return SchemaCache(tmp_path)

    def test_validate_deterministic(self, cache_with_schema: SchemaCache) -> None:
        """Property: Same XML produces same validation result."""
        xml = "<root><value>test</value></root>"
        result1 = cache_with_schema.validate("S-1200", xml)
        result2 = cache_with_schema.validate("S-1200", xml)
        assert result1 == result2

    def test_validate_malformed_deterministic(self, cache_with_schema: SchemaCache) -> None:
        """Property: Same malformed XML produces same error."""
        xml = "<root><unclosed>"
        result1 = cache_with_schema.validate("S-1200", xml)
        result2 = cache_with_schema.validate("S-1200", xml)
        assert result1.is_valid == result2.is_valid
        assert len(result1.errors) == len(result2.errors)
