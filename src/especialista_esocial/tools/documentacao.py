"""Tools da camada genérica: buscar, documento e status_base (docs/arquitetura.md, F1)."""

from __future__ import annotations

from collections.abc import Callable
from typing import TYPE_CHECKING, Annotated

from fastmcp.exceptions import ToolError
from pydantic import Field

from especialista_esocial.ingestao.xsd import ordem_versao

if TYPE_CHECKING:
    from fastmcp import FastMCP

    from especialista_esocial.core.documentos import BaseDocumentos, Documento, Status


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
                description="Filtra por tipo: nota_tecnica, nota_orientativa, mos, manual, leiaute, xsd, wsdl, "
                "pacote_comunicacao, faq, legislacao, pagina, arquivo. status_base() mostra os tipos existentes."
            ),
        ] = None,
        evento: Annotated[str | None, Field(description="Só trechos que citam o evento, ex.: S-1200")] = None,
        incluir_retirados: Annotated[bool, Field(description="Inclui documentos que saíram do site")] = False,
        limite: Annotated[int, Field(ge=1, le=30)] = 10,
    ) -> str:
        """Busca (textual + semântica) em toda a documentação do eSocial capturada do gov.br (manuais, MOS, notas técnicas,
        notas orientativas, leiautes, XSDs, WSDLs, perguntas frequentes e páginas do site).

        Devolve trechos com o documento de origem. Use documento(id) para ler o documento ou a seção inteira.
        """
        consulta = consulta.strip()
        if not consulta:
            raise ToolError("Informe a consulta.")
        base = get_base()
        busca = await base.buscar(consulta, tipo_doc, evento, incluir_retirados, limite)
        achados = busca.achados
        rodape = "" if busca.modo == "hibrida" else f"\n(Busca só textual: {busca.aviso}.)"
        if not achados:
            dica = ""
            if tipo_doc and tipo_doc not in await base.tipos_doc():
                dica = f" O tipo '{tipo_doc}' não existe na base; veja status_base()."
            return f"Nada encontrado para '{consulta}'.{dica} Tente termos mais gerais ou sem filtros.{rodape}"
        linhas = [f"{len(achados)} trechos para '{consulta}':"]
        for a in achados:
            linhas.append("")
            linhas.append(f"[{a.fonte_id}] {a.titulo} ({a.tipo_doc})")
            if a.secao:
                linhas.append(f"  Seção: {a.secao}")
            linhas.append(f"  {a.trecho}")
            linhas.append(f"  {a.url}")
            if a.copias > 1:
                linhas.append(f"  (o mesmo trecho está em mais {a.copias - 1} documentos)")
        linhas.append("")
        linhas.append("→ documento(id=<n>, secao='<título>') para ler a seção inteira")
        return "\n".join(linhas) + rodape

    @server.tool(annotations={"readOnlyHint": True})
    async def documento(
        id: Annotated[int, Field(description="Número do documento, como aparece em buscar() entre colchetes")],
        secao: Annotated[str | None, Field(description="Parte do título da seção a ler")] = None,
        parte: Annotated[int, Field(ge=1, description="Para documentos longos, a parte a ler")] = 1,
        versao: Annotated[int | None, Field(description="Id de uma versão antiga; padrão: a vigente")] = None,
    ) -> str:
        """Lê um documento da base: metadados, histórico de versões, itens (se for ZIP) e o texto.

        Documentos longos vêm em partes; use `secao` para ir direto ao ponto.
        """
        doc = await get_base().documento(id, secao=secao, parte=parte, versao_id=versao)
        if doc is None:
            alvo = f"versão {versao} do documento {id}" if versao else f"documento {id}"
            raise ToolError(f"Não existe {alvo}. Use buscar() para encontrar documentos.")
        return _formatar_documento(doc, secao)

    @server.tool(annotations={"readOnlyHint": True})
    async def status_base() -> str:
        """Estado da base: última varredura do gov.br (novos, alterados, retirados, falhas)
        e quantos documentos existem por tipo."""
        return _formatar_status(await get_base().status())
