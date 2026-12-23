"""Camada estruturada dos XSDs (F3): varredura → atualizar_esquemas → BaseEsquemas e tools MCP.

Usa o pacote XSD real S-1.3 das fixtures, publicado duas vezes: o vigente e uma cópia
"programada" para o futuro com o S-1000 alterado (para testar escolha por data e dedupe).
Requer Docker; pula sozinho sem ele.
"""

from __future__ import annotations

import io
import zipfile
from datetime import date
from pathlib import Path

import asyncpg
import pytest
import pytest_asyncio
from fastmcp import Client, FastMCP
from fastmcp.exceptions import ToolError

from especialista_esocial.core.esquemas import BaseEsquemas, NaoEncontrado, normalizar_evento
from especialista_esocial.ingestao.esquemas import atualizar_esquemas
from especialista_esocial.ingestao.fetcher import FakeFetcher
from especialista_esocial.ingestao.originais import PastaOriginais
from especialista_esocial.ingestao.varredura import varrer
from especialista_esocial.tools.esquemas import register_esquemas

PostgresContainer = pytest.importorskip("testcontainers.community.postgres").PostgresContainer


def _docker_available() -> bool:
    try:
        import docker

        docker.from_env().ping()
        return True
    except Exception:
        return False


# um loop por módulo: a base carregada (pool asyncpg) é compartilhada entre os testes
pytestmark = [
    pytest.mark.skipif(not _docker_available(), reason="Docker não disponível"),
    pytest.mark.asyncio(loop_scope="module"),
]

SCHEMA = (Path(__file__).parent.parent / "db" / "schema.sql").read_text()
PACOTE = (
    Path(__file__).parent / "fixtures" / "govbr" / "2025-11-24_esquemas_xsd_v_s_01_03_00.zip"
).read_bytes()

BASE = "https://www.gov.br/esocial/pt-br/documentacao-tecnica"
ATUAL = f"{BASE}/leiautes/esquemas-xsd-v-s-1-3-2025-11-24.zip"
FUTURO = f"{BASE}/leiautes/esquemas-xsd-v-s-1-3-2099-01-18.zip"
DESC_NOVA = "S-1000 - Informações do Empregador (texto revisado)"


def _pacote_futuro() -> bytes:
    """Mesmo pacote, com a descrição do S-1000 trocada: só essa estrutura muda."""
    saida = io.BytesIO()
    with zipfile.ZipFile(io.BytesIO(PACOTE)) as z, zipfile.ZipFile(saida, "w") as novo:
        for nome in z.namelist():
            dados = z.read(nome)
            if nome == "evtInfoEmpregador.xsd":
                dados = dados.replace(
                    "S-1000 - Informações do Empregador/Contribuinte/Órgão Público".encode(),
                    DESC_NOVA.encode(),
                )
            novo.writestr(nome, dados)
    return saida.getvalue()


def _site(com_futuro: bool = True) -> dict[str, tuple[str, bytes]]:
    links = f'<a href="{ATUAL}">Esquemas XSD v. S-1.3 (produção em 24/11/2025, até NT 03/2025)</a>'
    if com_futuro:
        links += (
            f'<a href="{FUTURO}">Esquemas XSD v. S-1.3 (produção em 18/01/2099, até NT 01/2099)</a>'
        )
    html = f"<html><head><title>Documentação</title></head><body><div id='content'><h1>Doc</h1>{links}</div></body></html>"
    site = {BASE: ("text/html; charset=utf-8", html.encode()), ATUAL: ("application/zip", PACOTE)}
    if com_futuro:
        site[FUTURO] = ("application/zip", _pacote_futuro())
    return site


