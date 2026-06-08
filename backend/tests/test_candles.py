from datetime import datetime, timezone

from app.common.candles import CandleBuilder
from app.common.models import Quote


def quote(
    price: float,
    minute: int = 30,
    second: int = 0,
    volume: int = 100,
) -> Quote:
    return Quote(
        symbol="AAPL",
        bid=price - 0.01,
        ask=price + 0.01,
        last_price=price,
        volume=volume,
        event_time=datetime(2026, 6, 8, 12, minute, second, tzinfo=timezone.utc),
    )


def test_updates_current_candle_on_each_quote() -> None:
    builder = CandleBuilder()

    first = builder.add_quote(quote(100.0, second=1))[0]
    second = builder.add_quote(quote(101.0, second=10, volume=50))[0]
    third = builder.add_quote(quote(99.5, second=20, volume=25))[0]

    assert first.is_final is False
    assert second.open == 100.0
    assert third.high == 101.0
    assert third.low == 99.5
    assert third.close == 99.5
    assert third.volume == 175
    assert third.bid == 99.49
    assert third.ask == 99.51


def test_finalizes_previous_candle_on_minute_rollover() -> None:
    builder = CandleBuilder()
    builder.add_quote(quote(100.0, minute=30, second=55))

    events = builder.add_quote(quote(101.0, minute=31, second=0))

    assert len(events) == 2
    assert events[0].is_final is True
    assert events[0].candle_start_time == datetime(
        2026, 6, 8, 12, 30, tzinfo=timezone.utc
    )
    assert events[1].is_final is False
    assert events[1].open == 101.0
    assert events[1].candle_start_time == datetime(
        2026, 6, 8, 12, 31, tzinfo=timezone.utc
    )


def test_event_contains_required_phase_one_fields() -> None:
    candle = CandleBuilder().add_quote(quote(100.0))[0]

    assert set(candle.model_dump()) == {
        "symbol",
        "timeframe",
        "open",
        "high",
        "low",
        "close",
        "volume",
        "bid",
        "ask",
        "last_price",
        "candle_start_time",
        "event_time",
        "is_final",
    }

