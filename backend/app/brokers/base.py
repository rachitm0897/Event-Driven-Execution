from abc import ABC, abstractmethod
from collections.abc import AsyncIterator
from dataclasses import dataclass


@dataclass(frozen=True)
class BrokerOrderRequest:
    order_id: int
    symbol: str
    side: str
    quantity: int


@dataclass(frozen=True)
class BrokerUpdate:
    status: str
    message: str
    external_order_id: int | None = None
    filled_quantity: int = 0
    average_fill_price: float | None = None
    external_fill_id: str | None = None
    fill_quantity: int = 0
    fill_price: float | None = None


class BrokerProvider(ABC):
    async def start(self) -> None:
        pass

    @abstractmethod
    def submit_market_order(
        self,
        request: BrokerOrderRequest,
    ) -> AsyncIterator[BrokerUpdate]:
        raise NotImplementedError

    async def close(self) -> None:
        pass

