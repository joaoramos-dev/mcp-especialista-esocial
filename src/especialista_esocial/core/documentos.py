"""Leitura da camada genérica: busca em trechos, leitura de documento e estado da base.

Só lê. Quem escreve é `especialista_esocial.ingestao`.
"""

from __future__ import annotations

import json
import logging
import os
import re
from dataclasses import dataclass, field
from datetime import datetime

import asyncpg

from especialista_esocial.infra.embeddings import Embedder, ErroEmbedding, vetor_sql
from especialista_esocial.ingestao.xsd import ordem_versao

logger = logging.getLogger(__name__)

TRECHOS_POR_PARTE = 25
MAX_RESULTADOS = 30
CANDIDATOS = 60  # por lista (textual e vetorial), antes da fusão
RRF_K = 60
# A busca vetorial sempre devolve "os mais próximos", mesmo sem relação com a consulta.
# Candidatos além desta distância de cosseno (0 = idêntico, 2 = oposto) são descartados.
# Calibrado com nomic-embed-text na base real: consultas pertinentes ficam entre 0,17 e 0,30;
# uma consulta sem relação com o eSocial ("receita de bolo") fica acima de 0,38.
DISTANCIA_MAXIMA = float(os.environ.get("BUSCA_DISTANCIA_MAXIMA", "0.35"))

# Filtros comuns às duas buscas: versão vigente, tipo, evento citado e situação da fonte.
# $2 tipo_doc, $3 evento, $4 incluir_retirados
_FILTROS = """
    JOIN documentos_versao v ON v.id = t.versao_id AND v.vigente
    JOIN fontes f ON f.id = v.fonte_id
    WHERE ($2::text IS NULL OR f.tipo_doc = $2)
      AND ($3::text IS NULL OR t.secao ILIKE '%' || $3 || '%' OR t.texto ILIKE '%' || $3 || '%')
      AND ($4 OR f.status = 'ativo')
"""

_TEXTUAL_SQL = f"""
    SELECT t.conteudo_md5
    FROM trechos t {_FILTROS}
      AND t.tsv @@ websearch_to_tsquery('portuguese', $1)
    GROUP BY t.conteudo_md5
    ORDER BY MAX(ts_rank_cd(t.tsv, websearch_to_tsquery('portuguese', $1))) DESC
    LIMIT $5
"""

# $1 aqui é o vetor da consulta; cópias são agrupadas em Python, por isso a folga no LIMIT
_VETORIAL_SQL = f"""
    SELECT t.conteudo_md5
    FROM trechos t {_FILTROS}
      AND t.embedding IS NOT NULL
      AND t.embedding <=> $1::vector <= $6
    ORDER BY t.embedding <=> $1::vector
    LIMIT $5
"""

# Detalhes dos trechos escolhidos: uma cópia por conteúdo (a de URL mais recente em ordem
# alfabética, que nos ZIPs datados é a mais nova) e quantas cópias existem.
_DETALHES_SQL = f"""
    WITH copias AS (
        SELECT t.conteudo_md5, t.secao, t.texto, f.id, COALESCE(f.titulo, f.url) AS titulo, f.url,
               f.tipo_doc, COUNT(*) OVER (PARTITION BY t.conteudo_md5) AS copias
        FROM trechos t {_FILTROS}
          AND t.conteudo_md5 = ANY($5::text[])
    ),
    escolhidas AS (
        SELECT DISTINCT ON (conteudo_md5) * FROM copias ORDER BY conteudo_md5, url DESC
    )
    SELECT e.*, ts_headline('portuguese', e.texto, websearch_to_tsquery('portuguese', $1),
               'StartSel="", StopSel="", MaxWords=35, MinWords=15, MaxFragments=2, FragmentDelimiter= … ')
               AS trecho
    FROM escolhidas e
"""

