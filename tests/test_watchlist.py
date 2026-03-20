"""Tests for bot/watchlist.py — Obsidian watchlist update."""
import pytest
import os
import tempfile
from unittest.mock import patch

from bot.watchlist import update_obsidian_watchlist
from strategy.base import Signal
from risk.manager import PositionSize


def make_signal(symbol="BTC/USDT"):
    return Signal(symbol=symbol, direction="long", strategy="EMA Pullback",
                  entry=50000.0, stop_loss=48000.0, tp1=52000.0, tp2=54000.0, tp3=56000.0,
                  score=80, timeframe="4h", reasoning="test")


def make_position(approved=True):
    return PositionSize(units=0.1, risk_amount=112.5, risk_pct=0.015,
                        leverage_suggested=1.0, approved=approved)


class TestUpdateCreatesFile:
    def test_update_creates_file(self, tmp_path):
        """Patch WATCHLIST_PATH to a temp file, call with empty signals, verify file created."""
        temp_file = str(tmp_path / "watchlist.md")
        with patch('bot.watchlist.WATCHLIST_PATH', temp_file):
            update_obsidian_watchlist([])
        assert os.path.exists(temp_file)


class TestUpdateWithSignals:
    def test_update_with_signals(self, tmp_path):
        """Create mock signals, call update, verify file contains signal table rows."""
        temp_file = str(tmp_path / "watchlist.md")
        signal1 = make_signal("BTC/USDT")
        position1 = make_position()
        signal2 = make_signal("ETH/USDT")
        position2 = make_position()

        with patch('bot.watchlist.WATCHLIST_PATH', temp_file):
            update_obsidian_watchlist([(signal1, position1), (signal2, position2)])

        with open(temp_file) as f:
            content = f.read()

        assert "BTC/USDT" in content
        assert "ETH/USDT" in content
        assert "EMA Pullback" in content
        assert "50,000" in content  # entry price
        assert "| Ticker |" in content  # table header


class TestUpdateReturnValue:
    def test_update_returns_true_on_success(self, tmp_path):
        """Verify returns True."""
        temp_file = str(tmp_path / "watchlist.md")
        with patch('bot.watchlist.WATCHLIST_PATH', temp_file):
            result = update_obsidian_watchlist([])
        assert result is True

    def test_update_returns_false_on_error(self):
        """Patch path to invalid location, verify returns False."""
        with patch('bot.watchlist.WATCHLIST_PATH', "/nonexistent/deeply/nested/dir/watchlist.md"):
            result = update_obsidian_watchlist([])
        assert result is False


class TestNoSignalsMessage:
    def test_no_signals_message(self, tmp_path):
        """Call with empty signals, verify 'No setups found' in output."""
        temp_file = str(tmp_path / "watchlist.md")
        with patch('bot.watchlist.WATCHLIST_PATH', temp_file):
            update_obsidian_watchlist([])

        with open(temp_file) as f:
            content = f.read()

        assert "No setups found" in content
