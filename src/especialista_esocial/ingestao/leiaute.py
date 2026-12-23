"""Extrator estruturado dos anexos do leiaute: regras de validação e tabelas de domínio (F4).

Fontes, todas capturadas pela varredura:
- HTML dos leiautes S-1.x (`.../leiautes-esocial-versao-s-1-3-nt-08-2026/regras.html` e `tabelas.html`):
  estrutura completa (regras com os eventos que as usam; tabelas com colunas e células mescladas).
- PDFs "Anexo II - Regras" e "Anexo I - Tabelas" de todas as versões (2.x a S-1.3), um por NT:
  regras completas; tabelas como linhas código → texto, mais o texto integral de cada tabela.

Funções puras: recebem bytes, devolvem dataclasses. Quem grava é `ingestao/leiautes.py`.
"""

from __future__ import annotations

import io
import re
from collections import Counter
from dataclasses import dataclass, field
from datetime import date
from urllib.parse import unquote

from lxml import html as lhtml
from pypdf import PdfReader

from especialista_esocial.ingestao.extracao import _decodificar


class ErroLeiaute(Exception):
    pass


@dataclass
class MetaLeiaute:
    tipo: str  # regras | tabelas
    versao: str | None  # "S-1.3", "2.5", "2.4.2" (mesmo formato das versões dos XSDs)
    nt: tuple[int, int] | None  # (ano, número) da NT consolidada
    rev: int = 0  # 1 se é revisão ("rev.")
    rev_data: date | None = None
    beta: bool = False
    formato: str = "pdf"  # pdf | html

    def chave(self) -> tuple:
        """Ordem dentro da mesma versão: NT, revisão, data da revisão, não-beta, HTML antes de PDF."""
        return (
            self.nt or (0, 0),
            self.rev,
            self.rev_data or date.min,
            not self.beta,
            self.formato == "html",
        )


@dataclass
class Regra:
    nome: str
    descricao: str
    eventos: list[str] = field(default_factory=list)  # "S-2200"; só o HTML traz


@dataclass
class Tabela:
    numero: str  # "01"
    nome: str
    colunas: list[str]
    linhas: list[list[str]]  # HTML: células por coluna; PDF: [código, texto]
    texto: str = ""  # PDF: texto integral da tabela (sem cabeçalhos repetidos)


# --- identificação ------------------------------------------------------------

_EXCLUIR = re.compile(r"minuta|\bNDE\b|\bMOS\b|controle", re.I)


def classificar(url: str) -> str | None:
    """'regras' | 'tabelas' para um anexo do leiaute; None para o resto."""
    caminho = unquote(url)
    nome = caminho.rsplit("!/", 1)[-1].rsplit("/", 1)[-1].replace("_", " ")
    if "!/" not in caminho and re.search(
        r"/leiautes?-[^/]*/(regras|tabelas)\.html$", caminho, re.I
    ):
        return nome.split(".", 1)[0].lower()
    if not re.search(r"\.pdf\.?$", nome, re.I) or _EXCLUIR.search(nome):
        return None
    if not re.search(r"leiaute|esocial", nome, re.I):
        return None
    if re.search(r"regras", nome, re.I):
        return "regras"
    if re.search(r"anexo i\b.*tabelas|\btabelas\b", nome, re.I):
        return "tabelas"
    return None


def _versao(texto: str) -> str | None:
    if m := re.search(r"S-?\s?1[.,_-](\d)", texto, re.I):
        return f"S-1.{m.group(1)}"
    if m := re.search(r"(?:vers[aã]o\s*|\bv\.?\s*)(2)[._](\d)(?:[._](\d{1,2}))?", texto, re.I):
        partes = [m.group(1), m.group(2)] + ([str(int(m.group(3)))] if m.group(3) else [])
        return ".".join(partes)
    return None


