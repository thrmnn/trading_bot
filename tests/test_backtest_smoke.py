"""Smoke test for backtest engine — verifies it runs and produces sane output."""
import pytest
import sys, os
sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))


def test_backtest_runs_without_error():
    """Backtest should complete without exception."""
    try:
        from backtest.engine import run_backtest
        trades = run_backtest("BTC/USDT", "binance", timeframe="4h", lookback_days=30, min_score=65)
        assert isinstance(trades, list)
        # Should find at least some signals in 30 days
        print(f"Backtest found {len(trades)} trades in 30 days")
    except ImportError as e:
        pytest.skip(f"Dependency not available: {e}")


def test_backtest_trade_fields():
    """All backtest trades should have valid fields."""
    try:
        from backtest.engine import run_backtest
        trades = run_backtest("BTC/USDT", "binance", timeframe="4h", lookback_days=30, min_score=65)
        for trade in trades:
            assert trade.symbol == "BTC/USDT"
            assert trade.direction in ("long", "short")
            assert trade.outcome in ("tp1", "tp2", "tp3", "sl", "open")
            assert trade.entry > 0
            assert trade.score >= 0
    except ImportError as e:
        pytest.skip(f"Dependency not available: {e}")


def test_backtest_expectancy_not_catastrophic():
    """Sanity check: expectancy should not be worse than -5R total (smoke test only)."""
    try:
        from backtest.engine import run_backtest
        trades = run_backtest("BTC/USDT", "binance", timeframe="4h", lookback_days=30, min_score=65)
        closed = [t for t in trades if t.outcome != "open"]
        if closed:
            total_r = sum(t.pnl_r for t in closed)
            assert total_r > -5.0, f"Catastrophic backtest result: {total_r:.1f}R"
    except ImportError as e:
        pytest.skip(f"Dependency not available: {e}")
