-- eSocial Knowledge - PostgreSQL Schema
-- Embeddings: nomic-embed-text via Ollama, 768 dimensões
-- (deve casar com EMBEDDING_DIM em src/especialista_esocial/infra/embeddings.py)
-- Extensions
CREATE EXTENSION IF NOT EXISTS pg_trgm;
CREATE EXTENSION IF NOT EXISTS vector;

-- =====================================================================
-- Camada genérica (docs/arquitetura.md, Q2/Q3/Q5/Q8/Q9/Q10)
-- Escrita apenas pelo módulo de ingestão; o servidor MCP só lê.
-- =====================================================================

-- Uma URL capturada (página, arquivo, ou item dentro de um ZIP: "<url do zip>!/<caminho>")
CREATE TABLE fontes (
    id SERIAL PRIMARY KEY,
    url TEXT NOT NULL UNIQUE,
    tipo_doc VARCHAR(30) NOT NULL,           -- nota_tecnica, mos, leiaute, xsd, pagina, ...
    origem_id INTEGER REFERENCES fontes(id) ON DELETE CASCADE,  -- ZIP de onde veio
    titulo TEXT,
    status VARCHAR(20) NOT NULL DEFAULT 'ativo',  -- ativo | retirado
    primeira_captura TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    ultima_captura TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    retirado_em TIMESTAMPTZ
);

CREATE INDEX idx_fontes_tipo ON fontes(tipo_doc);
CREATE INDEX idx_fontes_origem ON fontes(origem_id);

-- Cada conteúdo distinto (por SHA-256) já visto numa fonte. Nunca apagado (Q2).
CREATE TABLE documentos_versao (
    id SERIAL PRIMARY KEY,
    fonte_id INTEGER NOT NULL REFERENCES fontes(id) ON DELETE CASCADE,
    sha256 CHAR(64) NOT NULL,
    tamanho BIGINT NOT NULL,
    content_type TEXT,
    caminho_original TEXT,                   -- relativo à pasta de originais (Q9); NULL p/ páginas
    publicado_em TEXT,                       -- "Publicado em"/"Atualizado em" do Plone, quando houver
    capturado_em TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    vigente BOOLEAN NOT NULL DEFAULT TRUE,   -- a versão mais recente da fonte
    status_extracao VARCHAR(20) NOT NULL,    -- ok | sem_texto | nao_suportado | erro
    erro TEXT,
    UNIQUE (fonte_id, sha256)
);

CREATE UNIQUE INDEX idx_versao_vigente ON documentos_versao(fonte_id) WHERE vigente;

-- Trechos pesquisáveis de uma versão (Q11)
CREATE TABLE trechos (
    id SERIAL PRIMARY KEY,
    versao_id INTEGER NOT NULL REFERENCES documentos_versao(id) ON DELETE CASCADE,
    ordem INTEGER NOT NULL,
    secao TEXT NOT NULL DEFAULT '',
    texto TEXT NOT NULL,
    tsv TSVECTOR GENERATED ALWAYS AS (
        setweight(to_tsvector('portuguese', secao), 'A') ||
        setweight(to_tsvector('portuguese', texto), 'B')
    ) STORED,
    -- identidade do conteúdo do trecho: cópias idênticas (o mesmo XSD em vários ZIPs)
    -- compartilham embedding e aparecem uma vez só na busca
    conteudo_md5 TEXT GENERATED ALWAYS AS (md5(secao || E'\n' || texto)) STORED,
    embedding VECTOR(768),
    UNIQUE (versao_id, ordem)
);

CREATE INDEX idx_trechos_versao ON trechos(versao_id);
CREATE INDEX idx_trechos_tsv ON trechos USING GIN(tsv);
CREATE INDEX idx_trechos_embedding ON trechos USING hnsw(embedding vector_cosine_ops);
CREATE INDEX idx_trechos_conteudo ON trechos(conteudo_md5);
CREATE INDEX idx_trechos_sem_embedding ON trechos(conteudo_md5) WHERE embedding IS NULL;

