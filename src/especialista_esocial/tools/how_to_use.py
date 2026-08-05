"""Tool how_to_use: Progressive tool discovery.

Req 1.1: Sem params → lista tools com nome + descrição
Req 1.2: Tool válido → doc completa (params, modes, exemplos)
Req 1.3: Tool inválido → erro com lista válidas
Req 1.4: HATEOAS hints em todas respostas
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from fastmcp import FastMCP

# Registry de tools com documentação completa
# Estrutura: {nome: ToolDoc}


@dataclass(frozen=True)
class ToolDoc:
    """Documentação de uma tool."""

    name: str
    desc: str  # 1-line
    params: str  # Params com tipos
    modes: str | None  # Modes se houver
    examples: str  # Exemplos de uso
    hints: list[str]  # HATEOAS hints


TOOLS: dict[str, ToolDoc] = {
    "how_to_use": ToolDoc(
        name="how_to_use",
        desc="Ponto de entrada. Lista tools ou doc detalhada.",
        params="tool: str | None = None",
        modes=None,
        examples="""how_to_use()           → lista todas tools
how_to_use("eventos")  → doc completa de eventos""",
        hints=["sumario", "eventos"],
    ),
    "sumario": ToolDoc(
        name="sumario",
        desc="Overview compacto: stats de eventos, tabelas, regras, versão atual.",
        params="(nenhum)",
        modes=None,
        examples="""sumario()  → "eSocial S-1.3: 45 eventos, 27 tabelas, 200 regras..."  """,
        hints=["eventos", "tabelas", "regras"],
    ),
    "eventos": ToolDoc(
        name="eventos",
        desc="Fichas-resumo dos eventos eSocial.",
        params='mode: "list" | "get", evento: str | None, detail: "compact" | "full" = "compact"',
        modes="""list   → todos eventos (codigo, desc, status)
get    → evento completo (prerequisitos, regras, relacoes)""",
        examples="""eventos(mode="list")
eventos(mode="get", evento="S-1200")
eventos(mode="get", evento="S-1200", detail="full")""",
        hints=["xsd", "regras", "relacoes"],
    ),
    "xsd": ToolDoc(
        name="xsd",
        desc="Estrutura XML dos eventos (campos, tipos, validações).",
        params='mode: "get" | "campo", evento: str | None, campo: str | None, detail: "compact" | "full" = "compact"',
        modes="""get    → campos XSD do evento (tree view)
campo  → busca campo por nome em todos eventos""",
        examples="""xsd(mode="get", evento="S-1200")
xsd(mode="campo", campo="cpfTrab")""",
        hints=["enums", "tipos", "regras"],
    ),
    "mos": ToolDoc(
        name="mos",
        desc="Manual de Orientação do eSocial (seções por evento).",
        params='mode: "get" | "busca_secao", evento: str | None, secao: str | None, detail: "compact" | "full" = "compact"',
        modes="""get          → seções MOS do evento
busca_secao  → FTS no conteúdo MOS""",
        examples="""mos(mode="get", evento="S-1200")
mos(mode="busca_secao", secao="férias")""",
        hints=["eventos", "regras"],
    ),
    "regras": ToolDoc(
        name="regras",
        desc="Regras de validação do eSocial.",
        params='mode: "list" | "get" | "by_evento", nome: str | None, evento: str | None, detail: "compact" | "full" = "compact"',
        modes="""list      → todas regras (nome, desc)
get       → regra completa (eventos, campos, condicao)
by_evento → regras aplicáveis ao evento""",
        examples="""regras(mode="list")
regras(mode="get", nome="REGRA_VALIDA_CPF")
regras(mode="by_evento", evento="S-1200")""",
        hints=["eventos", "xsd"],
    ),
    "tabelas": ToolDoc(
        name="tabelas",
        desc="Tabelas de domínio eSocial (códigos válidos).",
        params='mode: "list" | "get" | "by_evento", nome: str | None, evento: str | None, detail: "compact" | "full" = "compact"',
        modes="""list      → todas tabelas (nome, desc)
get       → tabela com valores [{codigo, descricao}]
by_evento → tabelas usadas pelo evento""",
        examples="""tabelas(mode="list")
tabelas(mode="get", nome="Tabela-03")
tabelas(mode="by_evento", evento="S-1200")""",
        hints=["enums", "eventos"],
    ),
    "enums": ToolDoc(
        name="enums",
        desc="Enumerações XSD (valores válidos para campos).",
        params='mode: "list" | "get" | "by_campo", name: str | None, campo: str | None, detail: "compact" | "full" = "compact"',
        modes="""list     → todos enums (nome, desc)
get      → enum com valores [{valor, desc}]
by_campo → enum associado ao campo""",
        examples="""enums(mode="list")
enums(mode="get", name="tpInsc")
enums(mode="by_campo", campo="tpInsc")""",
        hints=["xsd", "tipos"],
    ),
    "tipos": ToolDoc(
        name="tipos",
        desc="Tipos XSD (patterns, lengths, restrições).",
        params='mode: "list" | "get", nome: str | None, detail: "compact" | "full" = "compact"',
        modes="""list → todos tipos (nome, base_type)