# Origem de cada candidato (a mesma cópia que _DETALHES_SQL escolhe), para pesar pela versão do documento
_ORIGEM_SQL = f"""
    SELECT DISTINCT ON (t.conteudo_md5) t.conteudo_md5, f.url, COALESCE(f.titulo, '') AS titulo
    FROM trechos t {_FILTROS}
      AND t.conteudo_md5 = ANY($5::text[])
      AND $1::text IS NOT NULL  -- $1 (a consulta) não filtra aqui; só mantém a numeração de _FILTROS
    ORDER BY t.conteudo_md5, f.url DESC
"""

_CODIGO_EVENTO = re.compile(r"^S-?\d{4}$", re.IGNORECASE)

# Versão do leiaute no nome do arquivo ou no título: mos-s-1-3-…, "v. S-1.2", mos-2-5.pdf, "versão 2.4".
# Datas (12-2026, 07/03/2018) não casam: o 2 da versão não pode vir depois de outro dígito.
_VERSAO_SIMPLIFICADA = re.compile(r"(?<![a-z0-9])s-?(\d)[.-](\d)(?!\d)")
_VERSAO_2X = re.compile(r"(?<![\d./])2[.-](\d)(?![\d/])")

# Peso de um trecho por quantas versões do leiaute ele está atrás da mais recente entre os candidatos:
# 1 / (1 + PENALIDADE_POR_VERSAO × distância). S-1.2 com S-1.3 presente: 0,67; quatro versões atrás: 0,33.
PENALIDADE_POR_VERSAO = 0.5


@dataclass(frozen=True)
class Achado:
    fonte_id: int
    titulo: str
    url: str
    tipo_doc: str
    secao: str
    trecho: str  # recorte do texto em volta dos termos encontrados
    relevancia: float
    copias: int = 1  # documentos com este mesmo trecho (arquivos repetidos em ZIPs)


@dataclass
class Busca:
    achados: list[Achado]
    modo: str  # "hibrida" | "textual"
    aviso: str | None = None  # por que a parte semântica ficou de fora


@dataclass(frozen=True)
class Versao:
    id: int
    sha256: str
    tamanho: int
    capturado_em: datetime
    publicado_em: str | None
    vigente: bool
    status_extracao: str


@dataclass
class Documento:
    id: int
    url: str
    titulo: str
    tipo_doc: str
    status: str
    primeira_captura: datetime
    ultima_captura: datetime
    origem: tuple[int, str] | None  # (id, url) do ZIP de origem
    versao: Versao
    versoes: list[Versao]
    itens: list[tuple[int, str]]  # (id, url) dos itens, se for ZIP
    secoes: list[str]  # títulos de seção da versão, em ordem
    texto: list[tuple[str, str]] = field(default_factory=list)  # (seção, texto) da parte pedida
    parte: int = 1
    total_partes: int = 1


@dataclass(frozen=True)
class Varredura:
    id: int
    iniciada_em: datetime
    finalizada_em: datetime | None
    status: str
    novos: int
    alterados: int
    inalterados: int
    retirados: int
    falhas: int
    detalhes: dict


@dataclass
class Status:
    ultima: Varredura | None
    por_tipo: dict[str, int]
    retirados: int
    versoes: int
    trechos: int
    sem_texto: int
    com_embedding: int = 0
    esquemas: dict[str, int] = field(default_factory=dict)  # versão do leiaute → pacotes XSD
    anexos: dict[str, int] = field(default_factory=dict)  # versão do leiaute → anexos estruturados


def _normalizar_evento(evento: str) -> str:
    e = evento.strip().upper()
    if _CODIGO_EVENTO.match(e) and "-" not in e:
        e = f"S-{e[1:]}"
    return e


def rrf(listas: list[list[str]], k: int = RRF_K) -> list[tuple[str, float]]:
    """Reciprocal Rank Fusion: soma 1/(k + posição) de cada lista; maior primeiro."""
    pontos: dict[str, float] = {}
    for lista in listas:
        for posicao, chave in enumerate(lista, start=1):
            pontos[chave] = pontos.get(chave, 0.0) + 1.0 / (k + posicao)
    return sorted(pontos.items(), key=lambda kv: (-kv[1], kv[0]))


