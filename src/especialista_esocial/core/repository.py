"""Repository layer for eSocial data access.

Abstrai acesso a dados e lógica de queries (Req 16.1).
Recebe PostgresAdapter via injeção de dependência.
"""

from __future__ import annotations

import asyncio
from typing import TYPE_CHECKING, Any

from especialista_esocial.models.evento import EventoModel, EventoSummary
from especialista_esocial.models.mos import MosSecao
from especialista_esocial.models.nt import NTModel, NTSummary
from especialista_esocial.models.regra import RegraModel, RegraSummary
from especialista_esocial.models.relacao import RelacaoChain, RelacaoModel
from especialista_esocial.models.tabela import TabelaModel, TabelaSummary
from especialista_esocial.models.versao import VersaoModel
from especialista_esocial.models.xsd import CampoXSD, EnumModel, EnumSummary, TipoModel, TipoSummary

if TYPE_CHECKING:
    from especialista_esocial.infra.postgres import PostgresAdapter

Row = dict[str, Any]

# --- SQL compartilhado ---
# Identificadores interpolados nestes templates vêm SEMPRE de constantes deste
# módulo, nunca de input do usuário; valores vão sempre como parâmetros ($n).

_SIMILARES_SQL = """
    SELECT {col}
    FROM {table}
    WHERE {col} % $1 OR {col} ILIKE '%' || $1 || '%'
    ORDER BY similarity({col}, $1) DESC
    LIMIT $2
"""

# Filtro "evento ($1) está na coluna JSONB eventos", case-insensitive
_WHERE_EVENTO_IN_JSONB = """
    WHERE EXISTS (
        SELECT 1 FROM jsonb_array_elements_text(eventos) AS e
        WHERE UPPER(e) = UPPER($1)
    )
"""

_TSQUERY = "plainto_tsquery('portuguese', $1)"

# Fontes das buscas multi-tabela: (rótulo, tabela, expr ref, expr preview, expr documento FTS).
# documento=None → usa a coluna tsv da tabela.
_BUSCA_FONTES: tuple[tuple[str, str, str, str, str | None], ...] = (
    ("eventos", "eventos", "codigo", "descricao", "descricao"),
    ("campos_xsd", "campos_xsd", "evento_codigo || '.' || nome", "descricao", "descricao"),
    ("regras", "regras", "nome", "descricao", "descricao"),
    ("tabelas", "tabelas_dominio", "nome", "descricao", "descricao"),
    ("enums", "enums", "nome", "descricao", "descricao"),
    ("tipos", "tipos", "nome", "doc", "doc"),
    ("mos", "mos_secoes", "evento_codigo || ' - ' || heading", "LEFT(conteudo, 200)", None),
)


def _build_fts_multi_sql() -> str:
    parts = []
    for label, table, ref, preview, doc in _BUSCA_FONTES:
        tsv = "tsv" if doc is None else f"to_tsvector('portuguese', COALESCE({doc}, ''))"
        parts.append(
            f"SELECT '{label}' AS tabela, {ref} AS ref, {preview} AS preview,"
            f" ts_rank({tsv}, {_TSQUERY}) AS score"
            f" FROM {table} WHERE {tsv} @@ {_TSQUERY}"
        )
    union = "\n            UNION ALL\n            ".join(parts)
    return f"""
        WITH resultados AS (
            {union}
        )
        SELECT tabela, ref, preview, score
        FROM resultados
        ORDER BY score DESC
        LIMIT $2
    """


def _build_vetorial_multi_sql() -> str:
    parts = [
        f"SELECT '{label}' AS tabela, {ref} AS ref, {preview} AS preview,"
        f" 1 - (embedding <=> $1::vector) AS score"
        f" FROM {table} WHERE embedding IS NOT NULL"
        for label, table, ref, preview, _doc in _BUSCA_FONTES
    ]
    union = "\n            UNION ALL\n            ".join(parts)
    return f"""
        WITH resultados AS (
            {union}
        )
        SELECT tabela, ref, preview, score
        FROM resultados
        WHERE score > 0.2  -- threshold baixo, deixa RRF filtrar
        ORDER BY score DESC
        LIMIT $2
    """


