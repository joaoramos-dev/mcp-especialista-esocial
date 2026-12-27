# Arquitetura — MCP Especialista eSocial

> Status: **F1 a F5 implementadas** (varredura, camada genérica, busca híbrida, XSDs estruturados por versão, anexos do leiaute, histórico de mudanças, agendamento diário e deploy em docker-compose).
> Este documento registra as decisões da revisão de arquitetura (Q1–Q16) e é a
> referência para a reescrita. Quando o código divergir dele, um dos dois está errado.

## 1. Visão

Um servidor MCP que dá a agentes de IA acesso a **toda** a documentação pública do
eSocial (leiautes, XSDs, MOS, Notas Técnicas, tabelas, manuais de desenvolvedor,
web services, perguntas frequentes), sempre atualizada e com histórico de versões.

- A **primeira varredura** captura tudo e popula o banco.
- As **varreduras seguintes** detectam apenas o que é novo, alterado ou retirado, baixam
  e ingerem só isso.
- Toda resposta cita a fonte: documento, versão, seção e URL.

## 2. Visão geral

```text
          gov.br/esocial/…  (fonte única de verdade)
                 │
   ┌─────────────▼──────────────┐   processo separado (CLI agendada, diária)
   │         Ingestão           │   ÚNICO módulo que escreve no banco
   │ crawler → detecção de      │
   │ mudança → originais →      │
   │ extração de texto →        │
   │ trechos → embeddings →     │
   │ extratores estruturados    │
   └─────────────┬──────────────┘
                 │
     PostgreSQL + pgvector        originais/ab/cd/<sha256>.<ext>
                 │
   ┌─────────────▼──────────────┐
   │   Base de conhecimento     │   módulo de leitura (FTS + vetorial + estruturado)
   └─────────────┬──────────────┘
                 │
   ┌─────────────▼──────────────┐
   │      Servidor MCP          │   só leitura; 10 tools
   └────────────────────────────┘
```

A seam entre escrita e leitura é o banco. O servidor MCP nunca escreve nem dispara varreduras.

## 3. Decisões

### Escopo e captura

| # | Decisão |
|---|---|
| Q1 | Escopo: tudo que estiver sob `gov.br/esocial/`, exceto notícias. Segue apenas links dentro desse prefixo e baixa todo arquivo de documento encontrado (pdf, zip, xsd, wsdl, xlsx, html). Legislação externa e notícias ficam para uma fase futura, se fizerem falta. |
| Q5 | Detecção de mudança: **toda varredura baixa todos os arquivos e compara o SHA-256** do conteúdo (única garantia; ver nota abaixo). URL nova cria documento; hash diferente cria **nova versão**; documento que sumiu do site é marcado como `retirado`, nunca apagado. A data "Publicado em"/"Atualizado em" da página `/view` é guardada como metadado de publicação, não usada para decidir download. |
| Q6 | Extração: texto de HTML, PDF com camada de texto, XSD, WSDL e XLSX. ZIP é aberto recursivamente, e cada arquivo interno vira um documento ligado ao ZIP de origem. PDF escaneado é registrado como `sem_texto` (metadados e hash), sem OCR na primeira fase. |
| Q10 | Varredura diária (download completo, ver Q5). Falha por documento é isolada (registrada e retentada na próxima varredura). No máximo 1 req/s, `User-Agent` genérico do projeto, respeito ao `robots.txt`. Cada varredura grava um relatório: novos, alterados, retirados e falhas. |

**Fatos do gov.br que embasam a Q5** (levantados em 22/12/2026):

- O servidor não envia `ETag`, `Last-Modified` nem `Digest`, e responde 403 a `HEAD`.
- A API REST do Plone exige login (401) e o sitemap não é público (404/403).
- Tamanho (via `GET` com `Range: bytes=0-0`) e data da página `/view` existem, mas são apenas indícios:
  um arquivo corrigido pode manter tamanho e data. Por isso o hash, após download, é a prova.
- Volume atual da página de documentação técnica: 52 arquivos, ~44 MB. O maior tem ~5 MB.

**Regras do crawler:**

