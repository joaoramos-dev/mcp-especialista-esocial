# MCP Especialista eSocial

Servidor MCP que torna consultável por IA **toda a documentação oficial do eSocial** publicada no gov.br:
leiautes, Manual de Orientação (MOS), notas técnicas, notas orientativas, XSDs, WSDLs, manuais e páginas do site.

> **Status: em desenvolvimento.** F1 (varredura do gov.br + busca textual) e F2 (busca semântica híbrida) estão prontas.
> Extratores estruturados (XSD, leiaute) e histórico de mudanças vêm nas próximas fases.
> O desenho completo está em [`docs/arquitetura.md`](docs/arquitetura.md).

## Como funciona

```text
gov.br/esocial ──► varredura (CLI agendada) ──► PostgreSQL ◄── servidor MCP (só leitura) ◄── Claude, Cursor...
                    • descobre links           • fontes          • buscar
                    • baixa e compara SHA-256  • versões         • documento
                    • extrai texto, divide     • trechos (FTS)   • status_base
                      em trechos               • varreduras
```

- **Primeira varredura:** captura tudo sob `gov.br/esocial/` (exceto notícias), inclusive o conteúdo dos ZIPs.
- **Varreduras seguintes:** baixam tudo de novo e comparam o hash. O que é novo entra, o que mudou vira
  uma nova versão (a antiga é mantida) e o que sumiu do site é marcado como retirado.
- Os arquivos originais ficam numa pasta endereçada por hash (`originais/ab/cd/<sha256>.<ext>`).

## Rodando localmente

Requisitos: Python 3.11+, [uv](https://docs.astral.sh/uv/) e Docker.

```bash
uv sync
```

```bash
docker compose up -d
```

```bash
cp .env.example .env   # ajuste DATABASE_URL para postgresql://esocial:esocial@localhost:5434/esocial_knowledge
```

Baixar o modelo de embeddings (uma vez):

```bash
docker compose exec ollama ollama pull nomic-embed-text
```

Popular a base. A primeira varredura leva cerca de 1 hora (1 requisição por segundo); em seguida
o mesmo comando gera os embeddings da busca semântica:

```bash
uv run python -m especialista_esocial.ingestao -v
```

Sem Ollama, a varredura funciona e a busca fica só textual. Para gerar só os embeddings pendentes:
`--so-embeddings`; para pular essa etapa: `--sem-embeddings`.

Subir o servidor MCP (STDIO):

```bash
uv run python -m especialista_esocial
```

Configuração no cliente MCP (ex.: Claude Desktop):

```json
{
  "mcpServers": {
    "especialista-esocial": {
      "command": "uv",
      "args": ["run", "--directory", "/caminho/para/mcp-especialista-esocial", "python", "-m", "especialista_esocial"],
      "env": {
        "DATABASE_URL": "postgresql://esocial:esocial@localhost:5434/esocial_knowledge",
        "OLLAMA_HOST": "http://localhost:11434"
      }
    }
  }
}
```

## Tools

| Tool | Para quê |
|---|---|
| `buscar(consulta, tipo_doc?, evento?)` | Busca híbrida (textual + semântica) em toda a documentação capturada; devolve trechos com o documento de origem |
| `documento(id, secao?, parte?, versao?)` | Lê um documento: metadados, versões, itens (se for ZIP) e texto |
| `status_base()` | Última varredura (novos, alterados, retirados, falhas) e documentos por tipo |

Tools legadas, que leem tabelas estruturadas populadas por `scripts/ingest.py` e serão substituídas
nas fases F3/F4: `eventos`, `xsd`, `regras`, `tabelas`, `enums`, `tipos`, `relacoes`, `versoes`,
`contexto` e `validar_xml`.

## Estrutura

```text
src/especialista_esocial/
├── ingestao/   # varredura: escopo, fetcher, extração, trechos, originais, registro
├── core/       # leitura: documentos (camada genérica), repository (tabelas estruturadas), xsd_parser
├── infra/      # postgres, embeddings, schema_cache
├── models/     # DTOs Pydantic das tools legadas
├── tools/      # tools MCP
└── server.py   # FastMCP
db/schema.sql   # schema completo
tests/          # inclui fixtures reais do gov.br (tests/fixtures/govbr)
```

## Testes

```bash
uv run pytest
```

Os testes de varredura, integração e E2E sobem um Postgres com pgvector via Docker e pulam sozinhos sem ele.

## Licença

MIT
