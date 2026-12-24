# MCP Especialista eSocial

Servidor MCP que torna consultável por IA **toda a documentação oficial do eSocial** publicada no gov.br:
leiautes, Manual de Orientação (MOS), notas técnicas, notas orientativas, XSDs, WSDLs, manuais e páginas do site.

> **Status:** F1 a F5 prontas: varredura do gov.br, busca híbrida (textual + semântica), XSDs estruturados por
> versão com validação de XML, regras e tabelas do leiaute, histórico de mudanças, ingestão diária agendada e
> deploy em docker-compose. O desenho completo está em [`docs/arquitetura.md`](docs/arquitetura.md).

## Como funciona

```text
gov.br/esocial ──► ingestão (diária) ──► PostgreSQL ◄── servidor MCP (só leitura) ◄── Claude, Cursor...
                    1. varredura              • fontes, versões   • buscar, documento, status_base
                       (baixa, SHA-256,       • trechos + vetores • evento, campo, dominio
                        extrai, divide)       • pacotes XSD,      • validar_xml
                    2. esquemas (XSD)           campos, tipos     • regra, tabela
                    3. leiautes (anexos)      • regras, tabelas   • mudancas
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
- **Mudanças:** o histórico de versões responde o que entrou, mudou ou saiu do site desde uma data, e a
  comparação entre dois pacotes responde o que mudou na norma (campos, regras e tabelas). A linha do tempo
  de um campo ou evento mostra em que pacote ele entrou, mudou, mudou de grupo e saiu, desde o leiaute 2.0.

## Rodando localmente

Requisitos: Python 3.13+, [uv](https://docs.astral.sh/uv/) e Docker.

```bash
uv sync
```

```bash
docker compose up -d
```

Sobe o Postgres (com o schema) e o Ollama. Depois copie a configuração; o padrão já aponta para eles:

```bash
cp .env.example .env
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

## Servidor completo (deploy)

O mesmo `docker-compose.yml` sobe tudo num servidor: banco, Ollama (e o download do modelo), o servidor MCP
em HTTP e a ingestão diária. Gere um token, coloque no `.env` como `MCP_TOKEN` e ajuste `POSTGRES_PASSWORD`:

```bash
python -c "import secrets; print(secrets.token_urlsafe(32))"
```

```bash
docker compose --profile servidor up -d --build
```

- `mcp`: servidor MCP em `http://<host>:8000/mcp` (Streamable HTTP), com `Authorization: Bearer <MCP_TOKEN>`.
  `/health` responde sem token. Sem `MCP_TOKEN`, o servidor HTTP não sobe.
- `ingestao`: roda varredura, esquemas, leiautes e embeddings todo dia às `INGESTAO_HORARIO` (padrão 03:17,
  fuso `INGESTAO_FUSO`, padrão America/Sao_Paulo). Uma trava no banco impede duas ingestões ao mesmo tempo.
  A primeira varredura completa leva cerca de 1 hora. Para disparar uma fora de hora:

```bash
docker compose --profile servidor run --rm ingestao python -m especialista_esocial.ingestao -v
```

Para expor na internet, acrescente `--profile https` (Caddy na frente da porta 8000, com `DOMINIO` no `.env`). Passo a passo de um servidor gratuito, na Oracle Cloud: [docs/deploy-oracle.md](docs/deploy-oracle.md).
Sem servidor, no próprio computador com Docker Desktop: [docs/rodar-no-windows.md](docs/rodar-no-windows.md).
Configuração no cliente MCP, para clientes que aceitam servidor remoto com cabeçalho:

```json
{
  "mcpServers": {
    "especialista-esocial": {
      "type": "http",
      "url": "https://seu-servidor/mcp",
      "headers": { "Authorization": "Bearer <MCP_TOKEN>" }
    }
  }
}
```

Fora do compose, a ingestão agendada é o mesmo comando com `--agendar` (`--agora` roda também ao subir):

```bash
uv run python -m especialista_esocial.ingestao --agendar 03:17 --agora -v
```

## Tools

| Tool | Para quê |
|---|---|
| `buscar(consulta, tipo_doc?, evento?, limite?)` | Busca híbrida (textual + semântica) em toda a documentação capturada; devolve trechos com o documento de origem, juntando o mesmo parágrafo de documentos diferentes |
| `documento(id, secao?, parte?, versao?)` | Lê um documento: metadados, versões, itens (se for ZIP) e texto |
| `status_base()` | Última varredura (novos, alterados, retirados, falhas) e documentos por tipo |
| `evento(codigo?, grupo?, versao?, data?, historico?)` | Sem código, lista os eventos do pacote. Com código, mostra a árvore de campos do XSD (ocorrência, tipo, tamanho, valores), as regras, de quais eventos depende e quais o citam, as tabelas do leiaute usadas, as versões em que o evento existe e o próximo pacote programado. Com `grupo`, detalha cada campo do grupo. Com `historico`, a linha do tempo: em que pacotes o evento entrou, mudou (campos que entraram, saíram, mudaram de grupo ou foram alterados) e saiu |
| `campo(nome, evento?, versao?, data?, historico?)` | Onde um campo aparece e como é definido: descrição, tipo, valores, condição, validação. Com `historico`, a linha do tempo do campo em toda a norma; campo que já saiu responde com ela |
| `dominio(nome, versao?, data?)` | Tipos e enumerações do `tipos.xsd`, com valores e onde são usados |
| `validar_xml(xml, evento?, versao?, data?)` | Valida o XML contra o XSD oficial (evento e versão vêm do namespace); erros com linha e caminho |
| `regra(nome?, evento?, busca?, versao?, data?)` | Regras de validação (Anexo II do leiaute): texto integral e eventos a que se aplicam; lista por evento ou por palavras |
| `tabela(tabela?, codigo?, busca?, parte?, versao?, data?)` | Tabelas de domínio (Anexo I): categorias, naturezas de rubrica, motivos, países... por número ou nome, filtrando por código ou palavras |
| `mudancas(desde?, tipo_doc?, evento?, versao?, data?, de_versao?, de_data?, parte?)` | Com `desde`: documentos novos, alterados e retirados do site desde a data. Sem `desde`: o que mudou na norma entre dois pacotes (padrão: o vigente contra o anterior) — eventos, campos, regras e tabelas, ou só o que afeta um `evento` |

`evento`, `campo`, `dominio`, `validar_xml`, `regra`, `tabela` e `mudancas` usam a mesma "foto" da norma: o pacote XSD
em produção na data pedida (padrão: hoje) e o anexo do leiaute da mesma versão até a NT desse pacote.

## Estrutura

```text
src/especialista_esocial/
├── ingestao/   # varredura (escopo, fetcher, extração, trechos, originais), xsd/esquemas, leiaute/leiautes, embeddings, agenda
├── core/       # leitura: documentos (camada genérica), esquemas (XSD), leiaute (regras, tabelas, relações), mudancas
├── infra/      # postgres, embeddings
├── tools/      # tools MCP
└── server.py   # FastMCP (STDIO ou HTTP com token, /health)
db/schema.sql   # schema completo (aplicado pelo Postgres do compose na criação do volume)
Dockerfile      # imagem única: servidor MCP (padrão) e ingestão
docker-compose.yml
tests/          # inclui fixtures reais do gov.br (tests/fixtures/govbr)
```

## Testes

```bash
uv run pytest
```

Os testes de varredura, integração e E2E sobem um Postgres com pgvector via Docker e pulam sozinhos sem ele.

## Licença

MIT
