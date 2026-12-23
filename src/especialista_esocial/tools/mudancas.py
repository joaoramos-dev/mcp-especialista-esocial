"""Tool `mudancas`: o que mudou no site do eSocial ou na norma (docs/arquitetura.md, F5)."""

from __future__ import annotations

from collections import Counter
from collections.abc import Callable
from datetime import date
from typing import TYPE_CHECKING, Annotated

from fastmcp.exceptions import ToolError
from pydantic import Field

from especialista_esocial.core.esquemas import NaoEncontrado
from especialista_esocial.core.mudancas import CampoMudado
from especialista_esocial.tools.esquemas import _Data, _pacote, _parse_data, _Versao

if TYPE_CHECKING:
    from fastmcp import FastMCP

    from especialista_esocial.core.leiaute import Anexo
    from especialista_esocial.core.mudancas import (
        BaseMudancas,
        DocMudado,
        MudancasNorma,
        MudancasSite,
    )

LINHAS_POR_PARTE = 120
DOCS_POR_LISTA = 40
TEXTO_MAXIMO = 300
CAMPOS_DETALHADOS = 3  # até quantos eventos alterados a resposta detalha sem `evento`


def _corte(texto: str, limite: int = TEXTO_MAXIMO) -> str:
    t = " ".join(texto.split())
    return t if len(t) <= limite else t[: limite - 1].rstrip() + "…"


def _lista(itens: list[str], maximo: int = 15) -> str:
    extra = f" … (+{len(itens) - maximo})" if len(itens) > maximo else ""
    return ", ".join(itens[:maximo]) + extra


