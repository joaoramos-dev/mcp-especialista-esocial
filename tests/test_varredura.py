"""Varredura de ponta a ponta: fetcher em memória (fixtures reais do gov.br) + Postgres real.

Cobre o ciclo da docs/arquitetura.md (Q5/Q10): primeira carga, varredura sem mudança,
arquivo alterado, documento retirado e reaparecido, falha temporária e semente fora do ar.
Requer Docker; pula sozinho sem ele.
"""

from __future__ import annotations

import io
import zipfile
from pathlib import Path

import asyncpg
import pytest

from especialista_esocial.ingestao.fetcher import FakeFetcher
from especialista_esocial.ingestao.originais import PastaOriginais
from especialista_esocial.ingestao.varredura import varrer

PostgresContainer = pytest.importorskip("testcontainers.community.postgres").PostgresContainer


def _docker_available() -> bool:
    try:
        import docker

        docker.from_env().ping()
        return True
    except Exception:
        return False


pytestmark = pytest.mark.skipif(not _docker_available(), reason="Docker não disponível")

SCHEMA = (Path(__file__).parent.parent / "db" / "schema.sql").read_text()
FIX = Path(__file__).parent / "fixtures" / "govbr"

BASE = "https://www.gov.br/esocial/pt-br/documentacao-tecnica"
PDF = f"{BASE}/manuais/nota-orientativa-s-1-3-03-2025.pdf"
ZIP = f"{BASE}/manuais/pacote-de-comunicacao-esocial-v1-6.zip"
CSV = f"{BASE}/manuais/entes-federados-responsaveis.csv"
LEIAUTE = f"{BASE}/leiautes-esocial-versao-s-1-3-nt-08-2026"
SUB = f"{BASE}/manuais"

HTML = "text/html; charset=utf-8"


def _pagina(titulo: str, corpo: str, ruido: str = "") -> bytes:
    return (
        f"<html><head><title>{titulo} — eSocial</title><script>{ruido}</script></head>"
        f"<body><nav><a href='/esocial/pt-br'>Início</a></nav>"
        f"<div id='content'><h1>{titulo}</h1>{corpo}</div></body></html>"
    ).encode()


def _site(**trocas: tuple[str, bytes] | None) -> dict[str, tuple[str, bytes]]:
    """Site mínimo: semente → subpágina, PDF, ZIP, CSV, leiaute; links fora do escopo são ignorados."""
    corpo = f"""
        <p>Documentação técnica do eSocial.</p>
        <a href="{SUB}/">Manuais</a>
        <a href="http://www.gov.br/esocial/pt-br/documentacao-tecnica/leiautes-esocial-versao-s-1-3-nt-08-2026/index.html">
            Leiautes NT 08/2026</a>
        <a href="/esocial/pt-br/noticias/qualquer">Notícia</a>
        <a href="https://www.receita.fazenda.gov.br/x.pdf">Externo</a>
        <a href="{BASE}/@@search?q=x">Busca</a>
    """
    sub = f"""
        <p>Manuais e notas orientativas.</p>
        <a href="{PDF}">Nota Orientativa S-1.3 03/2025</a>
        <a href="{ZIP}/">Pacote de Comunicação v1.6</a>
        <a href="{CSV}">Entes federados</a>
    """
    site = {
        BASE: (HTML, _pagina("Documentação Técnica", corpo)),
        SUB: (HTML, _pagina("Manuais", sub)),
        PDF: ("application/pdf", (FIX / "nota-orientativa-s-1-3-03-2025.pdf").read_bytes()),
        f"{PDF}/view": (HTML, (FIX / "nota-orientativa-s-1-3-03-2025.view.html").read_bytes()),
        ZIP: ("application/zip", (FIX / "pacote-de-comunicacao-esocial-v1-6.zip").read_bytes()),
        CSV: ("text/csv", (FIX / "entes-federados-responsaveis.csv").read_bytes()),
        LEIAUTE: (HTML, (FIX / "leiaute-s-1-3-nt-08-2026.trecho.html").read_bytes()),
    }
    for chave, valor in trocas.items():
        url = {"base": BASE, "sub": SUB, "pdf": PDF, "zip": ZIP, "csv": CSV}[chave]
        if valor is None:
            site.pop(url)
        else:
            site[url] = valor
    return site