VALIDO = """<eSocial xmlns="http://www.esocial.gov.br/schema/evt/evtInfoEmpregador/v_S_01_03_00">
<evtInfoEmpregador Id="ID1123456780000002026122310000000001">
<ideEvento><tpAmb>2</tpAmb><procEmi>1</procEmi><verProc>1.0</verProc></ideEvento>
<ideEmpregador><tpInsc>1</tpInsc><nrInsc>12345678</nrInsc></ideEmpregador>
<infoEmpregador><exclusao><idePeriodo><iniValid>2026-01</iniValid></idePeriodo></exclusao></infoEmpregador>
</evtInfoEmpregador></eSocial>"""


@pytest.fixture(scope="module")
def dsn():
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
    """Base com os dois pacotes varridos e estruturados (feito uma vez por módulo)."""
    pool = await asyncpg.create_pool(dsn, min_size=1, max_size=4)
    async with pool.acquire() as conn:
        await conn.execute("DROP SCHEMA public CASCADE; CREATE SCHEMA public;")
        await conn.execute(SCHEMA)
    originais = PastaOriginais(tmp_path_factory.mktemp("originais"))
    await varrer(pool, FakeFetcher(_site()), originais, sementes=(BASE,))
    resumo = await atualizar_esquemas(pool, originais)
    yield pool, originais, resumo
    await pool.close()


@pytest_asyncio.fixture(loop_scope="module")
async def base(carregado) -> BaseEsquemas:
    return BaseEsquemas(carregado[0])


# --- ingestão ---


async def test_ingestao_estrutura_os_dois_pacotes_e_deduplica_arvores(carregado):
    pool, _, resumo = carregado
    assert resumo.erros == {}
    assert resumo.pacotes == 2
    assert resumo.eventos == 100  # 50 eventos em cada pacote
    assert resumo.estruturas_novas == 51  # 50 do primeiro + só o S-1000 alterado do segundo
    assert await pool.fetchval("SELECT count(*) FROM estruturas") == 51
    # tipos.xsd idêntico nos dois pacotes: guardado e estruturado uma vez
    assert await pool.fetchval("SELECT count(DISTINCT tipos_sha) FROM tipos_simples") == 1
    pacotes = await pool.fetch(
        "SELECT versao_leiaute, producao_em, nt_ano, nt_numero FROM pacotes_xsd ORDER BY producao_em"
    )
    assert [
        (p["versao_leiaute"], p["producao_em"], p["nt_ano"], p["nt_numero"]) for p in pacotes
    ] == [
        ("S-1.3", date(2025, 11, 24), 2025, 3),
        ("S-1.3", date(2099, 1, 18), 2099, 1),
    ]


async def test_segunda_execucao_nao_refaz_nada(carregado):
    pool, originais, _ = carregado
    antes = await pool.fetchval("SELECT count(*) FROM campos")
    resumo = await atualizar_esquemas(pool, originais)
    assert (resumo.pacotes, resumo.eventos, resumo.estruturas_novas) == (0, 0, 0)
    assert await pool.fetchval("SELECT count(*) FROM campos") == antes


async def test_nova_versao_do_zip_substitui_o_pacote(dsn, tmp_path):
    # banco próprio, para não mexer na base compartilhada pelos outros testes
    admin = await asyncpg.connect(dsn)
    await admin.execute("DROP DATABASE IF EXISTS republicacao")
    await admin.execute("CREATE DATABASE republicacao")
    await admin.close()
    pool = await asyncpg.create_pool(
        dsn.rsplit("/", 1)[0] + "/republicacao", min_size=1, max_size=2
    )
    try:
        async with pool.acquire() as conn:
            await conn.execute(SCHEMA)
        originais = PastaOriginais(tmp_path)
        await varrer(pool, FakeFetcher(_site(com_futuro=False)), originais, sementes=(BASE,))
        assert (await atualizar_esquemas(pool, originais)).pacotes == 1
        # o gov.br republica o mesmo ZIP com conteúdo novo
        site = _site(com_futuro=False)
        site[ATUAL] = ("application/zip", _pacote_futuro())
        await varrer(pool, FakeFetcher(site), originais, sementes=(BASE,))
        resumo = await atualizar_esquemas(pool, originais)
        assert (resumo.pacotes, resumo.estruturas_novas) == (1, 1)
        assert await pool.fetchval("SELECT count(*) FROM pacotes_xsd") == 1
        descricao = await BaseEsquemas(pool).evento("S-1000")
        assert descricao.descricao == "Informações do Empregador (texto revisado)"
    finally:
        await pool.close()


