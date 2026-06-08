import asyncio
import json
import logging

import asyncpg
import redis.asyncio as redis

from app.common.database import create_pool
from app.common.indicators import crossing_signal, indicator_snapshot
from app.common.kafka import consume_topic, create_producer
from app.common.models import CandleEvent, SignalEvent
from app.common.schema import ensure_phase_two_schema
from app.common.settings import settings

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(name)s: %(message)s",
)
logger = logging.getLogger(__name__)

HISTORY_LIMIT = 250


class RollingHistory:
    def __init__(self, redis_client: redis.Redis, pool: asyncpg.Pool) -> None:
        self.redis = redis_client
        self.pool = pool
        self._candles: dict[str, list[dict]] = {}

    async def load_database_history(
        self,
        symbol: str,
        timeframe: str,
    ) -> list[dict]:
        rows = await self.pool.fetch(
            """
            SELECT
                symbol.symbol, candle.timeframe, candle.open, candle.high,
                candle.low, candle.close, candle.volume, candle.bid,
                candle.ask, candle.last_price, candle.candle_start_time,
                candle.event_time, candle.is_final
            FROM candles candle
            JOIN symbols symbol ON symbol.id = candle.symbol_id
            WHERE symbol.symbol = $1 AND candle.timeframe = $2
            ORDER BY candle.candle_start_time DESC
            LIMIT $3
            """,
            symbol,
            timeframe,
            HISTORY_LIMIT,
        )
        history = []
        for row in reversed(rows):
            item = dict(row)
            item["candle_start_time"] = item["candle_start_time"].isoformat()
            item["event_time"] = item["event_time"].isoformat()
            history.append(item)
        return history

    async def add(self, candle: CandleEvent) -> list[dict]:
        key = f"{candle.symbol}:{candle.timeframe}"
        history = self._candles.get(key)
        if history is None:
            raw = await self.redis.get(f"strategy:history:{key}")
            history = (
                json.loads(raw)
                if raw
                else await self.load_database_history(
                    candle.symbol,
                    candle.timeframe,
                )
            )

        payload = candle.model_dump(mode="json")
        start = payload["candle_start_time"]
        matching_index = next(
            (
                index
                for index, item in enumerate(history)
                if item["candle_start_time"] == start
            ),
            None,
        )
        if matching_index is None:
            history.append(payload)
        else:
            history[matching_index] = payload

        history = sorted(
            history,
            key=lambda item: item["candle_start_time"],
        )[-HISTORY_LIMIT:]
        self._candles[key] = history
        await self.redis.set(
            f"strategy:history:{key}",
            json.dumps(history),
            ex=86400,
        )
        return history


async def running_instances(
    pool: asyncpg.Pool,
    symbol: str,
    timeframe: str,
) -> list[dict]:
    rows = await pool.fetch(
        """
        SELECT
            instance.id,
            instance.user_id,
            instance.symbol_id,
            instance.parameters,
            strategy.key AS strategy_key,
            strategy.name AS strategy_name
        FROM strategy_instances instance
        JOIN strategies strategy ON strategy.id = instance.strategy_id
        JOIN symbols symbol ON symbol.id = instance.symbol_id
        WHERE instance.status = 'RUNNING'
          AND symbol.symbol = $1
          AND instance.timeframe = $2
        ORDER BY instance.id
        """,
        symbol,
        timeframe,
    )
    return [dict(row) for row in rows]


