"""Core domain: leitura da base (documentos, repository estruturado) e parser XSD."""

from especialista_esocial.core.documentos import BaseDocumentos
from especialista_esocial.core.repository import EsocialRepository

__all__ = ["BaseDocumentos", "EsocialRepository"]
