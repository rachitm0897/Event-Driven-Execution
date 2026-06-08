import asyncio
import contextlib
import json
import logging
from contextlib import asynccontextmanager
from datetime import datetime

import asyncpg
import redis.asyncio as redis
from fastapi import FastAPI, HTTPException, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware

from app.common.database import create_pool
from app.common.kafka import consume_candles, consume_topic
from app.common.models import (
    CandleEvent,
    OrderEvent,
    SignalEvent,
    StrategyInstanceRequest,
    SubscriptionRequest,
)
from app.common.schema import ensure_phase_two_schema
from app.common.settings import settings
from app.common.strategies import merge_and_validate_parameters

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(name)s: %(message)s",
)
logger = logging.getLogger(__name__)


class WebSocketHub:
    def __init__(self) -> None:
        self._connections: set[WebSocket] = set()

    async def connect(self, websocket: WebSocket) -> None:
        await websocket.accept()
        self._connections.add(websocket)

    def disconnect(self, websocket: WebSocket) -> None:
        self._connections.discard(websocket)

    async def broadcast(self, message: dict) -> None:
        disconnected = []
        for websocket in list(self._connections):
            try:
                await websocket.send_json(message)
            except Exception:
                disconnected.append(websocket)
        for websocket in disconnected:
            self.disconnect(websocket)


hub = WebSocketHub()


async def persist_final_candle(pool: asyncpg.Pool, candle: CandleEvent) -> None:
    payload = candle.model_dump(mode="json")
    async with pool.acquire() as connection:
        async with connection.transaction():
            await connection.execute(
                """
                INSERT INTO candles (
                    symbol_id, timeframe, open, high, low, close, volume,
                    bid, ask, last_price, candle_start_time, event_time, is_final
                )
                SELECT
                    id, $2, $3, $4, $5, $6, $7,
                    $8, $9, $10, $11, $12, TRUE
                FROM symbols
                WHERE symbol = $1
                ON CONFLICT (symbol_id, timeframe, candle_start_time)
                DO UPDATE SET
                    high = EXCLUDED.high,
                    low = EXCLUDED.low,
                    close = EXCLUDED.close,
                    volume = EXCLUDED.volume,
                    bid = EXCLUDED.bid,
                    ask = EXCLUDED.ask,
                    last_price = EXCLUDED.last_price,
                    event_time = EXCLUDED.event_time,
                    is_final = TRUE
                """,
                candle.symbol,
                candle.timeframe,
                candle.open,
                candle.high,
                candle.low,
                candle.close,
                candle.volume,
                candle.bid,
                candle.ask,
                candle.last_price,
                candle.candle_start_time,
                candle.event_time,
            )
            await connection.execute(
                """
                INSERT INTO event_logs (
                    topic, event_type, symbol, payload, event_time
                )
                VALUES ('market.candles', 'candle.finalized', $1, $2::jsonb, $3)
                """,
                candle.symbol,
                payload,
                candle.event_time,
            )


@asynccontextmanager
async def lifespan(app: FastAPI):
    app.state.pool = await create_pool()
    await ensure_phase_two_schema(app.state.pool)
    app.state.redis = redis.from_url(settings.redis_url, decode_responses=True)
    app.state.kafka_stop = asyncio.Event()

    async def handle_candle(payload: dict) -> None:
        candle = CandleEvent.model_validate(payload)
        if candle.is_final:
            await persist_final_candle(app.state.pool, candle)
        await hub.broadcast({"type": "candle", "data": payload})

    async def handle_signal(payload: dict) -> None:
        SignalEvent.model_validate(payload)
        await hub.broadcast({"type": "signal", "data": payload})

    async def handle_order(payload: dict) -> None:
        OrderEvent.model_validate(payload)
        await hub.broadcast({"type": "order", "data": payload})

    app.state.kafka_tasks = [
        asyncio.create_task(consume_candles(handle_candle, app.state.kafka_stop)),
        asyncio.create_task(
            consume_topic(
                "strategy.signals",
                "backend-api-strategy-signals",
                handle_signal,
                app.state.kafka_stop,
            )
        ),
        asyncio.create_task(
            consume_topic(
                "order.events",
                "backend-api-order-events",
                handle_order,
                app.state.kafka_stop,
            )
        ),
    ]
    try:
        yield
    finally:
        app.state.kafka_stop.set()
        for task in app.state.kafka_tasks:
            task.cancel()
        for task in app.state.kafka_tasks:
            with contextlib.suppress(asyncio.CancelledError):
                await task
        await app.state.redis.aclose()
        await app.state.pool.close()


app = FastAPI(title="Paper Trading Signals", lifespan=lifespan)
app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:5173"],
    allow_credentials=False,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.get("/health")
async def health() -> dict:
    return {"status": "ok"}


@app.get("/api/symbols")
async def list_symbols() -> list[dict]:
    rows = await app.state.pool.fetch(
        """
        SELECT symbol, name, exchange, currency
        FROM symbols
        WHERE active = TRUE
        ORDER BY symbol
        """
    )
    return [dict(row) for row in rows]


