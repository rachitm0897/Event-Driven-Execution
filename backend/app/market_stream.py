import asyncio
import json
import logging

import redis.asyncio as redis

from app.common.candles import CandleBuilder
from app.common.database import active_symbols, create_pool
from app.common.kafka import create_producer
from app.common.settings import settings
from app.providers.base import MarketDataProvider
from app.providers.ibkr import IBKRMarketDataProvider
from app.providers.mock import MockMarketDataProvider

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(name)s: %(message)s",
)
logger = logging.getLogger(__name__)


def create_provider() -> MarketDataProvider:
    if settings.market_data_provider == "mock":
        return MockMarketDataProvider()
    if settings.market_data_provider == "ibkr":
        return IBKRMarketDataProvider()
    raise ValueError(
        "MARKET_DATA_PROVIDER must be either 'mock' or 'ibkr', "
        f"not {settings.market_data_provider!r}"
    )


async def run() -> None:
    pool = await create_pool()
    redis_client = redis.from_url(settings.redis_url, decode_responses=True)
    producer = await create_producer()
    provider = create_provider()
    builder = CandleBuilder()
    await provider.start()
    logger.info("Market stream started with provider=%s", settings.market_data_provider)

    try:
        while True:
            symbols = await active_symbols(pool)
            if not symbols:
                await asyncio.sleep(1)
                continue

            results = await asyncio.gather(
                *(provider.get_quote(symbol) for symbol in symbols),
                return_exceptions=True,
            )
            for symbol, result in zip(symbols, results, strict=True):
                if isinstance(result, Exception):
                    logger.warning("Quote failed for %s: %s", symbol, result)
                    continue

                quote_payload = result.model_dump(mode="json")
                await redis_client.set(
                    f"latest:quote:{symbol}",
                    json.dumps(quote_payload),
                    ex=300,
                )

                for candle in builder.add_quote(result):
                    payload = candle.model_dump(mode="json")
                    await redis_client.set(
                        f"live:candle:{symbol}:1m",
                        json.dumps(payload),
                        ex=300,
                    )
                    await producer.send_and_wait(
                        "market.candles",
                        payload,
                        key=symbol.encode("utf-8"),
                    )

            await asyncio.sleep(settings.mock_quote_interval_seconds)
    finally:
        await provider.close()
        await producer.stop()
        await redis_client.aclose()
        await pool.close()


if __name__ == "__main__":
    asyncio.run(run())

