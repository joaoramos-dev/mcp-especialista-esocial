"""Tool xsd: Estrutura XML dos eventos (campos, tipos, validações).

Req 4.1: mode="get" → campos XSD do evento
Req 4.2: mode="campo" → buscar campo por nome em todos eventos
Req 4.3: CampoXSD com todos campos obrigatórios
Req 4.4: detail="compact" → tree view hierárquico
Req 4.5: detail="full" → JSON completo
"""

from __future__ import annotations

import json
from collections import defaultdict
from typing import TYPE_CHECKING, Literal

if TYPE_CHECKING:
    from fastmcp import FastMCP

    from especialista_esocial.models.xsd import CampoXSD
    from especialista_esocial.core.repository import EsocialRepository


def _build_tree(campos: list[CampoXSD]) -> str:
    """Constrói tree view hierárquico dos campos."""
    if not campos:
        return "Nenhum campo encontrado."

    # Agrupa por parent
    by_parent: dict[str, list[CampoXSD]] = defaultdict(list)
    for c in campos:
        by_parent[c.parent].append(c)

    lines: list[str] = []

    def render(parent: str, indent: int) -> None:
        for campo in by_parent.get(parent, []):
            prefix = "  " * indent
            tipo_char = {"G": "📁", "E": "📄", "A": "🔖"}.get(campo.tipo, "•")
            obrig = "*" if campo.obrig == "Sim" else ""
            lines.append(f"{prefix}{tipo_char} {campo.nome}{obrig} [{campo.ocorrencia}]")
            # Recursivo para filhos
            render(campo.nome, indent + 1)

    # Começa pelos campos sem parent (raiz)
    render("", 0)

    return "\n".join(lines)


def _format_campos_compact(evento: str, campos: list[CampoXSD]) -> str:
    """Formata campos em tree view compacto."""
    tree = _build_tree(campos)
    lines = [
        f"[{evento}] Estrutura XSD ({len(campos)} campos)",
        "",
        "Legenda: 📁=Grupo 📄=Elemento 🔖=Atributo *=Obrigatório",
        "",
        tree,
        "",
        f"→ xsd(mode='get', evento='{evento}', detail='full') para JSON completo",
        "→ xsd(mode='campo', campo='<nome>') para buscar campo específico",
    ]
    return "\n".join(lines)


def _format_campos_full(campos: list[CampoXSD]) -> str:
    """Formata campos como JSON completo."""
    return json.dumps(
        [c.model_dump() for c in campos],
        ensure_ascii=False,
        indent=2,
    )


def _format_busca_compact(results: list[tuple[str, CampoXSD]]) -> str:
    """Formata resultados de busca em formato compacto."""
    if not results:
        return "Nenhum campo encontrado."

    # Agrupa por evento
    by_evento: dict[str, list[CampoXSD]] = defaultdict(list)
    for evento, campo in results:
        by_evento[evento].append(campo)

    lines = [f"Encontrados {len(results)} campos em {len(by_evento)} eventos:", ""]
    for evento, campos in sorted(by_evento.items()):
        lines.append(f"[{evento}]")
        for c in campos:
            tipo_char = {"G": "📁", "E": "📄", "A": "🔖"}.get(c.tipo, "•")
            obrig = "*" if c.obrig == "Sim" else ""
            parent_info = f" (em {c.parent})" if c.parent else ""
            lines.append(f"  {tipo_char} {c.nome}{obrig} [{c.ocorrencia}]{parent_info}")
        lines.append("")

    lines.append("→ xsd(mode='get', evento='<codigo>') para estrutura completa")
    return "\n".join(lines)


def _format_busca_full(results: list[tuple[str, CampoXSD]]) -> str:
    """Formata resultados de busca como JSON completo."""
    data = [
        {"evento": evento, **campo.model_dump()}
        for evento, campo in results
    ]
    return json.dumps(data, ensure_ascii=False, indent=2)


def register_xsd(server: FastMCP, get_repo: callable) -> None:
    """Registra tool xsd no server."""

    @server.tool()
    async def xsd(
        mode: Literal["get", "campo"],
        evento: str | None = None,
        campo: str | None = None,
        detail: Literal["compact", "full"] = "compact",
    ) -> str:
        """Estrutura XML dos eventos (campos, tipos, validações).

        Args:
            mode: "get" para campos de um evento, "campo" para buscar campo por nome.
            evento: Código do evento (ex: S-1200). Obrigatório para mode="get".
            campo: Nome do campo a buscar. Obrigatório para mode="campo".
            detail: "compact" (tree view) ou "full" (JSON completo).

        Returns:
            Estrutura XSD do evento ou resultados da busca de campo.
        """
        repo: EsocialRepository = get_repo()

        if mode == "get":
            if not evento:
                return "Param obrigatório: evento (ex: S-1200)"

            campos = await repo.get_xsd_campos(evento)
            if not campos:
                # Verifica se evento existe
                evt = await repo.get_evento(evento)
                if evt is None:
                    sugestoes = await repo.get_eventos_similares(evento, limit=3)
                    msg = f"Evento '{evento}' não encontrado."
                    if sugestoes:
                        msg += f" Similares: {', '.join(sugestoes)}"
                    return msg
                return f"Evento '{evento}' não possui campos XSD cadastrados."

            if detail == "full":
                return _format_campos_full(campos)
            return _format_campos_compact(evento.upper(), campos)

        # mode="campo"
        if not campo:
            return "Param obrigatório: campo (ex: cpfTrab)"

        results = await repo.busca_campo(campo)
        if not results:
            return f"Campo '{campo}' não encontrado em nenhum evento."

        if detail == "full":
            return _format_busca_full(results)
        return _format_busca_compact(results)
