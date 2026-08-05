#!/usr/bin/env python3
"""Cria tabela de cache de embeddings e índices HNSW para performance."""
import asyncio
import os
from dotenv import load_dotenv
load_dotenv()

import asyncpg

async def main():
    dsn = os.environ.get('DATABASE_URL', 'postgresql://postgres:1@localhost:5434/esocial_knowledge')
    conn = await asyncpg.connect(dsn)
    
    print("=" * 60)
    print("SETUP: Cache + Índices HNSW")
    print("=" * 60)
    
    # 1. Tabela de cache de embeddings
    print("\n1. Criando tabela embedding_cache...")
    await conn.execute("""
        CREATE TABLE IF NOT EXISTS embedding_cache (
            query_hash TEXT PRIMARY KEY,
            embedding vector(768),
            created_at TIMESTAMP DEFAULT NOW()
        )
    """)
    print("   ✓ embedding_cache criada")
    
    # 2. Índice HNSW na tabela de cache
    print("\n2. Criando índice HNSW no cache...")
    await conn.execute("""
        CREATE INDEX IF NOT EXISTS idx_embedding_cache_hnsw 
        ON embedding_cache 
        USING hnsw (embedding vector_cosine_ops)
        WITH (m = 16, ef_construction = 64)
    """)
    print("   ✓ idx_embedding_cache_hnsw criado")
    
    # 3. Índices HNSW nas tabelas principais
    tables_with_embedding = [
        ("eventos", "embedding"),
        ("campos_xsd", "embedding"),
        ("regras", "embedding"),
        ("tabelas_dominio", "embedding"),
        ("enums", "embedding"),
        ("tipos", "embedding"),
        ("mos_secoes", "embedding"),
    ]
    
    print("\n3. Criando índices HNSW nas tabelas principais...")
    for table, col in tables_with_embedding:
        idx_name = f"idx_{table}_hnsw"
        try:
            await conn.execute(f"""
                CREATE INDEX IF NOT EXISTS {idx_name}
                ON {table}
                USING hnsw ({col} vector_cosine_ops)
                WITH (m = 16, ef_construction = 64)
            """)
            print(f"   ✓ {idx_name}")
        except Exception as e:
            print(f"   ⚠ {idx_name}: {e}")
    
    # 4. Verificar índices criados
    print("\n4. Verificando índices...")
    rows = await conn.fetch("""
        SELECT indexname, tablename 
        FROM pg_indexes 
        WHERE indexname LIKE '%hnsw%'
        ORDER BY tablename
    """)
    for r in rows:
        print(f"   • {r['tablename']}: {r['indexname']}")
    
    await conn.close()
    
    print("\n" + "=" * 60)
    print("✅ Setup completo!")
    print("=" * 60)

asyncio.run(main())