def versao_documento(url: str, titulo: str = "") -> str | None:
    """Versão do leiaute a que um documento se refere, pelo nome do arquivo e pelo título; None se não diz."""
    for texto in (url.lower().rsplit("/", 1)[-1], titulo.lower()):
        if m := _VERSAO_SIMPLIFICADA.search(texto):
            return f"S-{m[1]}.{m[2]}"
        if m := _VERSAO_2X.search(texto):
            return f"2.{m[1]}"
    return None


def priorizar_atuais(
    ranking: list[tuple[str, float]], versoes: dict[str, str | None]
) -> list[tuple[str, float]]:
    """Rebaixa trechos de documentos de versões anteriores do leiaute (MOS 2.5 quando há MOS S-1.3).

    Documentos sem versão (páginas, FAQ, manuais do usuário) não mudam de peso.
    """
    conhecidas = sorted({v for v in versoes.values() if v}, key=ordem_versao, reverse=True)
    if len(conhecidas) < 2:
        return ranking
    distancia = {v: i for i, v in enumerate(conhecidas)}
    pesado = [
        (chave, pontos / (1 + PENALIDADE_POR_VERSAO * distancia[v]) if (v := versoes.get(chave)) else pontos)
        for chave, pontos in ranking
    ]
    return sorted(pesado, key=lambda x: x[1], reverse=True)


def _sem_sobreposicao(anterior: str, atual: str, maximo: int = 400) -> str:
    """Remove do início de `atual` o pedaço repetido do fim de `anterior` (sobreposição dos trechos)."""
    for k in range(min(maximo, len(anterior), len(atual)), 20, -1):
        if anterior.endswith(atual[:k]):
            return atual[k:].lstrip()
    return atual


