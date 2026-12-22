"""Roda uma varredura: `python -m especialista_esocial.ingestao`.

Variáveis: DATABASE_URL (obrigatória), ORIGINAIS_DIR (padrão ./originais).
Sai com código 1 se a varredura falhar, para o agendador registrar o erro.
"""

from __future__ import annotations

import argparse
import asyncio
import logging
import os
import sys

import asyncpg
from dotenv import load_dotenv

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
        await pool.close()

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


def main() -> None:
    load_dotenv()
    parser = argparse.ArgumentParser(description="Varredura da documentação do eSocial no gov.br")
    parser.add_argument("--semente", action="append", default=[], help="URL inicial (repetível)")
    parser.add_argument("--max-urls", type=int, default=MAX_URLS)
    parser.add_argument("--intervalo", type=float, default=1.0, help="segundos entre requisições")
    parser.add_argument("-v", "--verbose", action="store_true")
    args = parser.parse_args()
    logging.basicConfig(
        level=logging.INFO if args.verbose else logging.WARNING, format="%(levelname)s %(message)s"
    )
    sys.exit(asyncio.run(_main(args)))


if __name__ == "__main__":
    main()
