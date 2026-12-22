"""Embeddings de texto. Seam com dois adapters: Ollama (produção) e determinístico (testes).

Modelo padrão: nomic-embed-text, 768 dimensões (deve casar com VECTOR(768) em db/schema.sql).
O nomic-embed-text foi treinado com prefixos de tarefa: documentos indexados levam
"search_document: " e consultas levam "search_query: ".
"""

from __future__ import annotations

import hashlib
import math
import os
import re
import unicodedata
from typing import Protocol

import httpx

EMBEDDING_DIM = 768
EMBEDDING_MODEL = "nomic-embed-text"
PREFIXO_DOCUMENTO = "search_document: "
PREFIXO_CONSULTA = "search_query: "


class ErroEmbedding(Exception):
    """O serviço de embeddings não respondeu ou respondeu algo inválido."""


class Embedder(Protocol):
    async def documentos(self, textos: list[str]) -> list[list[float]]:
        """Embeddings para indexação, na mesma ordem. Levanta ErroEmbedding."""
        ...

    async def consulta(self, texto: str) -> list[float]:
        """Embedding de uma consulta de busca. Levanta ErroEmbedding."""
        ...


class OllamaEmbedder:
    def __init__(
        self,
        host: str | None = None,
        modelo: str = EMBEDDING_MODEL,
        timeout: float = 120.0,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self.host = (host or os.environ.get("OLLAMA_HOST") or "http://localhost:11434").rstrip("/")
        self.modelo = modelo
        self._client = httpx.AsyncClient(timeout=timeout, transport=transport)

    async def _embed(self, entradas: list[str]) -> list[list[float]]:
        try:
            r = await self._client.post(
                f"{self.host}/api/embed",
                json={"model": self.modelo, "input": entradas, "truncate": True},
            )
        except httpx.HTTPError as e:
            raise ErroEmbedding(f"Ollama inacessível em {self.host}: {type(e).__name__}") from e
        if r.status_code != 200:
            detalhe = r.text[:200]
            raise ErroEmbedding(f"Ollama respondeu HTTP {r.status_code}: {detalhe}")
        vetores = r.json().get("embeddings") or []
        if len(vetores) != len(entradas) or any(len(v) != EMBEDDING_DIM for v in vetores):
            raise ErroEmbedding(
                f"resposta inesperada do modelo {self.modelo}: esperados {len(entradas)} vetores de {EMBEDDING_DIM} dimensões"
            )
        return vetores

    async def documentos(self, textos: list[str]) -> list[list[float]]:
        return await self._embed([PREFIXO_DOCUMENTO + t for t in textos]) if textos else []

    async def consulta(self, texto: str) -> list[float]:
        return (await self._embed([PREFIXO_CONSULTA + texto]))[0]

    async def close(self) -> None:
        await self._client.aclose()


def _palavras(texto: str) -> list[str]:
    sem_acento = unicodedata.normalize("NFKD", texto.lower()).encode("ascii", "ignore").decode()
    return re.findall(r"[a-z0-9]{2,}", sem_acento)


class FakeEmbedder:
    """Determinístico e sem rede: saco de palavras (sem acento) espalhado por hash em 768 dimensões.

    Textos com palavras em comum ficam próximos, o que basta para testar a busca vetorial.
    `falhar=True` simula o Ollama fora do ar.
    """

    def __init__(self, falhar: bool = False) -> None:
        self.falhar = falhar
        self.chamadas = 0

    def _vetor(self, texto: str) -> list[float]:
        v = [0.0] * EMBEDDING_DIM
        for p in _palavras(texto):
            h = int.from_bytes(hashlib.md5(p.encode()).digest()[:4], "little")
            v[h % EMBEDDING_DIM] += 1.0
        norma = math.sqrt(sum(x * x for x in v)) or 1.0
        return [x / norma for x in v]

    async def documentos(self, textos: list[str]) -> list[list[float]]:
        self.chamadas += 1
        if self.falhar:
            raise ErroEmbedding("falha simulada")
        return [self._vetor(t) for t in textos]

    async def consulta(self, texto: str) -> list[float]:
        self.chamadas += 1
        if self.falhar:
            raise ErroEmbedding("falha simulada")
        return self._vetor(texto)


def vetor_sql(v: list[float]) -> str:
    """Literal pgvector ('[x,y,...]') para passar como parâmetro com ::vector."""
    return "[" + ",".join(f"{x:.7g}" for x in v) + "]"
