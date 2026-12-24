"""Tools da camada genérica: buscar, documento e status_base (docs/arquitetura.md, F1)."""

from __future__ import annotations

import re
from collections.abc import Callable
from typing import TYPE_CHECKING, Annotated

from fastmcp.exceptions import ToolError
from pydantic import Field

from especialista_esocial.ingestao.xsd import ordem_versao

if TYPE_CHECKING:
    from fastmcp import FastMCP

    from especialista_esocial.core.documentos import Achado, BaseDocumentos, Documento, Status


URL_BASE = "https://www.gov.br/esocial/pt-br/"
IGUAIS_LISTADOS = 3


def _curto(texto: str, maximo: int) -> str:
    return texto if len(texto) <= maximo else texto[: maximo - 1].rstrip() + "…"


def _agrupar_iguais(achados: list[Achado]) -> list[list[Achado]]:
    """Agrupa achados cujo recorte começa igual: o mesmo parágrafo em versões diferentes de um documento."""
    grupos: dict[str, list[Achado]] = {}
    for a in achados:
        chave = re.sub(r"\W+", "", a.trecho.lower())[:80]
        grupos.setdefault(chave, []).append(a)
    # o grupo fica na posição do mais relevante, e mostra primeiro a versão mais recente do documento
    return [sorted(g, key=lambda a: _recencia(a.url), reverse=True) for g in grupos.values()]


def _recencia(url: str) -> tuple[int, ...]:
    """Ordem aproximada de versão pelo nome do arquivo: mos-s-1-3-…-12-2026 > mos-s-1-1 > mos-2-5."""
    nome = url.lower().rsplit("/", 1)[-1]
    if m := re.search(r"s-?(\d)-(\d)", nome):
        versao = (1, int(m[1]), int(m[2]))
    elif m := re.search(r"(?<!\d)2-(\d)", nome):
        versao = (0, 2, int(m[1]))
    else:
        versao = (-1, 0, 0)
    no = re.findall(r"(\d{2})-(\d{4})", nome)
    return (*versao, *((int(no[-1][1]), int(no[-1][0])) if no else (0, 0)))


def _data(d) -> str:
    return d.strftime("%d/%m/%Y %H:%M") if d else "—"


def _formatar_documento(doc: Documento, secao: str | None) -> str:
    v = doc.versao
    linhas = [
        f"[{doc.id}] {doc.titulo}",
        f"Tipo: {doc.tipo_doc} | Situação: {doc.status} | URL: {doc.url}",
    ]
    if doc.origem:
        linhas.append(f"Dentro do arquivo [{doc.origem[0]}] {doc.origem[1]}")
    linhas.append(
        f"Versão {v.id}{' (vigente)' if v.vigente else ' (antiga)'}: capturada em {_data(v.capturado_em)}"
        + (f" | {v.publicado_em}" if v.publicado_em else "")
        + f" | {v.tamanho:,} bytes | sha256 {v.sha256[:12]}…".replace(",", ".")
    )
    if len(doc.versoes) > 1:
        outras = ", ".join(f"{o.id} ({_data(o.capturado_em)})" for o in doc.versoes if o.id != v.id)
        linhas.append(f"Outras versões: {outras} → documento(id={doc.id}, versao=<id>)")
    if doc.itens:
        linhas.append("")
        linhas.append(f"{len(doc.itens)} itens no arquivo:")
        linhas.extend(f"  [{i}] {u.split('!/', 1)[-1]}" for i, u in doc.itens[:200])
        if len(doc.itens) > 200:
            linhas.append(f"  … e mais {len(doc.itens) - 200}")
    if v.status_extracao != "ok":
        linhas.append(f"Sem texto extraído ({v.status_extracao}).")
    if not doc.texto:
        if secao:
            linhas.append(f"\nNenhuma seção contém '{secao}'.")
        if doc.secoes:
            linhas.append("\nSeções: " + " | ".join(doc.secoes[:60]))
        return "\n".join(linhas)

    linhas.append("")
    if secao:
        linhas.append(f"Seções com '{secao}':")
    elif doc.total_partes > 1:
        linhas.append(
            f"Parte {doc.parte} de {doc.total_partes} → documento(id={doc.id}, parte={doc.parte + 1}) para continuar, "
            f"ou documento(id={doc.id}, secao='...') para ir direto a uma seção."
        )
    for titulo, texto in doc.texto:
        linhas.append("")
        if titulo:
            linhas.append(f"## {titulo}")
        linhas.append(texto)
    if doc.total_partes > 1 and not secao and doc.parte == 1 and doc.secoes:
        linhas.append("")
        linhas.append("Seções do documento: " + " | ".join(doc.secoes[:80]))
    return "\n".join(linhas)


