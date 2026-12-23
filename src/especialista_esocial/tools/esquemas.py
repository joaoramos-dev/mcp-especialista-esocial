"""Tools da camada estruturada dos XSDs: evento, campo, dominio e validar_xml (docs/arquitetura.md, F3)."""

from __future__ import annotations

from collections.abc import Callable
from datetime import date
from typing import TYPE_CHECKING, Annotated

from fastmcp.exceptions import ToolError
from pydantic import Field

from especialista_esocial.core.esquemas import BaseEsquemas, NaoEncontrado
from especialista_esocial.core.linha_do_tempo import BaseLinhaDoTempo

if TYPE_CHECKING:
    from fastmcp import FastMCP

    from especialista_esocial.core.esquemas import (
        CampoInfo,
        FichaEvento,
        Pacote,
        TipoInfo,
    )
    from especialista_esocial.core.leiaute import BaseLeiaute, ContextoEvento
    from especialista_esocial.core.linha_do_tempo import LinhaCampo, LinhaEvento, Marco

CAMPOS_POR_PARTE = 40

_Versao = Annotated[
    str | None,
    Field(description="Versão do leiaute, ex.: 'S-1.3', 'S-1.2', '2.5'. Padrão: a mais recente."),
]
_Data = Annotated[
    str | None,
    Field(
        description="Data de referência AAAA-MM-DD: usa o pacote em produção nessa data. "
        "Padrão: hoje. Uma data futura mostra o pacote já programado."
    ),
]


def _parse_data(valor: str | None) -> date | None:
    if not valor:
        return None
    try:
        return date.fromisoformat(valor.strip())
    except ValueError as e:
        raise ToolError(f"Data inválida '{valor}': use AAAA-MM-DD, ex.: 2026-12-14.") from e


def _pacote(p: Pacote) -> str:
    quando = (
        f"em produção desde {p.producao_em:%d/%m/%Y}" if p.producao_em else "sem data de produção"
    )
    nt = f", até a NT {p.nt}" if p.nt else ""
    return f"leiaute {p.versao_leiaute}, pacote {quando}{nt}"


def _ocorrencia(c: CampoInfo) -> str:
    if str(c.min_ocorr) == c.max_ocorr:
        return c.max_ocorr
    return f"{c.min_ocorr}-{c.max_ocorr}"


def _valores(valores: list, maximo: int = 8) -> str:
    if len(valores) > maximo:
        return f"{len(valores)} valores possíveis"
    return ", ".join(f"{v}={d}" if d else str(v) for v, d in valores)


def _tipo(c) -> str:
    """Resumo do tipo de um campo ou tipo simples: 'string(1-60)', 'decimal(14,2)', 'byte: 1=Original, 2=...'."""
    r = c.restricoes or {}
    base = c.base or "?"
    if c.valores:
        return f"{base}: {_valores(c.valores)}"
    partes = []
    if "tamanho" in r:
        partes.append(r["tamanho"])
    elif "tamanho_min" in r or "tamanho_max" in r:
        partes.append(f"{r.get('tamanho_min', '0')}-{r.get('tamanho_max', '…')}")
    if "digitos" in r:
        partes.append(
            f"{r['digitos']},{r.get('decimais', '0')}" if "decimais" in r else r["digitos"]
        )
    texto = f"{base}({', '.join(partes)})" if partes else base
    if "padrao" in r:
        texto += f" padrão {r['padrao']}"
    limites = [
        f"{nome} {r[chave]}"
        for chave, nome in (
            ("minimo", "≥"),
            ("maior_que", ">"),
            ("maximo", "≤"),
            ("menor_que", "<"),
        )
        if chave in r
    ]
    if limites:
        texto += " " + " ".join(limites)
    return texto


