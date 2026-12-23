"""Extrator estruturado dos XSDs do eSocial (docs/arquitetura.md, F3). Funções puras, sem banco.

Um XSD de evento (`evtRemun.xsd`) inclui o `tipos.xsd` do mesmo pacote: a árvore de campos
só fica completa resolvendo os tipos nomeados (`T_ideEvento_folha`, `TS_indRetif`), as
extensões (`xs:extension`) e as cadeias de restrição dos tipos simples.

A documentação dos XSDs segue convenções que viram campos próprios:
`Validação: ...`, `REGRA:<nome>`, `CONDICAO_GRUPO: ...`, `CHAVE_GRUPO: ...`, `DESCRICAO_COMPLETA:...`.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import date

from lxml import etree

XS = "{http://www.w3.org/2001/XMLSchema}"
MAX_NIVEL = 40

_PARSER = etree.XMLParser(
    resolve_entities=False, no_network=True, remove_comments=True, huge_tree=True
)

# Faceta do XSD → chave em `restricoes`
_FACETAS = {
    "length": "tamanho",
    "minLength": "tamanho_min",
    "maxLength": "tamanho_max",
    "pattern": "padrao",
    "totalDigits": "digitos",
    "fractionDigits": "decimais",
    "minInclusive": "minimo",
    "maxInclusive": "maximo",
    "minExclusive": "maior_que",
    "maxExclusive": "menor_que",
}

_CODIGO_EVENTO = re.compile(r"^\s*(S-\d{4})\s*[-–]\s*(.+)$", re.S)
_VERSAO_NS = re.compile(r"/v_?(S_)?(\d+)_(\d+)_(\d+)$")


# Os XSDs dos leiautes 2.x não trazem o código do evento. Tabela montada a partir dos XSDs S-1.x
# (que trazem) e, para eventos que só existiram na 2.x, conferida nos leiautes 2.x capturados.
_EVENTO_POR_ARQUIVO = {
    "evtAdmPrelim": "S-2190",
    "evtAdmissao": "S-2200",
    "evtAdmissaoPreliminar": "S-2190",
    "evtAfastTemp": "S-2230",
    "evtAltCadastral": "S-2205",
    "evtAltContratual": "S-2206",
    "evtAnotJud": "S-8200",
    "evtAqProd": "S-1250",
    "evtAquisProd": "S-1250",
    "evtAvPrevio": "S-2250",
    "evtBaixa": "S-8299",
    "evtBasesFGTS": "S-5003",
    "evtBasesTrab": "S-5001",
    "evtBenPrRP": "S-1207",
    "evtCAT": "S-2210",
    "evtCS": "S-5011",
    "evtCadInicial": "S-2100",
    "evtCdBenAlt": "S-2416",
    "evtCdBenIn": "S-2410",
    "evtCdBenPrRP": "S-2400",
    "evtCdBenTerm": "S-2420",
    "evtCdBenefAlt": "S-2405",
    "evtCdBenefIn": "S-2400",
    "evtCessao": "S-2231",
    "evtComProd": "S-1260",
    "evtConsolidContProc": "S-2555",
    "evtContProc": "S-2501",
    "evtContrSindPatr": "S-1300",
    "evtContratAvNP": "S-1270",
    "evtConvInterm": "S-2260",
    "evtDeslig": "S-2299",
    "evtExcProcTrab": "S-3500",
    "evtExclusao": "S-3000",
    "evtExpRisco": "S-2240",
    "evtFGTS": "S-5013",
    "evtFGTSProcTrab": "S-5503",
    "evtFechaEvPer": "S-1299",
    "evtInfoComplPer": "S-1280",
    "evtInfoEmpregador": "S-1000",
    "evtInsApo": "S-2241",
    "evtInsPerApo": "S-2241",
    "evtIrrf": "S-5012",
    "evtIrrfBenef": "S-5002",
    "evtMonit": "S-2220",
    "evtPgtos": "S-1210",
    "evtProcTrab": "S-2500",
    "evtReabreEvPer": "S-1298",
    "evtReativBen": "S-2418",
    "evtReintegr": "S-2298",
    "evtRemun": "S-1200",
    "evtRemunRPPS": "S-1202",
    "evtRmnRPPS": "S-1202",
    "evtSolicTotal": "S-4000",
    "evtTSVAltContr": "S-2306",
    "evtTSVAltContratual": "S-2306",
    "evtTSVInicio": "S-2300",
    "evtTSVTermino": "S-2399",
    "evtTabAmbTrabalho": "S-1060",
    "evtTabAmbiente": "S-1060",
    "evtTabCargo": "S-1030",
    "evtTabCarreira": "S-1035",
    "evtTabEstab": "S-1005",
    "evtTabFuncao": "S-1040",
    "evtTabHorTur": "S-1050",
    "evtTabLotacao": "S-1020",
    "evtTabOperPort": "S-1080",
    "evtTabProcesso": "S-1070",
    "evtTabRubrica": "S-1010",
    "evtTotConting": "S-1295",
    "evtToxic": "S-2221",
    "evtTreiCap": "S-2245",
    "evtTribProcTrab": "S-5501",
}


class ErroXsd(Exception):
    """XSD que não segue a estrutura de evento do eSocial."""


@dataclass
class Documentacao:
    descricao: str = ""
    validacao: str = ""
    condicao: str = ""
    chave: str = ""
    regras: list[str] = field(default_factory=list)


@dataclass
class Campo:
    caminho: str  # evtRemun/ideEvento/indRetif
    nome: str
    nivel: int  # 0 = elemento do evento (evtRemun)
    natureza: str  # grupo | campo | atributo
    min_ocorr: int
    max_ocorr: str  # "1", "99" ou "N" (sem limite)
    descricao: str = ""
    validacao: str = ""
    condicao: str = ""
    chave: str = ""
    regras: list[str] = field(default_factory=list)
    tipo_xsd: str | None = None  # tipo nomeado (TS_indRetif, T_ideEvento_folha)
    base: str | None = None  # tipo primitivo (string, byte, decimal, date...)
    restricoes: dict[str, str] = field(default_factory=dict)
    valores: list[tuple[str, str]] = field(default_factory=list)  # enumeração: (valor, descrição)
    escolha: bool = False  # dentro de xs:choice: um dos irmãos, não todos


@dataclass
class EsquemaEvento:
    evento: str  # S-1200
    descricao: str
    namespace: str
    versao: str  # S-1.3, 2.5, 2.4.2
    campos: list[Campo]


@dataclass
class TipoSimples:
    nome: str
    descricao: str
    validacao: str
    base: str | None
    restricoes: dict[str, str]
    valores: list[tuple[str, str]]


# --- versão e pacote -----------------------------------------------------


def versao_do_namespace(namespace: str) -> str | None:
    """`.../evtRemun/v_S_01_03_00` → `S-1.3`; `.../v02_04_02` → `2.4.2`."""
    m = _VERSAO_NS.search(namespace or "")
    if not m:
        return None
    s, maior, menor, rev = m.groups()
    numero = f"{int(maior)}.{int(menor)}" + (f".{int(rev)}" if int(rev) else "")
    return f"S-{numero}" if s else numero


def ordem_versao(versao: str) -> tuple[int, ...]:
    """Chave de ordenação: as versões S-x (eSocial simplificado) vêm depois das 2.x."""
    simplificado = versao.startswith("S-")
    numeros = tuple(int(n) for n in re.findall(r"\d+", versao))
    return (1 if simplificado else 0, *numeros, *([0] * (3 - len(numeros))))


@dataclass
class MetaPacote:
    producao_em: date | None  # data em que entra (ou entrou) em produção
    nt: tuple[int, int] | None  # (ano, número) da nota técnica mais recente incorporada
    versao: str | None = None  # versão do leiaute citada no título (S-1.3, 2.4.2)


def _data_br(texto: str) -> date | None:
    try:
        d, m, a = (int(x) for x in texto.split("/"))
        return date(a, m, d)
    except ValueError:
        return None


def meta_pacote(titulo: str, url: str) -> MetaPacote:
    """Data de produção e NT a partir do texto do link e do nome do arquivo.

    Prioridade da data: "produção em/desde DD/MM/AAAA" no título; outra data no título;
    data no nome do arquivo (AAAA-MM-DD, AAAAMMDD ou DD-MM-AAAA).
    """
    titulo = titulo or ""
    producao = None
    m = re.search(r"produ[cç][aã]o\s+(?:em|desde)\s+(\d{2}/\d{2}/\d{4})", titulo, re.I)
    if m:
        producao = _data_br(m.group(1))
    if producao is None:
        datas = re.findall(r"\d{2}/\d{2}/\d{4}", re.sub(r"rev\.?\s*\d{2}/\d{2}/\d{4}", "", titulo))
        if datas:
            producao = _data_br(datas[-1])
    nome = url.rsplit("/", 1)[-1]
    if producao is None:
        if m := re.match(r"(\d{4})-?(\d{2})-?(\d{2})", nome):
            a, mes, d = (int(x) for x in m.groups())
        elif m := re.search(r"(\d{2})-(\d{2})-(\d{4})", nome):
            d, mes, a = (int(x) for x in m.groups())
        else:
            a = 0
        if a:
            try:
                producao = date(a, mes, d)
            except ValueError:
                producao = None

    nts = re.findall(r"(?:NT|Nota T[eé]cnica)\s*(\d{1,2})/(\d{4})", titulo, re.I)
    if not nts and (m := re.search(r"_nt(\d{1,2})", nome, re.I)):
        nts = [(m.group(1), "0")]
    nt = max(((int(a), int(n)) for n, a in nts), default=None)
    versao = None
    if m := re.search(r"\bv(?:ers[aã]o|\.)?\s*(S-)?(\d+)\.(\d+)(?:\.(\d+))?", titulo, re.I):
        s_, maior, menor, rev = m.groups()
        versao = f"{'S-' if s_ else ''}{int(maior)}.{int(menor)}" + (
            f".{int(rev)}" if rev and int(rev) else ""
        )
    return MetaPacote(producao_em=producao, nt=nt, versao=versao)


# --- documentação --------------------------------------------------------


def _documentacao(no: etree._Element | None) -> Documentacao:
    doc = Documentacao()
    if no is None:
        return doc
    textos = [
        " ".join((d.text or "").split()) for d in no.findall(f"{XS}annotation/{XS}documentation")
    ]
    completa = ""
    validacoes = []
    for t in textos:
        if not t:
            continue
        marcador, _, resto = t.partition(":")
        chave = marcador.strip().upper()
        if chave == "REGRA":
            doc.regras.append(resto.strip())
        elif chave == "CONDICAO_GRUPO":
            doc.condicao = resto.strip()
        elif chave == "CHAVE_GRUPO":
            doc.chave = resto.strip()
        elif chave == "DESCRICAO_COMPLETA":
            completa = resto.strip()
        elif chave in ("VALIDAÇÃO", "VALIDACAO"):
            validacoes.append(resto.strip())
        elif re.fullmatch(r"[A-Z_]+", marcador.strip()) and resto:
            continue  # outros marcadores internos (FAPI etc.)
        elif not doc.descricao:
            doc.descricao = t
    if completa:
        doc.descricao = completa
    doc.validacao = " ".join(validacoes)
    return doc


# --- resolução de tipos --------------------------------------------------


def _local(nome: str | None) -> str | None:
    return nome.split(":", 1)[-1] if nome else None


def _eh_primitivo(nome: str | None) -> bool:
    return bool(nome) and nome.split(":", 1)[0] in ("xs", "xsd")


class _Tipos:
    """Índice de tipos nomeados do XSD do evento e do tipos.xsd incluído."""

    def __init__(self, *raizes: etree._Element) -> None:
        self.complexos: dict[str, etree._Element] = {}
        self.simples: dict[str, etree._Element] = {}
        for raiz in reversed(raizes):  # o primeiro (evento) tem precedência
            for ct in raiz.findall(f"{XS}complexType"):
                self.complexos[ct.get("name")] = ct
            for st in raiz.findall(f"{XS}simpleType"):
                self.simples[st.get("name")] = st

    def simples_resolvido(self, st: etree._Element | None, nome: str | None) -> TipoSimples:
        """Segue a cadeia de restrições: facetas do tipo derivado prevalecem sobre as da base."""
        cadeia: list[etree._Element] = []
        base = None
        atual, vistos = st, set()
        if atual is None and nome and not _eh_primitivo(nome):
            atual = self.simples.get(_local(nome))
        elif atual is None and _eh_primitivo(nome):
            base = _local(nome)
        while atual is not None and id(atual) not in vistos:
            vistos.add(id(atual))
            cadeia.append(atual)
            rest = atual.find(f"{XS}restriction")
            if rest is None:
                break
            b = rest.get("base")
            if _eh_primitivo(b):
                base = _local(b)
                break
            atual = self.simples.get(_local(b))

        descricao = validacao = ""
        restricoes: dict[str, str] = {}
        valores: list[tuple[str, str]] = []
        for tipo in cadeia:  # do mais derivado para a base
            doc = _documentacao(tipo)
            descricao = descricao or doc.descricao
            validacao = validacao or doc.validacao
            rest = tipo.find(f"{XS}restriction")
            if rest is None:
                continue
            for faceta in rest:
                if not isinstance(faceta.tag, str):
                    continue
                tag = faceta.tag.replace(XS, "")
                if tag in _FACETAS and _FACETAS[tag] not in restricoes:
                    restricoes[_FACETAS[tag]] = faceta.get("value", "")
            if not valores:
                valores = [
                    (e.get("value", ""), _documentacao(e).descricao)
                    for e in rest.findall(f"{XS}enumeration")
                ]
        nome_tipo = cadeia[0].get("name") if cadeia else None
        return TipoSimples(nome_tipo or "", descricao, validacao, base, restricoes, valores)


def _max(valor: str | None) -> str:
    if valor is None:
        return "1"
    return "N" if valor == "unbounded" else valor


class _Extrator:
    def __init__(self, tipos: _Tipos) -> None:
        self.tipos = tipos
        self.campos: list[Campo] = []

    def elemento(
        self, el: etree._Element, pai: str, nivel: int, escolha: bool, pilha: tuple
    ) -> None:
        if nivel > MAX_NIVEL:
            return
        minimo = int(el.get("minOccurs", "1"))
        maximo = _max(el.get("maxOccurs"))
        ref = el.get("ref")
        if ref:  # ds:Signature
            nome = _local(ref)
            self.campos.append(
                Campo(
                    caminho=f"{pai}/{nome}" if pai else nome,
                    nome=nome,
                    nivel=nivel,
                    natureza="grupo",
                    min_ocorr=minimo,
                    max_ocorr=maximo,
                    descricao="Assinatura digital (XMLDSig)" if nome == "Signature" else "",
                    tipo_xsd=ref,
                    escolha=escolha,
                )
            )
            return
        nome = el.get("name")
        caminho = f"{pai}/{nome}" if pai else nome
        doc = _documentacao(el)
        tipo = el.get("type")
        ct = el.find(f"{XS}complexType")
        if ct is None and tipo and not _eh_primitivo(tipo):
            ct = self.tipos.complexos.get(_local(tipo))

        if ct is not None:
            doc_tipo = _documentacao(ct)
            self.campos.append(
                Campo(
                    caminho=caminho,
                    nome=nome,
                    nivel=nivel,
                    natureza="grupo",
                    min_ocorr=minimo,
                    max_ocorr=maximo,
                    descricao=doc.descricao or doc_tipo.descricao,
                    validacao=doc.validacao or doc_tipo.validacao,
                    condicao=doc.condicao or doc_tipo.condicao,
                    chave=doc.chave or doc_tipo.chave,
                    regras=doc.regras or doc_tipo.regras,
                    tipo_xsd=tipo,
                    escolha=escolha,
                )
            )
            nome_ct = ct.get(
                "name"
            )  # tipos anônimos não formam ciclo; só os nomeados entram na pilha
            if nome_ct is None or nome_ct not in pilha:
                self.complexo(ct, caminho, nivel + 1, pilha + ((nome_ct,) if nome_ct else ()))
            return

        simples = self.tipos.simples_resolvido(el.find(f"{XS}simpleType"), tipo)
        self.campos.append(
            Campo(
                caminho=caminho,
                nome=nome,
                nivel=nivel,
                natureza="campo",
                min_ocorr=minimo,
                max_ocorr=maximo,
                descricao=doc.descricao or simples.descricao,
                validacao=doc.validacao or simples.validacao,
                condicao=doc.condicao,
                chave=doc.chave,
                regras=doc.regras,
                tipo_xsd=tipo if tipo and not _eh_primitivo(tipo) else None,
                base=simples.base,
                restricoes=simples.restricoes,
                valores=simples.valores,
                escolha=escolha,
            )
        )

    def atributo(self, at: etree._Element, pai: str, nivel: int) -> None:
        nome = at.get("name") or _local(at.get("ref")) or ""
        simples = self.tipos.simples_resolvido(at.find(f"{XS}simpleType"), at.get("type"))
        doc = _documentacao(at)
        tipo = at.get("type")
        self.campos.append(
            Campo(
                caminho=f"{pai}/@{nome}",
                nome=nome,
                nivel=nivel,
                natureza="atributo",
                min_ocorr=1 if at.get("use") == "required" else 0,
                max_ocorr="1",
                descricao=doc.descricao or simples.descricao,
                validacao=doc.validacao or simples.validacao,
                tipo_xsd=tipo if tipo and not _eh_primitivo(tipo) else None,
                base=simples.base,
                restricoes=simples.restricoes,
                valores=simples.valores,
            )
        )

    def complexo(self, ct: etree._Element, caminho: str, nivel: int, pilha: tuple) -> None:
        atributos = []
        for filho in ct:
            if not isinstance(filho.tag, str):
                continue
            tag = filho.tag.replace(XS, "")
            if tag in ("sequence", "choice", "all"):
                self.itens(filho, caminho, nivel, tag == "choice", pilha)
            elif tag == "attribute":
                atributos.append(filho)
            elif tag == "complexContent":
                ext = filho.find(f"{XS}extension")
                if ext is None:
                    ext = filho.find(f"{XS}restriction")
                if ext is None:
                    continue
                base = self.tipos.complexos.get(_local(ext.get("base")))
                if base is not None and base.get("name") not in pilha:
                    self.complexo(base, caminho, nivel, pilha + (base.get("name"),))
                self.complexo(ext, caminho, nivel, pilha)
        for at in atributos:
            self.atributo(at, caminho, nivel)

    def itens(
        self, no: etree._Element, caminho: str, nivel: int, escolha: bool, pilha: tuple
    ) -> None:
        for filho in no:
            if not isinstance(filho.tag, str):
                continue
            tag = filho.tag.replace(XS, "")
            if tag == "element":
                self.elemento(filho, caminho, nivel, escolha, pilha)
            elif tag in ("sequence", "all"):
                self.itens(filho, caminho, nivel, escolha, pilha)
            elif tag == "choice":
                self.itens(filho, caminho, nivel, True, pilha)


def _raiz(conteudo: bytes) -> etree._Element:
    try:
        return etree.fromstring(conteudo, _PARSER)
    except etree.XMLSyntaxError as e:
        raise ErroXsd(f"XSD inválido: {e}") from e


def extrair_evento(
    evento_xsd: bytes, tipos_xsd: bytes | None, nome_arquivo: str = ""
) -> EsquemaEvento:
    """Árvore de campos de um evento. Levanta ErroXsd se não for um XSD de evento do eSocial.

    `nome_arquivo` (evtRemun.xsd) identifica o evento nos leiautes 2.x, que não trazem o código.
    """
    raiz = _raiz(evento_xsd)
    if raiz.tag != f"{XS}schema":
        raise ErroXsd("não é um XSD")
    raiz_tipos = _raiz(tipos_xsd) if tipos_xsd else None
    tipos = _Tipos(raiz, *([raiz_tipos] if raiz_tipos is not None else []))

    esocial = raiz.find(f"{XS}element[@name='eSocial']")
    if esocial is None:
        raise ErroXsd("sem elemento raiz eSocial")
    namespace = raiz.get("targetNamespace", "")
    doc = _documentacao(esocial)
    m = _CODIGO_EVENTO.match(doc.descricao)
    extrator = _Extrator(tipos)
    ct = esocial.find(f"{XS}complexType")
    if ct is None and esocial.get("type"):
        ct = tipos.complexos.get(_local(esocial.get("type")))
    if ct is not None:
        extrator.complexo(ct, "", 0, ())
    if m:
        codigo, descricao = m.group(1), m.group(2)
    else:
        codigo = _EVENTO_POR_ARQUIVO.get(nome_arquivo.rsplit("/", 1)[-1].removesuffix(".xsd"))
        descricao = extrator.campos[0].descricao if extrator.campos else ""
        descricao = re.sub(r"^Evento\s+", "", descricao).strip()
        descricao = descricao[:1].upper() + descricao[1:]
    if not codigo:
        raise ErroXsd(
            f"evento não identificado: {nome_arquivo or 'sem nome'} sem código S-xxxx na documentação"
        )
    return EsquemaEvento(
        evento=codigo,
        descricao=" ".join(descricao.split()),
        namespace=namespace,
        versao=versao_do_namespace(namespace) or "",
        campos=extrator.campos,
    )


def extrair_tipos(tipos_xsd: bytes) -> list[TipoSimples]:
    """Tipos simples nomeados do tipos.xsd, com restrições e enumerações já resolvidas."""
    raiz = _raiz(tipos_xsd)
    tipos = _Tipos(raiz)
    return [tipos.simples_resolvido(st, None) for st in raiz.findall(f"{XS}simpleType")]
