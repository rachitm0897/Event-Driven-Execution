import asyncpg


PHASE_TWO_SCHEMA = """
CREATE TABLE IF NOT EXISTS strategies (
    id BIGSERIAL PRIMARY KEY,
    key TEXT NOT NULL UNIQUE,
    name TEXT NOT NULL,
    description TEXT NOT NULL,
    default_parameters JSONB NOT NULL,
    active BOOLEAN NOT NULL DEFAULT TRUE,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS strategy_instances (
    id BIGSERIAL PRIMARY KEY,
    user_id BIGINT NOT NULL REFERENCES users(id),
    strategy_id BIGINT NOT NULL REFERENCES strategies(id),
    symbol_id BIGINT NOT NULL REFERENCES symbols(id),
    timeframe TEXT NOT NULL,
    quantity INTEGER NOT NULL CHECK (quantity > 0),
    parameters JSONB NOT NULL,
    status TEXT NOT NULL CHECK (status IN ('RUNNING', 'STOPPED')),
    started_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    stopped_at TIMESTAMPTZ,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS strategy_instances_status_idx
    ON strategy_instances (status, symbol_id, timeframe);

CREATE TABLE IF NOT EXISTS signals (
    id BIGSERIAL PRIMARY KEY,
    user_id BIGINT NOT NULL REFERENCES users(id),
    strategy_instance_id BIGINT NOT NULL REFERENCES strategy_instances(id),
    symbol_id BIGINT NOT NULL REFERENCES symbols(id),
    strategy_name TEXT NOT NULL,
    side TEXT NOT NULL CHECK (side IN ('BUY', 'SELL')),
    reason TEXT NOT NULL,
    indicator_snapshot JSONB NOT NULL,
    candle_time TIMESTAMPTZ NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    UNIQUE (strategy_instance_id, candle_time, side)
);

INSERT INTO strategies (key, name, description, default_parameters) VALUES
    (
        'rsi_reversal',
        'RSI Reversal',
        'Signals when RSI crosses back through oversold or overbought thresholds.',
        '{"rsi_period": 14, "buy_threshold": 30, "sell_threshold": 70, "cooldown_seconds": 60}'
    ),
    (
        'ema_crossover',
        'EMA Crossover',
        'Signals when the fast EMA crosses the slow EMA.',
        '{"fast_period": 9, "slow_period": 21, "cooldown_seconds": 60}'
    )
ON CONFLICT (key) DO UPDATE SET
    name = EXCLUDED.name,
    description = EXCLUDED.description,
    default_parameters = EXCLUDED.default_parameters,
    active = TRUE;
"""


async def ensure_phase_two_schema(pool: asyncpg.Pool) -> None:
    async with pool.acquire() as connection:
        async with connection.transaction():
            await connection.execute("SELECT pg_advisory_xact_lock(20260608)")
            await connection.execute(PHASE_TWO_SCHEMA)
