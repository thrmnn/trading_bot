"""Tests for journal/logger.py — signal logging and scan summaries."""
import pytest
import os
import tempfile
from unittest.mock import patch
import sys
sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))
from strategy.base import Signal
from risk.manager import PositionSize


def make_signal():
    return Signal(symbol="BTC/USDT", direction="long", strategy="EMA Pullback",
                  entry=50000.0, stop_loss=48000.0, tp1=52000.0, tp2=54000.0, tp3=56000.0,
                  score=80, timeframe="4h", reasoning="test signal")


def make_position():
    return PositionSize(units=0.1, risk_amount=112.5, risk_pct=0.015,
                        leverage_suggested=1.0, approved=True)


class TestLogSignalCreatesFile:
    """Test that log_signal_to_journal creates a journal file."""

    def test_log_signal_creates_file(self, tmp_path):
        signal = make_signal()
        position = make_position()
        with patch("journal.logger.OBSIDIAN_JOURNAL_PATH", str(tmp_path)):
            from journal.logger import log_signal_to_journal
            result = log_signal_to_journal(signal, position)

        assert result is True
        files = list(tmp_path.iterdir())
        assert len(files) == 1
        content = files[0].read_text()
        assert "BTC/USDT" in content


class TestLogSignalAppendsToExisting:
    """Test that log_signal_to_journal appends to existing file."""

    def test_log_signal_appends_to_existing(self, tmp_path):
        signal = make_signal()
        position = make_position()

        with patch("journal.logger.OBSIDIAN_JOURNAL_PATH", str(tmp_path)):
            from journal.logger import log_signal_to_journal
            # Create file with header first
            from datetime import datetime
            now = datetime.now()
            month_file = tmp_path / f"{now.strftime('%Y-%m')}-Trades.md"
            header = f"# Trading Journal — {now.strftime('%B %Y')}\n\n## Signals & Trades\n"
            month_file.write_text(header)

            # Log a signal
            result = log_signal_to_journal(signal, position)

        assert result is True
        content = month_file.read_text()
        # Original header should still be there
        assert "Trading Journal" in content
        # Signal should be appended
        assert "BTC/USDT" in content
        assert "EMA Pullback" in content


class TestLogScanSummaryCreatesTable:
    """Test that log_scan_summary creates a markdown table."""

    def test_log_scan_summary_creates_table(self, tmp_path):
        signal = make_signal()
        position = make_position()

        with patch("journal.logger.OBSIDIAN_JOURNAL_PATH", str(tmp_path)):
            from journal.logger import log_scan_summary
            result = log_scan_summary(15, [(signal, position)])

        assert result is True
        files = list(tmp_path.iterdir())
        assert len(files) == 1
        content = files[0].read_text()
        # Check for markdown table markers
        assert "|" in content
        assert "Symbol" in content
        assert "BTC/USDT" in content


class TestLogScanSummaryEmptySignals:
    """Test that empty signal list produces appropriate message."""

    def test_log_scan_summary_empty_signals(self, tmp_path):
        with patch("journal.logger.OBSIDIAN_JOURNAL_PATH", str(tmp_path)):
            from journal.logger import log_scan_summary
            result = log_scan_summary(15, [])

        assert result is True
        files = list(tmp_path.iterdir())
        assert len(files) == 1
        content = files[0].read_text()
        assert "No setups matching criteria today" in content


class TestLogSignalReturnsTrue:
    """Test that log_signal_to_journal returns True on success."""

    def test_log_signal_returns_true_on_success(self, tmp_path):
        signal = make_signal()
        position = make_position()
        with patch("journal.logger.OBSIDIAN_JOURNAL_PATH", str(tmp_path)):
            from journal.logger import log_signal_to_journal
            result = log_signal_to_journal(signal, position)
        assert result is True


class TestLogSignalReturnsFalseOnError:
    """Test that log_signal_to_journal returns False on error without crashing."""

    def test_log_signal_returns_false_on_error(self):
        signal = make_signal()
        position = make_position()
        with patch("journal.logger.OBSIDIAN_JOURNAL_PATH", "/nonexistent/path/that/does/not/exist"):
            from journal.logger import log_signal_to_journal
            result = log_signal_to_journal(signal, position)
        assert result is False
