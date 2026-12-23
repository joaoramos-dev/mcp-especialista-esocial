"""F2: geração de embeddings e busca híbrida (RRF), contra Postgres real com pgvector.

O modelo é substituído pelo FakeEmbedder (saco de palavras sem acento): determinístico e
sem rede. O OllamaEmbedder é testado à parte, com transporte HTTP simulado.
"""

from __future__ import annotations

import json
from pathlib import Path

import asyncpg
import httpx
import pytest

from especialista_esocial.core.documentos import BaseDocumentos, rrf
from especialista_esocial.infra.embeddings import (
    EMBEDDING_DIM,
    ErroEmbedding,
    FakeEmbedder,
    OllamaEmbedder,
)
from especialista_esocial.ingestao.embeddings import gerar_embeddings

SCHEMA = (Path(__file__).parent.parent / "db" / "schema.sql").read_text()

# O corte padrão é calibrado para o nomic-embed-text; o saco de palavras do fake dá distâncias maiores
CORTE_FAKE = 0.6


# --- Sem banco -------------------------------------------------------------


def test_rrf_soma_posicoes_das_listas():
    ranking = rrf([["a", "b", "c"], ["c", "a"]], k=60)
    assert [c for c, _ in ranking] == ["a", "c", "b"]
    assert ranking[0][1] == pytest.approx(1 / 61 + 1 / 62)


def test_rrf_lista_vazia():
    assert rrf([[], []]) == []


def _ollama(responder):
    return OllamaEmbedder(host="http://ollama:11434", transport=httpx.MockTransport(responder))


async def test_ollama_envia_prefixos_do_nomic_e_lote():
    enviados = {}

    def responder(request: httpx.Request) -> httpx.Response:
        enviados.update(json.loads(request.content))
        return httpx.Response(200, json={"embeddings": [[0.1] * EMBEDDING_DIM] * len(enviados["input"])})

    o = _ollama(responder)
    assert len(await o.documentos(["a", "b"])) == 2
    assert enviados == {
        "model": "nomic-embed-text",
        "input": ["search_document: a", "search_document: b"],
        "truncate": True,
    }
    await o.consulta("férias")
    assert enviados["input"] == ["search_query: férias"]


@pytest.mark.parametrize(
    "resposta",
    [
        httpx.Response(404, json={"error": "model 'nomic-embed-text' not found"}),
        httpx.Response(200, json={"embeddings": [[0.1] * 384]}),  # modelo com outra dimensão
        httpx.Response(200, json={}),
    ],
)
async def test_ollama_resposta_invalida_vira_erro_embedding(resposta):
    o = _ollama(lambda request: resposta)
    with pytest.raises(ErroEmbedding):
        await o.consulta("x")


async def test_ollama_fora_do_ar_vira_erro_embedding():
    def responder(request):
        raise httpx.ConnectError("recusado")

    with pytest.raises(ErroEmbedding, match="inacessível"):
        await _ollama(responder).consulta("x")


# --- Com banco -------------------------------------------------------------

PostgresContainer = pytest.importorskip("testcontainers.community.postgres").PostgresContainer


def _docker_available() -> bool:
    try:
        import docker

        docker.from_env().ping()
        return True
    except Exception:
        return False


docker_necessario = pytest.mark.skipif(not _docker_available(), reason="Docker não disponível")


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


TRECHOS = [
    # (fonte, url, tipo, secao, texto)
    (1, "https://www.gov.br/esocial/a.pdf", "mos", "Férias", "O empregador deve informar as férias do trabalhador no evento S-2230."),
    (2, "https://www.gov.br/esocial/b.pdf", "nota_tecnica", "Remuneração", "Alteração na remuneração devida ao trabalhador no evento S-1200."),
    (3, "https://www.gov.br/esocial/c.zip!/tipos.xsd", "xsd", "schema", "element indRetif (TS_indRetif)"),
    (4, "https://www.gov.br/esocial/d.zip!/tipos.xsd", "xsd", "schema", "element indRetif (TS_indRetif)"),
]


@pytest.fixture
async def pool(dsn):
    pool = await asyncpg.create_pool(dsn, min_size=1, max_size=4)
    async with pool.acquire() as conn:
        await conn.execute("DROP SCHEMA public CASCADE; CREATE SCHEMA public;")
        await conn.execute(SCHEMA)
    for fid, url, tipo, secao, texto in TRECHOS:
        await pool.execute("INSERT INTO fontes (id, url, tipo_doc) VALUES ($1, $2, $3)", fid, url, tipo)
        await pool.execute(
            "INSERT INTO documentos_versao (id, fonte_id, sha256, tamanho, status_extracao) VALUES ($1, $1, $2, 1, 'ok')",
            fid,
            str(fid) * 64,
        )
        await pool.execute(
            "INSERT INTO trechos (versao_id, ordem, secao, texto) VALUES ($1, 0, $2, $3)", fid, secao, texto
        )
    yield pool
    await pool.close()


