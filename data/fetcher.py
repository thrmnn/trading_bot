"""Fetch OHLCV data from exchanges via CCXT, with yfinance fallback."""

from __future__ import annotations

import ccxt
import pandas as pd

from bot.log import get_logger
from config import EXCHANGES, CANDLE_LIMIT, YFINANCE_SYMBOLS

logger = get_logger(__name__)


def get_exchange(exchange_id: str) -> ccxt.Exchange:
    """Initialize and return a CCXT exchange instance (public data only, no API keys)."""
    exchange_class = getattr(ccxt, exchange_id)
    exchange = exchange_class({"enableRateLimit": True})
    return exchange


def fetch_ohlcv(
    exchange_id: str,
    symbol: str,
    timeframe: str = "4h",
    limit: int = CANDLE_LIMIT,
) -> pd.DataFrame:
    """Fetch OHLCV candles and return as a DataFrame.

    Uses yfinance as fallback for symbols defined in YFINANCE_SYMBOLS.
    Returns DataFrame with columns: open, high, low, close, volume (indexed by timestamp).
    """
    yf_ticker = YFINANCE_SYMBOLS.get(symbol)
    if yf_ticker:
        return _fetch_yfinance(yf_ticker, timeframe, limit)

    exchange = get_exchange(exchange_id)
    ohlcv = exchange.fetch_ohlcv(symbol, timeframe=timeframe, limit=limit)

    df = pd.DataFrame(ohlcv, columns=["timestamp", "open", "high", "low", "close", "volume"])
    df["timestamp"] = pd.to_datetime(df["timestamp"], unit="ms")
    df.set_index("timestamp", inplace=True)
    df = df.astype(float)
    return df


# Map ccxt timeframe strings to yfinance interval/period
_YF_INTERVAL_MAP = {
    "1m": ("1m", "7d"),
    "5m": ("5m", "60d"),
    "15m": ("15m", "60d"),
    "30m": ("30m", "60d"),
    "1h": ("1h", "730d"),
    "4h": ("1h", "730d"),   # yfinance has no native 4h; fetch 1h and resample
    "1d": ("1d", "2y"),
}


def _fetch_yfinance(ticker: str, timeframe: str, limit: int) -> pd.DataFrame:
    """Fetch OHLCV data from yfinance."""
    import yfinance as yf

    interval, period = _YF_INTERVAL_MAP.get(timeframe, ("1d", "2y"))

    data = yf.download(ticker, period=period, interval=interval, progress=False)
    if data.empty:
        raise ValueError(f"yfinance returned no data for {ticker}")

    # Flatten multi-level columns if present (yfinance >= 0.2.31)
    if isinstance(data.columns, pd.MultiIndex):
        data.columns = data.columns.get_level_values(0)

    df = data[["Open", "High", "Low", "Close", "Volume"]].copy()
    df.columns = ["open", "high", "low", "close", "volume"]
    df = df.astype(float)

    # Resample to 4h if needed
    if timeframe == "4h" and interval == "1h":
        df = df.resample("4h").agg({
            "open": "first",
            "high": "max",
            "low": "min",
            "close": "last",
            "volume": "sum",
        }).dropna()

    # Return only the last `limit` rows
    return df.tail(limit)


def fetch_multi_tf(
    exchange_id: str,
    symbol: str,
    timeframes: list[str],
) -> dict[str, pd.DataFrame]:
    """Fetch OHLCV for multiple timeframes. Returns dict keyed by timeframe string."""
    result = {}
    for tf in timeframes:
        try:
            result[tf] = fetch_ohlcv(exchange_id, symbol, tf)
        except Exception as e:
            logger.error("Failed %s %s: %s", symbol, tf, e)
    return result


def fetch_ticker(exchange_id: str, symbol: str) -> dict:
    """Fetch current ticker data for a symbol."""
    exchange = get_exchange(exchange_id)
    return exchange.fetch_ticker(symbol)


def fetch_multiple(
    exchange_id: str,
    symbols: list[str],
    timeframe: str = "4h",
    limit: int = CANDLE_LIMIT,
) -> dict[str, pd.DataFrame]:
    """Fetch OHLCV for multiple symbols. Returns {symbol: DataFrame}."""
    results = {}
    for symbol in symbols:
        try:
            results[symbol] = fetch_ohlcv(exchange_id, symbol, timeframe, limit)
        except Exception as e:
            logger.error("Error fetching %s: %s", symbol, e)
    return results
