-- eSocial Knowledge - PostgreSQL Schema
-- Embeddings: nomic-embed-text via Ollama, 768 dimensões
-- (deve casar com EMBEDDING_DIM em src/especialista_esocial/infra/embeddings.py)
-- Extensions
CREATE EXTENSION IF NOT EXISTS pg_trgm;
CREATE EXTENSION IF NOT EXISTS vector;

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

-- Campos XSD
CREATE TABLE campos_xsd (
    id SERIAL PRIMARY KEY,
    evento_codigo VARCHAR(10) NOT NULL,
    nome VARCHAR(100) NOT NULL,
    tipo VARCHAR(50),
    ocorrencia VARCHAR(20),
    obrigatorio BOOLEAN,
    parent VARCHAR(100),
    descricao TEXT,
    validacao TEXT,
    valores JSONB DEFAULT '[]',
    tsv TSVECTOR GENERATED ALWAYS AS (
        setweight(to_tsvector('portuguese', nome), 'A') ||
        setweight(to_tsvector('portuguese', coalesce(descricao, '')), 'B')
    ) STORED,
    embedding VECTOR(768),
    UNIQUE(evento_codigo, nome, parent)
);

CREATE INDEX idx_campos_evento ON campos_xsd(evento_codigo);
CREATE INDEX idx_campos_tsv ON campos_xsd USING GIN(tsv);
CREATE INDEX idx_campos_embedding ON campos_xsd USING hnsw(embedding vector_cosine_ops);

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

-- Enumerações XSD
CREATE TABLE enums (
    id SERIAL PRIMARY KEY,
    nome VARCHAR(100) NOT NULL UNIQUE,
    descricao TEXT,
    fonte VARCHAR(100),
    valores JSONB NOT NULL,
    tsv TSVECTOR GENERATED ALWAYS AS (
        setweight(to_tsvector('portuguese', nome), 'A') ||
        setweight(to_tsvector('portuguese', coalesce(descricao, '')), 'B')
    ) STORED,
    embedding VECTOR(768)
);

CREATE INDEX idx_enums_tsv ON enums USING GIN(tsv);
CREATE INDEX idx_enums_embedding ON enums USING hnsw(embedding vector_cosine_ops);

-- Tipos XSD
CREATE TABLE tipos (
    id SERIAL PRIMARY KEY,
    nome VARCHAR(100) NOT NULL UNIQUE,
    doc TEXT,
    base_type VARCHAR(50),
    pattern VARCHAR(255),
    min_length INTEGER,
    max_length INTEGER,
    length INTEGER,
    enumerations JSONB DEFAULT '[]',
    embedding VECTOR(768)
);

CREATE INDEX idx_tipos_embedding ON tipos USING hnsw(embedding vector_cosine_ops);

-- MOS (Manual de Orientação)
CREATE TABLE mos_secoes (
    id SERIAL PRIMARY KEY,
    evento_codigo VARCHAR(10),
    parte VARCHAR(50),
    heading TEXT NOT NULL,
    conteudo TEXT NOT NULL,
    ordem INTEGER,
    tsv TSVECTOR GENERATED ALWAYS AS (
        setweight(to_tsvector('portuguese', heading), 'A') ||
        setweight(to_tsvector('portuguese', conteudo), 'B')
    ) STORED,
    embedding VECTOR(768)
);

CREATE INDEX idx_mos_evento ON mos_secoes(evento_codigo);
CREATE INDEX idx_mos_tsv ON mos_secoes USING GIN(tsv);
CREATE INDEX idx_mos_embedding ON mos_secoes USING hnsw(embedding vector_cosine_ops);

-- Cache persistente de embeddings de queries (infra/embeddings.py)
CREATE TABLE embedding_cache (
    query_hash TEXT PRIMARY KEY,
    embedding VECTOR(768),
    created_at TIMESTAMP DEFAULT NOW()
);

-- Notas Técnicas
CREATE TABLE nts (
    id SERIAL PRIMARY KEY,
    nome VARCHAR(100) NOT NULL UNIQUE,
    titulo TEXT,
    data_publicacao DATE,
    conteudo JSONB,
    tsv TSVECTOR GENERATED ALWAYS AS (
        setweight(to_tsvector('portuguese', nome), 'A') ||
        setweight(to_tsvector('portuguese', coalesce(titulo, '')), 'B')
    ) STORED
);

CREATE INDEX idx_nts_tsv ON nts USING GIN(tsv);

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

-- Metadata
CREATE TABLE metadata (
    chave VARCHAR(50) PRIMARY KEY,
    valor JSONB NOT NULL,
    updated_at TIMESTAMPTZ DEFAULT NOW()
);

-- View unificada para busca híbrida
CREATE VIEW v_busca_unificada AS
SELECT 'eventos' AS modulo, codigo AS ref, descricao AS preview, tsv, embedding
FROM eventos
UNION ALL
SELECT 'xsd', evento_codigo || '.' || nome, descricao, tsv, embedding
FROM campos_xsd
UNION ALL
SELECT 'regras', nome, descricao, tsv, embedding
FROM regras
UNION ALL
SELECT 'tabelas', nome, descricao, tsv, embedding
FROM tabelas_dominio
UNION ALL
SELECT 'enums', nome, descricao, tsv, embedding
FROM enums
UNION ALL
SELECT 'mos', evento_codigo || '.' || heading, left(conteudo, 200), tsv, embedding
FROM mos_secoes;
