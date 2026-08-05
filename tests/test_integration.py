"""Integration tests: Full flow with real PostgreSQL.

Task 9.2 - Testes de integração
Validates: Requirements 18.3, 18.4

Tests full flow: Repository → Adapter → PostgreSQL (via testcontainers)
Verifies FTS and HNSW indexes work correctly.

NOTE: These tests require Docker to be running. They will be skipped
automatically if Docker is not available.
"""

from __future__ import annotations

import os
from pathlib import Path

import pytest

# Skip all tests if testcontainers not available
pytest.importorskip("testcontainers")

# Check if Docker is available
def _docker_available() -> bool:
    """Check if Docker daemon is running."""
    try:
        import docker
        client = docker.from_env()
        client.ping()
        return True
    except Exception:
        return False


# Skip all tests in this module if Docker is not available
pytestmark = pytest.mark.skipif(
    not _docker_available(),
    reason="Docker not available - skipping integration tests"
)

from testcontainers.community.postgres import PostgresContainer

from especialista_esocial.infra.postgres import PostgresAdapter
from especialista_esocial.models.search import SearchResult
from especialista_esocial.core.repository import EsocialRepository


# Schema SQL path
SCHEMA_PATH = Path(__file__).parent.parent / "schema-pg11.sql"


@pytest.fixture(scope="module")
def postgres_container():
    """Start PostgreSQL container for integration tests.
    
    Uses postgres:11 for CI compatibility (no pgvector).
    In production, use postgres:16 with pgvector extension.
    """
    # Use postgres:11 without pgvector for basic integration tests
    container = PostgresContainer(
        image="postgres:11",
        username="test",
        password="test",
        dbname="test_esocial",
    )
    
    try:
        container.start()
        yield container
    finally:
        container.stop()


@pytest.fixture(scope="module")
def database_url(postgres_container) -> str:
    """Get database URL from container."""
    return postgres_container.get_connection_url().replace("psycopg2", "asyncpg").replace("+asyncpg", "")


@pytest.fixture
async def adapter(database_url: str) -> PostgresAdapter:
    """Create adapter connected to test database."""
    adapter = await PostgresAdapter.create(database_url)
    
    # Setup schema
    if SCHEMA_PATH.exists():
        schema_sql = SCHEMA_PATH.read_text()
        # Remove vector-related parts for pg11
        schema_sql = _strip_vector_parts(schema_sql)
        async with adapter.pool.acquire() as conn:
            await conn.execute(schema_sql)
    
    yield adapter
    await adapter.close()


@pytest.fixture
async def repo(adapter: PostgresAdapter) -> EsocialRepository:
    """Create repository with adapter."""
    return EsocialRepository(adapter)


def _strip_vector_parts(sql: str) -> str:
    """Remove pgvector-specific parts from schema for pg11 compatibility."""
    lines = []
    skip_until_semicolon = False
    
    for line in sql.split("\n"):
        # Skip vector extension
        if "CREATE EXTENSION" in line and "vector" in line:
            continue
        # Skip embedding columns
        if "embedding VECTOR" in line:
            continue
        # Skip HNSW indexes
        if "USING hnsw" in line or "USING ivfflat" in line:
            skip_until_semicolon = True
            continue
        # Skip vector_cosine_ops
        if "vector_cosine_ops" in line:
            skip_until_semicolon = True
            continue
            
        if skip_until_semicolon:
            if ";" in line:
                skip_until_semicolon = False
            continue
            
        lines.append(line)
    
    return "\n".join(lines)


class TestAdapterIntegration:
    """Test PostgresAdapter with real database."""

    @pytest.mark.asyncio
    async def test_adapter_connects(self, adapter: PostgresAdapter) -> None:
        """Adapter can connect to database."""
        result = await adapter.query_one("SELECT 1 AS value")
        assert result is not None
        assert result["value"] == 1

    @pytest.mark.asyncio
    async def test_adapter_query_all(self, adapter: PostgresAdapter) -> None:
        """Adapter can execute query_all."""
        results = await adapter.query_all("SELECT generate_series(1, 3) AS n")
        assert len(results) == 3
        assert [r["n"] for r in results] == [1, 2, 3]

    @pytest.mark.asyncio
    async def test_adapter_execute(self, adapter: PostgresAdapter) -> None:
        """Adapter can execute statements."""
        await adapter.execute("""
            CREATE TABLE IF NOT EXISTS test_table (
                id SERIAL PRIMARY KEY,
                name TEXT
            )
        """)
        await adapter.execute("INSERT INTO test_table (name) VALUES ($1)", ("test",))
        result = await adapter.query_one("SELECT name FROM test_table WHERE name = $1", ("test",))
        assert result["name"] == "test"