@pytest.fixture(scope="module")
def dsn():
    container = PostgresContainer(image="pgvector/pgvector:pg16", username="t", password="t", dbname="t")
    container.start()
    try:
        yield container.get_connection_url().replace("postgresql+psycopg2", "postgresql")
    finally:
        container.stop()


@pytest.fixture
async def pool(dsn):
    pool = await asyncpg.create_pool(dsn, min_size=1, max_size=4)
    async with pool.acquire() as conn:
        await conn.execute("DROP SCHEMA public CASCADE; CREATE SCHEMA public;")
        await conn.execute(SCHEMA)
    yield pool
    await pool.close()


@pytest.fixture
def originais(tmp_path):
    return PastaOriginais(tmp_path / "originais")


async def _varrer(pool, originais, site, falhas=None):
    fetcher = FakeFetcher(site, falhas=falhas)
    relatorio = await varrer(pool, fetcher, originais, sementes=(BASE,))
    return relatorio, fetcher


async def test_primeira_varredura_captura_tudo_no_escopo(pool, originais):
    rel, fetcher = await _varrer(pool, originais, _site())

    assert rel.status == "concluida"
    assert not rel.falhas
    assert {BASE, SUB, PDF, ZIP, CSV, LEIAUTE} <= set(rel.novos)
    # itens do ZIP viram documentos ligados ao ZIP, com nome decodificado de cp437/cp850
    itens_zip = [u for u in rel.novos if u.startswith(f"{ZIP}!/")]
    assert len(itens_zip) == 21
    assert any("Pacote de Comunicação eSocial v1.6/WSDL/" in u for u in itens_zip)

    # fora do escopo nunca é buscado; URLs normalizadas (https, sem /index.html, sem barra final)
    assert not any("noticias" in u or "receita" in u or "@@" in u for u in fetcher.chamadas)
    assert f"{ZIP}/" not in fetcher.chamadas

    fontes = {r["url"]: r for r in await pool.fetch("SELECT * FROM fontes")}
    assert fontes[PDF]["tipo_doc"] == "nota_orientativa"
    assert fontes[PDF]["titulo"] == "Nota Orientativa S-1.3 03/2025"  # texto do link
    assert fontes[LEIAUTE]["tipo_doc"] == "leiaute"
    filho = next(u for u in itens_zip if u.endswith(".wsdl"))
    assert fontes[filho]["origem_id"] == fontes[ZIP]["id"]
    assert fontes[filho]["tipo_doc"] == "pacote_comunicacao"

    versao_pdf = await pool.fetchrow(
        "SELECT v.* FROM documentos_versao v JOIN fontes f ON f.id = v.fonte_id WHERE f.url = $1", PDF
    )
    assert versao_pdf["vigente"] and versao_pdf["status_extracao"] == "ok"
    assert versao_pdf["publicado_em"] == "Atualizado em 30/01/2025 16h14"
    assert originais.ler(versao_pdf["caminho_original"]) == _site()[PDF][1]

    # trechos pesquisáveis em português
    achados = await pool.fetch(
        "SELECT secao FROM trechos WHERE tsv @@ plainto_tsquery('portuguese', 'evtInfoEmpregador')"
    )
    assert achados
    relatorio = await pool.fetchrow("SELECT * FROM varreduras WHERE id = $1", rel.varredura_id)
    assert relatorio["status"] == "concluida" and relatorio["novos"] == len(rel.novos)


