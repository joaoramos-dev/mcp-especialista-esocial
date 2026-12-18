"""Tool tabelas: Tabelas de domínio do eSocial.

Req 7.1: mode="list" → todas tabelas com nome, descricao
Req 7.2: mode="get" → tabela com valores [{codigo, descricao}]
Req 7.3: mode="by_evento" → tabelas referenciadas pelo evento
Req 7.4: compact inclui count de valores
"""

from __future__ import annotations

import json
from typing import TYPE_CHECKING, Literal

if TYPE_CHECKING:
    from fastmcp import FastMCP

    from especialista_esocial.core.repository import EsocialRepository
    from especialista_esocial.models.tabela import TabelaModel, TabelaSummary


def _format_list_compact(tabelas: list[TabelaSummary]) -> str:
    """Formata lista de tabelas em prose compacta com count de valores."""
    if not tabelas:
        return "Nenhuma tabela encontrada."

    lines = [f"{len(tabelas)} tabelas de domínio:", ""]
    for t in tabelas:
        desc = t.desc[:50] + "..." if t.desc and len(t.desc) > 50 else (t.desc or "")
        lines.append(f"• {t.nome} ({t.count_valores} valores): {desc}")
    lines.extend([
        "",
        "→ tabelas(mode='get', nome='<nome>') para ver valores",
        "→ tabelas(mode='by_evento', evento='<codigo>') para filtrar por evento",
    ])
    return "\n".join(lines)


def _format_list_full(tabelas: list[TabelaSummary]) -> str:
    """Formata lista de tabelas como JSON completo."""
    return json.dumps(
        [t.model_dump() for t in tabelas],
        ensure_ascii=False,
        indent=2,
    )


def _format_tabela_compact(tabela: TabelaModel) -> str:
    """Formata tabela em prose compacta com HATEOAS hints."""
    eventos = ", ".join(tabela.eventos) if tabela.eventos else "nenhum"

    lines = [
        f"[{tabela.nome}] {tabela.desc or ''}",
        f"Eventos: {eventos}",
        f"{len(tabela.valores)} valores:",
        "",
    ]
    # Mostrar até 15 valores, depois truncar
    for v in tabela.valores[:15]:
        codigo = v.get("codigo", "?")
        descricao = v.get("descricao", "")
        lines.append(f"  {codigo}: {descricao}")
    if len(tabela.valores) > 15:
        lines.append(f"  ... +{len(tabela.valores) - 15} valores")

    if tabela.eventos:
        primeiro = tabela.eventos[0]
        lines.extend([
            "",
            f"→ eventos(mode='get', evento='{primeiro}') para ver evento",
        ])
    return "\n".join(lines)


def _format_tabela_full(tabela: TabelaModel) -> str:
    """Formata tabela como JSON completo."""
    return tabela.model_dump_json(indent=2)


def _format_tabelas_by_evento_compact(tabelas: list[TabelaSummary], evento: str) -> str:
    """Formata tabelas de um evento em prose compacta."""
    if not tabelas:
        return f"Nenhuma tabela encontrada para evento '{evento}'."

    lines = [f"{len(tabelas)} tabelas referenciadas por {evento}:", ""]
    for t in tabelas:
        desc = t.desc[:40] + "..." if t.desc and len(t.desc) > 40 else (t.desc or "")
        lines.append(f"• {t.nome} ({t.count_valores} valores): {desc}")
    lines.extend([
        "",
        "→ tabelas(mode='get', nome='<nome>') para ver valores",
    ])
    return "\n".join(lines)


def _format_tabelas_by_evento_full(tabelas: list[TabelaSummary]) -> str:
    """Formata tabelas de um evento como JSON completo."""
    return json.dumps(
        [t.model_dump() for t in tabelas],
        ensure_ascii=False,
        indent=2,
    )


def _format_not_found(nome: str, sugestoes: list[str]) -> str:
    """Formata erro de tabela não encontrada com sugestões."""
    lines = [f"Tabela '{nome}' não encontrada."]
    if sugestoes:
        lines.append(f"Similares: {', '.join(sugestoes)}")
    lines.extend([
        "",
        "→ tabelas(mode='list') para ver todas",
    ])
    return "\n".join(lines)


def register_tabelas(server: FastMCP, get_repo: callable) -> None:
    """Registra tool tabelas no server."""

    @server.tool()
    async def tabelas(
        mode: Literal["list", "get", "by_evento"],
        nome: str | None = None,
        evento: str | None = None,
        detail: Literal["compact", "full"] = "compact",
    ) -> str:
        """Tabelas de domínio eSocial (códigos válidos).

        Args:
            mode: "list" para todas tabelas, "get" para valores, "by_evento" para filtrar.
            nome: Nome da tabela (ex: Tabela-03). Obrigatório para mode="get".
            evento: Código do evento (ex: S-1200). Obrigatório para mode="by_evento".
            detail: "compact" (padrão) ou "full" para JSON completo.

        Returns:
            Lista de tabelas ou tabela específica com valores.
        """
        repo: EsocialRepository = get_repo()

        # mode="list": todas tabelas
        if mode == "list":
            items = await repo.list_tabelas()
            if detail == "full":
                return _format_list_full(items)
            return _format_list_compact(items)

        # mode="get": tabela específica
        if mode == "get":
            if not nome:
                return "Param obrigatório: nome (ex: Tabela-03)"

            tabela = await repo.get_tabela(nome)
            if tabela is None:
                sugestoes = await repo.get_tabelas_similares(nome, limit=3)
                return _format_not_found(nome, sugestoes)

            if detail == "full":
                return _format_tabela_full(tabela)
            return _format_tabela_compact(tabela)

        # mode="by_evento": tabelas do evento
        if not evento:
            return "Param obrigatório: evento (ex: S-1200)"

        items = await repo.get_tabelas_by_evento(evento)
        if detail == "full":
            return _format_tabelas_by_evento_full(items)
        return _format_tabelas_by_evento_compact(items, evento)
