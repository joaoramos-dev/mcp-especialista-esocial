"""E2E tests: MCP protocol via STDIO transport.

Testa o servidor MCP como um cliente real faria:
1. Inicia servidor como subprocess
2. Conecta via STDIO (JSON-RPC)
3. Chama tools
4. Valida respostas

Requer: Docker rodando (para PostgreSQL via testcontainers)
"""

from __future__ import annotations

import asyncio
import json
import os
import sys
from pathlib import Path
from typing import Any

import pytest

# Skip if testcontainers not available
PostgresContainer = pytest.importorskip("testcontainers.community.postgres").PostgresContainer


def _docker_available() -> bool:
    """Check if Docker daemon is running."""
    try:
        import docker
        client = docker.from_env()
        client.ping()
        return True
    except Exception:
        return False


pytestmark = pytest.mark.skipif(
    not _docker_available(),
    reason="Docker not available - skipping E2E tests"
)

SCHEMA_PATH = Path(__file__).parent.parent / "db" / "schema.sql"
class MCPClient:
    """Simple MCP client for testing via STDIO."""

    def __init__(self, process: asyncio.subprocess.Process):
        self.process = process
        self._request_id = 0

    async def send_request(self, method: str, params: dict | None = None) -> dict:
        """Send JSON-RPC request and wait for response."""
        self._request_id += 1
        request = {
            "jsonrpc": "2.0",
            "id": self._request_id,
            "method": method,
            "params": params or {},
        }

        # Send request
        request_line = json.dumps(request) + "\n"
        self.process.stdin.write(request_line.encode())
        await self.process.stdin.drain()

        # Read response
        response_line = await self.process.stdout.readline()
        if not response_line:
            raise RuntimeError("No response from server")

        return json.loads(response_line.decode())

    async def initialize(self) -> dict:
        """Initialize MCP connection."""
        return await self.send_request("initialize", {
            "protocolVersion": "2024-11-05",
            "capabilities": {},
            "clientInfo": {"name": "test-client", "version": "1.0.0"},
        })

    async def list_tools(self) -> list[dict]:
        """List available tools."""
        response = await self.send_request("tools/list")
        return response.get("result", {}).get("tools", [])

    async def call_tool(self, name: str, arguments: dict | None = None) -> Any:
        """Call a tool and return result."""
        response = await self.send_request("tools/call", {
            "name": name,
            "arguments": arguments or {},
        })
        if "error" in response:
            raise RuntimeError(f"Tool error: {response['error']}")
        result = response.get("result", {})
        # MCP spec: tool failures (incl. unknown tool) come back as isError results
        if result.get("isError"):
            raise RuntimeError(f"Tool error: {result.get('content')}")
        return result.get("content", [])

    async def close(self) -> None:
        """Close connection."""
        self.process.terminate()
        await self.process.wait()


@pytest.fixture(scope="module")
def postgres_container():
    """Start PostgreSQL container."""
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
    """Get database URL."""
    url = postgres_container.get_connection_url()
    # Convert to asyncpg format
    return url.replace("psycopg2", "asyncpg").replace("+asyncpg", "")


