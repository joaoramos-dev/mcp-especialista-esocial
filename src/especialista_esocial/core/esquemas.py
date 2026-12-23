"""Leitura da camada estruturada dos XSDs: pacote vigente, ficha do evento, campos, domínios e validação.

Só lê. Quem escreve é `especialista_esocial.ingestao.esquemas`.

Escolha do pacote (`pacote()`): entre os pacotes em produção na data pedida (hoje, por padrão),
o da maior versão do leiaute (ou a pedida); dentro dela, o que incorpora a nota técnica mais
recente; empate, o de entrada em produção mais recente.
"""

from __future__ import annotations

import json
import posixpath
import re
from collections import OrderedDict
from dataclasses import dataclass, field
from datetime import date

import asyncpg
from lxml import etree

from especialista_esocial.ingestao.xsd import ordem_versao, versao_do_namespace

MAX_ESQUEMAS_EM_CACHE = 64
_NS_EVENTO = re.compile(r"/schema/evt/(\w+)/(v[\w]+)$")
_NS_ASSINATURA = "{http://www.w3.org/2000/09/xmldsig#}Signature"
# o gov.br republica um pacote com o mesmo nome de arquivo e sufixo novo: x.zip, x-1.zip, x-1-1.zip, x-2.zip
_SUFIXO_PUBLICACAO = re.compile(r"((?:-\d)+)\.zip$", re.IGNORECASE)


def sufixo_publicacao(url: str) -> tuple[int, ...]:
    """Ordem da publicação de um mesmo arquivo de pacote: () < (1,) < (1, 1) < (2,)."""
    m = _SUFIXO_PUBLICACAO.search(url)
    return tuple(int(x) for x in m.group(1).strip("-").split("-")) if m else ()


class NaoEncontrado(Exception):
    """O que foi pedido não existe na base; a mensagem diz o que existe."""


@dataclass(frozen=True)
class Pacote:
    id: int
    versao_leiaute: str
    producao_em: date | None
    nt: str | None  # "08/2026"
    titulo: str
    url: str


@dataclass
class CampoInfo:
    caminho: str
    nome: str
    nivel: int
    natureza: str
    min_ocorr: int
    max_ocorr: str
    descricao: str
    validacao: str
    condicao: str
    chave: str
    regras: list[str]
    tipo_xsd: str | None
    base: str | None
    restricoes: dict
    valores: list
    escolha: bool
    evento: str = ""


@dataclass
class FichaEvento:
    evento: str
    descricao: str
    arquivo: str
    namespace: str
    pacote: Pacote
    campos: list[CampoInfo]
    versoes: list[str]  # versões do leiaute em que o evento existe
    proximo: Pacote | None  # pacote programado (produção futura) da mesma versão


@dataclass
class TipoInfo:
    nome: str
    descricao: str
    validacao: str
    base: str | None
    restricoes: dict
    valores: list
    usado_em: list[str] = field(default_factory=list)  # "S-1200 evtRemun/ideEvento/indRetif"


@dataclass
class ErroValidacao:
    linha: int
    mensagem: str
    caminho: str = ""


@dataclass
class Validacao:
    evento: str
    pacote: Pacote
    valido: bool
    erros: list[ErroValidacao]
    falta_assinatura: bool = False  # único problema: ds:Signature ausente (XML ainda não assinado)


def _json(valor):
    return json.loads(valor) if isinstance(valor, str) else valor


def normalizar_evento(codigo: str) -> str:
    c = codigo.strip().upper().replace(" ", "")
    if re.fullmatch(r"S?\d{4}", c):
        c = "S-" + c.lstrip("S")
    return c


def _xml_seguro() -> etree.XMLParser:
    return etree.XMLParser(resolve_entities=False, no_network=True, load_dtd=False, huge_tree=False)


class _ResolverPacote(etree.Resolver):
    """Resolve xs:include/xs:import pelo nome do arquivo, só dentro do pacote (sem rede, sem disco)."""

    def __init__(self, arquivos: dict[str, bytes]) -> None:
        super().__init__()
        self.arquivos = {k.lower(): v for k, v in arquivos.items()}

    def resolve(self, url, pubid, context):
        nome = posixpath.basename(url or "").lower()
        if nome in self.arquivos:
            return self.resolve_string(self.arquivos[nome], context, base_url=nome)
        return None


