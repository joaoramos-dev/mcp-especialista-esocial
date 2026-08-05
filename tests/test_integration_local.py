"""Integration tests: Full flow with local PostgreSQL.

Task 9.2 - Testes de integração (alternativa sem testcontainers)
Validates: Requirements 18.3, 18.4

Tests full flow: Repository → Adapter → PostgreSQL (local docker-compose)
Uses the existing database from docker-compose.yml via DATABASE_URL.

Run with: uv run pytest tests/test_integration_local.py -v

Requires: docker-compose up (PostgreSQL on port 5434)
"""

from __future__ import annotations

import os
from pathlib import Path

import pytest

from dotenv import load_dotenv

# Load .env
env_path = Path(__file__).parent.parent / ".env"
load_dotenv(env_path)


def _database_available() -> bool:
    """Check if local PostgreSQL is available."""
    import asyncio
    try:
        import asyncpg
        
        async def check():
            dsn = os.environ.get("DATABASE_URL")
            if not dsn:
                return False
            try:
                conn = await asyncpg.connect(dsn, timeout=2)
                await conn.close()
                return True
            except Exception:
                return False
        
        try:
            loop = asyncio.get_running_loop()
        except RuntimeError:
            loop = asyncio.new_event_loop()
        return loop.run_until_complete(check())
    except Exception:
        return False


# Skip all tests if local database is not available
pytestmark = pytest.mark.skipif(
    not _database_available(),
    reason="Local PostgreSQL not available - run docker-compose up"
)


from especialista_esocial.infra.postgres import PostgresAdapter
from especialista_esocial.core.repository import EsocialRepository


@pytest.fixture
async def adapter() -> PostgresAdapter:
    """Create adapter connected to local database."""
    dsn = os.environ.get("DATABASE_URL")
    adapter = await PostgresAdapter.create(dsn)
    yield adapter
    await adapter.close()


@pytest.fixture
async def repo(adapter: PostgresAdapter) -> EsocialRepository:
    """Create repository with adapter."""
    return EsocialRepository(adapter)


class TestAdapterLocal:
    """Test PostgresAdapter with local database."""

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


class TestRepositoryLocal:
    """Test EsocialRepository with local database."""

    @pytest.mark.asyncio
    async def test_repo_get_sumario(self, repo: EsocialRepository) -> None:
        """Sumário returns stats from database."""
        result = await repo.get_sumario()
        assert isinstance(result, dict)
        for key in ["eventos", "regras", "tabelas", "enums", "tipos"]:
            assert key in result
            assert isinstance(result[key], int)

    @pytest.mark.asyncio
    async def test_repo_list_eventos(self, repo: EsocialRepository) -> None:
        """List eventos returns data from database."""
        result = await repo.list_eventos()
        assert isinstance(result, list)
        # Should have eventos if data was ingested
        if result:
            assert result[0].codigo
            assert result[0].desc

    @pytest.mark.asyncio
    async def test_repo_get_evento(self, repo: EsocialRepository) -> None:
        """Get evento returns model for existing evento."""
        eventos = await repo.list_eventos()
        if not eventos:
            pytest.skip("No eventos in database")
        
        result = await repo.get_evento(eventos[0].codigo)
        assert result is not None
        assert result.codigo == eventos[0].codigo

    @pytest.mark.asyncio
    async def test_repo_get_evento_case_insensitive(self, repo: EsocialRepository) -> None:
        """Get evento is case-insensitive."""
        eventos = await repo.list_eventos()
        if not eventos:
            pytest.skip("No eventos in database")
        
        codigo = eventos[0].codigo
        result_upper = await repo.get_evento(codigo.upper())
        result_lower = await repo.get_evento(codigo.lower())
        
        assert result_upper is not None
        assert result_lower is not None
        assert result_upper.codigo == result_lower.codigo


