def rsi(closes: list[float], period: int) -> float | None:
    if len(closes) < period + 1:
        return None

    changes = [
        current - previous
        for previous, current in zip(closes[-period - 1 : -1], closes[-period:])
    ]
    average_gain = sum(max(change, 0.0) for change in changes) / period
    average_loss = sum(max(-change, 0.0) for change in changes) / period

    if average_gain == 0 and average_loss == 0:
        return 50.0
    if average_loss == 0:
        return 100.0
    relative_strength = average_gain / average_loss
    return 100 - (100 / (1 + relative_strength))


def ema(closes: list[float], period: int) -> float | None:
    if len(closes) < period:
        return None

    value = sum(closes[:period]) / period
    multiplier = 2 / (period + 1)
    for close in closes[period:]:
        value = (close - value) * multiplier + value
    return value


def indicator_snapshot(
    strategy_key: str,
    closes: list[float],
    parameters: dict,
) -> dict[str, float] | None:
    if strategy_key == "rsi_reversal":
        value = rsi(closes, int(parameters["rsi_period"]))
        return None if value is None else {"rsi": round(value, 4)}

    fast = ema(closes, int(parameters["fast_period"]))
    slow = ema(closes, int(parameters["slow_period"]))
    if fast is None or slow is None:
        return None
    return {"fast_ema": round(fast, 4), "slow_ema": round(slow, 4)}


def crossing_signal(
    strategy_key: str,
    previous: dict[str, float] | None,
    current: dict[str, float],
    parameters: dict,
) -> tuple[str, str] | None:
    if previous is None:
        return None

    if strategy_key == "rsi_reversal":
        buy_threshold = float(parameters["buy_threshold"])
        sell_threshold = float(parameters["sell_threshold"])
        if previous["rsi"] <= buy_threshold < current["rsi"]:
            return "BUY", f"RSI crossed above {buy_threshold:g}"
        if previous["rsi"] >= sell_threshold > current["rsi"]:
            return "SELL", f"RSI crossed below {sell_threshold:g}"
        return None

    previous_difference = previous["fast_ema"] - previous["slow_ema"]
    current_difference = current["fast_ema"] - current["slow_ema"]
    if previous_difference <= 0 < current_difference:
        return "BUY", "Fast EMA crossed above slow EMA"
    if previous_difference >= 0 > current_difference:
        return "SELL", "Fast EMA crossed below slow EMA"
    return None
