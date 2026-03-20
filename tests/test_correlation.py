"""Tests for the portfolio correlation guard."""

import sys
import os
import time
from unittest.mock import patch, MagicMock

import numpy as np
import pandas as pd
import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))

from strategy.base import Signal
from risk.manager import PositionSize
from risk.correlation import CorrelationGuard, RejectedSignal, CACHE_FILE


@pytest.fixture(autouse=True)
def _clean_cache():
    """Remove disk cache before each test so tests are isolated."""
    if os.path.exists(CACHE_FILE):
        os.remove(CACHE_FILE)
    yield
    if os.path.exists(CACHE_FILE):
        os.remove(CACHE_FILE)


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _make_signal(symbol: str, score: int = 75) -> Signal:
    """Create a minimal Signal for testing."""
    return Signal(
        symbol=symbol,
        direction="long",
        strategy="Test",
        entry=100.0,
        stop_loss=95.0,
        tp1=110.0,
        tp2=115.0,
        tp3=120.0,
        score=score,
        timeframe="4h",
        reasoning="test signal",
    )


def _make_position(approved: bool = True) -> PositionSize:
    return PositionSize(
        units=1.0,
        risk_amount=112.5,
        risk_pct=0.015,
        leverage_suggested=1.0,
        approved=approved,
    )


def _make_open_trade(symbol: str):
    """Lightweight stand-in for PaperTrade (just needs .symbol)."""
    obj = MagicMock()
    obj.symbol = symbol
    return obj


def _perfectly_correlated_prices(n: int = 40) -> dict[str, pd.DataFrame]:
    """Return fetch_ohlcv-shaped DataFrames where all symbols move in lockstep."""
    np.random.seed(0)
    base = np.cumsum(np.random.normal(0, 1, n)) + 100
    idx = pd.date_range("2024-01-01", periods=n, freq="1D")

    def _df(close_array):
        return pd.DataFrame(
            {
                "open": close_array,
                "high": close_array * 1.01,
                "low": close_array * 0.99,
                "close": close_array,
                "volume": np.ones(n) * 1000,
            },
            index=idx,
        )

    return {
        "BTC/USDT": _df(base),
        "ETH/USDT": _df(base * 1.5),          # perfectly correlated (just scaled)
        "SOL/USDT": _df(base * 0.8),           # perfectly correlated
    }


def _uncorrelated_prices(n: int = 40) -> dict[str, pd.DataFrame]:
    """Return DataFrames with independent random walks."""
    idx = pd.date_range("2024-01-01", periods=n, freq="1D")

    def _df(seed):
        np.random.seed(seed)
        close = np.cumsum(np.random.normal(0, 1, n)) + 100
        return pd.DataFrame(
            {
                "open": close,
                "high": close * 1.01,
                "low": close * 0.99,
                "close": close,
                "volume": np.ones(n) * 1000,
            },
            index=idx,
        )

    return {
        "BTC/USDT": _df(10),
        "EUR/USD": _df(20),
        "XAU/USD": _df(30),
    }


def _mixed_prices(n: int = 40) -> dict[str, pd.DataFrame]:
    """BTC and ETH correlated, SOL independent."""
    np.random.seed(0)
    base = np.cumsum(np.random.normal(0, 1, n)) + 100
    np.random.seed(99)
    independent = np.cumsum(np.random.normal(0, 1, n)) + 100
    idx = pd.date_range("2024-01-01", periods=n, freq="1D")

    def _df(arr):
        return pd.DataFrame(
            {
                "open": arr,
                "high": arr * 1.01,
                "low": arr * 0.99,
                "close": arr,
                "volume": np.ones(n) * 1000,
            },
            index=idx,
        )

    return {
        "BTC/USDT": _df(base),
        "ETH/USDT": _df(base * 1.2 + 5),   # correlated with BTC
        "SOL/USDT": _df(independent),        # independent
    }


def _mock_fetch(prices_dict):
    """Return a side_effect function for patching fetch_ohlcv."""
    def _fetch(exchange_id, symbol, timeframe="1d", limit=200):
        if symbol in prices_dict:
            return prices_dict[symbol].tail(limit)
        raise ValueError(f"No test data for {symbol}")
    return _fetch


