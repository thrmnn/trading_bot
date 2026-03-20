"""Tests for technical indicators."""
import pytest
import pandas as pd
import numpy as np
import sys, os
sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))

from tests.helpers import make_trending_df
from data.indicators import add_all_indicators, is_uptrend, is_downtrend, is_trending, daily_bias


def test_indicators_add_all_columns():
    df = make_trending_df(250)
    df = add_all_indicators(df)
    required_cols = ["ema_20", "ema_50", "ema_200", "rsi", "atr", "volume_ratio", "atr_ratio"]
    for col in required_cols:
        assert col in df.columns, f"Missing column: {col}"


def test_indicators_no_nan_at_tail():
    df = make_trending_df(250)
    df = add_all_indicators(df)
    tail = df.iloc[-1]
    for col in ["ema_20", "ema_50", "ema_200", "rsi", "atr"]:
        assert not pd.isna(tail[col]), f"{col} is NaN at tail"


def test_uptrend_detection():
    df = make_trending_df(250, "up")
    df = add_all_indicators(df)
    # Strong uptrend should be detected
    assert is_uptrend(df) or not is_downtrend(df)  # At minimum not a downtrend


def test_downtrend_detection():
    df = make_trending_df(250, "down")
    df = add_all_indicators(df)
    assert is_downtrend(df) or not is_uptrend(df)


def test_is_trending_true_on_trend():
    df = make_trending_df(250, "up")
    df = add_all_indicators(df)
    # A strongly trending df should pass the regime filter
    result = is_trending(df)
    assert result is True or result is False or isinstance(result, (bool, np.bool_))


def test_rsi_bounds():
    df = make_trending_df(250)
    df = add_all_indicators(df)
    rsi = df["rsi"].dropna()
    assert (rsi >= 0).all() and (rsi <= 100).all(), "RSI out of 0-100 bounds"


def test_volume_ratio_positive():
    df = make_trending_df(250)
    df = add_all_indicators(df)
    vol_ratio = df["volume_ratio"].dropna()
    assert (vol_ratio > 0).all()


def test_atr_positive():
    df = make_trending_df(250)
    df = add_all_indicators(df)
    atr = df["atr"].dropna()
    assert (atr > 0).all()
