"""Tool versoes: Versões do leiaute eSocial.

Req 12.1: mode="atual" → versão ativa + data vigência
Req 12.2: mode="historico" → todas versões cronológicas
Req 12.3: mode="diff" → changelog entre versões de/para
"""

from __future__ import annotations

import json
from typing import TYPE_CHECKING, Literal

if TYPE_CHECKING:
    from fastmcp import FastMCP

    from especialista_esocial.core.repository import EsocialRepository
    from especialista_esocial.models.versao import VersaoModel


def _format_atual_compact(versao: VersaoModel) -> str:
    """Formata versão atual em prose compacta."""
    data = versao.data_vigencia.strftime("%d/%m/%Y") if versao.data_vigencia else "s/d"
    lines = [
        f"Versão atual: {versao.versao}",
        f"Vigência: {data}",
        "",
        "→ versoes(mode='historico') para todas versões",
    ]
    return "\n".join(lines)


def _format_atual_full(versao: VersaoModel) -> str:
    """Formata versão atual como JSON completo."""
    return json.dumps(versao.model_dump(mode="json"), ensure_ascii=False, indent=2)


def _format_historico_compact(versoes: list[VersaoModel]) -> str:
    """Formata histórico de versões em prose compacta."""
    if not versoes:
        return "Nenhuma versão registrada."

    lines = [f"{len(versoes)} versões do leiaute eSocial:", ""]

    for v in versoes:
        data = v.data_vigencia.strftime("%d/%m/%Y") if v.data_vigencia else "s/d"
        lines.append(f"• {v.versao} - vigência: {data}")

    lines.append("")
    lines.append("→ versoes(mode='diff', de='S-1.0', para='S-1.3') para changelog")
    return "\n".join(lines)


def _format_historico_full(versoes: list[VersaoModel]) -> str:
    """Formata histórico como JSON completo."""
    return json.dumps(
        [v.model_dump(mode="json") for v in versoes],
        ensure_ascii=False,
        indent=2,
    )


def _format_diff_compact(de: str, para: str, changelog: dict) -> str:
    """Formata diff entre versões em prose compacta."""
    if not changelog:
        return f"Sem alterações registradas entre {de} e {para}."

    lines = [f"Changelog {de} → {para}:", ""]

    # Eventos adicionados
    adicionados = changelog.get("adicionados", [])
    if adicionados:
        lines.append(f"Adicionados ({len(adicionados)}):")
        for evt in adicionados[:5]:
            lines.append(f"  + {evt}")
        if len(adicionados) > 5:
            lines.append(f"  ... +{len(adicionados) - 5}")
        lines.append("")

    # Eventos removidos
    removidos = changelog.get("removidos", [])
    if removidos:
        lines.append(f"Removidos ({len(removidos)}):")
        for evt in removidos[:5]:
            lines.append(f"  - {evt}")
        if len(removidos) > 5:
            lines.append(f"  ... +{len(removidos) - 5}")
        lines.append("")

    # Eventos alterados
    alterados = changelog.get("alterados", [])
    if alterados:
        lines.append(f"Alterados ({len(alterados)}):")
        for evt in alterados[:5]:
            lines.append(f"  ~ {evt}")
        if len(alterados) > 5:
            lines.append(f"  ... +{len(alterados) - 5}")
        lines.append("")

    # Resumo adicional se presente
    resumo = changelog.get("resumo")
    if resumo:
        lines.append(f"Resumo: {resumo}")

    return "\n".join(lines)


def _format_diff_full(de: str, para: str, changelog: dict) -> str:
    """Formata diff como JSON completo."""
    return json.dumps(
        {"de": de, "para": para, "changelog": changelog},
        ensure_ascii=False,
        indent=2,
    )


def register_versoes(server: FastMCP, get_repo: callable) -> None:
    """Registra tool versoes no server."""

    @server.tool()
    async def versoes(
        mode: Literal["atual", "historico", "diff"],
        de: str | None = None,
        para: str | None = None,
        detail: Literal["compact", "full"] = "compact",
    ) -> str:
        """Versões do leiaute eSocial e changelogs.

        Args:
            mode: "atual" versão ativa, "historico" todas, "diff" changelog entre versões.
            de: Versão origem para diff (ex: S-1.0). Obrigatório para mode="diff".
            para: Versão destino para diff (ex: S-1.3). Obrigatório para mode="diff".
            detail: "compact" (padrão) resumo, "full" JSON completo.

        Returns:
            Versões do leiaute com datas de vigência e changelogs.
        """
        repo: EsocialRepository = get_repo()

        # mode="atual": versão ativa
        if mode == "atual":
            versao = await repo.get_versao_atual()
            if not versao:
                return "Nenhuma versão registrada."
            if detail == "full":
                return _format_atual_full(versao)
            return _format_atual_compact(versao)

        # mode="historico": todas versões cronológicas
        if mode == "historico":
            items = await repo.list_versoes()
            if detail == "full":
                return _format_historico_full(items)
            return _format_historico_compact(items)

        # mode="diff": changelog entre versões
        if not de:
            return "Param obrigatório: de (versão origem, ex: S-1.0)"
        if not para:
            return "Param obrigatório: para (versão destino, ex: S-1.3)"

        changelog = await repo.get_diff_versoes(de, para)
        if changelog is None:
            # Verifica se versões existem
            versoes_list = await repo.list_versoes()
            disponiveis = [v.versao for v in versoes_list]
            if de.upper() not in [v.upper() for v in disponiveis]:
                return f"Versão não encontrada: '{de}'. Disponíveis: {', '.join(disponiveis)}"
            if para.upper() not in [v.upper() for v in disponiveis]:
                return f"Versão não encontrada: '{para}'. Disponíveis: {', '.join(disponiveis)}"
            return f"Sem changelog disponível para {de} → {para}."

        if detail == "full":
            return _format_diff_full(de, para, changelog)
        return _format_diff_compact(de, para, changelog)
