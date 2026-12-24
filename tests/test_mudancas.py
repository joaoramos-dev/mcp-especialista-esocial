"""Mudanças (F5): agenda da ingestão, diff da norma entre pacotes e mudanças no site.

O diff usa o pacote XSD real S-1.3 e uma cópia "programada" (NT 01/2099) com alterações
conhecidas no S-1000, mais os recortes reais dos anexos (regras e tabelas) e uma cópia alterada
deles para a NT 01/2099. Requer Docker para a parte com banco (pula sozinha sem ele).
"""

from __future__ import annotations

import io
import zipfile
from datetime import UTC, date, datetime, time
from pathlib import Path
from zoneinfo import ZoneInfo

import asyncpg
import pytest
import pytest_asyncio
from bs4 import BeautifulSoup
from fastmcp import Client, FastMCP
from fastmcp.exceptions import ToolError

from especialista_esocial.core.esquemas import BaseEsquemas, NaoEncontrado
from especialista_esocial.core.leiaute import BaseLeiaute
from especialista_esocial.core.mudancas import BaseMudancas
from especialista_esocial.ingestao.agenda import (
    encerrar_interrompidas,
    ler_horario,
    perdeu_execucao,
    proxima_execucao,
    trava,
)
from especialista_esocial.ingestao.esquemas import atualizar_esquemas
from especialista_esocial.ingestao.fetcher import FakeFetcher
from especialista_esocial.ingestao.leiautes import atualizar_leiautes
from especialista_esocial.ingestao.originais import PastaOriginais
from especialista_esocial.ingestao.varredura import varrer
from especialista_esocial.tools.mudancas import register_mudancas

FIX = Path(__file__).parent / "fixtures" / "govbr"
PACOTE = (FIX / "2025-11-24_esquemas_xsd_v_s_01_03_00.zip").read_bytes()
REGRAS = (FIX / "leiaute-s-1-3-nt-08-2026.regras.trecho.html").read_bytes()
TABELAS = (FIX / "leiaute-s-1-3-nt-08-2026.tabelas.trecho.html").read_bytes()
SP = ZoneInfo("America/Sao_Paulo")


# --- agenda ---


def test_proxima_execucao_hoje_ou_amanha():
    horario = time(3, 0)
    # 02:00 em São Paulo (05:00 UTC): roda hoje às 03:00
    antes = datetime(2026, 12, 23, 5, 0, tzinfo=UTC)
    assert proxima_execucao(antes, horario, SP) == datetime(2026, 12, 23, 3, 0, tzinfo=SP)
    # exatamente 03:00: a de hoje já foi, próxima é amanhã
    na_hora = datetime(2026, 12, 23, 6, 0, tzinfo=UTC)
    assert proxima_execucao(na_hora, horario, SP) == datetime(2026, 12, 24, 3, 0, tzinfo=SP)


def test_ingestao_perdida_roda_ao_voltar():
    horario = time(3, 0)
    agora = datetime(2026, 12, 23, 14, 0, tzinfo=SP)  # 14:00, o das 03:00 de hoje já passou
    assert perdeu_execucao(None, agora, horario, SP)  # base nova: roda já
    # PC desligado de madrugada: a última foi ontem às 03:00
    assert perdeu_execucao(datetime(2026, 12, 22, 3, 0, tzinfo=SP), agora, horario, SP)
    # a de hoje rodou (ou começou e foi interrompida): espera a de amanhã
    assert not perdeu_execucao(datetime(2026, 12, 23, 3, 0, tzinfo=SP), agora, horario, SP)
    # 02:00, antes do horário de hoje: vale o de ontem
    madrugada = datetime(2026, 12, 23, 2, 0, tzinfo=SP)
    assert not perdeu_execucao(datetime(2026, 12, 22, 3, 5, tzinfo=SP), madrugada, horario, SP)
    assert perdeu_execucao(datetime(2026, 12, 21, 3, 5, tzinfo=SP), madrugada, horario, SP)


def test_ler_horario():
    assert ler_horario("03:30") == time(3, 30)
    for ruim in ("25:00", "3h", ""):
        with pytest.raises(ValueError, match="HH:MM"):
            ler_horario(ruim)


# --- base com dois pacotes e dois conjuntos de anexos ---

PostgresContainer = pytest.importorskip("testcontainers.community.postgres").PostgresContainer


def _docker_available() -> bool:
    try:
        import docker

        docker.from_env().ping()
        return True
    except Exception:
        return False


_sem_docker = pytest.mark.skipif(not _docker_available(), reason="Docker não disponível")


