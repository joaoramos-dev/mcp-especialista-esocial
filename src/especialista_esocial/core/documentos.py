"""Leitura da camada genérica: busca em trechos, leitura de documento e estado da base.

Só lê. Quem escreve é `especialista_esocial.ingestao`.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from datetime import datetime

import asyncpg

TRECHOS_POR_PARTE = 25
MAX_RESULTADOS = 30

_CODIGO_EVENTO = re.compile(r"^S-?\d{4}$", re.IGNORECASE)


@dataclass(frozen=True)
class Achado:
    fonte_id: int
    titulo: str
    url: str
    tipo_doc: str
    secao: str
    trecho: str  # com os termos encontrados entre «»
    relevancia: float
    copias: int = 1  # documentos com este mesmo trecho (arquivos repetidos em ZIPs)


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


def _normalizar_evento(evento: str) -> str:
    e = evento.strip().upper()
    if _CODIGO_EVENTO.match(e) and "-" not in e:
        e = f"S-{e[1:]}"
    return e


def _sem_sobreposicao(anterior: str, atual: str, maximo: int = 400) -> str:
    """Remove do início de `atual` o pedaço repetido do fim de `anterior` (sobreposição dos trechos)."""
    for k in range(min(maximo, len(anterior), len(atual)), 20, -1):
        if anterior.endswith(atual[:k]):
            return atual[k:].lstrip()
    return atual


class BaseDocumentos:
    def __init__(self, pool: asyncpg.Pool) -> None:
        self.pool = pool

    async def buscar(
        self,
        consulta: str,
        tipo_doc: str | None = None,
        evento: str | None = None,
        incluir_retirados: bool = False,
        limite: int = 10,
    ) -> list[Achado]:
        """Busca textual (português) nos trechos das versões vigentes."""
        limite = max(1, min(limite, MAX_RESULTADOS))
        evento_norm = _normalizar_evento(evento) if evento else None
        # O mesmo arquivo aparece em vários lugares (ex.: tipos.xsd em cada ZIP datado de XSDs):
        # trechos de texto idêntico viram um só resultado,
        # mostrando a cópia de URL mais recente em ordem alfabética (ZIPs datados) e o total de cópias.
        rows = await self.pool.fetch(
            """
            WITH q AS (SELECT websearch_to_tsquery('portuguese', $1) AS q),
            achados AS (
                SELECT f.id, COALESCE(f.titulo, f.url) AS titulo, f.url, f.tipo_doc, t.secao, t.texto,
                       v.sha256, t.ordem, ts_rank_cd(t.tsv, q.q) AS relevancia,
                       COUNT(*) OVER (PARTITION BY md5(t.texto)) AS copias,
                       ROW_NUMBER() OVER (PARTITION BY md5(t.texto) ORDER BY f.url DESC) AS n
                FROM trechos t
                JOIN documentos_versao v ON v.id = t.versao_id AND v.vigente
                JOIN fontes f ON f.id = v.fonte_id
                CROSS JOIN q
                WHERE t.tsv @@ q.q
                  AND ($2::text IS NULL OR f.tipo_doc = $2)
                  AND ($3::text IS NULL OR t.secao ILIKE '%' || $3 || '%' OR t.texto ILIKE '%' || $3 || '%')
                  AND ($4 OR f.status = 'ativo')
            )
            SELECT a.id, a.titulo, a.url, a.tipo_doc, a.secao, a.relevancia, a.copias,
                   ts_headline('portuguese', a.texto, q.q,
                       'StartSel=«, StopSel=», MaxWords=45, MinWords=20, MaxFragments=2, FragmentDelimiter= … ')
                       AS trecho
            FROM achados a CROSS JOIN q
            WHERE a.n = 1
            ORDER BY a.relevancia DESC, a.id, a.ordem
            LIMIT $5
            """,
            consulta,
            tipo_doc,
            evento_norm,
            incluir_retirados,
            limite,
        )
        return [
            Achado(
                fonte_id=r["id"],
                titulo=r["titulo"],
                url=r["url"],
                tipo_doc=r["tipo_doc"],
                secao=r["secao"],
                trecho=" ".join(r["trecho"].split()),
                relevancia=float(r["relevancia"]),
                copias=r["copias"],
            )
            for r in rows
        ]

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
              (SELECT COUNT(*) FROM documentos_versao WHERE vigente AND status_extracao <> 'ok') AS sem_texto
            """
        )
        return Status(
            ultima=varredura,
            por_tipo=por_tipo,
            retirados=contagens["retirados"],
            versoes=contagens["versoes"],
            trechos=contagens["trechos"],
            sem_texto=contagens["sem_texto"],
        )
