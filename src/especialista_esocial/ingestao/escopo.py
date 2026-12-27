"""O que a varredura captura e como cada URL é identificada (docs/arquitetura.md, Q1).

Toda URL passa por `normalizar` antes de virar identidade de uma fonte: duas grafias
da mesma página (http/https, barra final, /index.html, fragmento) devem dar a mesma URL.
"""

from __future__ import annotations

import re
from urllib.parse import parse_qsl, unquote, urlencode, urljoin, urlsplit, urlunsplit

HOST = "www.gov.br"
PREFIXO = "/esocial/"

SEMENTES = (
    "https://www.gov.br/esocial/pt-br/documentacao-tecnica",
    "https://www.gov.br/esocial/pt-br",
)

# Extensões tratadas como arquivo de documento (baixado e versionado por bytes)
EXTENSOES_DOCUMENTO = frozenset(
    {"pdf", "zip", "rar", "xsd", "wsdl", "xml", "xlsx", "xls", "csv", "txt", "doc", "docx", "odt", "ods"}
)

# Extensões que nunca são documento
_EXTENSOES_IGNORADAS = frozenset(
    {
        "png",
        "jpg",
        "jpeg",
        "gif",
        "svg",
        "ico",
        "webp",
        "css",
        "js",
        "mp4",
        "mp3",
        "woff",
        "woff2",
        "ttf",
        "eot",
    }
)

# Trechos de caminho fora do escopo: notícias, buscas e visões internas do Plone
_CAMINHOS_IGNORADOS = re.compile(
    r"(/noticias(/|$)|/search(/|$)|@@|/view$|/sendto_form$|/folder_[a-z_]+$|/login"
    r"|/mail_password_form$|/RSS$|/rss\.xml$|/atom\.xml$|/\+\+)",
    re.IGNORECASE,
)

# Única query string preservada: paginação de pastas do Plone
_QUERY_PRESERVADA = "b_start:int"


def extensao(url: str) -> str:
    """Extensão do último segmento do caminho, em minúsculas ('' se não houver)."""
    ultimo = urlsplit(url).path.rsplit("/", 1)[-1]
    return ultimo.rsplit(".", 1)[-1].lower() if "." in ultimo else ""


def normalizar(url: str, base: str | None = None) -> str | None:
    """Resolve `url` (relativa a `base`) e devolve a forma canônica, ou None se fora do escopo."""
    if base:
        url = urljoin(base, url)
    partes = urlsplit(url.strip())
    if partes.scheme not in ("http", "https"):
        return None

    host = partes.netloc.lower()
    if host == "gov.br":
        host = HOST
    if host != HOST:
        return None

    caminho = re.sub(r"/{2,}", "/", partes.path)
    if caminho.endswith("/index.html"):
        caminho = caminho[: -len("/index.html")]
    caminho = caminho.rstrip("/")

    if not (caminho + "/").startswith(PREFIXO):
        return None
    if _CAMINHOS_IGNORADOS.search(caminho):
        return None
    if extensao(caminho) in _EXTENSOES_IGNORADAS:
        return None

    query = urlencode(
        [(k, v) for k, v in parse_qsl(partes.query) if k == _QUERY_PRESERVADA and v != "0"]
    )
    return urlunsplit(("https", HOST, caminho, query, ""))


def eh_arquivo(url: str) -> bool:
    """True se a URL aponta para um arquivo de documento (não uma página HTML do site)."""
    return extensao(url.split("!/", 1)[-1]) in EXTENSOES_DOCUMENTO


def nome_arquivo(url: str) -> str:
    """Último segmento legível da URL (para títulos de arquivos)."""
    ultimo = url.split("!/", 1)[-1].rstrip("/").rsplit("/", 1)[-1]
    return unquote(ultimo)


# texto de link que não nomeia o destino: "aqui", "Baixar no formato PDF", paginação
_LINK_GENERICO = re.compile(
    r"^(?:(?:clique|clicar|acesse|veja)\s+)?aqui$|^(?:baixar|download)\b|^link$|^mais…?$"
    r"|^saiba mais$|^«|»$|^anterior$|^pr[oó]xim[oa]$|^vers[aã]o (?:completa|reduzida)$",
    re.I,
)
_TITULO_DO_WORD = re.compile(r"^microsoft (?:word|excel|powerpoint) - (.+?)(?:\.(?:docx?|xlsx?|pptx?))?$", re.I)


def limpar_titulo(texto: str | None) -> str | None:
    """Título legível, ou None se o texto não nomeia o documento.

    Tira travessões e pontos das pontas ("- Esquemas XSD ...") e o prefixo que o Word põe
    nos metadados ("Microsoft Word - arquivo.doc"). Recusa texto sem palavra (números de
    paginação, "-") e textos genéricos de link.
    """
    if not texto:
        return None
    t = " ".join(texto.replace("\ufeff", "").split()).strip(" -–—•·.")
    if m := _TITULO_DO_WORD.match(t):
        t = m.group(1).strip()
    if not re.search(r"[^\W\d_]{2}", t) or _LINK_GENERICO.search(t):
        return None
    return t[:300]


_CLASSES = (
    ("nota_tecnica", re.compile(r"nota[-_ ]?t[eé]cnica|/nt[-_]?\d", re.I)),
    ("nota_orientativa", re.compile(r"nota[-_ ]?orientativa", re.I)),
    # antes do MOS: o título oficial é "Manual de Orientação do Desenvolvedor do eSocial"
    ("manual_desenvolvedor", re.compile(r"desenvolvedor", re.I)),
    ("mos", re.compile(r"/mos[-_]|manual[-_ ]de[-_ ]orienta[cç][aã]o", re.I)),
    ("pacote_comunicacao", re.compile(r"pacote[-_ ]de[-_ ]comunica", re.I)),
    ("xsd", re.compile(r"esquemas?[-_]xsd|\.xsd$", re.I)),
    ("wsdl", re.compile(r"\.wsdl$", re.I)),
    ("leiaute", re.compile(r"leiaute", re.I)),
    ("faq", re.compile(r"perguntas[-_]frequentes", re.I)),
    ("legislacao", re.compile(r"legisla[cç][aã]o", re.I)),
    ("manual", re.compile(r"manual", re.I)),
)


def classificar(url: str, titulo: str = "") -> str:
    """Tipo de documento a partir da URL e do título (itens de ZIP herdam o caminho do ZIP)."""
    caminho = unquote(urlsplit(url).path) + ("!/" + url.split("!/", 1)[1] if "!/" in url else "")
    for tipo, padrao in _CLASSES:
        if padrao.search(caminho) or (titulo and padrao.search(titulo)):
            return tipo
    return "arquivo" if eh_arquivo(url) else "pagina"