def requer_docker(teste):
    """Teste assíncrono com a base do módulo (um loop por módulo, como os fixtures)."""
    return _sem_docker(pytest.mark.asyncio(loop_scope="module")(teste))

SCHEMA = (Path(__file__).parent.parent / "db" / "schema.sql").read_text()
BASE = "https://www.gov.br/esocial/pt-br/documentacao-tecnica"
XSD_ATUAL = f"{BASE}/leiautes/esquemas-xsd-v-s-1-3-2025-11-24.zip"
XSD_FUTURO = f"{BASE}/leiautes/esquemas-xsd-v-s-1-3-2099-01-18.zip"
PASTA_ATUAL = f"{BASE}/leiautes-esocial-versao-s-1-3-nt-03-2025"
PASTA_FUTURA = f"{BASE}/leiautes-esocial-versao-s-1-3-nt-01-2099"
DESC_NOVA = "S-1000 - Informações do Empregador (texto revisado)"


def _pacote_futuro() -> bytes:
    """S-1000 com: descrição nova, indPorte obrigatório e com valor 'N', cnpjEFR renomeado."""
    saida = io.BytesIO()
    with zipfile.ZipFile(io.BytesIO(PACOTE)) as z, zipfile.ZipFile(saida, "w") as novo:
        for nome in z.namelist():
            dados = z.read(nome)
            if nome == "evtInfoEmpregador.xsd":
                texto = dados.decode()
                texto = texto.replace(
                    "S-1000 - Informações do Empregador/Contribuinte/Órgão Público", DESC_NOVA
                )
                texto = texto.replace('<xs:element name="indPorte" minOccurs="0">', '<xs:element name="indPorte">')
                # valor "N" logo depois do único valor ("S") do indPorte
                inicio = texto.index('<xs:element name="indPorte">')
                fim = texto.index("</xs:enumeration>", inicio) + len("</xs:enumeration>")
                texto = (
                    texto[:fim]
                    + '<xs:enumeration value="N"><xs:annotation><xs:documentation>Não</xs:documentation>'
                    "</xs:annotation></xs:enumeration>"
                    + texto[fim:]
                )
                texto = texto.replace('name="cnpjEFR"', 'name="cnpjEnteFed"')
                dados = texto.encode()
            novo.writestr(nome, dados)
    return saida.getvalue()


def _regras_futuras() -> bytes:
    """Sem REGRA_EXTEMP_REINTEGRACAO e com o prazo da REGRA_ADMISSAO_VALIDA_DT_ADM alterado."""
    s = BeautifulSoup(REGRAS.decode(), "html.parser")
    s.find("td", id="REGRA_EXTEMP_REINTEGRACAO").find_parent("tr").decompose()
    s.find("div", id="r_REGRA_EXTEMP_REINTEGRACAO").decompose()
    texto = s.find("td", id="REGRA_ADMISSAO_VALIDA_DT_ADM").find_next_sibling("td")
    for br_texto in texto.find_all(string=True):
        if "30 (trinta) dias da data atual" in br_texto:
            br_texto.replace_with(br_texto.replace("30 (trinta)", "60 (sessenta)"))
            break
    return str(s).encode()


def _tabelas_futuras() -> bytes:
    """Tabela 05 com o código 7 novo e o texto do 5 alterado."""
    s = BeautifulSoup(TABELAS.decode(), "html.parser")
    corpo = s.find("table", id="05").find("tbody")
    for tr in corpo.find_all("tr"):
        if tr.find("td").get_text(strip=True) == "5":
            tr.find_all("td")[1].string = "CGC (extinto)"
    novo = s.new_tag("tr")
    for texto in ("7", "NIT"):
        td = s.new_tag("td")
        td.string = texto
        novo.append(td)
    corpo.append(novo)
    return str(s).encode()