- Ponto de partida: `https://www.gov.br/esocial/pt-br/documentacao-tecnica` e as demais seções de `/esocial/pt-br/`.
- Segue apenas URLs de `www.gov.br` sob `/esocial/`. Ignora `/noticias`, buscas (`/search`, `@@search`)
  e visões internas do Plone (`/view`, `folder_*`, `sendto_form` etc.), exceto quando lidas como metadado.
- Normaliza URLs: força `https`, remove fragmento (`#...`) e barra final em arquivos (`.zip/` → `.zip`).
- Leiautes publicados em HTML (`leiautes-esocial-versao-*/index.html`) são capturados como documentos, base do extrator da F4.

**Decisões de implementação da F1:**

- Página HTML é versionada pelo SHA-256 do **texto extraído**, não dos bytes: o Plone muda o HTML a cada acesso
  (menus, tokens, datas) sem mudar o conteúdo. Arquivos continuam pelo SHA-256 dos bytes.
- Retirada protegida: URL que falhou (rede, 5xx, 403) conta como presente; se uma semente falhar, se a proporção de
  falhas passar de 10% ou se o limite de URLs for atingido, a varredura não retira nada e registra o motivo.
- Itens de ZIP têm URL `<url do zip>!/<caminho interno>`. ZIP inalterado mantém os itens sem reprocessar.
- A data "Publicado em"/"Atualizado em" da página `/view` só é buscada quando o arquivo tem versão nova.

**Decisões de implementação da F2:**

- Embeddings são um passo separado, depois da varredura, e retomável: trata só trechos sem embedding.
  Ollama fora do ar não falha a varredura; a busca segue textual e os embeddings saem na próxima execução.
- Cada texto distinto (`trechos.conteudo_md5`) vai ao modelo uma vez. Cópias idênticas (o mesmo XSD em dezenas
  de ZIPs) recebem o mesmo vetor; na base real, cerca de 289 mil trechos são 137 mil textos distintos.
- Prefixos do nomic-embed-text: `search_document:` na indexação, `search_query:` na consulta.
- `buscar` funde duas listas de 60 candidatos (textual e vetorial) por RRF (k = 60), já agrupadas por conteúdo.
  Candidatos vetoriais com distância de cosseno acima de 0,35 são descartados (`BUSCA_DISTANCIA_MAXIMA`), para a
  busca não completar o resultado com trechos sem relação. Calibrado na base real: consultas pertinentes ficam
  entre 0,17 e 0,30; "receita de bolo de chocolate" fica acima de 0,38.
- Filtros (tipo, evento, retirados) valem nas duas listas; o HNSW usa `iterative_scan` para não perder candidatos filtrados.
- Sem embedder, sem embeddings na base ou com o Ollama fora do ar, `buscar` responde só pela textual e diz isso no resultado.

### Dados

| # | Decisão |
|---|---|
| Q2 | Todas as versões de cada documento são mantidas, com marcação de vigência. |
| Q3 | Duas camadas. **Genérica:** todo documento vira trechos pesquisáveis. **Estruturada:** extratores para fontes conhecidas (XSD → campos/tipos/enums; leiaute → regras/tabelas/relações). |
| Q8 | Schema recriado. Camada genérica: `fontes`, `documentos_versao`, `trechos`. As tabelas estruturadas apontam para a versão do documento de origem (**proveniência**). `mos_secoes` e `nts` deixam de existir (viram documentos). `versoes` passa a ser derivada. |
| Q9 | Originais guardados fora do banco, em pasta endereçada por hash (`originais/ab/cd/<sha256>.<ext>`). O banco guarda caminho e hash. Permite reprocessar versões antigas quando um extrator melhorar. Migra para S3 ou R2 sem mudar o desenho. |
| Q11 | Trechos divididos pela estrutura do documento (títulos, numeração `3.2.1`), com o título da seção no contexto e tamanho máximo. Sem estrutura detectável, usa tamanho fixo com sobreposição. |
| — | Embeddings: `nomic-embed-text`, 768 dimensões, via Ollama. A busca vetorial é **opcional**: sem Ollama, o sistema responde só por FTS. |

### Execução e infraestrutura

