"""Tests for backtest/engine.py — signal evaluation, equity tracking."""
import pytest
from unittest.mock import patch, MagicMock
import pandas as pd
import numpy as np
import sys, os
sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))
from tests.helpers import make_trending_df
from backtest.engine import BacktestTrade, _evaluate_signal, run_backtest
from data.indicators import add_all_indicators
from strategy.base import Signal


def make_signal(direction="long", entry=100.0, sl=95.0, tp1=106.0, tp2=112.0, tp3=118.0, score=75):
    return Signal(symbol="BTC/USDT", direction=direction, strategy="EMA Pullback",
                  entry=entry, stop_loss=sl, tp1=tp1, tp2=tp2, tp3=tp3,
                  score=score, timeframe="4h", reasoning="test")


def make_future_candles(n=50, base=100, drift=0.002):
    """Create a DataFrame that simulates future price action."""
    np.random.seed(42)
    closes = [base]
    for _ in range(n - 1):
        closes.append(closes[-1] * (1 + drift + np.random.normal(0, 0.01)))
    closes = np.array(closes)
    highs = closes * (1 + abs(np.random.normal(0, 0.005, n)))
    lows = closes * (1 - abs(np.random.normal(0, 0.005, n)))
    idx = pd.date_range("2024-06-01", periods=n, freq="4h")
    return pd.DataFrame({
        "open": np.roll(closes, 1), "high": highs, "low": lows,
        "close": closes, "volume": np.random.uniform(1000, 5000, n),
        "atr": np.full(n, 2.5),  # fixed ATR for predictability
    }, index=idx)


class TestEvaluateSignalTP1Hit:
    """Test that TP1 is hit when high reaches tp1 but not tp2."""

    def test_evaluate_signal_tp1_hit(self):
        signal = make_signal(direction="long", entry=100.0, sl=95.0,
                             tp1=106.0, tp2=112.0, tp3=118.0)
        # Create candles where high reaches 106 but not 112, then
        # price drops back to breakeven (entry=100) so the loop exits.
        n = 50
        closes = np.zeros(n)
        highs = np.zeros(n)
        lows = np.zeros(n)

        # Phase 1: climb to TP1 (candles 0-10)
        for i in range(11):
            closes[i] = 100.0 + i * 0.7
            highs[i] = closes[i] + 0.5
            lows[i] = closes[i] - 0.3

        # Candle 10 high reaches TP1 (106)
        highs[10] = 107.0

        # Phase 2: drift back down, eventually hitting breakeven (candles 11-30)
        for i in range(11, 31):
            closes[i] = 106.0 - (i - 11) * 0.4
            highs[i] = closes[i] + 0.3
            lows[i] = closes[i] - 0.5

        # Candle 25: low dips to breakeven entry (100.0) — triggers exit
        # closes[25] = 106 - 14*0.4 = 100.4, low = 99.9
        # This will hit breakeven SL at 100, ending the trade

        # Phase 3: fill remaining candles (shouldn't be reached)
        for i in range(31, n):
            closes[i] = 98.0
            highs[i] = 99.0
            lows[i] = 97.0

        idx = pd.date_range("2024-06-01", periods=n, freq="4h")
        future = pd.DataFrame({
            "open": closes, "high": highs, "low": lows,
            "close": closes, "volume": np.full(n, 1000.0),
            "atr": np.full(n, 2.5),
        }, index=idx)

        trade = _evaluate_signal(signal, future, 0, "2024-06-01")
        # TP1 was hit and partial profit was banked, then breakeven stop triggered
        assert trade.outcome in ("tp1", "sl")
        assert trade.pnl_r > 0


class TestEvaluateSignalSLHit:
    """Test that SL is hit when low drops to stop loss."""

    def test_evaluate_signal_sl_hit(self):
        signal = make_signal(direction="long", entry=100.0, sl=95.0,
                             tp1=106.0, tp2=112.0, tp3=118.0)
        # Create candles where low drops to 95 before TP1 is hit
        n = 50
        closes = np.linspace(100, 98, n)
        highs = closes + 1.0  # never reaches 106
        lows = closes - 1.0
        # Make an early candle hit SL
        lows[3] = 94.0  # hits SL (95)
        idx = pd.date_range("2024-06-01", periods=n, freq="4h")
        future = pd.DataFrame({
            "open": closes, "high": highs, "low": lows,
            "close": closes, "volume": np.full(n, 1000.0),
            "atr": np.full(n, 2.5),
        }, index=idx)

        trade = _evaluate_signal(signal, future, 0, "2024-06-01")
        assert trade.outcome == "sl"
        assert trade.pnl_r < 0