def _site() -> dict[str, tuple[str, bytes]]:
    html = (
        "<html><head><title>Documentação</title></head><body><div id='content'><h1>Doc</h1>"
        f'<a href="{XSD_ATUAL}">Esquemas XSD v. S-1.3 (produção em 24/11/2025, até NT 03/2025)</a>'
        f'<a href="{XSD_FUTURO}">Esquemas XSD v. S-1.3 (produção em 18/01/2099, até NT 01/2099)</a>'
        f'<a href="{PASTA_ATUAL}">Leiautes S-1.3 (até NT 03/2025)</a>'
        f'<a href="{PASTA_FUTURA}">Leiautes S-1.3 (até NT 01/2099)</a>'
        "</div></body></html>"
    )
    indice = (
        b"<html><head><title>Leiautes</title></head><body><div id='content'><h1>Leiautes</h1>"
        b'<a href="regras.html">Regras</a> <a href="tabelas.html">Tabelas</a></div></body></html>'
    )
    tipo = "text/html; charset=utf-8"
    return {
        BASE: (tipo, html.encode()),
        XSD_ATUAL: ("application/zip", PACOTE),
        XSD_FUTURO: ("application/zip", _pacote_futuro()),
        PASTA_ATUAL: (tipo, indice),
        f"{PASTA_ATUAL}/regras.html": (tipo, REGRAS),
        f"{PASTA_ATUAL}/tabelas.html": (tipo, TABELAS),
        PASTA_FUTURA: (tipo, indice),
        f"{PASTA_FUTURA}/regras.html": (tipo, _regras_futuras()),
        f"{PASTA_FUTURA}/tabelas.html": (tipo, _tabelas_futuras()),
    }


@pytest.fixture(scope="module")
def dsn():
    if not _docker_available():
        pytest.skip("Docker não disponível")
    container = PostgresContainer(image="pgvector/pgvector:pg16", username="t", password="t", dbname="t")
    container.start()
    try:
        yield container.get_connection_url().replace("postgresql+psycopg2", "postgresql")
    finally:
        container.stop()


@pytest_asyncio.fixture(scope="module", loop_scope="module")
async def pool(dsn, tmp_path_factory):
    pool = await asyncpg.create_pool(dsn, min_size=2, max_size=4)
    async with pool.acquire() as conn:
        await conn.execute("DROP SCHEMA public CASCADE; CREATE SCHEMA public;")
        await conn.execute(SCHEMA)
    originais = PastaOriginais(tmp_path_factory.mktemp("originais"))
    await varrer(pool, FakeFetcher(_site()), originais, sementes=(BASE,))
    await atualizar_esquemas(pool, originais)
    await atualizar_leiautes(pool, originais)
    yield pool
    await pool.close()


@pytest_asyncio.fixture(loop_scope="module")
async def base(pool) -> BaseMudancas:
    esquemas = BaseEsquemas(pool)
    return BaseMudancas(pool, esquemas, BaseLeiaute(pool, esquemas))


@pytest_asyncio.fixture(loop_scope="module")
async def cliente(base):
    server = FastMCP("teste")
    register_mudancas(server, lambda: base)
    async with Client(server) as c:
        yield c


async def _texto(cliente, **args) -> str:
    return (await cliente.call_tool("mudancas", args)).content[0].text


@requer_docker
async def test_trava_impede_segunda_ingestao_e_solta_ao_sair(pool):
    async with trava(pool) as primeira:
        assert primeira
        async with trava(pool) as segunda:
            assert not segunda
    async with trava(pool) as depois:
        assert depois


@requer_docker
async def test_varredura_rodando_sem_trava_vira_falha(pool):
    await pool.execute("INSERT INTO varreduras (status) VALUES ('rodando')")
    assert await encerrar_interrompidas(pool) == 1
    linha = await pool.fetchrow("SELECT status, detalhes->>'interrompida' AS i FROM varreduras ORDER BY id DESC LIMIT 1")
    assert (linha["status"], linha["i"]) == ("falhou", "true")


@requer_docker
async def test_norma_compara_com_o_pacote_anterior_por_padrao(base):
    m = await base.norma(data=date(2099, 2, 1))
    assert (m.de.nt, m.para.nt, m.padrao) == ("03/2025", "01/2099", True)
    assert m.eventos_novos == [] and m.eventos_removidos == []
    assert [e.evento for e in m.eventos_alterados] == ["S-1000"]  # só o S-1000 mudou de árvore
    s1000 = m.eventos_alterados[0]
    assert s1000.descricao == "Informações do Empregador (texto revisado)"
    assert any(c.caminho.endswith("/cnpjEnteFed") for c in s1000.adicionados)
    assert any(c.caminho.endswith("/cnpjEFR") for c in s1000.removidos)
    porte = next(c for c in s1000.alterados if c.caminho.endswith("/indPorte"))
    assert ("ocorrência", "0-1", "1") in porte.mudancas
    assert ("valores incluídos", "", "N") in porte.mudancas
    assert s1000.alterados[0].caminho == "(evento)"


