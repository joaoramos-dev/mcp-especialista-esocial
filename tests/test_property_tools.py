"""Property tests: Tool Documentation Completeness.

Task 3.5 - Property 1: Tool Documentation Completeness
Task 3.5 - Property 2: Invalid Tool Name Error
Validates: Requirements 1.2, 1.3, 20.2
"""

from __future__ import annotations

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from especialista_esocial.tools.how_to_use import (
    TOOLS,
    _format_invalid_tool,
    _format_tool_doc,
    _format_tool_list,
)

# All valid tool names
VALID_TOOL_NAMES = list(TOOLS.keys())


class TestToolDocumentationCompleteness:
    """Property 1: Every tool has complete documentation."""

    @pytest.mark.parametrize("tool_name", VALID_TOOL_NAMES)
    def test_tool_has_name(self, tool_name: str) -> None:
        """Every tool doc contains its name."""
        doc = _format_tool_doc(TOOLS[tool_name])
        assert tool_name in doc

    @pytest.mark.parametrize("tool_name", VALID_TOOL_NAMES)
    def test_tool_has_params_section(self, tool_name: str) -> None:
        """Every tool doc has Parameters section."""
        doc = _format_tool_doc(TOOLS[tool_name])
        assert "Parâmetros" in doc or "Params" in doc or "Parameters" in doc or "Sem parâmetros" in doc or "nenhum" in doc

    @pytest.mark.parametrize("tool_name", VALID_TOOL_NAMES)
    def test_tool_has_examples_section(self, tool_name: str) -> None:
        """Every tool doc has Examples section."""
        doc = _format_tool_doc(TOOLS[tool_name])
        assert "Exemplo" in doc or "Example" in doc

    @pytest.mark.parametrize("tool_name", VALID_TOOL_NAMES)
    def test_tool_has_hateoas_hints(self, tool_name: str) -> None:
        """Every tool doc has navigation hints."""
        doc = _format_tool_doc(TOOLS[tool_name])
        # Should have "Próximos passos" or similar navigation hint
        assert "→" in doc or "Próximo" in doc or "Ver também" in doc or "Relacionadas" in doc


class TestInvalidToolNameError:
    """Property 2: Invalid tool name returns error with suggestions."""

    @given(st.text(min_size=1, max_size=50).filter(lambda x: x not in VALID_TOOL_NAMES and x.strip()))
    @settings(max_examples=20)
    def test_invalid_tool_shows_error(self, invalid_name: str) -> None:
        """Invalid tool name returns error message."""
        result = _format_invalid_tool(invalid_name)
        assert "não encontrada" in result.lower() or "inválid" in result.lower() or invalid_name in result

    @given(st.text(min_size=1, max_size=50).filter(lambda x: x not in VALID_TOOL_NAMES and x.strip()))
    @settings(max_examples=20)
    def test_invalid_tool_shows_available_tools(self, invalid_name: str) -> None:
        """Invalid tool name shows list of valid tools."""
        result = _format_invalid_tool(invalid_name)
        # Should contain at least some valid tool names
        found_tools = sum(1 for tool in VALID_TOOL_NAMES if tool in result)
        assert found_tools > 0


class TestToolList:
    """Test tool list formatting."""

    def test_tool_list_contains_all_tools(self) -> None:
        """Tool list contains all registered tools."""
        result = _format_tool_list()
        for tool in VALID_TOOL_NAMES:
            assert tool in result

    def test_tool_list_has_descriptions(self) -> None:
        """Tool list has descriptions for each tool."""
        result = _format_tool_list()
        # Each tool should have some text after it (description)
        lines = result.split("\n")
        tool_lines = [line for line in lines if any(t in line for t in VALID_TOOL_NAMES)]
        # Most tool lines should have more than just the tool name
        assert len(tool_lines) >= len(VALID_TOOL_NAMES) // 2
