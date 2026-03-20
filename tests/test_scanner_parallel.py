"""Tests for parallel scanner — same results as serial, error handling."""
import pytest
from unittest.mock import patch, MagicMock
import sys
import os

sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))

import pandas as pd
import numpy as np
from strategy.base import Signal
from risk.manager import PositionSize


def _make_signal(symbol, score=75):
    """Helper: create a dummy Signal for testing."""
    return Signal(
        symbol=symbol,
        direction="long",
        strategy="EMA Pullback",
        entry=100.0,
        stop_loss=95.0,
        tp1=105.0,
        tp2=110.0,
        tp3=115.0,
        score=score,
        timeframe="4h",
        reasoning="test signal",
        confluence=3,
    )


def _make_position():
    """Helper: create a dummy PositionSize for testing."""
    return PositionSize(
        units=1.0,
        risk_amount=75.0,
        risk_pct=0.01,
        leverage_suggested=1.0,
        approved=True,
    )


def _make_dummy_df():
    """Helper: create a minimal dummy DataFrame."""
    idx = pd.date_range("2024-01-01", periods=10, freq="4h")
    return pd.DataFrame(
        {
            "open": np.ones(10) * 100,
            "high": np.ones(10) * 105,
            "low": np.ones(10) * 95,
            "close": np.ones(10) * 102,
            "volume": np.ones(10) * 1000,
        },
        index=idx,
    )


# ---------------------------------------------------------------
# Test 1: scan_market uses ThreadPoolExecutor
# ---------------------------------------------------------------
@patch("bot.scanner.get_open_trades", return_value=[])
@patch("bot.scanner.CorrelationGuard")
@patch("bot.scanner.scan_symbol")
def test_scan_market_uses_threadpool(mock_scan_symbol, mock_corr_cls, mock_open_trades):
    """scan_market() should call scan_symbol for each crypto symbol and collect results."""
    from config import WATCHLIST

    # scan_symbol returns one signal per symbol
    def fake_scan(exchange_id, symbol, mtype):
        return [(_make_signal(symbol), _make_position())]

    mock_scan_symbol.side_effect = fake_scan

    # CorrelationGuard.filter_signals passes through signals unchanged
    mock_guard = MagicMock()
    mock_guard.filter_signals.side_effect = lambda signals, open_pos: (signals, [])
    mock_corr_cls.return_value = mock_guard

    from bot.scanner import scan_market

    results = scan_market("crypto")

    # scan_symbol should have been called once for each crypto symbol
    crypto_symbols = WATCHLIST["crypto"]["symbols"]
    assert mock_scan_symbol.call_count == len(crypto_symbols)

    called_symbols = {call.args[1] for call in mock_scan_symbol.call_args_list}
    assert called_symbols == set(crypto_symbols)

    # Should collect one result per symbol
    assert len(results) == len(crypto_symbols)


# ---------------------------------------------------------------
# Test 2: scan_market handles per-symbol errors gracefully
# ---------------------------------------------------------------
@patch("bot.scanner.get_open_trades", return_value=[])
@patch("bot.scanner.CorrelationGuard")
@patch("bot.scanner.scan_symbol")
def test_scan_market_handles_symbol_error(mock_scan_symbol, mock_corr_cls, mock_open_trades):
    """If scan_symbol raises for one symbol, other symbols still produce results."""
    from config import WATCHLIST

    crypto_symbols = WATCHLIST["crypto"]["symbols"]
    failing_symbol = crypto_symbols[0]

    def fake_scan(exchange_id, symbol, mtype):
        if symbol == failing_symbol:
            raise RuntimeError(f"API error for {symbol}")
        return [(_make_signal(symbol), _make_position())]

    mock_scan_symbol.side_effect = fake_scan

    mock_guard = MagicMock()
    mock_guard.filter_signals.side_effect = lambda signals, open_pos: (signals, [])
    mock_corr_cls.return_value = mock_guard

    from bot.scanner import scan_market

    results = scan_market("crypto")

    # All symbols except the failing one should have produced results
    assert len(results) == len(crypto_symbols) - 1

    result_symbols = {sig.symbol for sig, _ in results}
    assert failing_symbol not in result_symbols


# ---------------------------------------------------------------
# Test 3: fetch_multiple runs in parallel
# ---------------------------------------------------------------
@patch("data.fetcher.fetch_ohlcv")
def test_fetch_multiple_parallel(mock_fetch):
    """fetch_multiple should return results for all symbols."""
    dummy_df = _make_dummy_df()
    mock_fetch.return_value = dummy_df

    from data.fetcher import fetch_multiple

    symbols = ["BTC/USDT", "ETH/USDT", "SOL/USDT"]
    results = fetch_multiple("binance", symbols)

    assert set(results.keys()) == set(symbols)
    assert mock_fetch.call_count == len(symbols)
    for sym in symbols:
        assert results[sym] is not None
        assert len(results[sym]) == len(dummy_df)


# ---------------------------------------------------------------
# Test 4: fetch_multi_tf runs in parallel
# ---------------------------------------------------------------
@patch("data.fetcher.fetch_ohlcv")
def test_fetch_multi_tf_parallel(mock_fetch):
    """fetch_multi_tf should return results for all timeframes."""
    dummy_df = _make_dummy_df()
    mock_fetch.return_value = dummy_df

    from data.fetcher import fetch_multi_tf

    timeframes = ["1h", "4h", "1d"]
    results = fetch_multi_tf("binance", "BTC/USDT", timeframes)

    assert set(results.keys()) == set(timeframes)
    assert mock_fetch.call_count == len(timeframes)
    for tf in timeframes:
        assert results[tf] is not None
        assert len(results[tf]) == len(dummy_df)


# ---------------------------------------------------------------
# Test 5: parallel scan results match serial (correctness test)
# ---------------------------------------------------------------
@patch("bot.scanner.get_open_trades", return_value=[])
@patch("bot.scanner.CorrelationGuard")
@patch("bot.scanner.scan_symbol")
def test_scan_results_match_serial(mock_scan_symbol, mock_corr_cls, mock_open_trades):
    """Parallel results, when sorted, must match the deterministic serial expectation."""
    from config import WATCHLIST

    crypto_symbols = WATCHLIST["crypto"]["symbols"]

    # Deterministic results based on symbol name — score is hash-derived
    def fake_scan(exchange_id, symbol, mtype):
        score = 60 + (hash(symbol) % 30)  # deterministic score per symbol
        return [(_make_signal(symbol, score=score), _make_position())]

    mock_scan_symbol.side_effect = fake_scan

    mock_guard = MagicMock()
    mock_guard.filter_signals.side_effect = lambda signals, open_pos: (signals, [])
    mock_corr_cls.return_value = mock_guard

    from bot.scanner import scan_market

    # Run the parallel scan
    results = scan_market("crypto")

    # Build the expected serial results
    expected = []
    for sym in crypto_symbols:
        score = 60 + (hash(sym) % 30)
        expected.append((_make_signal(sym, score=score), _make_position()))
    expected.sort(key=lambda x: x[0].score, reverse=True)

    # Compare: same length, same set of (symbol, score) pairs
    assert len(results) == len(expected)

    result_pairs = sorted([(sig.symbol, sig.score) for sig, _ in results])
    expected_pairs = sorted([(sig.symbol, sig.score) for sig, _ in expected])
    assert result_pairs == expected_pairs

    # Verify score-descending ordering is maintained
    result_scores = [sig.score for sig, _ in results]
    assert result_scores == sorted(result_scores, reverse=True)
