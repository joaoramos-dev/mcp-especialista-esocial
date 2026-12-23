"""Anexos do leiaute (F4): extrator de regras e tabelas, ingestão, leitura e tools MCP.

Os extratores HTML usam recortes reais do leiaute S-1.3 NT 08/2026; os de PDF, PDFs mínimos
gerados aqui com a mesma disposição dos anexos oficiais. A parte com banco usa o pacote XSD
real das fixtures e requer Docker (pula sozinha sem ele).
"""

from __future__ import annotations

from datetime import date
from pathlib import Path

import asyncpg
import pytest
import pytest_asyncio
from fastmcp import Client, FastMCP
from fastmcp.exceptions import ToolError

from especialista_esocial.core.esquemas import BaseEsquemas, NaoEncontrado
from especialista_esocial.core.leiaute import BaseLeiaute
from especialista_esocial.ingestao import leiaute
from especialista_esocial.ingestao.esquemas import atualizar_esquemas
from especialista_esocial.ingestao.fetcher import FakeFetcher
from especialista_esocial.ingestao.leiautes import atualizar_leiautes
from especialista_esocial.ingestao.originais import PastaOriginais
from especialista_esocial.ingestao.varredura import varrer
from especialista_esocial.tools.esquemas import register_esquemas
from especialista_esocial.tools.leiaute import register_leiaute

FIX = Path(__file__).parent / "fixtures" / "govbr"
REGRAS_HTML = (FIX / "leiaute-s-1-3-nt-08-2026.regras.trecho.html").read_bytes()
TABELAS_HTML = (FIX / "leiaute-s-1-3-nt-08-2026.tabelas.trecho.html").read_bytes()
PACOTE = (FIX / "2025-11-24_esquemas_xsd_v_s_01_03_00.zip").read_bytes()


def _pdf(paginas: list[list[str]]) -> bytes:
    """PDF mínimo, uma linha de texto por linha da página (Helvetica, WinAnsi)."""

    def literal(texto: str) -> bytes:
        bruto = texto.encode("cp1252")
        return (
            b"(" + bruto.replace(b"\\", b"\\\\").replace(b"(", b"\\(").replace(b")", b"\\)") + b")"
        )

    objetos: list[bytes] = []
    n_pag = len(paginas)
    # 1 catálogo, 2 páginas, 3 fonte, depois (página, conteúdo) para cada página
    kids = " ".join(f"{4 + 2 * i} 0 R" for i in range(n_pag))
    objetos.append(b"<< /Type /Catalog /Pages 2 0 R >>")
    objetos.append(f"<< /Type /Pages /Kids [{kids}] /Count {n_pag} >>".encode())
    objetos.append(
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica /Encoding /WinAnsiEncoding >>"
    )
    for i, linhas in enumerate(paginas):
        fluxo = (
            b"BT /F1 10 Tf 12 TL 40 800 Td "
            + b" ".join(literal(x) + b" Tj T*" for x in linhas)
            + b" ET"
        )
        objetos.append(
            f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 595 842] /Resources << /Font << /F1 3 0 R >> >>"
            f" /Contents {5 + 2 * i} 0 R >>".encode()
        )
        objetos.append(f"<< /Length {len(fluxo)} >>\nstream\n".encode() + fluxo + b"\nendstream")
    saida = bytearray(b"%PDF-1.4\n")
    posicoes = []
    for n, corpo in enumerate(objetos, start=1):
        posicoes.append(len(saida))
        saida += f"{n} 0 obj\n".encode() + corpo + b"\nendobj\n"
    xref = len(saida)
    saida += f"xref\n0 {len(objetos) + 1}\n0000000000 65535 f \n".encode()
    saida += b"".join(f"{p:010d} 00000 n \n".encode() for p in posicoes)
    saida += (
        f"trailer\n<< /Size {len(objetos) + 1} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF".encode()
    )
    return bytes(saida)