-- Relatório de cada varredura (Q10)
CREATE TABLE varreduras (
    id SERIAL PRIMARY KEY,
    iniciada_em TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    finalizada_em TIMESTAMPTZ,
    status VARCHAR(20) NOT NULL DEFAULT 'rodando',  -- rodando | concluida | falhou
    novos INTEGER NOT NULL DEFAULT 0,
    alterados INTEGER NOT NULL DEFAULT 0,
    inalterados INTEGER NOT NULL DEFAULT 0,
    retirados INTEGER NOT NULL DEFAULT 0,
    falhas INTEGER NOT NULL DEFAULT 0,
    detalhes JSONB NOT NULL DEFAULT '{}'      -- listas de URLs por categoria e erros
);

-- =====================================================================
-- Camada estruturada: XSDs (docs/arquitetura.md, F3)
-- Derivada dos XSDs capturados pela varredura (ingestao/esquemas.py).
-- =====================================================================

-- Conteúdo bruto de cada XSD distinto, para validar XML sem depender da pasta de originais
CREATE TABLE xsd_arquivos (
    sha256 CHAR(64) PRIMARY KEY,
    conteudo BYTEA NOT NULL
);

-- Pacote de esquemas: uma pasta de XSDs dentro de um ZIP publicado
CREATE TABLE pacotes_xsd (
    id SERIAL PRIMARY KEY,
    fonte_id INTEGER NOT NULL REFERENCES fontes(id) ON DELETE CASCADE,  -- o ZIP
    pasta TEXT NOT NULL DEFAULT '',                  -- pasta dos XSDs dentro do ZIP
    versao_id INTEGER NOT NULL REFERENCES documentos_versao(id) ON DELETE CASCADE,  -- versão do ZIP processada
    versao_leiaute TEXT NOT NULL,                    -- S-1.3, 2.5
    producao_em DATE,                                -- entrada em produção (título do link ou nome do arquivo)
    nt_ano INTEGER,                                  -- nota técnica mais recente incorporada
    nt_numero INTEGER,
    UNIQUE (fonte_id, pasta)
);

CREATE TABLE pacote_arquivos (
    pacote_id INTEGER NOT NULL REFERENCES pacotes_xsd(id) ON DELETE CASCADE,
    nome TEXT NOT NULL,                              -- evtRemun.xsd
    sha256 CHAR(64) NOT NULL REFERENCES xsd_arquivos(sha256),
    PRIMARY KEY (pacote_id, nome)
);

-- Árvore de campos resolvida de um evento. Pacotes com a mesma árvore compartilham a estrutura.
CREATE TABLE estruturas (
    id SERIAL PRIMARY KEY,
    md5 TEXT NOT NULL UNIQUE,                        -- identidade do conteúdo da árvore
    evento TEXT NOT NULL,                            -- S-1200
    descricao TEXT NOT NULL,
    namespace TEXT NOT NULL,
    versao_leiaute TEXT NOT NULL
);

CREATE TABLE pacote_eventos (
    pacote_id INTEGER NOT NULL REFERENCES pacotes_xsd(id) ON DELETE CASCADE,
    evento TEXT NOT NULL,
    arquivo TEXT NOT NULL,                           -- evtRemun.xsd
    estrutura_id INTEGER NOT NULL REFERENCES estruturas(id),
    PRIMARY KEY (pacote_id, evento)
);
CREATE INDEX idx_pacote_eventos_evento ON pacote_eventos(evento);