def _formatar_status(st: Status) -> str:
    linhas = []
    u = st.ultima
    if u is None:
        linhas.append("Nenhuma varredura feita ainda. A base está vazia.")
    else:
        linhas.append(
            f"Última varredura #{u.id}: {u.status}, iniciada {_data(u.iniciada_em)}, finalizada {_data(u.finalizada_em)}"
        )
        linhas.append(
            f"  novos {u.novos} | alterados {u.alterados} | inalterados {u.inalterados}"
            f" | retirados {u.retirados} | falhas {u.falhas}"
        )
        if u.detalhes.get("retirada_suspensa"):
            linhas.append(f"  Retirada suspensa: {u.detalhes['retirada_suspensa']}")
        for rotulo in ("novos", "alterados", "retirados", "reprocessados"):
            urls = u.detalhes.get(rotulo) or []
            if urls and (rotulo != "novos" or len(urls) <= 10):  # 1ª carga: centenas de novos
                linhas.append(f"  {rotulo.capitalize()}:")
                linhas.extend(f"    {x}" for x in urls[:10])
                if len(urls) > 10:
                    linhas.append(f"    … e mais {len(urls) - 10}")
        falhas = u.detalhes.get("falhas") or {}
        if falhas:
            linhas.append("  Falhas:")
            linhas.extend(f"    {url}: {erro}" for url, erro in list(falhas.items())[:10])
    total = sum(st.por_tipo.values())
    linhas.append("")
    linhas.append(f"Documentos ativos: {total} | retirados: {st.retirados} | versões: {st.versoes} | trechos: {st.trechos}")
    if st.trechos:
        pct = 100 * st.com_embedding / st.trechos
        linhas.append(f"Busca semântica: {st.com_embedding} de {st.trechos} trechos com embedding ({pct:.0f}%)")
    if st.sem_texto:
        linhas.append(f"Documentos sem texto extraído (escaneados ou formato não suportado): {st.sem_texto}")
    if st.por_tipo:
        linhas.append("Por tipo: " + ", ".join(f"{t} {n}" for t, n in st.por_tipo.items()))
    if st.esquemas:
        versoes = sorted(st.esquemas, key=ordem_versao)
        linhas.append(
            f"XSDs estruturados (evento, campo, validar_xml): {sum(st.esquemas.values())} pacotes, versões "
            + ", ".join(versoes)
        )
    if st.anexos:
        versoes = sorted(st.anexos, key=ordem_versao)
        linhas.append(
            f"Anexos do leiaute estruturados (regra, tabela): {sum(st.anexos.values())} documentos, versões "
            + ", ".join(versoes)
        )
    if not st.esquemas and not st.anexos and u is not None:
        linhas.append("XSDs e anexos do leiaute ainda não estruturados (rode a ingestão completa).")
    return "\n".join(linhas)


def register_documentacao(server: FastMCP, get_base: Callable[[], BaseDocumentos]) -> None:
    @server.tool(annotations={"readOnlyHint": True})
    async def buscar(
        consulta: Annotated[str, Field(description="Termos ou frase. Aceita \"frase exata\", OR e -exclusão.")],
        tipo_doc: Annotated[
            str | None,
            Field(
                description="nota_tecnica, nota_orientativa, mos, manual_desenvolvedor, manual, leiaute, xsd, faq, legislacao, pagina..."
            ),
        ] = None,
        evento: Annotated[str | None, Field(description="Só trechos que citam o evento, ex.: S-1200")] = None,
        incluir_retirados: Annotated[bool, Field(description="Inclui documentos que saíram do site")] = False,
        limite: Annotated[int, Field(ge=1, le=30)] = 6,
    ) -> str:
        """Busca em toda a documentação do eSocial (manuais, MOS, NTs, NOs, leiautes, FAQ, páginas)."""
        consulta = consulta.strip()
        if not consulta:
            raise ToolError("Informe a consulta.")
        base = get_base()
        # pede folga: trechos iguais em documentos diferentes (versões do MOS, do manual) viram um só
        busca = await base.buscar(consulta, tipo_doc, evento, incluir_retirados, 30)
        grupos = _agrupar_iguais(busca.achados)[:limite]
        achados = [g[0] for g in grupos]
        rodape = "" if busca.modo == "hibrida" else f"\n(Busca só textual: {busca.aviso}.)"
        if not achados:
            dica = ""
            if tipo_doc and tipo_doc not in await base.tipos_doc():
                dica = f" O tipo '{tipo_doc}' não existe na base; veja status_base()."
            return f"Nada encontrado para '{consulta}'.{dica} Tente termos mais gerais ou sem filtros.{rodape}"
        linhas = [f"{len(achados)} trechos para '{consulta}' (URLs relativas a {URL_BASE}):"]
        for a, *iguais in grupos:
            secao = f" · {_curto(a.secao, 70)}" if a.secao else ""
            copias = f" (+{a.copias - 1} cópias)" if a.copias > 1 else ""
            linhas.append("")
            linhas.append(f"[{a.fonte_id}] {_curto(a.titulo, 90)} ({a.tipo_doc}){secao}")
            linhas.append(f"  {a.trecho}")
            linhas.append(f"  {a.url.removeprefix(URL_BASE)}{copias}")
            for i in iguais[:IGUAIS_LISTADOS]:
                linhas.append(f"  também em [{i.fonte_id}] {i.url.removeprefix(URL_BASE)}")
            if len(iguais) > IGUAIS_LISTADOS:
                linhas.append(f"  e em mais {len(iguais) - IGUAIS_LISTADOS} documento(s)")
        linhas.append("")
        linhas.append("→ documento(id, secao='<título>') lê a seção inteira")
        return "\n".join(linhas) + rodape

    @server.tool(annotations={"readOnlyHint": True})
    async def documento(
        id: Annotated[int, Field(description="Número do documento, como aparece em buscar() entre colchetes")],
        secao: Annotated[str | None, Field(description="Parte do título da seção a ler")] = None,
        parte: Annotated[int, Field(ge=1, description="Para documentos longos, a parte a ler")] = 1,
        versao: Annotated[int | None, Field(description="Id de uma versão antiga; padrão: a vigente")] = None,
    ) -> str:
        """Lê um documento: metadados, versões capturadas e o texto, em partes; `secao` vai direto ao ponto."""
        doc = await get_base().documento(id, secao=secao, parte=parte, versao_id=versao)
        if doc is None:
            alvo = f"versão {versao} do documento {id}" if versao else f"documento {id}"
            raise ToolError(f"Não existe {alvo}. Use buscar() para encontrar documentos.")
        return _formatar_documento(doc, secao)

    @server.tool(annotations={"readOnlyHint": True})
    async def status_base() -> str:
        """Última varredura do gov.br e documentos por tipo."""
        return _formatar_status(await get_base().status())
