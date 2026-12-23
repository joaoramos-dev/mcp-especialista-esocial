# MCP Especialista eSocial

Objetivo: a base tem toda a documentação oficial do eSocial, de todas as versões desde a primeira, e se mantém atualizada sozinha pela ingestão diária. Código, documentação, mensagens das tools e commits em português.

## Invariantes

- A ingestão é o único caminho de escrita no banco; o servidor MCP só lê.
- Nada sai da base: documento que some do site fica `retirado`, e conteúdo novo vira uma captura nova ao lado das anteriores.
- Toda resposta das tools cita documento, leiaute, NT e URL.
- Eventos, campos, regras e tabelas de uma resposta vêm da mesma vigência.
- Detecção de mudança só por SHA-256 do conteúdo baixado: o gov.br não envia ETag nem Last-Modified, e responde 403 a HEAD.

## Vocabulário: `CONTEXT.md`

Leia antes de nomear tabela, coluna, função, parâmetro ou texto de tool. Use o termo do glossário e evite os listados em _Avoid_. Termo novo ou ambíguo: resolva com a pessoa e registre no glossário na hora.

## Decisões: `docs/arquitetura.md`

Leia antes de mudar escopo da varredura, schema, tools ou deploy. Decisão nova que seja difícil de desfazer vira uma linha na seção da fase correspondente, com o porquê.

## Testes

- Os testes com banco sobem `pgvector/pgvector:pg16` por testcontainers e pulam sozinhos sem Docker: com muitos `skipped`, o Docker caiu.
- As fixtures em `tests/fixtures/govbr` são recortes reais do site. Caso novo do gov.br pede recorte novo da página ou arquivo real.
- Tools são testadas pela interface MCP (`fastmcp.Client`), não pelas funções de formatação.
- Fixtures assíncronas de escopo de módulo usam `loop_scope="module"` no fixture e no marcador do teste.

## Particularidades do site do eSocial

- Escopo: tudo sob `gov.br/esocial/`, exceto notícias; no máximo 1 requisição por segundo, com User-Agent genérico, sem dados do projeto ou de quem roda.
- Páginas servidas sem barra final têm links relativos à própria pasta; a extração respeita `<base href>`.
- Link com âncora (`regras.html#REGRA_X`) é referência, não título da página.
- Anexos em PDF e em HTML diferem no texto: compare regras e tabelas dentro do mesmo formato.
- Metadados de leiaute, NT e revisão vêm primeiro da URL; o texto do documento só completa.
