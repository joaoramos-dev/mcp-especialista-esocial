"""Preenche `trechos.embedding` para a busca semântica (docs/arquitetura.md, F2).

Roda depois da varredura e é retomável: só trata trechos sem embedding. Cada texto
distinto (`conteudo_md5`) é enviado ao modelo uma vez; cópias recebem o mesmo vetor,
inclusive cópias novas de um texto que já tinha embedding.
"""

from __future__ import annotations

import logging
import time
from dataclasses import dataclass

import asyncpg

from especialista_esocial.infra.embeddings import Embedder, ErroEmbedding, vetor_sql

logger = logging.getLogger(__name__)

LOTE = 64  # no nomic-embed-text em CPU (4 núcleos): 4,6 textos/s com 64, 3,6/s com 32

# Ordem de geração: a busca melhora primeiro para a norma atual. Numa base inteira, em CPU, a rodada
# leva horas; quem consulta no meio dela já acha por sentido os documentos do S-1.3.
# Versão pelo nome ou título do documento, como em core.documentos.versao_documento:
# 0 = S-1.3, 1 = S-1.0 a S-1.2, 2 = sem versão (páginas, FAQ, manuais do usuário), 3 = leiautes 2.x.
_PENDENTES_SQL = r"""
    WITH prioridade AS (
        SELECT t.conteudo_md5, MIN(CASE
            WHEN d ~ '(^|[^a-z0-9])s-?1[.-]3([^0-9]|$)' THEN 0
            WHEN d ~ '(^|[^a-z0-9])s-?1[.-][0-2]([^0-9]|$)' THEN 1
            WHEN d ~ '(^|[^0-9./])2[.-][0-9]([^0-9/]|$)' THEN 3
            ELSE 2 END) AS p
        FROM trechos t
        JOIN documentos_versao v ON v.id = t.versao_id
        JOIN fontes f ON f.id = v.fonte_id,
        LATERAL (SELECT lower(regexp_replace(f.url, '^.*/', '') || ' ' || COALESCE(f.titulo, '')) AS d) nome
        WHERE t.embedding IS NULL
        GROUP BY t.conteudo_md5
        ORDER BY p, t.conteudo_md5
        LIMIT $1
    )
    SELECT DISTINCT ON (t.conteudo_md5) t.conteudo_md5, t.secao, t.texto, pr.p
    FROM prioridade pr JOIN trechos t ON t.conteudo_md5 = pr.conteudo_md5 AND t.embedding IS NULL
    ORDER BY t.conteudo_md5
"""


@dataclass
class ResumoEmbeddings:
    gerados: int = 0  # textos distintos enviados ao modelo
    reaproveitados: int = 0  # trechos que receberam um vetor já existente
    restantes: int = 0  # trechos ainda sem embedding ao final
    erro: str | None = None


async def _reaproveitar(pool: asyncpg.Pool) -> int:
    """Copia vetores já calculados para trechos novos com o mesmo conteúdo."""
    status = await pool.execute(
        """
        UPDATE trechos t SET embedding = e.embedding
        FROM (
            SELECT DISTINCT ON (conteudo_md5) conteudo_md5, embedding
            FROM trechos
            WHERE embedding IS NOT NULL
              AND conteudo_md5 IN (SELECT conteudo_md5 FROM trechos WHERE embedding IS NULL)
        ) e
        WHERE t.conteudo_md5 = e.conteudo_md5 AND t.embedding IS NULL
        """
    )
    return int(status.split()[-1])


async def gerar_embeddings(
    pool: asyncpg.Pool,
    embedder: Embedder,
    lote: int = LOTE,
    limite: int | None = None,
) -> ResumoEmbeddings:
    """Gera embeddings pendentes. `limite`: no máximo tantos textos distintos (para testes e rodadas curtas).

    Falha do modelo interrompe a rodada sem perder o que já foi gravado; o resumo traz o erro.
    """
    resumo = ResumoEmbeddings(reaproveitados=await _reaproveitar(pool))
    inicio = time.monotonic()
    while limite is None or resumo.gerados < limite:
        tamanho = lote if limite is None else min(lote, limite - resumo.gerados)
        pendentes = await pool.fetch(_PENDENTES_SQL, tamanho)
        if not pendentes:
            break
        textos = [f"{p['secao']}\n{p['texto']}" if p["secao"] else p["texto"] for p in pendentes]
        try:
            vetores = await embedder.documentos(textos)
        except ErroEmbedding as e:
            resumo.erro = str(e)
            logger.warning("Embeddings interrompidos: %s", e)
            break
        async with pool.acquire() as conn, conn.transaction():
            await conn.executemany(
                "UPDATE trechos SET embedding = $2::vector WHERE conteudo_md5 = $1 AND embedding IS NULL",
                [(p["conteudo_md5"], vetor_sql(v)) for p, v in zip(pendentes, vetores, strict=True)],
            )
        resumo.gerados += len(pendentes)
        if resumo.gerados % (lote * 50) == 0:
            taxa = resumo.gerados / max(time.monotonic() - inicio, 1e-6)
            logger.info("Embeddings: %d textos (%.1f/s)", resumo.gerados, taxa)

    resumo.restantes = await pool.fetchval("SELECT COUNT(*) FROM trechos WHERE embedding IS NULL")
    return resumo
