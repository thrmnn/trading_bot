"""Fetch OHLCV data from exchanges via CCXT."""

import ccxt
import pandas as pd

from config import EXCHANGES, CANDLE_LIMIT


def get_exchange(exchange_id: str) -> ccxt.Exchange:
    """Initialize and return a CCXT exchange instance."""
    cfg = EXCHANGES.get(exchange_id, {})
    exchange_class = getattr(ccxt, exchange_id)
    exchange = exchange_class(
        {
            "apiKey": cfg.get("api_key"),
            "secret": cfg.get("secret"),
            "enableRateLimit": True,
        }
    )
    return exchange


def fetch_ohlcv(
    exchange_id: str,
    symbol: str,
    timeframe: str = "4h",
    limit: int = CANDLE_LIMIT,
) -> pd.DataFrame:
    """Fetch OHLCV candles and return as a DataFrame.

    Returns DataFrame with columns: timestamp, open, high, low, close, volume
    """
    exchange = get_exchange(exchange_id)
    ohlcv = exchange.fetch_ohlcv(symbol, timeframe=timeframe, limit=limit)

    df = pd.DataFrame(ohlcv, columns=["timestamp", "open", "high", "low", "close", "volume"])
    df["timestamp"] = pd.to_datetime(df["timestamp"], unit="ms")
    df.set_index("timestamp", inplace=True)
    df = df.astype(float)
    return df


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
            print(f"[fetcher] Error fetching {symbol}: {e}")
    return results
