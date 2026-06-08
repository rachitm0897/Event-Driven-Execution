from datetime import datetime

from typing import Any

from pydantic import BaseModel, Field


class Quote(BaseModel):
    symbol: str
    bid: float
    ask: float
    last_price: float
    volume: int = Field(ge=0)
    event_time: datetime


class CandleEvent(BaseModel):
    symbol: str
    timeframe: str = "1m"
    open: float
    high: float
    low: float
    close: float
    volume: int
    bid: float
    ask: float
    last_price: float
    candle_start_time: datetime
    event_time: datetime
    is_final: bool


class SubscriptionRequest(BaseModel):
    symbol: str = Field(min_length=1, max_length=12)


class StrategyInstanceRequest(BaseModel):
    symbol: str = Field(min_length=1, max_length=12)
    strategy_key: str
    timeframe: str = "1m"
    quantity: int = Field(default=1, ge=1)
    parameters: dict[str, Any] = Field(default_factory=dict)


class SignalEvent(BaseModel):
    signal_id: int
    user_id: int
    strategy_instance_id: int
    symbol: str
    strategy_name: str
    side: str
    reason: str
    indicator_snapshot: dict[str, float]
    candle_time: datetime
    created_at: datetime


class OrderEvent(BaseModel):
    order_id: int
    user_id: int
    strategy_instance_id: int
    signal_id: int
    symbol: str
    side: str
    quantity: int
    order_type: str = "MARKET"
    status: str
    ibkr_order_id: int | None = None
    message: str
    created_at: datetime
    updated_at: datetime