def meta(tipo: str, texto: str, url: str, formato: str) -> MetaLeiaute:
    """Versão, NT e revisão a partir do nome do arquivo, da URL e do início do documento."""
    alvo = f"{unquote(url)} \n {texto}"
    nome = unquote(url).rsplit("!/", 1)[-1]
    nt = None
    # a URL (nome do arquivo, pasta do HTML) manda; o texto do documento só completa
    for fonte in (unquote(url), texto):
        if (m := re.search(r"NT\s*(?:n[ºo°]\s*)?(\d{1,2})[./_-](\d{4})", fonte, re.I)) or (
            m := re.search(r"nt-(\d{1,2})-(\d{4})", fonte, re.I)
        ):
            nt = (int(m.group(2)), int(m.group(1)))
            break
    rev_data = None
    if m := re.search(r"rev\.?\s*(\d{2})/(\d{2})/(\d{4})", alvo, re.I) or re.search(
        r"rev-(\d{2})-(\d{2})-(\d{4})", alvo, re.I
    ):
        d, mes, a = (int(x) for x in m.groups())
        try:
            rev_data = date(a, mes, d)
        except ValueError:
            rev_data = None
    rev = 1 if re.search(r"\brev\b|rev\.|-rev-|-rev\.|-rev$", alvo, re.I) else 0
    return MetaLeiaute(
        tipo=tipo,
        versao=_versao(nome) or _versao(alvo),
        nt=nt,
        rev=rev,
        rev_data=rev_data,
        beta=bool(re.search(r"beta", alvo, re.I)),
        formato=formato,
    )


# --- texto de PDF -------------------------------------------------------------


def _paginas_pdf(conteudo: bytes) -> list[list[str]]:
    leitor = PdfReader(io.BytesIO(conteudo))
    paginas = []
    for p in leitor.pages:
        texto = (p.extract_text() or "").replace("\x00", "")
        paginas.append([" ".join(linha.split()) for linha in texto.splitlines()])
    return paginas


_RUIDO = re.compile(
    r"^(p[áa]gina \d+ de \d+|\d+/\d+|\d+|nome descri[çc][ãa]o|nome da regra descri[çc][ãa]o da regra"
    r"|esocial - regras de valida[çc][ãa]o)$",
    re.I,
)


def _sem_cabecalhos(paginas: list[list[str]]) -> list[list[str]]:
    """Remove linhas vazias, numeração e cabeçalhos/rodapés que se repetem nas páginas."""
    frequencia = Counter(linha for pag in paginas for linha in set(pag) if linha)
    limite = max(3, len(paginas) * 0.4)
    repetidas = {linha for linha, n in frequencia.items() if n >= limite and len(linha) < 150}
    return [
        [linha for linha in pag if linha and linha not in repetidas and not _RUIDO.match(linha)]
        for pag in paginas
    ]


_MARCADOR = re.compile(r"^([a-z]\)|\d{1,2}[).]|[ivx]+\)|[-•–]\s)", re.I)


def _juntar(linhas: list[str]) -> str:
    """Desfaz as quebras de linha do PDF, mantendo parágrafos e itens de lista."""
    saida = ""
    for linha in linhas:
        if not saida:
            saida = linha
        elif saida.endswith("-") and (linha[:1].isdigit() or linha[:1].islower()):
            saida += linha  # "S-\n2299", "vice-\nversa"
        elif saida.endswith((".", ":", ";")) or _MARCADOR.match(linha):
            saida += "\n" + linha
        else:
            saida += " " + linha
    return saida.strip()


# --- regras -------------------------------------------------------------------

_NOME_REGRA = re.compile(r"^(REGRA_[A-Z0-9_]+)(?:\s+(.*))?$")