class TestRegrasLocal:
    """Test regras with local database."""

    @pytest.mark.asyncio
    async def test_list_regras(self, repo: EsocialRepository) -> None:
        """List regras returns data."""
        result = await repo.list_regras()
        assert isinstance(result, list)

    @pytest.mark.asyncio
    async def test_get_regra(self, repo: EsocialRepository) -> None:
        """Get regra by name."""
        regras = await repo.list_regras()
        if not regras:
            pytest.skip("No regras in database")
        
        result = await repo.get_regra(regras[0].nome)
        assert result is not None
        assert result.nome == regras[0].nome

    @pytest.mark.asyncio
    async def test_get_regras_by_evento(self, repo: EsocialRepository) -> None:
        """Get regras by evento."""
        eventos = await repo.list_eventos()
        if not eventos:
            pytest.skip("No eventos in database")
        
        result = await repo.get_regras_by_evento(eventos[0].codigo)
        assert isinstance(result, list)


class TestTabelasLocal:
    """Test tabelas with local database."""

    @pytest.mark.asyncio
    async def test_list_tabelas(self, repo: EsocialRepository) -> None:
        """List tabelas returns data."""
        result = await repo.list_tabelas()
        assert isinstance(result, list)

    @pytest.mark.asyncio
    async def test_get_tabela(self, repo: EsocialRepository) -> None:
        """Get tabela by name."""
        tabelas = await repo.list_tabelas()
        if not tabelas:
            pytest.skip("No tabelas in database")
        
        result = await repo.get_tabela(tabelas[0].nome)
        assert result is not None
        assert result.nome == tabelas[0].nome


class TestFTSLocal:
    """Test FTS with local database."""

    @pytest.mark.asyncio
    async def test_busca_fts_multi(self, repo: EsocialRepository) -> None:
        """FTS search returns results."""
        results = await repo.busca_fts_multi("trabalhador", 10)
        assert isinstance(results, list)

    @pytest.mark.asyncio
    async def test_busca_fts_multi_filters_by_tabela(self, repo: EsocialRepository) -> None:
        """FTS search returns results with tabela field."""
        results = await repo.busca_fts_multi("trabalhador", 10)
        assert isinstance(results, list)
        for r in results:
            assert "tabela" in r

    @pytest.mark.asyncio
    async def test_busca_hibrida_v2(self, repo: EsocialRepository) -> None:
        """Hybrid search (FTS + vector) returns results."""
        results = await repo.busca_hibrida_v2("remuneração", None, 10)
        assert isinstance(results, list)


class TestXSDLocal:
    """Test XSD campos with local database."""

    @pytest.mark.asyncio
    async def test_get_xsd_campos(self, repo: EsocialRepository) -> None:
        """Get XSD campos for evento."""
        eventos = await repo.list_eventos()
        if not eventos:
            pytest.skip("No eventos in database")
        
        result = await repo.get_xsd_campos(eventos[0].codigo)
        assert isinstance(result, list)

    @pytest.mark.asyncio
    async def test_busca_campo(self, repo: EsocialRepository) -> None:
        """Search campo by name."""
        result = await repo.busca_campo("cpf")
        assert isinstance(result, list)


class TestMOSLocal:
    """Test MOS with local database."""

    @pytest.mark.asyncio
    async def test_get_mos(self, repo: EsocialRepository) -> None:
        """Get MOS sections for evento."""
        eventos = await repo.list_eventos()
        if not eventos:
            pytest.skip("No eventos in database")
        
        result = await repo.get_mos(eventos[0].codigo)
        assert isinstance(result, list)

    @pytest.mark.asyncio
    async def test_busca_mos(self, repo: EsocialRepository) -> None:
        """Search in MOS content."""
        result = await repo.busca_mos("trabalhador")
        assert isinstance(result, list)


class TestRelacoesLocal:
    """Test relações with local database."""

    @pytest.mark.asyncio
    async def test_get_relacoes(self, repo: EsocialRepository) -> None:
        """Get relações for evento."""
        eventos = await repo.list_eventos()
        if not eventos:
            pytest.skip("No eventos in database")
        
        result = await repo.get_relacoes(eventos[0].codigo)
        assert isinstance(result, list)

    @pytest.mark.asyncio
    async def test_get_relacoes_chain(self, repo: EsocialRepository) -> None:
        """Get complete dependency chain."""
        eventos = await repo.list_eventos()
        if not eventos:
            pytest.skip("No eventos in database")
        
        result = await repo.get_relacoes_chain(eventos[0].codigo)
        assert result is not None
        assert result.evento == eventos[0].codigo.upper()
        assert isinstance(result.predecessores, list)
        assert isinstance(result.dependentes, list)