| # | Decisão |
|---|---|
| Q4 | A ingestão roda como processo separado (CLI agendada). O servidor MCP só lê. A tool pública que dispara varredura (`trigger_esocial_update`) é removida. |
| Q7 | Por enquanto tudo roda localmente (`docker-compose`: Postgres + pgvector + Ollama). O desenho já prevê migrar para um servidor próprio (Postgres, Ollama e agendamento), com o servidor MCP acessando esse banco. Na F5 o mesmo compose sobe o servidor completo (ver 4.3). |

### Interface para o agente

| # | Decisão |
|---|---|
| Q12 | 10 tools, no lugar das 17 atuais (eram 8 no desenho; regras e tabelas do leiaute ganharam tools próprias na F4). `how_to_use` sai: a descrição de cada tool no MCP é a documentação. |

| Tool | Para quê |
|---|---|
| `buscar(query, tipo_doc?, evento?, versao?)` | Busca híbrida nos trechos de toda a documentação |
| `documento(id, secao?)` | Ler um documento ou seção inteira |
| `evento(codigo?, grupo?, versao?, data?)` | Ficha estruturada: campos, regras, dependências entre eventos, tabelas usadas, versões e pacote programado |
| `campo(nome, evento?, versao?, data?)` | Onde o campo aparece, com tipo, tamanho, enum e validação |
| `dominio(nome, versao?, data?)` | Tipos e enums do XSD |
| `regra(nome?, evento?, busca?, versao?, data?)` | Regras de validação do Anexo II, com os eventos a que se aplicam (F4) |
| `tabela(tabela?, codigo?, busca?, parte?, versao?, data?)` | Tabelas de domínio do Anexo I (F4) |
| `mudancas(desde?, tipo_doc?, evento?, versao?, data?, de_versao?, de_data?)` | O que entrou, mudou ou saiu: no site desde uma data, ou na norma entre dois pacotes (F5) |
| `validar_xml(xml, evento?, versao?, data?)` | Valida contra o XSD da versão pedida, vindo da varredura |
| `status_base()` | Última varredura, contagens e falhas |

## 4. Plano de implementação

| Fase | Entrega (funcionando de ponta a ponta) |
|---|---|
| **F1 — Base** ✅ | Schema novo; crawler; detecção de mudança; pasta de originais; extração de texto (HTML, PDF, ZIP); trechos com FTS; tools `buscar`, `documento` e `status_base` |
| **F2 — Semântica** ✅ | Embeddings via Ollama; busca híbrida (RRF) |
| **F3 — XSD** ✅ | Extrator estruturado próprio (`ingestao/xsd.py`); tools `evento`, `campo`, `dominio`, `validar_xml` por versão e data (decisões em 4.1) |
| **F4 — Leiaute** ✅ | Extrator dos anexos de regras e tabelas (`ingestao/leiaute.py`); tools `regra` e `tabela`; relações e tabelas usadas na ficha do `evento`; tools e tabelas legadas removidas (decisões em 4.2) |
| **F5 — Histórico e operação** ✅ | Tool `mudancas`; agendamento diário com trava; servidor MCP em HTTP com token; deploy em docker-compose (decisões em 4.3) |

**Transição (Q14):** cada tool antiga é removida quando a substituta estiver pronta, sem camada de compatibilidade.

**XSDs do repo (Q15):** `xsd/` foi removido; os testes usam o pacote real S-1.3 em `tests/fixtures/govbr/` e a varredura é a única fonte de verdade.

### 4.1 Decisões da F3 (XSD)

