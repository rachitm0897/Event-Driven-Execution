import asyncio
import json
from types import SimpleNamespace

from app.brokers.base import BrokerOrderRequest
from app.brokers.ibkr import map_ibkr_status
from app.brokers.mock import MockBrokerProvider
from app.common.models import OrderEvent


class FakeRedis:
    async def get(self, key: str) -> str | None:
        if key == "latest:quote:AAPL":
            return json.dumps({"last_price": 123.45})
        return None


def test_mock_broker_submits_then_fills_at_latest_price(monkeypatch) -> None:
    import app.brokers.mock as mock_module

    monkeypatch.setattr(
        mock_module,
        "settings",
        SimpleNamespace(mock_fill_delay_seconds=0),
    )

    async def collect_updates():
        provider = MockBrokerProvider(FakeRedis())
        request = BrokerOrderRequest(
            order_id=7,
            symbol="AAPL",
            side="BUY",
            quantity=3,
        )
        return [update async for update in provider.submit_market_order(request)]

    updates = asyncio.run(collect_updates())

    assert [update.status for update in updates] == ["SUBMITTED", "FILLED"]
    assert updates[1].fill_quantity == 3
    assert updates[1].fill_price == 123.45
    assert updates[1].external_fill_id == "mock-7"


def test_ibkr_status_mapping() -> None:
    assert map_ibkr_status("Submitted", 0, 10) == "SUBMITTED"
    assert map_ibkr_status("Submitted", 4, 6) == "PARTIALLY_FILLED"
    assert map_ibkr_status("Filled", 10, 0) == "FILLED"
    assert map_ibkr_status("Cancelled", 0, 10) == "CANCELLED"
    assert map_ibkr_status("Inactive", 0, 10) == "REJECTED"


def test_order_event_contains_required_fields() -> None:
    event = OrderEvent.model_validate(
        {
            "order_id": 1,
            "user_id": 1,
            "strategy_instance_id": 2,
            "signal_id": 3,
            "symbol": "AAPL",
            "side": "BUY",
            "quantity": 5,
            "order_type": "MARKET",
            "status": "SUBMITTED",
            "ibkr_order_id": None,
            "message": "Submitted",
            "created_at": "2026-06-08T10:00:00Z",
            "updated_at": "2026-06-08T10:00:01Z",
        }
    )

    assert set(event.model_dump()) == {
        "order_id",
        "user_id",
        "strategy_instance_id",
        "signal_id",
        "symbol",
        "side",
        "quantity",
        "order_type",
        "status",
        "ibkr_order_id",
        "message",
        "created_at",
        "updated_at",
    }

