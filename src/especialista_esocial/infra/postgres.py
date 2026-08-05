"""PostgreSQL adapter using asyncpg with connection pooling."""

from __future__ import annotations

import json

import asyncpg


async def _init_connection(conn: asyncpg.Connection) -> None:
    """Initialize connection with JSON codec for JSONB columns."""
    await conn.set_type_codec(
        "jsonb",
        encoder=json.dumps,
        decoder=json.loads,
        schema="pg_catalog",
    )
    await conn.set_type_codec(
        "json",
        encoder=json.dumps,
        decoder=json.loads,
        schema="pg_catalog",
    )


class PostgresAdapter:
    """Async PostgreSQL adapter with connection pool.

    Uses parameterized queries exclusively (Req 19.1).
    Pool: min_size=1, max_size=5 (Req 18.1).
    JSONB columns are automatically parsed to Python dicts/lists.
    """

    def __init__(self, pool: asyncpg.Pool) -> None:
        self.pool = pool

    @classmethod
    async def create(cls, dsn: str) -> PostgresAdapter:
        """Create adapter with connection pool."""
        pool = await asyncpg.create_pool(
            dsn,
            min_size=1,
            max_size=5,
            init=_init_connection,
        )
        return cls(pool)

    async def query_one(self, sql: str, params: tuple = ()) -> dict | None:
        """Execute query returning single row or None."""
        async with self.pool.acquire() as conn:
            row = await conn.fetchrow(sql, *params)
            return dict(row) if row else None

    async def query_all(self, sql: str, params: tuple = ()) -> list[dict]:
        """Execute query returning all rows."""
        async with self.pool.acquire() as conn:
            rows = await conn.fetch(sql, *params)
            return [dict(r) for r in rows]

    async def execute(self, sql: str, params: tuple = ()) -> str:
        """Execute statement (INSERT/UPDATE/DELETE), return status."""
        async with self.pool.acquire() as conn:
            return await conn.execute(sql, *params)

    async def close(self) -> None:
        """Close connection pool."""
        await self.pool.close()