@requer_docker
async def test_norma_compara_os_anexos_das_duas_nts(base):
    m = await base.norma(data=date(2099, 2, 1))
    de, para = m.anexos_regras
    assert (de.nt, para.nt) == ((2025, 3), (2099, 1))
    assert m.regras_removidas == ["REGRA_EXTEMP_REINTEGRACAO"]
    assert m.regras_novas == []
    assert [n for n, _, _ in m.regras_alteradas] == ["REGRA_ADMISSAO_VALIDA_DT_ADM"]
    [t05] = m.tabelas
    assert (t05.numero, t05.novos, t05.removidos, t05.alterados) == ("05", ["7"], [], ["5"])
    assert m.avisos == []


@requer_docker
async def test_norma_com_lados_explicitos_e_erros(base):
    m = await base.norma(data=date(2099, 2, 1), de_data=date(2026, 1, 1))
    assert (m.de.nt, m.padrao) == ("03/2025", False)
    with pytest.raises(NaoEncontrado, match="mesmo pacote"):
        await base.norma(de_data=date(2026, 1, 1))
    with pytest.raises(NaoEncontrado, match="Não há pacote anterior"):
        await base.norma()  # hoje: o pacote de 2025 é o primeiro da base
    with pytest.raises(NaoEncontrado, match="S-9999 não existe"):
        await base.norma(data=date(2099, 2, 1), evento="S-9999")


@requer_docker
async def test_norma_de_um_evento_sem_mudanca(base):
    m = await base.norma(data=date(2099, 2, 1), evento="S-1200")
    assert m.eventos_alterados == []
    assert m.tabelas == []  # com evento, tabelas não entram


@requer_docker
async def test_tool_norma(cliente):
    resumo = await _texto(cliente, data="2099-02-01")
    assert "Eventos com XSD alterado (1):" in resumo
    assert "S-1000 — Informações do Empregador (texto revisado)" in resumo
    # um só evento alterado: a resposta já detalha os campos
    assert "  ~ evtInfoEmpregador/infoEmpregador/inclusao/infoCadastro/indPorte" in resumo
    assert "      ocorrência: 0-1 → 1" in resumo
    assert "      valores incluídos: N" in resumo
    assert "  removidas: REGRA_EXTEMP_REINTEGRACAO" in resumo
    assert "  Tabela 05 — Tipos de Inscrição: códigos novos 7; alterados 5" in resumo

    # S-2200: XSD igual, mas cita a regra cujo texto mudou → mostra antes e depois
    detalhe = await _texto(cliente, data="2099-02-01", evento="S-2200")
    assert "XSD do S-2200: sem mudanças." in detalhe
    assert "~ REGRA_ADMISSAO_VALIDA_DT_ADM" in detalhe and "60 (sessenta) dias" in detalhe
    assert "removidas: REGRA_EXTEMP_REINTEGRACAO" in detalhe  # citada no XSD do S-2200
    with pytest.raises(ToolError, match="Não há pacote anterior"):
        await cliente.call_tool("mudancas", {})
    with pytest.raises(ToolError, match="não combina"):
        await cliente.call_tool("mudancas", {"desde": "2026-01-01", "evento": "S-1000"})


@requer_docker
async def test_site_desde_uma_data(base, pool):
    hoje = date.today()
    tudo = await base.site(hoje)
    # na primeira varredura tudo é novo; itens de ZIP contam no ZIP
    assert tudo.alterados == [] and tudo.retirados == []
    zips = {d.url: d for d in tudo.novos if d.url.endswith(".zip")}
    assert set(zips) == {XSD_ATUAL, XSD_FUTURO} and zips[XSD_ATUAL].itens > 40
    assert all("!/" not in d.url for d in tudo.novos)

    # simula histórico: uma fonte antiga com versão nova hoje e outra retirada hoje
    regras = await pool.fetchval("SELECT id FROM fontes WHERE url = $1", f"{PASTA_ATUAL}/regras.html")
    tabelas = await pool.fetchval("SELECT id FROM fontes WHERE url = $1", f"{PASTA_ATUAL}/tabelas.html")
    await pool.execute("UPDATE fontes SET primeira_captura = '2020-01-01' WHERE id = $1", regras)
    await pool.execute("UPDATE fontes SET status = 'retirado', retirado_em = NOW() WHERE id = $1", tabelas)
    try:
        s = await base.site(hoje, tipo_doc="leiaute")
        assert [d.fonte_id for d in s.alterados] == [regras]
        assert [d.fonte_id for d in s.retirados] == [tabelas]
        assert regras not in {d.fonte_id for d in s.novos}
    finally:
        await pool.execute("UPDATE fontes SET primeira_captura = NOW() WHERE id = $1", regras)
        await pool.execute("UPDATE fontes SET status = 'ativo', retirado_em = NULL WHERE id = $1", tabelas)


