import asyncio
from collections.abc import AsyncIterator

from ib_insync import IB, MarketOrder, Stock

from app.brokers.base import BrokerOrderRequest, BrokerProvider, BrokerUpdate
from app.common.settings import settings


def map_ibkr_status(status: str, filled: float, remaining: float) -> str:
    if status == "Filled":
        return "FILLED"
    if status in {"Cancelled", "ApiCancelled"}:
        return "CANCELLED"
    if status == "Inactive":
        return "REJECTED"
    if filled > 0 and remaining > 0:
        return "PARTIALLY_FILLED"
    return "SUBMITTED"


class IBKRBrokerProvider(BrokerProvider):
    """Minimal market-order adapter for a configured paper TWS/Gateway session."""

    def __init__(self) -> None:
        self.ib = IB()

    async def start(self) -> None:
        await self.ib.connectAsync(
            settings.ibkr_host,
            settings.ibkr_port,
            clientId=settings.ibkr_broker_client_id,
            readonly=False,
        )

    async def submit_market_order(
        self,
        request: BrokerOrderRequest,
    ) -> AsyncIterator[BrokerUpdate]:
        contracts = await self.ib.qualifyContractsAsync(
            Stock(request.symbol, "SMART", "USD")
        )
        if not contracts:
            yield BrokerUpdate(
                status="REJECTED",
                message=f"IBKR could not resolve {request.symbol}",
            )
            return

        trade = self.ib.placeOrder(
            contracts[0],
            MarketOrder(request.side, request.quantity),
        )
        ibkr_order_id = int(trade.order.orderId)
        yield BrokerUpdate(
            status="SUBMITTED",
            message="IBKR paper market order submitted",
            external_order_id=ibkr_order_id,
        )

        seen_fills: set[str] = set()
        last_status = "SUBMITTED"
        deadline = asyncio.get_running_loop().time() + settings.ibkr_order_timeout_seconds

        while asyncio.get_running_loop().time() < deadline:
            await asyncio.sleep(0.25)
            order_status = trade.orderStatus
            filled = int(order_status.filled or 0)
            remaining = int(order_status.remaining or 0)
            mapped_status = map_ibkr_status(order_status.status, filled, remaining)
            message = (
                trade.log[-1].message
                if trade.log and trade.log[-1].message
                else f"IBKR status: {order_status.status}"
            )

            new_fills = [
                fill
                for fill in trade.fills
                if fill.execution.execId not in seen_fills
            ]
            for fill in new_fills:
                seen_fills.add(fill.execution.execId)
                yield BrokerUpdate(
                    status=mapped_status,
                    message=message,
                    external_order_id=ibkr_order_id,
                    filled_quantity=filled,
                    average_fill_price=float(order_status.avgFillPrice or 0) or None,
                    external_fill_id=fill.execution.execId,
                    fill_quantity=int(fill.execution.shares),
                    fill_price=float(fill.execution.price),
                )

            if (
                mapped_status == "FILLED"
                and not new_fills
                and filled > 0
                and order_status.avgFillPrice
            ):
                yield BrokerUpdate(
                    status="FILLED",
                    message=message,
                    external_order_id=ibkr_order_id,
                    filled_quantity=filled,
                    average_fill_price=float(order_status.avgFillPrice),
                    external_fill_id=f"ibkr-order-{ibkr_order_id}",
                    fill_quantity=filled,
                    fill_price=float(order_status.avgFillPrice),
                )
                return

            if mapped_status != last_status and not new_fills:
                yield BrokerUpdate(
                    status=mapped_status,
                    message=message,
                    external_order_id=ibkr_order_id,
                    filled_quantity=filled,
                    average_fill_price=float(order_status.avgFillPrice or 0) or None,
                )
            last_status = mapped_status

            if mapped_status in {"FILLED", "CANCELLED", "REJECTED"}:
                return

        yield BrokerUpdate(
            status="FAILED",
            message="Timed out waiting for IBKR order completion",
            external_order_id=ibkr_order_id,
            filled_quantity=int(trade.orderStatus.filled or 0),
            average_fill_price=float(trade.orderStatus.avgFillPrice or 0) or None,
        )

    async def close(self) -> None:
        self.ib.disconnect()