def extrair_regras_pdf(conteudo: bytes) -> tuple[str, list[Regra]]:
    paginas = _paginas_pdf(conteudo)
    capa = "\n".join(paginas[0]) if paginas else ""
    linhas = [linha for pag in _sem_cabecalhos(paginas) for linha in pag]
    regras: dict[str, list[str]] = {}
    atual: list[str] | None = None
    for linha in linhas:
        m = _NOME_REGRA.match(linha)
        # menção a outra regra que caiu no início da linha ("REGRA_X, Pagamentos...") não abre regra
        if m and m.group(1) not in regras and not re.match(r"^[,;.)]|^(e|ou)\b", m.group(2) or ""):
            atual = regras.setdefault(m.group(1), [])
            if m.group(2):
                atual.append(m.group(2))
        elif atual is not None:
            atual.append(linha)
    if not regras:
        raise ErroLeiaute("nenhuma regra (REGRA_...) encontrada no PDF")
    return capa, [Regra(nome, _juntar(desc)) for nome, desc in regras.items()]


def _texto_celula(el) -> str:
    for br in el.iter("br"):
        br.tail = "\n" + (br.tail or "")
    linhas = (" ".join(t.split()) for t in el.text_content().splitlines())
    return "\n".join(linha for linha in linhas if linha)


def extrair_regras_html(conteudo: bytes) -> tuple[str, list[Regra]]:
    doc = lhtml.fromstring(_decodificar(conteudo))  # sem <meta charset>, lxml supõe latin-1
    capa = " ".join(h.text_content() for h in doc.iter("h1"))
    eventos: dict[str, list[str]] = {}
    for modal in doc.xpath('//div[starts-with(@id, "r_REGRA_")]'):
        codigos = [
            f"S-{m.group(1)}"
            for a in modal.xpath(".//a[@href]")
            if (m := re.search(r"#(\d{4})$", a.get("href")))
        ]
        eventos[modal.get("id")[2:]] = sorted(set(codigos))
    regras = []
    for tr in doc.xpath("//table//tr[td[@id]]"):
        celulas = tr.xpath("./td")
        nome = celulas[0].get("id")
        if not nome.startswith("REGRA_") or len(celulas) < 2:
            continue
        regras.append(Regra(nome, _texto_celula(celulas[1]), eventos.get(nome, [])))
    if not regras:
        raise ErroLeiaute("nenhuma regra encontrada no HTML")
    return capa, regras


# --- tabelas ------------------------------------------------------------------

_TITULO_TABELA = re.compile(r"^Tabela (\d{1,2})\s*[-–]\s*(.+?)(?:\s*\.{3,}.*)?$")


def _grade(linhas_tr) -> list[list[str]]:
    """Expande rowspan/colspan: cada linha vira a lista completa de células."""
    grade: list[list[str]] = []
    pendentes: dict[int, tuple[str, int]] = {}  # coluna → (texto, linhas restantes)
    for tr in linhas_tr:
        linha: list[str] = []
        celulas = list(tr.xpath("./td|./th"))
        col = 0
        while celulas or any(c >= col for c in pendentes):
            if col in pendentes:
                texto, resta = pendentes[col]
                linha.append(texto)
                if resta <= 1:
                    del pendentes[col]
                else:
                    pendentes[col] = (texto, resta - 1)
                col += 1
                continue
            if not celulas:
                break
            td = celulas.pop(0)
            texto = _texto_celula(td)
            span = int(td.get("colspan", "1") or 1)
            rows = int(td.get("rowspan", "1") or 1)
            for _ in range(span):
                if rows > 1:
                    pendentes[col] = (texto, rows - 1)
                linha.append(texto)
                col += 1
        grade.append(linha)
    return grade


def extrair_tabelas_html(conteudo: bytes) -> tuple[str, list[Tabela]]:
    doc = lhtml.fromstring(_decodificar(conteudo))  # sem <meta charset>, lxml supõe latin-1
    capa = " ".join(h.text_content() for h in doc.iter("h1"))
    tabelas = []
    for t in doc.xpath("//table[@id]"):
        titulo = " ".join(t.xpath("string(.//th[1])").split())
        m = _TITULO_TABELA.match(titulo)
        if not m:
            continue
        cabecalho = [tr for tr in t.xpath("./thead/tr") if not tr.xpath("./th[@colspan]")]
        colunas = _grade(cabecalho)[-1] if cabecalho else []
        linhas = _grade(t.xpath("./tbody/tr"))
        tabelas.append(Tabela(f"{int(m.group(1)):02d}", m.group(2).strip(), colunas, linhas))
    if not tabelas:
        raise ErroLeiaute("nenhuma tabela encontrada no HTML")
    return capa, tabelas