# ---------------------------------------------------------------------------
# Tests
# ---------------------------------------------------------------------------

class TestBuildCorrelationMatrix:
    """Tests for build_correlation_matrix."""

    @patch("risk.correlation.fetch_ohlcv")
    def test_perfectly_correlated_matrix(self, mock_fetch):
        prices = _perfectly_correlated_prices()
        mock_fetch.side_effect = _mock_fetch(prices)

        guard = CorrelationGuard(max_correlation=0.7, lookback_days=30)
        matrix = guard.build_correlation_matrix(
            ["BTC/USDT", "ETH/USDT", "SOL/USDT"],
            {"BTC/USDT": "binance", "ETH/USDT": "binance", "SOL/USDT": "binance"},
        )

        assert not matrix.empty
        # All pairs should be ~1.0 (perfectly correlated)
        assert matrix.loc["BTC/USDT", "ETH/USDT"] > 0.99
        assert matrix.loc["BTC/USDT", "SOL/USDT"] > 0.99

    @patch("risk.correlation.fetch_ohlcv")
    def test_uncorrelated_matrix(self, mock_fetch):
        prices = _uncorrelated_prices()
        mock_fetch.side_effect = _mock_fetch(prices)

        guard = CorrelationGuard(max_correlation=0.7, lookback_days=30)
        matrix = guard.build_correlation_matrix(
            ["BTC/USDT", "EUR/USD", "XAU/USD"],
            {"BTC/USDT": "binance", "EUR/USD": "kraken", "XAU/USD": "binance"},
        )

        assert not matrix.empty
        # Correlations should be low (not perfectly zero, but below threshold)
        assert abs(matrix.loc["BTC/USDT", "EUR/USD"]) < 0.7
        assert abs(matrix.loc["BTC/USDT", "XAU/USD"]) < 0.7