class TestEvaluateSignalTP3FullExit:
    """Test that TP3 is hit when all 3 TPs are reached progressively."""

    def test_evaluate_signal_tp3_full_exit(self):
        signal = make_signal(direction="long", entry=100.0, sl=95.0,
                             tp1=106.0, tp2=112.0, tp3=118.0)
        # Create candles that progressively hit all 3 TPs
        n = 50
        closes = np.linspace(100, 120, n)
        highs = closes + 2.0
        lows = closes - 1.0
        # Ensure lows never hit SL or breakeven prematurely
        lows = np.maximum(lows, 98.0)
        idx = pd.date_range("2024-06-01", periods=n, freq="4h")
        future = pd.DataFrame({
            "open": closes, "high": highs, "low": lows,
            "close": closes, "volume": np.full(n, 1000.0),
            "atr": np.full(n, 2.5),
        }, index=idx)

        trade = _evaluate_signal(signal, future, 0, "2024-06-01")
        assert trade.outcome == "tp3"
        assert trade.pnl_r > 0


class TestEvaluateSignalOpenNoExit:
    """Test that outcome is 'open' when no level is hit."""

    def test_evaluate_signal_open_no_exit(self):
        signal = make_signal(direction="long", entry=100.0, sl=95.0,
                             tp1=106.0, tp2=112.0, tp3=118.0)
        # Create flat candles that don't hit any level
        n = 50
        closes = np.full(n, 101.0)
        highs = np.full(n, 102.0)  # never reaches 106
        lows = np.full(n, 99.5)    # never reaches 95
        idx = pd.date_range("2024-06-01", periods=n, freq="4h")
        future = pd.DataFrame({
            "open": closes, "high": highs, "low": lows,
            "close": closes, "volume": np.full(n, 1000.0),
            "atr": np.full(n, 2.5),
        }, index=idx)

        trade = _evaluate_signal(signal, future, 0, "2024-06-01")
        assert trade.outcome == "open"


class TestEvaluateSignalTrailingStop:
    """Test trailing stop behavior after TP1 and TP2 hits."""

    def test_evaluate_signal_trailing_stop(self):
        signal = make_signal(direction="long", entry=100.0, sl=95.0,
                             tp1=106.0, tp2=112.0, tp3=118.0)
        # Build candles: hit TP1 at candle 5, TP2 at candle 15, then go up,
        # then reverse down (should trigger trailing stop, not TP3)
        n = 50
        closes = np.zeros(n)
        highs = np.zeros(n)
        lows = np.zeros(n)

        # Phase 1: climb to TP1 (candles 0-5)
        for i in range(6):
            closes[i] = 100.0 + i * 1.5
            highs[i] = closes[i] + 1.0
            lows[i] = closes[i] - 0.5

        # Phase 2: climb to TP2 (candles 6-15)
        for i in range(6, 16):
            closes[i] = 109.0 + (i - 6) * 0.5
            highs[i] = closes[i] + 1.0
            lows[i] = closes[i] - 0.5

        # Phase 3: go up a bit more (candles 16-20)
        for i in range(16, 21):
            closes[i] = 114.0 + (i - 16) * 0.3
            highs[i] = closes[i] + 0.5
            lows[i] = closes[i] - 0.5

        # Phase 4: sharp reversal (candles 21+) — should trigger trailing stop
        for i in range(21, n):
            closes[i] = 115.5 - (i - 21) * 2.0
            highs[i] = closes[i] + 0.5
            lows[i] = closes[i] - 1.0

        idx = pd.date_range("2024-06-01", periods=n, freq="4h")
        future = pd.DataFrame({
            "open": closes, "high": highs, "low": lows,
            "close": closes, "volume": np.full(n, 1000.0),
            "atr": np.full(n, 2.5),
        }, index=idx)

        trade = _evaluate_signal(signal, future, 0, "2024-06-01")
        # After TP2 hit, trailing stop is active. Reversal should stop out.
        # Outcome should be "sl" (trailing stop hit after breakeven) or "tp2" (if trailed out at breakeven)
        # The key is that it doesn't hit TP3 (118) since max high is ~116
        assert trade.outcome in ("sl", "tp2")
        # After TP1+TP2 partial exits, pnl_r should be positive
        assert trade.pnl_r > 0


class TestRunBacktestWithMockData:
    """Test run_backtest with mocked fetch_ohlcv."""

    @patch("backtest.engine.fetch_ohlcv")
    def test_run_backtest_with_mock_data(self, mock_fetch):
        # Create a large trending DataFrame (500 candles)
        df = make_trending_df(500, "up")
        df = add_all_indicators(df)
        mock_fetch.return_value = df

        trades = run_backtest(
            symbol="BTC/USDT",
            exchange_id="binance",
            timeframe="4h",
            lookback_days=180,
            min_score=60,
        )

        assert isinstance(trades, list)
        for trade in trades:
            assert isinstance(trade, BacktestTrade)
            assert trade.symbol == "BTC/USDT"
            assert trade.outcome in ("tp1", "tp2", "tp3", "sl", "open")
            assert isinstance(trade.pnl_r, float)
            assert trade.candles_held >= 0
            assert trade.equity_after > 0
