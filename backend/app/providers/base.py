from abc import ABC, abstractmethod

from app.common.models import Quote


class MarketDataProvider(ABC):
    async def start(self) -> None:
        pass

    @abstractmethod
    async def get_quote(self, symbol: str) -> Quote:
        raise NotImplementedError

    async def close(self) -> None:
        pass

