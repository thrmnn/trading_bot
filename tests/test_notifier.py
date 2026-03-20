"""Tests for bot/notifier.py — alert dispatch and deduplication."""
import pytest
import os
import json
import tempfile
from datetime import datetime, timedelta
from unittest.mock import patch, MagicMock

from bot.notifier import send_alert, send_scan_summary, _is_duplicate_alert, _record_alert
from strategy.base import Signal
from risk.manager import PositionSize


@pytest.fixture(autouse=True)
def temp_alert_state(tmp_path):
    temp_file = str(tmp_path / "alert_state.json")
    with patch('bot.notifier.ALERT_STATE_FILE', temp_file):
        yield temp_file


def make_signal():
    return Signal(symbol="BTC/USDT", direction="long", strategy="EMA Pullback",
                  entry=50000.0, stop_loss=48000.0, tp1=52000.0, tp2=54000.0, tp3=56000.0,
                  score=80, timeframe="4h", reasoning="test reasoning", confluence=3)


def make_position():
    return PositionSize(units=0.1, risk_amount=112.5, risk_pct=0.015,
                        leverage_suggested=1.0, approved=True)


class TestSendAlert:
    def test_send_alert_calls_notification(self):
        """Mock subprocess.run, call send_alert(), verify called."""
        signal = make_signal()
        position = make_position()

        mock_result = MagicMock()
        mock_result.returncode = 0
        mock_result.stderr = ""

        with patch('bot.notifier.subprocess.run', return_value=mock_result) as mock_run, \
             patch('risk.drawdown.DrawdownGuard') as mock_guard_cls:
            mock_guard = MagicMock()
            mock_guard.sizing_multiplier.return_value = 1.0
            mock_guard.is_halted.return_value = (False, "")
            mock_guard_cls.return_value = mock_guard

            result = send_alert(signal, position)
            assert result is True
            mock_run.assert_called_once()
            # Verify openclaw was called
            call_args = mock_run.call_args
            assert call_args[0][0][0] == "openclaw"

    def test_alert_message_format(self):
        """Mock subprocess.run, call send_alert(), verify message contains symbol, entry, SL, TP."""
        signal = make_signal()
        position = make_position()

        mock_result = MagicMock()
        mock_result.returncode = 0
        mock_result.stderr = ""

        with patch('bot.notifier.subprocess.run', return_value=mock_result) as mock_run, \
             patch('risk.drawdown.DrawdownGuard') as mock_guard_cls:
            mock_guard = MagicMock()
            mock_guard.sizing_multiplier.return_value = 1.0
            mock_guard.is_halted.return_value = (False, "")
            mock_guard_cls.return_value = mock_guard

            send_alert(signal, position)

            call_args = mock_run.call_args
            # The message is passed as --text argument
            cmd_list = call_args[0][0]
            text_idx = cmd_list.index("--text")
            message = cmd_list[text_idx + 1]

            assert "BTC/USDT" in message
            assert "50,000" in message  # entry
            assert "48,000" in message  # SL
            assert "52,000" in message  # TP1
            assert "54,000" in message  # TP2
            assert "56,000" in message  # TP3


class TestDuplicateAlert:
    def test_duplicate_alert_suppressed(self):
        """Call _record_alert(), then verify _is_duplicate_alert() returns True."""
        _record_alert("BTC/USDT")
        assert _is_duplicate_alert("BTC/USDT") is True

    def test_non_duplicate_allowed(self):
        """Verify _is_duplicate_alert() returns False for never-alerted symbol."""
        assert _is_duplicate_alert("ETH/USDT") is False


class TestScanSummary:
    def test_send_scan_summary_zero_signals(self):
        """Mock subprocess.run, call with 0 signals."""
        mock_result = MagicMock()
        mock_result.returncode = 0

        with patch('bot.notifier.subprocess.run', return_value=mock_result) as mock_run:
            result = send_scan_summary(total_scanned=50, signals_found=0)
            assert result is True
            call_args = mock_run.call_args
            cmd_list = call_args[0][0]
            text_idx = cmd_list.index("--text")
            message = cmd_list[text_idx + 1]
            assert "no setups found" in message.lower()
            assert "50" in message

    def test_send_scan_summary_with_signals(self):
        """Mock subprocess.run, call with >0 signals."""
        mock_result = MagicMock()
        mock_result.returncode = 0

        with patch('bot.notifier.subprocess.run', return_value=mock_result) as mock_run:
            result = send_scan_summary(total_scanned=50, signals_found=3)
            assert result is True
            call_args = mock_run.call_args
            cmd_list = call_args[0][0]
            text_idx = cmd_list.index("--text")
            message = cmd_list[text_idx + 1]
            assert "3" in message
            assert "setup(s) found" in message.lower() or "setup" in message.lower()