| Tema | Decisão |
|---|---|
| Fonte | Os ZIPs de esquemas capturados pela varredura (87 pacotes, de 2.0 a S-1.3). A etapa `esquemas` da ingestão estrutura só os ZIPs cuja versão vigente ainda não está em `pacotes_xsd`; rodar de novo não refaz nada. |
| Pacote | Uma pasta de XSDs dentro de um ZIP. Metadados vêm do título do link no gov.br: data de produção (“produção em DD/MM/AAAA”), NT (“até NT 08/2026”) e versão. A versão real vem do namespace dos eventos (`v_S_01_03_00` → S-1.3, `v02_05_00` → 2.5), com o título como reserva. |
| Escolha do pacote | Entre os pacotes com produção ≤ data pedida (padrão: hoje): maior versão do leiaute (ou a pedida), depois maior NT, depois produção mais recente. Data futura mostra um pacote já programado. A ficha avisa o próximo pacote programado. |
| Armazenamento | Bytes de cada XSD em `xsd_arquivos` (por SHA-256, para validar sem depender da pasta de originais); árvore de campos em `estruturas`/`campos`, **deduplicada por hash da árvore**: 4.105 eventos de 87 pacotes viram 1.301 estruturas. `tipos.xsd` estruturado uma vez por SHA em `tipos_simples`. |
| Eventos 2.x | Os XSDs 2.x não trazem o código do evento: uma tabela nome do arquivo → código (`_EVENTO_POR_ARQUIVO`), conferida com os leiautes 2.x. `evtAdesao` e `evtPgtosNI` (sem código conhecido) ficam fora e aparecem como erro no resumo. |
| Campos | Cada elemento ou atributo com caminho, ocorrência, tipo nomeado, base, facetas (tamanho, padrão, dígitos, limites), valores enumerados e as marcações da documentação (`Validação:`, `REGRA:`, `CONDICAO_GRUPO:`, `CHAVE_GRUPO:`). Tipos e restrições são resolvidos pela cadeia de derivação. |
| Validação | `validar_xml` usa os XSDs do pacote em memória (includes resolvidos entre os arquivos do pacote, sem rede nem disco). XML com DOCTYPE é recusado (XXE). Um XML que só não tem `ds:Signature` é reportado como estruturalmente válido, com aviso: a assinatura é feita na transmissão. |
| Tabelas de domínio | Vêm do leiaute, não do XSD (F4, tool `tabela`); `dominio` cobre os tipos e enumerações do `tipos.xsd`. |

### 4.2 Decisões da F4 (leiaute)

| Tema | Decisão |
|---|---|
| Fonte | Os anexos “Regras” (Anexo II) e “Tabelas” (Anexo I) capturados pela varredura: `regras.html`/`tabelas.html` das pastas de leiaute em HTML (S-1.1 em diante) e os PDFs de cada versão e NT (2.2 a S-1.3), soltos ou dentro de ZIPs. Minutas, NDEs, MOS e controles de alteração ficam fora. Na base real: 100 anexos, 5.583 regras e 1.419 tabelas. |
| Correção no crawler | Páginas HTML estáticas servidas sem barra final (`.../leiautes-esocial-versao-s-1-3-nt-08-2026`) têm links relativos para a própria pasta. A extração passou a respeitar `<base href>` e, sem ele, a tratar caminhos sem extensão como pasta; antes `regras.html`/`tabelas.html` davam 404 e nunca eram capturados. |
| Extração | HTML: regras pela tabela de regras, eventos de cada regra pelos modais “Ver ocorrências”; tabelas por `<table id="NN">`, com colunas e `rowspan`/`colspan` expandidos. PDF: tira cabeçalhos e rodapés repetidos, junta linhas quebradas (preservando itens de lista), abre uma tabela a cada título “Tabela NN - Nome” (no topo ou no meio da página) e separa linhas pelo código; o texto integral fica guardado como reserva. |
| Metadados | Versão, NT e revisão vêm da URL (nome do arquivo ou pasta do HTML); o texto do documento só completa. Versões 2.x sem zeros (2.4.02 → 2.4.2), como nos XSDs. |
| Ingestão | Etapa `leiautes` (depois de `esquemas`): estrutura só as fontes cuja versão vigente ainda não está em `leiaute_docs`. Uma falha de extração fica gravada com o erro e só é tentada de novo quando o documento mudar. |
| Escolha do anexo | Acompanha o pacote XSD escolhido para versão e data: mesma versão do leiaute, NT ≤ NT do pacote, depois revisão, depois não-beta, depois HTML antes de PDF. Assim regra, tabela e estrutura do XML vêm da mesma “foto” da norma. Versão sem pacote XSD usa o anexo mais recente dela. |
| Eventos da regra | União dos eventos do modal do HTML com os eventos cujos campos citam a regra no XSD do pacote (o PDF não lista eventos). |
| Relações e tabelas usadas | Derivadas na leitura dos campos do XSD do pacote: `(1000_infoEmpregador_..._classTrib)` em validação/condição/descrição → o evento depende do S-1000; “Tabela 05” → usa a Tabela 05. Sem tabela própria: mudam junto com os XSDs. |
| Legado removido | Tools `regras`, `tabelas`, `relacoes`, `versoes`; tabelas `eventos`, `regras` (antiga), `tabelas_dominio`, `relacoes_eventos`, `versoes`; `core/repository.py`, `models/`, `scripts/ingest.py` e `scripts/sync_to_fly.py`. `status_base` passou a listar as versões estruturadas (XSD e anexos). |