get  → tipo completo (doc, pattern, min/max_length)""",
        examples="""tipos(mode="list")
tipos(mode="get", nome="TS_cpfTrab")""",
        hints=["xsd", "enums"],
    ),
    "relacoes": ToolDoc(
        name="relacoes",
        desc="Dependências entre eventos (predecessores, dependentes).",
        params='mode: "get" | "chain", evento: str',
        modes="""get   → relações diretas (predecessor, dependente)
chain → cadeia completa (transitive closure)""",
        examples="""relacoes(mode="get", evento="S-1200")
relacoes(mode="chain", evento="S-1200")""",
        hints=["eventos"],
    ),
    "nts": ToolDoc(
        name="nts",
        desc="Notas Técnicas do eSocial.",
        params='mode: "list" | "get" | "busca_secao", nome: str | None, secao: str | None, detail: "compact" | "full" = "compact"',
        modes="""list        → todas NTs (nome, titulo, data)
get         → NT completa
busca_secao → busca no conteúdo""",
        examples="""nts(mode="list")
nts(mode="get", nome="NT-01-2024")
nts(mode="busca_secao", secao="RRA")""",
        hints=["versoes", "eventos"],
    ),
    "versoes": ToolDoc(
        name="versoes",
        desc="Versões do leiaute eSocial e changelogs.",
        params='mode: "atual" | "historico" | "diff", de: str | None, para: str | None',
        modes="""atual     → versão ativa + data vigência
historico → todas versões cronológicas
diff      → changelog entre versões de/para""",
        examples="""versoes(mode="atual")
versoes(mode="historico")
versoes(mode="diff", de="S-1.2", para="S-1.3")""",
        hints=["nts"],
    ),
    "busca": ToolDoc(
        name="busca",
        desc="Busca textual cross-módulo (FTS + vetorial).",
        params='query: str, modulo: str | None = None (eventos|xsd|mos|tabelas|enums|regras)',
        modes=None,
        examples="""busca(query="cpfTrab")
busca(query="férias", modulo="mos")""",
        hints=["xsd", "mos", "eventos"],
    ),
    "contexto": ToolDoc(
        name="contexto",
        desc="Contexto completo: eSocial × Conversor (agregado).",
        params='evento: str, detail: "compact" | "full" = "compact"',
        modes=None,
        examples="""contexto(evento="S-1200")
contexto(evento="S-1200", detail="full")""",
        hints=["eventos", "xsd", "regras", "relacoes"],
    ),
    "validar_xml": ToolDoc(
        name="validar_xml",
        desc="Valida XML contra XSD do evento.",
        params="evento: str, xml: str",
        modes=None,
        examples="""validar_xml(evento="S-1200", xml="<eSocial>...</eSocial>")""",
        hints=["xsd", "regras"],
    ),
}

VALID_TOOLS = list(TOOLS.keys())


def _format_tool_list() -> str:
    """Formata lista de tools com nome + descrição 1 linha."""
    lines = ["Tools disponíveis:", ""]
    for name, doc in TOOLS.items():
        lines.append(f"• {name}: {doc.desc}")
    lines.append("")
    lines.append("→ how_to_use(tool='<nome>') para doc completa")
    return "\n".join(lines)


def _format_tool_doc(doc: ToolDoc) -> str:
    """Formata documentação completa de uma tool."""
    lines = [
        f"# {doc.name}",
        "",
        doc.desc,
        "",
        "## Params",
        doc.params,
    ]

    if doc.modes:
        lines.extend(["", "## Modes", doc.modes])

    lines.extend(["", "## Exemplos", doc.examples])

    if doc.hints:
        hints_str = ", ".join(doc.hints)
        lines.extend(["", f"→ Relacionadas: {hints_str}"])

    return "\n".join(lines)


def _format_invalid_tool(tool: str) -> str:
    """Formata erro para tool inválida com lista de válidas."""
    valid_str = ", ".join(VALID_TOOLS)
    return f"Tool '{tool}' não encontrada.\n\nTools válidas: {valid_str}"


def register_how_to_use(server: FastMCP) -> None:
    """Registra tool how_to_use no server."""

    @server.tool()
    async def how_to_use(tool: str | None = None) -> str:
        """Ponto de entrada. Sem params: lista tools. Com tool: doc detalhada.

        Args:
            tool: Nome da tool para ver documentação (opcional).
                  Se omitido, lista todas as tools disponíveis.

        Returns:
            Lista de tools ou documentação completa da tool especificada.
        """
        # Req 1.1: sem params → lista
        if tool is None:
            return _format_tool_list()

        # Normaliza nome (case-insensitive)
        tool_lower = tool.lower().strip()

        # Req 1.2: tool válido → doc completa
        if tool_lower in TOOLS:
            return _format_tool_doc(TOOLS[tool_lower])

        # Req 1.3: tool inválido → erro com lista válidas
        return _format_invalid_tool(tool)
