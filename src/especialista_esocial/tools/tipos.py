"""Tool tipos: Tipos XSD do eSocial.

Req 9.1: mode="list" → todos tipos com nome, base_type
Req 9.2: mode="get" → tipo completo (doc, pattern, min/max_length, enumerations)
"""

from __future__ import annotations

import json
from typing import TYPE_CHECKING, Literal

if TYPE_CHECKING:
    from fastmcp import FastMCP

    from especialista_esocial.core.repository import EsocialRepository
    from especialista_esocial.models.xsd import TipoModel, TipoSummary


def _format_list_compact(tipos: list[TipoSummary]) -> str:
    """Formata lista de tipos em prose compacta."""
    if not tipos:
        return "Nenhum tipo encontrado."

    lines = [f"{len(tipos)} tipos XSD:", ""]
    for t in tipos:
        base = t.base_type or "?"
        lines.append(f"• {t.nome}: {base}")
    lines.extend([
        "",
        "→ tipos(mode='get', nome='<nome>') para definição completa",
    ])
    return "\n".join(lines)


def _format_list_full(tipos: list[TipoSummary]) -> str:
    """Formata lista de tipos como JSON completo."""
    return json.dumps(
        [t.model_dump() for t in tipos],
        ensure_ascii=False,
        indent=2,
    )


def _format_tipo_compact(tipo: TipoModel) -> str:
    """Formata tipo em prose compacta com HATEOAS hints."""
    lines = [
        f"[{tipo.nome}]",
        f"Base: {tipo.base_type or 'não especificado'}",
    ]

    if tipo.doc:
        lines.append(f"Doc: {tipo.doc}")

    if tipo.pattern:
        lines.append(f"Pattern: {tipo.pattern}")

    # Restrições de tamanho
    size_parts = []
    if tipo.length is not None:
        size_parts.append(f"length={tipo.length}")
    if tipo.min_length is not None:
        size_parts.append(f"min={tipo.min_length}")
    if tipo.max_length is not None:
        size_parts.append(f"max={tipo.max_length}")
    if size_parts:
        lines.append(f"Tamanho: {', '.join(size_parts)}")

    # Enumerações (se houver)
    if tipo.enumerations:
        lines.append(f"{len(tipo.enumerations)} valores:")
        for v in tipo.enumerations[:10]:
            valor = v.get("value", v.get("valor", "?"))
            desc = v.get("doc", v.get("desc", ""))
            if desc:
                lines.append(f"  {valor}: {desc}")
            else:
                lines.append(f"  {valor}")
        if len(tipo.enumerations) > 10:
            lines.append(f"  ... +{len(tipo.enumerations) - 10} valores")

    lines.extend([
        "",
        "→ xsd(mode='campo', campo='<nome>') para ver campos que usam este tipo",
    ])
    return "\n".join(lines)


def _format_tipo_full(tipo: TipoModel) -> str:
    """Formata tipo como JSON completo."""
    return tipo.model_dump_json(indent=2)


def _format_not_found(nome: str, sugestoes: list[str]) -> str:
    """Formata erro de tipo não encontrado com sugestões."""
    lines = [f"Tipo '{nome}' não encontrado."]
    if sugestoes:
        lines.append(f"Similares: {', '.join(sugestoes)}")
    lines.extend([
        "",
        "→ tipos(mode='list') para ver todos",
    ])
    return "\n".join(lines)


def register_tipos(server: FastMCP, get_repo: callable) -> None:
    """Registra tool tipos no server."""

    @server.tool()
    async def tipos(
        mode: Literal["list", "get"],
        nome: str | None = None,
        detail: Literal["compact", "full"] = "compact",
    ) -> str:
        """Tipos XSD (patterns, lengths, restrições).

        Args:
            mode: "list" para todos tipos, "get" para definição completa.
            nome: Nome do tipo (ex: TS_cpfTrab). Obrigatório para mode="get".
            detail: "compact" (padrão) ou "full" para JSON completo.

        Returns:
            Lista de tipos ou tipo específico com definição completa.
        """
        repo: EsocialRepository = get_repo()

        # mode="list": todos tipos
        if mode == "list":
            items = await repo.list_tipos()
            if detail == "full":
                return _format_list_full(items)
            return _format_list_compact(items)

        # mode="get": tipo específico
        if not nome:
            return "Param obrigatório: nome (ex: TS_cpfTrab)"

        tipo = await repo.get_tipo(nome)
        if tipo is None:
            sugestoes = await repo.get_tipos_similares(nome, limit=3)
            return _format_not_found(nome, sugestoes)

        if detail == "full":
            return _format_tipo_full(tipo)
        return _format_tipo_compact(tipo)