async def save_signal(
    pool: asyncpg.Pool,
    instance: dict,
    candle: CandleEvent,
    side: str,
    reason: str,
    snapshot: dict[str, float],
) -> SignalEvent | None:
    async with pool.acquire() as connection:
        async with connection.transaction():
            row = await connection.fetchrow(
                """
                INSERT INTO signals (
                    user_id, strategy_instance_id, symbol_id, strategy_name,
                    side, reason, indicator_snapshot, candle_time
                )
                VALUES ($1, $2, $3, $4, $5, $6, $7::jsonb, $8)
                ON CONFLICT (strategy_instance_id, candle_time, side) DO NOTHING
                RETURNING id, created_at
                """,
                instance["user_id"],
                instance["id"],
                instance["symbol_id"],
                instance["strategy_name"],
                side,
                reason,
                snapshot,
                candle.candle_start_time,
            )
            if row is None:
                return None

            signal = SignalEvent(
                signal_id=row["id"],
                user_id=instance["user_id"],
                strategy_instance_id=instance["id"],
                symbol=candle.symbol,
                strategy_name=instance["strategy_name"],
                side=side,
                reason=reason,
                indicator_snapshot=snapshot,
                candle_time=candle.candle_start_time,
                created_at=row["created_at"],
            )
            await connection.execute(
                """
                INSERT INTO event_logs (
                    topic, event_type, symbol, payload, event_time
                )
                VALUES (
                    'strategy.signals', 'strategy.signal', $1, $2::jsonb, $3
                )
                """,
                candle.symbol,
                signal.model_dump(mode="json"),
                row["created_at"],
            )
            return signal


async def evaluate_instance(
    pool: asyncpg.Pool,
    redis_client: redis.Redis,
    producer,
    instance: dict,
    candle: CandleEvent,
    closes: list[float],
) -> None:
    instance_id = instance["id"]
    parameters = dict(instance["parameters"])
    snapshot = indicator_snapshot(instance["strategy_key"], closes, parameters)
    indicator_key = f"strategy:indicator:{instance_id}"
    state_key = f"strategy:state:{instance_id}"

    indicator_payload = {
        "strategy_instance_id": instance_id,
        "symbol": candle.symbol,
        "strategy_name": instance["strategy_name"],
        "candle_time": candle.candle_start_time.isoformat(),
        "event_time": candle.event_time.isoformat(),
        "ready": snapshot is not None,
        "values": snapshot or {},
    }
    await redis_client.set(indicator_key, json.dumps(indicator_payload), ex=3600)
    if snapshot is None:
        return

    previous_raw = await redis_client.get(state_key)
    previous = json.loads(previous_raw) if previous_raw else None
    detected = crossing_signal(
        instance["strategy_key"],
        previous,
        snapshot,
        parameters,
    )
    await redis_client.set(state_key, json.dumps(snapshot), ex=86400)
    if detected is None:
        return

    cooldown_key = f"strategy:cooldown:{instance_id}"
    if await redis_client.exists(cooldown_key):
        return

    side, reason = detected
    signal = await save_signal(
        pool,
        instance,
        candle,
        side,
        reason,
        snapshot,
    )
    if signal is None:
        return

    cooldown_seconds = int(parameters["cooldown_seconds"])
    if cooldown_seconds > 0:
        await redis_client.set(cooldown_key, side, ex=cooldown_seconds)

    payload = signal.model_dump(mode="json")
    await producer.send_and_wait(
        "strategy.signals",
        payload,
        key=str(instance_id).encode("utf-8"),
    )
    logger.info(
        "Published %s signal for %s instance=%s",
        side,
        candle.symbol,
        instance_id,
    )


async def run() -> None:
    pool = await create_pool()
    await ensure_phase_two_schema(pool)
    redis_client = redis.from_url(settings.redis_url, decode_responses=True)
    producer = await create_producer()
    history_store = RollingHistory(redis_client, pool)
    stop_event = asyncio.Event()

    async def handle_candle(payload: dict) -> None:
        candle = CandleEvent.model_validate(payload)
        history = await history_store.add(candle)
        instances = await running_instances(
            pool,
            candle.symbol,
            candle.timeframe,
        )
        closes = [float(item["close"]) for item in history]
        for instance in instances:
            try:
                await evaluate_instance(
                    pool,
                    redis_client,
                    producer,
                    instance,
                    candle,
                    closes,
                )
            except Exception:
                logger.exception(
                    "Strategy evaluation failed for instance=%s",
                    instance["id"],
                )

    logger.info("Strategy executor started")
    try:
        await consume_topic(
            "market.candles",
            "strategy-executor-candles",
            handle_candle,
            stop_event,
        )
    finally:
        stop_event.set()
        await producer.stop()
        await redis_client.aclose()
        await pool.close()


if __name__ == "__main__":
    asyncio.run(run())
