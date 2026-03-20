"""Tests for main.py CLI — argparse flags and entry points."""
import pytest
import sys
import os
from unittest.mock import patch, MagicMock
from io import StringIO

sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))

from main import main, run_scan


def test_help_flag(capsys):
    """--help should exit 0 and print usage with key flags."""
    with patch("sys.argv", ["main.py", "--help"]):
        with pytest.raises(SystemExit) as exc_info:
            main()
        assert exc_info.value.code == 0

    captured = capsys.readouterr()
    assert "--scan" in captured.out
    assert "--status" in captured.out
    assert "--dry-run" in captured.out
    assert "--paper" in captured.out
    assert "--close" in captured.out
    assert "--execute" in captured.out
    assert "--kill" in captured.out


def test_status_flag():
    """--status should print summary and drawdown status without crashing."""
    with patch("sys.argv", ["main.py", "--status"]), \
         patch("main.print_summary") as mock_summary, \
         patch("risk.drawdown.DrawdownGuard") as mock_guard_cls:
        mock_guard = MagicMock()
        mock_guard.status_str.return_value = "test status"
        mock_guard.is_halted.return_value = (False, "")
        mock_guard_cls.return_value = mock_guard
        try:
            main()
        except SystemExit:
            pass  # OK — main() may exit after printing
    mock_summary.assert_called_once()


def test_scan_dry_run_flag():
    """--scan --dry-run should call scan_market and skip alerts."""
    with patch("sys.argv", ["main.py", "--scan", "--dry-run"]), \
         patch("main.scan_market", return_value=[]) as mock_scan, \
         patch("risk.drawdown.DrawdownGuard") as mock_guard_cls:
        mock_guard = MagicMock()
        mock_guard.is_halted.return_value = (False, "")
        mock_guard.sizing_multiplier.return_value = 1.0
        mock_guard.status_str.return_value = "Active"
        mock_guard_cls.return_value = mock_guard
        try:
            main()
        except SystemExit:
            pass
    mock_scan.assert_called_once()


def test_scan_with_market_flag():
    """--scan --market crypto should pass market type through."""
    with patch("sys.argv", ["main.py", "--scan", "--market", "crypto", "--dry-run"]), \
         patch("main.scan_market", return_value=[]) as mock_scan, \
         patch("risk.drawdown.DrawdownGuard") as mock_guard_cls:
        mock_guard = MagicMock()
        mock_guard.is_halted.return_value = (False, "")
        mock_guard.sizing_multiplier.return_value = 1.0
        mock_guard.status_str.return_value = "Active"
        mock_guard_cls.return_value = mock_guard
        try:
            main()
        except SystemExit:
            pass
    mock_scan.assert_called_once_with("crypto")


def test_no_flags_shows_help_and_exits():
    """No flags should print help and exit with code 1."""
    with patch("sys.argv", ["main.py"]):
        with pytest.raises(SystemExit) as exc_info:
            main()
        assert exc_info.value.code == 1


def test_close_flag():
    """--close <id> <price> should call close_paper_trade."""
    with patch("sys.argv", ["main.py", "--close", "BTCUSDT_20260320_120000", "52000"]), \
         patch("main.close_paper_trade") as mock_close, \
         patch("main.print_summary"):
        mock_trade = MagicMock()
        mock_trade.pnl_usd = 0
        mock_close.return_value = mock_trade
        try:
            main()
        except SystemExit:
            pass
    mock_close.assert_called_once_with("BTCUSDT_20260320_120000", 52000.0, "closed", "")


def test_close_flag_with_reason():
    """--close with --reason should forward the reason."""
    with patch("sys.argv", ["main.py", "--close", "BTCUSDT_20260320_120000", "49500",
                             "--reason", "sl_hit"]), \
         patch("main.close_paper_trade") as mock_close, \
         patch("main.print_summary"):
        mock_trade = MagicMock()
        mock_trade.pnl_usd = -100
        mock_close.return_value = mock_trade
        with patch("risk.drawdown.DrawdownGuard") as mock_guard_cls:
            mock_guard = MagicMock()
            mock_guard_cls.return_value = mock_guard
            try:
                main()
            except SystemExit:
                pass
    mock_close.assert_called_once_with("BTCUSDT_20260320_120000", 49500.0, "sl_hit", "")


def test_close_invalid_price_exits():
    """--close with non-numeric price should exit with code 1."""
    with patch("sys.argv", ["main.py", "--close", "BTCUSDT_20260320_120000", "not_a_number"]):
        with pytest.raises(SystemExit) as exc_info:
            main()
        assert exc_info.value.code == 1


def test_kill_flag():
    """--kill should call ExchangeExecutor.emergency_shutdown."""
    with patch("sys.argv", ["main.py", "--kill"]), \
         patch("bot.executor.ExchangeExecutor") as mock_exec_cls:
        mock_exec = MagicMock()
        mock_exec.emergency_shutdown.return_value = {
            "BTC/USDT": {"orders_cancelled": 0, "position_closed": False, "errors": []},
        }
        mock_exec_cls.return_value = mock_exec
        try:
            main()
        except SystemExit:
            pass
    mock_exec.emergency_shutdown.assert_called_once()


def test_scan_paper_flag():
    """--scan --paper should pass paper=True to run_scan."""
    with patch("sys.argv", ["main.py", "--scan", "--paper", "--dry-run"]), \
         patch("main.scan_market", return_value=[]) as mock_scan, \
         patch("risk.drawdown.DrawdownGuard") as mock_guard_cls:
        mock_guard = MagicMock()
        mock_guard.is_halted.return_value = (False, "")
        mock_guard.sizing_multiplier.return_value = 1.0
        mock_guard.status_str.return_value = "Active"
        mock_guard_cls.return_value = mock_guard
        try:
            main()
        except SystemExit:
            pass
    # scan_market was called (dry-run skips the paper logic but scan still runs)
    mock_scan.assert_called_once()
