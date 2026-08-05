"""Infrastructure layer: database, cache, embeddings."""

from especialista_esocial.infra.postgres import PostgresAdapter
from especialista_esocial.infra.embeddings import EmbeddingService, get_embedding_service
from especialista_esocial.infra.schema_cache import SchemaCache, EVENTO_TO_XSD

__all__ = ["PostgresAdapter", "EmbeddingService", "get_embedding_service", "SchemaCache", "EVENTO_TO_XSD"]
