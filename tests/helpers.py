"""Helper functions for tests (importable from test modules)."""
import numpy as np
import pandas as pd


def make_trending_df(n=250, direction="up") -> pd.DataFrame:
    """Create a synthetic trending OHLCV DataFrame for testing."""
    np.random.seed(42)
    closes = [100.0]
    drift = 0.002 if direction == "up" else -0.002
    for _ in range(n - 1):
        closes.append(closes[-1] * (1 + drift + np.random.normal(0, 0.008)))
    closes = np.array(closes)
    highs = closes * (1 + np.abs(np.random.normal(0, 0.005, n)))
    lows = closes * (1 - np.abs(np.random.normal(0, 0.005, n)))
    opens = np.roll(closes, 1)
    opens[0] = closes[0]
    volumes = np.random.uniform(1000, 5000, n)
    idx = pd.date_range("2024-01-01", periods=n, freq="4h")
    return pd.DataFrame({"open": opens, "high": highs, "low": lows, "close": closes, "volume": volumes}, index=idx)


def make_ranging_df(n=250) -> pd.DataFrame:
    """Create a synthetic ranging/choppy OHLCV DataFrame."""
    np.random.seed(99)
    closes = [100.0]
    for _ in range(n - 1):
        closes.append(closes[-1] * (1 + np.random.normal(0, 0.006)))  # no drift
    closes = np.array(closes)
    highs = closes * (1 + np.abs(np.random.normal(0, 0.004, n)))
    lows = closes * (1 - np.abs(np.random.normal(0, 0.004, n)))
    opens = np.roll(closes, 1)
    opens[0] = closes[0]
    volumes = np.random.uniform(800, 2000, n)
    idx = pd.date_range("2024-01-01", periods=n, freq="4h")
    return pd.DataFrame({"open": opens, "high": highs, "low": lows, "close": closes, "volume": volumes}, index=idx)
