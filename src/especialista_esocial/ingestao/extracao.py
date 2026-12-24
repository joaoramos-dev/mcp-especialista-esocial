"""Conteúdo bruto → texto em seções, links e filhos (docs/arquitetura.md, Q6).

Função pura: não faz rede nem banco. Cada formato devolve `Extraido`; um formato
desconhecido não é erro (`nao_suportado`), e um arquivo corrompido vira `erro`
com a mensagem, sem derrubar a varredura.
"""

from __future__ import annotations

import csv
import io
import re
import zipfile
from dataclasses import dataclass, field
from urllib.parse import urljoin

from bs4 import BeautifulSoup
from lxml import etree

from especialista_esocial.ingestao.escopo import EXTENSOES_DOCUMENTO, extensao

# Limites de segurança para ZIPs (bomba de descompressão)
MAX_ITENS_ZIP = 2000
MAX_BYTES_ITEM_ZIP = 100 * 1024 * 1024
# PDFs com menos que isso de texto por página são tratados como escaneados
MIN_CHARS_POR_PAGINA = 20


@dataclass(frozen=True)
class Secao:
    titulo: str
    texto: str


@dataclass
class Extraido:
    status: str  # ok | sem_texto | nao_suportado | erro
    titulo: str = ""
    secoes: list[Secao] = field(default_factory=list)
    links: list[tuple[str, str]] = field(
        default_factory=list
    )  # (href absoluto, texto do link); o chamador normaliza
    filhos: list[tuple[str, bytes]] = field(default_factory=list)  # itens de ZIP: (caminho, bytes)
    publicado_em: str | None = None  # "Publicado em ..."/"Atualizado em ..." (Plone)
    base: str | None = None  # <base href> da página, se houver
    erro: str | None = None


def _limpar(texto: str) -> str:
    texto = texto.replace("\x00", "")  # Postgres não aceita NUL em TEXT (visto em PDFs reais)
    linhas = (" ".join(linha.split()) for linha in texto.splitlines())
    return re.sub(r"\n{3,}", "\n\n", "\n".join(linhas)).strip()


_POR_CONTENT_TYPE = {
    "text/html": "html",
    "application/xhtml+xml": "html",
    "application/pdf": "pdf",
    "application/zip": "zip",
    "application/x-rar": "rar",
    "application/x-rar-compressed": "rar",
    "application/vnd.rar": "rar",
    "text/csv": "csv",
    "text/plain": "txt",
    "application/xml": "xml",
    "text/xml": "xml",
}