@pytest.fixture(scope="module")
async def seeded_database(database_url: str):
    """Setup database with schema and test data."""
    import asyncpg

    conn = await asyncpg.connect(database_url)

    # Create schema
    await conn.execute(SCHEMA_PATH.read_text())

    # Seed test data
    await conn.execute("""
        INSERT INTO eventos (codigo, descricao, status, prerequisitos, regras, relacoes, notas)
        VALUES
            ('S-1000', 'Informações do Empregador', 'Ativo', '[]', '[]', '{}', '[]'),
            ('S-1200', 'Remuneração do trabalhador', 'Ativo', '["S-1000"]', '["REGRA_VALIDA_CPF"]', '{}', '[]'),
            ('S-2200', 'Cadastramento Inicial do Vínculo', 'Ativo', '["S-1000"]', '[]', '{}', '[]')
        ON CONFLICT (codigo) DO NOTHING
    """)

    await conn.execute("""
        INSERT INTO regras (nome, descricao, eventos, campos)
        VALUES
            ('REGRA_VALIDA_CPF', 'Valida CPF do trabalhador', '["S-1200", "S-2200"]', '["cpfTrab"]'),
            ('REGRA_EXISTE_VINCULO', 'Verifica existência de vínculo', '["S-1200"]', '["matricula"]')
        ON CONFLICT (nome) DO NOTHING
    """)

    await conn.execute("""
        INSERT INTO tabelas_dominio (nome, descricao, valores, eventos)
        VALUES
            ('Tabela-01', 'Categorias de Trabalhadores', '[{"codigo": "101", "descricao": "Empregado Geral"}]', '["S-1200"]')
        ON CONFLICT (nome) DO NOTHING
    """)

    # Camada genérica: um documento com dois trechos e uma varredura concluída
    await conn.execute("""
        INSERT INTO fontes (id, url, tipo_doc, titulo)
        VALUES (1, 'https://www.gov.br/esocial/pt-br/documentacao-tecnica/manuais/nt-08.pdf',
                'nota_tecnica', 'Nota Técnica S-1.3 08/2026');
        INSERT INTO documentos_versao (id, fonte_id, sha256, tamanho, status_extracao)
        VALUES (1, 1, repeat('a', 64), 1000, 'ok');
        INSERT INTO trechos (versao_id, ordem, secao, texto) VALUES
            (1, 0, 'Página 1', 'Alteração no evento S-1200: novo grupo de remuneração do trabalhador.'),
            (1, 1, 'Página 2', 'Ajuste na regra de validação do CPF no S-2200.');
        INSERT INTO varreduras (status, finalizada_em, novos) VALUES ('concluida', NOW(), 1);
    """)

    await conn.close()
    return database_url


@pytest.fixture
async def mcp_client(seeded_database: str) -> MCPClient:
    """Start MCP server and return client."""
    env = os.environ.copy()
    env["DATABASE_URL"] = seeded_database

    # Start server as subprocess
    process = await asyncio.create_subprocess_exec(
        sys.executable, "-m", "especialista_esocial",
        stdin=asyncio.subprocess.PIPE,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
        env=env,
        cwd=str(Path(__file__).parent.parent),
    )

    client = MCPClient(process)

    # Initialize connection
    await client.initialize()

    yield client

    await client.close()


class TestMCPProtocol:
    """Test MCP protocol compliance."""

    @pytest.mark.asyncio
    async def test_list_tools_returns_expected_tools(self, mcp_client: MCPClient) -> None:
        """Server exposes expected tools."""
        tools = await mcp_client.list_tools()
        tool_names = {t["name"] for t in tools}

        expected = {
            "buscar",
            "documento",
            "status_base",
            "evento",
            "campo",
            "dominio",
            "validar_xml",
            "regras",
            "tabelas",
            "relacoes",
            "versoes",
        }
        removidas = {
            "how_to_use", "sumario", "mos", "nts", "busca", "trigger_esocial_update", "esocial_sync_status",
            "eventos", "xsd", "enums", "tipos", "contexto",
        }
        assert not (removidas & tool_names)

        for name in expected:
            assert name in tool_names, f"Missing tool: {name}"

    @pytest.mark.asyncio
    async def test_tools_have_descriptions(self, mcp_client: MCPClient) -> None:
        """All tools have descriptions."""
        tools = await mcp_client.list_tools()

        for tool in tools:
            assert "description" in tool, f"Tool {tool['name']} missing description"
            assert len(tool["description"]) > 10, f"Tool {tool['name']} description too short"


