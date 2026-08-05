"""Repository layer for eSocial data access.

Abstrai acesso a dados e lógica de queries (Req 16.1).
Recebe PostgresAdapter via injeção de dependência.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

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


class EsocialRepository:
    """Repository para acesso aos dados eSocial.

    Injeção de dependência: recebe adapter no construtor.
    Métodos stub até models serem implementados (task 3.2).
    """

    def __init__(self, adapter: PostgresAdapter) -> None:
        self.db = adapter

    # --- Helpers ---

    @staticmethod
    def _ensure_list(value) -> list:
        """Ensure value is a list (handles malformed JSONB data)."""
        if value is None:
            return []
        if isinstance(value, list):
            return value
        if isinstance(value, str):
            return [value] if value else []
        return [value]

    @staticmethod
    def _ensure_dict(value) -> dict:
        """Ensure value is a dict (handles malformed JSONB data)."""
        if value is None:
            return {}
        if isinstance(value, dict):
            return value
        return {}

    # --- Eventos ---

    async def get_evento(self, codigo: str) -> EventoModel | None:
        """Retorna evento por código (ex: S-1200). Case-insensitive."""
        sql = """
            SELECT codigo, descricao, status, prerequisitos, regras, relacoes, notas
            FROM eventos
            WHERE UPPER(codigo) = UPPER($1)
        """
        row = await self.db.query_one(sql, (codigo,))
        if not row:
            return None
        return EventoModel(
            codigo=row["codigo"],
            desc=row["descricao"],
            status=row["status"] or "",
            prerequisitos=self._ensure_list(row["prerequisitos"]),
            regras=self._ensure_list(row["regras"]),
            relacoes=self._ensure_dict(row["relacoes"]),
            notas=self._ensure_list(row["notas"]),
        )

    async def list_eventos(self) -> list[EventoSummary]:
        """Lista todos os eventos ordenados por código."""
        sql = """
            SELECT codigo, descricao, status
            FROM eventos
            ORDER BY codigo
        """
        rows = await self.db.query_all(sql)
        return [
            EventoSummary(
                codigo=r["codigo"],
                desc=r["descricao"],
                status=r["status"] or "",
            )
            for r in rows
        ]

    async def get_eventos_similares(self, codigo: str, limit: int = 3) -> list[str]:
        """Retorna eventos com código similar usando pg_trgm."""
        sql = """
            SELECT codigo
            FROM eventos
            WHERE codigo % $1 OR codigo ILIKE '%' || $1 || '%'
            ORDER BY similarity(codigo, $1) DESC
            LIMIT $2
        """
        rows = await self.db.query_all(sql, (codigo, limit))
        return [r["codigo"] for r in rows]

    # --- XSD ---

    async def get_xsd_campos(self, evento: str) -> list[CampoXSD]:
        """Retorna campos XSD de um evento. Case-insensitive."""
        sql = """
            SELECT nome, tipo, ocorrencia, obrigatorio, parent, descricao, validacao, valores
            FROM campos_xsd
            WHERE UPPER(evento_codigo) = UPPER($1)
            ORDER BY parent, nome
        """
        rows = await self.db.query_all(sql, (evento,))
        return [
            CampoXSD(
                nome=r["nome"],
                tipo=r["tipo"] or "E",
                ocorrencia=r["ocorrencia"] or "1..1",
                obrig="Sim" if r["obrigatorio"] else "Não",
                parent=r["parent"] or "",
                desc=r["descricao"] or "",
                validacao=r["validacao"] or "",
                valores=r["valores"] or [],
            )
            for r in rows
        ]

    async def busca_campo(self, campo: str) -> list[tuple[str, CampoXSD]]:
        """Busca campo por nome em todos eventos. ILIKE para match parcial."""
        sql = """
            SELECT evento_codigo, nome, tipo, ocorrencia, obrigatorio, parent, descricao, validacao, valores
            FROM campos_xsd
            WHERE nome ILIKE '%' || $1 || '%'
            ORDER BY evento_codigo, parent, nome
            LIMIT 100
        """
        rows = await self.db.query_all(sql, (campo,))
        return [
            (
                r["evento_codigo"],
                CampoXSD(
                    nome=r["nome"],
                    tipo=r["tipo"] or "E",
                    ocorrencia=r["ocorrencia"] or "1..1",
                    obrig="Sim" if r["obrigatorio"] else "Não",
                    parent=r["parent"] or "",
                    desc=r["descricao"] or "",
                    validacao=r["validacao"] or "",
                    valores=r["valores"] or [],
                ),
            )
            for r in rows
        ]

    # --- Regras ---

    async def get_regra(self, nome: str) -> RegraModel | None:
        """Retorna regra por nome (ex: REGRA_VALIDA_CPF). Case-insensitive."""
        sql = """
            SELECT nome, descricao, eventos, campos, condicao
            FROM regras
            WHERE UPPER(nome) = UPPER($1)
        """
        row = await self.db.query_one(sql, (nome,))
        if not row:
            return None
        return RegraModel(
            nome=row["nome"],
            desc=row["descricao"] or "",
            eventos=row["eventos"] or [],
            campos=row["campos"] or [],
            condicao=row["condicao"],
        )

    async def list_regras(self) -> list[RegraSummary]:
        """Lista todas as regras ordenadas por nome."""
        sql = """
            SELECT nome, descricao
            FROM regras
            ORDER BY nome
        """
        rows = await self.db.query_all(sql)
        return [
            RegraSummary(nome=r["nome"], desc=r["descricao"] or "")
            for r in rows
        ]

    async def get_regras_by_evento(self, evento: str) -> list[RegraModel]:
        """Retorna regras aplicáveis a um evento. Case-insensitive."""
        sql = """
            SELECT nome, descricao, eventos, campos, condicao
            FROM regras
            WHERE EXISTS (
                SELECT 1 FROM jsonb_array_elements_text(eventos) AS e
                WHERE UPPER(e) = UPPER($1)
            )
            ORDER BY nome
        """
        rows = await self.db.query_all(sql, (evento,))
        return [
            RegraModel(
                nome=r["nome"],
                desc=r["descricao"] or "",
                eventos=r["eventos"] or [],
                campos=r["campos"] or [],
                condicao=r["condicao"],
            )
            for r in rows
        ]

    async def get_regras_similares(self, nome: str, limit: int = 3) -> list[str]:
        """Retorna regras com nome similar usando pg_trgm."""
        sql = """
            SELECT nome
            FROM regras
            WHERE nome % $1 OR nome ILIKE '%' || $1 || '%'
            ORDER BY similarity(nome, $1) DESC
            LIMIT $2
        """
        rows = await self.db.query_all(sql, (nome, limit))
        return [r["nome"] for r in rows]

    # --- Tabelas ---

    async def get_tabela(self, nome: str) -> TabelaModel | None:
        """Retorna tabela de domínio por nome (ex: Tabela-03). Case-insensitive."""
        sql = """
            SELECT nome, descricao, valores, eventos
            FROM tabelas_dominio
            WHERE UPPER(nome) = UPPER($1)
        """
        row = await self.db.query_one(sql, (nome,))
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
        sql = """
            SELECT nome, descricao, jsonb_array_length(valores) AS count_valores
            FROM tabelas_dominio
            ORDER BY nome
        """
        rows = await self.db.query_all(sql)
        return [
            TabelaSummary(nome=r["nome"], desc=r["descricao"], count_valores=r["count_valores"] or 0)
            for r in rows
        ]

    async def get_tabelas_by_evento(self, evento: str) -> list[TabelaSummary]:
        """Retorna tabelas referenciadas por um evento. Case-insensitive."""
        sql = """
            SELECT nome, descricao, jsonb_array_length(valores) AS count_valores
            FROM tabelas_dominio
            WHERE EXISTS (
                SELECT 1 FROM jsonb_array_elements_text(eventos) AS e
                WHERE UPPER(e) = UPPER($1)
            )
            ORDER BY nome
        """
        rows = await self.db.query_all(sql, (evento,))
        return [
            TabelaSummary(nome=r["nome"], desc=r["descricao"], count_valores=r["count_valores"] or 0)
            for r in rows
        ]

    async def get_tabelas_similares(self, nome: str, limit: int = 3) -> list[str]:
        """Retorna tabelas com nome similar usando pg_trgm."""
        sql = """
            SELECT nome
            FROM tabelas_dominio
            WHERE nome % $1 OR nome ILIKE '%' || $1 || '%'
            ORDER BY similarity(nome, $1) DESC
            LIMIT $2
        """
        rows = await self.db.query_all(sql, (nome, limit))
        return [r["nome"] for r in rows]

    # --- Enums ---

    async def get_enum(self, nome: str) -> EnumModel | None:
        """Retorna enum por nome (ex: tpInsc). Case-insensitive."""
        sql = """
            SELECT nome, descricao, fonte, valores
            FROM enums
            WHERE UPPER(nome) = UPPER($1)
        """
        row = await self.db.query_one(sql, (nome,))
        if not row:
            return None
        return EnumModel(
            nome=row["nome"],
            desc=row["descricao"],
            fonte=row["fonte"],
            valores=row["valores"] or [],
        )

    async def list_enums(self) -> list[EnumSummary]:
        """Lista todos os enums ordenados por nome."""
        sql = """
            SELECT nome, descricao
            FROM enums
            ORDER BY nome
        """
        rows = await self.db.query_all(sql)
        return [
            EnumSummary(nome=r["nome"], desc=r["descricao"])
            for r in rows
        ]

    async def get_enum_by_campo(self, campo: str) -> EnumModel | None:
        """Retorna enum associado a um campo via busca em campos_xsd.valores."""
        # Busca campo com enum inline ou lookup em tabela enums por nome similar
        sql = """
            SELECT e.nome, e.descricao, e.fonte, e.valores
            FROM enums e
            WHERE UPPER(e.nome) = UPPER($1)
               OR UPPER(e.nome) LIKE '%' || UPPER($1) || '%'
            LIMIT 1
        """
        row = await self.db.query_one(sql, (campo,))
        if not row:
            return None
        return EnumModel(
            nome=row["nome"],
            desc=row["descricao"],
            fonte=row["fonte"],
            valores=row["valores"] or [],
        )

    async def get_enums_similares(self, nome: str, limit: int = 3) -> list[str]:
        """Retorna enums com nome similar usando pg_trgm."""
        sql = """
            SELECT nome
            FROM enums
            WHERE nome % $1 OR nome ILIKE '%' || $1 || '%'
            ORDER BY similarity(nome, $1) DESC
            LIMIT $2
        """
        rows = await self.db.query_all(sql, (nome, limit))
        return [r["nome"] for r in rows]

    # --- Tipos ---

    async def get_tipo(self, nome: str) -> TipoModel | None:
        """Retorna tipo XSD por nome (ex: TS_cpfTrab). Case-insensitive."""
        sql = """
            SELECT nome, doc, base_type, pattern, min_length, max_length, length, enumerations
            FROM tipos
            WHERE UPPER(nome) = UPPER($1)
        """
        row = await self.db.query_one(sql, (nome,))
        if not row:
            return None
        return TipoModel(
            nome=row["nome"],
            doc=row["doc"],
            base_type=row["base_type"],
            pattern=row["pattern"],
            min_length=row["min_length"],
            max_length=row["max_length"],
            length=row["length"],
            enumerations=row["enumerations"] or [],
        )

    async def list_tipos(self) -> list[TipoSummary]:
        """Lista todos os tipos XSD ordenados por nome."""
        sql = """
            SELECT nome, base_type
            FROM tipos
            ORDER BY nome
        """
        rows = await self.db.query_all(sql)
        return [
            TipoSummary(nome=r["nome"], base_type=r["base_type"])
            for r in rows
        ]

    async def get_tipos_similares(self, nome: str, limit: int = 3) -> list[str]:
        """Retorna tipos com nome similar usando pg_trgm."""
        sql = """
            SELECT nome
            FROM tipos
            WHERE nome % $1 OR nome ILIKE '%' || $1 || '%'
            ORDER BY similarity(nome, $1) DESC
            LIMIT $2
        """
        rows = await self.db.query_all(sql, (nome, limit))
        return [r["nome"] for r in rows]

    # --- MOS ---

    async def get_mos(self, evento: str) -> list[MosSecao]:
        """Retorna seções do MOS para um evento. Case-insensitive."""
        sql = """
            SELECT evento_codigo, parte, heading, conteudo, ordem
            FROM mos_secoes
            WHERE UPPER(evento_codigo) = UPPER($1)
            ORDER BY ordem, heading
        """
        rows = await self.db.query_all(sql, (evento,))
        return [
            MosSecao(
                evento_codigo=r["evento_codigo"],
                parte=r["parte"],
                heading=r["heading"],
                conteudo=r["conteudo"],
                ordem=r["ordem"],
            )
            for r in rows
        ]

    async def busca_mos(self, query: str) -> list[MosSecao]:
        """Busca FTS no conteúdo do MOS usando plainto_tsquery."""
        sql = """
            SELECT evento_codigo, parte, heading, conteudo, ordem,
                   ts_rank(tsv, plainto_tsquery('portuguese', $1)) AS rank
            FROM mos_secoes
            WHERE tsv @@ plainto_tsquery('portuguese', $1)
            ORDER BY rank DESC
            LIMIT 20
        """
        rows = await self.db.query_all(sql, (query,))
        return [
            MosSecao(
                evento_codigo=r["evento_codigo"],
                parte=r["parte"],
                heading=r["heading"],
                conteudo=r["conteudo"],
                ordem=r["ordem"],
            )
            for r in rows
        ]

    # --- Relações ---

    async def get_relacoes(self, evento: str) -> list[RelacaoModel]:
        """Retorna relações diretas de um evento (predecessores e dependentes imediatos)."""
        sql = """
            SELECT evento_origem, evento_destino, tipo
            FROM relacoes_eventos
            WHERE UPPER(evento_origem) = UPPER($1) OR UPPER(evento_destino) = UPPER($1)
            ORDER BY tipo, evento_destino
        """
        rows = await self.db.query_all(sql, (evento,))
        return [
            RelacaoModel(
                evento_origem=r["evento_origem"],
                evento_destino=r["evento_destino"],
                tipo=r["tipo"],
            )
            for r in rows
        ]

    async def get_relacoes_chain(self, evento: str) -> RelacaoChain:
        """Retorna cadeia completa de dependências (transitive closure).

        Usa CTE recursivo para encontrar todos predecessores e dependentes.
        """
        # CTE recursivo para predecessores (eventos dos quais dependo)
        sql_pred = """
            WITH RECURSIVE chain AS (
                -- Base: predecessores diretos
                SELECT evento_origem AS codigo, 1 AS depth
                FROM relacoes_eventos
                WHERE UPPER(evento_destino) = UPPER($1)
                  AND tipo = 'predecessor'

                UNION

                -- Recursivo: predecessores dos predecessores
                SELECT r.evento_origem, c.depth + 1
                FROM relacoes_eventos r
                JOIN chain c ON UPPER(r.evento_destino) = UPPER(c.codigo)
                WHERE r.tipo = 'predecessor' AND c.depth < 10
            )
            SELECT DISTINCT codigo FROM chain ORDER BY codigo
        """
        pred_rows = await self.db.query_all(sql_pred, (evento,))
        predecessores = [r["codigo"] for r in pred_rows]

        # CTE recursivo para dependentes (eventos que dependem de mim)
        sql_dep = """
            WITH RECURSIVE chain AS (
                -- Base: dependentes diretos
                SELECT evento_destino AS codigo, 1 AS depth
                FROM relacoes_eventos
                WHERE UPPER(evento_origem) = UPPER($1)
                  AND tipo = 'predecessor'

                UNION

                -- Recursivo: dependentes dos dependentes
                SELECT r.evento_destino, c.depth + 1
                FROM relacoes_eventos r
                JOIN chain c ON UPPER(r.evento_origem) = UPPER(c.codigo)
                WHERE r.tipo = 'predecessor' AND c.depth < 10
            )
            SELECT DISTINCT codigo FROM chain ORDER BY codigo
        """
        dep_rows = await self.db.query_all(sql_dep, (evento,))
        dependentes = [r["codigo"] for r in dep_rows]

        return RelacaoChain(
            evento=evento.upper(),
            predecessores=predecessores,
            dependentes=dependentes,
        )

    # --- NTs ---

    async def get_nt(self, nome: str) -> NTModel | None:
        """Retorna nota técnica por nome (ex: NT-01-2024). Case-insensitive."""
        sql = """
            SELECT nome, titulo, data_publicacao, conteudo
            FROM nts
            WHERE UPPER(nome) = UPPER($1)
        """
        row = await self.db.query_one(sql, (nome,))
        if not row:
            return None
        return NTModel(
            nome=row["nome"],
            titulo=row["titulo"],
            data_publicacao=row["data_publicacao"],
            conteudo=row["conteudo"],
        )

    async def list_nts(self) -> list[NTSummary]:
        """Lista todas as NTs ordenadas por data_publicacao desc."""
        sql = """
            SELECT nome, titulo, data_publicacao
            FROM nts
            ORDER BY data_publicacao DESC NULLS LAST, nome
        """
        rows = await self.db.query_all(sql)
        return [
            NTSummary(
                nome=r["nome"],
                titulo=r["titulo"],
                data_publicacao=r["data_publicacao"],
            )
            for r in rows
        ]

    async def busca_nts(self, query: str) -> list[NTModel]:
        """Busca FTS no conteúdo das NTs usando plainto_tsquery."""
        sql = """
            SELECT nome, titulo, data_publicacao, conteudo,
                   ts_rank(tsv, plainto_tsquery('portuguese', $1)) AS rank
            FROM nts
            WHERE tsv @@ plainto_tsquery('portuguese', $1)
            ORDER BY rank DESC
            LIMIT 20
        """
        rows = await self.db.query_all(sql, (query,))
        return [
            NTModel(
                nome=r["nome"],
                titulo=r["titulo"],
                data_publicacao=r["data_publicacao"],
                conteudo=r["conteudo"],
            )
            for r in rows
        ]

    async def get_nts_similares(self, nome: str, limit: int = 3) -> list[str]:
        """Retorna NTs com nome similar usando pg_trgm."""
        sql = """
            SELECT nome
            FROM nts
            WHERE nome % $1 OR nome ILIKE '%' || $1 || '%'
            ORDER BY similarity(nome, $1) DESC
            LIMIT $2
        """
        rows = await self.db.query_all(sql, (nome, limit))
        return [r["nome"] for r in rows]

    # --- Versões ---

    async def get_versao_atual(self) -> VersaoModel | None:
        """Retorna versão atual (mais recente por data_vigencia)."""
        sql = """
            SELECT versao, data_vigencia, changelog
            FROM versoes
            ORDER BY data_vigencia DESC NULLS LAST
            LIMIT 1
        """
        row = await self.db.query_one(sql)
        if not row:
            return None
        return VersaoModel(
            versao=row["versao"],
            data_vigencia=row["data_vigencia"],
            changelog=row["changelog"],
        )

    async def list_versoes(self) -> list[VersaoModel]:
        """Lista todas as versões em ordem cronológica (mais recente primeiro)."""
        sql = """
            SELECT versao, data_vigencia, changelog
            FROM versoes
            ORDER BY data_vigencia DESC NULLS LAST, versao DESC
        """
        rows = await self.db.query_all(sql)
        return [
            VersaoModel(
                versao=r["versao"],
                data_vigencia=r["data_vigencia"],
                changelog=r["changelog"],
            )
            for r in rows
        ]

    async def get_diff_versoes(self, de: str, para: str) -> dict | None:
        """Retorna changelog entre duas versões.

        Busca na versão destino o changelog que contém as mudanças desde a origem.
        Se não houver changelog específico, retorna None.
        """
        sql = """
            SELECT changelog
            FROM versoes
            WHERE UPPER(versao) = UPPER($1)
        """
        row = await self.db.query_one(sql, (para,))
        if not row or not row["changelog"]:
            return None
        return row["changelog"]

    # --- Busca Vetorial ---

    async def busca_vetorial_multi(
        self, embedding: list[float], limit: int = 10
    ) -> list[dict]:
        """Busca vetorial em múltiplas tabelas.

        Busca por similaridade coseno nas tabelas com embeddings.
        Retorna resultados unificados e rankeados.
        """
        # Converter embedding para string de array PG
        emb_str = "[" + ",".join(str(x) for x in embedding) + "]"

        # Query unificada em todas tabelas com embedding
        sql = """
            WITH resultados AS (
                -- Eventos
                SELECT 'eventos' AS tabela, codigo AS ref, descricao AS preview,
                       1 - (embedding <=> $1::vector) AS score
                FROM eventos WHERE embedding IS NOT NULL

                UNION ALL

                -- Campos XSD
                SELECT 'campos_xsd', evento_codigo || '.' || nome, descricao,
                       1 - (embedding <=> $1::vector)
                FROM campos_xsd WHERE embedding IS NOT NULL

                UNION ALL

                -- Regras
                SELECT 'regras', nome, descricao,
                       1 - (embedding <=> $1::vector)
                FROM regras WHERE embedding IS NOT NULL

                UNION ALL

                -- Tabelas de domínio
                SELECT 'tabelas', nome, descricao,
                       1 - (embedding <=> $1::vector)
                FROM tabelas_dominio WHERE embedding IS NOT NULL

                UNION ALL

                -- Enums
                SELECT 'enums', nome, descricao,
                       1 - (embedding <=> $1::vector)
                FROM enums WHERE embedding IS NOT NULL

                UNION ALL

                -- Tipos
                SELECT 'tipos', nome, doc,
                       1 - (embedding <=> $1::vector)
                FROM tipos WHERE embedding IS NOT NULL

                UNION ALL

                -- MOS
                SELECT 'mos', evento_codigo || ' - ' || heading, LEFT(conteudo, 200),
                       1 - (embedding <=> $1::vector)
                FROM mos_secoes WHERE embedding IS NOT NULL
            )
            SELECT tabela, ref, preview, score
            FROM resultados
            WHERE score > 0.2  -- threshold baixo, deixa RRF filtrar
            ORDER BY score DESC
            LIMIT $2
        """

        rows = await self.db.query_all(sql, (emb_str, limit))
        return [dict(r) for r in rows]

    async def busca_fts_multi(self, query: str, limit: int = 10) -> list[dict]:
        """Busca FTS em múltiplas tabelas.

        Usa plainto_tsquery para busca textual tolerante.
        """
        sql = """
            WITH resultados AS (
                -- Eventos
                SELECT 'eventos' AS tabela, codigo AS ref, descricao AS preview,
                       ts_rank(to_tsvector('portuguese', COALESCE(descricao, '')), 
                               plainto_tsquery('portuguese', $1)) AS score
                FROM eventos
                WHERE to_tsvector('portuguese', COALESCE(descricao, '')) @@ plainto_tsquery('portuguese', $1)

                UNION ALL

                -- Campos XSD
                SELECT 'campos_xsd', evento_codigo || '.' || nome, descricao,
                       ts_rank(to_tsvector('portuguese', COALESCE(descricao, '')), 
                               plainto_tsquery('portuguese', $1))
                FROM campos_xsd
                WHERE to_tsvector('portuguese', COALESCE(descricao, '')) @@ plainto_tsquery('portuguese', $1)

                UNION ALL

                -- Regras
                SELECT 'regras', nome, descricao,
                       ts_rank(to_tsvector('portuguese', COALESCE(descricao, '')), 
                               plainto_tsquery('portuguese', $1))
                FROM regras
                WHERE to_tsvector('portuguese', COALESCE(descricao, '')) @@ plainto_tsquery('portuguese', $1)

                UNION ALL

                -- Tabelas de domínio
                SELECT 'tabelas', nome, descricao,
                       ts_rank(to_tsvector('portuguese', COALESCE(descricao, '')), 
                               plainto_tsquery('portuguese', $1))
                FROM tabelas_dominio
                WHERE to_tsvector('portuguese', COALESCE(descricao, '')) @@ plainto_tsquery('portuguese', $1)

                UNION ALL

                -- Enums
                SELECT 'enums', nome, descricao,
                       ts_rank(to_tsvector('portuguese', COALESCE(descricao, '')), 
                               plainto_tsquery('portuguese', $1))
                FROM enums
                WHERE to_tsvector('portuguese', COALESCE(descricao, '')) @@ plainto_tsquery('portuguese', $1)

                UNION ALL

                -- Tipos
                SELECT 'tipos', nome, doc,
                       ts_rank(to_tsvector('portuguese', COALESCE(doc, '')), 
                               plainto_tsquery('portuguese', $1))
                FROM tipos
                WHERE to_tsvector('portuguese', COALESCE(doc, '')) @@ plainto_tsquery('portuguese', $1)

                UNION ALL

                -- MOS
                SELECT 'mos', evento_codigo || ' - ' || heading, LEFT(conteudo, 200),
                       ts_rank(tsv, plainto_tsquery('portuguese', $1))
                FROM mos_secoes
                WHERE tsv @@ plainto_tsquery('portuguese', $1)
            )
            SELECT tabela, ref, preview, score
            FROM resultados
            ORDER BY score DESC
            LIMIT $2
        """

        rows = await self.db.query_all(sql, (query, limit))
        return [dict(r) for r in rows]

    async def busca_hibrida_v2(
        self, query: str, embedding: list[float] | None, limit: int = 10
    ) -> list[dict]:
        """Busca híbrida: vetorial + FTS com RRF merge.

        Combina resultados de busca vetorial e FTS usando Reciprocal Rank Fusion.
        """
        import asyncio

        # Busca paralela
        fts_task = self.busca_fts_multi(query, limit * 2)
        
        if embedding:
            vec_task = self.busca_vetorial_multi(embedding, limit * 2)
            fts_results, vec_results = await asyncio.gather(fts_task, vec_task)
        else:
            fts_results = await fts_task
            vec_results = []

        # RRF merge (k=60)
        merged = self._rrf_merge(fts_results, vec_results, k=60)
        return merged[:limit]

    @staticmethod
    def _rrf_merge(fts: list[dict], vec: list[dict], k: int = 60) -> list[dict]:
        """Reciprocal Rank Fusion: score = sum(1 / (k + rank)).
        
        Combina rankings de FTS e vetorial dando peso igual a ambos.
        Aceita 'tabela' ou 'modulo' como chave de identificação.
        """
        scores: dict[str, float] = {}
        items: dict[str, dict] = {}

        for rank, item in enumerate(fts, start=1):
            tabela = item.get("tabela") or item.get("modulo") or "?"
            key = f"{tabela}:{item['ref']}"
            scores[key] = scores.get(key, 0) + 1 / (k + rank)
            items[key] = item

        for rank, item in enumerate(vec, start=1):
            tabela = item.get("tabela") or item.get("modulo") or "?"
            key = f"{tabela}:{item['ref']}"
            scores[key] = scores.get(key, 0) + 1 / (k + rank)
            if key not in items:
                items[key] = item

        sorted_keys = sorted(scores.keys(), key=lambda x: scores[x], reverse=True)
        return [{**items[x], "score": scores[x], "rrf_score": scores[x]} for x in sorted_keys]

    # --- Sumário ---

    async def get_sumario(self) -> dict[str, int]:
        """Retorna stats: count de eventos, tabelas, regras, enums, tipos."""
        sql = """
            SELECT
                (SELECT COUNT(*) FROM eventos) AS eventos,
                (SELECT COUNT(*) FROM regras) AS regras,
                (SELECT COUNT(*) FROM tabelas_dominio) AS tabelas,
                (SELECT COUNT(*) FROM enums) AS enums,
                (SELECT COUNT(*) FROM tipos) AS tipos
        """
        row = await self.db.query_one(sql)
        return row or {"eventos": 0, "regras": 0, "tabelas": 0, "enums": 0, "tipos": 0}
