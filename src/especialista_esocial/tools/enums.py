"""Tool enums: Enumerações XSD do eSocial.

Req 8.1: mode="list" → todos enums com nome, descricao
Req 8.2: mode="get" → enum com valores [{valor, desc}]
Req 8.3: mode="by_campo" → enum associado ao campo
Req 8.4: incluir fonte (XSD file)
"""

from __future__ import annotations

import json
from typing import TYPE_CHECKING, Literal

if TYPE_CHECKING:
    from fastmcp import FastMCP

    from especialista_esocial.core.repository import EsocialRepository
    from especialista_esocial.models.xsd import EnumModel, EnumSummary


def _format_list_compact(enums: list[EnumSummary]) -> str:
    """Formata lista de enums em prose compacta."""
    if not enums:
        return "Nenhum enum encontrado."

    lines = [f"{len(enums)} enumerações XSD:", ""]
    for e in enums:
        desc = e.desc[:50] + "..." if e.desc and len(e.desc) > 50 else (e.desc or "")
        lines.append(f"• {e.nome}: {desc}")
    lines.extend([
        "",
        "→ enums(mode='get', name='<nome>') para ver valores",
        "→ enums(mode='by_campo', campo='<campo>') para buscar por campo",
    ])
    return "\n".join(lines)


def _format_list_full(enums: list[EnumSummary]) -> str:
    """Formata lista de enums como JSON completo."""
    return json.dumps(
        [e.model_dump() for e in enums],
        ensure_ascii=False,
        indent=2,
    )


def _format_enum_compact(enum: EnumModel) -> str:
    """Formata enum em prose compacta com HATEOAS hints."""
    lines = [
        f"[{enum.nome}] {enum.desc or ''}",
        f"Fonte: {enum.fonte or 'não especificada'}",
        f"{len(enum.valores)} valores:",
        "",
    ]
    # Mostrar até 20 valores, depois truncar
    for v in enum.valores[:20]:
        valor = v.get("valor", "?")
        desc = v.get("desc", "")
        lines.append(f"  {valor}: {desc}")
    if len(enum.valores) > 20:
        lines.append(f"  ... +{len(enum.valores) - 20} valores")

    lines.extend([
        "",
        "→ xsd(mode='campo', campo='<campo>') para ver uso nos eventos",
    ])
    return "\n".join(lines)


def _format_enum_full(enum: EnumModel) -> str:
    """Formata enum como JSON completo."""
    return enum.model_dump_json(indent=2)


def _format_not_found(nome: str, sugestoes: list[str]) -> str:
    """Formata erro de enum não encontrado com sugestões."""
    lines = [f"Enum '{nome}' não encontrado."]
    if sugestoes:
        lines.append(f"Similares: {', '.join(sugestoes)}")
    lines.extend([
        "",
        "→ enums(mode='list') para ver todos",
    ])
    return "\n".join(lines)


def _format_campo_not_found(campo: str) -> str:
    """Formata erro de campo sem enum associado."""
    return "\n".join([
        f"Nenhum enum associado ao campo '{campo}'.",
        "",
        "→ enums(mode='list') para ver todos enums",
        "→ xsd(mode='campo', campo='<campo>') para buscar campo",
    ])


def register_enums(server: FastMCP, get_repo: callable) -> None:
    """Registra tool enums no server."""

    @server.tool()
    async def enums(
        mode: Literal["list", "get", "by_campo"],
        name: str | None = None,
        campo: str | None = None,
        detail: Literal["compact", "full"] = "compact",
    ) -> str:
        """Enumerações XSD (valores válidos para campos).

        Args:
            mode: "list" para todos enums, "get" para valores, "by_campo" para buscar por campo.
            name: Nome do enum (ex: tpInsc). Obrigatório para mode="get".
            campo: Nome do campo (ex: tpInsc). Obrigatório para mode="by_campo".
            detail: "compact" (padrão) ou "full" para JSON completo.

        Returns:
            Lista de enums ou enum específico com valores.
        """
        repo: EsocialRepository = get_repo()

        # mode="list": todos enums
        if mode == "list":
            items = await repo.list_enums()
            if detail == "full":
                return _format_list_full(items)
            return _format_list_compact(items)

        # mode="get": enum específico
        if mode == "get":
            if not name:
                return "Param obrigatório: name (ex: tpInsc)"

            enum = await repo.get_enum(name)
            if enum is None:
                sugestoes = await repo.get_enums_similares(name, limit=3)
                return _format_not_found(name, sugestoes)

            if detail == "full":
                return _format_enum_full(enum)
            return _format_enum_compact(enum)

        # mode="by_campo": enum associado ao campo
        if not campo:
            return "Param obrigatório: campo (ex: tpInsc)"

        enum = await repo.get_enum_by_campo(campo)
        if enum is None:
            return _format_campo_not_found(campo)

        if detail == "full":
            return _format_enum_full(enum)
        return _format_enum_compact(enum)
