import random
from datetime import datetime, timezone

from app.common.models import Quote
from app.providers.base import MarketDataProvider


class MockMarketDataProvider(MarketDataProvider):
    """Small random-walk feed suitable for local development."""

    STARTING_PRICES = {
        "AAPL": 195.00,
        "MSFT": 425.00,
        "NVDA": 135.00,
        "TSLA": 240.00,
        "AMZN": 205.00,
    }

    def __init__(self, seed: int | None = None) -> None:
        self._random = random.Random(seed)
        self._prices: dict[str, float] = {}

    async def get_quote(self, symbol: str) -> Quote:
        previous = self._prices.get(symbol, self.STARTING_PRICES.get(symbol, 100.0))
        percent_move = self._random.gauss(0, 0.00035)
        last = max(1.0, previous * (1 + percent_move))
        spread = max(0.01, last * self._random.uniform(0.00003, 0.00012))
        bid = last - spread / 2
        ask = last + spread / 2
        self._prices[symbol] = last

        return Quote(
            symbol=symbol,
            bid=round(bid, 4),
            ask=round(ask, 4),
            last_price=round(last, 4),
            volume=self._random.randint(25, 500),
            event_time=datetime.now(timezone.utc),
        )

