"""Escrita da camada genérica no Postgres. Usado só pela varredura."""

from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Any

import asyncpg

from especialista_esocial.ingestao.trechos import Trecho


@dataclass(frozen=True)
class NovaVersao:
    sha256: str
    tamanho: int
    content_type: str
    caminho_original: str | None
    status_extracao: str
    erro: str | None
    publicado_em: str | None
    trechos: list[Trecho]


def _sem_nul(texto: str | None) -> str | None:
    """Rede de segurança: Postgres recusa o byte NUL em colunas TEXT."""
    return texto.replace("\x00", "") if texto else texto


class Registro:
    def __init__(self, pool: asyncpg.Pool) -> None:
        self.pool = pool

    async def iniciar_varredura(self) -> int:
        return await self.pool.fetchval("INSERT INTO varreduras DEFAULT VALUES RETURNING id")

    async def finalizar_varredura(
        self, varredura_id: int, status: str, contagens: dict[str, int], detalhes: dict[str, Any]
    ) -> None:
        await self.pool.execute(
            """
            UPDATE varreduras SET finalizada_em = NOW(), status = $2,
                novos = $3, alterados = $4, inalterados = $5, retirados = $6, falhas = $7,
                detalhes = $8::text::jsonb  -- texto: independe do codec JSON do pool
            WHERE id = $1
            """,
            varredura_id,
            status,
            contagens["novos"],
            contagens["alterados"],
            contagens["inalterados"],
            contagens["retirados"],
            contagens["falhas"],
            json.dumps(detalhes, ensure_ascii=False),
        )

    async def fonte(self, url: str) -> dict | None:
        """Fonte com o hash da versão vigente (ou None se a URL é nova)."""
        row = await self.pool.fetchrow(
            """
            SELECT f.id, f.status, f.titulo, v.sha256, v.status_extracao
            FROM fontes f
            LEFT JOIN documentos_versao v ON v.fonte_id = f.id AND v.vigente
            WHERE f.url = $1
            """,
            url,
        )
        return dict(row) if row else None

    async def marcar_vista(self, fonte_id: int, titulo: str | None) -> None:
        await self.pool.execute(
            """
            UPDATE fontes SET ultima_captura = NOW(), status = 'ativo', retirado_em = NULL,
                titulo = COALESCE(NULLIF($2, ''), titulo)
            WHERE id = $1
            """,
            fonte_id,
            titulo,
        )

    async def reclassificar(self, classificar) -> int:
        """Aplica a classificação atual a todas as fontes; devolve quantas mudaram de tipo.

        O tipo só é gravado quando o conteúdo muda, então uma regra nova em
        `escopo.classificar` não chegaria aos documentos que já estão na base.
        """
        rows = await self.pool.fetch("SELECT id, url, tipo_doc, titulo FROM fontes")
        mudancas = [
            (r["id"], tipo)
            for r in rows
            if (tipo := classificar(r["url"], r["titulo"] or "")) != r["tipo_doc"]
        ]
        if mudancas:
            await self.pool.executemany("UPDATE fontes SET tipo_doc = $2 WHERE id = $1", mudancas)
        return len(mudancas)

    async def marcar_filhos_vistos(self, origem_id: int) -> list[int]:
        """Itens de um ZIP inalterado continuam presentes (recursivo para ZIPs aninhados)."""
        rows = await self.pool.fetch(
            """
            WITH RECURSIVE filhos AS (
                SELECT id FROM fontes WHERE origem_id = $1
                UNION ALL
                SELECT f.id FROM fontes f JOIN filhos ON f.origem_id = filhos.id
            )
            UPDATE fontes SET ultima_captura = NOW(), status = 'ativo', retirado_em = NULL
            WHERE id IN (SELECT id FROM filhos)
            RETURNING id
            """,
            origem_id,
        )
        return [r["id"] for r in rows]

    async def gravar_versao(
        self,
        url: str,
        tipo_doc: str,
        titulo: str | None,
        origem_id: int | None,
        versao: NovaVersao,
    ) -> int:
        """Cria/atualiza a fonte e grava a versão nova como vigente, com seus trechos, numa transação."""
        async with self.pool.acquire() as conn, conn.transaction():
            fonte_id = await conn.fetchval(
                """
                INSERT INTO fontes (url, tipo_doc, origem_id, titulo)
                VALUES ($1, $2, $3, NULLIF($4, ''))
                ON CONFLICT (url) DO UPDATE SET
                    tipo_doc = EXCLUDED.tipo_doc,
                    origem_id = COALESCE(EXCLUDED.origem_id, fontes.origem_id),
                    titulo = COALESCE(EXCLUDED.titulo, fontes.titulo),
                    status = 'ativo', retirado_em = NULL, ultima_captura = NOW()
                RETURNING id
                """,
                url,
                tipo_doc,
                origem_id,
                _sem_nul(titulo),
            )
            await conn.execute(
                "UPDATE documentos_versao SET vigente = FALSE WHERE fonte_id = $1 AND vigente",
                fonte_id,
            )
            # um conteúdo antigo que volta reaproveita a versão já gravada
            versao_id = await conn.fetchval(
                """
                INSERT INTO documentos_versao
                    (fonte_id, sha256, tamanho, content_type, caminho_original, publicado_em,
                     status_extracao, erro, vigente)
                VALUES ($1, $2, $3, $4, $5, $6, $7, $8, TRUE)
                ON CONFLICT (fonte_id, sha256) DO UPDATE SET
                    vigente = TRUE, capturado_em = NOW(),
                    status_extracao = EXCLUDED.status_extracao, erro = EXCLUDED.erro
                RETURNING id
                """,
                fonte_id,
                versao.sha256,
                versao.tamanho,
                versao.content_type,
                versao.caminho_original,
                versao.publicado_em,
                versao.status_extracao,
                _sem_nul(versao.erro),
            )
            await conn.execute("DELETE FROM trechos WHERE versao_id = $1", versao_id)
            if versao.trechos:
                await conn.executemany(
                    "INSERT INTO trechos (versao_id, ordem, secao, texto) VALUES ($1, $2, $3, $4)",
                    [
                        (versao_id, i, _sem_nul(t.secao), _sem_nul(t.texto))
                        for i, t in enumerate(versao.trechos)
                    ],
                )
            return fonte_id

    async def retirar_ausentes(self, vistos: set[int]) -> list[str]:
        """Marca como retiradas as fontes ativas que não apareceram nesta varredura."""
        rows = await self.pool.fetch(
            """
            UPDATE fontes SET status = 'retirado', retirado_em = NOW()
            WHERE status = 'ativo' AND NOT (id = ANY($1::int[]))
            RETURNING url
            """,
            list(vistos),
        )
        return sorted(r["url"] for r in rows)
