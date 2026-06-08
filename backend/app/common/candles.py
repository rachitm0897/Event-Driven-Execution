from datetime import datetime

from app.common.models import CandleEvent, Quote


def minute_start(value: datetime) -> datetime:
    return value.replace(second=0, microsecond=0)


class CandleBuilder:
    """Builds one-minute candles and emits the live candle on every quote."""

    def __init__(self) -> None:
        self._current: dict[str, CandleEvent] = {}

    def add_quote(self, quote: Quote) -> list[CandleEvent]:
        start = minute_start(quote.event_time)
        current = self._current.get(quote.symbol)
        events: list[CandleEvent] = []

        if current is not None and start > current.candle_start_time:
            final = current.model_copy(
                update={"event_time": quote.event_time, "is_final": True}
            )
            events.append(final)
            current = None

        if current is None:
            current = CandleEvent(
                symbol=quote.symbol,
                open=quote.last_price,
                high=quote.last_price,
                low=quote.last_price,
                close=quote.last_price,
                volume=quote.volume,
                bid=quote.bid,
                ask=quote.ask,
                last_price=quote.last_price,
                candle_start_time=start,
                event_time=quote.event_time,
                is_final=False,
            )
        else:
            current = current.model_copy(
                update={
                    "high": max(current.high, quote.last_price),
                    "low": min(current.low, quote.last_price),
                    "close": quote.last_price,
                    "volume": current.volume + quote.volume,
                    "bid": quote.bid,
                    "ask": quote.ask,
                    "last_price": quote.last_price,
                    "event_time": quote.event_time,
                    "is_final": False,
                }
            )

        self._current[quote.symbol] = current
        events.append(current)
        return events

