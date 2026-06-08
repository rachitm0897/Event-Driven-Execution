# Event-Driven Paper Trading Prototype

The project currently implements Phase 1 live candles and Phase 2 strategy
signals:

```text
IBKR or mock quotes
  -> market-stream-service
  -> Redpanda market.candles
  -> strategy-executor-service
  -> indicator calculation and crossing detection
  -> PostgreSQL signals
  -> Redpanda strategy.signals
  -> backend-api WebSocket
  -> React chart, indicators, and signal log
```

No orders are created or sent to IBKR in this phase.

## Services

- `frontend`: React, Vite, and `lightweight-charts` on port `5173`
- `backend-api`: FastAPI REST and WebSocket server on port `8000`
- `market-stream-service`: quote sampling and one-minute candle building
- `strategy-executor-service`: indicators, crossing detection, and signals
- `postgres`: subscriptions, final candles, strategy instances, and signals
- `redis`: latest market state, rolling strategy history, indicators, cooldowns
- `redpanda`: `market.candles` and `strategy.signals`

The prototype has one local user, one active market subscription, and one
running strategy at a time.

## Run Locally

Requirements:

- Docker Desktop with Docker Compose
- Ports `5173`, `8000`, `5432`, `6379`, and `19092` available

Mock data is the default:

```powershell
Copy-Item .env.example .env
docker compose up --build
```

Open <http://localhost:5173>.

Phase 2 schema changes are applied automatically when `backend-api` and
`strategy-executor-service` start. An existing Phase 1 PostgreSQL volume does
not need to be deleted.

Stop the stack:

```powershell
docker compose down
```

Reset all prototype data:

```powershell
docker compose down -v
```

## Using Strategies

The UI lets you select a symbol, strategy, one-minute timeframe, quantity, and
strategy parameters. Quantity is stored on the strategy instance for a later
phase; it is not used to place an order.

Click **Start Strategy** to create a `RUNNING` strategy instance. The executor
updates indicators on each live candle update, including the still-forming
candle. Click **Stop Strategy** to set the instance to `STOPPED`.

### RSI Reversal

Defaults:

- `rsi_period`: `14`
- `buy_threshold`: `30`
- `sell_threshold`: `70`
- `cooldown_seconds`: `60`

Signals:

- BUY when RSI crosses from at or below the buy threshold to above it
- SELL when RSI crosses from at or above the sell threshold to below it

### EMA Crossover

Defaults:

- `fast_period`: `9`
- `slow_period`: `21`
- `cooldown_seconds`: `60`

Signals:

- BUY when the fast EMA crosses above the slow EMA
- SELL when the fast EMA crosses below the slow EMA

The previous indicator state and cooldown are stored per strategy instance in
Redis. A condition remaining true does not emit another signal. PostgreSQL also
enforces one signal per instance, candle, and side.

## Demo Checks

Check services and available strategies:

```powershell
docker compose ps
Invoke-RestMethod http://localhost:8000/health
Invoke-RestMethod http://localhost:8000/api/strategies
```

Start a short-period AAPL RSI instance through REST:

```powershell
$body = @{
  symbol = "AAPL"
  strategy_key = "rsi_reversal"
  timeframe = "1m"
  quantity = 10
  parameters = @{
    rsi_period = 2
    buy_threshold = 45
    sell_threshold = 55
    cooldown_seconds = 5
  }
} | ConvertTo-Json

$instance = Invoke-RestMethod `
  -Uri http://localhost:8000/api/strategy-instances `
  -Method Post `
  -ContentType "application/json" `
  -Body $body
```

Inspect state:

```powershell
Invoke-RestMethod http://localhost:8000/api/strategy-instances
Invoke-RestMethod http://localhost:8000/api/signals
docker compose exec redis redis-cli GET "strategy:indicator:$($instance.id)"
docker compose exec redpanda rpk topic consume strategy.signals -n 1
```

Inspect saved signals:

```powershell
docker compose exec postgres psql -U trading -d trading -c "SELECT id, strategy_instance_id, side, reason, indicator_snapshot, candle_time FROM signals ORDER BY id DESC LIMIT 10;"
```

Run backend tests and build the frontend:

```powershell
docker compose run --rm backend-api pytest -q
Set-Location frontend
npm install
npm run build
```

## IBKR Mode

The default `.env.example` values target paper TWS on port `7497`:

```dotenv
MARKET_DATA_PROVIDER=ibkr
IBKR_HOST=host.docker.internal
IBKR_PORT=7497
IBKR_CLIENT_ID=21
```

For paper IB Gateway, use its configured API port, commonly `4002`. Enable API
socket clients and ensure the account has the required market data permissions.

```powershell
docker compose up -d --build market-stream-service
```

The IBKR and mock providers both feed the same quote and candle pipeline.

## REST And WebSocket

- `GET /api/symbols`
- `POST /api/subscriptions`
- `GET /api/candles/{symbol}`
- `GET /api/strategies`
- `GET /api/strategy-instances`
- `POST /api/strategy-instances`
- `DELETE /api/strategy-instances/{id}`
- `GET /api/strategy-instances/{id}/indicators`
- `GET /api/signals`
- `WS /ws`

WebSocket candle messages use `type: "candle"`. Signal messages use
`type: "signal"` and contain:

```json
{
  "signal_id": 1,
  "user_id": 1,
  "strategy_instance_id": 1,
  "symbol": "AAPL",
  "strategy_name": "RSI Reversal",
  "side": "BUY",
  "reason": "RSI crossed above 30",
  "indicator_snapshot": {"rsi": 31.25},
  "candle_time": "2026-06-08T10:00:00Z",
  "created_at": "2026-06-08T10:00:12Z"
}
```
