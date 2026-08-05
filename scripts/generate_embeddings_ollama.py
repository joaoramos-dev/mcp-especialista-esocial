#!/usr/bin/env python3
"""Gera embeddings usando Ollama (local ou remoto).

Usa modelo nomic-embed-text (768 dims) via HTTP API.
Funciona igual local e em produção (cluster/servidor).

Requisitos:
- Ollama rodando: ollama serve
- Modelo instalado: ollama pull nomic-embed-text

Uso:
    uv run python scripts/generate_embeddings_ollama.py
    
Env vars:
    OLLAMA_HOST: URL do Ollama (default: http://localhost:11434)
    DATABASE_URL: conexão PostgreSQL
"""

from __future__ import annotations

import asyncio
import os
from pathlib import Path

import asyncpg
import httpx
from dotenv import load_dotenv

# Config
OLLAMA_HOST = os.environ.get("OLLAMA_HOST", "http://localhost:11434")
EMBEDDING_MODEL = "nomic-embed-text"  # 768 dims, bom para português
EMBEDDING_DIM = 768
BATCH_SIZE = 50

# Carrega .env
env_path = Path(__file__).parent.parent / ".env"
load_dotenv(env_path)


async def get_embedding(client: httpx.AsyncClient, text: str) -> list[float] | None:
    """Gera embedding via Ollama API."""
    try:
        resp = await client.post(
            f"{OLLAMA_HOST}/api/embed",
            json={"model": EMBEDDING_MODEL, "input": text[:2000]},  # Limita texto
            timeout=30.0,
        )
        resp.raise_for_status()
        data = resp.json()
        # Ollama retorna {"embeddings": [[...], ...]} para múltiplos inputs
        embeddings = data.get("embeddings", [])
        return embeddings[0] if embeddings else None
    except Exception as e:
        print(f"    ⚠ Erro embedding: {e}")
        return None


async def check_ollama(client: httpx.AsyncClient) -> bool:
    """Verifica se Ollama está rodando e modelo disponível."""
    try:
        # Verifica se Ollama está rodando
        resp = await client.get(f"{OLLAMA_HOST}/api/tags", timeout=5.0)
        resp.raise_for_status()
        
        # Verifica se modelo está instalado
        models = resp.json().get("models", [])
        model_names = [m.get("name", "").split(":")[0] for m in models]
        
        if EMBEDDING_MODEL not in model_names:
            print(f"❌ Modelo '{EMBEDDING_MODEL}' não encontrado.")
            print(f"   Instale com: ollama pull {EMBEDDING_MODEL}")
            return False
        
        return True
    except httpx.ConnectError:
        print(f"❌ Ollama não está rodando em {OLLAMA_HOST}")
        print("   Inicie com: ollama serve")
        return False
    except Exception as e:
        print(f"❌ Erro ao verificar Ollama: {e}")
        return False


async def update_table_embeddings(
    conn: asyncpg.Connection,
    client: httpx.AsyncClient,
    table: str,
    id_col: str,
    text_col: str,
) -> int:
    """Atualiza embeddings de uma tabela."""
    # Busca registros sem embedding
    rows = await conn.fetch(f"""
        SELECT {id_col}, {text_col}
        FROM {table}
        WHERE embedding IS NULL AND {text_col} IS NOT NULL AND {text_col} != ''
        LIMIT 1000
    """)
    
    if not rows:
        return 0
    
    updated = 0
    
    for row in rows:
        text = row[text_col] or ""
        if not text.strip():
            continue
        
        embedding = await get_embedding(client, text)
        if embedding is None:
            continue
        
        # Atualiza no banco - converte lista para string de array PG
        embedding_str = "[" + ",".join(str(x) for x in embedding) + "]"
        await conn.execute(f"""
            UPDATE {table}
            SET embedding = $2::vector
            WHERE {id_col} = $1
        """, row[id_col], embedding_str)
        
        updated += 1
        
        if updated % BATCH_SIZE == 0:
            print(f"    → {updated} processados...")
    
    return updated


async def ensure_embedding_columns(conn: asyncpg.Connection) -> None:
    """Garante que colunas embedding existem nas tabelas."""
    tables = ["eventos", "campos_xsd", "regras", "tabelas_dominio", "enums", "mos_secoes", "tipos"]
    
    for table in tables:
        # Verifica se coluna existe
        exists = await conn.fetchval(f"""
            SELECT EXISTS (
                SELECT 1 FROM information_schema.columns 
                WHERE table_name = '{table}' AND column_name = 'embedding'
            )
        """)
        
        if not exists:
            print(f"   Adicionando coluna embedding em {table}...")
            await conn.execute(f"""
                ALTER TABLE {table} 
                ADD COLUMN IF NOT EXISTS embedding vector({EMBEDDING_DIM})
            """)


async def main():
    dsn = os.environ.get("DATABASE_URL")
    if not dsn:
        print("❌ DATABASE_URL não configurada")
        return
    
    print("=" * 60)
    print("🚀 GERAÇÃO DE EMBEDDINGS VIA OLLAMA")
    print("=" * 60)
    print(f"\n📡 Ollama: {OLLAMA_HOST}")
    print(f"📦 Modelo: {EMBEDDING_MODEL} ({EMBEDDING_DIM} dims)")
    
    async with httpx.AsyncClient() as client:
        # Verifica Ollama
        print("\n🔍 Verificando Ollama...")
        if not await check_ollama(client):
            return
        print("   ✓ Ollama OK")
        
        # Conecta ao banco
        print(f"\n🔌 Conectando ao PostgreSQL...")
        conn = await asyncpg.connect(dsn)
        print("   ✓ Conectado")
        
        # Garante colunas embedding
        print("\n📋 Verificando schema...")
        await ensure_embedding_columns(conn)
        print("   ✓ Schema OK")
        
        # Tabelas para processar
        tables = [
            ("eventos", "id", "descricao"),
            ("campos_xsd", "id", "descricao"),
            ("regras", "id", "descricao"),
            ("tabelas_dominio", "id", "descricao"),
            ("enums", "id", "descricao"),
            ("tipos", "id", "doc"),
            ("mos_secoes", "id", "conteudo"),
        ]
        
        print("\n📥 Gerando embeddings...\n")
        
        total = 0
        for table, id_col, text_col in tables:
            print(f"📄 {table}...")
            count = await update_table_embeddings(conn, client, table, id_col, text_col)
            if count:
                print(f"   ✓ {count} embeddings gerados")
            else:
                print(f"   ✓ Já atualizado ou sem dados")
            total += count
        
        await conn.close()
    
    print("\n" + "=" * 60)
    print(f"✅ CONCLUÍDO! {total} embeddings gerados.")
    print("=" * 60)


if __name__ == "__main__":
    asyncio.run(main())