### 4.3 Decisões da F5 (histórico e operação)

| Tema | Decisão |
|---|---|
| `mudancas`: dois modos | Com `desde`: o que a varredura viu no site desde a data (documentos novos, com versão nova e retirados), filtrável por `tipo_doc`; itens de ZIP contam no ZIP de origem. Sem `desde`: diff da norma entre dois pacotes XSD (e os anexos do leiaute que os acompanham). As duas perguntas não se misturam: `desde` com `evento`/`versao`/`data` é erro. |
| Lados do diff | `para` é o pacote escolhido por `versao`/`data` (padrão: hoje), como nas outras tools. `de` é `de_versao`/`de_data` ou, por padrão, o pacote anterior **com estrutura diferente** (pacotes que só republicam os mesmos XSDs são pulados). Mesmo pacote nos dois lados é erro. |
| O que o diff compara | Eventos novos, removidos e alterados; por campo (pelo caminho): ocorrência, tipo, facetas, valores incluídos/excluídos/redescritos, descrição, validação, condição, chave, regras citadas e escolha. Regras novas, removidas e com texto alterado (texto normalizado). Tabelas novas, removidas e com códigos novos, removidos ou de texto alterado. Com `evento`, só as regras citadas pelos campos dele e sem tabelas. |
| Formatos diferentes | Anexo em PDF de um lado e HTML do outro geram diferenças falsas de texto. O diff tenta os dois lados no mesmo formato e, quando não há, compara só nomes e códigos e avisa. |
| Agendamento | A própria CLI agenda: `--agendar HH:MM` (fuso `--fuso` ou `INGESTAO_FUSO`, padrão America/Sao_Paulo) fica no ar e roda todas as etapas uma vez por dia; `--agora` roda também ao subir. Uma execução que falha é registrada e não derruba o agendamento. Sem cron no container. |
| Trava | Cada execução segura um advisory lock do Postgres numa conexão: duas ingestões no mesmo banco nunca rodam juntas (a segunda sai com código 3). Com a trava na mão, varreduras que ficaram `rodando` (processo morto) viram `falhou`. |
| Servidor MCP | STDIO para uso local; HTTP (Streamable HTTP em `/mcp`) para o servidor. HTTP exige `MCP_TOKEN` (Bearer, comparação em tempo constante) e não sobe sem ele, salvo `--sem-token` numa rede fechada. `/health` fica fora da autenticação e responde 503 se o banco cair. |
| Deploy | Uma imagem (Python 3.13, uv, usuário sem privilégio) para os dois processos. `docker-compose`: `postgres` e `ollama` sempre; no perfil `servidor`, `ollama-modelo` (baixa o `nomic-embed-text`), `mcp` (HTTP) e `ingestao` (agendada, com volume para os originais). Migrar para um servidor próprio é copiar o compose e o `.env`. |
| Legado removido | `fly.toml`, `scripts/setup_db.py` (o compose aplica `db/schema.sql`), transporte SSE e o job de e2e com Postgres sem pgvector no CI. |
| Correção no crawler | Link com âncora (`regras.html#REGRA_X`) não dá mais título à página: o índice dos leiautes linka cada regra e tabela, e a página ficava com o nome da primeira. |

### 4.4 Linha do tempo de campos e eventos

