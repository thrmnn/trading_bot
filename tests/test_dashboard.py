"""Tests for dashboard — fetch_live_prices cache/ticker, compute_stats."""
import pytest
import time
from unittest.mock import patch, MagicMock
import sys, os
sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))

import dashboard


@pytest.fixture(autouse=True)
def reset_price_cache():
    dashboard._price_cache = {}
    dashboard._price_cache_time = 0.0
    yield
    dashboard._price_cache = {}
    dashboard._price_cache_time = 0.0


@patch("dashboard.fetch_live_prices.__module__", "dashboard")
def test_fetch_live_prices_uses_ticker():
    """fetch_live_prices should use fetch_ticker, not fetch_ohlcv."""
    mock_ticker = MagicMock(return_value={"last": 50000.0})
    mock_watchlist = {
        "crypto": {"symbols": ["BTC/USDT"], "exchange": "binance"},
    }
    with patch.dict("sys.modules", {}):
        with patch("data.fetcher.fetch_ticker", mock_ticker, create=True), \
             patch("config.WATCHLIST", mock_watchlist, create=True):
            result = dashboard.fetch_live_prices(["BTC/USDT"])

    assert result.get("BTC/USDT") == 50000.0
    mock_ticker.assert_called_once()


def test_fetch_live_prices_cache_ttl():
    """Second call within TTL should use cache, not make API calls."""
    mock_ticker = MagicMock(return_value={"last": 50000.0})
    mock_watchlist = {
        "crypto": {"symbols": ["BTC/USDT"], "exchange": "binance"},
    }
    with patch("data.fetcher.fetch_ticker", mock_ticker, create=True), \
         patch("config.WATCHLIST", mock_watchlist, create=True):
        result1 = dashboard.fetch_live_prices(["BTC/USDT"])
        result2 = dashboard.fetch_live_prices(["BTC/USDT"])

    assert result1.get("BTC/USDT") == 50000.0
    assert result2.get("BTC/USDT") == 50000.0
    # fetch_ticker should only be called once (first call); second uses cache
    assert mock_ticker.call_count == 1


def test_fetch_live_prices_cache_expiry():
    """After TTL expires, fetch_live_prices should make fresh API calls."""
    mock_ticker = MagicMock(return_value={"last": 50000.0})
    mock_watchlist = {
        "crypto": {"symbols": ["BTC/USDT"], "exchange": "binance"},
    }
    with patch("data.fetcher.fetch_ticker", mock_ticker, create=True), \
         patch("config.WATCHLIST", mock_watchlist, create=True):
        result1 = dashboard.fetch_live_prices(["BTC/USDT"])
        assert result1.get("BTC/USDT") == 50000.0

        # Simulate cache expiry by setting cache time 31 seconds ago
        dashboard._price_cache_time = time.time() - 31

        result2 = dashboard.fetch_live_prices(["BTC/USDT"])
        assert result2.get("BTC/USDT") == 50000.0

    # fetch_ticker should be called twice — once per fresh fetch
    assert mock_ticker.call_count == 2


def test_fetch_live_prices_parallel():
    """All 5 symbols should be fetched and returned."""
    symbols = ["BTC/USDT", "ETH/USDT", "SOL/USDT", "ADA/USDT", "DOT/USDT"]
    prices_map = {
        "BTC/USDT": 50000.0,
        "ETH/USDT": 3000.0,
        "SOL/USDT": 100.0,
        "ADA/USDT": 0.5,
        "DOT/USDT": 7.0,
    }

    def fake_ticker(exchange_id, symbol):
        return {"last": prices_map[symbol]}

    mock_watchlist = {
        "crypto": {"symbols": symbols, "exchange": "binance"},
    }
    with patch("data.fetcher.fetch_ticker", side_effect=fake_ticker, create=True), \
         patch("config.WATCHLIST", mock_watchlist, create=True):
        result = dashboard.fetch_live_prices(symbols)

    assert len(result) == 5
    for sym in symbols:
        assert result[sym] == prices_map[sym]


def test_compute_stats_empty_trades():
    """compute_stats with empty list should not crash and return defaults."""
    stats = dashboard.compute_stats([])
    assert isinstance(stats, dict)
    assert stats["win_rate"] == 0
    assert stats["total_r"] == 0
    assert stats["expectancy"] == 0
    assert stats["open_trades"] == []
    assert stats["closed"] == []


def test_compute_stats_with_trades():
    """compute_stats with mixed winners/losers returns reasonable values."""
    trades = [
        {"symbol": "BTC/USDT", "status": "closed", "pnl_r": 3.0, "pnl_usd": 300,
         "strategy": "breakout", "opened_at": "2026-01-01", "closed_at": "2026-01-02"},
        {"symbol": "ETH/USDT", "status": "closed", "pnl_r": 2.5, "pnl_usd": 250,
         "strategy": "breakout", "opened_at": "2026-01-03", "closed_at": "2026-01-04"},
        {"symbol": "SOL/USDT", "status": "closed", "pnl_r": -1.0, "pnl_usd": -100,
         "strategy": "mean_rev", "opened_at": "2026-01-05", "closed_at": "2026-01-06"},
        {"symbol": "ADA/USDT", "status": "closed", "pnl_r": -1.0, "pnl_usd": -100,
         "strategy": "mean_rev", "opened_at": "2026-01-07", "closed_at": "2026-01-08"},
    ]
    stats = dashboard.compute_stats(trades)
    assert stats["win_rate"] == 50.0
    assert stats["total_r"] == 3.5
    assert stats["total_usd"] == 350
    assert stats["expectancy"] > 0  # positive since total_r > 0
    assert len(stats["winners"]) == 2
    assert len(stats["losers"]) == 2
    assert stats["profit_factor"] == 5.5 / 2.0
    assert "breakout" in stats["by_strategy"]
    assert "mean_rev" in stats["by_strategy"]


def test_fetch_live_prices_handles_errors():
    """Partial failures should return prices for successful symbols."""
    def fake_ticker(exchange_id, symbol):
        if symbol == "FAIL/USDT":
            raise ConnectionError("API down")
        return {"last": 42000.0}

    mock_watchlist = {
        "crypto": {"symbols": ["BTC/USDT", "FAIL/USDT"], "exchange": "binance"},
    }
    with patch("data.fetcher.fetch_ticker", side_effect=fake_ticker, create=True), \
         patch("config.WATCHLIST", mock_watchlist, create=True):
        result = dashboard.fetch_live_prices(["BTC/USDT", "FAIL/USDT"])

    assert "BTC/USDT" in result
    assert result["BTC/USDT"] == 42000.0
    assert "FAIL/USDT" not in result
