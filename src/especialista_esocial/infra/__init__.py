"""Infrastructure layer: database and embeddings."""

from especialista_esocial.infra.embeddings import Embedder, OllamaEmbedder
from especialista_esocial.infra.postgres import PostgresAdapter

__all__ = ["PostgresAdapter", "Embedder", "OllamaEmbedder"]