# --- leitura ---


async def test_normalizar_evento():
    assert normalizar_evento("s1200") == "S-1200"
    assert normalizar_evento(" S-2200 ") == "S-2200"
    assert normalizar_evento("1000") == "S-1000"


async def test_pacote_vigente_e_programado(base):
    hoje = await base.pacote()
    assert (hoje.producao_em, hoje.nt) == (date(2025, 11, 24), "03/2025")
    futuro = await base.pacote(data=date(2099, 2, 1))
    assert futuro.producao_em == date(2099, 1, 18)
    assert (await base.proximo(hoje)).producao_em == date(2099, 1, 18)
    assert await base.proximo(futuro) is None
    with pytest.raises(NaoEncontrado, match="S-1.3"):
        await base.pacote(versao="S-1.1")
    with pytest.raises(NaoEncontrado):
        await base.pacote(data=date(2020, 1, 1))


async def test_evento_traz_arvore_regras_e_proximo(base):
    f = await base.evento("s1200")
    assert f.evento == "S-1200"
    assert f.arquivo == "evtRemun.xsd"
    assert f.versoes == ["S-1.3"]
    assert f.proximo is not None
    caminhos = {c.caminho for c in f.campos}
    assert "evtRemun/ideEvento/indRetif" in caminhos
    assert "evtRemun/@Id" in caminhos
    ind = next(c for c in f.campos if c.nome == "indRetif")
    assert (ind.min_ocorr, ind.max_ocorr, ind.natureza) == (1, "1", "campo")
    assert [v for v, _ in ind.valores] == ["1", "2"]


async def test_evento_por_data_ve_a_alteracao_programada(base):
    assert (await base.evento("S-1000")).descricao.startswith("Informações do Empregador/")
    futuro = await base.evento("S-1000", data=date(2099, 6, 1))
    assert futuro.descricao == "Informações do Empregador (texto revisado)"


async def test_evento_inexistente(base):
    with pytest.raises(NaoEncontrado, match="S-9999"):
        await base.evento("S-9999")


async def test_campo_exato_e_sugestoes(base):
    _, campos = await base.campo("CPFTRAB")
    assert {c.nome for c in campos} == {"cpfTrab"}
    assert len({c.evento for c in campos}) > 10
    _, so_um = await base.campo("cpfTrab", evento="S-2200")
    assert {c.evento for c in so_um} == {"S-2200"}
    with pytest.raises(NaoEncontrado, match="cpfTrab"):
        await base.campo("cpfTra")


async def test_dominio_com_valores_e_uso(base):
    _, tipos = await base.dominio("indRetif")
    t = tipos[0]
    assert t.nome == "TS_indRetif"
    assert [v for v, _ in t.valores] == ["1", "2"]
    assert any("S-1200" in u for u in t.usado_em)
    with pytest.raises(NaoEncontrado, match="F4"):
        await base.dominio("tabela de rubricas inexistente")


# --- validação ---


async def test_validar_xml_valido_sem_assinatura(base):
    v = await base.validar(VALIDO)
    assert v.evento == "S-1000"
    assert not v.valido and v.falta_assinatura
    assert len(v.erros) == 1


async def test_validar_xml_com_campo_invalido(base):
    v = await base.validar(VALIDO.replace("<nrInsc>12345678<", "<nrInsc>12AB<"))
    assert not v.valido and not v.falta_assinatura
    erro = next(e for e in v.erros if "nrInsc" in e.mensagem)
    assert erro.caminho == "eSocial/evtInfoEmpregador/ideEmpregador/nrInsc"
    assert erro.linha == 4
    assert "{http" not in erro.mensagem