class TestFilterSignals:
    """Tests for filter_signals."""

    @patch("risk.correlation.fetch_ohlcv")
    @patch("risk.correlation._build_exchange_map")
    def test_correlated_signals_filtered(self, mock_exchange_map, mock_fetch):
        """Two perfectly correlated signals — only the higher-scored one survives."""
        prices = _perfectly_correlated_prices()
        mock_fetch.side_effect = _mock_fetch(prices)
        mock_exchange_map.return_value = {
            "BTC/USDT": "binance", "ETH/USDT": "binance", "SOL/USDT": "binance",
        }

        guard = CorrelationGuard(max_correlation=0.7, lookback_days=30)
        signals = [
            (_make_signal("BTC/USDT", score=80), _make_position()),
            (_make_signal("ETH/USDT", score=70), _make_position()),
        ]

        approved, rejected = guard.filter_signals(signals, open_positions=[])

        assert len(approved) == 1
        assert approved[0][0].symbol == "BTC/USDT"  # higher score kept
        assert len(rejected) == 1
        assert rejected[0].symbol == "ETH/USDT"
        assert rejected[0].correlation > 0.7

    @patch("risk.correlation.fetch_ohlcv")
    @patch("risk.correlation._build_exchange_map")
    def test_uncorrelated_signals_pass(self, mock_exchange_map, mock_fetch):
        """Uncorrelated signals should all pass through."""
        prices = _uncorrelated_prices()
        mock_fetch.side_effect = _mock_fetch(prices)
        mock_exchange_map.return_value = {
            "BTC/USDT": "binance", "EUR/USD": "kraken", "XAU/USD": "binance",
        }

        guard = CorrelationGuard(max_correlation=0.7, lookback_days=30)
        signals = [
            (_make_signal("BTC/USDT", score=80), _make_position()),
            (_make_signal("EUR/USD", score=75), _make_position()),
            (_make_signal("XAU/USD", score=70), _make_position()),
        ]

        approved, rejected = guard.filter_signals(signals, open_positions=[])

        assert len(approved) == 3
        assert len(rejected) == 0

    @patch("risk.correlation.fetch_ohlcv")
    @patch("risk.correlation._build_exchange_map")
    def test_higher_scored_signal_kept(self, mock_exchange_map, mock_fetch):
        """Among correlated signals, the highest-scored one wins."""
        prices = _perfectly_correlated_prices()
        mock_fetch.side_effect = _mock_fetch(prices)
        mock_exchange_map.return_value = {
            "BTC/USDT": "binance", "ETH/USDT": "binance", "SOL/USDT": "binance",
        }

        guard = CorrelationGuard(max_correlation=0.7, lookback_days=30)
        # ETH has the highest score
        signals = [
            (_make_signal("BTC/USDT", score=60), _make_position()),
            (_make_signal("ETH/USDT", score=90), _make_position()),
            (_make_signal("SOL/USDT", score=70), _make_position()),
        ]

        approved, rejected = guard.filter_signals(signals, open_positions=[])

        # Only the highest-scored signal should survive
        assert len(approved) == 1
        assert approved[0][0].symbol == "ETH/USDT"
        assert len(rejected) == 2

    @patch("risk.correlation.fetch_ohlcv")
    @patch("risk.correlation._build_exchange_map")
    def test_open_position_blocks_correlated_signal(self, mock_exchange_map, mock_fetch):
        """A new signal correlated with an existing open position is rejected."""
        prices = _perfectly_correlated_prices()
        mock_fetch.side_effect = _mock_fetch(prices)
        mock_exchange_map.return_value = {
            "BTC/USDT": "binance", "ETH/USDT": "binance",
        }

        guard = CorrelationGuard(max_correlation=0.7, lookback_days=30)
        signals = [
            (_make_signal("ETH/USDT", score=85), _make_position()),
        ]
        open_positions = [_make_open_trade("BTC/USDT")]

        approved, rejected = guard.filter_signals(signals, open_positions)

        assert len(approved) == 0
        assert len(rejected) == 1
        assert rejected[0].correlated_with == "BTC/USDT"

    @patch("risk.correlation.fetch_ohlcv")
    @patch("risk.correlation._build_exchange_map")
    def test_mixed_correlated_and_uncorrelated(self, mock_exchange_map, mock_fetch):
        """BTC and ETH are correlated; SOL is independent. Two should pass."""
        prices = _mixed_prices()
        mock_fetch.side_effect = _mock_fetch(prices)
        mock_exchange_map.return_value = {
            "BTC/USDT": "binance", "ETH/USDT": "binance", "SOL/USDT": "binance",
        }

        guard = CorrelationGuard(max_correlation=0.7, lookback_days=30)
        signals = [
            (_make_signal("BTC/USDT", score=80), _make_position()),
            (_make_signal("ETH/USDT", score=70), _make_position()),
            (_make_signal("SOL/USDT", score=75), _make_position()),
        ]

        approved, rejected = guard.filter_signals(signals, open_positions=[])

        approved_symbols = {s.symbol for s, _ in approved}
        assert "BTC/USDT" in approved_symbols  # highest correlated score
        assert "SOL/USDT" in approved_symbols  # independent
        assert len(rejected) == 1
        assert rejected[0].symbol == "ETH/USDT"