CABECALHO_REGRAS = "Anexo II dos Leiautes do eSocial v. S-1.3 - Regras (cons. até NT 08.2026)"
REGRAS_PDF = _pdf(
    [
        ["Leiautes do eSocial", "Versão S-1.3", "Anexo II - Regras de Validação"],
        [
            CABECALHO_REGRAS,
            "NOME DA REGRA DESCRIÇÃO DA REGRA",
            "REGRA_SO_NO_PDF Regra que só existe no PDF: a data informada não pode ser posterior à data",
            "atual e deve respeitar a REGRA_EVENTOS_EXTEMP.",
            "REGRA_EVENTOS_EXTEMP, que trata de eventos extemporâneos, não é repetida aqui.",
            "1/3",
        ],
        [
            CABECALHO_REGRAS,
            "REGRA_RETIFICA_VICE Não é possível deslocar eventos de um período ao outro e vice-",
            "versa.",
            "a) Primeiro item.",
            "b) Segundo item.",
            "2/3",
        ],
        [CABECALHO_REGRAS, "REGRA_VAZIA_NO_FIM Última regra.", "3/3"],
    ]
)

CABECALHO_TABELAS = "Anexo I dos Leiautes do eSocial versão 2.4.02 - Tabelas"
TABELAS_PDF = _pdf(
    [
        ["Leiautes do eSocial", "Versão 2.4.02", "Anexo I - Tabelas"],
        [
            CABECALHO_TABELAS,
            "Tabela 05 - Tipos de Inscrição",
            "Código Descrição",
            "1 CNPJ",
            "2 CPF",
            "Tabela 21 - Natureza Jurídica",
            "Código Descrição",
            "1 Administração Pública",
            "101-5 Órgão Público do Poder Executivo Federal",
            "Tabela 08 - Classificação Tributária",
            "Código Descrição",
            "01 Empresa enquadrada no regime de tributação Simples Nacional com tributação previdenciária",
            "substituída",
        ],
        [
            CABECALHO_TABELAS,
            "02 Empresa enquadrada no regime de tributação Simples Nacional com tributação previdenciária não",
            "substituída",
        ],
        [CABECALHO_TABELAS, "Tabela 09 - Tipos de Arquivo", "Código Descrição", "1 Folha"],
    ]
)


# --- identificação dos anexos ---


@pytest.mark.parametrize(
    ("url", "tipo"),
    [
        (
            "https://www.gov.br/esocial/pt-br/documentacao-tecnica/leiautes-esocial-versao-s-1-3-nt-08-2026/regras.html",
            "regras",
        ),
        ("https://x/leiautes-esocial-v-1-1-beta/tabelas.html", "tabelas"),
        (
            "https://x/a.pdf/Leiautes do eSocial v. S-1.3 - Anexo II - Regras (cons. até NT 08.2026).pdf",
            "regras",
        ),
        ("https://x/z.zip!/Leiautes do eSocial v2.5 - Anexo II - Tabela de Regras.pdf", "regras"),
        ("https://x/z.zip!/Leiautes_eSocial_v2.2_Anexo_I_Tabelas.pdf", "tabelas"),
        (
            "https://x/Leiautes do eSocial v. S-1.3 - Anexo I - Tabelas (cons. até NT 08.2026).pdf",
            "tabelas",
        ),
        ("https://x/Minuta Leiautes do eSocial v. S-1.3 - Anexo II - Regras.pdf", None),
        ("https://x/NDE 01-2026 Leiautes eSocial Regras.pdf", None),
        ("https://x/Controle de alterações Leiautes Regras.pdf", None),
        ("https://x/manual-regras.pdf", None),
        ("https://x/leiautes-esocial-versao-s-1-3/index.html", None),
        (
            "https://x/z.zip!/leiautes-x/regras.html",
            None,
        ),  # HTML dentro de ZIP não é o anexo publicado
    ],
)
def test_classificar(url, tipo):
    assert leiaute.classificar(url) == tipo


def test_meta_de_html_vem_da_pasta():
    m = leiaute.meta(
        "regras",
        "",
        "https://x/leiautes-esocial-versao-s-1-3-nt-07-2026-rev-20-10-2026/regras.html",
        "html",
    )
    assert (m.versao, m.nt, m.rev, m.rev_data, m.beta) == (
        "S-1.3",
        (2026, 7),
        1,
        date(2026, 10, 20),
        False,
    )


