"""Tool mos: Manual de Orientação do eSocial.

Req 5.1: mode="get" → seções MOS do evento (heading, parte, conteudo)
Req 5.2: mode="busca_secao" → FTS em conteúdo MOS
Req 5.3: response inclui heading, parte, conteudo
Req 5.4: detail="compact" trunca conteudo em 200 chars
Req 5.5: detail="full" retorna conteúdo completo
"""

from __future__ import annotations

import json
from typing import TYPE_CHECKING, Literal

if TYPE_CHECKING:
    from fastmcp import FastMCP

    from especialista_esocial.core.repository import EsocialRepository
    from especialista_esocial.models.mos import MosSecao


def _truncate(text: str, max_len: int = 200) -> str:
    """Trunca texto com ellipsis se exceder max_len."""
    if len(text) <= max_len:
        return text
    return text[:max_len] + "..."


def _format_secoes_compact(secoes: list[MosSecao], evento: str | None = None) -> str:
    """Formata seções MOS em prose compacta com conteúdo truncado."""
    if not secoes:
        if evento:
            return f"Nenhuma seção MOS encontrada para evento '{evento}'."
        return "Nenhuma seção MOS encontrada."

    ctx = f" para {evento}" if evento else ""
    lines = [f"{len(secoes)} seções MOS{ctx}:", ""]

    for s in secoes:
        parte = f"[{s.parte}] " if s.parte else ""
        evt = f"({s.evento_codigo}) " if s.evento_codigo and not evento else ""
        lines.append(f"• {parte}{evt}{s.heading}")
        lines.append(f"  {_truncate(s.conteudo)}")
        lines.append("")

    lines.append("→ mos(mode='get', evento='<codigo>', detail='full') para conteúdo completo")
    return "\n".join(lines)


def _format_secoes_full(secoes: list[MosSecao]) -> str:
    """Formata seções MOS como JSON completo."""
    return json.dumps(
        [s.model_dump() for s in secoes],
        ensure_ascii=False,
        indent=2,
    )


def _format_busca_compact(secoes: list[MosSecao], query: str) -> str:
    """Formata resultado de busca MOS em prose compacta."""
    if not secoes:
        return f"Nenhum resultado para '{query}' no MOS.\n\n→ Tente termos mais gerais"

    lines = [f"{len(secoes)} resultados para '{query}':", ""]

    for s in secoes:
        parte = f"[{s.parte}] " if s.parte else ""
        evt = f"({s.evento_codigo}) " if s.evento_codigo else ""
        lines.append(f"• {parte}{evt}{s.heading}")
        lines.append(f"  {_truncate(s.conteudo)}")
        lines.append("")

    lines.append("→ mos(mode='busca_secao', secao='<texto>', detail='full') para conteúdo completo")
    return "\n".join(lines)


def register_mos(server: FastMCP, get_repo: callable) -> None:
    """Registra tool mos no server."""

    @server.tool()
    async def mos(
        mode: Literal["get", "busca_secao"],
        evento: str | None = None,
        secao: str | None = None,
        detail: Literal["compact", "full"] = "compact",
    ) -> str:
        """Manual de Orientação do eSocial (seções por evento).

        Args:
            mode: "get" para seções de um evento, "busca_secao" para FTS.
            evento: Código do evento (ex: S-1200). Obrigatório para mode="get".
            secao: Texto para buscar. Obrigatório para mode="busca_secao".
            detail: "compact" (padrão) trunca conteúdo, "full" retorna completo.

        Returns:
            Seções MOS com heading, parte e conteúdo.
        """
        repo: EsocialRepository = get_repo()

        # mode="get": seções do evento
        if mode == "get":
            if not evento:
                return "Param obrigatório: evento (ex: S-1200)"

            secoes = await repo.get_mos(evento)
            if detail == "full":
                return _format_secoes_full(secoes)
            return _format_secoes_compact(secoes, evento)

        # mode="busca_secao": FTS no MOS
        if not secao:
            return "Param obrigatório: secao (texto para buscar)"

        secoes = await repo.busca_mos(secao)
        if detail == "full":
            return _format_secoes_full(secoes)
        return _format_busca_compact(secoes, secao)