async def test_segunda_varredura_sem_mudanca_nao_grava_nada(pool, originais):
    await _varrer(pool, originais, _site())
    versoes_antes = await pool.fetchval("SELECT COUNT(*) FROM documentos_versao")

    # mesmo conteúdo, mas o HTML do Plone traz ruído diferente a cada acesso
    site = _site(base=(HTML, _site()[BASE][1].replace(b"<script></script>", b"<script>token=987</script>")))
    rel, _ = await _varrer(pool, originais, site)

    assert rel.novos == [] and rel.alterados == [] and rel.retirados == []
    assert rel.inalterados >= 6
    assert await pool.fetchval("SELECT COUNT(*) FROM documentos_versao") == versoes_antes


async def test_arquivo_alterado_vira_nova_versao_e_mantem_a_antiga(pool, originais):
    await _varrer(pool, originais, _site())
    novo_csv = b"CNPJ;UF;ENTE FEDERATIVO\n123;DF;Distrito Federal\n"
    rel, _ = await _varrer(pool, originais, _site(csv=("text/csv", novo_csv)))

    assert rel.alterados == [CSV]
    versoes = await pool.fetch(
        """SELECT v.vigente, v.tamanho FROM documentos_versao v JOIN fontes f ON f.id = v.fonte_id
           WHERE f.url = $1 ORDER BY v.id""",
        CSV,
    )
    assert [v["vigente"] for v in versoes] == [False, True]
    assert versoes[1]["tamanho"] == len(novo_csv)
    assert await pool.fetchval(
        "SELECT COUNT(*) FROM trechos WHERE texto LIKE '%Distrito Federal%'"
    ) == 1


async def test_documento_que_some_e_retirado_e_pode_voltar(pool, originais):
    await _varrer(pool, originais, _site())

    rel, _ = await _varrer(pool, originais, _site(csv=None))
    assert rel.retirados == [CSV]
    assert await pool.fetchval("SELECT status FROM fontes WHERE url = $1", CSV) == "retirado"
    # versões nunca são apagadas
    assert await pool.fetchval(
        "SELECT COUNT(*) FROM documentos_versao v JOIN fontes f ON f.id = v.fonte_id WHERE f.url = $1", CSV
    ) == 1

    rel, _ = await _varrer(pool, originais, _site())
    assert CSV in rel.novos
    assert await pool.fetchval("SELECT status FROM fontes WHERE url = $1", CSV) == "ativo"


def _zip(itens: dict[str, bytes]) -> tuple[str, bytes]:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        for nome, dados in itens.items():
            z.writestr(nome, dados)
    return ("application/zip", buf.getvalue())


async def test_item_removido_de_zip_alterado_e_retirado(pool, originais):
    xsd = b'<xs:schema xmlns:xs="http://www.w3.org/2001/XMLSchema"><xs:element name="evtX"/></xs:schema>'
    itens = {"xsd/a.xsd": xsd, "xsd/b.xsd": xsd.replace(b"evtX", b"evtY"), "leia.txt": b"leia-me"}
    await _varrer(pool, originais, _site(zip=_zip(itens)))

    del itens["leia.txt"]
    rel, _ = await _varrer(pool, originais, _site(zip=_zip(itens)))

    assert rel.alterados == [ZIP]
    assert rel.novos == []  # itens que ficaram não mudaram
    assert rel.retirados == [f"{ZIP}!/leia.txt"]


async def test_falha_temporaria_nao_retira_documento(pool, originais):
    await _varrer(pool, originais, _site())

    rel, _ = await _varrer(pool, originais, _site(), falhas={ZIP})
    assert ZIP in rel.falhas
    assert rel.retirados == []  # nem o ZIP nem seus itens
    assert await pool.fetchval("SELECT COUNT(*) FROM fontes WHERE status = 'retirado'") == 0


