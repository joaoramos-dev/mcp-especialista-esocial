"""Infrastructure layer: database, embeddings, XSD schema cache."""

from especialista_esocial.infra.embeddings import Embedder, OllamaEmbedder
from especialista_esocial.infra.postgres import PostgresAdapter
from especialista_esocial.infra.schema_cache import EVENTO_TO_XSD, SchemaCache

__all__ = ["PostgresAdapter", "Embedder", "OllamaEmbedder", "SchemaCache", "EVENTO_TO_XSD"]
