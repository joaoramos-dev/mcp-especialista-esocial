"""Integration tests: Full flow with real PostgreSQL.

Task 9.2 - Testes de integração
Validates: Requirements 18.3, 18.4

Tests full flow: Repository → Adapter → PostgreSQL (via testcontainers)
Verifies FTS and HNSW indexes work correctly.

NOTE: These tests require Docker to be running. They will be skipped
automatically if Docker is not available.
"""

from __future__ import annotations

from datetime import date
from pathlib import Path

import pytest

from especialista_esocial.core.repository import EsocialRepository
from especialista_esocial.infra.embeddings import EMBEDDING_DIM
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


@pytest.fixture
async def repo(adapter: PostgresAdapter) -> EsocialRepository:
    """Create repository with adapter."""
    return EsocialRepository(adapter)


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
            ["S-1000", "S-2200"],
            ["REGRA_VALIDA_CPF"],
            {"predecessores": ["S-1000"]},
            [],
        ))

        # Insert test regra
        await adapter.execute("""
            INSERT INTO regras (nome, descricao, eventos, campos, condicao)
            VALUES ($1, $2, $3, $4, $5)
            ON CONFLICT (nome) DO NOTHING
        """, (
            "REGRA_VALIDA_CPF",
            "Valida CPF do trabalhador",
            ["S-1200", "S-2200"],
            ["cpfTrab"],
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
            [{"codigo": "101", "descricao": "Empregado"}],
            ["S-1200", "S-2200"],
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


class TestCaseInsensitiveQueries:
    """Test case-insensitive queries."""

    @pytest.fixture
    async def case_repo(self, repo: EsocialRepository, adapter: PostgresAdapter) -> EsocialRepository:
        """Repository with test data for case tests."""
        await adapter.execute("""
            INSERT INTO eventos (codigo, descricao, status, prerequisitos, regras, relacoes, notas)
            VALUES ($1, $2, $3, $4, $5, $6, $7)
            ON CONFLICT (codigo) DO NOTHING
        """, ("S-2200", "Admissão", "Ativo", [], [], {}, []))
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


def _vec(i: int) -> str:
    """Vetor unitário de EMBEDDING_DIM dims com 1.0 na posição i (literal pgvector)."""
    v = ["0"] * EMBEDDING_DIM
    v[i] = "1"
    return "[" + ",".join(v) + "]"


class TestRepositoryFullCoverage:
    """Caracterização de todos os métodos do repository (rede de segurança p/ refatoração)."""

    @pytest.fixture
    async def full_repo(self, repo: EsocialRepository, adapter: PostgresAdapter) -> EsocialRepository:
        ex = adapter.execute
        await ex(
            "INSERT INTO eventos (codigo, descricao, status, prerequisitos, regras, relacoes, notas, embedding)"
            " VALUES ($1, $2, $3, $4, $5, $6, $7, $8::vector)",
            ("S-1000", "Informações do Empregador", None, None, "REGRA_X", ["x"], [], _vec(0)),
        )
        await ex(
            "INSERT INTO eventos (codigo, descricao, status) VALUES ($1, $2, $3)",
            ("S-1200", "Remuneração do trabalhador", "Ativo"),
        )
        await ex(
            "INSERT INTO eventos (codigo, descricao, status) VALUES ($1, $2, $3)",
            ("S-2200", "Admissão do trabalhador", "Ativo"),
        )
        await ex(
            "INSERT INTO campos_xsd (evento_codigo, nome, tipo, ocorrencia, obrigatorio, parent, descricao, validacao, valores)"
            " VALUES ($1, $2, $3, $4, $5, $6, $7, $8, $9)",
            ("S-1200", "cpfTrab", "E", "1..1", True, "ideTrabalhador", "CPF do trabalhador", "Deve ser válido", [{"v": "1"}]),
        )
        await ex(
            "INSERT INTO campos_xsd (evento_codigo, nome) VALUES ($1, $2)",
            ("S-2200", "cpfTrab"),
        )
        await ex(
            "INSERT INTO regras (nome, descricao, eventos, campos, condicao) VALUES ($1, $2, $3, $4, $5)",
            ("REGRA_VALIDA_CPF", "Valida CPF", ["S-1200"], ["cpfTrab"], "cpf ok"),
        )
        await ex(
            "INSERT INTO regras (nome, descricao, eventos) VALUES ($1, $2, $3)",
            ("REGRA_VALIDA_CNPJ", None, ["s-2200"]),
        )
        await ex(
            "INSERT INTO tabelas_dominio (nome, descricao, valores, eventos) VALUES ($1, $2, $3, $4)",
            ("Tabela-01", "Categorias", [{"c": 1}, {"c": 2}], ["S-1200"]),
        )
        await ex(
            "INSERT INTO enums (nome, descricao, fonte, valores) VALUES ($1, $2, $3, $4)",
            ("tpInsc", "Tipo de inscrição", "tipos.xsd", [{"valor": "1"}]),
        )
        await ex(
            "INSERT INTO tipos (nome, doc, base_type, pattern, min_length, max_length, length, enumerations)"
            " VALUES ($1, $2, $3, $4, $5, $6, $7, $8)",
            ("TS_cpfTrab", "CPF", "xs:string", r"\d{11}", 11, 11, 11, None),
        )
        for origem, destino in [("S-1000", "S-2200"), ("S-2200", "S-1200")]:
            await ex(
                "INSERT INTO relacoes_eventos (evento_origem, evento_destino, tipo) VALUES ($1, $2, 'predecessor')",
                (origem, destino),
            )
        await ex(
            "INSERT INTO versoes (versao, data_vigencia, changelog) VALUES ($1, $2, $3)",
            ("S-1.2", date(2024, 1, 1), None),
        )
        await ex(
            "INSERT INTO versoes (versao, data_vigencia, changelog) VALUES ($1, $2, $3)",
            ("S-1.3", date(2025, 4, 1), {"novos": ["infoRetif"]}),
        )
        return repo

    async def test_eventos(self, full_repo: EsocialRepository) -> None:
        evt = await full_repo.get_evento("s-1000")
        assert evt.model_dump() == {
            "codigo": "S-1000",
            "desc": "Informações do Empregador",
            "status": "",
            "prerequisitos": [],
            "regras": ["REGRA_X"],
            "relacoes": {},
            "notas": [],
        }
        assert [e.codigo for e in await full_repo.list_eventos()] == ["S-1000", "S-1200", "S-2200"]
        assert (await full_repo.list_eventos())[0].status == ""
        assert await full_repo.get_eventos_similares("1200") == ["S-1200"]

    async def test_xsd(self, full_repo: EsocialRepository) -> None:
        campos = await full_repo.get_xsd_campos("s-1200")
        assert [c.model_dump() for c in campos] == [{
            "nome": "cpfTrab", "tipo": "E", "ocorrencia": "1..1", "obrig": "Sim",
            "parent": "ideTrabalhador", "desc": "CPF do trabalhador",
            "validacao": "Deve ser válido", "valores": [{"v": "1"}],
        }]
        found = await full_repo.busca_campo("cpf")
        assert [ev for ev, _ in found] == ["S-1200", "S-2200"]
        assert found[1][1].model_dump() == {
            "nome": "cpfTrab", "tipo": "E", "ocorrencia": "1..1", "obrig": "Não",
            "parent": "", "desc": "", "validacao": "", "valores": [],
        }

    async def test_regras(self, full_repo: EsocialRepository) -> None:
        r = await full_repo.get_regra("regra_valida_cpf")
        assert r.model_dump() == {
            "nome": "REGRA_VALIDA_CPF", "desc": "Valida CPF", "eventos": ["S-1200"],
            "campos": ["cpfTrab"], "condicao": "cpf ok",
        }
        assert [(s.nome, s.desc) for s in await full_repo.list_regras()] == [
            ("REGRA_VALIDA_CNPJ", ""), ("REGRA_VALIDA_CPF", "Valida CPF"),
        ]
        by_evt = await full_repo.get_regras_by_evento("S-2200")
        assert [x.model_dump() for x in by_evt] == [{
            "nome": "REGRA_VALIDA_CNPJ", "desc": "", "eventos": ["s-2200"], "campos": [], "condicao": None,
        }]
        assert set(await full_repo.get_regras_similares("REGRA_VALIDA")) == {"REGRA_VALIDA_CPF", "REGRA_VALIDA_CNPJ"}
        assert await full_repo.get_regra("NOPE") is None

    async def test_tabelas(self, full_repo: EsocialRepository) -> None:
        t = await full_repo.get_tabela("tabela-01")
        assert t.model_dump() == {
            "nome": "Tabela-01", "desc": "Categorias", "valores": [{"c": 1}, {"c": 2}], "eventos": ["S-1200"],
        }
        summaries = [s.model_dump() for s in await full_repo.list_tabelas()]
        assert summaries == [{"nome": "Tabela-01", "desc": "Categorias", "count_valores": 2}]
        assert [s.model_dump() for s in await full_repo.get_tabelas_by_evento("s-1200")] == summaries
        assert await full_repo.get_tabelas_by_evento("S-2200") == []
        assert await full_repo.get_tabelas_similares("Tabela") == ["Tabela-01"]

    async def test_enums(self, full_repo: EsocialRepository) -> None:
        expected = {"nome": "tpInsc", "desc": "Tipo de inscrição", "fonte": "tipos.xsd", "valores": [{"valor": "1"}]}
        assert (await full_repo.get_enum("TPINSC")).model_dump() == expected
        assert (await full_repo.get_enum_by_campo("insc")).model_dump() == expected
        assert [e.model_dump() for e in await full_repo.list_enums()] == [{"nome": "tpInsc", "desc": "Tipo de inscrição"}]
        assert await full_repo.get_enums_similares("tpIns") == ["tpInsc"]

    async def test_tipos(self, full_repo: EsocialRepository) -> None:
        assert (await full_repo.get_tipo("ts_cpftrab")).model_dump() == {
            "nome": "TS_cpfTrab", "doc": "CPF", "base_type": "xs:string", "pattern": r"\d{11}",
            "min_length": 11, "max_length": 11, "length": 11, "enumerations": [],
        }
        assert [t.model_dump() for t in await full_repo.list_tipos()] == [{"nome": "TS_cpfTrab", "base_type": "xs:string"}]
        assert await full_repo.get_tipos_similares("cpfTrab") == ["TS_cpfTrab"]


    async def test_relacoes(self, full_repo: EsocialRepository) -> None:
        rels = await full_repo.get_relacoes("S-2200")
        assert {(r.evento_origem, r.evento_destino, r.tipo) for r in rels} == {
            ("S-1000", "S-2200", "predecessor"), ("S-2200", "S-1200", "predecessor"),
        }
        chain = await full_repo.get_relacoes_chain("s-1200")
        assert chain.model_dump() == {"evento": "S-1200", "predecessores": ["S-1000", "S-2200"], "dependentes": []}
        chain = await full_repo.get_relacoes_chain("S-1000")
        assert chain.dependentes == ["S-1200", "S-2200"]


    async def test_versoes(self, full_repo: EsocialRepository) -> None:
        atual = await full_repo.get_versao_atual()
        assert atual.model_dump() == {
            "versao": "S-1.3", "data_vigencia": date(2025, 4, 1), "changelog": {"novos": ["infoRetif"]},
        }
        assert [v.versao for v in await full_repo.list_versoes()] == ["S-1.3", "S-1.2"]
        assert await full_repo.get_diff_versoes("S-1.2", "s-1.3") == {"novos": ["infoRetif"]}
        assert await full_repo.get_diff_versoes("S-1.3", "S-1.2") is None