class BaseDocumentos:
    def __init__(
        self,
        pool: asyncpg.Pool,
        embedder: Embedder | None = None,
        distancia_maxima: float = DISTANCIA_MAXIMA,
    ) -> None:
        self.pool = pool
        self.embedder = embedder
        self.distancia_maxima = distancia_maxima

    async def _vetorial(self, vetor: list[float], filtros: tuple) -> list[str]:
        async with self.pool.acquire() as conn, conn.transaction():
            # HNSW com filtro: continua varrendo o índice até achar candidatos que passem no WHERE
            await conn.execute("SET LOCAL hnsw.iterative_scan = relaxed_order")
            await conn.execute("SET LOCAL hnsw.ef_search = 200")
            rows = await conn.fetch(
                _VETORIAL_SQL, vetor_sql(vetor), *filtros, CANDIDATOS * 3, self.distancia_maxima
            )
        vistos: dict[str, None] = {}
        for r in rows:
            vistos.setdefault(r["conteudo_md5"])
        return list(vistos)[:CANDIDATOS]

    async def _tem_embeddings(self) -> bool:
        return await self.pool.fetchval("SELECT EXISTS (SELECT 1 FROM trechos WHERE embedding IS NOT NULL)")

    async def buscar(
        self,
        consulta: str,
        tipo_doc: str | None = None,
        evento: str | None = None,
        incluir_retirados: bool = False,
        limite: int = 10,
    ) -> Busca:
        """Busca híbrida nos trechos das versões vigentes: textual (português) + semântica, fundidas por RRF.

        Sem embedder, sem embeddings na base ou com o Ollama fora do ar, a busca é só textual.
        Trechos idênticos (o mesmo arquivo em vários ZIPs) aparecem uma vez, com a contagem de cópias.
        """
        limite = max(1, min(limite, MAX_RESULTADOS))
        filtros = (tipo_doc, _normalizar_evento(evento) if evento else None, incluir_retirados)

        textual = [r["conteudo_md5"] for r in await self.pool.fetch(_TEXTUAL_SQL, consulta, *filtros, CANDIDATOS)]

        vetorial: list[str] = []
        aviso = None
        if self.embedder is None:
            aviso = "busca semântica não configurada"
        else:
            try:
                vetorial = await self._vetorial(await self.embedder.consulta(consulta), filtros)
            except ErroEmbedding as e:
                logger.warning("Busca semântica indisponível: %s", e)
                aviso = "serviço de embeddings indisponível"
            # lista vetorial vazia com a busca semântica funcionando: nada próximo o bastante
            if not vetorial and aviso is None and not await self._tem_embeddings():
                aviso = "a base ainda não tem embeddings"
        modo = "textual" if aviso else "hibrida"

        ranking = rrf([textual, vetorial] if vetorial else [textual])
        if not ranking:
            return Busca([], modo, aviso)
        # quem cita uma versão na consulta quer aquela versão; os demais, a norma atual primeiro
        if not (_VERSAO_SIMPLIFICADA.search(consulta.lower()) or _VERSAO_2X.search(consulta)):
            origens = await self.pool.fetch(_ORIGEM_SQL, consulta, *filtros, [c for c, _ in ranking])
            ranking = priorizar_atuais(
                ranking, {r["conteudo_md5"]: versao_documento(r["url"], r["titulo"]) for r in origens}
            )
        ranking = ranking[:limite]
        chaves = [c for c, _ in ranking]
        rows = {r["conteudo_md5"]: r for r in await self.pool.fetch(_DETALHES_SQL, consulta, *filtros, chaves)}
        achados = [
            Achado(
                fonte_id=r["id"],
                titulo=r["titulo"],
                url=r["url"],
                tipo_doc=r["tipo_doc"],
                secao=r["secao"],
                trecho=" ".join(r["trecho"].split()),
                relevancia=pontos,
                copias=r["copias"],
            )
            for chave, pontos in ranking
            if (r := rows.get(chave))
        ]
        return Busca(achados, modo, aviso)

    async def tipos_doc(self) -> list[str]:
        rows = await self.pool.fetch("SELECT DISTINCT tipo_doc FROM fontes ORDER BY tipo_doc")
        return [r["tipo_doc"] for r in rows]

    async def documento(
        self,
        fonte_id: int,
        secao: str | None = None,
        parte: int = 1,
        versao_id: int | None = None,
    ) -> Documento | None:
        """Metadados, histórico de versões e texto (de uma seção ou de uma parte) do documento."""
        f = await self.pool.fetchrow(
            """
            SELECT f.*, o.url AS origem_url
            FROM fontes f LEFT JOIN fontes o ON o.id = f.origem_id
            WHERE f.id = $1
            """,
            fonte_id,
        )
        if f is None:
            return None
        versoes = [
            Versao(
                id=r["id"],
                sha256=r["sha256"],
                tamanho=r["tamanho"],
                capturado_em=r["capturado_em"],
                publicado_em=r["publicado_em"],
                vigente=r["vigente"],
                status_extracao=r["status_extracao"],
            )
            for r in await self.pool.fetch(
                """SELECT id, sha256, tamanho, capturado_em, publicado_em, vigente, status_extracao
                   FROM documentos_versao WHERE fonte_id = $1 ORDER BY capturado_em DESC, id DESC""",
                fonte_id,
            )
        ]
        if not versoes:
            return None
        if versao_id is None:
            versao = next((v for v in versoes if v.vigente), versoes[0])
        else:
            versao = next((v for v in versoes if v.id == versao_id), None)
            if versao is None:
                return None

        itens = [
            (r["id"], r["url"])
            for r in await self.pool.fetch(
                "SELECT id, url FROM fontes WHERE origem_id = $1 ORDER BY url", fonte_id
            )
        ]
        secoes_rows = await self.pool.fetch(
            "SELECT secao, MIN(ordem) AS o FROM trechos WHERE versao_id = $1 GROUP BY secao ORDER BY o",
            versao.id,
        )
        secoes = [r["secao"] for r in secoes_rows if r["secao"]]

        if secao:
            rows = await self.pool.fetch(
                "SELECT secao, texto FROM trechos WHERE versao_id = $1 AND secao ILIKE '%' || $2 || '%' ORDER BY ordem",
                versao.id,
                secao,
            )
            total_partes, parte = 1, 1
        else:
            total = await self.pool.fetchval("SELECT COUNT(*) FROM trechos WHERE versao_id = $1", versao.id)
            total_partes = max(1, -(-total // TRECHOS_POR_PARTE))
            parte = max(1, min(parte, total_partes))
            rows = await self.pool.fetch(
                "SELECT secao, texto FROM trechos WHERE versao_id = $1 ORDER BY ordem OFFSET $2 LIMIT $3",
                versao.id,
                (parte - 1) * TRECHOS_POR_PARTE,
                TRECHOS_POR_PARTE,
            )

        texto: list[tuple[str, str]] = []
        for r in rows:
            if texto and texto[-1][0] == r["secao"]:
                continuacao = _sem_sobreposicao(texto[-1][1], r["texto"])
                texto[-1] = (r["secao"], f"{texto[-1][1]}\n{continuacao}")
            else:
                texto.append((r["secao"], r["texto"]))

        return Documento(
            id=f["id"],
            url=f["url"],
            titulo=f["titulo"] or f["url"],
            tipo_doc=f["tipo_doc"],
            status=f["status"],
            primeira_captura=f["primeira_captura"],
            ultima_captura=f["ultima_captura"],
            origem=(f["origem_id"], f["origem_url"]) if f["origem_id"] else None,
            versao=versao,
            versoes=versoes,
            itens=itens,
            secoes=secoes,
            texto=texto,
            parte=parte,
            total_partes=total_partes,
        )

    async def status(self) -> Status:
        ultima = await self.pool.fetchrow(
            "SELECT *, detalhes::text AS detalhes_txt FROM varreduras ORDER BY id DESC LIMIT 1"
        )
        varredura = None
        if ultima:
            varredura = Varredura(
                id=ultima["id"],
                iniciada_em=ultima["iniciada_em"],
                finalizada_em=ultima["finalizada_em"],
                status=ultima["status"],
                novos=ultima["novos"],
                alterados=ultima["alterados"],
                inalterados=ultima["inalterados"],
                retirados=ultima["retirados"],
                falhas=ultima["falhas"],
                detalhes=json.loads(ultima["detalhes_txt"]),
            )
        por_tipo = {
            r["tipo_doc"]: r["n"]
            for r in await self.pool.fetch(
                "SELECT tipo_doc, COUNT(*) AS n FROM fontes WHERE status = 'ativo' GROUP BY tipo_doc ORDER BY n DESC"
            )
        }
        contagens = await self.pool.fetchrow(
            """
            SELECT
              (SELECT COUNT(*) FROM fontes WHERE status = 'retirado') AS retirados,
              (SELECT COUNT(*) FROM documentos_versao) AS versoes,
              (SELECT COUNT(*) FROM trechos) AS trechos,
              (SELECT COUNT(*) FROM trechos WHERE embedding IS NOT NULL) AS com_embedding,
              (SELECT COUNT(*) FROM documentos_versao WHERE vigente AND status_extracao <> 'ok') AS sem_texto
            """
        )
        esquemas = {
            r["v"]: r["n"]
            for r in await self.pool.fetch(
                "SELECT versao_leiaute AS v, COUNT(*) AS n FROM pacotes_xsd GROUP BY 1"
            )
        }
        anexos = {
            r["v"]: r["n"]
            for r in await self.pool.fetch(
                """SELECT versao_leiaute AS v, COUNT(*) AS n FROM leiaute_docs
                   WHERE erro IS NULL AND versao_leiaute IS NOT NULL GROUP BY 1"""
            )
        }
        return Status(
            ultima=varredura,
            esquemas=esquemas,
            anexos=anexos,
            por_tipo=por_tipo,
            retirados=contagens["retirados"],
            versoes=contagens["versoes"],
            trechos=contagens["trechos"],
            sem_texto=contagens["sem_texto"],
            com_embedding=contagens["com_embedding"],
        )