class TestGracefulFailure:
    """Tests for graceful handling of missing data."""

    @patch("risk.correlation.fetch_ohlcv")
    @patch("risk.correlation._build_exchange_map")
    def test_missing_data_does_not_crash(self, mock_exchange_map, mock_fetch):
        """If a symbol's data can't be fetched, it should be skipped — not crash."""
        prices = _uncorrelated_prices()  # only has BTC, EUR, XAU

        def _fetch_with_failure(exchange_id, symbol, timeframe="1d", limit=200):
            if symbol == "UNKNOWN/USDT":
                raise Exception("Exchange error: symbol not found")
            return _mock_fetch(prices)(exchange_id, symbol, timeframe, limit)

        mock_fetch.side_effect = _fetch_with_failure
        mock_exchange_map.return_value = {
            "BTC/USDT": "binance", "UNKNOWN/USDT": "binance",
        }

        guard = CorrelationGuard(max_correlation=0.7, lookback_days=30)
        signals = [
            (_make_signal("BTC/USDT", score=80), _make_position()),
            (_make_signal("UNKNOWN/USDT", score=70), _make_position()),
        ]

        # Should not raise
        approved, rejected = guard.filter_signals(signals, open_positions=[])

        # Both pass — can't compute correlation without data for UNKNOWN
        approved_symbols = {s.symbol for s, _ in approved}
        assert "BTC/USDT" in approved_symbols
        assert "UNKNOWN/USDT" in approved_symbols

    @patch("risk.correlation.fetch_ohlcv")
    def test_build_matrix_with_all_failures(self, mock_fetch):
        """If all fetches fail, return an empty DataFrame."""
        mock_fetch.side_effect = Exception("network error")

        guard = CorrelationGuard(max_correlation=0.7, lookback_days=30)
        matrix = guard.build_correlation_matrix(
            ["BTC/USDT", "ETH/USDT"],
            {"BTC/USDT": "binance", "ETH/USDT": "binance"},
        )

        assert matrix.empty

    @patch("risk.correlation.fetch_ohlcv")
    def test_build_matrix_with_insufficient_data(self, mock_fetch):
        """If fetched data has too few rows, return empty matrix."""
        # Return only 3 rows — below the minimum of 5
        idx = pd.date_range("2024-01-01", periods=3, freq="1D")
        tiny_df = pd.DataFrame(
            {"open": [1, 2, 3], "high": [1, 2, 3], "low": [1, 2, 3],
             "close": [1, 2, 3], "volume": [1, 1, 1]},
            index=idx,
        )
        mock_fetch.return_value = tiny_df

        guard = CorrelationGuard(max_correlation=0.7, lookback_days=30)
        matrix = guard.build_correlation_matrix(
            ["BTC/USDT", "ETH/USDT"],
            {"BTC/USDT": "binance", "ETH/USDT": "binance"},
        )

        assert matrix.empty


class TestCaching:
    """Tests for the correlation matrix caching behaviour."""

    @patch("risk.correlation.fetch_ohlcv")
    @patch("risk.correlation._build_exchange_map")
    def test_cache_prevents_refetch(self, mock_exchange_map, mock_fetch):
        """Once the matrix is cached, a second filter_signals should NOT re-fetch."""
        prices = _uncorrelated_prices()
        mock_fetch.side_effect = _mock_fetch(prices)
        mock_exchange_map.return_value = {
            "BTC/USDT": "binance", "EUR/USD": "kraken", "XAU/USD": "binance",
        }

        guard = CorrelationGuard(max_correlation=0.7, lookback_days=30)

        signals = [
            (_make_signal("BTC/USDT", score=80), _make_position()),
            (_make_signal("EUR/USD", score=75), _make_position()),
        ]
        # First call builds the cache
        guard.filter_signals(signals, open_positions=[])
        first_call_count = mock_fetch.call_count
        assert first_call_count >= 2  # fetched data for at least 2 symbols

        # Second call with same (or subset of) symbols should use cached matrix
        guard.filter_signals(signals, open_positions=[])
        assert mock_fetch.call_count == first_call_count  # no new fetches


class TestReport:
    """Tests for the dashboard report."""

    @patch("risk.correlation.fetch_ohlcv")
    def test_report_contains_symbols(self, mock_fetch):
        prices = _uncorrelated_prices()
        mock_fetch.side_effect = _mock_fetch(prices)

        guard = CorrelationGuard(max_correlation=0.7, lookback_days=30)
        guard.build_correlation_matrix(
            ["BTC/USDT", "EUR/USD"],
            {"BTC/USDT": "binance", "EUR/USD": "kraken"},
        )

        report = guard.get_portfolio_correlation_report()
        assert "BTC" in report
        assert "EUR" in report
        assert "Threshold" in report

    def test_report_empty_when_no_cache(self):
        guard = CorrelationGuard(max_correlation=0.7, lookback_days=30)
        guard._cached_matrix = None
        report = guard.get_portfolio_correlation_report()
        assert "not yet computed" in report


class TestEmptyInputs:
    """Edge cases with empty signal lists."""

    def test_empty_signals_returns_empty(self):
        guard = CorrelationGuard(max_correlation=0.7, lookback_days=30)
        approved, rejected = guard.filter_signals([], [])
        assert approved == []
        assert rejected == []
