-- eSocial Knowledge - PostgreSQL Schema
-- Embeddings: nomic-embed-text via Ollama, 768 dimensões
-- (deve casar com EMBEDDING_DIM em src/especialista_esocial/infra/embeddings.py)
-- Extensions
CREATE EXTENSION IF NOT EXISTS pg_trgm;
CREATE EXTENSION IF NOT EXISTS vector;

-- Tabelas legadas, populadas por scripts/ingest.py; saem na F4 (leiaute)

-- Eventos eSocial
CREATE TABLE eventos (
    id SERIAL PRIMARY KEY,
    codigo VARCHAR(10) NOT NULL UNIQUE,
    descricao TEXT NOT NULL,
    status VARCHAR(50),
    prerequisitos JSONB DEFAULT '[]',
    regras JSONB DEFAULT '[]',
    relacoes JSONB DEFAULT '{}',
    notas JSONB DEFAULT '[]',
    tsv TSVECTOR GENERATED ALWAYS AS (
        setweight(to_tsvector('portuguese', codigo), 'A') ||
        setweight(to_tsvector('portuguese', coalesce(descricao, '')), 'B')
    ) STORED,
    embedding VECTOR(768)
);

CREATE INDEX idx_eventos_tsv ON eventos USING GIN(tsv);
CREATE INDEX idx_eventos_embedding ON eventos USING hnsw(embedding vector_cosine_ops);

-- Regras de validação
CREATE TABLE regras (
    id SERIAL PRIMARY KEY,
    nome VARCHAR(100) NOT NULL UNIQUE,
    descricao TEXT,
    eventos JSONB DEFAULT '[]',
    campos JSONB DEFAULT '[]',
    condicao TEXT,
    tsv TSVECTOR GENERATED ALWAYS AS (
        setweight(to_tsvector('portuguese', nome), 'A') ||
        setweight(to_tsvector('portuguese', coalesce(descricao, '')), 'B')
    ) STORED,
    embedding VECTOR(768)
);

CREATE INDEX idx_regras_tsv ON regras USING GIN(tsv);
CREATE INDEX idx_regras_embedding ON regras USING hnsw(embedding vector_cosine_ops);

-- Tabelas de domínio
CREATE TABLE tabelas_dominio (
    id SERIAL PRIMARY KEY,
    nome VARCHAR(100) NOT NULL UNIQUE,
    descricao TEXT,
    valores JSONB NOT NULL,
    eventos JSONB DEFAULT '[]',
    tsv TSVECTOR GENERATED ALWAYS AS (
        setweight(to_tsvector('portuguese', nome), 'A') ||
        setweight(to_tsvector('portuguese', coalesce(descricao, '')), 'B')
    ) STORED,
    embedding VECTOR(768)
);

CREATE INDEX idx_tabelas_tsv ON tabelas_dominio USING GIN(tsv);
CREATE INDEX idx_tabelas_embedding ON tabelas_dominio USING hnsw(embedding vector_cosine_ops);

-- Relações entre eventos
CREATE TABLE relacoes_eventos (
    id SERIAL PRIMARY KEY,
    evento_origem VARCHAR(10) NOT NULL,
    evento_destino VARCHAR(10) NOT NULL,
    tipo VARCHAR(50),
    UNIQUE(evento_origem, evento_destino, tipo)
);

CREATE INDEX idx_relacoes_origem ON relacoes_eventos(evento_origem);
CREATE INDEX idx_relacoes_destino ON relacoes_eventos(evento_destino);

-- Versões
CREATE TABLE versoes (
    id SERIAL PRIMARY KEY,
    versao VARCHAR(20) NOT NULL UNIQUE,
    data_vigencia DATE,
    changelog JSONB
);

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
