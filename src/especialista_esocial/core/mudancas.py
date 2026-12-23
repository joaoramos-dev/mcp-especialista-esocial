"""O que mudou (F5): no site do eSocial desde uma data, ou na norma entre dois pacotes.

Duas perguntas diferentes, que a tool `mudancas` responde com a mesma base:

- **Site:** documentos que entraram, mudaram ou saíram do gov.br desde uma data, a partir do
  histórico de versões que a varredura guarda (Q2). Itens de ZIP entram na contagem do ZIP.
- **Norma:** diferenças entre duas "fotos" (pacote XSD + anexos do leiaute da mesma versão até a
  NT do pacote): eventos novos e removidos, campos adicionados, removidos e alterados, regras
  novas, removidas e com texto alterado, e códigos novos, removidos e alterados nas tabelas.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import date, datetime

import asyncpg

from especialista_esocial.core.esquemas import (
    BaseEsquemas,
    CampoInfo,
    NaoEncontrado,
    Pacote,
    _json,
    normalizar_evento,
)
from especialista_esocial.core.leiaute import Anexo, BaseLeiaute

# --- site --------------------------------------------------------------------


@dataclass
class DocMudado:
    fonte_id: int
    titulo: str
    url: str
    tipo_doc: str
    quando: datetime
    itens: int = 0  # itens internos (ZIP) com versão nova no período


@dataclass
class MudancasSite:
    desde: date
    novos: list[DocMudado]
    alterados: list[DocMudado]
    retirados: list[DocMudado]
    varreduras: int  # varreduras concluídas no período
    primeira_varredura: datetime | None  # antes dela a base não existia: tudo é "novo"


_VERSOES_SQL = """
    SELECT DISTINCT ON (f.id)
           f.id, COALESCE(f.titulo, f.url) AS titulo, f.url, f.tipo_doc, f.origem_id,
           f.primeira_captura >= $1 AS novo, v.capturado_em,
           COALESCE(z.id, f.id) AS raiz_id
    FROM documentos_versao v
    JOIN fontes f ON f.id = v.fonte_id
    LEFT JOIN fontes z ON z.id = f.origem_id
    WHERE v.capturado_em >= $1
      AND ($2::text IS NULL OR f.tipo_doc = $2 OR z.tipo_doc = $2)
    ORDER BY f.id, v.capturado_em DESC
"""

_RETIRADOS_SQL = """
    SELECT f.id, COALESCE(f.titulo, f.url) AS titulo, f.url, f.tipo_doc, f.retirado_em
    FROM fontes f
    WHERE f.status = 'retirado' AND f.retirado_em >= $1 AND f.origem_id IS NULL
      AND ($2::text IS NULL OR f.tipo_doc = $2)
    ORDER BY f.retirado_em DESC