def test_meta_de_pdf_versao_2x_sem_zeros_e_beta():
    m = leiaute.meta(
        "tabelas",
        "",
        "https://x/z.zip!/Leiautes do eSocial v2.4.01 Beta - Anexo I - Tabelas.pdf",
        "pdf",
    )
    assert (m.versao, m.nt, m.rev, m.beta) == ("2.4.1", None, 0, True)
    m = leiaute.meta(
        "regras",
        "",
        "https://x/Leiautes do eSocial v2.5 - Anexo II (cons. até NT 15.2019 rev.).pdf",
        "pdf",
    )
    assert (m.versao, m.nt, m.rev) == ("2.5", (2019, 15), 1)


def test_chave_prefere_nt_maior_depois_revisao_depois_html():
    base = dict(tipo="regras", versao="S-1.3", rev_data=None, beta=False)
    nt7_pdf = leiaute.MetaLeiaute(nt=(2026, 7), rev=0, formato="pdf", **base)
    nt7_rev = leiaute.MetaLeiaute(nt=(2026, 7), rev=1, formato="pdf", **base)
    nt7_html = leiaute.MetaLeiaute(nt=(2026, 7), rev=0, formato="html", **base)
    nt8_pdf = leiaute.MetaLeiaute(nt=(2026, 8), rev=0, formato="pdf", **base)
    assert sorted([nt8_pdf, nt7_rev, nt7_html, nt7_pdf], key=leiaute.MetaLeiaute.chave) == [
        nt7_pdf,
        nt7_html,
        nt7_rev,
        nt8_pdf,
    ]


# --- extratores HTML (recortes reais) ---


def test_regras_html_com_eventos_dos_modais():
    _, regras = leiaute.extrair_regras_html(REGRAS_HTML)
    por_nome = {r.nome: r for r in regras}
    assert set(por_nome) == {
        "REGRA_ADMISSAO_VALIDA_DT_ADM",
        "REGRA_EXTEMP_REINTEGRACAO",
        "REGRA_VALIDA_EMPREGADOR",
    }
    adm = por_nome["REGRA_ADMISSAO_VALIDA_DT_ADM"]
    assert adm.eventos == ["S-2190", "S-2200", "S-8200"]
    # <br> vira quebra de linha: itens da regra ficam um por linha
    assert (
        adm.descricao.splitlines()[1]
        == "a) Não pode ser posterior a 30 (trinta) dias da data atual."
    )
    assert "vice-versa" in por_nome["REGRA_EXTEMP_REINTEGRACAO"].descricao


def test_tabelas_html_expande_rowspan_e_le_colunas():
    _, tabelas = leiaute.extrair_tabelas_html(TABELAS_HTML)
    assert [(t.numero, t.nome) for t in tabelas] == [
        ("01", "Categorias de Trabalhadores"),
        ("05", "Tipos de Inscrição"),
    ]
    t01, t05 = tabelas
    assert t01.colunas == ["GRUPO", "CÓDIGO", "DESCRIÇÃO", "INÍCIO", "TÉRMINO"]
    assert all(len(linha) == 5 for linha in t01.linhas)
    # GRUPO ocupa várias linhas (rowspan) no HTML: cada linha recebe o grupo
    assert t01.linhas[0][:2] == ["Empregado e Trabalhador Temporário", "101"]
    assert t01.linhas[1][0] == "Empregado e Trabalhador Temporário"
    assert t05.linhas == [
        ["1", "CNPJ"],
        ["2", "CPF"],
        ["3", "CAEPF (Cadastro de Atividade Econômica de Pessoa Física)"],
        ["4", "CNO (Cadastro Nacional de Obra)"],
        ["5", "CGC"],
        ["6", "CEI"],
    ]


# --- extratores PDF ---


