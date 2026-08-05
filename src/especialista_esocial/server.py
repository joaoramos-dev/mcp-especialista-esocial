"""FastMCP server for eSocial Knowledge.

Entry point com STDIO transport. Lifespan inicializa adapter e repository.
Req 17.1: default detail=compact
Req 19.4: nunca logar DATABASE_URL
"""

from __future__ import annotations

import logging
import os
from contextlib import asynccontextmanager
from pathlib import Path
from typing import TYPE_CHECKING, Any

from fastmcp import FastMCP

from especialista_esocial.core.repository import EsocialRepository
from especialista_esocial.core.watcher import EsocialWatcher
from especialista_esocial.infra.embeddings import EmbeddingService, get_embedding_service
from especialista_esocial.infra.postgres import PostgresAdapter
from especialista_esocial.infra.schema_cache import SchemaCache
from especialista_esocial.tools import (
    register_busca,
    register_contexto,
    register_enums,
    register_eventos,
    register_how_to_use,
    register_mos,
    register_nts,
    register_regras,
    register_relacoes,
    register_sumario,
    register_tabelas,
    register_tipos,
    register_validar_xml,
    register_versoes,
    register_watcher_tools,
    register_xsd,
)

if TYPE_CHECKING:
    from collections.abc import AsyncIterator

logger = logging.getLogger(__name__)

# Global repository - inicializado no lifespan
repo: EsocialRepository | None = None

# Global schema cache - inicializado no startup
schema_cache: SchemaCache | None = None

# Global watcher - inicializado no startup
watcher: EsocialWatcher | None = None


@asynccontextmanager
async def lifespan(server: FastMCP) -> AsyncIterator[dict[str, Any]]:
    """Lifespan: inicializa adapter, repository e watcher no startup."""
    global repo, schema_cache, watcher

    dsn = os.environ.get("DATABASE_URL")
    if not dsn:
        raise RuntimeError("DATABASE_URL não configurada")

    # XSD_DIR configurável via env, default para subdir xsd
    xsd_dir_str = os.environ.get("XSD_DIR", "")
    xsd_dir = Path(xsd_dir_str) if xsd_dir_str else Path(__file__).parent / "xsd"

    # Watcher config via env
    watcher_enabled = os.environ.get("WATCHER_ENABLED", "false").lower() == "true"
    watcher_interval = float(os.environ.get("WATCHER_INTERVAL_HOURS", "24"))

    # Req 19.4: nunca logar DSN
    logger.info("Conectando ao PostgreSQL...")

    adapter = await PostgresAdapter.create(dsn)
    repo = EsocialRepository(adapter)

    # Configura cache de embeddings com adapter PG
    emb_service = get_embedding_service()
    emb_service.set_db(adapter)
    logger.info("EmbeddingService com cache PG configurado")

    # Inicializa SchemaCache (lazy-load dos schemas)
    schema_cache = SchemaCache(xsd_dir)
    logger.info("SchemaCache inicializado: %s", xsd_dir)

    # Inicializa Watcher
    watcher = EsocialWatcher(
        adapter=adapter,
        xsd_dir=xsd_dir,
        schema_cache=schema_cache,
    )
    logger.info("Watcher inicializado")

    # Inicia background sync se habilitado
    if watcher_enabled:
        watcher.start_background(watcher_interval)
        logger.info("Watcher background ativo (intervalo: %.1fh)", watcher_interval)

    logger.info("eSocial Knowledge MCP pronto")

    try:
        yield {"repo": repo, "schema_cache": schema_cache, "watcher": watcher}
    finally:
        if watcher:
            watcher.stop_background()
        await adapter.close()
        logger.info("Conexão encerrada")


server = FastMCP(
    name="esocial-knowledge",
    version="2.0.0",
    instructions="Especialista em leiaute eSocial S-1.3. Chame how_to_use() primeiro.",
    lifespan=lifespan,
)


def get_repo() -> EsocialRepository:
    """Retorna repository global (após lifespan)."""
    if repo is None:
        raise RuntimeError("Repository não inicializado")
    return repo


def get_cache() -> SchemaCache:
    """Retorna schema cache global (após lifespan)."""
    if schema_cache is None:
        raise RuntimeError("SchemaCache não inicializado")
    return schema_cache


def get_watcher() -> EsocialWatcher | None:
    """Retorna watcher global (após lifespan)."""
    return watcher


# Registrar tools
register_how_to_use(server)
register_sumario(server, get_repo)
register_eventos(server, get_repo)
register_xsd(server, get_repo)
register_regras(server, get_repo)
register_tabelas(server, get_repo)
register_enums(server, get_repo)
register_tipos(server, get_repo)
register_mos(server, get_repo)
register_relacoes(server, get_repo)
register_nts(server, get_repo)
register_versoes(server, get_repo)
register_contexto(server, get_repo)
register_busca(server, get_repo, get_embedding_service)
register_validar_xml(server, get_cache)
register_watcher_tools(server, get_watcher)


async def main() -> None:
    """Entry point para execução STDIO."""
    await server.run_stdio_async()
