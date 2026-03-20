"""Tests for bot/scanner.py — scanning, scoring, HTF filter."""
import pytest
from unittest.mock import patch, MagicMock
import pandas as pd
import numpy as np
import sys, os
sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))
from tests.helpers import make_trending_df

from strategy.base import Signal
from risk.manager import PositionSize


def _make_indicator_df(n=250):
    """Create a DataFrame with all indicator columns needed by scanner."""
    df = make_trending_df(n)
    latest_close = df["close"].iloc[-1]
    df["ema_20"] = df["close"].ewm(span=20, adjust=False).mean()
    df["ema_50"] = df["close"].ewm(span=50, adjust=False).mean()
    df["ema_200"] = df["close"].ewm(span=200, adjust=False).mean()
    df["rsi"] = 50.0
    df["atr"] = 2.0
    df["bb_upper"] = df["close"] + 4
    df["bb_mid"] = df["close"]
    df["bb_lower"] = df["close"] - 4
    df["bb_width"] = 0.05
    df["volume_ma"] = df["volume"].rolling(20).mean()
    df["volume_ratio"] = df["volume"] / df["volume_ma"]
    df["atr_ma"] = 2.0
    df["atr_ratio"] = 1.0
    df["ema_20_slope"] = 0.5
    df["ema_50_slope"] = 0.3
    return df


def _make_signal(symbol="BTC/USDT", direction="long", score=80, strategy="EMA Pullback"):
    """Create a test Signal object."""
    if direction == "long":
        return Signal(
            symbol=symbol, direction=direction, strategy=strategy,
            entry=50000.0, stop_loss=48000.0,
            tp1=52000.0, tp2=56000.0, tp3=60000.0,
            score=score, timeframe="4h",
            reasoning="Test signal", confluence=3,
        )
    else:
        return Signal(
            symbol=symbol, direction=direction, strategy=strategy,
            entry=50000.0, stop_loss=52000.0,
            tp1=48000.0, tp2=44000.0, tp3=40000.0,
            score=score, timeframe="4h",
            reasoning="Test signal", confluence=3,
        )


class TestScanSymbol:
    """Tests for scan_symbol function."""

    @patch("bot.scanner._strategy_tracker")
    @patch("bot.scanner.daily_bias")
    @patch("bot.scanner.add_all_indicators")
    @patch("bot.scanner.fetch_ohlcv")
    def test_scan_symbol_returns_list_of_tuples(
        self, mock_fetch, mock_indicators, mock_bias, mock_tracker
    ):
        """scan_symbol should return a list; each item is (Signal, PositionSize)."""
        df = _make_indicator_df(250)
        mock_fetch.return_value = df
        mock_indicators.return_value = df
        mock_bias.return_value = "neutral"
        mock_tracker.get_adjusted_min_score.return_value = 65

        from bot.scanner import scan_symbol
        result = scan_symbol("binance", "BTC/USDT", "crypto")

        assert isinstance(result, list)
        for item in result:
            assert isinstance(item, tuple)
            assert len(item) == 2
            assert isinstance(item[0], Signal)
            assert isinstance(item[1], PositionSize)

    @patch("bot.scanner._strategy_tracker")
    @patch("bot.scanner.daily_bias")
    @patch("bot.scanner.add_all_indicators")
    @patch("bot.scanner.fetch_ohlcv")
    @patch("bot.scanner.STRATEGIES")
    def test_scan_symbol_with_mock_strategy(
        self, mock_strategies, mock_fetch, mock_indicators, mock_bias, mock_tracker
    ):
        """When a strategy returns a high-score signal, scan_symbol returns it."""
        df = _make_indicator_df(250)
        mock_fetch.return_value = df
        mock_indicators.return_value = df
        mock_bias.return_value = "bullish"
        mock_tracker.get_adjusted_min_score.return_value = 65

        mock_signal = _make_signal(score=80, direction="long")

        mock_strategy = MagicMock()
        mock_strategy.scan.return_value = mock_signal
        mock_strategies.__iter__ = MagicMock(return_value=iter([mock_strategy]))

        from bot.scanner import scan_symbol
        result = scan_symbol("binance", "BTC/USDT", "crypto")

        assert len(result) >= 1
        sig, pos = result[0]
        assert sig.score == 80
        assert sig.direction == "long"
        assert pos.approved is True

    @patch("bot.scanner._strategy_tracker")
    @patch("bot.scanner.daily_bias")
    @patch("bot.scanner.add_all_indicators")
    @patch("bot.scanner.fetch_ohlcv")
    @patch("bot.scanner.STRATEGIES")
    def test_htf_filter_blocks_long_on_bearish_bias(
        self, mock_strategies, mock_fetch, mock_indicators, mock_bias, mock_tracker
    ):
        """A long signal should be filtered out when daily bias is bearish."""
        df = _make_indicator_df(250)
        mock_fetch.return_value = df
        mock_indicators.return_value = df
        mock_bias.return_value = "bearish"
        mock_tracker.get_adjusted_min_score.return_value = 65

        mock_signal = _make_signal(score=85, direction="long")
        mock_strategy = MagicMock()
        mock_strategy.scan.return_value = mock_signal
        mock_strategies.__iter__ = MagicMock(return_value=iter([mock_strategy]))

        from bot.scanner import scan_symbol
        result = scan_symbol("binance", "BTC/USDT", "crypto")

        assert len(result) == 0

    @patch("bot.scanner._strategy_tracker")
    @patch("bot.scanner.daily_bias")
    @patch("bot.scanner.add_all_indicators")
    @patch("bot.scanner.fetch_ohlcv")
    @patch("bot.scanner.STRATEGIES")
    def test_htf_filter_allows_long_on_bullish_bias(
        self, mock_strategies, mock_fetch, mock_indicators, mock_bias, mock_tracker
    ):
        """A long signal should pass through when daily bias is bullish."""
        df = _make_indicator_df(250)
        mock_fetch.return_value = df
        mock_indicators.return_value = df
        mock_bias.return_value = "bullish"
        mock_tracker.get_adjusted_min_score.return_value = 65

        mock_signal = _make_signal(score=85, direction="long")
        mock_strategy = MagicMock()
        mock_strategy.scan.return_value = mock_signal
        mock_strategies.__iter__ = MagicMock(return_value=iter([mock_strategy]))

        from bot.scanner import scan_symbol
        result = scan_symbol("binance", "BTC/USDT", "crypto")

        assert len(result) >= 1
        sig, _pos = result[0]
        assert sig.direction == "long"
        assert sig.score == 85


