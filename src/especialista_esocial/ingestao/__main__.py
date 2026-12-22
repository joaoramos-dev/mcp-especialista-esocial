"""Roda a varredura e gera os embeddings: `python -m especialista_esocial.ingestao`.

Variáveis: DATABASE_URL (obrigatória), ORIGINAIS_DIR (padrão ./originais),
OLLAMA_HOST (padrão http://localhost:11434).
Sai com código 1 se a varredura falhar, para o agendador registrar o erro. Ollama fora
do ar não é falha: a busca continua textual e os embeddings saem na próxima execução.
"""

from __future__ import annotations

import argparse
import asyncio
import logging
import os
import sys

import asyncpg
from dotenv import load_dotenv

from especialista_esocial.infra.embeddings import OllamaEmbedder
from especialista_esocial.ingestao.embeddings import gerar_embeddings
from especialista_esocial.ingestao.escopo import SEMENTES
from especialista_esocial.ingestao.fetcher import HttpFetcher
from especialista_esocial.ingestao.originais import PastaOriginais
from especialista_esocial.ingestao.varredura import MAX_URLS, varrer


async def _main(args: argparse.Namespace) -> int:
    dsn = os.environ.get("DATABASE_URL")
    if not dsn:
        print("DATABASE_URL não definida", file=sys.stderr)
        return 2
    pool = await asyncpg.create_pool(dsn, min_size=1, max_size=4)
    try:
        codigo = 0 if args.so_embeddings else await _varrer(pool, args)
        if not args.sem_embeddings:
            await _embeddings(pool)
    finally:
        await pool.close()
    return codigo


async def _varrer(pool: asyncpg.Pool, args: argparse.Namespace) -> int:
    fetcher = HttpFetcher(intervalo=args.intervalo)
    try:
        rel = await varrer(
            pool,
            fetcher,
            PastaOriginais(os.environ.get("ORIGINAIS_DIR", "originais")),
            sementes=tuple(args.semente) or SEMENTES,
            max_urls=args.max_urls,
            retirar=not args.semente,  # sementes próprias = varredura parcial
        )
    finally:
        await fetcher.close()

    c = rel.contagens()
    print(
        f"Varredura {rel.varredura_id}: {rel.status} | novos {c['novos']} | alterados {c['alterados']}"
        f" | inalterados {c['inalterados']} | retirados {c['retirados']} | falhas {c['falhas']}"
    )
    if rel.retirada_suspensa:
        print(f"Retirada suspensa: {rel.retirada_suspensa}")
    for url, erro in list(rel.falhas.items())[:20]:
        print(f"  falha: {url} → {erro}")
    return 0 if rel.status == "concluida" else 1


async def _embeddings(pool: asyncpg.Pool) -> None:
    embedder = OllamaEmbedder()
    try:
        r = await gerar_embeddings(pool, embedder)
    finally:
        await embedder.close()
    print(f"Embeddings: {r.gerados} gerados | {r.reaproveitados} reaproveitados | {r.restantes} pendentes")
    if r.erro:
        print(f"  Embeddings interrompidos ({r.erro}); a busca segue textual para o que faltou.")


def main() -> None:
    load_dotenv()
    parser = argparse.ArgumentParser(description="Varredura da documentação do eSocial no gov.br")
    parser.add_argument("--semente", action="append", default=[], help="URL inicial (repetível)")
    parser.add_argument("--max-urls", type=int, default=MAX_URLS)
    parser.add_argument("--intervalo", type=float, default=1.0, help="segundos entre requisições")
    grupo = parser.add_mutually_exclusive_group()
    grupo.add_argument("--sem-embeddings", action="store_true", help="só a varredura")
    grupo.add_argument("--so-embeddings", action="store_true", help="só gera os embeddings pendentes")
    parser.add_argument("-v", "--verbose", action="store_true")
    args = parser.parse_args()
    logging.basicConfig(
        level=logging.INFO if args.verbose else logging.WARNING, format="%(levelname)s %(message)s"
    )
    sys.exit(asyncio.run(_main(args)))


if __name__ == "__main__":
    main()