CREATE TABLE campos (
    estrutura_id INTEGER NOT NULL REFERENCES estruturas(id) ON DELETE CASCADE,
    ordem INTEGER NOT NULL,
    caminho TEXT NOT NULL,                           -- evtRemun/ideEvento/indRetif
    nome TEXT NOT NULL,
    nivel INTEGER NOT NULL,
    natureza TEXT NOT NULL CHECK (natureza IN ('grupo', 'campo', 'atributo')),
    min_ocorr INTEGER NOT NULL,
    max_ocorr TEXT NOT NULL,                         -- "1", "99" ou "N"
    descricao TEXT NOT NULL DEFAULT '',
    validacao TEXT NOT NULL DEFAULT '',
    condicao TEXT NOT NULL DEFAULT '',               -- CONDICAO_GRUPO
    chave TEXT NOT NULL DEFAULT '',                  -- CHAVE_GRUPO
    regras TEXT[] NOT NULL DEFAULT '{}',             -- REGRA:<nome>
    tipo_xsd TEXT,
    base TEXT,
    restricoes JSONB NOT NULL DEFAULT '{}',          -- tamanho, padrao, decimais...
    valores JSONB NOT NULL DEFAULT '[]',             -- enumeração: [[valor, descrição], ...]
    escolha BOOLEAN NOT NULL DEFAULT FALSE,          -- dentro de xs:choice
    PRIMARY KEY (estrutura_id, ordem)
);
CREATE INDEX idx_campos_nome ON campos(lower(nome));

-- Tipos simples nomeados de cada tipos.xsd distinto (TS_indRetif...)
CREATE TABLE tipos_simples (
    tipos_sha CHAR(64) NOT NULL REFERENCES xsd_arquivos(sha256),
    nome TEXT NOT NULL,
    descricao TEXT NOT NULL DEFAULT '',
    validacao TEXT NOT NULL DEFAULT '',
    base TEXT,
    restricoes JSONB NOT NULL DEFAULT '{}',
    valores JSONB NOT NULL DEFAULT '[]',
    PRIMARY KEY (tipos_sha, nome)
);
CREATE INDEX idx_tipos_simples_nome ON tipos_simples(lower(nome));

-- =====================================================================
-- Camada estruturada: anexos do leiaute (docs/arquitetura.md, F4)
-- Derivada dos anexos "Regras" e "Tabelas" (HTML e PDF) capturados pela varredura
-- (ingestao/leiautes.py). Relações entre eventos e tabelas usadas por campo são
-- derivadas dos campos dos XSDs na leitura.
-- =====================================================================

-- Um anexo do leiaute (versão vigente de uma fonte) já estruturado
CREATE TABLE leiaute_docs (
    id SERIAL PRIMARY KEY,
    fonte_id INTEGER NOT NULL UNIQUE REFERENCES fontes(id) ON DELETE CASCADE,
    versao_id INTEGER NOT NULL REFERENCES documentos_versao(id) ON DELETE CASCADE,
    tipo VARCHAR(10) NOT NULL CHECK (tipo IN ('regras', 'tabelas')),
    formato VARCHAR(4) NOT NULL CHECK (formato IN ('html', 'pdf')),
    versao_leiaute VARCHAR(20),          -- NULL: versão não identificada (não é usado)
    nt_ano INTEGER,
    nt_numero INTEGER,
    rev SMALLINT NOT NULL DEFAULT 0,
    rev_data DATE,
    beta BOOLEAN NOT NULL DEFAULT FALSE,
    erro TEXT                            -- extração falhou nesta versão: não tenta de novo até mudar
);
CREATE INDEX idx_leiaute_docs_versao ON leiaute_docs(tipo, versao_leiaute);

CREATE TABLE regras (
    leiaute_id INTEGER NOT NULL REFERENCES leiaute_docs(id) ON DELETE CASCADE,
    nome VARCHAR(150) NOT NULL,
    descricao TEXT NOT NULL,
    eventos TEXT[] NOT NULL DEFAULT '{}', -- só o HTML lista; na leitura soma-se o que os XSDs indicam
    PRIMARY KEY (leiaute_id, nome)
);
CREATE INDEX idx_regras_nome ON regras(nome);

CREATE TABLE tabelas (
    leiaute_id INTEGER NOT NULL REFERENCES leiaute_docs(id) ON DELETE CASCADE,
    numero CHAR(2) NOT NULL,
    nome TEXT NOT NULL,
    colunas TEXT[] NOT NULL DEFAULT '{}',
    linhas JSONB NOT NULL,               -- HTML: células por coluna; PDF: [código, texto]
    texto TEXT NOT NULL DEFAULT '',      -- PDF: texto integral da tabela
    PRIMARY KEY (leiaute_id, numero)
);