async def test_validar_xml_sem_namespace_exige_evento(base):
    sem_ns = VALIDO.replace(
        ' xmlns="http://www.esocial.gov.br/schema/evt/evtInfoEmpregador/v_S_01_03_00"', ""
    )
    with pytest.raises(NaoEncontrado, match="evento"):
        await base.validar(sem_ns)
    v = await base.validar(sem_ns, evento="S-1000")
    assert not v.valido  # sem namespace o XML não casa com o XSD, mas o erro é reportado


async def test_validar_xml_malformado(base):
    with pytest.raises(NaoEncontrado, match="malformado"):
        await base.validar("<eSocial><abc></eSocial>")


async def test_validar_xml_nao_resolve_entidades_externas(base, tmp_path):
    segredo = tmp_path / "segredo.txt"
    segredo.write_text("12345678")
    xxe = VALIDO.replace(
        "<eSocial", f'<!DOCTYPE eSocial [<!ENTITY x SYSTEM "file://{segredo}">]>\n<eSocial', 1
    )
    xxe = xxe.replace("<nrInsc>12345678<", "<nrInsc>&x;<")
    with pytest.raises(NaoEncontrado, match="DOCTYPE"):
        await base.validar(xxe)


# --- tools MCP ---


@pytest_asyncio.fixture(loop_scope="module")
async def cliente(base):
    server = FastMCP("teste")
    register_esquemas(server, lambda: base)
    async with Client(server) as client:
        yield client


async def test_tool_evento_lista_e_ficha(cliente):
    lista = (await cliente.call_tool("evento", {})).data
    assert "50 eventos" in lista and "S-1200 — " in lista and "NT 03/2025" in lista

    ficha = (await cliente.call_tool("evento", {"codigo": "1200"})).data
    assert ficha.startswith("S-1200 — ")
    assert "evtRemun.xsd" in ficha
    assert "Pacote programado para 18/01/2099" in ficha
    assert "indRetif [1] byte: 1=" in ficha
    assert "Regras do evento: " in ficha and "REGRA_" not in ficha  # a lista fica em regra(evento=...)
    assert ".*[^\\s].*" not in ficha  # o padrão "não vazio" não informa nada

    grupo = (await cliente.call_tool("evento", {"codigo": "S-1200", "grupo": "ideEvento"})).data
    assert "evtRemun/ideEvento/indRetif [1] (campo)" in grupo
    assert "Descrição:" in grupo


async def test_tool_evento_erros_viram_tool_error(cliente):
    with pytest.raises(ToolError, match="S-9999"):
        await cliente.call_tool("evento", {"codigo": "S-9999"})
    with pytest.raises(ToolError, match="Grupos:"):
        await cliente.call_tool("evento", {"codigo": "S-1200", "grupo": "naoExiste"})
    with pytest.raises(ToolError, match="AAAA-MM-DD"):
        await cliente.call_tool("evento", {"codigo": "S-1200", "data": "18/01/2099"})


async def test_tool_campo_e_dominio(cliente):
    campo = (await cliente.call_tool("campo", {"nome": "indRetif", "evento": "S-1200"})).data
    assert "[S-1200] evtRemun/ideEvento/indRetif [1]" in campo
    assert "Valores: 1 = " in campo

    dominio = (await cliente.call_tool("dominio", {"nome": "TS_indRetif"})).data
    assert "TS_indRetif" in dominio and "Usado em:" in dominio


async def test_tool_validar_xml(cliente):
    ok = (await cliente.call_tool("validar_xml", {"xml": VALIDO})).data
    assert ok.startswith("✅ Estrutura válida: S-1000")
    assert "assinatura digital" in ok

    ruim = (
        await cliente.call_tool(
            "validar_xml", {"xml": VALIDO.replace("<procEmi>1<", "<procEmi>0<")}
        )
    ).data
    assert ruim.startswith("❌ XML inválido")
    assert "linha 3, eSocial/evtInfoEmpregador/ideEvento/procEmi:" in ruim