_CODIGO = re.compile(r"^(\d{1,8}(?:[.-]\d{1,8})*)(?=\s|$)\s*(.*)$")  # 1000, 01.01, 101-5


def extrair_tabelas_pdf(conteudo: bytes) -> tuple[str, list[Tabela]]:
    paginas = _paginas_pdf(conteudo)
    capa = "\n".join(paginas[0]) if paginas else ""
    # cabeçalho de página ("Anexo I dos Leiautes ... - Tabelas"): repetido no topo da maioria das páginas
    topos = Counter(
        linha
        for pag in paginas
        for linha in [x for x in pag if x and not _RUIDO.match(x)][:2]
        if not _TITULO_TABELA.match(linha)
    )
    cabecalho_pagina = {linha for linha, n in topos.items() if n >= max(3, len(paginas) * 0.4)}
    blocos: dict[str, dict] = {}
    bloco = None
    for pag in paginas:
        linhas = [x for x in pag if x and x not in cabecalho_pagina and not _RUIDO.match(x)]
        if sum(bool(_TITULO_TABELA.match(linha)) for linha in linhas) > max(3, len(linhas) // 2):
            continue  # sumário
        esperando_cabecalho = False
        for linha in linhas:
            m = _TITULO_TABELA.match(linha)
            numero = f"{int(m.group(1)):02d}" if m else None
            # título de tabela: começa uma tabela nova (no topo ou no meio da página) ou repete a atual
            if m and (numero not in blocos or (bloco is blocos[numero] and linha is linhas[0])):
                bloco = blocos.setdefault(
                    numero, {"nome": m.group(2).strip(), "cabecalho": None, "linhas": []}
                )
                esperando_cabecalho = True
                continue
            if bloco is None:
                continue  # capa e páginas antes da primeira tabela
            if esperando_cabecalho:
                esperando_cabecalho = False
                if bloco["cabecalho"] is None and not _CODIGO.match(linha):
                    bloco["cabecalho"] = linha
                    continue
                if linha == bloco["cabecalho"]:
                    continue
            elif linha == bloco["cabecalho"] and linha is linhas[0]:
                continue  # cabeçalho de colunas repetido no topo da página de continuação
            bloco["linhas"].append(linha)
    tabelas = []
    for numero, b in sorted(blocos.items()):
        itens: list[list[str]] = []
        for linha in b["linhas"]:
            m = _CODIGO.match(linha)
            if m:
                itens.append([m.group(1), m.group(2)])
            elif itens:
                itens[-1][1] = (itens[-1][1] + " " + linha).strip()
        colunas = [b["cabecalho"]] if b["cabecalho"] else []
        tabelas.append(Tabela(numero, b["nome"], colunas, itens, "\n".join(b["linhas"])))
    if not tabelas:
        raise ErroLeiaute("nenhuma tabela (Tabela NN - ...) encontrada no PDF")
    return capa, tabelas


def extrair(tipo: str, url: str, conteudo: bytes) -> tuple[MetaLeiaute, list[Regra] | list[Tabela]]:
    formato = "html" if url.lower().endswith(".html") else "pdf"
    funcoes = {
        ("regras", "html"): extrair_regras_html,
        ("regras", "pdf"): extrair_regras_pdf,
        ("tabelas", "html"): extrair_tabelas_html,
        ("tabelas", "pdf"): extrair_tabelas_pdf,
    }
    capa, itens = funcoes[(tipo, formato)](conteudo)
    return meta(tipo, capa, url, formato), itens