"""


# --- norma -------------------------------------------------------------------


@dataclass
class CampoMudado:
    caminho: str
    mudancas: list[tuple[str, str, str]]  # (o que, antes, depois)


@dataclass
class CampoMovido:
    de: str  # caminho antes
    para: str  # caminho depois
    mudancas: list[tuple[str, str, str]] = field(default_factory=list)  # além do grupo


@dataclass
class ComparacaoCampos:
    adicionados: list[CampoInfo] = field(default_factory=list)
    removidos: list[CampoInfo] = field(default_factory=list)
    movidos: list[CampoMovido] = field(default_factory=list)
    alterados: list[CampoMudado] = field(default_factory=list)

    @property
    def vazia(self) -> bool:
        return not (self.adicionados or self.removidos or self.movidos or self.alterados)


@dataclass
class EventoMudado(ComparacaoCampos):
    evento: str = ""
    descricao: str = ""


@dataclass
class TabelaMudada:
    numero: str
    nome: str
    situacao: str  # nova | removida | alterada
    novos: list[str] = field(default_factory=list)  # códigos
    removidos: list[str] = field(default_factory=list)
    alterados: list[str] = field(default_factory=list)


@dataclass
class MudancasNorma:
    de: Pacote
    para: Pacote
    eventos_novos: list[tuple[str, str]] = field(default_factory=list)
    eventos_removidos: list[tuple[str, str]] = field(default_factory=list)
    eventos_alterados: list[EventoMudado] = field(default_factory=list)
    anexos_regras: tuple[Anexo | None, Anexo | None] = (None, None)
    regras_novas: list[str] = field(default_factory=list)
    regras_removidas: list[str] = field(default_factory=list)
    regras_alteradas: list[tuple[str, str, str]] = field(default_factory=list)  # (nome, antes, depois)
    anexos_tabelas: tuple[Anexo | None, Anexo | None] = (None, None)
    tabelas: list[TabelaMudada] = field(default_factory=list)
    avisos: list[str] = field(default_factory=list)
    padrao: bool = False  # `de` escolhido automaticamente (pacote anterior com estrutura diferente)


def _texto(t: str) -> str:
    """Normaliza para comparar textos extraídos de formatos diferentes (HTML × PDF)."""
    t = re.sub(r"(\w)-\s+(\w)", r"\1-\2", t)  # "vice- versa" do PDF
    return re.sub(r"\s+", " ", t).strip()


def _ocorrencia(c: CampoInfo) -> str:
    return f"{c.min_ocorr}-{c.max_ocorr}" if str(c.min_ocorr) != c.max_ocorr else c.max_ocorr


def _tipo(c: CampoInfo) -> str:
    return c.tipo_xsd or c.base or ""


def diferencas(a: CampoInfo, b: CampoInfo) -> list[tuple[str, str, str]]:
    """O que mudou num campo entre duas versões, como (atributo, antes, depois)."""
    saida: list[tuple[str, str, str]] = []
    if a.natureza != b.natureza:
        saida.append(("natureza", a.natureza, b.natureza))
    if _ocorrencia(a) != _ocorrencia(b):
        saida.append(("ocorrência", _ocorrencia(a), _ocorrencia(b)))
    if _tipo(a) != _tipo(b):
        saida.append(("tipo", _tipo(a) or "—", _tipo(b) or "—"))
    for chave in sorted(set(a.restricoes) | set(b.restricoes)):
        va, vb = a.restricoes.get(chave), b.restricoes.get(chave)
        if va != vb:
            saida.append((chave, "—" if va is None else str(va), "—" if vb is None else str(vb)))
    va = {str(v[0]): str(v[1]) if len(v) > 1 else "" for v in a.valores}
    vb = {str(v[0]): str(v[1]) if len(v) > 1 else "" for v in b.valores}
    if novos := [k for k in vb if k not in va]:
        saida.append(("valores incluídos", "", ", ".join(novos)))
    if removidos := [k for k in va if k not in vb]:
        saida.append(("valores excluídos", ", ".join(removidos), ""))
    for k in vb:
        if k in va and _texto(va[k]) != _texto(vb[k]):
            saida.append((f"descrição do valor {k}", va[k], vb[k]))
    for nome, rotulo in (("descricao", "descrição"), ("validacao", "validação"), ("condicao", "condição"), ("chave", "chave")):
        ta, tb = getattr(a, nome), getattr(b, nome)
        if _texto(ta) != _texto(tb):
            saida.append((rotulo, ta, tb))
    if novas := [r for r in b.regras if r not in a.regras]:
        saida.append(("regras incluídas", "", ", ".join(novas)))
    if retiradas := [r for r in a.regras if r not in b.regras]:
        saida.append(("regras excluídas", ", ".join(retiradas), ""))
    if a.escolha != b.escolha:
        saida.append(("alternativa (xs:choice)", "sim" if a.escolha else "não", "sim" if b.escolha else "não"))
    return saida


def comparar_campos(antes: list[CampoInfo], depois: list[CampoInfo]) -> ComparacaoCampos:
    """Campos de um evento em dois pacotes, comparados pelo caminho.

    Um campo que some de um grupo e aparece em outro com o mesmo nome é um campo movido, não uma
    saída mais uma entrada; o par só é feito quando o nome é único entre os que saíram e entre os
    que entraram (senão não há como saber qual foi para onde).
    """
    ca = {c.caminho: c for c in antes}
    cb = {c.caminho: c for c in depois}
    r = ComparacaoCampos()
    entraram = [c for k, c in cb.items() if k not in ca]
    sairam = [c for k, c in ca.items() if k not in cb]
    por_nome_e = {}
    for c in entraram:
        por_nome_e.setdefault((c.nome, c.natureza), []).append(c)
    por_nome_s = {}
    for c in sairam:
        por_nome_s.setdefault((c.nome, c.natureza), []).append(c)
    pares = {
        chave: (s[0], por_nome_e[chave][0])
        for chave, s in por_nome_s.items()
        if len(s) == 1 and len(por_nome_e.get(chave, [])) == 1
    }
    movidos_de = {a.caminho for a, _ in pares.values()}
    movidos_para = {b.caminho for _, b in pares.values()}
    r.adicionados = [c for c in entraram if c.caminho not in movidos_para]
    r.removidos = [c for c in sairam if c.caminho not in movidos_de]
    r.movidos = [CampoMovido(a.caminho, b.caminho, diferencas(a, b)) for a, b in pares.values()]
    r.movidos.sort(key=lambda m: [c.caminho for c in depois].index(m.para))
    for k, c in cb.items():
        if k in ca and (dif := diferencas(ca[k], c)):
            r.alterados.append(CampoMudado(k, dif))
    return r


def _codigos(colunas: list[str], linhas: list[list[str]]) -> dict[str, str]:
    """Código → texto normalizado das linhas com esse código (há códigos repetidos por vigência)."""
    i = next((n for n, c in enumerate(colunas) if c.upper().startswith("CÓD")), 0)
    saida: dict[str, list[str]] = {}
    for linha in linhas:
        if len(linha) > i and str(linha[i]).strip():
            saida.setdefault(str(linha[i]).strip(), []).append(_texto(" | ".join(map(str, linha))))
    return {k: "\n".join(sorted(v)) for k, v in saida.items()}


class BaseMudancas:
    def __init__(self, pool: asyncpg.Pool, esquemas: BaseEsquemas, leiaute: BaseLeiaute) -> None:
        self.pool = pool
        self.esquemas = esquemas
        self.leiaute = leiaute

    # --- site --------------------------------------------------------------

    async def site(self, desde: date, tipo_doc: str | None = None) -> MudancasSite:
        inicio = datetime.combine(desde, datetime.min.time()).astimezone()
        rows = await self.pool.fetch(_VERSOES_SQL, inicio, tipo_doc)
        docs: dict[int, DocMudado] = {}
        novos: set[int] = set()
        itens: dict[int, int] = {}
        for r in rows:
            if r["origem_id"] is not None:
                itens[r["raiz_id"]] = itens.get(r["raiz_id"], 0) + 1
                continue
            docs[r["id"]] = DocMudado(r["id"], r["titulo"], r["url"], r["tipo_doc"], r["capturado_em"])
            if r["novo"]:
                novos.add(r["id"])
        # itens de ZIP não são listados: contam no ZIP de origem (que tem versão nova no período)
        for raiz, n in itens.items():
            if raiz in docs:
                docs[raiz].itens = n
        ordem = sorted(docs.values(), key=lambda d: d.quando, reverse=True)
        retirados = [
            DocMudado(r["id"], r["titulo"], r["url"], r["tipo_doc"], r["retirado_em"])
            for r in await self.pool.fetch(_RETIRADOS_SQL, inicio, tipo_doc)
        ]
        varreduras = await self.pool.fetchval(
            "SELECT count(*) FROM varreduras WHERE status = 'concluida' AND iniciada_em >= $1", inicio
        )
        primeira = await self.pool.fetchval("SELECT min(iniciada_em) FROM varreduras")
        return MudancasSite(
            desde=desde,
            novos=[d for d in ordem if d.fonte_id in novos],
            alterados=[d for d in ordem if d.fonte_id not in novos],
            retirados=retirados,
            varreduras=varreduras,
            primeira_varredura=primeira,
        )

    # --- norma -------------------------------------------------------------

    async def _estruturas(self, pacote_id: int) -> dict[str, tuple[int, str]]:
        rows = await self.pool.fetch(
            """SELECT pe.evento, pe.estrutura_id, e.descricao FROM pacote_eventos pe
               JOIN estruturas e ON e.id = pe.estrutura_id WHERE pe.pacote_id = $1""",
            pacote_id,
        )
        return {r["evento"]: (r["estrutura_id"], r["descricao"]) for r in rows}

    async def _anterior(self, para: Pacote, evento: str | None = None) -> Pacote:
        """Pacote anterior ao `para` cujos XSDs são diferentes (do evento, se pedido).

        Republicações idênticas são puladas; com `evento`, também os pacotes em que só outros
        eventos mudaram.
        """
        posicao = BaseEsquemas._posicao
        cadeia = await self.esquemas.cadeia()
        anteriores = [p for p in cadeia if posicao(p) < posicao(para) and p.id != para.id]
        if not anteriores:
            raise NaoEncontrado(
                f"Não há pacote anterior ao {para.versao_leiaute}"
                f"{f' NT {para.nt}' if para.nt else ''} na base para comparar."
            )
        def recorte(estruturas: dict) -> dict:
            return {k: v for k, v in estruturas.items() if k == evento} if evento else estruturas

        assinatura = recorte(await self._estruturas(para.id))
        for p in reversed(anteriores):
            if recorte(await self._estruturas(p.id)) != assinatura:
                return p
        return anteriores[-1]

    async def norma(
        self,
        versao: str | None = None,
        data: date | None = None,
        de_versao: str | None = None,
        de_data: date | None = None,
        evento: str | None = None,
    ) -> MudancasNorma:
        para = await self.esquemas.pacote(versao, data)
        padrao = de_versao is None and de_data is None
        codigo = normalizar_evento(evento) if evento else None
        de = await self._anterior(para, codigo) if padrao else await self.esquemas.pacote(de_versao, de_data)
        if de.id == para.id:
            raise NaoEncontrado("Os dois lados da comparação caem no mesmo pacote; mude a versão ou a data de um deles.")
        m = MudancasNorma(de=de, para=para, padrao=padrao)
        await self._eventos(m, codigo)
        await self._regras(m, codigo)
        if codigo is None:
            await self._tabelas(m)
        return m

    async def _eventos(self, m: MudancasNorma, codigo: str | None) -> None:
        ea, eb = await self._estruturas(m.de.id), await self._estruturas(m.para.id)
        if codigo:
            if codigo not in ea and codigo not in eb:
                raise NaoEncontrado(f"{codigo} não existe em nenhum dos dois pacotes comparados.")
            ea = {k: v for k, v in ea.items() if k == codigo}
            eb = {k: v for k, v in eb.items() if k == codigo}
        m.eventos_novos = sorted((e, d) for e, (_, d) in eb.items() if e not in ea)
        m.eventos_removidos = sorted((e, d) for e, (_, d) in ea.items() if e not in eb)
        for e in sorted(set(ea) & set(eb)):
            if ea[e][0] == eb[e][0]:
                continue  # mesma árvore (estruturas deduplicadas por hash)
            r = comparar_campos(
                await self.esquemas._campos(ea[e][0], e), await self.esquemas._campos(eb[e][0], e)
            )
            mudado = EventoMudado(r.adicionados, r.removidos, r.movidos, r.alterados, e, eb[e][1])
            if ea[e][1] != eb[e][1]:
                mudado.alterados.insert(0, CampoMudado("(evento)", [("descrição", ea[e][1], eb[e][1])]))
            m.eventos_alterados.append(mudado)

    async def _anexos(self, tipo: str, m: MudancasNorma) -> tuple[Anexo | None, Anexo | None]:
        lados = []
        for pacote in (m.de, m.para):
            try:
                lados.append(await self.leiaute.anexo_do_pacote(tipo, pacote))
            except NaoEncontrado:
                lados.append(None)
        a, b = lados
        if a is not None and b is not None and a.formato != b.formato:
            # HTML × PDF não se comparam bem: tenta os dois lados no mesmo formato
            for formato in (b.formato, a.formato):
                a2 = await self.leiaute.anexo_do_pacote(tipo, m.de, formato=formato)
                b2 = await self.leiaute.anexo_do_pacote(tipo, m.para, formato=formato)
                if a2.formato == b2.formato:
                    a, b = a2, b2
                    break
        if a is None or b is None:
            m.avisos.append(f"Sem anexo de {tipo} de um dos lados: {tipo} não comparadas.")
        elif a.id == b.id:
            pass  # mesmo anexo dos dois lados: nada mudou nele
        elif a.formato != b.formato:
            m.avisos.append(
                f"Anexos de {tipo} em formatos diferentes ({a.formato.upper()} × {b.formato.upper()}): "
                "parte das diferenças de texto pode ser só de extração."
            )
        return a, b

    async def _regras(self, m: MudancasNorma, codigo: str | None) -> None:
        a, b = m.anexos_regras = await self._anexos("regras", m)
        if a is None or b is None or a.id == b.id:
            return
        ra = {r["nome"]: r["descricao"] for r in await self.pool.fetch("SELECT nome, descricao FROM regras WHERE leiaute_id = $1", a.id)}
        rb = {r["nome"]: r["descricao"] for r in await self.pool.fetch("SELECT nome, descricao FROM regras WHERE leiaute_id = $1", b.id)}
        if codigo:
            citadas = {
                r["nome"]
                for r in await self.pool.fetch(
                    """SELECT DISTINCT unnest(c.regras) AS nome FROM pacote_eventos pe
                       JOIN campos c ON c.estrutura_id = pe.estrutura_id
                       WHERE pe.pacote_id = ANY($1) AND pe.evento = $2""",
                    [m.de.id, m.para.id],
                    codigo,
                )
            }
            ra = {k: v for k, v in ra.items() if k in citadas}
            rb = {k: v for k, v in rb.items() if k in citadas}
        m.regras_novas = sorted(k for k in rb if k not in ra)
        m.regras_removidas = sorted(k for k in ra if k not in rb)
        m.regras_alteradas = [(k, ra[k], rb[k]) for k in sorted(rb) if k in ra and _texto(ra[k]) != _texto(rb[k])]

    async def _tabelas(self, m: MudancasNorma) -> None:
        a, b = m.anexos_tabelas = await self._anexos("tabelas", m)
        if a is None or b is None or a.id == b.id:
            return
        sql = "SELECT numero, nome, colunas, linhas FROM tabelas WHERE leiaute_id = $1"
        ta = {r["numero"]: r for r in await self.pool.fetch(sql, a.id)}
        tb = {r["numero"]: r for r in await self.pool.fetch(sql, b.id)}
        mesmo_formato = a.formato == b.formato
        for n in sorted(set(ta) | set(tb)):
            if n not in ta:
                m.tabelas.append(TabelaMudada(n, tb[n]["nome"], "nova"))
                continue
            if n not in tb:
                m.tabelas.append(TabelaMudada(n, ta[n]["nome"], "removida"))
                continue
            ca = _codigos(list(ta[n]["colunas"]), _json(ta[n]["linhas"]))
            cb = _codigos(list(tb[n]["colunas"]), _json(tb[n]["linhas"]))
            mudada = TabelaMudada(n, tb[n]["nome"], "alterada")
            mudada.novos = [k for k in cb if k not in ca]
            mudada.removidos = [k for k in ca if k not in cb]
            if mesmo_formato:  # entre HTML e PDF as linhas não são comparáveis, só os códigos
                mudada.alterados = [k for k in cb if k in ca and ca[k] != cb[k]]
            if mudada.novos or mudada.removidos or mudada.alterados:
                m.tabelas.append(mudada)