| Tema | Decisão |
|---|---|
| Pergunta | Quando um campo ou evento entrou, mudou, mudou de grupo e saiu, ao longo de toda a norma, sem o agente precisar saber quais versões comparar. Antes, `campo` respondia só sobre uma vigência e dava "não encontrado" para campo que já existiu (ex.: `nisMed`, retirado do S-2220 no S-1.0). |
| Cadeia | Um pacote por leiaute e data de produção, em ordem de leiaute e data (`BaseEsquemas.cadeia()`). O gov.br republica um pacote com o mesmo nome de arquivo e sufixo novo (`x.zip`, `x-1.zip`, `x-1-1.zip`, `x-2.zip`), às vezes com outra NT no título; a cadeia fica com a publicação mais recente (maior NT, depois maior sufixo). Ordenar pela NT do título fazia campos oscilarem (entrou, saiu, entrou). Na base real: 70 pacotes efetivos dos 87 capturados. O mesmo sufixo passou a desempatar a escolha da vigência, que antes comparava a URL como texto e podia preferir a publicação mais antiga. |
| Cálculo | Na leitura, sem tabela derivada: as estruturas já são deduplicadas por hash, então a linha do tempo de um evento compara só as estruturas distintas consecutivas (S-1200: 38 marcos em 70 pacotes, 0,3 s). Nada a manter em dia na ingestão. |
| Campo movido | Campo que sai de um grupo e entra em outro com o mesmo nome e natureza é um movimento, não uma saída mais uma entrada, quando o nome é único entre os que saíram e entre os que entraram. Vale também para o diff de `mudancas` (S-2220, 2.4.2 → 2.5: 12 movidos que antes apareciam como 12 remoções e 12 adições). Campo renomeado continua sendo saída mais entrada. |
| Evento ausente | Cada pacote traz todos os eventos da versão; evento ausente num pacote foi retirado daquele leiaute, e os campos dele saem junto. |
| Tools | `campo(historico=True)` e `evento(codigo, historico=True)`, sem tool nova (cada tool custa contexto em todo turno). Sem `historico`, `campo` termina com uma linha de resumo da linha do tempo; campo que não existe na vigência pedida responde com a linha do tempo em vez de erro. Ocorrências com a mesma história em eventos diferentes são agrupadas. Com `evento`, o `de` padrão de `mudancas` passou a ser o último pacote em que aquele evento mudou. |

### 4.5 Respostas enxutas (custo em tokens)

Medido na base real com um conjunto fixo de 15 chamadas (`buscar`, `documento`, `evento`, `campo`, `regra`, `tabela`, `mudancas`, `status_base`), em caracteres (~4 por token):

| O quê | Antes | Depois |
|---|---|---|
| Descrições e schemas das tools (pago em todo turno) | 11.854 | 6.592 (−44%) |
| `buscar` (3 consultas) | 17.584 | 9.698 (−45%) |
| `evento` (4 fichas) | 35.123 | 27.979 (−20%) |
| Conjunto inteiro | 80.640 | 65.610 (−19%) |

| Tema | Decisão |
|---|---|
| Schema anunciado | `tools/schema.py` (`SchemaCompacto`, um `Transform` da FastMCP) tira `anyOf [tipo, null]`, `default: null`, `title` e `additionalProperties` do schema que vai ao cliente. A validação continua na assinatura das funções, no servidor. |
| Descrições | Uma frase por tool. O que vale para todas (`versao` e `data` escolhem o pacote; data futura = pacote programado) fica uma vez nas instruções do servidor. |
| `buscar` | 6 resultados por padrão (antes 10), recorte de até 2×35 palavras sem marcadores «», URL relativa a `https://www.gov.br/esocial/pt-br/` (dita uma vez no cabeçalho, então a resposta continua citando a URL). O mesmo parágrafo em documentos diferentes (versões do MOS, do Manual do Desenvolvedor) vira um resultado, com a versão mais recente primeiro e até 3 "também em [id] url". Por isso a busca pede 30 candidatos e mostra os 6 primeiros grupos: na consulta "afastamento temporário por doença prazo de envio", os 6 resultados cobrem 30 documentos. |
| Ficha do `evento` | As regras viram contagem + `regra(evento=...)`; as versões viram "existe em N leiautes, desde o X" + `historico=True`; descrições de valores na árvore cortadas em 40 caracteres (só os códigos quando o corte as deixaria iguais); descrição de grupo em 55; o padrão `.*[^\s].*` ("não vazio"), presente em quase todo campo texto, não aparece. O detalhe completo continua em `campo()` e `evento(grupo=...)`. |

