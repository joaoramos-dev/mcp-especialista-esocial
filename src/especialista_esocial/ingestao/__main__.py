"""Ingestão completa: `python -m especialista_esocial.ingestao`.

Etapas, nesta ordem (escolha com --etapas):
  varredura   baixa do gov.br o que é novo ou mudou
  esquemas    estrutura os XSDs dos pacotes novos (eventos, campos, tipos)
  leiautes    estrutura os anexos do leiaute novos (regras e tabelas de domínio)
  embeddings  gera os embeddings pendentes para a busca semântica

Variáveis: DATABASE_URL (obrigatória), ORIGINAIS_DIR (padrão ./originais),
OLLAMA_HOST (padrão http://localhost:11434).

Uma execução: sai com código 1 se a varredura falhar (para um cron registrar o erro) e 3 se
outra ingestão já estiver rodando no mesmo banco. Ollama fora do ar não é falha: a busca
continua textual e os embeddings saem na próxima execução.

Agendada (`--agendar 03:00`): fica no ar e roda todas as etapas uma vez por dia nesse horário
(fuso `--fuso`, padrão America/Sao_Paulo); uma execução que falha não derruba o agendamento.
Se nenhuma varredura começou desde o último horário marcado (base nova, ou computador
desligado nessa hora), roda assim que sobe, sem esperar o dia seguinte.
"""

from __future__ import annotations

import argparse
import asyncio
import logging
import os
import sys
from datetime import UTC, datetime, time
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

import asyncpg
from dotenv import load_dotenv

from especialista_esocial.infra.embeddings import OllamaEmbedder
from especialista_esocial.ingestao.agenda import (
    FUSO_PADRAO,
    encerrar_interrompidas,
    ler_horario,
    perdeu_execucao,
    proxima_execucao,
    trava,
    ultima_varredura,
)
from especialista_esocial.ingestao.embeddings import gerar_embeddings
from especialista_esocial.ingestao.escopo import SEMENTES
from especialista_esocial.ingestao.esquemas import atualizar_esquemas
from especialista_esocial.ingestao.fetcher import HttpFetcher
from especialista_esocial.ingestao.leiautes import atualizar_leiautes
from especialista_esocial.ingestao.originais import PastaOriginais
from especialista_esocial.ingestao.varredura import MAX_URLS, varrer


async def _main(args: argparse.Namespace) -> int:
    dsn = os.environ.get("DATABASE_URL")
    if not dsn:
        print("DATABASE_URL não definida", file=sys.stderr)
        return 2
    pool = await asyncpg.create_pool(dsn, min_size=1, max_size=5)  # 1 conexão fica com a trava
    try:
        if not args.agendar:
            return await _uma_vez(pool, args)
        await _agendado(pool, args)
        return 0
    finally:
        await pool.close()


ESPERA_MAXIMA = 300  # segundos entre conferências do relógio


async def _agendado(pool: asyncpg.Pool, args: argparse.Namespace) -> None:
    fuso = ZoneInfo(args.fuso)
    if args.agora or perdeu_execucao(await ultima_varredura(pool), datetime.now(UTC), args.agendar, fuso):
        await _protegida(pool, args)
    while True:
        alvo = proxima_execucao(datetime.now(UTC), args.agendar, fuso)
        print(f"Próxima ingestão: {alvo:%d/%m/%Y %H:%M} ({args.fuso})", flush=True)
        # espera em parcelas, comparando com o relógio: depois de suspender o computador,
        # um único sleep longo acordaria atrasado
        while (falta := (alvo - datetime.now(UTC)).total_seconds()) > 0:
            await asyncio.sleep(min(falta, ESPERA_MAXIMA))
        await _protegida(pool, args)


async def _protegida(pool: asyncpg.Pool, args: argparse.Namespace) -> None:
    """Execução agendada: registra a falha e segue para o próximo horário."""
    try:
        codigo = await _uma_vez(pool, args)
        print(f"Ingestão terminada (código {codigo}) às {datetime.now(UTC):%d/%m/%Y %H:%M} UTC", flush=True)
    except Exception:
        logging.getLogger(__name__).exception("Ingestão falhou; nova tentativa no próximo horário")


