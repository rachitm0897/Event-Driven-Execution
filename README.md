# Event-Driven Paper Trading Prototype

Phase 1 implements the live candle path:

```text
IBKR or mock quotes
  -> market-stream-service candle builder
  -> Redpanda topic market.candles
  -> backend-api Kafka consumer
  -> FastAPI WebSocket
  -> React candlestick chart
```

No strategy, signal, order, fill, position, or account logic exists in this
phase.

## Services

- `frontend`: React, Vite, and `lightweight-charts` on port `5173`
- `backend-api`: FastAPI REST and WebSocket server on port `8000`
- `market-stream-service`: quote sampling and one-minute candle building
- `postgres`: users, symbols, subscriptions, final candles, and event logs
- `redis`: latest quote and current live candle
- `redpanda`: Kafka-compatible `market.candles` topic

The backend supports one local user and one active symbol at a time.

## Run Locally

Requirements:

- Docker Desktop with Docker Compose
- Ports `5173`, `8000`, `5432`, `6379`, and `19092` available

Mock data is the default, so no IBKR connection is required.

```powershell
Copy-Item .env.example .env
docker compose up --build
```

Open <http://localhost:5173>. The first symbol, `AAPL`, is activated
automatically. Select another symbol to replace the active subscription.

The chart receives a new update about once per second. The candle keeps the
same start timestamp and changes OHLC/volume until the next UTC minute. On the
first quote of the next minute, the old candle is published with
`is_final=true` and stored in PostgreSQL.

Stop the stack with:

```powershell
docker compose down
```

To reset all database data and rerun `database/init.sql`:

```powershell
docker compose down -v
```

## Demo Checks

Check service health:

```powershell
Invoke-RestMethod http://localhost:8000/health
docker compose ps
```

Inspect the active subscription:

```powershell
Invoke-RestMethod http://localhost:8000/api/subscriptions
```

Read one candle event from Redpanda:

```powershell
docker compose exec redpanda rpk topic consume market.candles -n 1
```

Read the latest Redis values:

```powershell
docker compose exec redis redis-cli GET latest:quote:AAPL
docker compose exec redis redis-cli GET live:candle:AAPL:1m
```

After a minute boundary, verify the final candle:

```powershell
docker compose exec postgres psql -U trading -d trading -c "SELECT s.symbol, c.candle_start_time, c.close, c.is_final FROM candles c JOIN symbols s ON s.id = c.symbol_id ORDER BY c.candle_start_time DESC LIMIT 5;"
```

Run the backend tests:

```powershell
docker compose run --rm backend-api pytest -q
```

Build the frontend independently:

```powershell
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
socket clients in TWS or IB Gateway and ensure the account has the required
market data permissions. Restart `market-stream-service` after changing `.env`:

```powershell
docker compose up -d --build market-stream-service
```

The IBKR adapter qualifies US stocks on `SMART`, requests streaming market
data, and samples the latest ticker into the same `Quote` interface used by the
mock provider.

## REST And WebSocket

- `GET /api/symbols`: selectable US equities
- `GET /api/subscriptions`: current subscription records
- `POST /api/subscriptions`: activate one symbol, for example
  `{"symbol":"AAPL"}`
- `DELETE /api/subscriptions/{symbol}`: stop a symbol
- `GET /api/candles/{symbol}`: final history plus the current Redis candle
- `WS /ws`: live messages shaped as
  `{"type":"candle","data":{...candle fields...}}`