class TestScanMarket:
    """Tests for scan_market function."""

    @patch("bot.scanner.get_open_trades")
    @patch("bot.scanner.CorrelationGuard")
    @patch("bot.scanner.scan_symbol")
    def test_scan_market_end_to_end(
        self, mock_scan_symbol, mock_corr_class, mock_open_trades
    ):
        """scan_market collects results from scan_symbol, filters, and sorts."""
        sig1 = _make_signal(symbol="BTC/USDT", score=85)
        sig2 = _make_signal(symbol="ETH/USDT", score=75)
        pos = PositionSize(
            units=0.1, risk_amount=112.5, risk_pct=0.015,
            leverage_suggested=1.0, approved=True,
        )

        # scan_symbol returns one result for any symbol that matches
        def side_effect(exchange_id, symbol, market_type):
            if symbol == "BTC/USDT":
                return [(sig1, pos)]
            elif symbol == "ETH/USDT":
                return [(sig2, pos)]
            return []

        mock_scan_symbol.side_effect = side_effect
        mock_open_trades.return_value = []

        # CorrelationGuard passes everything through
        mock_guard = MagicMock()
        mock_guard.filter_signals.return_value = (
            [(sig1, pos), (sig2, pos)],
            [],
        )
        mock_corr_class.return_value = mock_guard

        from bot.scanner import scan_market
        result = scan_market("crypto")

        assert len(result) == 2
        # Sorted by score descending
        assert result[0][0].score >= result[1][0].score


class TestScoreConfluence:
    """Tests for score_confluence function."""

    def test_score_confluence_range(self):
        """score_confluence should always return 0-4."""
        from bot.scanner import score_confluence

        signal_long = _make_signal(direction="long")
        signal_short = _make_signal(direction="short")

        configs = [
            # (rsi, volume_ratio, close_near_ema, bias, direction)
            (30, 1.5, True, "bullish", signal_long),
            (70, 0.5, False, "bearish", signal_short),
            (50, 1.0, False, "neutral", signal_long),
            (80, 2.0, True, "bullish", signal_short),
        ]

        for rsi, vol_ratio, near_ema, bias, signal in configs:
            df = _make_indicator_df(50)
            df.loc[df.index[-1], "rsi"] = rsi
            df.loc[df.index[-1], "volume_ratio"] = vol_ratio
            if near_ema:
                price = df["close"].iloc[-1]
                df.loc[df.index[-1], "ema_20"] = price * 1.001
            else:
                price = df["close"].iloc[-1]
                df.loc[df.index[-1], "ema_20"] = price * 1.05
                df.loc[df.index[-1], "ema_50"] = price * 1.05

            result = score_confluence(signal, df, bias)
            assert 0 <= result <= 4, f"Confluence {result} out of range for config rsi={rsi}, vol={vol_ratio}"

    def test_score_confluence_max(self):
        """All factors aligned should give confluence = 4."""
        from bot.scanner import score_confluence

        signal = _make_signal(direction="long")
        df = _make_indicator_df(50)
        price = df["close"].iloc[-1]
        # HTF alignment: bullish + long
        # RSI zone: < 55 for long
        df.loc[df.index[-1], "rsi"] = 40
        # Volume: ratio >= 1.0
        df.loc[df.index[-1], "volume_ratio"] = 1.5
        # Near EMA: within 0.5%
        df.loc[df.index[-1], "ema_20"] = price * 1.001

        result = score_confluence(signal, df, "bullish")
        assert result == 4

    def test_score_confluence_min(self):
        """No factors aligned should give confluence = 0."""
        from bot.scanner import score_confluence

        signal = _make_signal(direction="long")
        df = _make_indicator_df(50)
        price = df["close"].iloc[-1]
        # HTF: bearish + long = no match
        # RSI: 70 > 55 for long = no match
        df.loc[df.index[-1], "rsi"] = 70
        # Volume: ratio < 1.0 = no match
        df.loc[df.index[-1], "volume_ratio"] = 0.5
        # Far from EMAs
        df.loc[df.index[-1], "ema_20"] = price * 1.05
        df.loc[df.index[-1], "ema_50"] = price * 1.05

        result = score_confluence(signal, df, "bearish")
        assert result == 0