@app.get("/api/subscriptions")
async def list_subscriptions() -> list[dict]:
    rows = await app.state.pool.fetch(
        """
        SELECT s.symbol, sub.active, sub.updated_at
        FROM subscriptions sub
        JOIN symbols s ON s.id = sub.symbol_id
        WHERE sub.user_id = 1
        ORDER BY sub.updated_at DESC
        """
    )
    return [dict(row) for row in rows]


@app.post("/api/subscriptions")
async def activate_subscription(request: SubscriptionRequest) -> dict:
    symbol = request.symbol.strip().upper()
    async with app.state.pool.acquire() as connection:
        async with connection.transaction():
            symbol_id = await connection.fetchval(
                "SELECT id FROM symbols WHERE symbol = $1 AND active = TRUE",
                symbol,
            )
            if symbol_id is None:
                raise HTTPException(status_code=404, detail="Unsupported symbol")

            await connection.execute(
                "UPDATE subscriptions SET active = FALSE, updated_at = NOW() "
                "WHERE user_id = 1"
            )
            await connection.execute(
                """
                INSERT INTO subscriptions (user_id, symbol_id, active)
                VALUES (1, $1, TRUE)
                ON CONFLICT (user_id, symbol_id)
                DO UPDATE SET active = TRUE, updated_at = NOW()
                """,
                symbol_id,
            )
    return {"symbol": symbol, "active": True}


@app.delete("/api/subscriptions/{symbol}")
async def deactivate_subscription(symbol: str) -> dict:
    result = await app.state.pool.execute(
        """
        UPDATE subscriptions sub
        SET active = FALSE, updated_at = NOW()
        FROM symbols s
        WHERE sub.symbol_id = s.id
          AND sub.user_id = 1
          AND s.symbol = $1
        """,
        symbol.upper(),
    )
    return {"symbol": symbol.upper(), "active": False, "updated": result}


@app.get("/api/strategies")
async def list_strategies() -> list[dict]:
    rows = await app.state.pool.fetch(
        """
        SELECT key, name, description, default_parameters
        FROM strategies
        WHERE active = TRUE
        ORDER BY id
        """
    )
    return [dict(row) for row in rows]


@app.get("/api/strategy-instances")
async def list_strategy_instances() -> list[dict]:
    rows = await app.state.pool.fetch(
        """
        SELECT
            instance.id, instance.user_id, symbol.symbol,
            strategy.key AS strategy_key, strategy.name AS strategy_name,
            instance.timeframe, instance.quantity, instance.parameters,
            instance.status, instance.started_at, instance.stopped_at
        FROM strategy_instances instance
        JOIN strategies strategy ON strategy.id = instance.strategy_id
        JOIN symbols symbol ON symbol.id = instance.symbol_id
        WHERE instance.user_id = 1
        ORDER BY instance.id DESC
        LIMIT 25
        """
    )
    return [dict(row) for row in rows]


