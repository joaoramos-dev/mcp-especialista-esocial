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
from especialista_esocial.core.repository import EsocialRepository
from especialista_esocial.infra.embeddings import OllamaEmbedder
from especialista_esocial.infra.postgres import PostgresAdapter
from especialista_esocial.tools import (
    register_documentacao,
    register_esquemas,
    register_regras,
    register_relacoes,
    register_tabelas,
    register_versoes,
)

if TYPE_CHECKING:
    from collections.abc import AsyncIterator

logger = logging.getLogger(__name__)

VERSAO = "2.0.0"

repo: EsocialRepository | None = None
base: BaseDocumentos | None = None
esquemas: BaseEsquemas | None = None


@asynccontextmanager
async def lifespan(server: FastMCP) -> AsyncIterator[dict[str, Any]]:
    global repo, base, esquemas

    dsn = os.environ.get("DATABASE_URL")
    if not dsn:
        raise RuntimeError("DATABASE_URL não configurada")

    logger.info("Conectando ao PostgreSQL...")
    adapter = await PostgresAdapter.create(dsn)
    repo = EsocialRepository(adapter)
    embedder = OllamaEmbedder()  # OLLAMA_HOST; fora do ar, buscar() segue só textual
    base = BaseDocumentos(adapter.pool, embedder)
    esquemas = BaseEsquemas(adapter.pool)
    logger.info("eSocial MCP pronto")

    try:
        yield {"repo": repo, "base": base, "esquemas": esquemas}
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
        "Para a estrutura do XML (campos, tipos, valores permitidos) use evento(), campo() e dominio(); "
        "para conferir um XML, validar_xml(). status_base() diz quando a base foi atualizada."
    ),
    lifespan=lifespan,
)


def get_repo() -> EsocialRepository:
    if repo is None:
        raise RuntimeError("Repository não inicializado")
    return repo


def get_base() -> BaseDocumentos:
    if base is None:
        raise RuntimeError("Base de documentos não inicializada")
    return base


def get_esquemas() -> BaseEsquemas:
    if esquemas is None:
        raise RuntimeError("Base de esquemas não inicializada")
    return esquemas


register_documentacao(server, get_base)
register_esquemas(server, get_esquemas)
# Tools legadas, sobre tabelas populadas por scripts/ingest.py: substituídas na F4 (leiaute) e F5
register_regras(server, get_repo)
register_tabelas(server, get_repo)
register_relacoes(server, get_repo)
register_versoes(server, get_repo)


async def main() -> None:
    """Entry point para execução STDIO."""
    await server.run_stdio_async()
