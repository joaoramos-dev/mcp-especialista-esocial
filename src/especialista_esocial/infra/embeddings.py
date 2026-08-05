"""Serviço de embeddings via Ollama com cache LRU + PostgreSQL.

Gera embeddings usando nomic-embed-text (768 dims) via HTTP API.
Cache em dois níveis: memória (LRU) + PostgreSQL (persistente).
"""

from __future__ import annotations

import hashlib
import os
from functools import lru_cache
from typing import TYPE_CHECKING

import httpx

if TYPE_CHECKING:
    from especialista_esocial.infra.postgres import PostgresAdapter

OLLAMA_HOST = os.environ.get("OLLAMA_HOST", "http://localhost:11434")
EMBEDDING_MODEL = "nomic-embed-text"
EMBEDDING_DIM = 768
CACHE_SIZE = 1000  # LRU em memória


class EmbeddingCache:
    """Cache de embeddings em memória (LRU) + PostgreSQL."""

    def __init__(self, maxsize: int = CACHE_SIZE):
        self._memory: dict[str, list[float]] = {}
        self._order: list[str] = []  # LRU order
        self._maxsize = maxsize
        self._db: PostgresAdapter | None = None

    def set_db(self, db: PostgresAdapter) -> None:
        """Configura adapter PostgreSQL para cache persistente."""
        self._db = db

    @staticmethod
    def _hash(query: str) -> str:
        """Hash da query normalizada."""
        normalized = query.strip().lower()
        return hashlib.sha256(normalized.encode()).hexdigest()[:32]

    def get_memory(self, query: str) -> list[float] | None:
        """Busca no cache em memória."""
        key = self._hash(query)
        if key in self._memory:
            # Move para fim (mais recente)
            self._order.remove(key)
            self._order.append(key)
            return self._memory[key]
        return None

    def set_memory(self, query: str, embedding: list[float]) -> None:
        """Salva no cache em memória (LRU)."""
        key = self._hash(query)
        if key in self._memory:
            self._order.remove(key)
        elif len(self._memory) >= self._maxsize:
            # Remove mais antigo
            oldest = self._order.pop(0)
            del self._memory[oldest]
        self._memory[key] = embedding
        self._order.append(key)

    async def get_db(self, query: str) -> list[float] | None:
        """Busca no cache PostgreSQL."""
        if not self._db:
            return None
        key = self._hash(query)
        try:
            row = await self._db.query_one(
                "SELECT embedding FROM embedding_cache WHERE query_hash = $1",
                (key,),
            )
            if row and row.get("embedding"):
                # Carrega na memória também
                emb = list(row["embedding"])
                self.set_memory(query, emb)
                return emb
        except Exception:
            pass  # Tabela pode não existir ainda
        return None

    async def save_to_db(self, query: str, embedding: list[float]) -> None:
        """Salva no cache PostgreSQL."""
        if not self._db:
            return
        key = self._hash(query)
        emb_str = "[" + ",".join(str(x) for x in embedding) + "]"
        try:
            await self._db.execute(
                """INSERT INTO embedding_cache (query_hash, embedding)
                   VALUES ($1, $2::vector)
                   ON CONFLICT (query_hash) DO NOTHING""",
                (key, emb_str),
            )
        except Exception:
            pass  # Ignora erros de cache

    async def get(self, query: str) -> list[float] | None:
        """Busca em ambos caches (memória → PG)."""
        # Nível 1: memória
        emb = self.get_memory(query)
        if emb:
            return emb
        # Nível 2: PostgreSQL
        return await self.get_db(query)

    async def set(self, query: str, embedding: list[float]) -> None:
        """Salva em ambos caches."""
        self.set_memory(query, embedding)
        await self.save_to_db(query, embedding)


class EmbeddingService:
    """Serviço de embeddings via Ollama com cache."""

    def __init__(self, host: str = OLLAMA_HOST, model: str = EMBEDDING_MODEL):
        self.host = host
        self.model = model
        self._client: httpx.AsyncClient | None = None
        self._cache = EmbeddingCache()

    def set_db(self, db: PostgresAdapter) -> None:
        """Configura adapter PostgreSQL para cache persistente."""
        self._cache._db = db

    async def _get_client(self) -> httpx.AsyncClient:
        if self._client is None:
            self._client = httpx.AsyncClient(timeout=30.0)
        return self._client

    async def get_embedding(self, text: str, add_context: bool = True) -> list[float] | None:
        """Gera embedding para texto via Ollama API com cache.
        
        Args:
            text: Texto para gerar embedding.
            add_context: Se True, adiciona prefixo "eSocial: " para melhor contextualização.
        """
        if not text or not text.strip():
            return None

        # Enriquecer query com contexto eSocial
        query_text = f"eSocial: {text.strip()}" if add_context else text.strip()

        # Verifica cache
        cached = await self._cache.get(query_text)
        if cached:
            return cached

        # Gera via Ollama
        try:
            client = await self._get_client()
            resp = await client.post(
                f"{self.host}/api/embed",
                json={"model": self.model, "input": query_text[:2000]},
            )
            resp.raise_for_status()
            data = resp.json()
            embeddings = data.get("embeddings", [])
            if embeddings:
                embedding = embeddings[0]
                # Salva no cache
                await self._cache.set(query_text, embedding)
                return embedding
            return None
        except Exception:
            return None

    async def close(self) -> None:
        """Fecha cliente HTTP."""
        if self._client:
            await self._client.aclose()
            self._client = None


# Singleton global
_embedding_service: EmbeddingService | None = None


def get_embedding_service() -> EmbeddingService:
    """Retorna instância singleton do serviço de embeddings."""
    global _embedding_service
    if _embedding_service is None:
        _embedding_service = EmbeddingService()
    return _embedding_service
