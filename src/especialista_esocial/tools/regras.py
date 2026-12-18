"""Tool regras: Regras de validação do eSocial.

Req 6.1: mode="list" → todas regras com nome, descricao
Req 6.2: mode="get" → RegraModel completa (eventos, campos, condicao)
Req 6.3: mode="by_evento" → regras aplicáveis ao evento
Req 6.4: detail="compact" → prose, detail="full" → JSON
"""

from __future__ import annotations

import json
from typing import TYPE_CHECKING, Literal

if TYPE_CHECKING:
    from fastmcp import FastMCP

    from especialista_esocial.core.repository import EsocialRepository
    from especialista_esocial.models.regra import RegraModel, RegraSummary


def _format_list_compact(regras: list[RegraSummary]) -> str:
    """Formata lista de regras em prose compacta."""
    if not regras:
        return "Nenhuma regra encontrada."

    lines = [f"{len(regras)} regras de validação:", ""]
    for r in regras:
        desc = r.desc[:60] + "..." if len(r.desc) > 60 else r.desc
        lines.append(f"• {r.nome}: {desc}")
    lines.extend([
        "",
        "→ regras(mode='get', nome='<nome>') para detalhes",
        "→ regras(mode='by_evento', evento='<codigo>') para filtrar por evento",
    ])
    return "\n".join(lines)


def _format_list_full(regras: list[RegraSummary]) -> str:
    """Formata lista de regras como JSON completo."""
    return json.dumps(
        [r.model_dump() for r in regras],
        ensure_ascii=False,
        indent=2,
    )


def _format_regra_compact(regra: RegraModel) -> str:
    """Formata regra em prose compacta com HATEOAS hints."""
    eventos = ", ".join(regra.eventos) if regra.eventos else "nenhum"
    campos = ", ".join(regra.campos) if regra.campos else "nenhum"

    lines = [
        f"[{regra.nome}]",
        f"Descrição: {regra.desc}",
        f"Eventos: {eventos}",
        f"Campos: {campos}",
    ]
    if regra.condicao:
        lines.append(f"Condição: {regra.condicao}")

    if regra.eventos:
        primeiro = regra.eventos[0]
        lines.extend([
            "",
            f"→ eventos(mode='get', evento='{primeiro}') para ver evento",
            f"→ xsd(mode='get', evento='{primeiro}') para campos do evento",
        ])
    return "\n".join(lines)


def _format_regra_full(regra: RegraModel) -> str:
    """Formata regra como JSON completo."""
    return regra.model_dump_json(indent=2)


def _format_regras_by_evento_compact(regras: list[RegraModel], evento: str) -> str:
    """Formata regras de um evento em prose compacta."""
    if not regras:
        return f"Nenhuma regra encontrada para evento '{evento}'."

    lines = [f"{len(regras)} regras aplicáveis a {evento}:", ""]
    for r in regras:
        desc = r.desc[:50] + "..." if len(r.desc) > 50 else r.desc
        lines.append(f"• {r.nome}: {desc}")
    lines.extend([
        "",
        "→ regras(mode='get', nome='<nome>') para detalhes",
    ])
    return "\n".join(lines)


def _format_regras_by_evento_full(regras: list[RegraModel]) -> str:
    """Formata regras de um evento como JSON completo."""
    return json.dumps(
        [r.model_dump() for r in regras],
        ensure_ascii=False,
        indent=2,
    )


def _format_not_found(nome: str, sugestoes: list[str]) -> str:
    """Formata erro de regra não encontrada com sugestões."""
    lines = [f"Regra '{nome}' não encontrada."]
    if sugestoes:
        lines.append(f"Similares: {', '.join(sugestoes)}")
    lines.extend([
        "",
        "→ regras(mode='list') para ver todas",
    ])
    return "\n".join(lines)


def register_regras(server: FastMCP, get_repo: callable) -> None:
    """Registra tool regras no server."""

    @server.tool()
    async def regras(
        mode: Literal["list", "get", "by_evento"],
        nome: str | None = None,
        evento: str | None = None,
        detail: Literal["compact", "full"] = "compact",
    ) -> str:
        """Regras de validação do eSocial.

        Args:
            mode: "list" para todas regras, "get" para detalhes, "by_evento" para filtrar.
            nome: Nome da regra (ex: REGRA_VALIDA_CPF). Obrigatório para mode="get".
            evento: Código do evento (ex: S-1200). Obrigatório para mode="by_evento".
            detail: "compact" (padrão) ou "full" para JSON completo.

        Returns:
            Lista de regras ou regra específica.
        """
        repo: EsocialRepository = get_repo()

        # mode="list": todas regras
        if mode == "list":
            items = await repo.list_regras()
            if detail == "full":
                return _format_list_full(items)
            return _format_list_compact(items)

        # mode="get": regra específica
        if mode == "get":
            if not nome:
                return "Param obrigatório: nome (ex: REGRA_VALIDA_CPF)"

            regra = await repo.get_regra(nome)
            if regra is None:
                sugestoes = await repo.get_regras_similares(nome, limit=3)
                return _format_not_found(nome, sugestoes)

            if detail == "full":
                return _format_regra_full(regra)
            return _format_regra_compact(regra)

        # mode="by_evento": regras do evento
        if not evento:
            return "Param obrigatório: evento (ex: S-1200)"

        items = await repo.get_regras_by_evento(evento)
        if detail == "full":
            return _format_regras_by_evento_full(items)
        return _format_regras_by_evento_compact(items, evento)