@requer_docker
async def test_tool_site(cliente):
    texto = await _texto(cliente, desde=date.today().isoformat())
    assert "0 alterados, 0 retirados" in texto
    assert "A primeira varredura foi em" in texto
    assert "(+" in texto and "itens internos)" in texto
    with pytest.raises(ToolError, match="Data inválida"):
        await cliente.call_tool("mudancas", {"desde": "ontem"})
    futuro = await _texto(cliente, desde="2999-01-01")
    assert "Nada mudou no período." in futuro


# --- linha do tempo ---


@pytest_asyncio.fixture(loop_scope="module")
async def cliente_esquemas(base):
    from especialista_esocial.tools.esquemas import register_esquemas

    server = FastMCP("teste")
    register_esquemas(server, lambda: base.esquemas)
    async with Client(server) as c:
        yield c


async def _tool(cliente, tool, **args) -> str:
    return (await cliente.call_tool(tool, args)).content[0].text


@requer_docker
async def test_linha_do_tempo_de_campo_que_saiu(base):
    from especialista_esocial.core.linha_do_tempo import BaseLinhaDoTempo

    linhas = await BaseLinhaDoTempo(base.pool, base.esquemas).campo("cnpjEFR")
    assert {linha.evento for linha in linhas} == {"S-1000"} and len(linhas) == 2  # inclusão e alteração
    for linha in linhas:
        assert [(m.pacote.nt, m.o_que) for m in linha.marcos] == [("03/2025", "entrou"), ("01/2099", "saiu")]
        assert not linha.existe and linha.ultimo.nt == "03/2025"


@requer_docker
async def test_tool_campo_fora_da_vigencia_responde_com_a_linha_do_tempo(cliente_esquemas):
    texto = await _tool(cliente_esquemas, "campo", nome="cnpjEFR", data="2099-02-01")
    assert texto.startswith("cnpjEFR não existe no leiaute S-1.3, pacote em produção desde 18/01/2099")
    assert "[S-1000] evtInfoEmpregador/infoEmpregador/inclusao/infoCadastro/cnpjEFR" in texto
    assert "  · S-1.3 NT 03/2025 (produção 24/11/2025): entrou" in texto
    assert "  · S-1.3 NT 01/2099 (produção 18/01/2099, programado): saiu" in texto
    # campo que nunca existiu continua sendo erro, com os parecidos
    with pytest.raises(ToolError, match="não encontrado"):
        await cliente_esquemas.call_tool("campo", {"nome": "cnpjInexistente"})


@requer_docker
async def test_tool_campo_resumo_e_historico(cliente_esquemas):
    hoje = await _tool(cliente_esquemas, "campo", nome="indPorte")
    assert hoje.rstrip().endswith(
        "Linha do tempo: existe desde S-1.3 NT 03/2025 (produção 24/11/2025); "
        "mudanças em 1 pacote(s) → campo('indPorte', historico=True)"
    )
    historico = await _tool(cliente_esquemas, "campo", nome="indPorte", historico=True)
    assert "2 ocorrência(s) em 1 evento(s), 1 história(s) distinta(s)" in historico  # inclusão e alteração mudaram igual
    assert (
        "  · S-1.3 NT 01/2099 (produção 18/01/2099, programado): mudou — ocorrência: 0-1 → 1; "
        "valores incluídos: N"
    ) in historico
    assert historico.count("existe no pacote mais recente") == 1


@requer_docker
async def test_tool_evento_historico(cliente_esquemas):
    texto = await _tool(cliente_esquemas, "evento", codigo="S-1000", historico=True)
    assert "Linha do tempo: existe em 2 pacote(s); o XSD mudou em 1" in texto
    assert "S-1.3 NT 03/2025 (produção 24/11/2025): entrou" in texto
    marco = next(linha for linha in texto.splitlines() if linha.startswith("S-1.3 NT 01/2099"))
    assert "+ cnpjEnteFed, cnpjEnteFed" in marco and "− cnpjEFR, cnpjEFR" in marco
    assert "~ indPorte" in marco and "descrição do evento alterada" in marco
    assert "mudancas(evento='S-1000', versao='S-1.3', data='2099-01-18')" in texto
    sem_mudanca = await _tool(cliente_esquemas, "evento", codigo="S-1200", historico=True)
    assert "o XSD mudou em 0" in sem_mudanca
    with pytest.raises(ToolError, match="não existe em nenhum pacote"):
        await cliente_esquemas.call_tool("evento", {"codigo": "S-9999", "historico": True})
