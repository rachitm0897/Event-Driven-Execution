import asyncio
import json
from collections.abc import AsyncIterator

import redis.asyncio as redis

from app.brokers.base import BrokerOrderRequest, BrokerProvider, BrokerUpdate
from app.common.settings import settings


class MockBrokerProvider(BrokerProvider):
    def __init__(self, redis_client: redis.Redis) -> None:
        self.redis = redis_client

    async def latest_price(self, symbol: str) -> float | None:
        raw_quote = await self.redis.get(f"latest:quote:{symbol}")
        if raw_quote:
            return float(json.loads(raw_quote)["last_price"])

        raw_candle = await self.redis.get(f"live:candle:{symbol}:1m")
        if raw_candle:
            return float(json.loads(raw_candle)["last_price"])
        return None

    async def submit_market_order(
        self,
        request: BrokerOrderRequest,
    ) -> AsyncIterator[BrokerUpdate]:
        yield BrokerUpdate(
            status="SUBMITTED",
            message="Mock market order submitted",
        )
        await asyncio.sleep(settings.mock_fill_delay_seconds)

        price = await self.latest_price(request.symbol)
        if price is None:
            yield BrokerUpdate(
                status="REJECTED",
                message="No latest market price available for mock fill",
            )
            return

        yield BrokerUpdate(
            status="FILLED",
            message=f"Mock order filled at {price:.4f}",
            filled_quantity=request.quantity,
            average_fill_price=price,
            external_fill_id=f"mock-{request.order_id}",
            fill_quantity=request.quantity,
            fill_price=price,
        )