class TestToolExecution:
    """Test tool execution via MCP protocol."""

    @pytest.mark.asyncio
    async def test_buscar_encontra_trecho_com_origem(self, mcp_client: MCPClient) -> None:
        result = await mcp_client.call_tool("buscar", {"consulta": "remuneração", "evento": "S1200"})
        content = result[0]["text"]
        assert "[1] Nota Técnica S-1.3 08/2026 (nota_tecnica)" in content
        assert "«remuneração»" in content
        assert "S-2200" not in content

    @pytest.mark.asyncio
    async def test_documento_le_texto_e_metadados(self, mcp_client: MCPClient) -> None:
        result = await mcp_client.call_tool("documento", {"id": 1})
        content = result[0]["text"]
        assert "Nota Técnica S-1.3 08/2026" in content
        assert "## Página 2" in content and "CPF" in content

    @pytest.mark.asyncio
    async def test_documento_inexistente_e_erro(self, mcp_client: MCPClient) -> None:
        with pytest.raises(RuntimeError, match="Não existe documento 999"):
            await mcp_client.call_tool("documento", {"id": 999})

    @pytest.mark.asyncio
    async def test_status_base(self, mcp_client: MCPClient) -> None:
        result = await mcp_client.call_tool("status_base")
        content = result[0]["text"]
        assert "concluida" in content
        assert "Documentos ativos: 1" in content

    @pytest.mark.asyncio
    async def test_evento_sem_esquemas_ingeridos_explica(self, mcp_client: MCPClient) -> None:
        """evento() numa base sem pacotes XSD diz o que falta, sem quebrar."""
        with pytest.raises(RuntimeError) as exc_info:
            await mcp_client.call_tool("evento", {"codigo": "S-1200"})
        assert "rode a ingestão" in str(exc_info.value)

    @pytest.mark.asyncio
    async def test_regras_list_mode(self, mcp_client: MCPClient) -> None:
        """regras(mode='list') returns rules list."""
        result = await mcp_client.call_tool("regras", {"mode": "list"})

        assert len(result) > 0
        content = result[0].get("text", "")
        assert "REGRA" in content

    @pytest.mark.asyncio
    async def test_regras_by_evento(self, mcp_client: MCPClient) -> None:
        """regras(mode='by_evento', evento='S-1200') returns applicable rules."""
        result = await mcp_client.call_tool("regras", {"mode": "by_evento", "evento": "S-1200"})

        assert len(result) > 0
        content = result[0].get("text", "")
        assert "REGRA_VALIDA_CPF" in content

    @pytest.mark.asyncio
    async def test_tabelas_list_mode(self, mcp_client: MCPClient) -> None:
        """tabelas(mode='list') returns domain tables."""
        result = await mcp_client.call_tool("tabelas", {"mode": "list"})

        assert len(result) > 0
        content = result[0].get("text", "")
        assert "Tabela" in content


class TestToolValidation:
    """Test tool input validation."""

    @pytest.mark.asyncio
    async def test_parametro_de_tipo_errado_e_recusado(self, mcp_client: MCPClient) -> None:
        """Argumento inválido volta como isError nomeando o parâmetro."""
        with pytest.raises(RuntimeError) as exc_info:
            await mcp_client.call_tool("evento", {"codigo": "S-1200", "parte": 0})
        assert "parte" in str(exc_info.value).lower()


class TestErrorHandling:
    """Test error handling and edge cases."""

    @pytest.mark.asyncio
    async def test_unknown_tool_returns_error(self, mcp_client: MCPClient) -> None:
        """Calling unknown tool returns proper error."""
        with pytest.raises(RuntimeError) as exc_info:
            await mcp_client.call_tool("nonexistent_tool")

        assert "error" in str(exc_info.value).lower()

    @pytest.mark.asyncio
    async def test_special_characters_in_search(self, mcp_client: MCPClient) -> None:
        """Search handles special characters gracefully."""
        # Should not crash
        result = await mcp_client.call_tool("buscar", {"consulta": "test'; DROP TABLE eventos;--"})
        assert len(result) > 0  # Should return something, even if empty results
