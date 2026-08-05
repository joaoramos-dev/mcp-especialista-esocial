#!/usr/bin/env python3
"""Gera embeddings para busca vetorial usando sentence-transformers.

Task 7.2 - Opcional: Gerar embeddings para busca semântica.
Usa all-MiniLM-L6-v2 (384 dimensões, rápido, português razoável).
"""

import asyncio
import os
from pathlib import Path

import asyncpg
from dotenv import load_dotenv

# Carrega .env
env_path = Path(__file__).parent.parent / ".env"
load_dotenv(env_path)

# Lazy import do modelo (pesado)
_model = None


def get_model():
    """Carrega modelo sob demanda."""
    global _model
    if _model is None:
        from sentence_transformers import SentenceTransformer
        print("📦 Carregando modelo all-MiniLM-L6-v2...")
        _model = SentenceTransformer("all-MiniLM-L6-v2")
        print("✓ Modelo carregado")
    return _model


def generate_embedding(text: str) -> list[float]:
    """Gera embedding para um texto."""
    model = get_model()
    embedding = model.encode(text, convert_to_numpy=True)
    return embedding.tolist()


async def update_embeddings_batch(
    conn: asyncpg.Connection,
    table: str,
    id_col: str,
    text_col: str,
    batch_size: int = 100,
) -> int:
    """Atualiza embeddings de uma tabela em lotes.
    
    Returns: número de registros atualizados
    """
    # Busca registros sem embedding
    rows = await conn.fetch(f"""
        SELECT {id_col}, {text_col}
        FROM {table}
        WHERE embedding IS NULL AND {text_col} IS NOT NULL
        LIMIT 1000
    """)
    
    if not rows:
        return 0
    
    updated = 0
    batch = []
    
    for row in rows:
        text = row[text_col] or ""
        if not text.strip():
            continue
        
        embedding = generate_embedding(text[:512])  # Limita tamanho
        batch.append((row[id_col], embedding))
        
        if len(batch) >= batch_size:
            await _flush_batch(conn, table, id_col, batch)
            updated += len(batch)
            print(f"  → {table}: {updated} atualizados")
            batch = []
    
    if batch:
        await _flush_batch(conn, table, id_col, batch)
        updated += len(batch)
    
    return updated


async def _flush_batch(
    conn: asyncpg.Connection,
    table: str,
    id_col: str,
    batch: list[tuple[int, list[float]]],
) -> None:
    """Persiste batch de embeddings."""
    # pgvector aceita string no formato [0.1, 0.2, ...]
    await conn.executemany(f"""
        UPDATE {table}
        SET embedding = $2::vector
        WHERE {id_col} = $1
    """, batch)


async def main():
    dsn = os.environ.get("DATABASE_URL", "postgresql://esocial:esocial@localhost:5434/esocial_knowledge")
    
    print(f"🔌 Conectando a {dsn.split('@')[1]}...")
    conn = await asyncpg.connect(dsn)
    
    # Tabelas com coluna embedding
    tables = [
        ("eventos", "id", "descricao"),
        ("campos_xsd", "id", "descricao"),
        ("regras", "id", "descricao"),
        ("tabelas_dominio", "id", "descricao"),
        ("enums", "id", "descricao"),
        ("mos_secoes", "id", "conteudo"),
    ]
    
    print("\n🚀 Gerando embeddings...\n")
    
    total = 0
    for table, id_col, text_col in tables:
        print(f"📥 {table}...")
        count = await update_embeddings_batch(conn, table, id_col, text_col)
        if count:
            print(f"  ✓ {count} embeddings gerados")
        else:
            print(f"  ✓ Já atualizado")
        total += count
    
    await conn.close()
    
    print(f"\n✅ Concluído! {total} embeddings gerados.")


if __name__ == "__main__":
    asyncio.run(main())