def test_regras_pdf_tira_cabecalhos_e_junta_linhas():
    _, regras = leiaute.extrair_regras_pdf(REGRAS_PDF)
    por_nome = {r.nome: r for r in regras}
    # menção a outra regra no início da linha ("REGRA_X, que...") não abre uma regra nova
    assert list(por_nome) == ["REGRA_SO_NO_PDF", "REGRA_RETIFICA_VICE", "REGRA_VAZIA_NO_FIM"]
    so = por_nome["REGRA_SO_NO_PDF"].descricao
    assert so.startswith(
        "Regra que só existe no PDF: a data informada não pode ser posterior à data atual"
    )
    assert "REGRA_EVENTOS_EXTEMP, que trata" in so
    assert CABECALHO_REGRAS not in so and "1/3" not in so
    vice = por_nome["REGRA_RETIFICA_VICE"].descricao
    assert vice.splitlines() == [
        "Não é possível deslocar eventos de um período ao outro e vice-versa.",
        "a) Primeiro item.",
        "b) Segundo item.",
    ]
    assert por_nome["REGRA_VAZIA_NO_FIM"].descricao == "Última regra."
    assert all(r.eventos == [] for r in regras)  # o PDF não lista eventos


def test_tabelas_pdf_continua_entre_paginas():
    _, tabelas = leiaute.extrair_tabelas_pdf(TABELAS_PDF)
    por_numero = {t.numero: t for t in tabelas}
    assert list(por_numero) == ["05", "08", "09", "21"]
    # código com dígito verificador (Natureza Jurídica nos PDFs 2.x)
    assert por_numero["21"].linhas == [
        ["1", "Administração Pública"],
        ["101-5", "Órgão Público do Poder Executivo Federal"],
    ]
    assert por_numero["05"].linhas == [["1", "CNPJ"], ["2", "CPF"]]
    t08 = por_numero["08"]
    assert t08.nome == "Classificação Tributária"
    assert [linha[0] for linha in t08.linhas] == [
        "01",
        "02",
    ]  # a 02 está na página seguinte, sem título
    assert t08.linhas[0][1].endswith("tributação previdenciária substituída")
    assert CABECALHO_TABELAS not in t08.texto
    assert por_numero["09"].linhas == [["1", "Folha"]]


def test_extrair_completa_meta_pela_url():
    url = "https://x/a/Leiautes do eSocial v. S-1.3 - Anexo II - Regras (cons. até NT 08.2026).pdf"
    meta, regras = leiaute.extrair("regras", url, REGRAS_PDF)
    assert (meta.versao, meta.nt, meta.formato) == ("S-1.3", (2026, 8), "pdf")
    assert len(regras) == 3


def test_pdf_sem_regras_e_erro():
    with pytest.raises(leiaute.ErroLeiaute):
        leiaute.extrair_regras_pdf(_pdf([["Leiautes do eSocial"], ["Nada aqui"]]))


# --- ingestão, leitura e tools (Docker) ---

PostgresContainer = pytest.importorskip("testcontainers.community.postgres").PostgresContainer


def _docker_available() -> bool:
    try:
        import docker

        docker.from_env().ping()
        return True
    except Exception:
        return False


com_banco = [
    pytest.mark.skipif(not _docker_available(), reason="Docker não disponível"),
    pytest.mark.asyncio(loop_scope="module"),
]

SCHEMA = (Path(__file__).parent.parent / "db" / "schema.sql").read_text()
BASE = "https://www.gov.br/esocial/pt-br/documentacao-tecnica"
XSD = f"{BASE}/leiautes/esquemas-xsd-v-s-1-3-2025-11-24.zip"
PASTA_NT03 = (
    f"{BASE}/leiautes-esocial-versao-s-1-3-nt-03-2025"  # servida sem barra final, como no site
)
REGRAS_NT08_PDF = (
    f"{BASE}/manuais/Leiautes do eSocial v. S-1.3 - Anexo II - Regras (cons. até NT 08.2026).pdf"
)
QUEBRADO = (
    f"{BASE}/manuais/Leiautes do eSocial v. S-1.3 - Anexo I - Tabelas (cons. até NT 01.2024).pdf"
)