@app.post("/api/strategy-instances")
async def start_strategy(request: StrategyInstanceRequest) -> dict:
    symbol = request.symbol.strip().upper()
    if request.timeframe != "1m":
        raise HTTPException(status_code=400, detail="Only the 1m timeframe is supported")

    try:
        parameters = merge_and_validate_parameters(
            request.strategy_key,
            request.parameters,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    async with app.state.pool.acquire() as connection:
        async with connection.transaction():
            symbol_id = await connection.fetchval(
                "SELECT id FROM symbols WHERE symbol = $1 AND active = TRUE",
                symbol,
            )
            if symbol_id is None:
                raise HTTPException(status_code=404, detail="Unsupported symbol")

            strategy = await connection.fetchrow(
                """
                SELECT id, key, name
                FROM strategies
                WHERE key = $1 AND active = TRUE
                """,
                request.strategy_key,
            )
            if strategy is None:
                raise HTTPException(status_code=404, detail="Unsupported strategy")

            await connection.execute(
                """
                UPDATE strategy_instances
                SET status = 'STOPPED', stopped_at = NOW(), updated_at = NOW()
                WHERE user_id = 1 AND status = 'RUNNING'
                """
            )
            await connection.execute(
                """
                UPDATE subscriptions
                SET active = FALSE, updated_at = NOW()
                WHERE user_id = 1
                """
            )
            await connection.execute(
                """
                INSERT INTO subscriptions (user_id, symbol_id, active)
                VALUES (1, $1, TRUE)
                ON CONFLICT (user_id, symbol_id)
                DO UPDATE SET active = TRUE, updated_at = NOW()
                """,
                symbol_id,
            )
            row = await connection.fetchrow(
                """
                INSERT INTO strategy_instances (
                    user_id, strategy_id, symbol_id, timeframe,
                    quantity, parameters, status
                )
                VALUES (1, $1, $2, $3, $4, $5::jsonb, 'RUNNING')
                RETURNING id, started_at
                """,
                strategy["id"],
                symbol_id,
                request.timeframe,
                request.quantity,
                parameters,
            )

    return {
        "id": row["id"],
        "user_id": 1,
        "symbol": symbol,
        "strategy_key": strategy["key"],
        "strategy_name": strategy["name"],
        "timeframe": request.timeframe,
        "quantity": request.quantity,
        "parameters": parameters,
        "status": "RUNNING",
        "started_at": row["started_at"],
        "stopped_at": None,
    }


@app.delete("/api/strategy-instances/{instance_id}")
async def stop_strategy(instance_id: int) -> dict:
    row = await app.state.pool.fetchrow(
        """
        UPDATE strategy_instances
        SET status = 'STOPPED', stopped_at = NOW(), updated_at = NOW()
        WHERE id = $1 AND user_id = 1 AND status = 'RUNNING'
        RETURNING id, stopped_at
        """,
        instance_id,
    )
    if row is None:
        raise HTTPException(status_code=404, detail="Running strategy not found")

    await app.state.redis.delete(
        f"strategy:indicator:{instance_id}",
        f"strategy:state:{instance_id}",
        f"strategy:cooldown:{instance_id}",
    )
    return {"id": row["id"], "status": "STOPPED", "stopped_at": row["stopped_at"]}


@app.get("/api/strategy-instances/{instance_id}/indicators")
async def latest_indicators(instance_id: int) -> dict:
    raw = await app.state.redis.get(f"strategy:indicator:{instance_id}")
    if raw is None:
        return {
            "strategy_instance_id": instance_id,
            "ready": False,
            "values": {},
        }
    return json.loads(raw)


@app.get("/api/signals")
async def list_signals(limit: int = 100) -> list[dict]:
    safe_limit = min(max(limit, 1), 500)
    rows = await app.state.pool.fetch(
        """
        SELECT
            signal.id AS signal_id,
            signal.user_id,
            signal.strategy_instance_id,
            symbol.symbol,
            signal.strategy_name,
            signal.side,
            signal.reason,
            signal.indicator_snapshot,
            signal.candle_time,
            signal.created_at
        FROM signals signal
        JOIN symbols symbol ON symbol.id = signal.symbol_id
        WHERE signal.user_id = 1
        ORDER BY signal.id DESC
        LIMIT $1
        """,
        safe_limit,
    )
    return [dict(row) for row in rows]


@app.get("/api/orders")
async def list_orders(limit: int = 100) -> list[dict]:
    safe_limit = min(max(limit, 1), 500)
    rows = await app.state.pool.fetch(
        """
        SELECT
            orders.id AS order_id,
            orders.user_id,
            orders.strategy_instance_id,
            orders.signal_id,
            symbol.symbol,
            strategy.name AS strategy_name,
            orders.side,
            orders.quantity,
            orders.order_type,
            orders.status,
            orders.broker_provider,
            orders.ibkr_order_id,
            orders.message,
            orders.filled_quantity,
            orders.average_fill_price AS fill_price,
            orders.created_at,
            orders.updated_at
        FROM orders
        JOIN symbols symbol ON symbol.id = orders.symbol_id
        JOIN strategy_instances instance
          ON instance.id = orders.strategy_instance_id
        JOIN strategies strategy ON strategy.id = instance.strategy_id
        WHERE orders.user_id = 1
        ORDER BY orders.id DESC
        LIMIT $1
        """,
        safe_limit,
    )
    return [dict(row) for row in rows]


@app.get("/api/candles/{symbol}")
async def candle_history(symbol: str, limit: int = 200) -> list[dict]:
    safe_limit = min(max(limit, 1), 1000)
    rows = await app.state.pool.fetch(
        """
        SELECT
            s.symbol, c.timeframe, c.open, c.high, c.low, c.close, c.volume,
            c.bid, c.ask, c.last_price, c.candle_start_time,
            c.event_time, c.is_final
        FROM candles c
        JOIN symbols s ON s.id = c.symbol_id
        WHERE s.symbol = $1 AND c.timeframe = '1m'
        ORDER BY c.candle_start_time DESC
        LIMIT $2
        """,
        symbol.upper(),
        safe_limit,
    )
    history = []
    for row in reversed(rows):
        item = dict(row)
        for field in ("open", "high", "low", "close", "bid", "ask", "last_price"):
            item[field] = float(item[field])
        history.append(item)

    live = await app.state.redis.get(f"live:candle:{symbol.upper()}:1m")
    if live:
        live_candle = json.loads(live)
        live_start = datetime.fromisoformat(
            live_candle["candle_start_time"].replace("Z", "+00:00")
        )
        if not history or live_start != history[-1]["candle_start_time"]:
            history.append(live_candle)
    return history


@app.websocket("/ws")
async def websocket_endpoint(websocket: WebSocket) -> None:
    await hub.connect(websocket)
    await websocket.send_json({"type": "connection", "data": {"status": "connected"}})
    try:
        while True:
            await websocket.receive_text()
    except WebSocketDisconnect:
        hub.disconnect(websocket)
