"""Tool eventos: Fichas-resumo dos eventos eSocial.

Req 3.1: mode="list" → todos eventos (codigo, desc, status)
Req 3.2: mode="get" → EventoModel completo
Req 3.3: evento inválido → erro com sugestões similares
Req 3.4: detail="compact" → prose com campos-chave
Req 3.5: detail="full" → JSON completo
Req 3.6: HATEOAS hints para xsd, regras, relacoes
"""

from __future__ import annotations

import json
from typing import TYPE_CHECKING, Literal

if TYPE_CHECKING:
    from fastmcp import FastMCP

    from especialista_esocial.core.repository import EsocialRepository
    from especialista_esocial.models.evento import EventoModel, EventoSummary


def _format_list_compact(eventos: list[EventoSummary]) -> str:
    """Formata lista de eventos em prose compacta."""
    if not eventos:
        return "Nenhum evento encontrado."

    lines = [f"{len(eventos)} eventos eSocial:", ""]
    for evt in eventos:
        lines.append(f"• [{evt.codigo}] {evt.desc} ({evt.status})")
    lines.extend([
        "",
        "→ eventos(mode='get', evento='<codigo>') para detalhes",
        "→ xsd(mode='get', evento='<codigo>') para campos",
    ])
    return "\n".join(lines)


def _format_list_full(eventos: list[EventoSummary]) -> str:
    """Formata lista de eventos como JSON completo."""
    return json.dumps(
        [evt.model_dump() for evt in eventos],
        ensure_ascii=False,
        indent=2,
    )


def _format_evento_compact(evt: EventoModel) -> str:
    """Formata evento em prose compacta com HATEOAS hints."""
    prereq = ", ".join(evt.prerequisitos) if evt.prerequisitos else "nenhum"
    regras_count = len(evt.regras)
    pred = evt.relacoes.get("predecessores", [])
    deps = evt.relacoes.get("dependentes", [])

    lines = [
        f"[{evt.codigo}] {evt.desc}",
        f"Status: {evt.status}",
        f"Pré-requisitos: {prereq}",
        f"Regras: {regras_count}",
    ]

    if pred:
        lines.append(f"Predecessores: {', '.join(pred)}")
    if deps:
        lines.append(f"Dependentes: {', '.join(deps)}")

    lines.extend([
        "",
        f"→ xsd(mode='get', evento='{evt.codigo}') para campos",
        f"→ regras(mode='by_evento', evento='{evt.codigo}') para regras",
        f"→ relacoes(mode='chain', evento='{evt.codigo}') para cadeia completa",
    ])
    return "\n".join(lines)


def _format_evento_full(evt: EventoModel) -> str:
    """Formata evento como JSON completo."""
    return evt.model_dump_json(indent=2)


def _format_not_found(codigo: str, sugestoes: list[str]) -> str:
    """Formata erro de evento não encontrado com sugestões."""
    lines = [f"Evento '{codigo}' não encontrado."]
    if sugestoes:
        lines.append(f"Similares: {', '.join(sugestoes)}")
    lines.extend([
        "",
        "→ eventos(mode='list') para ver todos",
    ])
    return "\n".join(lines)


def register_eventos(server: FastMCP, get_repo: callable) -> None:
    """Registra tool eventos no server."""

    @server.tool()
    async def eventos(
        mode: Literal["list", "get"],
        evento: str | None = None,
        detail: Literal["compact", "full"] = "compact",
    ) -> str:
        """Fichas-resumo dos eventos eSocial.

        Args:
            mode: "list" para todos eventos, "get" para detalhes de um evento.
            evento: Código do evento (ex: S-1200). Obrigatório para mode="get".
            detail: "compact" (padrão) ou "full" para JSON completo.

        Returns:
            Lista de eventos ou ficha completa do evento especificado.
        """
        repo: EsocialRepository = get_repo()

        # mode="list": todos eventos
        if mode == "list":
            items = await repo.list_eventos()
            if detail == "full":
                return _format_list_full(items)
            return _format_list_compact(items)

        # mode="get": evento específico
        if not evento:
            return "Param obrigatório: evento (ex: S-1200)"

        evt = await repo.get_evento(evento)
        if evt is None:
            sugestoes = await repo.get_eventos_similares(evento, limit=3)
            return _format_not_found(evento, sugestoes)

        if detail == "full":
            return _format_evento_full(evt)
        return _format_evento_compact(evt)
