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
    # Anexos do leiaute (F4): regras e tabelas da S-1.3, sem pacote XSD na base
    await conn.execute("""
        INSERT INTO fontes (id, url, tipo_doc, titulo) VALUES
            (2, 'https://www.gov.br/esocial/pt-br/documentacao-tecnica/leiautes-esocial-versao-s-1-3-nt-08-2026/regras.html',
             'leiaute', 'Regras'),
            (3, 'https://www.gov.br/esocial/pt-br/documentacao-tecnica/leiautes-esocial-versao-s-1-3-nt-08-2026/tabelas.html',
             'leiaute', 'Tabelas');
        INSERT INTO documentos_versao (id, fonte_id, sha256, tamanho, status_extracao) VALUES
            (2, 2, repeat('b', 64), 10, 'ok'), (3, 3, repeat('c', 64), 10, 'ok');
        INSERT INTO leiaute_docs (id, fonte_id, versao_id, tipo, formato, versao_leiaute, nt_ano, nt_numero) VALUES
            (1, 2, 2, 'regras', 'html', 'S-1.3', 2026, 8), (2, 3, 3, 'tabelas', 'html', 'S-1.3', 2026, 8);
        INSERT INTO regras (leiaute_id, nome, descricao, eventos) VALUES
            (1, 'REGRA_VALIDA_CPF', 'Valida CPF do trabalhador', '{S-1200,S-2200}'),
            (1, 'REGRA_EXISTE_VINCULO', 'Verifica existência de vínculo', '{S-1200}');
        INSERT INTO tabelas (leiaute_id, numero, nome, colunas, linhas) VALUES
            (2, '01', 'Categorias de Trabalhadores', '{CÓDIGO,DESCRIÇÃO}',
             '[["101", "Empregado - Geral"], ["103", "Empregado - Aprendiz"]]');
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

    # O mesmo parágrafo em duas versões do MOS (seções diferentes, então trechos diferentes na base)
    await conn.execute("""
        INSERT INTO fontes (id, url, tipo_doc, titulo) VALUES
            (4, 'https://www.gov.br/esocial/pt-br/documentacao-tecnica/manuais/mos-s-1-2.pdf', 'mos', 'MOS S-1.2'),
            (5, 'https://www.gov.br/esocial/pt-br/documentacao-tecnica/manuais/mos-s-1-3-consolidada-ate-a-no-s-1-3-13-2026.pdf',
             'mos', 'MOS S-1.3'),
            (6, 'https://www.gov.br/esocial/pt-br/documentacao-tecnica/manuais/mos-2-5.pdf', 'mos', 'MOS 2.5');
        INSERT INTO documentos_versao (id, fonte_id, sha256, tamanho, status_extracao) VALUES
            (4, 4, repeat('d', 64), 10, 'ok'), (5, 5, repeat('e', 64), 10, 'ok'), (6, 6, repeat('f', 64), 10, 'ok');
        INSERT INTO trechos (versao_id, ordem, secao, texto) VALUES
            (4, 0, 'Página 200', 'Prazo de envio do afastamento temporário: até o 16º dia da ocorrência.'),
            (5, 0, 'Página 256', 'Prazo de envio do afastamento temporário: até o 16º dia da ocorrência.'),
            -- texto antigo que casa mais com a consulta: sem priorizar a versão atual, viria primeiro
            (6, 0, 'Afastamento temporário', 'O afastamento temporário deve ser enviado no prazo; afastamento temporário.');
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
            "regra",
            "tabela",
            "mudancas",
        }
        removidas = {
            "how_to_use", "sumario", "mos", "nts", "busca", "trigger_esocial_update", "esocial_sync_status",
            "eventos", "xsd", "enums", "tipos", "contexto", "regras", "tabelas", "relacoes", "versoes",
        }
        assert not (removidas & tool_names)

        for name in expected:
            assert name in tool_names, f"Missing tool: {name}"

    @pytest.mark.asyncio
    async def test_schema_anunciado_e_compacto(self, mcp_client: MCPClient) -> None:
        """Opcionais aparecem só com o tipo: sem anyOf/null, que custariam tokens em todo turno."""
        tools = {t["name"]: t for t in await mcp_client.list_tools()}
        texto = json.dumps([t["inputSchema"] for t in tools.values()])
        assert "anyOf" not in texto and '"default": null' not in texto
        assert tools["campo"]["inputSchema"]["properties"]["evento"]["type"] == "string"
        assert tools["campo"]["inputSchema"]["required"] == ["nome"]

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
        assert "remuneração" in content
        assert "(URLs relativas a https://www.gov.br/esocial/pt-br/)" in content
        assert "\n  documentacao-tecnica/manuais/nt-08.pdf" in content
        assert "S-2200" not in content

    @pytest.mark.asyncio
    async def test_buscar_junta_o_mesmo_trecho_de_documentos_diferentes(self, mcp_client: MCPClient) -> None:
        result = await mcp_client.call_tool("buscar", {"consulta": "afastamento temporário"})
        content = result[0]["text"]
        assert content.startswith("2 trechos para")
        # a versão mais recente do MOS vem primeiro; a outra é citada com id e URL
        assert "[5] MOS S-1.3 (mos) · Página 256" in content
        assert "  também em [4] documentacao-tecnica/manuais/mos-s-1-2.pdf" in content

    @pytest.mark.asyncio
    async def test_buscar_prioriza_a_versao_atual_do_leiaute(self, mcp_client: MCPClient) -> None:
        result = await mcp_client.call_tool("buscar", {"consulta": "afastamento temporário"})
        content = result[0]["text"]
        # o MOS 2.5 casa mais com a consulta, mas é de um leiaute anterior
        assert content.index("[5] MOS S-1.3") < content.index("[6] MOS 2.5")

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
        assert "Documentos ativos: 6" in content
        assert "Anexos do leiaute estruturados (regra, tabela): 2 documentos, versões S-1.3" in content

    @pytest.mark.asyncio
    async def test_evento_sem_esquemas_ingeridos_explica(self, mcp_client: MCPClient) -> None:
        """evento() numa base sem pacotes XSD diz o que falta, sem quebrar."""
        with pytest.raises(RuntimeError) as exc_info:
            await mcp_client.call_tool("evento", {"codigo": "S-1200"})
        assert "rode a ingestão" in str(exc_info.value)

    @pytest.mark.asyncio
    async def test_regra_por_evento_sem_xsd_usa_o_anexo(self, mcp_client: MCPClient) -> None:
        result = await mcp_client.call_tool("regra", {"evento": "S-2200"})
        content = result[0]["text"]
        assert "Anexo de regras · versão S-1.3 · NT 08/2026" in content
        assert "REGRA_VALIDA_CPF" in content and "REGRA_EXISTE_VINCULO" not in content

    @pytest.mark.asyncio
    async def test_regra_por_nome(self, mcp_client: MCPClient) -> None:
        result = await mcp_client.call_tool("regra", {"nome": "valida_cpf"})
        content = result[0]["text"]
        assert "Eventos: S-1200, S-2200" in content and "Valida CPF do trabalhador" in content

    @pytest.mark.asyncio
    async def test_tabela_por_codigo(self, mcp_client: MCPClient) -> None:
        result = await mcp_client.call_tool("tabela", {"tabela": "1", "codigo": "103"})
        content = result[0]["text"]
        assert "Tabela 01 — Categorias de Trabalhadores" in content
        assert "103 | Empregado - Aprendiz" in content and "101 |" not in content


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
        result = await mcp_client.call_tool("buscar", {"consulta": "test'; DROP TABLE regras;--"})
        assert len(result) > 0  # Should return something, even if empty results


