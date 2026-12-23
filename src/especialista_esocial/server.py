"""Servidor MCP do especialista em eSocial (somente leitura).

A base é populada pela varredura (`python -m especialista_esocial.ingestao`).
Nunca logar DATABASE_URL.
"""

from __future__ import annotations

import logging
import os
from contextlib import asynccontextmanager
from typing import TYPE_CHECKING, Any

from fastmcp import FastMCP

from especialista_esocial.core.documentos import BaseDocumentos
from especialista_esocial.core.esquemas import BaseEsquemas
from especialista_esocial.core.leiaute import BaseLeiaute
from especialista_esocial.infra.embeddings import OllamaEmbedder
from especialista_esocial.infra.postgres import PostgresAdapter
from especialista_esocial.tools import (
    register_documentacao,
    register_esquemas,
    register_leiaute,
)

if TYPE_CHECKING:
    from collections.abc import AsyncIterator

logger = logging.getLogger(__name__)

VERSAO = "2.0.0"

base: BaseDocumentos | None = None
esquemas: BaseEsquemas | None = None
leiaute: BaseLeiaute | None = None


@asynccontextmanager
async def lifespan(server: FastMCP) -> AsyncIterator[dict[str, Any]]:
    global base, esquemas, leiaute

    dsn = os.environ.get("DATABASE_URL")
    if not dsn:
        raise RuntimeError("DATABASE_URL não configurada")

    logger.info("Conectando ao PostgreSQL...")
    adapter = await PostgresAdapter.create(dsn)
    embedder = OllamaEmbedder()  # OLLAMA_HOST; fora do ar, buscar() segue só textual
    base = BaseDocumentos(adapter.pool, embedder)
    esquemas = BaseEsquemas(adapter.pool)
    leiaute = BaseLeiaute(adapter.pool, esquemas)
    logger.info("eSocial MCP pronto")

    try:
        yield {"base": base, "esquemas": esquemas, "leiaute": leiaute}
    finally:
        await embedder.close()
        await adapter.close()
        logger.info("Conexão encerrada")


server = FastMCP(
    name="esocial-knowledge",
    version=VERSAO,
    instructions=(
        "Especialista na documentação oficial do eSocial (gov.br): leiautes, MOS, notas técnicas, "
        "notas orientativas, XSDs e manuais. Comece por buscar(); leia com documento(). "
        "Para a estrutura do XML (campos, tipos, valores permitidos, dependências entre eventos) use "
        "evento(), campo() e dominio(); regras de validação com regra(); tabelas de domínio (categorias, "
        "naturezas de rubrica, motivos...) com tabela(); para conferir um XML, validar_xml(). "
        "status_base() diz quando a base foi atualizada."
    ),
    lifespan=lifespan,
)


def get_base() -> BaseDocumentos:
    if base is None:
        raise RuntimeError("Base de documentos não inicializada")
    return base


def get_esquemas() -> BaseEsquemas:
    if esquemas is None:
        raise RuntimeError("Base de esquemas não inicializada")
    return esquemas


def get_leiaute() -> BaseLeiaute:
    if leiaute is None:
        raise RuntimeError("Base do leiaute não inicializada")
    return leiaute


register_documentacao(server, get_base)
register_esquemas(server, get_esquemas, get_leiaute)
register_leiaute(server, get_leiaute)


async def main() -> None:
    """Entry point para execução STDIO."""
    await server.run_stdio_async()