async def test_semente_fora_do_ar_suspende_retirada(pool, originais):
    await _varrer(pool, originais, _site())

    rel, _ = await _varrer(pool, originais, _site(base=None))
    assert rel.retirada_suspensa
    assert rel.retirados == []
    assert await pool.fetchval("SELECT COUNT(*) FROM fontes WHERE status = 'retirado'") == 0


async def test_ponta_a_ponta_varredura_e_tools_mcp(pool, originais):
    """Varre as fixtures e consulta pelas tools MCP, como um cliente faria."""
    from fastmcp import Client, FastMCP

    from especialista_esocial.core.documentos import BaseDocumentos
    from especialista_esocial.tools.documentacao import register_documentacao

    await _varrer(pool, originais, _site())
    server = FastMCP("teste")
    base = BaseDocumentos(pool)
    register_documentacao(server, lambda: base)

    async with Client(server) as client:
        busca = (await client.call_tool("buscar", {"consulta": "evtInfoEmpregador", "tipo_doc": "leiaute"})).data
        assert "Leiautes NT 08/2026 (leiaute)" in busca
        fonte_id = int(busca.split("\n[", 1)[1].split("]", 1)[0])

        doc = (await client.call_tool("documento", {"id": fonte_id, "secao": "S-1005"})).data
        assert "## S-1005" in doc
        assert "Grupo | Grupo Pai" in doc

        zip_id = await pool.fetchval("SELECT id FROM fontes WHERE url = $1", ZIP)
        doc_zip = (await client.call_tool("documento", {"id": zip_id})).data
        assert "21 itens no arquivo" in doc_zip

        status = (await client.call_tool("status_base", {})).data
        assert "concluida" in status and "pacote_comunicacao" in status


async def test_buscar_agrupa_trechos_identicos_de_copias(pool):
    """O mesmo arquivo em vários ZIPs datados vira um resultado só, com a contagem de cópias."""
    from especialista_esocial.core.documentos import BaseDocumentos

    for i, data in enumerate(["2026-11-23", "2027-01-18"], start=1):
        await pool.execute(
            "INSERT INTO fontes (id, url, tipo_doc) VALUES ($1, $2, 'xsd')",
            i,
            f"{BASE}/manuais/{data}_esquemas.zip!/tipos.xsd",
        )
        await pool.execute(
            "INSERT INTO documentos_versao (id, fonte_id, sha256, tamanho, status_extracao) VALUES ($1, $1, $2, 1, 'ok')",
            i,
            str(i) * 64,
        )
        await pool.execute(
            "INSERT INTO trechos (versao_id, ordem, secao, texto) VALUES ($1, 0, 'schema', 'element indRetif (TS_indRetif)')",
            i,
        )

    achados = (await BaseDocumentos(pool).buscar("indRetif")).achados
    assert len(achados) == 1
    assert achados[0].copias == 2
    assert "2027-01-18" in achados[0].url  # a cópia mais recente


async def test_arquivo_inalterado_nao_e_extraido_de_novo(pool, originais, monkeypatch):
    """Varredura diária barata: arquivo com o mesmo hash não passa pela extração."""
    from especialista_esocial.ingestao import varredura as modulo

    await _varrer(pool, originais, _site())
    extraidos: list[str] = []
    original = modulo.extrair
    monkeypatch.setattr(modulo, "extrair", lambda url, ct, c: extraidos.append(url) or original(url, ct, c))

    rel, _ = await _varrer(pool, originais, _site())
    assert rel.novos == [] and rel.alterados == []
    assert PDF not in extraidos and ZIP not in extraidos and CSV not in extraidos
    assert BASE in extraidos  # páginas são extraídas para calcular o hash do texto


