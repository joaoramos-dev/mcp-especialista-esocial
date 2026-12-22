"""Servidor MCP do especialista em eSocial (somente leitura).

A base é populada pela varredura (`python -m especialista_esocial.ingestao`).
Nunca logar DATABASE_URL.
"""

from __future__ import annotations

import logging
import os
from contextlib import asynccontextmanager
from pathlib import Path
from typing import TYPE_CHECKING, Any

from fastmcp import FastMCP

from especialista_esocial.core.documentos import BaseDocumentos
from especialista_esocial.core.repository import EsocialRepository
from especialista_esocial.infra.embeddings import OllamaEmbedder
from especialista_esocial.infra.postgres import PostgresAdapter
from especialista_esocial.infra.schema_cache import SchemaCache
from especialista_esocial.tools import (
    register_contexto,
    register_documentacao,
    register_enums,
    register_eventos,
    register_regras,
    register_relacoes,
    register_tabelas,
    register_tipos,
    register_validar_xml,
    register_versoes,
    register_xsd,
)

if TYPE_CHECKING:
    from collections.abc import AsyncIterator

logger = logging.getLogger(__name__)

VERSAO = "2.0.0"

repo: EsocialRepository | None = None
base: BaseDocumentos | None = None
schema_cache: SchemaCache | None = None


@asynccontextmanager
async def lifespan(server: FastMCP) -> AsyncIterator[dict[str, Any]]:
    global repo, base, schema_cache

    dsn = os.environ.get("DATABASE_URL")
    if not dsn:
        raise RuntimeError("DATABASE_URL não configurada")

    xsd_dir_str = os.environ.get("XSD_DIR", "")
    xsd_dir = Path(xsd_dir_str) if xsd_dir_str else Path(__file__).parent / "xsd"

    logger.info("Conectando ao PostgreSQL...")
    adapter = await PostgresAdapter.create(dsn)
    repo = EsocialRepository(adapter)
    embedder = OllamaEmbedder()  # OLLAMA_HOST; fora do ar, buscar() segue só textual
    base = BaseDocumentos(adapter.pool, embedder)
    schema_cache = SchemaCache(xsd_dir)
    logger.info("eSocial MCP pronto")

    try:
        yield {"repo": repo, "base": base, "schema_cache": schema_cache}
    finally:
        await embedder.close()
        await adapter.close()
        logger.info("Conexão encerrada")


server = FastMCP(
    name="esocial-knowledge",
    version=VERSAO,
    instructions=(
        "Especialista na documentação oficial do eSocial (gov.br): leiautes, MOS, notas técnicas, "
        "notas orientativas, XSDs e manuais. Comece por buscar(); leia com documento(); "
        "status_base() diz quando a base foi atualizada."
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


def get_cache() -> SchemaCache:
    if schema_cache is None:
        raise RuntimeError("SchemaCache não inicializado")
    return schema_cache


register_documentacao(server, get_base)
# Tools estruturadas: substituídas nas fases F3/F4 (docs/arquitetura.md)
register_eventos(server, get_repo)
register_xsd(server, get_repo)
register_regras(server, get_repo)
register_tabelas(server, get_repo)
register_enums(server, get_repo)
register_tipos(server, get_repo)
register_relacoes(server, get_repo)
register_versoes(server, get_repo)
register_contexto(server, get_repo)
register_validar_xml(server, get_cache)


async def main() -> None:
    """Entry point para execução STDIO."""
    await server.run_stdio_async()