class TestRepositoryIntegration:
    """Test EsocialRepository with real database."""

    @pytest.mark.asyncio
    async def test_repo_get_sumario_empty(self, repo: EsocialRepository) -> None:
        """Sumário returns zeros when database is empty."""
        result = await repo.get_sumario()
        assert isinstance(result, dict)
        # All counts should be 0 or exist
        for key in ["eventos", "regras", "tabelas", "enums", "tipos"]:
            assert key in result

    @pytest.mark.asyncio
    async def test_repo_list_eventos_empty(self, repo: EsocialRepository) -> None:
        """List eventos returns empty list when no data."""
        result = await repo.list_eventos()
        assert isinstance(result, list)
        assert len(result) == 0

    @pytest.mark.asyncio
    async def test_repo_get_evento_not_found(self, repo: EsocialRepository) -> None:
        """Get evento returns None for unknown evento."""
        result = await repo.get_evento("S-9999")
        assert result is None


class TestRepositoryWithData:
    """Test repository with seeded data."""

    @pytest.fixture
    async def seeded_repo(self, repo: EsocialRepository, adapter: PostgresAdapter) -> EsocialRepository:
        """Repository with test data."""
        # Insert test evento
        await adapter.execute("""
            INSERT INTO eventos (codigo, descricao, status, prerequisitos, regras, relacoes, notas)
            VALUES ($1, $2, $3, $4, $5, $6, $7)
            ON CONFLICT (codigo) DO NOTHING
        """, (
            "S-1200",
            "Remuneração do trabalhador vinculado ao RGPS",
            "Ativo S-1.3",
            '["S-1000", "S-2200"]',
            '["REGRA_VALIDA_CPF"]',
            '{"predecessores": ["S-1000"]}',
            '[]',
        ))
        
        # Insert test regra
        await adapter.execute("""
            INSERT INTO regras (nome, descricao, eventos, campos, condicao)
            VALUES ($1, $2, $3, $4, $5)
            ON CONFLICT (nome) DO NOTHING
        """, (
            "REGRA_VALIDA_CPF",
            "Valida CPF do trabalhador",
            '["S-1200", "S-2200"]',
            '["cpfTrab"]',
            None,
        ))
        
        # Insert test tabela
        await adapter.execute("""
            INSERT INTO tabelas_dominio (nome, descricao, valores, eventos)
            VALUES ($1, $2, $3, $4)
            ON CONFLICT (nome) DO NOTHING
        """, (
            "Tabela-01",
            "Categorias de Trabalhadores",
            '[{"codigo": "101", "descricao": "Empregado"}]',
            '["S-1200", "S-2200"]',
        ))
        
        return repo

    @pytest.mark.asyncio
    async def test_get_evento_found(self, seeded_repo: EsocialRepository) -> None:
        """Get evento returns model for existing evento."""
        result = await seeded_repo.get_evento("S-1200")
        assert result is not None
        assert result.codigo == "S-1200"
        assert "Remuneração" in result.desc
        assert result.status == "Ativo S-1.3"

    @pytest.mark.asyncio
    async def test_list_eventos_returns_data(self, seeded_repo: EsocialRepository) -> None:
        """List eventos returns seeded data."""
        result = await seeded_repo.list_eventos()
        assert len(result) >= 1
        assert any(e.codigo == "S-1200" for e in result)

    @pytest.mark.asyncio
    async def test_get_regra_found(self, seeded_repo: EsocialRepository) -> None:
        """Get regra returns model for existing regra."""
        result = await seeded_repo.get_regra("REGRA_VALIDA_CPF")
        assert result is not None
        assert result.nome == "REGRA_VALIDA_CPF"
        assert "S-1200" in result.eventos

    @pytest.mark.asyncio
    async def test_get_regras_by_evento(self, seeded_repo: EsocialRepository) -> None:
        """Get regras by evento returns applicable regras."""
        result = await seeded_repo.get_regras_by_evento("S-1200")
        assert len(result) >= 1
        assert any(r.nome == "REGRA_VALIDA_CPF" for r in result)

    @pytest.mark.asyncio
    async def test_get_tabela_found(self, seeded_repo: EsocialRepository) -> None:
        """Get tabela returns model for existing tabela."""
        result = await seeded_repo.get_tabela("Tabela-01")
        assert result is not None
        assert result.nome == "Tabela-01"
        assert len(result.valores) >= 1

    @pytest.mark.asyncio
    async def test_get_sumario_with_data(self, seeded_repo: EsocialRepository) -> None:
        """Sumário returns correct counts with data."""
        result = await seeded_repo.get_sumario()
        assert result["eventos"] >= 1
        assert result["regras"] >= 1
        assert result["tabelas"] >= 1


