"""Integration tests: Full flow with real PostgreSQL.

Task 9.2 - Testes de integração
Validates: Requirements 18.3, 18.4

Tests PostgresAdapter against a real PostgreSQL (via testcontainers) and that
db/schema.sql applies cleanly.

NOTE: These tests require Docker to be running. They will be skipped
automatically if Docker is not available.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from especialista_esocial.infra.postgres import PostgresAdapter

# Skip all tests if testcontainers not available
PostgresContainer = pytest.importorskip("testcontainers.community.postgres").PostgresContainer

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

# Schema SQL path
SCHEMA_PATH = Path(__file__).parent.parent / "db" / "schema.sql"


@pytest.fixture(scope="module")
def postgres_container():
    """Start PostgreSQL 16 + pgvector, matching the production schema."""
    container = PostgresContainer(
        image="pgvector/pgvector:pg16",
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

    # Fresh schema per test: isolation between empty-db and seeded tests
    async with adapter.pool.acquire() as conn:
        await conn.execute("DROP SCHEMA public CASCADE; CREATE SCHEMA public;")
        await conn.execute(SCHEMA_PATH.read_text())

    yield adapter
    await adapter.close()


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
