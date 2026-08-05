#!/usr/bin/env python3
"""Setup database e role para esocial_knowledge."""

import asyncio
import asyncpg
from pathlib import Path

# Porta do PostgreSQL 16
PG_PORT = 5434


async def main():
    # Conectar como postgres (trust no pg_hba)
    conn = await asyncpg.connect(f"postgresql://postgres@localhost:{PG_PORT}/postgres")
    
    # Criar role se não existir
    exists = await conn.fetchval(
        "SELECT 1 FROM pg_roles WHERE rolname = 'esocial'"
    )
    if not exists:
        await conn.execute("CREATE ROLE esocial LOGIN PASSWORD 'esocial'")
        print("✓ Role 'esocial' criado")
    else:
        print("✓ Role 'esocial' já existe")
    
    # Criar database se não existir
    db_exists = await conn.fetchval(
        "SELECT 1 FROM pg_database WHERE datname = 'esocial_knowledge'"
    )
    if not db_exists:
        await conn.execute("CREATE DATABASE esocial_knowledge OWNER esocial")
        print("✓ Database 'esocial_knowledge' criado")
    else:
        print("✓ Database 'esocial_knowledge' já existe")
    
    await conn.close()
    
    # Conectar no database e rodar schema
    conn2 = await asyncpg.connect(f"postgresql://postgres@localhost:{PG_PORT}/esocial_knowledge")
    
    # Dropar tabelas existentes para recriar com novo schema
    await conn2.execute("""
        DROP VIEW IF EXISTS v_busca_unificada CASCADE;
        DROP TABLE IF EXISTS metadata CASCADE;
        DROP TABLE IF EXISTS versoes CASCADE;
        DROP TABLE IF EXISTS relacoes_eventos CASCADE;
        DROP TABLE IF EXISTS nts CASCADE;
        DROP TABLE IF EXISTS mos_secoes CASCADE;
        DROP TABLE IF EXISTS tipos CASCADE;
        DROP TABLE IF EXISTS enums CASCADE;
        DROP TABLE IF EXISTS tabelas_dominio CASCADE;
        DROP TABLE IF EXISTS regras CASCADE;
        DROP TABLE IF EXISTS campos_xsd CASCADE;
        DROP TABLE IF EXISTS eventos CASCADE;
    """)
    print("✓ Tabelas antigas removidas")
    
    # Criar extensões
    await conn2.execute("CREATE EXTENSION IF NOT EXISTS pg_trgm")
    print("✓ Extensão pg_trgm criada")
    
    await conn2.execute("CREATE EXTENSION IF NOT EXISTS vector")
    print("✓ Extensão vector criada")
    
    # Executar schema.sql (com pgvector)
    schema_path = Path(__file__).parent.parent / "schema.sql"
    schema_sql = schema_path.read_text(encoding="utf-8")
    
    # Remover linhas de CREATE EXTENSION (já executados acima)
    lines = [line for line in schema_sql.split("\n") if "CREATE EXTENSION" not in line]
    schema_sql = "\n".join(lines)
    
    await conn2.execute(schema_sql)
    print("✓ Schema aplicado")
    
    # Grant all ao esocial
    await conn2.execute("GRANT ALL ON ALL TABLES IN SCHEMA public TO esocial")
    await conn2.execute("GRANT ALL ON ALL SEQUENCES IN SCHEMA public TO esocial")
    print("✓ Permissões concedidas")
    
    await conn2.close()
    print("\n✅ Setup concluído!")


if __name__ == "__main__":
    asyncio.run(main())
