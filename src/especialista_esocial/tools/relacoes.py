"""Tool relacoes: Dependências entre eventos eSocial.

Req 10.1: mode="get" → predecessores e dependentes imediatos
Req 10.2: mode="chain" → cadeia completa (transitive closure)
Req 10.3: distinguir tipos de relação
"""

from __future__ import annotations

import json
from typing import TYPE_CHECKING, Literal

if TYPE_CHECKING:
    from fastmcp import FastMCP

    from especialista_esocial.core.repository import EsocialRepository
    from especialista_esocial.models.relacao import RelacaoChain, RelacaoModel


def _format_get_compact(relacoes: list[RelacaoModel], evento: str) -> str:
    """Formata relações diretas em prose compacta."""
    if not relacoes:
        return f"Nenhuma relação encontrada para '{evento}'.\n\n→ eventos(mode='list') para ver eventos disponíveis"

    # Separar predecessores e dependentes
    predecessores = []
    dependentes = []
    evento_upper = evento.upper()

    for r in relacoes:
        if r.evento_destino.upper() == evento_upper:
            predecessores.append(r.evento_origem)
        else:
            dependentes.append(r.evento_destino)

    lines = [f"Relações de {evento}:", ""]

    if predecessores:
        lines.append(f"Predecessores ({len(predecessores)}): {', '.join(sorted(set(predecessores)))}")
    else:
        lines.append("Predecessores: nenhum")

    if dependentes:
        lines.append(f"Dependentes ({len(dependentes)}): {', '.join(sorted(set(dependentes)))}")
    else:
        lines.append("Dependentes: nenhum")

    lines.extend([
        "",
        f"→ relacoes(mode='chain', evento='{evento}') para cadeia completa",
        f"→ eventos(mode='get', evento='{evento}') para detalhes do evento",
    ])
    return "\n".join(lines)


def _format_get_full(relacoes: list[RelacaoModel]) -> str:
    """Formata relações diretas como JSON completo."""
    return json.dumps(
        [r.model_dump() for r in relacoes],
        ensure_ascii=False,
        indent=2,
    )


def _format_chain_compact(chain: RelacaoChain) -> str:
    """Formata cadeia completa em prose compacta."""
    lines = [f"Cadeia de dependências de {chain.evento}:", ""]

    if chain.predecessores:
        lines.append(f"Predecessores ({len(chain.predecessores)}): {', '.join(chain.predecessores)}")
    else:
        lines.append("Predecessores: nenhum (evento raiz)")

    if chain.dependentes:
        lines.append(f"Dependentes ({len(chain.dependentes)}): {', '.join(chain.dependentes)}")
    else:
        lines.append("Dependentes: nenhum (evento folha)")

    lines.extend([
        "",
        f"→ relacoes(mode='get', evento='{chain.evento}') para relações diretas",
    ])
    return "\n".join(lines)


def _format_chain_full(chain: RelacaoChain) -> str:
    """Formata cadeia completa como JSON completo."""
    return chain.model_dump_json(indent=2)


def register_relacoes(server: FastMCP, get_repo: callable) -> None:
    """Registra tool relacoes no server."""

    @server.tool()
    async def relacoes(
        mode: Literal["get", "chain"],
        evento: str,
    ) -> str:
        """Dependências entre eventos (predecessores, dependentes).

        Args:
            mode: "get" para relações diretas, "chain" para cadeia completa.
            evento: Código do evento (ex: S-1200).

        Returns:
            Relações diretas ou cadeia completa de dependências.
        """
        repo: EsocialRepository = get_repo()

        # Validar evento existe
        evt = await repo.get_evento(evento)
        if evt is None:
            sugestoes = await repo.get_eventos_similares(evento, limit=3)
            lines = [f"Evento '{evento}' não encontrado."]
            if sugestoes:
                lines.append(f"Similares: {', '.join(sugestoes)}")
            lines.append("\n→ eventos(mode='list') para ver todos")
            return "\n".join(lines)

        # mode="get": relações diretas
        if mode == "get":
            items = await repo.get_relacoes(evento)
            return _format_get_compact(items, evento)

        # mode="chain": transitive closure
        chain = await repo.get_relacoes_chain(evento)
        return _format_chain_compact(chain)
