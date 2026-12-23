"""MCP tool handlers."""

from especialista_esocial.tools.documentacao import register_documentacao
from especialista_esocial.tools.esquemas import register_esquemas
from especialista_esocial.tools.leiaute import register_leiaute
from especialista_esocial.tools.mudancas import register_mudancas

__all__ = ["register_documentacao", "register_esquemas", "register_leiaute", "register_mudancas"]