# Assinatura no início do arquivo, para quando URL e Content-Type não dizem o formato
_ASSINATURAS = (
    (b"%PDF-", "pdf"),
    (b"PK\x03\x04", "zip"),
    (b"Rar!\x1a\x07", "rar"),
    (b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1", "doc"),
    (b"{\\rtf", "rtf"),
)


def _tipo(url: str, content_type: str, conteudo: bytes = b"") -> str:
    """Formato do conteúdo: extensão da URL, senão Content-Type, senão a assinatura dos bytes.

    A extensão só vale se for de documento: "mos-...-v2.2" e "...-versao1.0" são PDFs no
    gov.br, e o ".2" ou ".0" do fim não diz nada.
    """
    ext = extensao(url.split("!/", 1)[-1])
    if ext in _EXTRATORES or ext in EXTENSOES_DOCUMENTO:
        return ext  # .docx e .odt são ZIP por dentro: não viram "zip" pela assinatura
    ct = content_type.split(";", 1)[0].strip().lower()
    if tipo := _POR_CONTENT_TYPE.get(ct, "html" if ct.startswith("text/html") else ""):
        return tipo
    for assinatura, tipo in _ASSINATURAS:
        if conteudo.startswith(assinatura):
            return tipo
    return ext


def suportado(url: str, content_type: str, conteudo: bytes = b"") -> bool:
    """True se há extrator para esse conteúdo."""
    return _tipo(url, content_type, conteudo) in _EXTRATORES


def extrair(url: str, content_type: str, conteudo: bytes) -> Extraido:
    """Extrai texto conforme o tipo (extensão da URL, Content-Type ou assinatura dos bytes)."""
    tipo = _tipo(url, content_type, conteudo)
    extrator = _EXTRATORES.get(tipo)
    if extrator is None:
        return Extraido(status="nao_suportado")
    try:
        resultado = extrator(conteudo)
    except Exception as e:  # arquivo corrompido não pode parar a varredura
        return Extraido(status="erro", erro=f"{type(e).__name__}: {e}"[:500])
    if resultado.links:
        base = urljoin(url, resultado.base) if resultado.base else _base_padrao(url)
        resultado.links = [(urljoin(base, h), t) for h, t in resultado.links]
    if (
        resultado.status == "ok"
        and not any(s.texto for s in resultado.secoes)
        and not resultado.filhos
    ):
        resultado.status = "sem_texto"
    return resultado


# --- HTML -------------------------------------------------------------------


def _base_padrao(url: str) -> str:
    """Base dos links relativos de uma página sem <base href>.

    A URL canônica perde o "/index.html" (escopo.normalizar): um HTML estático publicado
    numa pasta do gov.br (ex.: leiautes S-1.x, com links para "regras.html") é servido em
    ".../pasta" e seus links relativos são da pasta. Páginas do Plone trazem <base href>.
    """
    caminho = url.split("?", 1)[0]
    return caminho if extensao(caminho) or caminho.endswith("/") else caminho + "/"


_TITULOS = ["h1", "h2", "h3", "h4"]
_RUIDO = ["script", "style", "noscript", "nav", "header", "footer", "form", "iframe", "svg"]


def _decodificar(conteudo: bytes) -> str:
    for enc in ("utf-8-sig", "cp1252"):
        try:
            return conteudo.decode(enc)
        except UnicodeDecodeError:
            continue
    return conteudo.decode("latin-1")


def _html(conteudo: bytes) -> Extraido:
    soup = BeautifulSoup(_decodificar(conteudo), "lxml")

    links = [
        (a["href"], " ".join(a.get_text(" ", strip=True).split()))
        for a in soup.find_all("a", href=True)
    ]

    base_tag = soup.find("base", href=True)

    titulo = ""
    if soup.title and soup.title.string:
        titulo = soup.title.string.split("—")[0].strip()

    publicado_em = None
    for classe in ("documentModified", "documentPublished"):
        el = soup.find(class_=classe)
        if el:
            publicado_em = " ".join(el.get_text(" ", strip=True).split())
            break

    # Plone: o conteúdo fica em #content; páginas soltas (leiautes) não têm
    raiz = soup.select_one("#content") or soup.find("main") or soup.body or soup
    for tag in raiz.find_all(_RUIDO):
        tag.decompose()
    for classe in ("documentByLine", "documentActions", "visualClear", "portalMessage"):
        for tag in raiz.find_all(class_=classe):
            tag.decompose()
    for br in raiz.find_all("br"):
        br.replace_with(" ")
    # tabela vira uma linha por <tr>, células separadas por " | " (de dentro para fora)
    for tabela in reversed(raiz.find_all("table")):
        linhas = []
        for tr in tabela.find_all("tr"):
            celulas = [
                " ".join(c.get_text(" ", strip=True).split()) for c in tr.find_all(["td", "th"])
            ]
            if any(celulas):
                linhas.append(" | ".join(celulas))
        tabela.replace_with("\n" + "\n".join(linhas) + "\n")
    for tag in raiz.find_all(["p", "li", "div", "dd", "dt"]):
        tag.insert_before("\n")

    secoes: list[Secao] = []
    atual_titulo = ""
    buffer: list[str] = []

    def fechar() -> None:
        texto = _limpar("".join(buffer))
        if texto:
            secoes.append(Secao(atual_titulo, texto))

    for no in raiz.descendants:
        if getattr(no, "name", None) in _TITULOS:
            fechar()
            buffer = []
            atual_titulo = " ".join(no.get_text(" ", strip=True).split())
        elif isinstance(no, str) and not any(
            getattr(p, "name", None) in _TITULOS for p in no.parents
        ):
            buffer.append(str(no))
    fechar()

    return Extraido(
        status="ok",
        titulo=titulo,
        secoes=secoes,
        links=links,
        publicado_em=publicado_em,
        base=base_tag["href"] if base_tag else None,
    )


# --- PDF --------------------------------------------------------------------


def _pdf(conteudo: bytes) -> Extraido:
    from pypdf import PdfReader

    leitor = PdfReader(io.BytesIO(conteudo))
    titulo = ""
    if leitor.metadata and leitor.metadata.title:
        titulo = str(leitor.metadata.title).strip()
    secoes = []
    total = 0
    for i, pagina in enumerate(leitor.pages, start=1):
        texto = _limpar(pagina.extract_text() or "")
        total += len(texto)
        if texto:
            secoes.append(Secao(f"Página {i}", texto))
    if total < MIN_CHARS_POR_PAGINA * max(len(leitor.pages), 1):
        return Extraido(status="sem_texto", titulo=titulo)
    return Extraido(status="ok", titulo=titulo, secoes=secoes)


# --- ZIP --------------------------------------------------------------------


def _nome_zip(info: zipfile.ZipInfo) -> str:
    if info.flag_bits & 0x800:  # nome já em UTF-8
        return info.filename
    try:
        bruto = info.filename.encode("cp437")
    except UnicodeEncodeError:  # nome veio do campo extra Unicode do ZIP: já está decodificado
        return info.filename
    for enc in ("utf-8", "cp850"):
        try:
            return bruto.decode(enc)
        except UnicodeDecodeError:
            continue
    return info.filename


def _zip(conteudo: bytes) -> Extraido:
    filhos = []
    with zipfile.ZipFile(io.BytesIO(conteudo)) as z:
        itens = [i for i in z.infolist() if not i.is_dir()]
        if len(itens) > MAX_ITENS_ZIP:
            raise ValueError(f"ZIP com {len(itens)} itens (limite {MAX_ITENS_ZIP})")
        for info in itens:
            nome = _nome_zip(info)
            if info.file_size > MAX_BYTES_ITEM_ZIP or ".." in nome.split("/"):
                continue
            filhos.append((nome, z.read(info)))
    indice = "\n".join(nome for nome, _ in filhos)
    return Extraido(status="ok", secoes=[Secao("Conteúdo do arquivo", indice)], filhos=filhos)


# --- RAR --------------------------------------------------------------------


def _rar(conteudo: bytes) -> Extraido:
    """RAR (leiautes antigos no gov.br) pela libarchive, com os mesmos limites do ZIP."""
    import libarchive

    filhos = []
    with libarchive.memory_reader(conteudo) as arquivo:
        for n, item in enumerate(arquivo, start=1):
            if n > MAX_ITENS_ZIP:
                raise ValueError(f"RAR com mais de {MAX_ITENS_ZIP} itens")
            nome = item.pathname.replace("\\", "/")
            if not item.isfile or ".." in nome.split("/"):
                continue
            if (item.size or 0) > MAX_BYTES_ITEM_ZIP:
                continue
            dados = bytearray()
            for bloco in item.get_blocks():
                dados += bloco
                if len(dados) > MAX_BYTES_ITEM_ZIP:
                    break
            else:
                filhos.append((nome, bytes(dados)))
    indice = "\n".join(nome for nome, _ in filhos)
    return Extraido(status="ok", secoes=[Secao("Conteúdo do arquivo", indice)], filhos=filhos)


# --- XML (XSD, WSDL, XML) ---------------------------------------------------

_XS = "{http://www.w3.org/2001/XMLSchema}"


def _xml(conteudo: bytes) -> Extraido:
    parser = etree.XMLParser(resolve_entities=False, no_network=True, huge_tree=False)
    raiz = etree.fromstring(conteudo, parser)
    linhas = []
    for el in raiz.iter():
        if not isinstance(el.tag, str):
            continue
        nome = el.get("name")
        tag = etree.QName(el).localname
        doc = el.find(f"{_XS}annotation/{_XS}documentation")
        descricao = " ".join(doc.itertext()).strip() if doc is not None else ""
        if nome:
            tipo = el.get("type", "")
            linha = f"{tag} {nome}" + (f" ({tipo})" if tipo else "")
            linhas.append(linha + (f": {descricao}" if descricao else ""))
        elif tag == "enumeration":
            linhas.append(f"valor {el.get('value', '')}" + (f": {descricao}" if descricao else ""))
        elif descricao and tag == "documentation":
            continue
    texto = _limpar("\n".join(linhas))
    return Extraido(
        status="ok", secoes=[Secao(etree.QName(raiz).localname, texto)] if texto else []
    )


# --- Word 97-2003 (.doc) e RTF ----------------------------------------------

_OLE = b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1"
# Marcas de controle do texto do Word: parágrafo, quebra de linha, célula/linha de tabela,
# página, coluna; objetos (\x01 imagem, \x08 desenho) somem
_CONTROLES_WORD = str.maketrans(
    {
        "\r": "\n",
        "\x0b": "\n",
        "\x07": " | ",
        "\x0c": "\n",
        "\x0e": "\n",
        "\x01": "",
        "\x08": "",
        "\x1e": "-",
        "\x1f": "",
        "\xa0": " ",
    }
)


def _campos_word(texto: str) -> str:
    """Campo do Word: \\x13 código \\x14 resultado \\x15. Fica só o resultado (campos aninhados)."""
    saida: list[str] = []
    pilha: list[bool] = []  # por campo aberto: já passou do separador (está no resultado)?
    for c in texto:
        if c == "\x13":
            pilha.append(False)
        elif c == "\x14" and pilha:
            pilha[-1] = True
        elif c == "\x15" and pilha:
            pilha.pop()
        elif all(pilha):
            saida.append(c)
    return "".join(saida)


def _texto_word(ole) -> str:
    """Texto do documento principal pela tabela de trechos (CLX) do formato Word 97 [MS-DOC]."""
    import struct

    fib = ole.openstream("WordDocument").read()
    if struct.unpack_from("<H", fib, 0)[0] != 0xA5EC:
        raise ValueError("WordDocument sem FIB do Word 97")
    flags = struct.unpack_from("<H", fib, 0x0A)[0]
    if flags & 0x0100:
        raise ValueError("documento do Word criptografado")
    tabela = ole.openstream("1Table" if flags & 0x0200 else "0Table").read()
    ccp_texto = struct.unpack_from("<i", fib, 0x4C)[0]
    fc_clx, lcb_clx = struct.unpack_from("<II", fib, 0x01A2)
    clx = tabela[fc_clx : fc_clx + lcb_clx]

    pos = 0
    while pos < len(clx) and clx[pos] == 0x01:  # Prc (formatação), pulado
        pos += 3 + struct.unpack_from("<H", clx, pos + 1)[0]
    if pos >= len(clx) or clx[pos] != 0x02:
        raise ValueError("CLX sem tabela de trechos")
    lcb = struct.unpack_from("<I", clx, pos + 1)[0]
    plc = clx[pos + 5 : pos + 5 + lcb]
    n = (lcb - 4) // 12
    cps = struct.unpack_from(f"<{n + 1}i", plc, 0)

    partes = []
    for i in range(n):
        inicio, fim = cps[i], min(cps[i + 1], ccp_texto)
        if inicio >= fim:
            break
        fc = struct.unpack_from("<I", plc, 4 * (n + 1) + 8 * i + 2)[0]
        if fc & 0x40000000:  # 8 bits (cp1252), deslocamento em bytes = fc / 2
            byte = (fc & 0x3FFFFFFF) // 2
            partes.append(fib[byte : byte + fim - inicio].decode("cp1252", "replace"))
        else:  # UTF-16
            partes.append(fib[fc : fc + 2 * (fim - inicio)].decode("utf-16-le", "replace"))
    return _campos_word("".join(partes)).translate(_CONTROLES_WORD)


def _doc(conteudo: bytes) -> Extraido:
    """Word 97-2003. No gov.br há também RTF publicado com extensão .doc."""
    if conteudo.lstrip().startswith(b"{\\rtf"):
        return _rtf(conteudo)
    if not conteudo.startswith(_OLE):
        raise ValueError("arquivo .doc que não é Word 97-2003 nem RTF")
    import olefile

    with olefile.OleFileIO(io.BytesIO(conteudo)) as ole:
        titulo = ""
        if ole.exists("\x05SummaryInformation"):
            bruto = ole.get_metadata().title or b""
            titulo = (
                bruto.decode("cp1252", "replace").strip()
                if isinstance(bruto, bytes)
                else str(bruto)
            )
        texto = _limpar(_texto_word(ole))
    return Extraido(status="ok", titulo=titulo, secoes=[Secao("", texto)] if texto else [])


def _rtf(conteudo: bytes) -> Extraido:
    from striprtf.striprtf import rtf_to_text

    texto = _limpar(rtf_to_text(_decodificar(conteudo), errors="ignore"))
    return Extraido(status="ok", secoes=[Secao("", texto)] if texto else [])


# --- Planilhas e texto ------------------------------------------------------


def _xlsx(conteudo: bytes) -> Extraido:
    from openpyxl import load_workbook

    livro = load_workbook(io.BytesIO(conteudo), read_only=True, data_only=True)
    secoes = []
    try:
        for aba in livro.worksheets:
            linhas = []
            for linha in aba.iter_rows(values_only=True):
                valores = [str(v).strip() for v in linha if v is not None and str(v).strip()]
                if valores:
                    linhas.append(" | ".join(valores))
            if linhas:
                secoes.append(Secao(aba.title, "\n".join(linhas)))
    finally:
        livro.close()
    return Extraido(status="ok", secoes=secoes)


def _csv(conteudo: bytes) -> Extraido:
    texto = _decodificar(conteudo)
    try:
        dialeto = csv.Sniffer().sniff(texto[:4096], delimiters=";,\t|")
    except csv.Error:
        dialeto = csv.excel
    linhas = [
        " | ".join(c.strip() for c in linha) for linha in csv.reader(io.StringIO(texto), dialeto)
    ]
    return Extraido(
        status="ok", secoes=[Secao("", "\n".join(linha for linha in linhas if linha.strip(" |")))]
    )


def _txt(conteudo: bytes) -> Extraido:
    return Extraido(status="ok", secoes=[Secao("", _limpar(_decodificar(conteudo)))])


_EXTRATORES = {
    "html": _html,
    "htm": _html,
    "pdf": _pdf,
    "zip": _zip,
    "rar": _rar,
    "doc": _doc,
    "rtf": _rtf,
    "xsd": _xml,
    "wsdl": _xml,
    "xml": _xml,
    "xlsx": _xlsx,
    "csv": _csv,
    "txt": _txt,
}
