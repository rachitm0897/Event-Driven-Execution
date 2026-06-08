import asyncio
import math
from datetime import datetime, timezone

from ib_insync import IB, Stock

from app.common.models import Quote
from app.common.settings import settings
from app.providers.base import MarketDataProvider


def _valid_number(value: float) -> bool:
    return value is not None and not math.isnan(value)


class IBKRMarketDataProvider(MarketDataProvider):
    """Minimal TWS/IB Gateway adapter for US equity snapshots."""

    def __init__(self) -> None:
        self._ib = IB()
        self._tickers = {}
        self._last_volumes: dict[str, int] = {}

    async def start(self) -> None:
        await self._ib.connectAsync(
            settings.ibkr_host,
            settings.ibkr_port,
            clientId=settings.ibkr_client_id,
            readonly=True,
        )

    async def get_quote(self, symbol: str) -> Quote:
        ticker = self._tickers.get(symbol)
        if ticker is None:
            contracts = await self._ib.qualifyContractsAsync(
                Stock(symbol, "SMART", "USD")
            )
            if not contracts:
                raise RuntimeError(f"IBKR could not resolve {symbol}")
            ticker = self._ib.reqMktData(contracts[0], "", False, False)
            self._tickers[symbol] = ticker

        await asyncio.sleep(0.2)
        last = ticker.marketPrice()
        if not _valid_number(last):
            raise RuntimeError(f"IBKR has not returned a market price for {symbol}")

        bid = ticker.bid if _valid_number(ticker.bid) else last
        ask = ticker.ask if _valid_number(ticker.ask) else last
        cumulative_volume = int(ticker.volume) if _valid_number(ticker.volume) else 0
        previous_volume = self._last_volumes.get(symbol, cumulative_volume)
        tick_volume = max(0, cumulative_volume - previous_volume)
        self._last_volumes[symbol] = cumulative_volume

        return Quote(
            symbol=symbol,
            bid=round(bid, 4),
            ask=round(ask, 4),
            last_price=round(last, 4),
            volume=tick_volume,
            event_time=datetime.now(timezone.utc),
        )

    async def close(self) -> None:
        for ticker in self._tickers.values():
            self._ib.cancelMktData(ticker.contract)
        self._ib.disconnect()

