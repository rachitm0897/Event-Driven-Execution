import pytest

from app.common.indicators import crossing_signal, ema, indicator_snapshot, rsi
from app.common.strategies import merge_and_validate_parameters


def test_rsi_handles_rising_falling_and_flat_prices() -> None:
    assert rsi([1, 2, 3, 4], 3) == 100.0
    assert rsi([4, 3, 2, 1], 3) == 0.0
    assert rsi([2, 2, 2, 2], 3) == 50.0


def test_ema_snapshot_contains_fast_and_slow_values() -> None:
    snapshot = indicator_snapshot(
        "ema_crossover",
        [10, 11, 12, 13, 14, 15],
        {"fast_period": 2, "slow_period": 4},
    )

    assert snapshot is not None
    assert set(snapshot) == {"fast_ema", "slow_ema"}
    assert snapshot["fast_ema"] == pytest.approx(14.5)
    assert snapshot["slow_ema"] == pytest.approx(13.5)
    assert ema([1, 2], 3) is None


def test_rsi_signal_only_fires_on_crossing() -> None:
    parameters = {"buy_threshold": 30, "sell_threshold": 70}

    assert crossing_signal(
        "rsi_reversal",
        {"rsi": 29},
        {"rsi": 31},
        parameters,
    ) == ("BUY", "RSI crossed above 30")
    assert (
        crossing_signal(
            "rsi_reversal",
            {"rsi": 31},
            {"rsi": 35},
            parameters,
        )
        is None
    )
    assert crossing_signal(
        "rsi_reversal",
        {"rsi": 72},
        {"rsi": 68},
        parameters,
    ) == ("SELL", "RSI crossed below 70")


def test_ema_signal_only_fires_when_difference_changes_sign() -> None:
    assert crossing_signal(
        "ema_crossover",
        {"fast_ema": 10, "slow_ema": 11},
        {"fast_ema": 12, "slow_ema": 11},
        {},
    ) == ("BUY", "Fast EMA crossed above slow EMA")
    assert (
        crossing_signal(
            "ema_crossover",
            {"fast_ema": 12, "slow_ema": 11},
            {"fast_ema": 13, "slow_ema": 11},
            {},
        )
        is None
    )


def test_strategy_parameter_validation() -> None:
    assert merge_and_validate_parameters("rsi_reversal", {}) == {
        "rsi_period": 14,
        "buy_threshold": 30.0,
        "sell_threshold": 70.0,
        "cooldown_seconds": 60,
    }

    with pytest.raises(ValueError, match="slow_period"):
        merge_and_validate_parameters(
            "ema_crossover",
            {"fast_period": 20, "slow_period": 10},
        )
