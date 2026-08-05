"""Tests for how_to_use tool.

Req 1.1: sem params → lista tools
Req 1.2: tool válido → doc completa
Req 1.3: tool inválido → erro com lista válidas
Req 1.4: HATEOAS hints
"""

import pytest

from especialista_esocial.tools.how_to_use import (
    TOOLS,
    VALID_TOOLS,
    _format_invalid_tool,
    _format_tool_doc,
    _format_tool_list,
)


class TestFormatToolList:
    """Req 1.1: Lista de tools."""

    def test_contains_all_tools(self) -> None:
        result = _format_tool_list()
        for tool_name in VALID_TOOLS:
            assert tool_name in result

    def test_contains_descriptions(self) -> None:
        result = _format_tool_list()
        for doc in TOOLS.values():
            assert doc.desc in result

    def test_contains_hateoas_hint(self) -> None:
        result = _format_tool_list()
        assert "how_to_use(tool=" in result


class TestFormatToolDoc:
    """Req 1.2: Documentação completa de tool."""

    @pytest.mark.parametrize("tool_name", VALID_TOOLS)
    def test_doc_contains_name(self, tool_name: str) -> None:
        doc = TOOLS[tool_name]
        result = _format_tool_doc(doc)
        assert f"# {tool_name}" in result

    @pytest.mark.parametrize("tool_name", VALID_TOOLS)
    def test_doc_contains_params(self, tool_name: str) -> None:
        doc = TOOLS[tool_name]
        result = _format_tool_doc(doc)
        assert "## Params" in result
        assert doc.params in result

    @pytest.mark.parametrize("tool_name", VALID_TOOLS)
    def test_doc_contains_examples(self, tool_name: str) -> None:
        doc = TOOLS[tool_name]
        result = _format_tool_doc(doc)
        assert "## Exemplos" in result
        assert doc.examples in result

    @pytest.mark.parametrize("tool_name", VALID_TOOLS)
    def test_doc_contains_hateoas_hints(self, tool_name: str) -> None:
        """Req 1.4: HATEOAS hints."""
        doc = TOOLS[tool_name]
        result = _format_tool_doc(doc)
        if doc.hints:
            assert "Relacionadas:" in result
            for hint in doc.hints:
                assert hint in result


class TestFormatInvalidTool:
    """Req 1.3: Erro com lista de tools válidas."""

    def test_shows_invalid_name(self) -> None:
        result = _format_invalid_tool("foo_bar")
        assert "foo_bar" in result
        assert "não encontrada" in result

    def test_lists_valid_tools(self) -> None:
        result = _format_invalid_tool("invalid")
        for tool_name in VALID_TOOLS:
            assert tool_name in result


class TestToolsRegistry:
    """Verifica integridade do registry."""

    def test_valid_tools_matches_keys(self) -> None:
        assert set(VALID_TOOLS) == set(TOOLS.keys())

    def test_all_tools_have_hints(self) -> None:
        """Todas tools devem ter ao menos um hint."""
        for name, doc in TOOLS.items():
            assert doc.hints, f"Tool {name} sem hints"

    def test_hints_reference_valid_tools(self) -> None:
        """Hints devem referenciar tools válidas."""
        for name, doc in TOOLS.items():
            for hint in doc.hints:
                assert hint in VALID_TOOLS, f"Tool {name} hint '{hint}' inválido"