async def _uma_vez(pool: asyncpg.Pool, args: argparse.Namespace) -> int:
    async with trava(pool) as minha:
        if not minha:
            print("Outra ingestão está em andamento neste banco; nada feito.", file=sys.stderr)
            return 3
        if n := await encerrar_interrompidas(pool):
            print(f"{n} varredura(s) interrompida(s) antes marcada(s) como falha.")
        codigo = 0
        if "varredura" in args.etapas:
            codigo = await _varrer(pool, args)
        if "esquemas" in args.etapas:
            await _esquemas(pool)
        if "leiautes" in args.etapas:
            await _leiautes(pool)
        if "embeddings" in args.etapas:
            await _embeddings(pool)
        return codigo


async def _varrer(pool: asyncpg.Pool, args: argparse.Namespace) -> int:
    fetcher = HttpFetcher(intervalo=args.intervalo)
    try:
        rel = await varrer(
            pool,
            fetcher,
            _originais(),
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


def _originais() -> PastaOriginais:
    return PastaOriginais(os.environ.get("ORIGINAIS_DIR", "originais"))


async def _esquemas(pool: asyncpg.Pool) -> None:
    r = await atualizar_esquemas(pool, _originais())
    print(
        f"Esquemas XSD: {r.pacotes} pacotes | {r.eventos} eventos | {r.estruturas_novas} estruturas novas"
    )
    for url, erro in list(r.erros.items())[:10]:
        print(f"  não estruturado: {url} → {erro}")


async def _leiautes(pool: asyncpg.Pool) -> None:
    r = await atualizar_leiautes(pool, _originais())
    print(f"Anexos do leiaute: {r.documentos} documentos | {r.regras} regras | {r.tabelas} tabelas")
    for url, erro in list(r.erros.items())[:10]:
        print(f"  não estruturado: {url} → {erro}")


async def _embeddings(pool: asyncpg.Pool) -> None:
    embedder = OllamaEmbedder()
    try:
        r = await gerar_embeddings(pool, embedder)
    finally:
        await embedder.close()
    print(
        f"Embeddings: {r.gerados} gerados | {r.reaproveitados} reaproveitados | {r.restantes} pendentes"
    )
    if r.erro:
        print(f"  Embeddings interrompidos ({r.erro}); a busca segue textual para o que faltou.")


ETAPAS = ("varredura", "esquemas", "leiautes", "embeddings")


def _etapas(valor: str) -> tuple[str, ...]:
    etapas = tuple(e.strip() for e in valor.split(",") if e.strip())
    if invalidas := [e for e in etapas if e not in ETAPAS]:
        raise argparse.ArgumentTypeError(
            f"etapa desconhecida: {', '.join(invalidas)} (válidas: {', '.join(ETAPAS)})"
        )
    return etapas


def _horario(valor: str) -> time:
    try:
        return ler_horario(valor)
    except ValueError as e:
        raise argparse.ArgumentTypeError(str(e)) from e


def _fuso(valor: str) -> str:
    try:
        ZoneInfo(valor)
    except (ZoneInfoNotFoundError, ValueError) as e:
        raise argparse.ArgumentTypeError(f"fuso desconhecido: {valor}") from e
    return valor


def main() -> None:
    load_dotenv()
    parser = argparse.ArgumentParser(description="Varredura da documentação do eSocial no gov.br")
    parser.add_argument("--semente", action="append", default=[], help="URL inicial (repetível)")
    parser.add_argument("--max-urls", type=int, default=MAX_URLS)
    parser.add_argument("--intervalo", type=float, default=1.0, help="segundos entre requisições")
    parser.add_argument(
        "--etapas",
        type=_etapas,
        default=ETAPAS,
        help="etapas separadas por vírgula (padrão: varredura,esquemas,leiautes,embeddings)",
    )
    parser.add_argument(
        "--agendar", type=_horario, metavar="HH:MM", help="fica no ar e roda todo dia nesse horário"
    )
    parser.add_argument(
        "--fuso",
        type=_fuso,
        default=os.environ.get("INGESTAO_FUSO", FUSO_PADRAO),
        help=f"fuso do --agendar (padrão {FUSO_PADRAO} ou INGESTAO_FUSO)",
    )
    parser.add_argument(
        "--agora", action="store_true", help="com --agendar: roda uma vez já ao subir"
    )
    parser.add_argument("-v", "--verbose", action="store_true")
    args = parser.parse_args()
    logging.basicConfig(
        level=logging.INFO if args.verbose else logging.WARNING, format="%(levelname)s %(message)s"
    )
    sys.exit(asyncio.run(_main(args)))


if __name__ == "__main__":
    main()