_FTS_MULTI_SQL = _build_fts_multi_sql()
_VETORIAL_MULTI_SQL = _build_vetorial_multi_sql()

# CTE recursivo da cadeia de dependências. {de}/{para} definem a direção:
# predecessores: segue destino→origem; dependentes: origem→destino.
_CHAIN_SQL = """
    WITH RECURSIVE chain AS (
        SELECT evento_{para} AS codigo, 1 AS depth
        FROM relacoes_eventos
        WHERE UPPER(evento_{de}) = UPPER($1)
          AND tipo = 'predecessor'

        UNION

        SELECT r.evento_{para}, c.depth + 1
        FROM relacoes_eventos r
        JOIN chain c ON UPPER(r.evento_{de}) = UPPER(c.codigo)
        WHERE r.tipo = 'predecessor' AND c.depth < 10
    )
    SELECT DISTINCT codigo FROM chain ORDER BY codigo
"""
_PREDECESSORES_SQL = _CHAIN_SQL.format(de="destino", para="origem")
_DEPENDENTES_SQL = _CHAIN_SQL.format(de="origem", para="destino")


# --- Normalização de JSONB malformado ---


def _ensure_list(value: Any) -> list:
    """Ensure value is a list (handles malformed JSONB data)."""
    if value is None:
        return []
    if isinstance(value, list):
        return value
    if isinstance(value, str):
        return [value] if value else []
    return [value]


def _ensure_dict(value: Any) -> dict:
    """Ensure value is a dict (handles malformed JSONB data)."""
    return value if isinstance(value, dict) else {}


# --- Mapeadores linha → modelo ---


def _to_evento(r: Row) -> EventoModel:
    return EventoModel(
        codigo=r["codigo"],
        desc=r["descricao"],
        status=r["status"] or "",
        prerequisitos=_ensure_list(r["prerequisitos"]),
        regras=_ensure_list(r["regras"]),
        relacoes=_ensure_dict(r["relacoes"]),
        notas=_ensure_list(r["notas"]),
    )


def _to_evento_summary(r: Row) -> EventoSummary:
    return EventoSummary(codigo=r["codigo"], desc=r["descricao"], status=r["status"] or "")


def _to_campo(r: Row) -> CampoXSD:
    return CampoXSD(
        nome=r["nome"],
        tipo=r["tipo"] or "E",
        ocorrencia=r["ocorrencia"] or "1..1",
        obrig="Sim" if r["obrigatorio"] else "Não",
        parent=r["parent"] or "",
        desc=r["descricao"] or "",
        validacao=r["validacao"] or "",
        valores=r["valores"] or [],
    )


def _to_regra(r: Row) -> RegraModel:
    return RegraModel(
        nome=r["nome"],
        desc=r["descricao"] or "",
        eventos=r["eventos"] or [],
        campos=r["campos"] or [],
        condicao=r["condicao"],
    )


def _to_tabela_summary(r: Row) -> TabelaSummary:
    return TabelaSummary(nome=r["nome"], desc=r["descricao"], count_valores=r["count_valores"] or 0)


def _to_enum(r: Row) -> EnumModel:
    return EnumModel(
        nome=r["nome"], desc=r["descricao"], fonte=r["fonte"], valores=r["valores"] or []
    )


def _to_mos(r: Row) -> MosSecao:
    return MosSecao(
        evento_codigo=r["evento_codigo"],
        parte=r["parte"],
        heading=r["heading"],
        conteudo=r["conteudo"],
        ordem=r["ordem"],
    )


def _to_nt(r: Row) -> NTModel:
    return NTModel(
        nome=r["nome"],
        titulo=r["titulo"],
        data_publicacao=r["data_publicacao"],
        conteudo=r["conteudo"],
    )


def _to_versao(r: Row) -> VersaoModel:
    return VersaoModel(
        versao=r["versao"], data_vigencia=r["data_vigencia"], changelog=r["changelog"]
    )


