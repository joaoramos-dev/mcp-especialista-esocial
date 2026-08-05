"""Tool sumario: Overview compacto da base de conhecimento.

Req 2.1: Stats de eventos, tabelas, regras, enums, tipos
Req 2.2: Versão atual S-1.3
Req 2.3: Formato prose compacto
"""

from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from fastmcp import FastMCP

    from especialista_esocial.core.repository import EsocialRepository

VERSAO_ATUAL = "S-1.3"


def _format_sumario(stats: dict[str, int]) -> str:
    """Formata stats como prose compacto com HATEOAS hints."""
    lines = [
        f"eSocial {VERSAO_ATUAL}: {stats['eventos']} eventos, "
        f"{stats['tabelas']} tabelas, {stats['regras']} regras, "
        f"{stats['enums']} enums, {stats['tipos']} tipos.",
        "",
        "→ eventos(mode='list') para lista completa",
        "→ tabelas(mode='list') para tabelas de domínio",
        "→ regras(mode='list') para regras de validação",
    ]
    return "\n".join(lines)


def register_sumario(server: FastMCP, get_repo: callable) -> None:
    """Registra tool sumario no server."""

    @server.tool()
    async def sumario() -> str:
        """Overview compacto: stats de eventos, tabelas, regras, versão atual."""
        repo: EsocialRepository = get_repo()
        stats = await repo.get_sumario()
        return _format_sumario(stats)
