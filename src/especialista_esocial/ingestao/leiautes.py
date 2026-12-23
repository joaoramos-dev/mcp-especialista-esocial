"""Camada estruturada dos anexos do leiaute: regras e tabelas de domínio (docs/arquitetura.md, F4).

Roda depois da varredura. Trata só as fontes de anexos (ver `leiaute.classificar`) cuja versão
vigente ainda não foi estruturada; é retomável e idempotente. Uma extração que falha fica
registrada com o erro e só é tentada de novo quando o documento mudar.
"""

from __future__ import annotations

import asyncio
import json
import logging
from dataclasses import dataclass, field

import asyncpg

from especialista_esocial.ingestao.leiaute import Regra, Tabela, classificar, extrair
from especialista_esocial.ingestao.originais import PastaOriginais

logger = logging.getLogger(__name__)


@dataclass
class ResumoLeiautes:
    documentos: int = 0
    regras: int = 0
    tabelas: int = 0
    erros: dict[str, str] = field(default_factory=dict)  # url → motivo


_CANDIDATOS_SQL = r"""
    SELECT f.id AS fonte_id, f.url, v.id AS versao_id, v.caminho_original
    FROM fontes f
    JOIN documentos_versao v ON v.fonte_id = f.id AND v.vigente
    WHERE f.status = 'ativo'
      AND f.url ~* '(regras|tabelas)'
      AND v.caminho_original IS NOT NULL
      AND NOT EXISTS (SELECT 1 FROM leiaute_docs d WHERE d.fonte_id = f.id AND d.versao_id = v.id)
    ORDER BY f.id
"""


async def atualizar_leiautes(pool: asyncpg.Pool, originais: PastaOriginais) -> ResumoLeiautes:
    resumo = ResumoLeiautes()
    for c in await pool.fetch(_CANDIDATOS_SQL):
        tipo = classificar(c["url"])
        if tipo is None:
            continue
        try:
            conteudo = originais.ler(c["caminho_original"])
            # pypdf é lento (segundos por anexo): fora do loop de eventos
            meta, itens = await asyncio.to_thread(extrair, tipo, c["url"], conteudo)
        except Exception as e:
            erro = f"{type(e).__name__}: {e}"[:500]
            logger.warning("Anexo não estruturado %s: %s", c["url"], erro)
            resumo.erros[c["url"]] = erro
            await _gravar_erro(pool, c, tipo, erro)
            continue
        async with pool.acquire() as conn, conn.transaction():
            await conn.execute("DELETE FROM leiaute_docs WHERE fonte_id = $1", c["fonte_id"])
            doc_id = await conn.fetchval(
                """INSERT INTO leiaute_docs (fonte_id, versao_id, tipo, formato, versao_leiaute,
                       nt_ano, nt_numero, rev, rev_data, beta)
                   VALUES ($1, $2, $3, $4, $5, $6, $7, $8, $9, $10) RETURNING id""",
                c["fonte_id"],
                c["versao_id"],
                tipo,
                meta.formato,
                meta.versao,
                meta.nt[0] if meta.nt else None,
                meta.nt[1] if meta.nt else None,
                meta.rev,
                meta.rev_data,
                meta.beta,
            )
            if tipo == "regras":
                await _gravar_regras(conn, doc_id, itens)
                resumo.regras += len(itens)
            else:
                await _gravar_tabelas(conn, doc_id, itens)
                resumo.tabelas += len(itens)
        resumo.documentos += 1
    return resumo


async def _gravar_erro(pool: asyncpg.Pool, c, tipo: str, erro: str) -> None:
    formato = "html" if c["url"].lower().endswith(".html") else "pdf"
    async with pool.acquire() as conn, conn.transaction():
        await conn.execute("DELETE FROM leiaute_docs WHERE fonte_id = $1", c["fonte_id"])
        await conn.execute(
            "INSERT INTO leiaute_docs (fonte_id, versao_id, tipo, formato, erro) VALUES ($1, $2, $3, $4, $5)",
            c["fonte_id"],
            c["versao_id"],
            tipo,
            formato,
            erro,
        )


async def _gravar_regras(conn: asyncpg.Connection, doc_id: int, regras: list[Regra]) -> None:
    await conn.executemany(
        "INSERT INTO regras (leiaute_id, nome, descricao, eventos) VALUES ($1, $2, $3, $4)"
        " ON CONFLICT DO NOTHING",
        [(doc_id, r.nome, r.descricao, r.eventos) for r in regras],
    )


async def _gravar_tabelas(conn: asyncpg.Connection, doc_id: int, tabelas: list[Tabela]) -> None:
    await conn.executemany(
        "INSERT INTO tabelas (leiaute_id, numero, nome, colunas, linhas, texto)"
        " VALUES ($1, $2, $3, $4, $5::text::jsonb, $6) ON CONFLICT DO NOTHING",
        [
            (doc_id, t.numero, t.nome, t.colunas, json.dumps(t.linhas, ensure_ascii=False), t.texto)
            for t in tabelas
        ],
    )