@docker_necessario
async def test_gera_um_embedding_por_texto_distinto(pool):
    fake = FakeEmbedder()
    r = await gerar_embeddings(pool, fake, lote=2)
    # 4 trechos, 3 textos distintos (tipos.xsd repetido)
    assert (r.gerados, r.restantes, r.erro) == (3, 0, None)
    assert await pool.fetchval("SELECT COUNT(DISTINCT embedding::text) FROM trechos") == 3

    # rodar de novo não faz nada
    assert (await gerar_embeddings(pool, fake)).gerados == 0


@docker_necessario
async def test_gera_primeiro_os_documentos_da_versao_atual(pool):
    docs = [
        (10, "https://www.gov.br/esocial/mos-2-5.pdf", "MOS 2.5"),
        (11, "https://www.gov.br/esocial/mos-s-1-2.pdf", "MOS S-1.2"),
        (12, "https://www.gov.br/esocial/x.pdf", "Manual de Orientação do eSocial v. S-1.3"),
    ]
    for fid, url, titulo in docs:
        await pool.execute("INSERT INTO fontes (id, url, tipo_doc, titulo) VALUES ($1, $2, 'mos', $3)", fid, url, titulo)
        await pool.execute(
            "INSERT INTO documentos_versao (id, fonte_id, sha256, tamanho, status_extracao) VALUES ($1, $1, $2, 1, 'ok')",
            fid,
            str(fid)[-1] * 64,
        )
        await pool.execute("INSERT INTO trechos (versao_id, ordem, secao, texto) VALUES ($1, 0, '', $2)", fid, titulo)

    await gerar_embeddings(pool, FakeEmbedder(), lote=1, limite=2)
    feitos = await pool.fetch("SELECT texto FROM trechos WHERE embedding IS NOT NULL")
    # S-1.3 (pelo título) e S-1.2 (pelo arquivo) antes dos 4 trechos sem versão e do 2.5
    assert {r["texto"] for r in feitos} == {"MOS S-1.2", "Manual de Orientação do eSocial v. S-1.3"}
    await gerar_embeddings(pool, FakeEmbedder(), lote=1, limite=3)  # os 3 textos sem versão; o 2.5 por último
    pendentes = await pool.fetch("SELECT texto FROM trechos WHERE embedding IS NULL")
    assert [r["texto"] for r in pendentes] == ["MOS 2.5"]


@docker_necessario
async def test_copia_nova_reaproveita_embedding_existente(pool):
    await gerar_embeddings(pool, FakeEmbedder())
    await pool.execute("INSERT INTO fontes (id, url, tipo_doc) VALUES (5, 'https://www.gov.br/esocial/e.zip!/tipos.xsd', 'xsd')")
    await pool.execute(
        "INSERT INTO documentos_versao (id, fonte_id, sha256, tamanho, status_extracao) VALUES (5, 5, $1, 1, 'ok')", "5" * 64
    )
    await pool.execute(
        "INSERT INTO trechos (versao_id, ordem, secao, texto) VALUES (5, 0, 'schema', 'element indRetif (TS_indRetif)')"
    )
    fake = FakeEmbedder()
    r = await gerar_embeddings(pool, fake)
    assert (r.gerados, r.reaproveitados, fake.chamadas) == (0, 1, 0)


@docker_necessario
async def test_ollama_fora_do_ar_interrompe_sem_perder_o_feito(pool):
    class FalhaNoSegundoLote(FakeEmbedder):
        async def documentos(self, textos):
            if self.chamadas == 1:
                self.falhar = True
            return await super().documentos(textos)

    r = await gerar_embeddings(pool, FalhaNoSegundoLote(), lote=1)
    assert r.gerados == 1 and r.erro == "falha simulada"
    gravados = await pool.fetchval("SELECT COUNT(*) FROM trechos WHERE embedding IS NOT NULL")
    assert gravados >= 1 and r.restantes == 4 - gravados  # o primeiro lote ficou gravado