| Versão atual primeiro | A base guarda todas as versões, então a busca textual achava o MOS 2.5 antes do S-1.3 (o texto antigo às vezes casa mais com a consulta). Cada candidato recebe a versão do leiaute tirada do nome do arquivo ou do título (`versao_documento`); a pontuação RRF é dividida por `1 + 0,5 × distância`, contando quantas versões o documento está atrás da mais recente entre os candidatos. Documentos sem versão (páginas, FAQ, manuais do usuário) não mudam. Consulta que cita uma versão ("afastamento 2.5") não é rebaixada. É ordem, não filtro: assunto que só existe em versões antigas (ex.: `nisMed`) continua sendo achado. |

| Ordem dos embeddings | Em CPU (4 núcleos, sem GPU), o nomic-embed-text faz cerca de 4,6 textos/s com lote de 64 (3,6/s com 32); os 132 mil textos pendentes da base real levam umas 8 horas. A geração vai do mais atual para o mais antigo: documentos S-1.3, depois S-1.0 a S-1.2, os sem versão e por fim os 2.x (versão pelo nome do arquivo ou pelo título). Escolher a ordem custa 1,4 s por lote na base real (~10% do tempo). Quem consulta no meio da rodada já acha por sentido a norma atual. |

### 4.6 Cobertura dos arquivos antigos

| Tema | Decisão |
|---|---|
| Formato do arquivo | Extensão da URL só quando é de um formato com extrator; senão o `Content-Type`; senão a assinatura dos primeiros bytes (`%PDF-`, `PK`, `Rar!`). O MOS v2.2 e o Manual do Desenvolvedor v1.0, os documentos mais antigos do site, são PDFs servidos em URLs que terminam em "v2.2" e "versao1.0" e ficavam `nao_suportado` por causa do ".2" e do ".0". |
| RAR | Os leiautes S-1.0, 2.4.01 e 2.4.02 beta só existem em RAR (RAR4). Lidos pela libarchive (`libarchive-c`; na imagem, o pacote `libarchive13t64`), com os mesmos limites do ZIP; cada item vira um documento ligado ao RAR, como no ZIP. Sem `unrar`, que não é software livre. |
| Word 97-2003 e RTF | Os 12 modelos de documento do empregador doméstico são `.doc`: 11 em Word 97-2003 (OLE) e 1 RTF com extensão `.doc`. O Word é lido pela tabela de trechos do formato [MS-DOC] (`olefile` para abrir o OLE; texto de 8 bits em cp1252 ou UTF-16 por trecho); dos campos fica só o resultado, e célula de tabela vira " \| ". O RTF passa pelo `striprtf`. As duas bibliotecas são Python puro, sem LibreOffice nem antiword na imagem. A assinatura só decide quando a extensão não é de documento: `.docx` e `.odt` são ZIP por dentro e continuam `nao_suportado` em vez de abertos como ZIP. |
| Data dos pacotes antigos | Sem data no título nem no nome do arquivo, a data de produção vinha do "Atualizado em" da página. Em 03/04/2017 o gov.br republicou juntos os pacotes 2.0, 2.1, 2.2 e 2.2.01, e os quatro ficavam com essa data: nenhum pacote valia para datas antes de abril de 2017. Agora, quando o XSD mais recente do ZIP (carimbo de cada item) é anterior à data da página, vale a data dele: 2.0 em 29/04/2015, 2.1 em 26/06/2015, 2.2 em 05/09/2016, 2.2.01 em 22/03/2017. Datas do título ou do nome do arquivo continuam valendo primeiro, porque pacotes novos repetem XSDs antigos com o carimbo antigo. Antes de 2018 o eSocial não tinha produção para as empresas: para essas versões a data é a de publicação. |
| Manual do Desenvolvedor | O título oficial é "Manual de Orientação do Desenvolvedor do eSocial", que caía na regra do MOS. Ganhou o tipo `manual_desenvolvedor`, testado antes do MOS. Como o tipo só era gravado quando o conteúdo mudava, a varredura agora reclassifica toda a base no fim (`reclassificados` no relatório): uma regra nova vale também para o que já foi capturado. |
| Títulos | O título vem do primeiro link que nomeia o documento; depois do `<title>` da página ou dos metadados do arquivo; por último, do nome do arquivo. Texto de link que não nomeia nada ("aqui", "Baixar no formato PDF", números de paginação, "Mais…") é descartado, assim como travessões nas pontas e o prefixo "Microsoft Word - " dos metadados. Uma fonte que não mudou também tem o título revisto a cada varredura: o botão "Abrir menu principal de navegação" chegou a virar título de 13 páginas numa versão antiga, e o conteúdo inalterado nunca seria extraído de novo. |
| Reprocessamento | Mesmo conteúdo cuja extração deu `erro`, ou ficou `nao_suportado` num formato que hoje tem extrator, é extraído de novo na próxima varredura (lido da pasta de originais, sem baixar). Formato que continua sem extrator (`.docx`, `.odt`) não é reprocessado todo dia. |

