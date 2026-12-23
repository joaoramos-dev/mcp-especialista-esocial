"""MCP tool handlers."""

from especialista_esocial.tools.documentacao import register_documentacao
from especialista_esocial.tools.esquemas import register_esquemas
from especialista_esocial.tools.regras import register_regras
from especialista_esocial.tools.relacoes import register_relacoes
from especialista_esocial.tools.tabelas import register_tabelas
from especialista_esocial.tools.versoes import register_versoes

__all__ = [
    "register_documentacao",
    "register_esquemas",
    "register_regras",
    "register_tabelas",
    "register_relacoes",
    "register_versoes",
]
