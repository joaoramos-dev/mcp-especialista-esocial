"""Tool contexto: Contexto completo agregado (eSocial × Conversor).

Req 14.1: agregar eventos + xsd + regras + relacoes
Req 14.2: HATEOAS hints para navegação profunda
Req 14.3: detail="compact" → campos críticos
Req 14.4: detail="full" → tudo
"""

from __future__ import annotations

import json
from typing import TYPE_CHECKING, Literal

if TYPE_CHECKING:
    from fastmcp import FastMCP

    from especialista_esocial.models.evento import EventoModel
    from especialista_esocial.models.regra import RegraModel
    from especialista_esocial.models.relacao import RelacaoChain
    from especialista_esocial.models.xsd import CampoXSD
    from especialista_esocial.core.repository import EsocialRepository


def _format_compact(
    evt: EventoModel,
    campos: list[CampoXSD],
    regras: list[RegraModel],
    chain: RelacaoChain,
) -> str:
    """Formata contexto agregado em prose compacta."""
    lines = [
        f"═══ CONTEXTO: {evt.codigo} ═══",
        "",
        f"📋 {evt.desc}",
        f"Status: {evt.status}",
    ]

    # Pré-requisitos
    if evt.prerequisitos:
        lines.append(f"Pré-req: {', '.join(evt.prerequisitos)}")

    lines.append("")

    # XSD resumido
    grupos = [c for c in campos if c.tipo == "G"]
    elementos = [c for c in campos if c.tipo == "E"]
    atributos = [c for c in campos if c.tipo == "A"]
    obrigatorios = [c for c in campos if c.obrig == "Sim"]

    lines.append(f"📁 XSD: {len(campos)} campos ({len(grupos)}G {len(elementos)}E {len(atributos)}A)")
    lines.append(f"   Obrigatórios: {len(obrigatorios)}")

    # Grupos principais (top-level)
    top_grupos = [c.nome for c in grupos if not c.parent][:5]
    if top_grupos:
        lines.append(f"   Grupos raiz: {', '.join(top_grupos)}")

    lines.append("")

    # Regras
    lines.append(f"📜 Regras: {len(regras)}")
    if regras:
        # Mostrar até 5 regras mais importantes
        for r in regras[:5]:
            lines.append(f"   • {r.nome}")
        if len(regras) > 5:
            lines.append(f"   ... +{len(regras) - 5}")

    lines.append("")

    # Relações
    lines.append("🔗 Relações:")
    if chain.predecessores:
        lines.append(f"   ← Predecessores ({len(chain.predecessores)}): {', '.join(chain.predecessores[:5])}")
        if len(chain.predecessores) > 5:
            lines[-1] += f" +{len(chain.predecessores) - 5}"
    else:
        lines.append("   ← Predecessores: nenhum (evento raiz)")

    if chain.dependentes:
        lines.append(f"   → Dependentes ({len(chain.dependentes)}): {', '.join(chain.dependentes[:5])}")
        if len(chain.dependentes) > 5:
            lines[-1] += f" +{len(chain.dependentes) - 5}"
    else:
        lines.append("   → Dependentes: nenhum")

    # HATEOAS hints
    lines.extend([
        "",
        "═══ NAVEGAÇÃO ═══",
        f"→ xsd(mode='get', evento='{evt.codigo}') para campos detalhados",
        f"→ regras(mode='by_evento', evento='{evt.codigo}') para regras completas",
        f"→ mos(mode='get', evento='{evt.codigo}') para Manual de Orientação",
        f"→ relacoes(mode='chain', evento='{evt.codigo}') para cadeia completa",
    ])

    return "\n".join(lines)


def _format_full(
    evt: EventoModel,
    campos: list[CampoXSD],
    regras: list[RegraModel],
    chain: RelacaoChain,
) -> str:
    """Formata contexto agregado como JSON completo."""
    data = {
        "evento": evt.model_dump(),
        "xsd": {
            "total": len(campos),
            "campos": [c.model_dump() for c in campos],
        },
        "regras": {
            "total": len(regras),
            "items": [r.model_dump() for r in regras],
        },
        "relacoes": chain.model_dump(),
        "hints": {
            "xsd_detalhes": f"xsd(mode='get', evento='{evt.codigo}', detail='full')",
            "regras_detalhes": f"regras(mode='by_evento', evento='{evt.codigo}')",
            "mos": f"mos(mode='get', evento='{evt.codigo}')",
            "relacoes_chain": f"relacoes(mode='chain', evento='{evt.codigo}')",
        },
    }
    return json.dumps(data, ensure_ascii=False, indent=2)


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


def register_contexto(server: FastMCP, get_repo: callable) -> None:
    """Registra tool contexto no server."""

    @server.tool()
    async def contexto(
        evento: str,
        detail: Literal["compact", "full"] = "compact",
    ) -> str:
        """Contexto completo: eSocial × Conversor (agregado).

        Agrega dados de eventos, xsd, regras e relações em uma única resposta.

        Args:
            evento: Código do evento (ex: S-1200).
            detail: "compact" (campos críticos) ou "full" (JSON completo).

        Returns:
            Visão integrada do evento com HATEOAS hints para navegação.
        """
        repo: EsocialRepository = get_repo()

        # Buscar evento
        evt = await repo.get_evento(evento)
        if evt is None:
            sugestoes = await repo.get_eventos_similares(evento, limit=3)
            return _format_not_found(evento, sugestoes)

        # Agregar dados em paralelo seria ideal, mas asyncio.gather
        # adiciona complexidade. Queries são rápidas, faço sequencial.
        campos = await repo.get_xsd_campos(evento)
        regras = await repo.get_regras_by_evento(evento)
        chain = await repo.get_relacoes_chain(evento)

        if detail == "full":
            return _format_full(evt, campos, regras, chain)
        return _format_compact(evt, campos, regras, chain)
