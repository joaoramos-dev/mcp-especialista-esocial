# MCP Especialista eSocial

Servidor MCP que torna consultável por IA **toda a documentação oficial do eSocial** publicada no gov.br:
leiautes, Manual de Orientação (MOS), notas técnicas, notas orientativas, XSDs, WSDLs, manuais e páginas do site.

> **Status: em desenvolvimento.** Prontas: F1 (varredura do gov.br + busca textual), F2 (busca semântica híbrida),
> F3 (XSDs estruturados por versão + validação de XML) e F4 (regras de validação, tabelas de domínio e relações
> entre eventos). O histórico de mudanças, o agendamento e o deploy vêm na F5.
> O desenho completo está em [`docs/arquitetura.md`](docs/arquitetura.md).

## Como funciona

```text
gov.br/esocial ──► ingestão (CLI agendada) ──► PostgreSQL ◄── servidor MCP (só leitura) ◄── Claude, Cursor...
                    1. varredura              • fontes, versões   • buscar, documento, status_base
                       (baixa, SHA-256,       • trechos + vetores • evento, campo, dominio
                        extrai, divide)       • pacotes XSD,      • validar_xml
                    2. esquemas (XSD)           campos, tipos     • regra, tabela
                    3. leiautes (anexos)      • regras, tabelas
                    4. embeddings
```

- **Primeira varredura:** captura tudo sob `gov.br/esocial/` (exceto notícias), inclusive o conteúdo dos ZIPs.
- **Varreduras seguintes:** baixam tudo de novo e comparam o hash. O que é novo entra, o que mudou vira
  uma nova versão (a antiga é mantida) e o que sumiu do site é marcado como retirado.
- Os arquivos originais ficam numa pasta endereçada por hash (`originais/ab/cd/<sha256>.<ext>`).
- **Esquemas:** cada pacote de XSDs novo (de 2.x a S-1.3) vira uma árvore de campos por evento, com tipos,
  tamanhos, valores permitidos, condições e regras. As tools escolhem o pacote em produção na data pedida
  (padrão: hoje) e avisam quando há um pacote programado.
- **Anexos do leiaute:** os anexos de regras (Anexo II) e de tabelas (Anexo I), em HTML ou PDF, de todas as
  versões e NTs, viram regras e tabelas consultáveis. Relações entre eventos e tabelas usadas por cada evento
  são derivadas dos campos do XSD, que citam campos de outros eventos e as tabelas.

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
o mesmo comando estrutura os XSDs e os anexos do leiaute e gera os embeddings da busca semântica:

```bash
uv run python -m especialista_esocial.ingestao -v
```

Para rodar só algumas etapas, use `--etapas` (padrão: `varredura,esquemas,leiautes,embeddings`), por exemplo
só os embeddings pendentes:

```bash
uv run python -m especialista_esocial.ingestao --etapas embeddings
```

Sem Ollama, as outras etapas funcionam e a busca fica só textual.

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
| `evento(codigo?, grupo?, versao?, data?)` | Sem código, lista os eventos do pacote. Com código, mostra a árvore de campos do XSD (ocorrência, tipo, tamanho, valores), as regras, de quais eventos depende e quais o citam, as tabelas do leiaute usadas, as versões em que o evento existe e o próximo pacote programado. Com `grupo`, detalha cada campo do grupo |
| `campo(nome, evento?, versao?, data?)` | Onde um campo aparece e como é definido: descrição, tipo, valores, condição, validação |
| `dominio(nome, versao?, data?)` | Tipos e enumerações do `tipos.xsd`, com valores e onde são usados |
| `validar_xml(xml, evento?, versao?, data?)` | Valida o XML contra o XSD oficial (evento e versão vêm do namespace); erros com linha e caminho |
| `regra(nome?, evento?, busca?, versao?, data?)` | Regras de validação (Anexo II do leiaute): texto integral e eventos a que se aplicam; lista por evento ou por palavras |
| `tabela(tabela?, codigo?, busca?, parte?, versao?, data?)` | Tabelas de domínio (Anexo I): categorias, naturezas de rubrica, motivos, países... por número ou nome, filtrando por código ou palavras |

`evento`, `campo`, `dominio`, `validar_xml`, `regra` e `tabela` usam a mesma "foto" da norma: o pacote XSD
em produção na data pedida (padrão: hoje) e o anexo do leiaute da mesma versão até a NT desse pacote.

## Estrutura

```text
src/especialista_esocial/
├── ingestao/   # varredura (escopo, fetcher, extração, trechos, originais), xsd/esquemas, leiaute/leiautes, embeddings
├── core/       # leitura: documentos (camada genérica), esquemas (XSD), leiaute (regras, tabelas, relações)
├── infra/      # postgres, embeddings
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