class TestHttp:
    """Transporte HTTP de deploy: /health aberto, /mcp exige o MCP_TOKEN."""

    @staticmethod
    def _porta_livre() -> int:
        import socket

        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            return s.getsockname()[1]

    async def _subir(self, env: dict[str, str], *extra: str) -> tuple[asyncio.subprocess.Process, int]:
        porta = self._porta_livre()
        processo = await asyncio.create_subprocess_exec(
            sys.executable, "-m", "especialista_esocial", "--transport", "http", "--port", str(porta), *extra,
            env=env, stdout=asyncio.subprocess.DEVNULL, stderr=asyncio.subprocess.PIPE,
        )
        return processo, porta

    @pytest.mark.asyncio
    async def test_http_com_token(self, seeded_database: str, monkeypatch) -> None:
        import httpx
        from fastmcp import Client
        from fastmcp.client.transports import StreamableHttpTransport

        monkeypatch.setenv("NO_PROXY", "localhost,127.0.0.1")
        env = {**os.environ, "DATABASE_URL": seeded_database, "MCP_TOKEN": "segredo-de-teste"}
        processo, porta = await self._subir(env)
        url = f"http://127.0.0.1:{porta}"
        try:
            async with httpx.AsyncClient(trust_env=False) as http:
                for _ in range(100):  # até 10 s para subir
                    try:
                        saude = await http.get(f"{url}/health")
                        break
                    except httpx.TransportError:
                        await asyncio.sleep(0.1)
                assert saude.status_code == 200 and saude.json()["status"] == "ok"
                sem_token = await http.post(f"{url}/mcp", json={})
                assert sem_token.status_code == 401
                token_errado = await http.post(
                    f"{url}/mcp", json={}, headers={"Authorization": "Bearer outro"}
                )
                assert token_errado.status_code == 401

            transporte = StreamableHttpTransport(
                f"{url}/mcp", headers={"Authorization": "Bearer segredo-de-teste"}
            )
            async with Client(transporte) as cliente:
                nomes = {t.name for t in await cliente.list_tools()}
                assert {"buscar", "mudancas", "regra"} <= nomes
                status = await cliente.call_tool("status_base", {})
                assert "Documentos ativos" in status.content[0].text
        finally:
            processo.terminate()
            await processo.wait()

    @pytest.mark.asyncio
    async def test_http_sem_token_nao_sobe(self, seeded_database: str) -> None:
        env = {k: v for k, v in os.environ.items() if k != "MCP_TOKEN"}
        env["DATABASE_URL"] = seeded_database
        processo, _ = await self._subir(env)
        _, erro = await asyncio.wait_for(processo.communicate(), timeout=30)
        assert processo.returncode == 2
        assert b"MCP_TOKEN" in erro
