"""Core domain: leitura da base (documentos, esquemas XSD e anexos do leiaute, mudanças)."""

from especialista_esocial.core.documentos import BaseDocumentos
from especialista_esocial.core.esquemas import BaseEsquemas
from especialista_esocial.core.leiaute import BaseLeiaute
from especialista_esocial.core.mudancas import BaseMudancas

__all__ = ["BaseDocumentos", "BaseEsquemas", "BaseLeiaute", "BaseMudancas"]