def _detalhes(c: CampoInfo, recuo: str = "  ") -> list[str]:
    linhas = []
    if c.descricao:
        linhas.append(f"{recuo}Descrição: {c.descricao}")
    if c.natureza != "grupo":
        tipo = f"{c.tipo_xsd} → " if c.tipo_xsd else ""
        linhas.append(f"{recuo}Tipo: {tipo}{_tipo(c) if not c.valores else c.base}")
        if c.valores:
            linhas.append(
                f"{recuo}Valores: " + "; ".join(f"{v} = {d}" if d else str(v) for v, d in c.valores)
            )
    if c.escolha:
        linhas.append(f"{recuo}Alternativa: um entre os grupos/campos irmãos (xs:choice)")
    if c.condicao:
        linhas.append(f"{recuo}Condição: {c.condicao}")
    if c.chave:
        linhas.append(f"{recuo}Chave: {c.chave}")
    if c.validacao:
        linhas.append(f"{recuo}Validação: {c.validacao}")
    if c.regras:
        linhas.append(f"{recuo}Regras: {', '.join(c.regras)}")
    return linhas


def _arvore(campos: list[CampoInfo]) -> list[str]:
    linhas = []
    for c in campos:
        recuo = "  " * c.nivel
        alt = "*" if c.escolha else ""
        if c.natureza == "grupo":
            desc = f" — {c.descricao[:90]}" if c.descricao else ""
            linhas.append(f"{recuo}{alt}{c.nome} [{_ocorrencia(c)}]{desc}")
        else:
            nome = f"@{c.nome}" if c.natureza == "atributo" else c.nome
            linhas.append(f"{recuo}{alt}{nome} [{_ocorrencia(c)}] {_tipo(c)}")
    return linhas


def _lista_campos(campos: list[str], maximo: int = 6) -> str:
    extra = f" +{len(campos) - maximo}" if len(campos) > maximo else ""
    return ", ".join(campos[:maximo]) + extra


def _contexto(f: FichaEvento, ctx: ContextoEvento) -> list[str]:
    linhas = []
    if ctx.usa:
        linhas.append("Depende de (campos validados contra outros eventos):")
        linhas.extend(f"  {e}: {_lista_campos(c)}" for e, c in ctx.usa.items())
    if ctx.usado_por:
        linhas.append(f"Citado por: {', '.join(ctx.usado_por)}")
    if ctx.tabelas:
        linhas.append("Tabelas do leiaute usadas:")
        linhas.extend(
            f"  Tabela {n}{f' — {nome}' if nome else ''}: {_lista_campos(c)}" for n, nome, c in ctx.tabelas
        )
        linhas.append(f"  → tabela('<nº>', versao='{f.pacote.versao_leiaute}')")
    if ctx.anexo_regras:
        linhas.append(f"→ regra(evento='{f.evento}') para o texto das regras do evento")
    if ctx.regras_sem_descricao:
        linhas.append(f"Regras sem texto no anexo: {', '.join(ctx.regras_sem_descricao)}")
    return linhas


