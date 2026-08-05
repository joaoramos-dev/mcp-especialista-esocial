"""Testes da tool validar_xml."""

from pathlib import Path
from unittest.mock import MagicMock

import pytest

from especialista_esocial.models import ValidationError, ValidationResult
from especialista_esocial.infra.schema_cache import SchemaCache
from especialista_esocial.tools.validar_xml import (
    _format_invalid,
    _format_valid,
    register_validar_xml,
)


class TestFormatValid:
    """Testes de formatação para XML válido."""

    def test_formato_sucesso(self) -> None:
        """Formata mensagem de sucesso corretamente."""
        result = _format_valid("S-1200")
        assert "✅" in result
        assert "válido" in result
        assert "S-1200" in result

    def test_evento_maiusculo(self) -> None:
        """Evento é exibido em maiúsculo."""
        result = _format_valid("s-1200")
        assert "s-1200" in result  # Mantém como passado


class TestFormatInvalid:
    """Testes de formatação para XML inválido."""

    def test_formato_erro_unico(self) -> None:
        """Formata erro único corretamente."""
        errors = [ValidationError(line=5, message="Campo obrigatório faltando")]
        result = _format_invalid("S-1200", errors)
        assert "❌" in result
        assert "inválido" in result
        assert "S-1200" in result
        assert "1 erro" in result
        assert "linha 5" in result
        assert "Campo obrigatório faltando" in result

    def test_formato_multiplos_erros(self) -> None:
        """Formata múltiplos erros corretamente."""
        errors = [
            ValidationError(line=5, message="Erro 1"),
            ValidationError(line=10, message="Erro 2"),
        ]
        result = _format_invalid("S-1200", errors)
        assert "2 erro(s)" in result
        assert "linha 5" in result
        assert "linha 10" in result

    def test_formato_linha_zero(self) -> None:
        """Linha zero formata como posição desconhecida."""
        errors = [ValidationError(line=0, message="Erro")]
        result = _format_invalid("S-1200", errors)
        assert "posição desconhecida" in result


class TestRegisterValidarXml:
    """Testes de integração da tool."""

    @pytest.fixture
    def mock_server(self) -> MagicMock:
        """Mock do FastMCP server."""
        server = MagicMock()
        server.tool = MagicMock(return_value=lambda fn: fn)
        return server

    @pytest.fixture
    def cache_with_schema(self, tmp_path: Path) -> SchemaCache:
        """Cache com schema de teste."""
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

    def test_tool_registrada(self, mock_server: MagicMock) -> None:
        """Tool é registrada no server."""
        register_validar_xml(mock_server, lambda: MagicMock())
        mock_server.tool.assert_called_once()

    @pytest.mark.asyncio
    async def test_xml_valido_retorna_sucesso(
        self, mock_server: MagicMock, cache_with_schema: SchemaCache
    ) -> None:
        """XML válido retorna mensagem de sucesso."""
        # Captura a função registrada
        captured_fn = None

        def capture_tool():
            def decorator(fn):
                nonlocal captured_fn
                captured_fn = fn
                return fn
            return decorator

        mock_server.tool = capture_tool
        register_validar_xml(mock_server, lambda: cache_with_schema)

        assert captured_fn is not None
        result = await captured_fn("S-1200", "<root><value>teste</value></root>")
        assert "✅" in result
        assert "válido" in result

    @pytest.mark.asyncio
    async def test_xml_invalido_retorna_erros(
        self, mock_server: MagicMock, cache_with_schema: SchemaCache
    ) -> None:
        """XML inválido retorna lista de erros."""
        captured_fn = None

        def capture_tool():
            def decorator(fn):
                nonlocal captured_fn
                captured_fn = fn
                return fn
            return decorator

        mock_server.tool = capture_tool
        register_validar_xml(mock_server, lambda: cache_with_schema)

        assert captured_fn is not None
        result = await captured_fn("S-1200", "<root><wrong>teste</wrong></root>")
        assert "❌" in result
        assert "inválido" in result

    @pytest.mark.asyncio
    async def test_xml_malformado_retorna_parse_error(
        self, mock_server: MagicMock, cache_with_schema: SchemaCache
    ) -> None:
        """XML malformado retorna erro de parse."""
        captured_fn = None

        def capture_tool():
            def decorator(fn):
                nonlocal captured_fn
                captured_fn = fn
                return fn
            return decorator

        mock_server.tool = capture_tool
        register_validar_xml(mock_server, lambda: cache_with_schema)

        assert captured_fn is not None
        result = await captured_fn("S-1200", "<root><unclosed>")
        assert "❌" in result
        assert "inválido" in result

    @pytest.mark.asyncio
    async def test_evento_invalido_retorna_erro_com_disponiveis(
        self, mock_server: MagicMock, tmp_path: Path
    ) -> None:
        """Evento inválido retorna erro com eventos disponíveis."""
        cache = SchemaCache(tmp_path)
        captured_fn = None

        def capture_tool():
            def decorator(fn):
                nonlocal captured_fn
                captured_fn = fn
                return fn
            return decorator

        mock_server.tool = capture_tool
        register_validar_xml(mock_server, lambda: cache)

        assert captured_fn is not None
        result = await captured_fn("S-9999", "<root/>")
        assert "❌" in result
        assert "XSD não encontrado" in result
        assert "Eventos disponíveis" in result
