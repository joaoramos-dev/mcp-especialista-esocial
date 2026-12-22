"""MCP tool handlers."""

from especialista_esocial.tools.contexto import register_contexto
from especialista_esocial.tools.documentacao import register_documentacao
from especialista_esocial.tools.enums import register_enums
from especialista_esocial.tools.eventos import register_eventos
from especialista_esocial.tools.regras import register_regras
from especialista_esocial.tools.relacoes import register_relacoes
from especialista_esocial.tools.tabelas import register_tabelas
from especialista_esocial.tools.tipos import register_tipos
from especialista_esocial.tools.validar_xml import register_validar_xml
from especialista_esocial.tools.versoes import register_versoes
from especialista_esocial.tools.xsd import register_xsd

__all__ = [
    "register_documentacao",
    "register_eventos",
    "register_xsd",
    "register_regras",
    "register_tabelas",
    "register_enums",
    "register_tipos",
    "register_relacoes",
    "register_versoes",
    "register_contexto",
    "register_validar_xml",
]
