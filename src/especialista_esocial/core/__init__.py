"""Core domain: leitura da base (documentos, esquemas XSD e repository legado)."""

from especialista_esocial.core.documentos import BaseDocumentos
from especialista_esocial.core.esquemas import BaseEsquemas
from especialista_esocial.core.repository import EsocialRepository

__all__ = ["BaseDocumentos", "BaseEsquemas", "EsocialRepository"]