### 4.7 Servidor gratuito

| Tema | Decisão |
|---|---|
| Onde | VM ARM do Always Free da Oracle Cloud (4 núcleos, 24 GB, 200 GB, sem prazo), com o mesmo compose. A base (2,2 GB no Postgres e 1,3 GB de originais) não cabe nos planos gratuitos de Postgres gerenciado (~0,5 GB), e as VMs gratuitas da Google, AWS e Azure têm 1 GB de RAM (pouco para o Ollama) ou vencem em 12 meses. Passo a passo em `docs/deploy-oracle.md`. |
| Sem VM | No próprio computador (Windows, `docs/rodar-no-windows.md`): o compose sobe banco, Ollama e ingestão, e o Claude Desktop abre o servidor por STDIO com `docker compose run --rm -T mcp`, sem porta nem token. Funciona só com o PC ligado e só para quem usa o PC. Por isso a ingestão agendada roda ao subir quando nenhuma varredura começou desde o último horário marcado (base nova ou PC desligado nessa hora), e espera em parcelas de 5 minutos conferindo o relógio, porque um sleep longo acorda atrasado depois de o PC suspender. |
| HTTPS | Perfil `https` no compose: Caddy na frente do `mcp`, com certificado automático do Let's Encrypt. Sem domínio próprio, `<ip-com-hifens>.sslip.io`. A porta 8000 fica só no localhost da VM. |
| Primeira carga | Com a base vazia, o serviço `ingestao` começa a carga ao subir. A VM refaz a base sozinha (varredura de ~1 h e embeddings de horas, do S-1.3 para trás). Mudança de servidor usa `pg_dump -Fc` e `pg_restore --clean --if-exists --no-owner`: testado com a base de 24/12/2026, dump de 1,1 GB e restauração em 4 minutos, mesmas contagens e tools respondendo. |

## 5. Testes (Q16)

- Testes automáticos usam **fixtures gravadas**: um retrato de páginas e arquivos reais do gov.br, servido localmente. Cobrem a descoberta de links, a detecção de mudança (novo/alterado/retirado), a extração e a ingestão.
- Os testes de ingestão e leitura rodam contra **Postgres real** (pgvector em container), não fakes.
- Os testes das tools passam pela **interface MCP**, não pelas funções privadas de formatação.
- Uma **varredura real manual** valida contra o site de verdade.

## 6. Problemas do código atual que este desenho resolve

| Problema | Resolução |
|---|---|
| 7 de 10 tabelas dependem de JSONs de outro projeto, fora deste repo | A varredura é a fonte de verdade (Q1) |
| `relacoes_eventos` e `versoes` nunca são populadas | Versões derivadas do histórico (Q2/Q8); relações vêm do extrator do leiaute (F4) |
| Dois caminhos de escrita (`ingest.py` e watcher), um deles com JSONB serializado duas vezes | Ingestão é o único módulo que escreve (Q4) |
| XSDs fora do pacote; `validar_xml` quebra no container | XSD vem da varredura, por versão (Q15) |
| 17 tools sobrepostas e manual `how_to_use` duplicado | 10 tools orientadas a tarefa (Q12) |
| Tool pública dispara scraping e escrita | Servidor só lê (Q4) |
