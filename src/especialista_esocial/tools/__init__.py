"""MCP tool handlers."""

from especialista_esocial.tools.busca import register_busca
from especialista_esocial.tools.contexto import register_contexto
from especialista_esocial.tools.enums import register_enums
from especialista_esocial.tools.eventos import register_eventos
from especialista_esocial.tools.how_to_use import register_how_to_use
from especialista_esocial.tools.mos import register_mos
from especialista_esocial.tools.nts import register_nts
from especialista_esocial.tools.regras import register_regras
from especialista_esocial.tools.relacoes import register_relacoes
from especialista_esocial.tools.sumario import register_sumario
from especialista_esocial.tools.tabelas import register_tabelas
from especialista_esocial.tools.tipos import register_tipos
from especialista_esocial.tools.validar_xml import register_validar_xml
from especialista_esocial.tools.versoes import register_versoes
from especialista_esocial.tools.watcher_tools import register_watcher_tools
from especialista_esocial.tools.xsd import register_xsd

__all__ = [
    "register_busca",
    "register_how_to_use",
    "register_sumario",
    "register_eventos",
    "register_xsd",
    "register_regras",
    "register_tabelas",
    "register_enums",
    "register_tipos",
    "register_mos",
    "register_relacoes",
    "register_nts",
    "register_versoes",
    "register_contexto",
    "register_validar_xml",
    "register_watcher_tools",
]
