#!/usr/bin/env python3
"""Ingestão de dados JSON da MCP Node.js para PostgreSQL.

Script idempotente: usa UPSERT (INSERT ... ON CONFLICT DO UPDATE).
Pode ser executado múltiplas vezes sem duplicar dados.

Uso:
    python scripts/ingest.py [--data-dir PATH]

Requirements: 16.5, 18.1
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import sys
from dataclasses import dataclass
from pathlib import Path

import asyncpg
from dotenv import load_dotenv

# Caminho padrão dos JSONs da MCP Node.js  
DEFAULT_DATA_DIR = Path(__file__).parent.parent.parent / "mcps/esocial-knowledge/data"


@dataclass
class IngestStats:
    """Estatísticas de ingestão por tabela."""

    inserted: int = 0
    updated: int = 0
    errors: int = 0


class DataIngestor:
    """Ingere dados JSON no PostgreSQL usando batch UPSERT."""

    def __init__(self, pool: asyncpg.Pool, data_dir: Path) -> None:
        self.pool = pool
        self.data_dir = data_dir
        self.stats: dict[str, IngestStats] = {}

    def _load_json(self, filename: str) -> dict | list | None:
        """Carrega JSON do diretório de dados."""
        path = self.data_dir / filename
        if not path.exists():
            print(f"  ⚠ Arquivo não encontrado: {filename}")
            return None
        with path.open(encoding="utf-8") as f:
            return json.load(f)

    async def _execute_batch(
        self, table: str, records: list[tuple], sql: str, conflict_cols: list[str]
    ) -> IngestStats:
        """Executa batch UPSERT e retorna estatísticas."""
        stats = IngestStats()
        if not records:
            return stats

        async with self.pool.acquire() as conn:
            # executemany para batch
            for record in records:
                try:
                    result = await conn.execute(sql, *record)
                    # asyncpg retorna "INSERT 0 1" ou "UPDATE 1"
                    if "INSERT" in result:
                        stats.inserted += 1
                    else:
                        stats.updated += 1
                except asyncpg.PostgresError as e:
                    stats.errors += 1
                    print(f"    ✗ Erro ao inserir em {table}: {e}")

        return stats

    async def ingest_eventos(self) -> None:
        """Ingere eventos.json na tabela eventos."""
        print("📥 Ingerindo eventos...")
        data = self._load_json("eventos.json")
        if not data:
            return

        sql = """
            INSERT INTO eventos (codigo, descricao, status, prerequisitos, regras, relacoes, notas)
            VALUES ($1, $2, $3, $4, $5, $6, $7)
            ON CONFLICT (codigo) DO UPDATE SET
                descricao = EXCLUDED.descricao,
                status = EXCLUDED.status,
                prerequisitos = EXCLUDED.prerequisitos,
                regras = EXCLUDED.regras,
                relacoes = EXCLUDED.relacoes,
                notas = EXCLUDED.notas
        """

        records = []
        for codigo, evt in data.items():
            records.append((
                codigo,
                evt.get("desc", ""),
                evt.get("tipo", ""),
                json.dumps(evt.get("mos", [])),
                json.dumps(evt.get("regras", evt.get("xsd", []))),
                json.dumps({"tabelas": evt.get("tabelas", [])}),
                json.dumps([]),
            ))

        stats = await self._execute_batch("eventos", records, sql, ["codigo"])
        self.stats["eventos"] = stats
        print(f"  ✓ {stats.inserted} inseridos, {stats.updated} atualizados")

    async def ingest_campos_xsd(self) -> None:
        """Ingere xsd.json na tabela campos_xsd."""
        print("📥 Ingerindo campos XSD...")
        data = self._load_json("xsd.json")
        if not data:
            return

        sql = """
            INSERT INTO campos_xsd (evento_codigo, nome, tipo, ocorrencia, obrigatorio, parent, descricao, validacao, valores)
            VALUES ($1, $2, $3, $4, $5, $6, $7, $8, $9)
            ON CONFLICT (evento_codigo, nome, parent) DO UPDATE SET
                tipo = EXCLUDED.tipo,
                ocorrencia = EXCLUDED.ocorrencia,
                obrigatorio = EXCLUDED.obrigatorio,
                descricao = EXCLUDED.descricao,
                validacao = EXCLUDED.validacao,
                valores = EXCLUDED.valores
        """

        records = []
        for evento_codigo, evt_data in data.items():
            for campo in evt_data.get("campos", []):
                obrig = campo.get("obrig", "")
                is_obrig = obrig == "Sim"
                records.append((
                    evento_codigo,
                    campo.get("nome", ""),
                    campo.get("tipo", ""),
                    campo.get("ocorrencia", ""),
                    is_obrig,
                    campo.get("parent", ""),
                    campo.get("desc", ""),
                    campo.get("validacao", ""),
                    json.dumps(campo.get("valores", [])),
                ))

        stats = await self._execute_batch("campos_xsd", records, sql, ["evento_codigo", "nome", "parent"])
        self.stats["campos_xsd"] = stats
        print(f"  ✓ {stats.inserted} inseridos, {stats.updated} atualizados")

    async def ingest_regras(self) -> None:
        """Ingere regras.json na tabela regras."""
        print("📥 Ingerindo regras...")
        data = self._load_json("regras.json")
        if not data:
            return

        sql = """
            INSERT INTO regras (nome, descricao, eventos, campos, condicao)
            VALUES ($1, $2, $3, $4, $5)
            ON CONFLICT (nome) DO UPDATE SET
                descricao = EXCLUDED.descricao,
                eventos = EXCLUDED.eventos,
                campos = EXCLUDED.campos,
                condicao = EXCLUDED.condicao
        """

        records = []
        for nome, regra in data.items():
            records.append((
                nome,
                regra.get("desc", ""),
                json.dumps(regra.get("eventos", [])),
                json.dumps(regra.get("campos", [])),
                None,  # condicao não presente no JSON atual
            ))

        stats = await self._execute_batch("regras", records, sql, ["nome"])
        self.stats["regras"] = stats
        print(f"  ✓ {stats.inserted} inseridos, {stats.updated} atualizados")

    async def ingest_tabelas(self) -> None:
        """Ingere tabelas.json na tabela tabelas_dominio."""
        print("📥 Ingerindo tabelas de domínio...")
        data = self._load_json("tabelas.json")
        if not data:
            return

        sql = """
            INSERT INTO tabelas_dominio (nome, descricao, valores, eventos)
            VALUES ($1, $2, $3, $4)
            ON CONFLICT (nome) DO UPDATE SET
                descricao = EXCLUDED.descricao,
                valores = EXCLUDED.valores,
                eventos = EXCLUDED.eventos
        """

        records = []
        for nome, tabela in data.items():
            records.append((
                nome,
                tabela.get("desc", ""),
                json.dumps(tabela.get("valores", [])),
                json.dumps([]),  # eventos não presente diretamente
            ))

        stats = await self._execute_batch("tabelas_dominio", records, sql, ["nome"])
        self.stats["tabelas_dominio"] = stats
        print(f"  ✓ {stats.inserted} inseridos, {stats.updated} atualizados")

    async def ingest_enums(self) -> None:
        """Ingere enums.json na tabela enums."""
        print("📥 Ingerindo enumerações...")
        data = self._load_json("enums.json")
        if not data:
            return

        sql = """
            INSERT INTO enums (nome, descricao, fonte, valores)
            VALUES ($1, $2, $3, $4)
            ON CONFLICT (nome) DO UPDATE SET
                descricao = EXCLUDED.descricao,
                fonte = EXCLUDED.fonte,
                valores = EXCLUDED.valores
        """

        records = []
        for nome, enum in data.items():
            records.append((
                nome,
                enum.get("desc", ""),
                enum.get("fonte", ""),
                json.dumps(enum.get("valores", [])),
            ))

        stats = await self._execute_batch("enums", records, sql, ["nome"])
        self.stats["enums"] = stats
        print(f"  ✓ {stats.inserted} inseridos, {stats.updated} atualizados")

    async def ingest_tipos(self) -> None:
        """Ingere tipos.json na tabela tipos."""
        print("📥 Ingerindo tipos XSD...")
        data = self._load_json("tipos.json")
        if not data:
            return

        # tipos.json tem estrutura {"simpleTypes": {...}}
        simple_types = data.get("simpleTypes", data)

        sql = """
            INSERT INTO tipos (nome, doc, base_type, pattern, min_length, max_length, length, enumerations)
            VALUES ($1, $2, $3, $4, $5, $6, $7, $8)
            ON CONFLICT (nome) DO UPDATE SET
                doc = EXCLUDED.doc,
                base_type = EXCLUDED.base_type,
                pattern = EXCLUDED.pattern,
                min_length = EXCLUDED.min_length,
                max_length = EXCLUDED.max_length,
                length = EXCLUDED.length,
                enumerations = EXCLUDED.enumerations
        """

        records = []
        for nome, tipo in simple_types.items():
            records.append((
                nome,
                tipo.get("doc"),
                tipo.get("baseType"),
                tipo.get("pattern"),
                tipo.get("minLength"),
                tipo.get("maxLength"),
                tipo.get("length"),
                json.dumps(tipo.get("enumerations", [])),
            ))

        stats = await self._execute_batch("tipos", records, sql, ["nome"])
        self.stats["tipos"] = stats
        print(f"  ✓ {stats.inserted} inseridos, {stats.updated} atualizados")

    async def ingest_mos(self) -> None:
        """Ingere mos.json na tabela mos_secoes."""
        print("📥 Ingerindo MOS (Manual de Orientação)...")
        data = self._load_json("mos.json")
        if not data:
            return

        sql = """
            INSERT INTO mos_secoes (evento_codigo, parte, heading, conteudo, ordem)
            VALUES ($1, $2, $3, $4, $5)
            ON CONFLICT DO NOTHING
        """
        # MOS não tem unique constraint natural, vamos fazer DELETE + INSERT
        async with self.pool.acquire() as conn:
            await conn.execute("DELETE FROM mos_secoes")

        records = []
        for parte_key, parte_data in data.items():
            eventos = parte_data.get("eventos", [])
            evento_codigo = eventos[0] if eventos else None
            secoes = parte_data.get("secoes", [])

            for ordem, secao in enumerate(secoes):
                records.append((
                    evento_codigo,
                    parte_key,
                    secao.get("heading", ""),
                    secao.get("content", ""),
                    ordem,
                ))

        stats = IngestStats()
        async with self.pool.acquire() as conn:
            for record in records:
                try:
                    await conn.execute(sql, *record)
                    stats.inserted += 1
                except asyncpg.PostgresError as e:
                    stats.errors += 1
                    print(f"    ✗ Erro: {e}")

        self.stats["mos_secoes"] = stats
        print(f"  ✓ {stats.inserted} inseridos")

    async def ingest_nts(self) -> None:
        """Ingere nts.json na tabela nts."""
        print("📥 Ingerindo Notas Técnicas...")
        data = self._load_json("nts.json")
        if not data:
            return

        sql = """
            INSERT INTO nts (nome, titulo, data_publicacao, conteudo)
            VALUES ($1, $2, $3, $4)
            ON CONFLICT (nome) DO UPDATE SET
                titulo = EXCLUDED.titulo,
                data_publicacao = EXCLUDED.data_publicacao,
                conteudo = EXCLUDED.conteudo
        """

        records = []
        for nome, nt in data.items():
            # Tenta parsear data no formato YYYY-MM ou YYYY-MM-DD
            data_str = nt.get("data")
            data_pub = None
            if data_str:
                from datetime import date
                # Se vier como YYYY-MM, adiciona -01
                date_str = f"{data_str}-01" if len(data_str) == 7 else data_str
                try:
                    parts = date_str.split("-")
                    data_pub = date(int(parts[0]), int(parts[1]), int(parts[2]))
                except (ValueError, IndexError):
                    data_pub = None

            records.append((
                nome,
                nt.get("titulo", ""),
                data_pub,
                json.dumps({"secoes": nt.get("secoes", [])}),
            ))

        stats = await self._execute_batch("nts", records, sql, ["nome"])
        self.stats["nts"] = stats
        print(f"  ✓ {stats.inserted} inseridos, {stats.updated} atualizados")

    async def ingest_all(self) -> None:
        """Executa ingestão de todos os JSONs."""
        print(f"\n🚀 Iniciando ingestão de {self.data_dir}\n")

        await self.ingest_eventos()
        await self.ingest_campos_xsd()
        await self.ingest_regras()
        await self.ingest_tabelas()
        await self.ingest_enums()
        await self.ingest_tipos()
        await self.ingest_mos()
        await self.ingest_nts()

        self._print_summary()

    def _print_summary(self) -> None:
        """Imprime resumo da ingestão."""
        print("\n" + "=" * 50)
        print("📊 RESUMO DA INGESTÃO")
        print("=" * 50)

        total_inserted = 0
        total_updated = 0
        total_errors = 0

        for table, stats in self.stats.items():
            total_inserted += stats.inserted
            total_updated += stats.updated
            total_errors += stats.errors
            status = "✓" if stats.errors == 0 else "⚠"
            print(f"  {status} {table}: {stats.inserted} ins, {stats.updated} upd, {stats.errors} err")

        print("-" * 50)
        print(f"  TOTAL: {total_inserted} inseridos, {total_updated} atualizados, {total_errors} erros")

        if total_errors > 0:
            print("\n⚠ Alguns registros falharam. Verifique os logs acima.")
        else:
            print("\n✅ Ingestão concluída com sucesso!")


async def main() -> int:
    """Entry point."""
    parser = argparse.ArgumentParser(description="Ingestão de dados JSON para PostgreSQL")
    parser.add_argument(
        "--data-dir",
        type=Path,
        default=DEFAULT_DATA_DIR,
        help=f"Diretório com JSONs (default: {DEFAULT_DATA_DIR})",
    )
    args = parser.parse_args()

    # Carrega .env
    load_dotenv()

    # Obtém DSN do ambiente
    dsn = os.getenv("DATABASE_URL")
    if not dsn:
        print("❌ DATABASE_URL não definida. Configure no .env ou variável de ambiente.")
        print("   Exemplo: DATABASE_URL=postgresql://esocial:esocial@localhost:5434/esocial_knowledge")
        return 1

    # Verifica diretório de dados
    if not args.data_dir.exists():
        print(f"❌ Diretório não encontrado: {args.data_dir}")
        return 1

    # Conecta e executa
    print(f"🔌 Conectando a {dsn.split('@')[-1] if '@' in dsn else dsn}...")

    try:
        pool = await asyncpg.create_pool(dsn, min_size=1, max_size=5)
    except Exception as e:
        print(f"❌ Erro ao conectar: {e}")
        return 1

    try:
        ingestor = DataIngestor(pool, args.data_dir)
        await ingestor.ingest_all()
        return 0
    finally:
        await pool.close()


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