def _site() -> dict[str, tuple[str, bytes]]:
    html = (
        "<html><head><title>Documentação</title></head><body><div id='content'><h1>Doc</h1>"
        f'<a href="{XSD}">Esquemas XSD v. S-1.3 (produção em 24/11/2025, até NT 03/2025)</a>'
        f'<a href="{PASTA_NT03}">Leiautes do eSocial v. S-1.3 (até NT 03/2025)</a>'
        f'<a href="{REGRAS_NT08_PDF}">Anexo II - Regras (cons. até NT 08.2026)</a>'
        f'<a href="{QUEBRADO}">Anexo I - Tabelas (cons. até NT 01.2024)</a>'
        "</div></body></html>"
    )
    indice = (
        "<html><head><title>Leiautes S-1.3</title></head><body><div id='content'><h1>Leiautes</h1>"
        '<a href="regras.html">Regras</a> <a href="tabelas.html">Tabelas</a></div></body></html>'
    )
    return {
        BASE: ("text/html; charset=utf-8", html.encode()),
        XSD: ("application/zip", PACOTE),
        PASTA_NT03: ("text/html; charset=utf-8", indice.encode()),
        f"{PASTA_NT03}/regras.html": ("text/html; charset=utf-8", REGRAS_HTML),
        f"{PASTA_NT03}/tabelas.html": ("text/html; charset=utf-8", TABELAS_HTML),
        REGRAS_NT08_PDF: ("application/pdf", REGRAS_PDF),
        QUEBRADO: ("application/pdf", _pdf([["Leiautes do eSocial"], ["sem tabelas"]])),
    }


@pytest.fixture(scope="module")
def dsn():
    if not _docker_available():
        pytest.skip("Docker não disponível")
    container = PostgresContainer(
        image="pgvector/pgvector:pg16", username="t", password="t", dbname="t"
    )
    container.start()
    try:
        yield container.get_connection_url().replace("postgresql+psycopg2", "postgresql")
    finally:
        container.stop()


@pytest_asyncio.fixture(scope="module", loop_scope="module")
async def carregado(dsn, tmp_path_factory):
    pool = await asyncpg.create_pool(dsn, min_size=1, max_size=4)
    async with pool.acquire() as conn:
        await conn.execute("DROP SCHEMA public CASCADE; CREATE SCHEMA public;")
        await conn.execute(SCHEMA)
    originais = PastaOriginais(tmp_path_factory.mktemp("originais"))
    await varrer(pool, FakeFetcher(_site()), originais, sementes=(BASE,))
    await atualizar_esquemas(pool, originais)
    resumo = await atualizar_leiautes(pool, originais)
    yield pool, originais, resumo
    await pool.close()


@pytest_asyncio.fixture(loop_scope="module")
async def base(carregado) -> BaseLeiaute:
    return BaseLeiaute(carregado[0], BaseEsquemas(carregado[0]))


@pytest_asyncio.fixture(loop_scope="module")
async def cliente(carregado):
    pool = carregado[0]
    esquemas = BaseEsquemas(pool)
    leit = BaseLeiaute(pool, esquemas)
    server = FastMCP("teste")
    register_esquemas(server, lambda: esquemas, lambda: leit)
    register_leiaute(server, lambda: leit)
    async with Client(server) as c:
        yield c


async def _texto(cliente, tool: str, **args) -> str:
    resultado = await cliente.call_tool(tool, args)
    return resultado.content[0].text