def _ficha(f: FichaEvento, grupo: str | None, parte: int, ctx: ContextoEvento | None = None) -> str:
    linhas = [f"{f.evento} — {f.descricao}", f"{f.arquivo} · {_pacote(f.pacote)}"]
    outras = [v for v in f.versoes if v != f.pacote.versao_leiaute]
    if outras:
        linhas.append(f"Também existe nas versões: {', '.join(outras)}")
    if f.proximo:
        nt = f" (NT {f.proximo.nt})" if f.proximo.nt else ""
        linhas.append(
            f"Pacote programado para {f.proximo.producao_em:%d/%m/%Y}{nt} → "
            f"evento('{f.evento}', data='{f.proximo.producao_em.isoformat()}')"
        )

    if grupo:
        alvo = next(
            (
                c
                for c in f.campos
                if c.natureza == "grupo"
                and (c.nome.lower() == grupo.lower() or c.caminho.lower() == grupo.lower())
            ),
            None,
        )
        if alvo is None:
            grupos = sorted({c.nome for c in f.campos if c.natureza == "grupo"})
            raise ToolError(
                f"Grupo '{grupo}' não existe no {f.evento}. Grupos: {', '.join(grupos)}"
            )
        sub = [
            c
            for c in f.campos
            if c.caminho == alvo.caminho or c.caminho.startswith(alvo.caminho + "/")
        ]
        total = max(1, -(-len(sub) // CAMPOS_POR_PARTE))
        parte = max(1, min(parte, total))
        pedaco = sub[(parte - 1) * CAMPOS_POR_PARTE : parte * CAMPOS_POR_PARTE]
        linhas.append("")
        linhas.append(
            f"Grupo {alvo.caminho} ({len(sub)} itens)"
            + (f" — parte {parte} de {total}" if total > 1 else "")
        )
        for c in pedaco:
            linhas.append("")
            linhas.append(f"{c.caminho} [{_ocorrencia(c)}] ({c.natureza})")
            linhas.extend(_detalhes(c))
        if parte < total:
            linhas.append("")
            linhas.append(
                f"→ evento('{f.evento}', grupo='{grupo}', parte={parte + 1}) para continuar"
            )
        return "\n".join(linhas)

    raiz = next((c for c in f.campos if c.nivel == 0 and c.natureza == "grupo"), None)
    if raiz and raiz.regras:
        linhas.append(f"Regras do evento ({len(raiz.regras)}): {', '.join(raiz.regras)}")
    if ctx:
        linhas.extend(_contexto(f, ctx))
    linhas.append("")
    linhas.append(
        f"Campos ({len(f.campos)}) — [ocorrência: 1, 0-1, 1-N…] · * = alternativa (xs:choice):"
    )
    linhas.extend(_arvore(f.campos))
    linhas.append("")
    linhas.append(
        f"→ evento('{f.evento}', grupo='<nome>') para descrição, condição e validação de cada campo do grupo"
    )
    linhas.append(f"→ campo('<nome>', evento='{f.evento}') para os detalhes de um campo")
    return "\n".join(linhas)


def _campos(pacote: Pacote, nome: str, campos: list[CampoInfo]) -> str:
    # o mesmo campo costuma ter a mesma definição em vários eventos: agrupa por definição
    grupos: dict[tuple, list[CampoInfo]] = {}
    for c in campos:
        chave = (
            c.descricao,
            c.validacao,
            c.condicao,
            c.tipo_xsd,
            c.base,
            str(c.restricoes),
            str(c.valores),
            c.natureza,
        )
        grupos.setdefault(chave, []).append(c)
    eventos = sorted({c.evento for c in campos})
    linhas = [
        f"{campos[0].nome}: {len(campos)} ocorrência(s) em {len(eventos)} evento(s) · {_pacote(pacote)}",
        f"Eventos: {', '.join(eventos)}",
    ]
    for i, defs in enumerate(grupos.values(), start=1):
        linhas.append("")
        if len(grupos) > 1:
            linhas.append(f"Definição {i} de {len(grupos)}:")
        linhas.extend(_detalhes(defs[0], recuo="  "))
        linhas.append("  Onde:")
        linhas.extend(f"    [{c.evento}] {c.caminho} [{_ocorrencia(c)}]" for c in defs[:40])
        if len(defs) > 40:
            linhas.append(f"    … e mais {len(defs) - 40}")
    return "\n".join(linhas)


# --- linha do tempo ------------------------------------------------------------

HISTORIAS_POR_RESPOSTA = 15  # histórias distintas de um campo detalhadas numa resposta
NOMES_POR_MARCO = 5


def _rotulo(p: Pacote) -> str:
    nt = f" NT {p.nt}" if p.nt else ""
    if p.producao_em is None:
        return f"{p.versao_leiaute}{nt}"
    programado = ", programado" if p.producao_em > date.today() else ""
    return f"{p.versao_leiaute}{nt} (produção {p.producao_em:%d/%m/%Y}{programado})"


def _mudancas_curtas(mudancas: list[tuple[str, str, str]], maximo: int = 4) -> str:
    partes = []
    for o_que, antes, depois in mudancas[:maximo]:
        if not antes or not depois:
            partes.append(f"{o_que}: {antes or depois}" if len(antes or depois) <= 60 else o_que)
        elif len(antes) + len(depois) <= 60:
            partes.append(f"{o_que}: {antes} → {depois}")
        else:
            partes.append(f"{o_que} alterada" if o_que.endswith("ção") else f"{o_que} alterado")
    if len(mudancas) > maximo:
        partes.append(f"e mais {len(mudancas) - maximo}")
    return "; ".join(partes)


def _marco(m: Marco) -> str:
    rotulo = _rotulo(m.pacote)
    if m.o_que == "movido":
        extra = f"; {_mudancas_curtas(m.mudancas)}" if m.mudancas else ""
        return f"{rotulo}: mudou de grupo (antes {m.de}){extra}"
    if m.o_que == "mudou":
        return f"{rotulo}: mudou — {_mudancas_curtas(m.mudancas)}"
    if m.o_que == "evento retirado":
        return f"{rotulo}: saiu junto com o evento"
    return f"{rotulo}: {m.o_que}"


def _historico_campo(nome: str, linhas: list[LinhaCampo]) -> list[str]:
    historias: dict[tuple, list[LinhaCampo]] = {}
    for linha in linhas:
        historias.setdefault(linha.assinatura(), []).append(linha)
    eventos = sorted({linha.evento for linha in linhas})
    saida = [
        f"Linha do tempo de {nome}: {len(linhas)} ocorrência(s) em {len(eventos)} evento(s), "
        f"{len(historias)} história(s) distinta(s)"
    ]
    for grupo in list(historias.values())[:HISTORIAS_POR_RESPOSTA]:
        saida.append("")
        saida.extend(f"[{linha.evento}] {linha.caminho}" for linha in grupo[:3])
        if len(grupo) > 3:
            saida.append(f"… e mais {len(grupo) - 3} ocorrência(s) com a mesma história")
        saida.extend(f"  · {_marco(m)}" for m in grupo[0].marcos)
        if grupo[0].existe:
            saida.append("  · existe no pacote mais recente")
    if len(historias) > HISTORIAS_POR_RESPOSTA:
        saida.append("")
        saida.append(
            f"… e mais {len(historias) - HISTORIAS_POR_RESPOSTA} história(s): filtre com evento='S-NNNN'"
        )
    return saida


def _resumo_historico(nome: str, linhas: list[LinhaCampo]) -> str:
    marcos = [m for linha in linhas for m in linha.marcos]
    primeiro = min((m.pacote for m in marcos), key=BaseEsquemas._posicao)
    com_mudanca = {m.pacote.id for m in marcos if m.o_que != "entrou" or m.pacote.id != primeiro.id}
    depois = (
        f"mudanças em {len(com_mudanca)} pacote(s)" if com_mudanca else "sem mudanças desde então"
    )
    return f"Linha do tempo: existe desde {_rotulo(primeiro)}; {depois} → campo('{nome}', historico=True)"


def _historico_evento(le: LinhaEvento) -> str:
    def nomes(itens: list[str]) -> str:
        extra = f" e mais {len(itens) - NOMES_POR_MARCO}" if len(itens) > NOMES_POR_MARCO else ""
        return ", ".join(itens[:NOMES_POR_MARCO]) + extra

    com_mudanca = sum(1 for m in le.marcos if m.o_que == "mudou")
    saida = [
        f"{le.evento} — {le.descricao}",
        f"Linha do tempo: existe em {le.pacotes} pacote(s); o XSD mudou em {com_mudanca}",
        "",
    ]
    ultimo_mudou = None
    for m in le.marcos:
        if m.o_que != "mudou":
            saida.append(f"{_rotulo(m.pacote)}: {m.o_que}")
            continue
        ultimo_mudou = m
        c = m.comparacao
        partes = []
        if c is not None:
            if c.adicionados:
                partes.append(f"+ {nomes([x.nome for x in c.adicionados])}")
            if c.removidos:
                partes.append(f"− {nomes([x.nome for x in c.removidos])}")
            if c.movidos:
                partes.append(f"↔ {nomes([x.para.rsplit('/', 1)[-1] for x in c.movidos])}")
            if c.alterados:
                partes.append(f"~ {nomes([x.caminho.rsplit('/', 1)[-1] for x in c.alterados])}")
        if m.descricao:
            partes.append("descrição do evento alterada")
        saida.append(f"{_rotulo(m.pacote)}: {' | '.join(partes)}")
    if ultimo_mudou is not None:
        p = ultimo_mudou.pacote
        data = f", data='{p.producao_em:%Y-%m-%d}'" if p.producao_em else ""
        saida.append("")
        saida.append(
            "+ entrou · − saiu · ↔ mudou de grupo · ~ alterado. Detalhe de um marco: "
            f"mudancas(evento='{le.evento}', versao='{p.versao_leiaute}'{data})"
        )
    return "\n".join(saida)


def _dominio(pacote: Pacote, tipos: list[TipoInfo]) -> str:
    linhas = [f"{len(tipos)} tipo(s) do tipos.xsd · {_pacote(pacote)}"]
    for t in tipos:
        linhas.append("")
        linhas.append(f"{t.nome}: {_tipo(t) if not t.valores else t.base}")
        if t.descricao:
            linhas.append(f"  Descrição: {t.descricao}")
        if t.validacao:
            linhas.append(f"  Validação: {t.validacao}")
        if t.valores:
            linhas.append(f"  Valores ({len(t.valores)}):")
            linhas.extend(f"    {v} = {d}" if d else f"    {v}" for v, d in t.valores)
        if t.usado_em:
            linhas.append(f"  Usado em: {'; '.join(t.usado_em)}")
    return "\n".join(linhas)


def register_esquemas(
    server: FastMCP,
    get_esquemas: Callable[[], BaseEsquemas],
    get_leiaute: Callable[[], BaseLeiaute] | None = None,
) -> None:
    @server.tool(annotations={"readOnlyHint": True})
    async def evento(
        codigo: Annotated[
            str | None,
            Field(description="Código do evento, ex.: 'S-1200' ou '1200'. Vazio lista os eventos."),
        ] = None,
        grupo: Annotated[
            str | None,
            Field(
                description="Nome de um grupo do evento (ex.: 'dmDev') para ver os detalhes de cada campo dele"
            ),
        ] = None,
        parte: Annotated[
            int, Field(description="Parte da listagem do grupo, quando ele é grande", ge=1)
        ] = 1,
        versao: _Versao = None,
        data: _Data = None,
        historico: Annotated[
            bool, Field(description="Linha do tempo do evento em todos os pacotes, no lugar da ficha")
        ] = False,
    ) -> str:
        """Ficha estruturada de um evento do eSocial, a partir do XSD oficial.

        Mostra a árvore de campos (ocorrência, tipo, tamanho, valores permitidos), as regras do evento,
        de quais eventos ele depende e quais o citam, as tabelas do leiaute que usa, as versões em que
        existe e o pacote programado, se houver. Com `grupo`, detalha
        descrição, condição, chave e validação de cada campo do grupo. Sem `codigo`, lista os eventos.
        Com `historico`, mostra em que pacotes o evento entrou, mudou (campos que entraram, saíram,
        mudaram de grupo ou foram alterados) e saiu.
        """
        base = get_esquemas()
        dt = _parse_data(data)
        try:
            if codigo and historico:
                return _historico_evento(await BaseLinhaDoTempo(base.pool, base).evento(codigo))
            if not codigo:
                pacote = await base.pacote(versao, dt)
                eventos = await base.eventos(pacote)
                linhas = [f"{len(eventos)} eventos · {_pacote(pacote)}", ""]
                linhas.extend(f"{c} — {d}" for c, d in eventos)
                versoes = await base.versoes()
                linhas.append("")
                linhas.append(f"Versões na base: {', '.join(versoes)} → evento(versao='...')")
                return "\n".join(linhas)
            ficha = await base.evento(codigo, versao, dt)
            ctx = None
            if get_leiaute is not None and not grupo:
                ctx = await get_leiaute().contexto(ficha, dt)
            return _ficha(ficha, grupo, parte, ctx)
        except NaoEncontrado as e:
            raise ToolError(str(e)) from e

    @server.tool(annotations={"readOnlyHint": True})
    async def campo(
        nome: Annotated[
            str, Field(description="Nome do campo no XML, ex.: 'indRetif', 'cpfTrab', 'vrRubr'")
        ],
        evento: Annotated[
            str | None, Field(description="Restringe a um evento, ex.: 'S-1200'")
        ] = None,
        versao: _Versao = None,
        data: _Data = None,
        historico: Annotated[
            bool, Field(description="Linha do tempo do campo em todos os pacotes, no lugar da definição")
        ] = False,
    ) -> str:
        """Onde um campo do XML aparece e como ele é definido no XSD.

        Para cada definição distinta: descrição, tipo, tamanho, padrão, valores permitidos, condição,
        validação e regras, com o caminho completo em cada evento. Nome parcial sugere os parecidos.
        Com `historico`, mostra em que pacote o campo entrou, mudou, mudou de grupo e saiu; um campo
        que não existe mais na vigência pedida também responde com a linha do tempo.
        """
        base = get_esquemas()
        dt = _parse_data(data)
        linha_do_tempo = BaseLinhaDoTempo(base.pool, base)
        try:
            pacote, campos = await base.campo(nome, evento, versao, dt)
        except NaoEncontrado as e:
            linhas = await linha_do_tempo.campo(nome, evento)
            if not linhas:
                raise ToolError(str(e)) from e
            onde = f" no {linhas[0].evento}" if evento else ""
            try:
                vigencia = _pacote(await base.pacote(versao, dt))
            except NaoEncontrado:
                vigencia = "na vigência pedida"
            cabecalho = f"{linhas[0].marcos[0].caminho.rsplit('/', 1)[-1]} não existe{onde} no {vigencia}."
            return "\n".join([cabecalho, "", *_historico_campo(nome, linhas)])
        linhas = await linha_do_tempo.campo(nome, evento)
        if historico:
            return "\n".join(_historico_campo(campos[0].nome, linhas))
        resumo = f"\n\n{_resumo_historico(campos[0].nome, linhas)}" if linhas else ""
        return _campos(pacote, nome, campos) + resumo

    @server.tool(annotations={"readOnlyHint": True})
    async def dominio(
        nome: Annotated[
            str,
            Field(
                description="Tipo do XSD (ex.: 'TS_indRetif'), nome do campo (ex.: 'indRetif') ou parte do nome"
            ),
        ],
        versao: _Versao = None,
        data: _Data = None,
    ) -> str:
        """Tipos e enumerações do tipos.xsd: valores permitidos com descrição, restrições e onde são usados.

        Para as tabelas de domínio do leiaute (Tabela 01 - Categorias, Tabela 03 - Naturezas de
        rubrica...), use tabela().
        """
        try:
            pacote, tipos = await get_esquemas().dominio(nome, versao, _parse_data(data))
        except NaoEncontrado as e:
            raise ToolError(str(e)) from e
        return _dominio(pacote, tipos)

    @server.tool(annotations={"readOnlyHint": True})
    async def validar_xml(
        xml: Annotated[str, Field(description="Conteúdo do XML do evento")],
        evento: Annotated[
            str | None,
            Field(
                description="Código do evento; só é preciso se o XML não declarar o namespace do evento"
            ),
        ] = None,
        versao: Annotated[
            str | None,
            Field(description="Versão do leiaute; padrão: a declarada no namespace do XML"),
        ] = None,
        data: _Data = None,
    ) -> str:
        """Valida um XML de evento contra o XSD oficial do pacote em produção (ou da data pedida).

        Evento e versão vêm do namespace do XML. Erros trazem linha, caminho do elemento e motivo.
        Um XML ainda sem assinatura digital é reportado como estruturalmente válido, com esse aviso.
        """
        try:
            v = await get_esquemas().validar(xml, evento, versao, _parse_data(data))
        except NaoEncontrado as e:
            raise ToolError(str(e)) from e
        cabecalho = f"{v.evento} · {_pacote(v.pacote)}"
        if v.valido:
            return f"✅ XML válido: {cabecalho}"
        if v.falta_assinatura:
            return (
                f"✅ Estrutura válida: {cabecalho}\n"
                "Falta apenas a assinatura digital (ds:Signature), obrigatória no envio ao eSocial."
            )
        linhas = [f"❌ XML inválido: {cabecalho}", f"{len(v.erros)} erro(s):"]
        for e in v.erros[:50]:
            onde = f" {e.caminho}:" if e.caminho else ""
            linhas.append(f"• linha {e.linha},{onde} {e.mensagem}")
        if len(v.erros) > 50:
            linhas.append(f"… e mais {len(v.erros) - 50}")
        return "\n".join(linhas)
