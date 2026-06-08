import json

import asyncpg

from app.common.settings import settings


async def initialize_connection(connection: asyncpg.Connection) -> None:
    for type_name in ("json", "jsonb"):
        await connection.set_type_codec(
            type_name,
            schema="pg_catalog",
            encoder=json.dumps,
            decoder=json.loads,
        )


async def create_pool() -> asyncpg.Pool:
    return await asyncpg.create_pool(
        settings.database_url,
        min_size=1,
        max_size=5,
        init=initialize_connection,
    )


async def active_symbols(pool: asyncpg.Pool) -> list[str]:
    rows = await pool.fetch(
        """
        SELECT s.symbol
        FROM subscriptions sub
        JOIN symbols s ON s.id = sub.symbol_id
        WHERE sub.active = TRUE AND s.active = TRUE
        ORDER BY s.symbol
        """
    )
    return [row["symbol"] for row in rows]
