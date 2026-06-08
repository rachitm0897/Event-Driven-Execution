import asyncio
import logging

import asyncpg
import redis.asyncio as redis

from app.brokers.base import BrokerOrderRequest, BrokerProvider, BrokerUpdate
from app.brokers.ibkr import IBKRBrokerProvider
from app.brokers.mock import MockBrokerProvider
from app.common.database import create_pool
from app.common.kafka import consume_topic, create_producer
from app.common.models import OrderEvent, SignalEvent
from app.common.schema import ensure_schema
from app.common.settings import settings

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(name)s: %(message)s",
)
logger = logging.getLogger(__name__)


def create_broker_provider(redis_client: redis.Redis) -> BrokerProvider:
    if settings.broker_provider == "mock":
        return MockBrokerProvider(redis_client)
    if settings.broker_provider == "ibkr":
        return IBKRBrokerProvider()
    raise ValueError(
        "BROKER_PROVIDER must be either 'mock' or 'ibkr', "
        f"not {settings.broker_provider!r}"
    )


async def claim_order(
    pool: asyncpg.Pool,
    signal: SignalEvent,
) -> dict | None:
    row = await pool.fetchrow(
        """
        INSERT INTO orders (
            user_id, strategy_instance_id, signal_id, symbol_id,
            side, quantity, order_type, status, broker_provider, message
        )
        SELECT
            signal.user_id,
            signal.strategy_instance_id,
            signal.id,
            signal.symbol_id,
            signal.side,
            instance.quantity,
            'MARKET',
            'CREATED',
            $2,
            'Order created from strategy signal'
        FROM signals signal
        JOIN strategy_instances instance
          ON instance.id = signal.strategy_instance_id
        WHERE signal.id = $1
          AND signal.user_id = $3
          AND signal.strategy_instance_id = $4
        ON CONFLICT (signal_id) DO NOTHING
        RETURNING *
        """,
        signal.signal_id,
        settings.broker_provider,
        signal.user_id,
        signal.strategy_instance_id,
    )
    if row is None:
        return None
    order = dict(row)
    order["symbol"] = signal.symbol
    return order


def to_order_event(order: dict) -> OrderEvent:
    return OrderEvent(
        order_id=order["id"],
        user_id=order["user_id"],
        strategy_instance_id=order["strategy_instance_id"],
        signal_id=order["signal_id"],
        symbol=order["symbol"],
        side=order["side"],
        quantity=order["quantity"],
        order_type=order["order_type"],
        status=order["status"],
        ibkr_order_id=order["ibkr_order_id"],
        message=order["message"],
        created_at=order["created_at"],
        updated_at=order["updated_at"],
    )


async def publish_order_event(
    pool: asyncpg.Pool,
    producer,
    order: dict,
) -> None:
    event = to_order_event(order)
    payload = event.model_dump(mode="json")
    await pool.execute(
        """
        INSERT INTO event_logs (
            topic, event_type, symbol, payload, event_time
        )
        VALUES ('order.events', 'order.status', $1, $2::jsonb, $3)
        """,
        event.symbol,
        payload,
        event.updated_at,
    )
    await producer.send_and_wait(
        "order.events",
        payload,
        key=str(event.order_id).encode("utf-8"),
    )


async def apply_broker_update(
    pool: asyncpg.Pool,
    order: dict,
    update: BrokerUpdate,
) -> dict:
    async with pool.acquire() as connection:
        async with connection.transaction():
            if (
                update.external_fill_id
                and update.fill_quantity > 0
                and update.fill_price is not None
            ):
                await connection.execute(
                    """
                    INSERT INTO fills (
                        order_id, external_fill_id, quantity, price
                    )
                    VALUES ($1, $2, $3, $4)
                    ON CONFLICT (order_id, external_fill_id) DO NOTHING
                    """,
                    order["id"],
                    update.external_fill_id,
                    update.fill_quantity,
                    update.fill_price,
                )

            row = await connection.fetchrow(
                """
                UPDATE orders
                SET
                    status = $2,
                    ibkr_order_id = COALESCE($3, ibkr_order_id),
                    message = $4,
                    filled_quantity = GREATEST(filled_quantity, $5),
                    average_fill_price = COALESCE($6, average_fill_price),
                    updated_at = NOW()
                WHERE id = $1
                RETURNING *
                """,
                order["id"],
                update.status,
                update.external_order_id,
                update.message,
                update.filled_quantity,
                update.average_fill_price,
            )
    updated_order = dict(row)
    updated_order["symbol"] = order["symbol"]
    return updated_order


async def mark_failed(
    pool: asyncpg.Pool,
    order: dict,
    message: str,
) -> dict:
    row = await pool.fetchrow(
        """
        UPDATE orders
        SET status = 'FAILED', message = $2, updated_at = NOW()
        WHERE id = $1
        RETURNING *
        """,
        order["id"],
        message,
    )
    failed_order = dict(row)
    failed_order["symbol"] = order["symbol"]
    return failed_order


async def execute_signal(
    pool: asyncpg.Pool,
    producer,
    broker: BrokerProvider,
    signal: SignalEvent,
) -> None:
    order = await claim_order(pool, signal)
    if order is None:
        logger.info("Skipping duplicate or missing signal_id=%s", signal.signal_id)
        return

    await publish_order_event(pool, producer, order)
    request = BrokerOrderRequest(
        order_id=order["id"],
        symbol=order["symbol"],
        side=order["side"],
        quantity=order["quantity"],
    )

    try:
        async for update in broker.submit_market_order(request):
            order = await apply_broker_update(pool, order, update)
            await publish_order_event(pool, producer, order)
    except Exception as exc:
        logger.exception("Order execution failed for order_id=%s", order["id"])
        order = await mark_failed(pool, order, str(exc))
        await publish_order_event(pool, producer, order)


async def run() -> None:
    pool = await create_pool()
    await ensure_schema(pool)
    redis_client = redis.from_url(settings.redis_url, decode_responses=True)
    producer = await create_producer()
    broker = create_broker_provider(redis_client)
    stop_event = asyncio.Event()
    await broker.start()
    logger.info("Order executor started with provider=%s", settings.broker_provider)

    async def handle_signal(payload: dict) -> None:
        signal = SignalEvent.model_validate(payload)
        await execute_signal(pool, producer, broker, signal)

    try:
        await consume_topic(
            "strategy.signals",
            "order-executor-signals",
            handle_signal,
            stop_event,
        )
    finally:
        stop_event.set()
        await broker.close()
        await producer.stop()
        await redis_client.aclose()
        await pool.close()


if __name__ == "__main__":
    asyncio.run(run())