class TestComBanco:
    pytestmark = com_banco

    async def test_ingestao_estrutura_os_anexos_e_registra_falha(self, carregado):
        pool, _, resumo = carregado
        assert resumo.documentos == 3  # regras.html, tabelas.html e o PDF de regras NT 08/2026
        assert resumo.regras == 3 + 3
        assert resumo.tabelas == 2
        assert list(resumo.erros) == [QUEBRADO]
        erro = await pool.fetchval("SELECT erro FROM leiaute_docs WHERE erro IS NOT NULL")
        assert "ErroLeiaute" in erro

    async def test_segunda_execucao_nao_refaz_nem_insiste_na_falha(self, carregado):
        pool, originais, _ = carregado
        resumo = await atualizar_leiautes(pool, originais)
        assert (resumo.documentos, resumo.erros) == (0, {})

    async def test_anexo_acompanha_a_nt_do_pacote_xsd(self, base):
        # pacote em produção hoje: S-1.3 até NT 03/2025 → o PDF NT 08/2026 é mais novo e não serve
        anexo, pacote = await base.anexo("regras")
        assert (pacote.versao_leiaute, pacote.nt) == ("S-1.3", "03/2025")
        assert (anexo.formato, anexo.nt) == ("html", (2025, 3))
        with pytest.raises(
            NaoEncontrado,
            match=r"REGRA_SO_NO_PDF não está no anexo de regras da versão S-1\.3 \(NT 03/2025\)",
        ):
            await base.regra("SO_NO_PDF")
        with pytest.raises(NaoEncontrado, match="Parecidas: REGRA_ADMISSAO_VALIDA_DT_ADM"):
            await base.regra("ADMISSAO")

    async def test_versao_sem_anexo_diz_quais_existem(self, base):
        with pytest.raises(NaoEncontrado, match=r"versão 2\.5\. Versões com anexo: S-1\.3"):
            await base.anexo("regras", versao="2.5")

    async def test_regra_soma_eventos_do_anexo_e_do_xsd(self, base):
        anexo, r = await base.regra("regra_valida_empregador")
        assert r.nome == "REGRA_VALIDA_EMPREGADOR"
        # o modal do HTML lista alguns eventos; os XSDs do pacote citam a regra em vários outros
        assert {"S-1000", "S-1200", "S-2200"} <= set(r.eventos)

    async def test_regras_do_evento_usam_o_xsd(self, base):
        _, regras = await base.regras(evento="S-2200")
        nomes = [r.nome for r in regras]
        assert "REGRA_ADMISSAO_VALIDA_DT_ADM" in nomes and "REGRA_VALIDA_EMPREGADOR" in nomes
        _, regras = await base.regras(busca="aprendiz")
        assert [r.nome for r in regras] == ["REGRA_ADMISSAO_VALIDA_DT_ADM"]

    async def test_tabela_por_numero_e_por_nome(self, base):
        _, [t] = await base.tabela("Tabela 1")
        assert t.nome == "Categorias de Trabalhadores"
        _, achadas = await base.tabela("inscrição")
        assert [x.numero for x in achadas] == ["05"]

    async def test_contexto_do_evento_deriva_relacoes_e_tabelas(self, base):
        ficha = await base.esquemas.evento("S-1200")
        ctx = await base.contexto(ficha)
        assert "S-1000" in ctx.usa and "tpInsc" in ctx.usa["S-1000"]
        assert ("01", "Categorias de Trabalhadores", ["codCateg"]) in ctx.tabelas
        assert any(n == "05" for n, _, _ in ctx.tabelas)
        s1000 = await base.contexto(await base.esquemas.evento("S-1000"))
        assert "S-1200" in s1000.usado_por

    async def test_tool_regra(self, cliente):
        texto = await _texto(cliente, "regra", nome="ADMISSAO_VALIDA_DT_ADM")
        assert "Anexo de regras · versão S-1.3 · NT 03/2025 · HTML" in texto
        assert "Eventos: S-2190, S-2200, S-8200" in texto
        lista = await _texto(cliente, "regra")
        assert "3 regras:" in lista and "REGRA_EXTEMP_REINTEGRACAO" in lista
        with pytest.raises(ToolError, match="não está no anexo"):
            await cliente.call_tool("regra", {"nome": "NAO_EXISTE_XYZ"})

    async def test_tool_tabela(self, cliente):
        lista = await _texto(cliente, "tabela")
        assert "Tabela 01 — Categorias de Trabalhadores" in lista
        texto = await _texto(cliente, "tabela", tabela="1", codigo="101")
        assert "1 linha com código 101" in texto
        assert "Empregado e Trabalhador Temporário | 101 | Empregado - Geral" in texto
        texto = await _texto(cliente, "tabela", tabela="05", busca="cadastro nacional")
        assert "4 | CNO (Cadastro Nacional de Obra)" in texto and "CNPJ" not in texto
        with pytest.raises(ToolError, match="Nenhuma tabela 'xyz'"):
            await cliente.call_tool("tabela", {"tabela": "xyz"})

    async def test_tool_evento_mostra_dependencias_e_tabelas(self, cliente):
        texto = await _texto(cliente, "evento", codigo="S-1200")
        assert "Depende de (campos validados contra outros eventos):" in texto
        assert "  S-1000: " in texto
        assert "Tabela 01 — Categorias de Trabalhadores: codCateg" in texto
        assert "→ regra(evento='S-1200')" in texto