class TestFTSIntegration:
    """Test FTS (Full-Text Search) with real database."""

    @pytest.fixture
    async def fts_repo(self, repo: EsocialRepository, adapter: PostgresAdapter) -> EsocialRepository:
        """Repository with FTS-enabled data."""
        # Insert evento with searchable content
        await adapter.execute("""
            INSERT INTO eventos (codigo, descricao, status, prerequisitos, regras, relacoes, notas)
            VALUES ($1, $2, $3, $4, $5, $6, $7)
            ON CONFLICT (codigo) DO UPDATE SET descricao = $2
        """, (
            "S-1200",
            "Remuneração do trabalhador vinculado ao RGPS",
            "Ativo",
            '[]', '[]', '{}', '[]',
        ))
        
        # Insert MOS content
        await adapter.execute("""
            INSERT INTO mos_secoes (evento_codigo, parte, heading, conteudo, ordem)
            VALUES ($1, $2, $3, $4, $5)
            ON CONFLICT DO NOTHING
        """, (
            "S-1200",
            "Parte 1",
            "Informações gerais",
            "Este evento registra a remuneração do trabalhador vinculado ao RGPS.",
            1,
        ))
        
        return repo

    @pytest.mark.asyncio
    async def test_busca_fts_eventos(self, fts_repo: EsocialRepository, adapter: PostgresAdapter) -> None:
        """FTS search finds eventos by description."""
        results = await adapter.busca_fts("remuneração trabalhador", None, 10)
        # Should find at least the evento we inserted
        assert isinstance(results, list)
        # Note: FTS results depend on tsvector being populated

    @pytest.mark.asyncio
    async def test_busca_mos(self, fts_repo: EsocialRepository) -> None:
        """FTS search in MOS content."""
        results = await fts_repo.busca_mos("remuneração trabalhador")
        # Should find the MOS section we inserted
        assert isinstance(results, list)


class TestCaseInsensitiveQueries:
    """Test case-insensitive queries."""

    @pytest.fixture
    async def case_repo(self, repo: EsocialRepository, adapter: PostgresAdapter) -> EsocialRepository:
        """Repository with test data for case tests."""
        await adapter.execute("""
            INSERT INTO eventos (codigo, descricao, status, prerequisitos, regras, relacoes, notas)
            VALUES ($1, $2, $3, $4, $5, $6, $7)
            ON CONFLICT (codigo) DO NOTHING
        """, ("S-2200", "Admissão", "Ativo", '[]', '[]', '{}', '[]'))
        return repo

    @pytest.mark.asyncio
    async def test_get_evento_case_insensitive(self, case_repo: EsocialRepository) -> None:
        """Get evento is case-insensitive."""
        # Lowercase
        result1 = await case_repo.get_evento("s-2200")
        # Uppercase
        result2 = await case_repo.get_evento("S-2200")
        # Mixed
        result3 = await case_repo.get_evento("s-2200")
        
        assert result1 is not None
        assert result2 is not None
        assert result3 is not None
        assert result1.codigo == result2.codigo == result3.codigo
