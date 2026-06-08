# Event-Driven Paper Trading Prototype

The project implements live candles, strategy signals, and paper market-order
execution:

```text
IBKR or mock quotes
  -> market-stream-service
  -> Redpanda market.candles
  -> strategy-executor-service
  -> PostgreSQL signals
  -> Redpanda strategy.signals
  -> order-executor-service
  -> mock or IBKR paper broker
  -> PostgreSQL orders and fills
  -> Redpanda order.events
  -> backend-api WebSocket
  -> React chart, signals, and orders
```

This remains a local prototype. It has no advanced risk management, bracket
orders, stop losses, options, margin logic, or multi-account support.

## Services

- `frontend`: React, Vite, and `lightweight-charts` on port `5173`
- `backend-api`: FastAPI REST and WebSocket server on port `8000`
- `market-stream-service`: mock/IBKR quotes and one-minute candles
- `strategy-executor-service`: RSI/EMA indicators and crossing signals
- `order-executor-service`: idempotent mock/IBKR paper market orders
- `postgres`: candles, strategies, signals, orders, and fills
- `redis`: latest market state, strategy history, indicators, and cooldowns
- `redpanda`: `market.candles`, `strategy.signals`, and `order.events`

The prototype has one local user, one active market subscription, and one
running strategy at a time.

## Run Locally

Requirements:

- Docker Desktop with Docker Compose
- Ports `5173`, `8000`, `5432`, `6379`, and `19092` available

Mock market data and mock order execution are the defaults:

```powershell
Copy-Item .env.example .env
docker compose up --build
```

Open <http://localhost:5173>.

Schema changes are applied automatically when backend services start, so an
existing Phase 1 or Phase 2 PostgreSQL volume does not need to be deleted.

Stop or reset the stack:

```powershell
docker compose down
docker compose down -v
```

## Strategy And Order Flow

Select a symbol, RSI Reversal or EMA Crossover, the one-minute timeframe,
quantity, and strategy parameters. Click **Start Strategy**.

When an indicator crossing creates a saved signal:

1. `order-executor-service` consumes `strategy.signals`.
2. It creates one `MARKET` order using `signal_id` as a unique idempotency key.
3. The configured broker emits order status updates.
4. Each update is saved and published to `order.events`.
5. The frontend order table refreshes through the WebSocket event.

Replaying the same signal does not create another order.

### Mock Broker

```dotenv
BROKER_PROVIDER=mock
MOCK_FILL_DELAY_SECONDS=0.5
```

The mock provider emits `SUBMITTED`, waits briefly, then emits `FILLED` using
the latest Redis market price. The fill is stored in PostgreSQL.

### IBKR Paper Broker

Use a running paper TWS or paper IB Gateway session:

```dotenv
BROKER_PROVIDER=ibkr
IBKR_HOST=host.docker.internal
IBKR_PORT=7497
IBKR_BROKER_CLIENT_ID=22
IBKR_ORDER_TIMEOUT_SECONDS=60
```

Paper TWS commonly uses port `7497`; paper IB Gateway commonly uses `4002`.
The application cannot turn a live IBKR session into a paper session, so verify
that TWS/Gateway is logged into the paper account before enabling this mode.

The provider qualifies US stocks on `SMART` in `USD`, places only market
orders, records the IBKR order id, and maps IBKR statuses to:

- `SUBMITTED`
- `PARTIALLY_FILLED`
- `FILLED`
- `CANCELLED`
- `REJECTED`
- `FAILED`

Restart execution after changing `.env`:

```powershell
docker compose up -d --build order-executor-service
```

Market data and broker providers are independent. For example, mock market data
can be used with an IBKR paper broker.

## Strategies

### RSI Reversal

- Defaults: period `14`, buy `30`, sell `70`, cooldown `60` seconds
- BUY when RSI crosses above the buy threshold
- SELL when RSI crosses below the sell threshold

### EMA Crossover

- Defaults: fast `9`, slow `21`, cooldown `60` seconds
- BUY when fast EMA crosses above slow EMA
- SELL when fast EMA crosses below slow EMA

Signals fire only on crossings. Redis holds prior indicator state and the
per-instance cooldown.

## Demo Checks

Check services:

```powershell
docker compose ps
Invoke-RestMethod http://localhost:8000/health
```

Inspect application state:

```powershell
Invoke-RestMethod http://localhost:8000/api/strategy-instances
Invoke-RestMethod http://localhost:8000/api/signals
Invoke-RestMethod http://localhost:8000/api/orders
```

Inspect order events and persisted fills:

```powershell
docker compose exec redpanda rpk topic consume order.events -n 3
docker compose exec postgres psql -U trading -d trading -c "SELECT id, signal_id, side, quantity, status, average_fill_price FROM orders ORDER BY id DESC LIMIT 10;"
docker compose exec postgres psql -U trading -d trading -c "SELECT order_id, quantity, price, filled_at FROM fills ORDER BY id DESC LIMIT 10;"
```

Run tests and build the frontend:

```powershell
docker compose run --rm backend-api pytest -q
Set-Location frontend
npm install
npm run build
```

## REST And WebSocket

Key REST endpoints:

- `GET /api/symbols`
- `POST /api/subscriptions`
- `GET /api/candles/{symbol}`
- `GET /api/strategies`
- `GET /api/strategy-instances`
- `POST /api/strategy-instances`
- `DELETE /api/strategy-instances/{id}`
- `GET /api/strategy-instances/{id}/indicators`
- `GET /api/signals`
- `GET /api/orders`
- `WS /ws`

WebSocket message types are `candle`, `signal`, and `order`.

An order event has this shape:

```json
{
  "order_id": 1,
  "user_id": 1,
  "strategy_instance_id": 1,
  "signal_id": 1,
  "symbol": "AAPL",
  "side": "BUY",
  "quantity": 10,
  "order_type": "MARKET",
  "status": "FILLED",
  "ibkr_order_id": null,
  "message": "Mock order filled at 195.1234",
  "created_at": "2026-06-08T10:00:00Z",
  "updated_at": "2026-06-08T10:00:01Z"
}
```