def _paginar(linhas: list[str], parte: int, chamada: str) -> str:
    total = max(1, -(-len(linhas) // LINHAS_POR_PARTE))
    parte = max(1, min(parte, total))
    pedaco = linhas[(parte - 1) * LINHAS_POR_PARTE : parte * LINHAS_POR_PARTE]
    if total > 1:
        pedaco = [f"(parte {parte} de {total})", *pedaco]
    if parte < total:
        pedaco += ["", f"→ {chamada}parte={parte + 1}) para continuar"]
    return "\n".join(pedaco)


# --- site ---------------------------------------------------------------------


def _doc(d: DocMudado) -> str:
    itens = f" (+{d.itens} itens internos)" if d.itens else ""
    return f"  {d.quando:%d/%m/%Y} [{d.fonte_id}] {d.titulo} ({d.tipo_doc}){itens}"


def _site(s: MudancasSite) -> list[str]:
    linhas = [
        f"Mudanças no site do eSocial desde {s.desde:%d/%m/%Y}: {len(s.novos)} novos, "
        f"{len(s.alterados)} alterados, {len(s.retirados)} retirados "
        f"({s.varreduras} varreduras concluídas no período)"
    ]
    if s.primeira_varredura and s.primeira_varredura.date() >= s.desde:
        linhas.append(
            f"A primeira varredura foi em {s.primeira_varredura:%d/%m/%Y}: tudo o que ela capturou aparece como novo."
        )
    for rotulo, docs in (("Novos", s.novos), ("Alterados", s.alterados), ("Retirados do site", s.retirados)):
        if not docs:
            continue
        linhas.append("")
        por_tipo = Counter(d.tipo_doc for d in docs)
        linhas.append(f"{rotulo} ({len(docs)}): " + ", ".join(f"{t} {n}" for t, n in por_tipo.most_common()))
        linhas.extend(_doc(d) for d in docs[:DOCS_POR_LISTA])
        if len(docs) > DOCS_POR_LISTA:
            linhas.append(f"  … e mais {len(docs) - DOCS_POR_LISTA}: filtre com tipo_doc ou use uma data mais recente")
    if not (s.novos or s.alterados or s.retirados):
        linhas.append("Nada mudou no período.")
    linhas.append("")
    linhas.append("→ documento(id) para ler; buscar(..., tipo_doc=...) para procurar dentro deles")
    return linhas


# --- norma --------------------------------------------------------------------


def _anexo(a: Anexo | None) -> str:
    if a is None:
        return "—"
    nt = f" NT {a.nt_texto}" if a.nt else ""
    rev = " rev." if a.rev else ""
    return f"{a.versao_leiaute}{nt}{rev} ({a.formato.upper()})"


def _campo_mudado(c: CampoMudado, marca: str = "~") -> list[str]:
    linhas = [f"  {marca} {c.caminho}"]
    for o_que, antes, depois in c.mudancas:
        if not antes:
            linhas.append(f"      {o_que}: {_corte(depois)}")
        elif not depois:
            linhas.append(f"      {o_que}: {_corte(antes)} → (removido)")
        elif len(antes) + len(depois) < 80:
            linhas.append(f"      {o_que}: {antes} → {depois}")
        else:
            linhas.append(f"      {o_que}:")
            linhas.append(f"        antes:  {_corte(antes)}")
            linhas.append(f"        depois: {_corte(depois)}")
    return linhas


def _norma(m: MudancasNorma, evento: str | None) -> list[str]:
    linhas = [
        "Mudanças na norma",
        f"  de:   {_pacote(m.de)}",
        f"  para: {_pacote(m.para)}",
    ]
    if m.padrao:
        de_qual = f"o XSD do {evento} é diferente" if evento else "os XSDs são diferentes"
        linhas.append(f"  (`de` = último pacote anterior em que {de_qual}; escolha outro com de_versao/de_data)")
    linhas.extend(f"Aviso: {a}" for a in m.avisos)

    linhas.append("")
    if m.eventos_novos:
        linhas.append("Eventos novos: " + ", ".join(f"{e} — {d}" for e, d in m.eventos_novos))
    if m.eventos_removidos:
        linhas.append("Eventos removidos: " + ", ".join(f"{e} — {d}" for e, d in m.eventos_removidos))
    if not (m.eventos_novos or m.eventos_removidos or m.eventos_alterados):
        linhas.append(f"XSD{' do ' + evento if evento else 's'}: sem mudanças.")
    if m.eventos_alterados:
        linhas.append(f"Eventos com XSD alterado ({len(m.eventos_alterados)}):")
        for e in m.eventos_alterados:
            partes = []
            if e.adicionados:
                partes.append(f"+{len(e.adicionados)} campos")
            if e.removidos:
                partes.append(f"−{len(e.removidos)} campos")
            if e.movidos:
                partes.append(f"{len(e.movidos)} movidos de grupo")
            if e.alterados:
                partes.append(f"{len(e.alterados)} alterados")
            linhas.append(f"  {e.evento} — {e.descricao}: {', '.join(partes) or 'só a ordem dos campos'}")
        detalhar = evento or len(m.eventos_alterados) <= CAMPOS_DETALHADOS
        if detalhar:
            for e in m.eventos_alterados:
                linhas.append("")
                linhas.append(f"{e.evento} — campos")
                linhas.extend(
                    f"  + {c.caminho} [{c.min_ocorr}-{c.max_ocorr}] {c.tipo_xsd or c.base or c.natureza}"
                    for c in e.adicionados
                )
                linhas.extend(f"  − {c.caminho}" for c in e.removidos)
                for mv in e.movidos:
                    linhas.extend(_campo_mudado(CampoMudado(mv.para, [("movido de", "", mv.de), *mv.mudancas]), "↔"))
                for c in e.alterados:
                    linhas.extend(_campo_mudado(c))
        else:
            linhas.append("  → mudancas(evento='<código>', ...) para os campos de um evento")

    de_r, para_r = m.anexos_regras
    linhas.append("")
    if de_r and para_r and de_r.id != para_r.id:
        linhas.append(f"Regras{' citadas pelo ' + evento if evento else ''} (anexo {_anexo(de_r)} → {_anexo(para_r)}):")
        if m.regras_novas:
            linhas.append(f"  novas: {_lista(m.regras_novas, 40)}")
        if m.regras_removidas:
            linhas.append(f"  removidas: {_lista(m.regras_removidas, 40)}")
        if m.regras_alteradas:
            if evento:
                for nome, antes, depois in m.regras_alteradas:
                    linhas.append(f"  ~ {nome}")
                    linhas.append(f"      antes:  {_corte(antes, 500)}")
                    linhas.append(f"      depois: {_corte(depois, 500)}")
            else:
                linhas.append(f"  texto alterado: {_lista([n for n, _, _ in m.regras_alteradas], 40)}")
        if not (m.regras_novas or m.regras_removidas or m.regras_alteradas):
            linhas.append("  sem mudanças")
        else:
            linhas.append("  → regra('<nome>', versao=..., data=...) para o texto de cada lado")
    elif de_r and para_r:
        linhas.append(f"Regras: o mesmo anexo dos dois lados ({_anexo(para_r)}), sem mudanças.")

    de_t, para_t = m.anexos_tabelas
    if evento is None and de_t and para_t and de_t.id != para_t.id:
        linhas.append("")
        linhas.append(f"Tabelas (anexo {_anexo(de_t)} → {_anexo(para_t)}):")
        for t in m.tabelas:
            if t.situacao != "alterada":
                linhas.append(f"  Tabela {t.numero} — {t.nome}: {t.situacao}")
                continue
            partes = []
            if t.novos:
                partes.append(f"códigos novos {_lista(t.novos)}")
            if t.removidos:
                partes.append(f"removidos {_lista(t.removidos)}")
            if t.alterados:
                partes.append(f"alterados {_lista(t.alterados)}")
            linhas.append(f"  Tabela {t.numero} — {t.nome}: " + "; ".join(partes))
        if not m.tabelas:
            linhas.append("  sem mudanças")
        else:
            linhas.append("  → tabela('<nº>', codigo='<código>', versao=..., data=...) para ver cada lado")
    return linhas


def register_mudancas(server: FastMCP, get_mudancas: Callable[[], BaseMudancas]) -> None:
    @server.tool(annotations={"readOnlyHint": True})
    async def mudancas(
        desde: Annotated[
            str | None,
            Field(
                description="AAAA-MM-DD: lista o que entrou, mudou ou saiu do site do eSocial desde essa data. "
                "Sem `desde`, compara a norma entre dois pacotes."
            ),
        ] = None,
        tipo_doc: Annotated[
            str | None, Field(description="Com `desde`: só documentos deste tipo (nota_tecnica, leiaute, xsd...)")
        ] = None,
        evento: Annotated[
            str | None, Field(description="Na comparação da norma: detalha só este evento, ex.: 'S-1200'")
        ] = None,
        versao: _Versao = None,
        data: _Data = None,
        de_versao: Annotated[
            str | None,
            Field(description="Versão do leiaute do lado antigo, ex.: 'S-1.2'. Padrão: o pacote anterior."),
        ] = None,
        de_data: Annotated[
            str | None, Field(description="Data AAAA-MM-DD do lado antigo: o pacote em produção nessa data")
        ] = None,
        parte: Annotated[int, Field(description="Parte da resposta, quando ela é longa", ge=1)] = 1,
    ) -> str:
        """O que mudou no eSocial.

        Com `desde`: documentos novos, alterados e retirados do site (notas técnicas, leiautes, XSDs,
        manuais...) desde a data. Sem `desde`: diferenças da norma entre dois pacotes (o de `versao`/`data`,
        padrão hoje, contra o de `de_versao`/`de_data`, padrão o anterior): eventos novos e removidos,
        campos incluídos, excluídos e alterados (ocorrência, tipo, tamanho, valores, validação), regras
        novas, removidas e com texto alterado, e códigos novos ou alterados nas tabelas.
        """
        base = get_mudancas()
        try:
            if desde:
                if evento or de_versao or de_data or versao or data:
                    raise ToolError(
                        "`desde` lista mudanças no site e não combina com evento, versao, data, de_versao ou de_data."
                    )
                try:
                    inicio = date.fromisoformat(desde)
                except ValueError as e:
                    raise ToolError(f"Data inválida '{desde}'. Use AAAA-MM-DD.") from e
                linhas = _site(await base.site(inicio, tipo_doc))
                chamada = f"mudancas(desde='{desde}', " + (f"tipo_doc='{tipo_doc}', " if tipo_doc else "")
                return _paginar(linhas, parte, chamada)
            if tipo_doc:
                raise ToolError("`tipo_doc` só vale com `desde`.")
            m = await base.norma(versao, _parse_data(data), de_versao, _parse_data(de_data), evento)
        except NaoEncontrado as e:
            raise ToolError(str(e)) from e
        args = [f"{k}='{v}'" for k, v in (("evento", evento), ("versao", versao), ("data", data), ("de_versao", de_versao), ("de_data", de_data)) if v]
        return _paginar(_norma(m, evento), parte, f"mudancas({', '.join(args)}{', ' if args else ''}")
