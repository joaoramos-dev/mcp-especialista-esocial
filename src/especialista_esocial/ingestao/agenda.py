"""Execução agendada da ingestão (F5): horário diário e trava contra execuções simultâneas.

A trava é um advisory lock do Postgres, preso numa conexão durante toda a ingestão: vale entre
processos e máquinas que usam o mesmo banco e se solta sozinha se o processo morrer.
"""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import datetime, time, timedelta
from zoneinfo import ZoneInfo

import asyncpg

TRAVA = 0x65_53_6F_63  # "eSoc": identificador do advisory lock da ingestão
FUSO_PADRAO = "America/Sao_Paulo"


def ler_horario(valor: str) -> time:
    """'03:30' → time(3, 30)."""
    try:
        hora, minuto = (int(x) for x in valor.split(":"))
        return time(hora, minuto)
    except ValueError as e:
        raise ValueError(f"horário inválido '{valor}': use HH:MM") from e


def proxima_execucao(agora: datetime, horario: time, fuso: ZoneInfo) -> datetime:
    """Próximo instante (no fuso) com esse horário, estritamente depois de `agora`."""
    local = agora.astimezone(fuso)
    alvo = datetime.combine(local.date(), horario, tzinfo=fuso)
    if alvo <= local:
        alvo = datetime.combine(local.date() + timedelta(days=1), horario, tzinfo=fuso)
    return alvo


@asynccontextmanager
async def trava(pool: asyncpg.Pool) -> AsyncIterator[bool]:
    """Entrega True se conseguiu a trava (e a segura até sair do bloco); False se outra ingestão roda."""
    async with pool.acquire() as conn:
        conseguiu = await conn.fetchval("SELECT pg_try_advisory_lock($1)", TRAVA)
        try:
            yield conseguiu
        finally:
            if conseguiu:
                await conn.execute("SELECT pg_advisory_unlock($1)", TRAVA)


async def encerrar_interrompidas(pool: asyncpg.Pool) -> int:
    """Varreduras 'rodando' sem ninguém com a trava foram interrompidas (processo morto): viram 'falhou'."""
    resultado = await pool.execute(
        """UPDATE varreduras SET status = 'falhou', finalizada_em = NOW(),
               detalhes = detalhes || '{"interrompida": true}'::jsonb
           WHERE status = 'rodando'"""
    )
    return int(resultado.split()[-1])
