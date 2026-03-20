"""Technical indicators using pure pandas (no pandas_ta dependency)."""

from __future__ import annotations

import numpy as np
import pandas as pd

from config import INDICATORS


def _ema(series: pd.Series, length: int) -> pd.Series:
    return series.ewm(span=length, adjust=False).mean()


def _sma(series: pd.Series, length: int) -> pd.Series:
    return series.rolling(window=length).mean()


def _rsi(close: pd.Series, length: int = 14) -> pd.Series:
    delta = close.diff()
    gain = delta.where(delta > 0, 0.0)
    loss = -delta.where(delta < 0, 0.0)
    avg_gain = gain.ewm(alpha=1 / length, min_periods=length).mean()
    avg_loss = loss.ewm(alpha=1 / length, min_periods=length).mean()
    rs = avg_gain / avg_loss
    return 100 - (100 / (1 + rs))


def _atr(high: pd.Series, low: pd.Series, close: pd.Series, length: int = 14) -> pd.Series:
    prev_close = close.shift(1)
    tr = pd.concat([
        high - low,
        (high - prev_close).abs(),
        (low - prev_close).abs(),
    ], axis=1).max(axis=1)
    return tr.ewm(span=length, adjust=False).mean()


def _bbands(close: pd.Series, length: int = 20, std: float = 2.0) -> pd.DataFrame:
    mid = _sma(close, length)
    stdev = close.rolling(window=length).std()
    upper = mid + std * stdev
    lower = mid - std * stdev
    return pd.DataFrame({"bb_lower": lower, "bb_mid": mid, "bb_upper": upper})


def add_all_indicators(df: pd.DataFrame) -> pd.DataFrame:
    """Add all configured indicators to a DataFrame.

    Expects OHLCV DataFrame with columns: open, high, low, close, volume.
    Returns the DataFrame with indicator columns added.
    """
    df = df.copy()

    # EMAs
    df["ema_20"] = _ema(df["close"], length=INDICATORS["ema_fast"])
    df["ema_50"] = _ema(df["close"], length=INDICATORS["ema_mid"])
    df["ema_200"] = _ema(df["close"], length=INDICATORS["ema_slow"])

    # RSI
    df["rsi"] = _rsi(df["close"], length=INDICATORS["rsi_period"])

    # ATR
    df["atr"] = _atr(df["high"], df["low"], df["close"], length=INDICATORS["atr_period"])

    # Bollinger Bands
    bbands = _bbands(df["close"], length=INDICATORS["bb_period"], std=INDICATORS["bb_std"])
    df["bb_upper"] = bbands["bb_upper"]
    df["bb_mid"] = bbands["bb_mid"]
    df["bb_lower"] = bbands["bb_lower"]
    df["bb_width"] = (df["bb_upper"] - df["bb_lower"]) / df["bb_mid"]

    # Volume MA
    df["volume_ma"] = _sma(df["volume"], length=INDICATORS["volume_ma_period"])
    df["volume_ratio"] = df["volume"] / df["volume_ma"]

    # ATR ratio (current vs average — for compression detection)
    df["atr_ma"] = _sma(df["atr"], length=20)
    df["atr_ratio"] = df["atr"] / df["atr_ma"]

    # EMA slopes (for trend direction)
    df["ema_20_slope"] = df["ema_20"].diff(3) / df["ema_20"].shift(3).replace(0, np.nan) * 100
    df["ema_50_slope"] = df["ema_50"].diff(5) / df["ema_50"].shift(5).replace(0, np.nan) * 100

    return df


def daily_bias(df_daily: pd.DataFrame) -> str:
    """Returns "bullish", "bearish", or "neutral" based on daily EMA alignment.

    df_daily must have ema_50 and ema_200 columns (run add_all_indicators first).
    """
    if len(df_daily) < 10:
        return "neutral"
    latest = df_daily.iloc[-1]
    if latest["close"] > latest["ema_50"] and latest["ema_50"] > latest["ema_200"]:
        return "bullish"
    elif latest["close"] < latest["ema_50"] and latest["ema_50"] < latest["ema_200"]:
        return "bearish"
    return "neutral"


def is_uptrend(df: pd.DataFrame) -> bool:
    """Check if the market is in an uptrend based on EMA alignment."""
    latest = df.iloc[-1]
    return (
        latest["close"] > latest["ema_50"]
        and latest["ema_50"] > latest["ema_200"]
        and latest["ema_50_slope"] > 0
    )


def is_downtrend(df: pd.DataFrame) -> bool:
    """Check if the market is in a downtrend based on EMA alignment."""
    latest = df.iloc[-1]
    return (
        latest["close"] < latest["ema_50"]
        and latest["ema_50"] < latest["ema_200"]
        and latest["ema_50_slope"] < 0
    )


def is_trending(df: pd.DataFrame, lookback: int = 10) -> bool:
    """Returns True if market is trending (not choppy/ranging).
    Uses ATR expansion and EMA slope as proxies."""
    latest = df.iloc[-1]
    # ATR must be at or above its average (not contracting)
    atr_ok = latest["atr_ratio"] >= 0.85
    # EMA 50 slope must have meaningful angle
    slope_ok = abs(latest["ema_50_slope"]) >= 0.15
    return atr_ok and slope_ok


def detect_compression(df: pd.DataFrame, lookback: int = 4) -> bool:
    """Detect volatility compression (ATR squeeze)."""
    latest = df.iloc[-1]
    return latest["atr_ratio"] < 0.7 and df["bb_width"].iloc[-lookback:].is_monotonic_decreasing
