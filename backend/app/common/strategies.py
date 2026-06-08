from typing import Any


STRATEGY_DEFAULTS: dict[str, dict[str, float | int]] = {
    "rsi_reversal": {
        "rsi_period": 14,
        "buy_threshold": 30,
        "sell_threshold": 70,
        "cooldown_seconds": 60,
    },
    "ema_crossover": {
        "fast_period": 9,
        "slow_period": 21,
        "cooldown_seconds": 60,
    },
}


def merge_and_validate_parameters(
    strategy_key: str,
    provided: dict[str, Any],
) -> dict[str, float | int]:
    defaults = STRATEGY_DEFAULTS.get(strategy_key)
    if defaults is None:
        raise ValueError("Unsupported strategy")

    unknown = set(provided) - set(defaults)
    if unknown:
        raise ValueError(f"Unknown parameters: {', '.join(sorted(unknown))}")

    parameters = {**defaults, **provided}
    try:
        parameters = {
            key: int(value) if key.endswith("period") or key == "cooldown_seconds"
            else float(value)
            for key, value in parameters.items()
        }
    except (TypeError, ValueError) as exc:
        raise ValueError("Strategy parameters must be numeric") from exc

    if parameters["cooldown_seconds"] < 0:
        raise ValueError("cooldown_seconds must be at least 0")

    if strategy_key == "rsi_reversal":
        if parameters["rsi_period"] < 2:
            raise ValueError("rsi_period must be at least 2")
        if not 0 <= parameters["buy_threshold"] < parameters["sell_threshold"] <= 100:
            raise ValueError("RSI thresholds must satisfy 0 <= buy < sell <= 100")
    else:
        if parameters["fast_period"] < 2:
            raise ValueError("fast_period must be at least 2")
        if parameters["slow_period"] <= parameters["fast_period"]:
            raise ValueError("slow_period must be greater than fast_period")

    return parameters
