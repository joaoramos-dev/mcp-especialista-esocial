"""Tool nts: Notas Técnicas do eSocial.

Req 11.1: mode="list" → NTs com nome, titulo, data_publicacao
Req 11.2: mode="get" → conteúdo completo da NT
Req 11.3: mode="busca_secao" → busca FTS no conteúdo das NTs
"""

from __future__ import annotations

import json
from typing import TYPE_CHECKING, Literal

if TYPE_CHECKING:
    from fastmcp import FastMCP

    from especialista_esocial.models.nt import NTModel, NTSummary
    from especialista_esocial.core.repository import EsocialRepository


def _format_list_compact(nts: list[NTSummary]) -> str:
    """Formata listagem de NTs em prose compacta."""
    if not nts:
        return "Nenhuma NT encontrada."

    lines = [f"{len(nts)} Notas Técnicas:", ""]

    for nt in nts:
        data = nt.data_publicacao.strftime("%d/%m/%Y") if nt.data_publicacao else "s/d"
        titulo = nt.titulo or "(sem título)"
        lines.append(f"• {nt.nome} ({data})")
        lines.append(f"  {titulo}")
        lines.append("")

    lines.append("→ nts(mode='get', nome='<nome>') para conteúdo completo")
    return "\n".join(lines)


def _format_list_full(nts: list[NTSummary]) -> str:
    """Formata listagem de NTs como JSON completo."""
    return json.dumps(
        [nt.model_dump(mode="json") for nt in nts],
        ensure_ascii=False,
        indent=2,
    )


def _format_nt_compact(nt: NTModel) -> str:
    """Formata NT em prose compacta."""
    data = nt.data_publicacao.strftime("%d/%m/%Y") if nt.data_publicacao else "s/d"
    titulo = nt.titulo or "(sem título)"

    lines = [
        f"[{nt.nome}] {titulo}",
        f"Publicação: {data}",
        "",
    ]

    # Resumo do conteúdo
    if nt.conteudo:
        secoes = nt.conteudo.get("secoes", [])
        if secoes:
            lines.append(f"{len(secoes)} seções:")
            for i, secao in enumerate(secoes[:5], 1):
                heading = secao.get("heading", f"Seção {i}")
                lines.append(f"  {i}. {heading}")
            if len(secoes) > 5:
                lines.append(f"  ... +{len(secoes) - 5} seções")
            lines.append("")

    lines.append("→ nts(mode='get', nome='" + nt.nome + "', detail='full') para conteúdo completo")
    return "\n".join(lines)


def _format_nt_full(nt: NTModel) -> str:
    """Formata NT como JSON completo."""
    return json.dumps(nt.model_dump(mode="json"), ensure_ascii=False, indent=2)


def _format_busca_compact(nts: list[NTModel], query: str) -> str:
    """Formata resultado de busca em NTs em prose compacta."""
    if not nts:
        return f"Nenhum resultado para '{query}' nas NTs.\n\n→ Tente termos mais gerais"

    lines = [f"{len(nts)} resultados para '{query}':", ""]

    for nt in nts:
        data = nt.data_publicacao.strftime("%d/%m/%Y") if nt.data_publicacao else "s/d"
        titulo = nt.titulo or "(sem título)"
        lines.append(f"• {nt.nome} ({data})")
        lines.append(f"  {titulo}")
        lines.append("")

    lines.append("→ nts(mode='get', nome='<nome>') para conteúdo completo")
    return "\n".join(lines)


def _format_busca_full(nts: list[NTModel]) -> str:
    """Formata resultado de busca como JSON completo."""
    return json.dumps(
        [nt.model_dump(mode="json") for nt in nts],
        ensure_ascii=False,
        indent=2,
    )


def register_nts(server: FastMCP, get_repo: callable) -> None:
    """Registra tool nts no server."""

    @server.tool()
    async def nts(
        mode: Literal["list", "get", "busca_secao"],
        nome: str | None = None,
        secao: str | None = None,
        detail: Literal["compact", "full"] = "compact",
    ) -> str:
        """Notas Técnicas do eSocial.

        Args:
            mode: "list" para listar, "get" para detalhes, "busca_secao" para busca FTS.
            nome: Nome da NT (ex: NT-01-2024). Obrigatório para mode="get".
            secao: Texto para buscar. Obrigatório para mode="busca_secao".
            detail: "compact" (padrão) resumo, "full" JSON completo.

        Returns:
            NTs com nome, titulo, data_publicacao e conteúdo.
        """
        repo: EsocialRepository = get_repo()

        # mode="list": listar NTs
        if mode == "list":
            items = await repo.list_nts()
            if detail == "full":
                return _format_list_full(items)
            return _format_list_compact(items)

        # mode="get": detalhes de uma NT
        if mode == "get":
            if not nome:
                return "Param obrigatório: nome (ex: NT-01-2024)"

            nt = await repo.get_nt(nome)
            if not nt:
                similares = await repo.get_nts_similares(nome)
                if similares:
                    return f"NT não encontrada: '{nome}'.\nSimilares: {', '.join(similares)}"
                return f"NT não encontrada: '{nome}'."

            if detail == "full":
                return _format_nt_full(nt)
            return _format_nt_compact(nt)

        # mode="busca_secao": busca FTS
        if not secao:
            return "Param obrigatório: secao (texto para buscar)"

        items = await repo.busca_nts(secao)
        if detail == "full":
            return _format_busca_full(items)
        return _format_busca_compact(items, secao)