def _caminho(doc: etree._Element, xpath: str | None) -> str:
    """'/*/*/*[2]/*[2]' do libxml2 → 'eSocial/evtInfoEmpregador/ideEmpregador/nrInsc'."""
    try:
        alvo = doc.xpath(xpath) if xpath else []
    except etree.XPathError:
        return xpath or ""
    if not alvo or not isinstance(alvo[0], etree._Element):
        return xpath or ""
    nomes = [etree.QName(alvo[0]).localname]
    nomes += [etree.QName(a).localname for a in alvo[0].iterancestors()]
    return "/".join(reversed(nomes))


class BaseEsquemas:
    def __init__(self, pool: asyncpg.Pool) -> None:
        self.pool = pool
        self._esquemas: OrderedDict[tuple[int, str], etree.XMLSchema] = OrderedDict()

    # --- pacotes -----------------------------------------------------------

    async def _pacotes(self, versao: str | None) -> list[Pacote]:
        rows = await self.pool.fetch(
            """SELECT p.id, p.versao_leiaute, p.producao_em, p.nt_ano, p.nt_numero, f.url,
                      COALESCE(f.titulo, f.url) AS titulo
               FROM pacotes_xsd p JOIN fontes f ON f.id = p.fonte_id
               WHERE $1::text IS NULL OR upper(p.versao_leiaute) = upper($1)""",
            versao,
        )
        pacotes = []
        for r in rows:
            nt = f"{r['nt_numero']:02d}/{r['nt_ano']}" if r["nt_ano"] else None
            pacotes.append(
                Pacote(r["id"], r["versao_leiaute"], r["producao_em"], nt, r["titulo"], r["url"])
            )
        return pacotes

    @staticmethod
    def _chave(p: Pacote) -> tuple:
        nt = tuple(int(x) for x in reversed(p.nt.split("/"))) if p.nt else (0, 0)
        return (ordem_versao(p.versao_leiaute), nt, p.producao_em or date.min, sufixo_publicacao(p.url), p.url)

    @staticmethod
    def _posicao(p: Pacote) -> tuple:
        """Posição na cadeia: leiaute, depois data de produção (a NT só desempata)."""
        chave = BaseEsquemas._chave(p)
        return (chave[0], p.producao_em or date.min, chave[1])

    async def cadeia(self) -> list[Pacote]:
        """Um pacote por leiaute e data de produção, na ordem da norma.

        Um pacote republicado (outra NT ou só correção) fica com a publicação mais recente; as
        anteriores continuam na base e no site, mas não fazem parte da cadeia.
        """
        efetivos: dict[tuple, Pacote] = {}
        for p in await self._pacotes(None):
            grupo = (p.versao_leiaute, p.producao_em)
            if grupo not in efetivos or self._chave(p) > self._chave(efetivos[grupo]):
                efetivos[grupo] = p
        return sorted(efetivos.values(), key=self._posicao)

    async def versoes(self) -> list[str]:
        rows = await self.pool.fetch("SELECT DISTINCT versao_leiaute FROM pacotes_xsd")
        return sorted((r["versao_leiaute"] for r in rows), key=ordem_versao)

    async def pacote(self, versao: str | None = None, data: date | None = None) -> Pacote:
        """Pacote em produção na data (padrão: hoje), da versão pedida ou da mais recente."""
        data = data or date.today()
        todos = await self._pacotes(versao)
        if not todos:
            existentes = ", ".join(await self.versoes()) or "nenhuma (rode a ingestão)"
            pedida = f"da versão '{versao}'" if versao else "na base"
            raise NaoEncontrado(f"Não há esquemas XSD {pedida}. Versões na base: {existentes}.")
        vigentes = [p for p in todos if p.producao_em is None or p.producao_em <= data]
        if not vigentes:
            primeiro = min(todos, key=lambda p: p.producao_em or date.max)
            raise NaoEncontrado(
                f"Nenhum pacote{f' da versão {versao}' if versao else ''} estava em produção em {data:%d/%m/%Y}; "
                f"o primeiro entra em {primeiro.producao_em:%d/%m/%Y}."
            )
        return max(vigentes, key=self._chave)

    async def proximo(self, atual: Pacote, data: date | None = None) -> Pacote | None:
        """O próximo pacote da mesma versão programado para depois da data e do pacote atual."""
        limite = max(data or date.today(), atual.producao_em or date.min)
        futuros = [
            p
            for p in await self._pacotes(atual.versao_leiaute)
            if p.producao_em and p.producao_em > limite
        ]
        if not futuros:
            return None
        primeiro = min(p.producao_em for p in futuros)
        return max((p for p in futuros if p.producao_em == primeiro), key=self._chave)

    # --- eventos -----------------------------------------------------------

    async def eventos(self, pacote: Pacote) -> list[tuple[str, str]]:
        rows = await self.pool.fetch(
            """SELECT pe.evento, e.descricao FROM pacote_eventos pe JOIN estruturas e ON e.id = pe.estrutura_id
               WHERE pe.pacote_id = $1 ORDER BY pe.evento""",
            pacote.id,
        )
        return [(r["evento"], r["descricao"]) for r in rows]

    async def _versoes_do_evento(self, evento: str) -> list[str]:
        rows = await self.pool.fetch(
            """SELECT DISTINCT p.versao_leiaute FROM pacote_eventos pe JOIN pacotes_xsd p ON p.id = pe.pacote_id
               WHERE pe.evento = $1""",
            evento,
        )
        return sorted((r["versao_leiaute"] for r in rows), key=ordem_versao)

    async def _campos(self, estrutura_id: int, evento: str = "") -> list[CampoInfo]:
        rows = await self.pool.fetch(
            """SELECT caminho, nome, nivel, natureza, min_ocorr, max_ocorr, descricao, validacao, condicao,
                      chave, regras, tipo_xsd, base, restricoes, valores, escolha
               FROM campos WHERE estrutura_id = $1 ORDER BY ordem""",
            estrutura_id,
        )
        return [
            CampoInfo(
                **{
                    **dict(r),
                    "regras": list(r["regras"]),
                    "restricoes": _json(r["restricoes"]),
                    "valores": _json(r["valores"]),
                },
                evento=evento,
            )
            for r in rows
        ]

    async def evento(
        self, codigo: str, versao: str | None = None, data: date | None = None
    ) -> FichaEvento:
        evento = normalizar_evento(codigo)
        pacote = await self.pacote(versao, data)
        row = await self.pool.fetchrow(
            """SELECT pe.arquivo, pe.estrutura_id, e.descricao, e.namespace
               FROM pacote_eventos pe JOIN estruturas e ON e.id = pe.estrutura_id
               WHERE pe.pacote_id = $1 AND pe.evento = $2""",
            pacote.id,
            evento,
        )
        versoes = await self._versoes_do_evento(evento)
        if row is None:
            if versoes:
                raise NaoEncontrado(
                    f"{evento} não existe na versão {pacote.versao_leiaute}. Existe em: {', '.join(versoes)}."
                )
            raise NaoEncontrado(
                f"Evento '{codigo}' não encontrado. Use evento() sem código para listar os eventos."
            )
        return FichaEvento(
            evento=evento,
            descricao=row["descricao"],
            arquivo=row["arquivo"],
            namespace=row["namespace"],
            pacote=pacote,
            campos=await self._campos(row["estrutura_id"], evento),
            versoes=versoes,
            proximo=await self.proximo(pacote, data),
        )

    # --- campos e domínios -------------------------------------------------

    async def campo(
        self,
        nome: str,
        evento: str | None = None,
        versao: str | None = None,
        data: date | None = None,
    ) -> tuple[Pacote, list[CampoInfo]]:
        pacote = await self.pacote(versao, data)
        evento_norm = normalizar_evento(evento) if evento else None
        nome = nome.strip().lstrip("@").split("/")[-1]
        rows = await self.pool.fetch(
            """SELECT pe.evento, c.estrutura_id, c.ordem FROM pacote_eventos pe
               JOIN campos c ON c.estrutura_id = pe.estrutura_id
               WHERE pe.pacote_id = $1 AND lower(c.nome) = lower($2) AND ($3::text IS NULL OR pe.evento = $3)
               ORDER BY pe.evento, c.ordem""",
            pacote.id,
            nome,
            evento_norm,
        )
        if not rows:
            parecidos = await self.pool.fetch(
                """SELECT DISTINCT c.nome FROM pacote_eventos pe JOIN campos c ON c.estrutura_id = pe.estrutura_id
                   WHERE pe.pacote_id = $1 AND c.nome ILIKE '%' || $2 || '%'
                     AND ($3::text IS NULL OR pe.evento = $3)
                   ORDER BY c.nome LIMIT 15""",
                pacote.id,
                nome,
                evento_norm,
            )
            onde = f" no {evento_norm}" if evento_norm else ""
            dica = f" Parecidos: {', '.join(r['nome'] for r in parecidos)}." if parecidos else ""
            raise NaoEncontrado(
                f"Campo '{nome}' não encontrado{onde} na versão {pacote.versao_leiaute}.{dica}"
            )
        campos = []
        for r in rows:
            c = await self.pool.fetchrow(
                """SELECT caminho, nome, nivel, natureza, min_ocorr, max_ocorr, descricao, validacao, condicao,
                          chave, regras, tipo_xsd, base, restricoes, valores, escolha
                   FROM campos WHERE estrutura_id = $1 AND ordem = $2""",
                r["estrutura_id"],
                r["ordem"],
            )
            campos.append(
                CampoInfo(
                    **{
                        **dict(c),
                        "regras": list(c["regras"]),
                        "restricoes": _json(c["restricoes"]),
                        "valores": _json(c["valores"]),
                    },
                    evento=r["evento"],
                )
            )
        return pacote, campos

    async def dominio(
        self, nome: str, versao: str | None = None, data: date | None = None
    ) -> tuple[Pacote, list[TipoInfo]]:
        """Tipo simples do tipos.xsd do pacote: pelo nome (TS_indRetif ou indRetif) ou por parte dele."""
        pacote = await self.pacote(versao, data)
        nome = nome.strip()
        base_sql = """SELECT t.nome, t.descricao, t.validacao, t.base, t.restricoes, t.valores
                      FROM pacote_arquivos a JOIN tipos_simples t ON t.tipos_sha = a.sha256
                      WHERE a.pacote_id = $1 AND lower(a.nome) = 'tipos.xsd' AND {filtro}
                      ORDER BY t.nome LIMIT 20"""
        rows = await self.pool.fetch(
            base_sql.format(filtro="lower(t.nome) IN (lower($2), lower('TS_' || $2))"),
            pacote.id,
            nome,
        )
        if not rows:
            rows = await self.pool.fetch(
                base_sql.format(filtro="t.nome ILIKE '%' || $2 || '%'"), pacote.id, nome
            )
        if not rows:
            raise NaoEncontrado(
                f"Nenhum tipo do tipos.xsd (versão {pacote.versao_leiaute}) corresponde a '{nome}'. "
                "Tabelas de domínio do leiaute (Tabela 01, 02...) entram na fase F4; por enquanto use buscar()."
            )
        tipos = []
        for r in rows:
            usos = await self.pool.fetch(
                """SELECT pe.evento || ' ' || c.caminho AS uso FROM pacote_eventos pe
                   JOIN campos c ON c.estrutura_id = pe.estrutura_id
                   WHERE pe.pacote_id = $1 AND c.tipo_xsd = $2 ORDER BY 1 LIMIT 30""",
                pacote.id,
                r["nome"],
            )
            tipos.append(
                TipoInfo(
                    nome=r["nome"],
                    descricao=r["descricao"],
                    validacao=r["validacao"],
                    base=r["base"],
                    restricoes=_json(r["restricoes"]),
                    valores=_json(r["valores"]),
                    usado_em=[u["uso"] for u in usos],
                )
            )
        return pacote, tipos

    # --- validação ---------------------------------------------------------

    async def _esquema(self, pacote: Pacote, arquivo: str) -> etree.XMLSchema:
        chave = (pacote.id, arquivo)
        if chave in self._esquemas:
            self._esquemas.move_to_end(chave)
            return self._esquemas[chave]
        rows = await self.pool.fetch(
            """SELECT a.nome, x.conteudo FROM pacote_arquivos a JOIN xsd_arquivos x ON x.sha256 = a.sha256
               WHERE a.pacote_id = $1""",
            pacote.id,
        )
        arquivos = {r["nome"]: bytes(r["conteudo"]) for r in rows}
        parser = _xml_seguro()
        parser.resolvers.add(_ResolverPacote(arquivos))
        doc = etree.fromstring(arquivos[arquivo], parser, base_url=arquivo)
        esquema = etree.XMLSchema(doc)
        self._esquemas[chave] = esquema
        if len(self._esquemas) > MAX_ESQUEMAS_EM_CACHE:
            self._esquemas.popitem(last=False)
        return esquema

    async def validar(
        self,
        xml: str,
        evento: str | None = None,
        versao: str | None = None,
        data: date | None = None,
    ) -> Validacao:
        """Valida contra o XSD do pacote. Evento e versão saem do namespace do XML quando não informados."""
        try:
            doc = etree.fromstring(xml.encode("utf-8"), _xml_seguro())
        except etree.XMLSyntaxError as e:
            raise NaoEncontrado(f"XML malformado (linha {e.lineno}): {e.msg}") from e
        if doc.getroottree().docinfo.internalDTD is not None or doc.getroottree().docinfo.doctype:
            # eventos do eSocial não têm DOCTYPE; recusar fecha a porta para entidades externas (XXE)
            raise NaoEncontrado(
                "XML com DOCTYPE não é aceito: eventos do eSocial não declaram DTD nem entidades."
            )

        namespace = etree.QName(doc).namespace or ""
        m = _NS_EVENTO.search(namespace)
        versao_xml = versao_do_namespace(namespace)
        pacote = await self.pacote(versao or versao_xml, data)
        if m:
            arquivo = f"{m.group(1)}.xsd"
            row = await self.pool.fetchrow(
                "SELECT evento FROM pacote_eventos WHERE pacote_id = $1 AND arquivo = $2",
                pacote.id,
                arquivo,
            )
            if row is None:
                raise NaoEncontrado(
                    f"O pacote da versão {pacote.versao_leiaute} não tem {arquivo} (namespace {namespace})."
                )
            codigo = row["evento"]
            if evento and normalizar_evento(evento) != codigo:
                raise NaoEncontrado(
                    f"O XML é de um {codigo} ({arquivo}), não de um {normalizar_evento(evento)}."
                )
        elif evento:
            codigo = normalizar_evento(evento)
            row = await self.pool.fetchrow(
                "SELECT arquivo FROM pacote_eventos WHERE pacote_id = $1 AND evento = $2",
                pacote.id,
                codigo,
            )
            if row is None:
                raise NaoEncontrado(f"{codigo} não existe na versão {pacote.versao_leiaute}.")
            arquivo = row["arquivo"]
        else:
            raise NaoEncontrado(
                'O XML não declara o namespace do evento (xmlns="http://www.esocial.gov.br/schema/evt/..."); '
                "informe o evento."
            )

        esquema = await self._esquema(pacote, arquivo)
        valido = esquema.validate(doc)
        log = list(esquema.error_log)
        so_assinatura = (
            not valido
            and len(log) == 1
            and _NS_ASSINATURA in log[0].message
            and "Missing child" in log[0].message
        )
        erros = [
            ErroValidacao(
                e.line, re.sub(r"\{https?://[^}]*\}", "", e.message), _caminho(doc, e.path)
            )
            for e in log
        ]
        return Validacao(codigo, pacote, valido, erros, falta_assinatura=so_assinatura)
