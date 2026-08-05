"""Tool busca: Busca híbrida vetorial + FTS.

Usa embeddings via Ollama + FTS com RRF merge para máxima precisão.
Cache em dois níveis (memória + PostgreSQL) para performance.
"""

from __future__ import annotations

import json
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from fastmcp import FastMCP

    from especialista_esocial.core.repository import EsocialRepository
    from especialista_esocial.infra.embeddings import EmbeddingService

# Módulos válidos para busca (usado em testes)
VALID_MODULOS = ["eventos", "campos_xsd", "regras", "tabelas", "enums", "tipos", "mos"]


def _format_results_compact(results: list) -> str:
    """Formata resultados em prose compacta.
    
    Aceita list[dict] ou list[SearchResult].
    """
    if not results:
        return "\n".join([
            "0 resultados.",
            "",
            "Sugestões:",
            "• Tente termos mais específicos do eSocial",
            "• Use nomes de eventos (S-1200, S-2200)",
            "• Use nomes de campos (cpfTrab, vrSalFx)",
        ])

    lines = [f"{len(results)} resultado(s):", ""]
    for r in results:
        # Suporta dict e Pydantic models
        if hasattr(r, "model_dump"):
            r = r.model_dump()
        preview = r.get("preview") or ""
        if len(preview) > 100:
            preview = preview[:100] + "..."
        tabela = r.get("tabela") or r.get("modulo") or "?"
        lines.append(f"• [{tabela}] {r['ref']}")
        if preview:
            lines.append(f"  {preview}")
        score = r.get("score") or r.get("rrf_score") or 0
        lines.append(f"  score: {score:.4f}")
    
    lines.extend([
        "",
        "→ eventos(mode='get', evento='<codigo>') para detalhes",
        "→ xsd(mode='get', evento='<codigo>') para campos XSD",
        "→ regras(mode='get', nome='<REGRA_*>') para regras",
    ])
    
    return "\n".join(lines)


def _format_results_full(results: list) -> str:
    """Formata resultados como JSON completo.
    
    Aceita list[dict] ou list[SearchResult].
    """
    # Converte Pydantic models para dict
    data = [r.model_dump() if hasattr(r, "model_dump") else r for r in results]
    return json.dumps(data, ensure_ascii=False, indent=2)


def register_busca(server: FastMCP, get_repo: callable, get_embedding_service: callable) -> None:
    """Registra tool busca no server."""

    @server.tool()
    async def busca(
        query: str,
        limit: int = 10,
    ) -> str:
        """Busca híbrida: semântica (vetorial) + textual (FTS).

        Combina embeddings com busca full-text usando RRF para máxima precisão.
        Ideal para perguntas naturais sobre eSocial.

        Args:
            query: Pergunta ou descrição do que buscar.
            limit: Número máximo de resultados (default: 10).

        Returns:
            Resultados rankeados por relevância combinada.

        Examples:
            busca("campos de remuneração")
            busca("regras de afastamento do trabalhador")
            busca("como validar CNPJ")
        """
        if not query or not query.strip():
            return "Query vazia. Exemplo: busca(query='campos de remuneração do trabalhador')"

        repo: EsocialRepository = get_repo()
        emb_service: EmbeddingService = get_embedding_service()

        # Gerar embedding da query (com contexto eSocial + cache)
        embedding = await emb_service.get_embedding(query.strip(), add_context=True)
        
        # Busca híbrida (vetorial + FTS com RRF)
        results = await repo.busca_hibrida_v2(query.strip(), embedding, limit)

        return _format_results_compact(results)
