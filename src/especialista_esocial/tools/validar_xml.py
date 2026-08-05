"""Tool validar_xml: Valida XML contra XSD do evento eSocial.

Req 15.1: is_valid=True quando XML válido
Req 15.2: is_valid=False quando XML inválido, errors com line + message
Req 15.3: Malformed XML retorna parse error com linha
Req 15.4: Evento não encontrado retorna erro com eventos disponíveis
Req 15.5: Retorna resultado formatado
Req 19.2: Segurança XXE via lxml config
"""

from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from fastmcp import FastMCP

    from especialista_esocial.infra.schema_cache import SchemaCache


def _format_valid(evento: str) -> str:
    """Formata resposta para XML válido."""
    return f"✅ XML válido para {evento}"


def _format_invalid(evento: str, errors: list) -> str:
    """Formata resposta para XML inválido com lista de erros."""
    lines = [f"❌ XML inválido para {evento}", f"{len(errors)} erro(s):", ""]
    for e in errors:
        line_info = f"linha {e.line}" if e.line else "posição desconhecida"
        lines.append(f"• [{line_info}] {e.message}")
    return "\n".join(lines)


def register_validar_xml(server: FastMCP, get_cache: callable) -> None:
    """Registra tool validar_xml no server."""

    @server.tool()
    async def validar_xml(evento: str, xml: str) -> str:
        """Valida XML contra XSD do evento eSocial.

        Args:
            evento: Código do evento (ex: S-1200).
            xml: Conteúdo XML a validar.

        Returns:
            Resultado da validação (válido ou lista de erros).
        """
        cache: SchemaCache = get_cache()
        result = cache.validate(evento, xml)

        if result.is_valid:
            return _format_valid(evento.upper())

        return _format_invalid(evento.upper(), result.errors)