async def test_extracao_que_falhou_e_reprocessada_na_proxima_varredura(pool, originais, monkeypatch):
    """Corrigido o extrator, o mesmo arquivo (mesmo hash) é extraído de novo."""
    from especialista_esocial.ingestao import varredura as modulo
    from especialista_esocial.ingestao.extracao import Extraido

    original = modulo.extrair
    monkeypatch.setattr(
        modulo, "extrair", lambda url, ct, c: Extraido(status="erro", erro="bug") if url == CSV else original(url, ct, c)
    )
    await _varrer(pool, originais, _site())
    monkeypatch.setattr(modulo, "extrair", original)

    rel, _ = await _varrer(pool, originais, _site())
    assert rel.reprocessados == [CSV]
    assert rel.novos == [] and rel.alterados == []
    versoes = await pool.fetch(
        "SELECT v.status_extracao, v.erro FROM documentos_versao v JOIN fontes f ON f.id = v.fonte_id WHERE f.url = $1",
        CSV,
    )
    assert [(v["status_extracao"], v["erro"]) for v in versoes] == [("ok", None)]
    assert await pool.fetchval("SELECT COUNT(*) FROM trechos WHERE texto LIKE '%Acrelândia%'") == 1


MOS = f"{SUB}/mos-manual-de-orientacao-esocial-v2.2"
RAR = f"{SUB}/leiautes-do-esocial-s-1-0.rar"
REGRAS_S10 = f"{RAR}!/Leiautes do eSocial S-1.0 - Anexo II - Regras de Validação.pdf"


def _site_antigo() -> dict[str, tuple[str, bytes]]:
    """Os documentos mais antigos: PDF com URL terminada em "v2.2" e leiautes em RAR."""
    site = _site()
    site[SUB] = (HTML, _pagina("Manuais", f'<a href="{MOS}">MOS v2.2</a><a href="{RAR}">Leiautes S-1.0</a>'))
    site[MOS] = ("application/pdf", (FIX / "mos-manual-de-orientacao-esocial-v2.2.recorte.pdf").read_bytes())
    site[RAR] = ("application/x-rar", (FIX / "leiautes-do-esocial-s-1-0.recorte.rar").read_bytes())
    return site


async def _extracoes(pool) -> dict[str, str]:
    linhas = await pool.fetch(
        "SELECT f.url, v.status_extracao FROM documentos_versao v JOIN fontes f ON f.id = v.fonte_id"
    )
    return {linha["url"]: linha["status_extracao"] for linha in linhas}


async def test_pdf_sem_extensao_e_itens_de_rar_sao_lidos(pool, originais):
    await _varrer(pool, originais, _site_antigo())
    extracoes = await _extracoes(pool)
    assert extracoes[MOS] == "ok"
    assert extracoes[RAR] == "ok"
    assert extracoes[REGRAS_S10] == "ok"
    assert await pool.fetchval("SELECT origem_id FROM fontes WHERE url = $1", REGRAS_S10) == await pool.fetchval(
        "SELECT id FROM fontes WHERE url = $1", RAR
    )


async def test_arquivo_que_ganhou_extrator_e_reprocessado(pool, originais, monkeypatch):
    """Base que já tinha o RAR como `nao_suportado`: a próxima varredura lê o arquivo guardado."""
    from especialista_esocial.ingestao import varredura as modulo
    from especialista_esocial.ingestao.extracao import Extraido

    original = modulo.extrair
    monkeypatch.setattr(
        modulo, "extrair", lambda url, ct, c: Extraido(status="nao_suportado") if url == RAR else original(url, ct, c)
    )
    await _varrer(pool, originais, _site_antigo())
    assert (await _extracoes(pool))[RAR] == "nao_suportado"
    monkeypatch.setattr(modulo, "extrair", original)

    rel, _ = await _varrer(pool, originais, _site_antigo())
    assert rel.reprocessados == [RAR]
    assert rel.novos == [REGRAS_S10]
    extracoes = await _extracoes(pool)
    assert extracoes[RAR] == "ok" and extracoes[REGRAS_S10] == "ok"