@docker_necessario
async def test_busca_hibrida_acha_o_que_a_textual_perde(pool):
    await gerar_embeddings(pool, FakeEmbedder())
    base_textual = BaseDocumentos(pool)
    base_hibrida = BaseDocumentos(pool, FakeEmbedder(), distancia_maxima=CORTE_FAKE)

    # sem acento: o stemmer português não casa "ferias" com "férias", o vetor (sem acento) casa
    textual = await base_textual.buscar("ferias do trabalhador")
    hibrida = await base_hibrida.buscar("ferias do trabalhador")
    assert textual.modo == "textual" and textual.aviso == "busca semântica não configurada"
    assert hibrida.modo == "hibrida" and hibrida.aviso is None
    assert hibrida.achados[0].fonte_id == 1
    assert 1 not in [a.fonte_id for a in textual.achados]


@docker_necessario
async def test_busca_hibrida_respeita_filtros_e_agrupa_copias(pool):
    await gerar_embeddings(pool, FakeEmbedder())
    base = BaseDocumentos(pool, FakeEmbedder(), distancia_maxima=CORTE_FAKE)

    so_nt = await base.buscar("trabalhador", tipo_doc="nota_tecnica")
    assert [a.fonte_id for a in so_nt.achados] == [2]

    xsd = await base.buscar("indRetif")
    assert len(xsd.achados) == 1 and xsd.achados[0].copias == 2
    assert xsd.achados[0].url.startswith("https://www.gov.br/esocial/d.zip")


@docker_necessario
async def test_vizinho_distante_nao_entra_no_resultado(pool):
    """Sem o corte de distância, a busca vetorial completaria o resultado com trechos sem relação."""
    await gerar_embeddings(pool, FakeEmbedder())
    busca = await BaseDocumentos(pool, FakeEmbedder()).buscar("indRetif")
    assert [a.tipo_doc for a in busca.achados] == ["xsd"]
    tudo = await BaseDocumentos(pool, FakeEmbedder(), distancia_maxima=2.0).buscar("indRetif")
    assert len(tudo.achados) == 3


@docker_necessario
async def test_consulta_sem_relacao_nao_traz_nada_e_nao_avisa_falta_de_embeddings(pool):
    await gerar_embeddings(pool, FakeEmbedder())
    busca = await BaseDocumentos(pool, FakeEmbedder()).buscar("receita de bolo de chocolate")
    assert (busca.modo, busca.aviso, busca.achados) == ("hibrida", None, [])


@docker_necessario
async def test_ollama_fora_do_ar_na_consulta_cai_para_textual(pool):
    await gerar_embeddings(pool, FakeEmbedder())
    busca = await BaseDocumentos(pool, FakeEmbedder(falhar=True)).buscar("remuneração")
    assert busca.modo == "textual" and busca.aviso == "serviço de embeddings indisponível"
    assert [a.fonte_id for a in busca.achados] == [2]


@docker_necessario
async def test_base_sem_embeddings_avisa(pool):
    busca = await BaseDocumentos(pool, FakeEmbedder()).buscar("remuneração")
    assert busca.modo == "textual" and busca.aviso == "a base ainda não tem embeddings"
    st = await BaseDocumentos(pool).status()
    assert (st.com_embedding, st.trechos) == (0, 4)


# --- prioridade da versão atual (funções puras) ---


def test_versao_do_documento_pela_url_e_pelo_titulo():
    from especialista_esocial.core.documentos import versao_documento

    m = "https://www.gov.br/esocial/pt-br/documentacao-tecnica/manuais/"
    assert versao_documento(f"{m}mos-s-1-3-consolidada-ate-a-no-s-1-3-13-2026.pdf") == "S-1.3"
    assert versao_documento(f"{m}mos-v-2-4-02-publicada-cg.pdf") == "2.4"
    assert versao_documento(f"{m}mos-2-5-01.pdf") == "2.5"
    assert versao_documento(f"{m}x.pdf", "Manual de Orientação do eSocial versão 2.4 (07/03/2018)") == "2.4"
    # datas e números de NT não são versão
    assert versao_documento(f"{m}nt-08-2026.pdf", "Nota Técnica 08/2026") is None
    assert versao_documento(f"{m}manual-do-usuario-esocial-web-geral.pdf") is None


def test_priorizar_atuais_rebaixa_versoes_anteriores():
    from especialista_esocial.core.documentos import priorizar_atuais

    ranking = [("velho", 0.020), ("faq", 0.017), ("atual", 0.016), ("anterior", 0.0156)]  # pesos: 1, 1, 1/1,5, 1/2
    versoes = {"velho": "2.5", "faq": None, "atual": "S-1.3", "anterior": "S-1.2"}
    assert [c for c, _ in priorizar_atuais(ranking, versoes)] == ["faq", "atual", "anterior", "velho"]
    # sem duas versões para comparar, nada muda
    assert priorizar_atuais(ranking, {"velho": "2.5"}) == ranking
