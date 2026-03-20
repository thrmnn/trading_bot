"""Tests for trading strategies."""
import pytest
import sys, os
sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))

from strategy.ema_pullback import EMAPullbackStrategy
from strategy.breakout import BreakoutRetestStrategy
from strategy.rsi_divergence import RSIDivergenceStrategy
from strategy.base import Signal
from data.indicators import add_all_indicators
from tests.helpers import make_trending_df, make_ranging_df


def test_ema_pullback_returns_none_on_short_df():
    from data.indicators import add_all_indicators
    import pandas as pd, numpy as np
    df = pd.DataFrame({
        "open": [1]*50, "high": [1]*50, "low": [1]*50,
        "close": [1]*50, "volume": [1000]*50
    }, index=pd.date_range("2024-01-01", periods=50, freq="4h"))
    df = add_all_indicators(df)
    s = EMAPullbackStrategy()
    assert s.scan(df, "TEST/USDT", "4h") is None


def test_breakout_returns_none_on_short_df():
    import pandas as pd
    df = pd.DataFrame({
        "open": [1]*30, "high": [1]*30, "low": [1]*30,
        "close": [1]*30, "volume": [1000]*30
    }, index=pd.date_range("2024-01-01", periods=30, freq="4h"))
    df = add_all_indicators(df)
    s = BreakoutRetestStrategy()
    assert s.scan(df, "TEST/USDT", "4h") is None


def test_strategies_return_signal_or_none(trending_up_df):
    for StratClass in [EMAPullbackStrategy, BreakoutRetestStrategy, RSIDivergenceStrategy]:
        s = StratClass()
        result = s.scan(trending_up_df, "BTC/USDT", "4h")
        assert result is None or isinstance(result, Signal)


def test_signal_rr_ratio_above_minimum(trending_up_df):
    from config import MIN_RR_RATIO
    for StratClass in [EMAPullbackStrategy, BreakoutRetestStrategy]:
        s = StratClass()
        signal = s.scan(trending_up_df, "BTC/USDT", "4h")
        if signal:
            assert signal.rr_ratio >= MIN_RR_RATIO, f"{StratClass.__name__} signal RR {signal.rr_ratio} < min {MIN_RR_RATIO}"


def test_signal_fields_valid(trending_up_df):
    for StratClass in [EMAPullbackStrategy, BreakoutRetestStrategy, RSIDivergenceStrategy]:
        s = StratClass()
        signal = s.scan(trending_up_df, "BTC/USDT", "4h")
        if signal:
            assert signal.direction in ("long", "short")
            assert 0 <= signal.score <= 100
            assert signal.entry > 0
            assert signal.stop_loss > 0
            assert signal.tp1 > 0 and signal.tp2 > 0 and signal.tp3 > 0
            assert signal.symbol == "BTC/USDT"
            assert signal.timeframe == "4h"
            assert len(signal.reasoning) > 10


def test_score_in_range(trending_up_df):
    for StratClass in [EMAPullbackStrategy, BreakoutRetestStrategy]:
        s = StratClass()
        score = s.score_setup(trending_up_df)
        assert 0 <= score <= 100, f"{StratClass.__name__} score {score} out of range"