async def test_formato_sem_extrator_nao_e_reprocessado_todo_dia(pool, originais):
    doc = f"{SUB}/aviso-de-ferias.odt"
    site = _site()
    site[SUB] = (HTML, _pagina("Manuais", f'<a href="{doc}">Aviso de férias</a>'))
    site[doc] = ("application/vnd.oasis.opendocument.text", b"PK\x03\x04 modelo")
    await _varrer(pool, originais, site)
    rel, _ = await _varrer(pool, originais, site)
    assert rel.reprocessados == [] and rel.novos == []


async def test_varredura_parcial_nao_retira_o_resto(pool, originais):
    await _varrer(pool, originais, _site())
    rel = await varrer(pool, FakeFetcher(_site()), originais, sementes=(SUB,), retirar=False)
    assert rel.retirados == [] and rel.retirada_suspensa == "varredura parcial"
    assert await pool.fetchval("SELECT COUNT(*) FROM fontes WHERE status = 'retirado'") == 0


async def test_link_com_ancora_nao_vira_titulo(pool, originais):
    # no índice do leiaute, `regras.html#REGRA_X` é uma referência; o nome vem do link sem âncora
    site = _site(
        sub=(HTML, _pagina("Manuais", f'<a href="{PDF}#pagina-3">Ver página 3</a> <a href="{PDF}">Nota Orientativa</a>'))
    )
    await _varrer(pool, originais, site)
    assert await pool.fetchval("SELECT titulo FROM fontes WHERE url = $1", PDF) == "Nota Orientativa"


async def test_regra_nova_de_classificacao_vale_para_o_que_ja_esta_na_base(pool, originais, monkeypatch):
    """Arquivo inalterado não é gravado de novo, mas o tipo segue a regra atual."""
    from especialista_esocial.ingestao import escopo

    original = escopo.classificar
    monkeypatch.setattr(escopo, "classificar", lambda url, titulo="": "antigo")
    await _varrer(pool, originais, _site())
    assert await pool.fetchval("SELECT COUNT(*) FROM fontes WHERE tipo_doc <> 'antigo'") == 0
    monkeypatch.setattr(escopo, "classificar", original)

    rel, _ = await _varrer(pool, originais, _site())
    assert rel.novos == [] and rel.alterados == []
    assert rel.reclassificados == await pool.fetchval("SELECT COUNT(*) FROM fontes")
    assert await pool.fetchval("SELECT tipo_doc FROM fontes WHERE url = $1", PDF) == "nota_orientativa"
    rel, _ = await _varrer(pool, originais, _site())
    assert rel.reclassificados == 0


async def test_link_generico_nao_vira_titulo(pool, originais):
    site = _site(sub=(HTML, _pagina("Manuais", f'<a href="{PDF}">aqui</a> <a href="{PDF}">- Nota Orientativa 03/2025</a>')))
    await _varrer(pool, originais, site)
    assert await pool.fetchval("SELECT titulo FROM fontes WHERE url = $1", PDF) == "Nota Orientativa 03/2025"


async def test_titulo_ruim_gravado_antes_e_corrigido_sem_mudar_o_conteudo(pool, originais):
    """Página real do gov.br: o botão do menu (`href="#"`) chegou a virar título numa versão antiga."""
    site = _site(base=(HTML, (FIX / "documentacao-tecnica.html").read_bytes()))
    await _varrer(pool, originais, site)
    certo = await pool.fetchval("SELECT titulo FROM fontes WHERE url = $1", BASE)
    assert certo and "menu" not in certo
    await pool.execute(
        "UPDATE fontes SET titulo = 'Abrir menu principal de navegação' WHERE url = $1", BASE
    )
    await pool.execute("UPDATE fontes SET titulo = '7' WHERE url = $1", CSV)

    rel, _ = await _varrer(pool, originais, site)
    assert rel.alterados == []
    assert await pool.fetchval("SELECT titulo FROM fontes WHERE url = $1", BASE) == certo
    assert await pool.fetchval("SELECT titulo FROM fontes WHERE url = $1", CSV) != "7"
