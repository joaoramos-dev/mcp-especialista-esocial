#!/usr/bin/env python3
"""Sincroniza banco local com PostgreSQL do Fly.io.

Faz dump do banco local e restore no Fly.io.
Requer: flyctl instalado e autenticado.

Uso:
    uv run python scripts/sync_to_fly.py
"""

import os
import subprocess
import sys
import tempfile
from datetime import datetime
from pathlib import Path

from dotenv import load_dotenv

# Config
FLY_APP = "mcp-especialista-esocial"
TABLES_TO_SYNC = [
    "eventos",
    "campos_xsd",
    "regras",
    "tabelas_dominio",
    "enums",
    "tipos",
    "mos_secoes",
    "nts",
    "embedding_cache",
]


def run(cmd: list[str], capture: bool = False) -> subprocess.CompletedProcess:
    """Executa comando e mostra output."""
    print(f"  → {' '.join(cmd[:4])}...")
    result = subprocess.run(
        cmd,
        capture_output=capture,
        text=True,
        check=False,
    )
    if result.returncode != 0 and not capture:
        print(f"  ✗ Erro: {result.stderr or result.stdout}")
    return result


def get_fly_db_url() -> str | None:
    """Obtém connection string do banco no Fly."""
    result = run(
        ["flyctl", "postgres", "config", "show", "-a", f"{FLY_APP}-db"],
        capture=True,
    )
    if result.returncode != 0:
        # Tenta obter via secrets
        result = run(
            ["flyctl", "secrets", "list", "-a", FLY_APP],
            capture=True,
        )
        print("  ⚠ Não foi possível obter URL automaticamente.")
        print("  Use: flyctl proxy 15432:5432 -a esocial-knowledge-mcp-db")
        return None
    
    for line in result.stdout.splitlines():
        if "postgres://" in line:
            return line.strip()
    return None


def dump_local(output_path: Path) -> bool:
    """Faz dump do banco local."""
    load_dotenv()
    local_url = os.getenv("DATABASE_URL")
    if not local_url:
        print("  ✗ DATABASE_URL não definida no .env")
        return False

    # Extrair host/port/db da URL
    # postgresql://user:pass@host:port/db
    tables_args = []
    for table in TABLES_TO_SYNC:
        tables_args.extend(["-t", table])

    cmd = [
        "pg_dump",
        local_url,
        "--data-only",
        "--no-owner",
        "--no-privileges",
        "-f", str(output_path),
    ] + tables_args

    result = run(cmd)
    return result.returncode == 0


def restore_fly(dump_path: Path) -> bool:
    """Restore no banco do Fly via proxy."""
    print("\n⚠ Para restaurar no Fly, abra outro terminal e execute:")
    print(f"  flyctl proxy 15432:5432 -a {FLY_APP}-db")
    print("\nEntão execute:")
    print(f"  psql postgres://postgres@localhost:15432/esocial_knowledge < {dump_path}")
    
    input("\nPressione Enter quando o proxy estiver rodando...")
    
    cmd = [
        "psql",
        "postgres://postgres@localhost:15432/esocial_knowledge",
        "-f", str(dump_path),
    ]
    result = run(cmd)
    return result.returncode == 0


def main() -> int:
    print("=" * 55)
    print("Sync Banco Local → Fly.io")
    print("=" * 55)
    print(f"\nApp: {FLY_APP}")
    print(f"Tabelas: {len(TABLES_TO_SYNC)}")
    print(f"Data: {datetime.now().strftime('%Y-%m-%d %H:%M')}\n")

    # 1. Verificar flyctl
    result = run(["flyctl", "version"], capture=True)
    if result.returncode != 0:
        print("✗ flyctl não encontrado. Instale: https://fly.io/docs/hands-on/install-flyctl/")
        return 1
    print(f"✓ flyctl {result.stdout.strip()}")

    # 2. Verificar pg_dump
    result = run(["pg_dump", "--version"], capture=True)
    if result.returncode != 0:
        print("✗ pg_dump não encontrado. Instale PostgreSQL client.")
        return 1
    print(f"✓ {result.stdout.strip()}")

    # 3. Dump local
    print("\n📤 Dump do banco local...")
    with tempfile.NamedTemporaryFile(mode="w", suffix=".sql", delete=False) as f:
        dump_path = Path(f.name)
    
    if not dump_local(dump_path):
        return 1
    
    size_mb = dump_path.stat().st_size / 1024 / 1024
    print(f"✓ Dump criado: {dump_path} ({size_mb:.1f} MB)")

    # 4. Restore no Fly
    print("\n📥 Restore no Fly.io...")
    if not restore_fly(dump_path):
        print(f"\n⚠ Dump salvo em: {dump_path}")
        print("  Você pode restaurar manualmente depois.")
        return 1

    # 5. Cleanup
    dump_path.unlink()
    
    print("\n" + "=" * 55)
    print("✅ Sync completo!")
    print("=" * 55)
    return 0


if __name__ == "__main__":
    sys.exit(main())