_CAMPO_COLS = "nome, tipo, ocorrencia, obrigatorio, parent, descricao, validacao, valores"
_REGRA_COLS = "nome, descricao, eventos, campos, condicao"
_TABELA_SUMMARY_COLS = "nome, descricao, jsonb_array_length(valores) AS count_valores"
_MOS_COLS = "evento_codigo, parte, heading, conteudo, ordem"


class EsocialRepository:
    """Repository para acesso aos dados eSocial.

    Injeção de dependência: recebe adapter no construtor.
    Buscas por nome/código são case-insensitive.
    """

    def __init__(self, adapter: PostgresAdapter) -> None:
        self.db = adapter

    # --- Helpers ---

    async def _similares(self, table: str, col: str, termo: str, limit: int) -> list[str]:
        """Nomes similares via pg_trgm. table/col devem ser constantes internas."""
        rows = await self.db.query_all(_SIMILARES_SQL.format(table=table, col=col), (termo, limit))
        return [r[col] for r in rows]

    # --- Eventos ---

    async def get_evento(self, codigo: str) -> EventoModel | None:
        """Retorna evento por código (ex: S-1200)."""
        row = await self.db.query_one(
            """
            SELECT codigo, descricao, status, prerequisitos, regras, relacoes, notas
            FROM eventos
            WHERE UPPER(codigo) = UPPER($1)
            """,
            (codigo,),
        )
        return _to_evento(row) if row else None

    async def list_eventos(self) -> list[EventoSummary]:
        """Lista todos os eventos ordenados por código."""
        rows = await self.db.query_all(
            "SELECT codigo, descricao, status FROM eventos ORDER BY codigo"
        )
        return [_to_evento_summary(r) for r in rows]

    async def get_eventos_similares(self, codigo: str, limit: int = 3) -> list[str]:
        """Retorna eventos com código similar usando pg_trgm."""
        return await self._similares("eventos", "codigo", codigo, limit)

    # --- XSD ---

    async def get_xsd_campos(self, evento: str) -> list[CampoXSD]:
        """Retorna campos XSD de um evento."""
        rows = await self.db.query_all(
            f"""
            SELECT {_CAMPO_COLS}
            FROM campos_xsd
            WHERE UPPER(evento_codigo) = UPPER($1)
            ORDER BY parent, nome
            """,
            (evento,),
        )
        return [_to_campo(r) for r in rows]

    async def busca_campo(self, campo: str) -> list[tuple[str, CampoXSD]]:
        """Busca campo por nome em todos eventos. ILIKE para match parcial."""
        rows = await self.db.query_all(
            f"""
            SELECT evento_codigo, {_CAMPO_COLS}
            FROM campos_xsd
            WHERE nome ILIKE '%' || $1 || '%'
            ORDER BY evento_codigo, parent, nome
            LIMIT 100
            """,
            (campo,),
        )
        return [(r["evento_codigo"], _to_campo(r)) for r in rows]

    # --- Regras ---

    async def get_regra(self, nome: str) -> RegraModel | None:
        """Retorna regra por nome (ex: REGRA_VALIDA_CPF)."""
        row = await self.db.query_one(
            f"SELECT {_REGRA_COLS} FROM regras WHERE UPPER(nome) = UPPER($1)", (nome,)
        )
        return _to_regra(row) if row else None

    async def list_regras(self) -> list[RegraSummary]:
        """Lista todas as regras ordenadas por nome."""
        rows = await self.db.query_all("SELECT nome, descricao FROM regras ORDER BY nome")
        return [RegraSummary(nome=r["nome"], desc=r["descricao"] or "") for r in rows]

    async def get_regras_by_evento(self, evento: str) -> list[RegraModel]:
        """Retorna regras aplicáveis a um evento."""
        rows = await self.db.query_all(
            f"SELECT {_REGRA_COLS} FROM regras {_WHERE_EVENTO_IN_JSONB} ORDER BY nome",
            (evento,),
        )
        return [_to_regra(r) for r in rows]

    async def get_regras_similares(self, nome: str, limit: int = 3) -> list[str]:
        """Retorna regras com nome similar usando pg_trgm."""
        return await self._similares("regras", "nome", nome, limit)

    # --- Tabelas ---

    async def get_tabela(self, nome: str) -> TabelaModel | None:
        """Retorna tabela de domínio por nome (ex: Tabela-03)."""
        row = await self.db.query_one(
            """
            SELECT nome, descricao, valores, eventos
            FROM tabelas_dominio
            WHERE UPPER(nome) = UPPER($1)
            """,
            (nome,),
        )
        if not row:
            return None
        return TabelaModel(
            nome=row["nome"],
            desc=row["descricao"],
            valores=row["valores"] or [],
            eventos=row["eventos"] or [],
        )

    async def list_tabelas(self) -> list[TabelaSummary]:
        """Lista todas as tabelas de domínio ordenadas por nome."""
        rows = await self.db.query_all(
            f"SELECT {_TABELA_SUMMARY_COLS} FROM tabelas_dominio ORDER BY nome"
        )
        return [_to_tabela_summary(r) for r in rows]

    async def get_tabelas_by_evento(self, evento: str) -> list[TabelaSummary]:
        """Retorna tabelas referenciadas por um evento."""
        rows = await self.db.query_all(
            f"SELECT {_TABELA_SUMMARY_COLS} FROM tabelas_dominio {_WHERE_EVENTO_IN_JSONB} ORDER BY nome",
            (evento,),
        )
        return [_to_tabela_summary(r) for r in rows]

    async def get_tabelas_similares(self, nome: str, limit: int = 3) -> list[str]:
        """Retorna tabelas com nome similar usando pg_trgm."""
        return await self._similares("tabelas_dominio", "nome", nome, limit)

    # --- Enums ---

    async def get_enum(self, nome: str) -> EnumModel | None:
        """Retorna enum por nome (ex: tpInsc)."""
        row = await self.db.query_one(
            "SELECT nome, descricao, fonte, valores FROM enums WHERE UPPER(nome) = UPPER($1)",
            (nome,),
        )
        return _to_enum(row) if row else None

    async def list_enums(self) -> list[EnumSummary]:
        """Lista todos os enums ordenados por nome."""
        rows = await self.db.query_all("SELECT nome, descricao FROM enums ORDER BY nome")
        return [EnumSummary(nome=r["nome"], desc=r["descricao"]) for r in rows]

    async def get_enum_by_campo(self, campo: str) -> EnumModel | None:
        """Retorna enum cujo nome é igual a ou contém o nome do campo."""
        row = await self.db.query_one(
            """
            SELECT nome, descricao, fonte, valores
            FROM enums
            WHERE UPPER(nome) = UPPER($1)
               OR UPPER(nome) LIKE '%' || UPPER($1) || '%'
            LIMIT 1
            """,
            (campo,),
        )
        return _to_enum(row) if row else None

    async def get_enums_similares(self, nome: str, limit: int = 3) -> list[str]:
        """Retorna enums com nome similar usando pg_trgm."""
        return await self._similares("enums", "nome", nome, limit)

    # --- Tipos ---

    async def get_tipo(self, nome: str) -> TipoModel | None:
        """Retorna tipo XSD por nome (ex: TS_cpfTrab)."""
        row = await self.db.query_one(
            """
            SELECT nome, doc, base_type, pattern, min_length, max_length, length, enumerations
            FROM tipos
            WHERE UPPER(nome) = UPPER($1)
            """,
            (nome,),
        )
        if not row:
            return None
        return TipoModel(**{**row, "enumerations": row["enumerations"] or []})

    async def list_tipos(self) -> list[TipoSummary]:
        """Lista todos os tipos XSD ordenados por nome."""
        rows = await self.db.query_all("SELECT nome, base_type FROM tipos ORDER BY nome")
        return [TipoSummary(nome=r["nome"], base_type=r["base_type"]) for r in rows]

    async def get_tipos_similares(self, nome: str, limit: int = 3) -> list[str]:
        """Retorna tipos com nome similar usando pg_trgm."""
        return await self._similares("tipos", "nome", nome, limit)

    # --- MOS ---

    async def get_mos(self, evento: str) -> list[MosSecao]:
        """Retorna seções do MOS para um evento."""
        rows = await self.db.query_all(
            f"""
            SELECT {_MOS_COLS}
            FROM mos_secoes
            WHERE UPPER(evento_codigo) = UPPER($1)
            ORDER BY ordem, heading
            """,
            (evento,),
        )
        return [_to_mos(r) for r in rows]

    async def busca_mos(self, query: str) -> list[MosSecao]:
        """Busca FTS no conteúdo do MOS."""
        rows = await self.db.query_all(
            f"""
            SELECT {_MOS_COLS}, ts_rank(tsv, {_TSQUERY}) AS rank
            FROM mos_secoes
            WHERE tsv @@ {_TSQUERY}
            ORDER BY rank DESC
            LIMIT 20
            """,
            (query,),
        )
        return [_to_mos(r) for r in rows]

    # --- Relações ---

    async def get_relacoes(self, evento: str) -> list[RelacaoModel]:
        """Retorna relações diretas de um evento (predecessores e dependentes imediatos)."""
        rows = await self.db.query_all(
            """
            SELECT evento_origem, evento_destino, tipo
            FROM relacoes_eventos
            WHERE UPPER(evento_origem) = UPPER($1) OR UPPER(evento_destino) = UPPER($1)
            ORDER BY tipo, evento_destino
            """,
            (evento,),
        )
        return [RelacaoModel(**r) for r in rows]

    async def get_relacoes_chain(self, evento: str) -> RelacaoChain:
        """Retorna cadeia completa de dependências (fecho transitivo, até 10 níveis)."""
        pred_rows = await self.db.query_all(_PREDECESSORES_SQL, (evento,))
        dep_rows = await self.db.query_all(_DEPENDENTES_SQL, (evento,))
        return RelacaoChain(
            evento=evento.upper(),
            predecessores=[r["codigo"] for r in pred_rows],
            dependentes=[r["codigo"] for r in dep_rows],
        )

    # --- NTs ---

    async def get_nt(self, nome: str) -> NTModel | None:
        """Retorna nota técnica por nome (ex: NT-01-2024)."""
        row = await self.db.query_one(
            "SELECT nome, titulo, data_publicacao, conteudo FROM nts WHERE UPPER(nome) = UPPER($1)",
            (nome,),
        )
        return _to_nt(row) if row else None

    async def list_nts(self) -> list[NTSummary]:
        """Lista todas as NTs ordenadas por data_publicacao desc."""
        rows = await self.db.query_all(
            """
            SELECT nome, titulo, data_publicacao
            FROM nts
            ORDER BY data_publicacao DESC NULLS LAST, nome
            """
        )
        return [NTSummary(**r) for r in rows]

    async def busca_nts(self, query: str) -> list[NTModel]:
        """Busca FTS nas NTs (nome + título)."""
        rows = await self.db.query_all(
            f"""
            SELECT nome, titulo, data_publicacao, conteudo, ts_rank(tsv, {_TSQUERY}) AS rank
            FROM nts
            WHERE tsv @@ {_TSQUERY}
            ORDER BY rank DESC
            LIMIT 20
            """,
            (query,),
        )
        return [_to_nt(r) for r in rows]

    async def get_nts_similares(self, nome: str, limit: int = 3) -> list[str]:
        """Retorna NTs com nome similar usando pg_trgm."""
        return await self._similares("nts", "nome", nome, limit)

    # --- Versões ---

    async def get_versao_atual(self) -> VersaoModel | None:
        """Retorna versão atual (mais recente por data_vigencia)."""
        row = await self.db.query_one(
            """
            SELECT versao, data_vigencia, changelog
            FROM versoes
            ORDER BY data_vigencia DESC NULLS LAST
            LIMIT 1
            """
        )
        return _to_versao(row) if row else None

    async def list_versoes(self) -> list[VersaoModel]:
        """Lista todas as versões (mais recente primeiro)."""
        rows = await self.db.query_all(
            """
            SELECT versao, data_vigencia, changelog
            FROM versoes
            ORDER BY data_vigencia DESC NULLS LAST, versao DESC
            """
        )
        return [_to_versao(r) for r in rows]

    async def get_diff_versoes(self, de: str, para: str) -> dict | None:
        """Retorna o changelog da versão destino (`para`), ou None se não houver.

        `de` é aceito por compatibilidade da API; o changelog armazenado em cada
        versão já descreve as mudanças desde a anterior.
        """
        row = await self.db.query_one(
            "SELECT changelog FROM versoes WHERE UPPER(versao) = UPPER($1)", (para,)
        )
        if not row or not row["changelog"]:
            return None
        return row["changelog"]

    # --- Busca multi-tabela ---

    async def busca_vetorial_multi(self, embedding: list[float], limit: int = 10) -> list[dict]:
        """Busca por similaridade coseno em todas as tabelas com embedding."""
        emb_str = "[" + ",".join(str(x) for x in embedding) + "]"
        return await self.db.query_all(_VETORIAL_MULTI_SQL, (emb_str, limit))

    async def busca_fts_multi(self, query: str, limit: int = 10) -> list[dict]:
        """Busca FTS (plainto_tsquery) em todas as tabelas pesquisáveis."""
        return await self.db.query_all(_FTS_MULTI_SQL, (query, limit))

    async def busca_hibrida_v2(
        self, query: str, embedding: list[float] | None, limit: int = 10
    ) -> list[dict]:
        """Busca híbrida: vetorial + FTS combinadas por Reciprocal Rank Fusion."""
        if embedding:
            fts_results, vec_results = await asyncio.gather(
                self.busca_fts_multi(query, limit * 2),
                self.busca_vetorial_multi(embedding, limit * 2),
            )
        else:
            fts_results = await self.busca_fts_multi(query, limit * 2)
            vec_results = []

        return self._rrf_merge(fts_results, vec_results, k=60)[:limit]

    @staticmethod
    def _rrf_merge(fts: list[dict], vec: list[dict], k: int = 60) -> list[dict]:
        """Reciprocal Rank Fusion: score = sum(1 / (k + rank)).

        Combina rankings de FTS e vetorial dando peso igual a ambos.
        Aceita 'tabela' ou 'modulo' como chave de identificação.
        Item exibido: o do FTS (última ocorrência) e, se ausente, o do vetorial.
        """
        scores: dict[str, float] = {}
        items: dict[str, dict] = {}

        for is_fts, ranking in ((True, fts), (False, vec)):
            for rank, item in enumerate(ranking, start=1):
                tabela = item.get("tabela") or item.get("modulo") or "?"
                key = f"{tabela}:{item['ref']}"
                scores[key] = scores.get(key, 0) + 1 / (k + rank)
                if is_fts:
                    items[key] = item
                else:
                    items.setdefault(key, item)

        sorted_keys = sorted(scores, key=scores.__getitem__, reverse=True)
        return [{**items[x], "score": scores[x], "rrf_score": scores[x]} for x in sorted_keys]

    # --- Sumário ---

    async def get_sumario(self) -> dict[str, int]:
        """Retorna contagem de eventos, regras, tabelas, enums e tipos."""
        row = await self.db.query_one(
            """
            SELECT
                (SELECT COUNT(*) FROM eventos) AS eventos,
                (SELECT COUNT(*) FROM regras) AS regras,
                (SELECT COUNT(*) FROM tabelas_dominio) AS tabelas,
                (SELECT COUNT(*) FROM enums) AS enums,
                (SELECT COUNT(*) FROM tipos) AS tipos
            """
        )
        return row or {"eventos": 0, "regras": 0, "tabelas": 0, "enums": 0, "tipos": 0}
