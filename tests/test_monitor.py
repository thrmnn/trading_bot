"""Tests for bot/monitor.py — monitoring loop, level checks, formatting."""
import pytest
from datetime import datetime, timezone
from unittest.mock import patch, MagicMock
import sys, os
sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))
from paper.tracker import PaperTrade
from bot.monitor import check_trade_levels, calc_unrealized_r, format_open_trades_summary


def make_trade(direction="long", status="open", entry=50000.0, sl=48000.0,
               tp1=52000.0, tp2=54000.0, tp3=56000.0, **kwargs):
    defaults = {
        "id": "TEST_001", "symbol": "BTC/USDT", "direction": direction,
        "strategy": "EMA Pullback", "timeframe": "4h",
        "entry": entry, "stop_loss": sl, "tp1": tp1, "tp2": tp2, "tp3": tp3,
        "score": 75, "units": 0.1, "risk_amount": 112.5, "risk_pct": 0.015,
        "reasoning": "test", "opened_at": datetime.now(timezone.utc).isoformat(),
        "status": status, "units_remaining": 0.1,
    }
    defaults.update(kwargs)
    return PaperTrade(**defaults)


class TestCheckTradeLevels:
    """Tests for check_trade_levels."""

    def test_check_trade_levels_sl_long(self):
        """Long trade: price at SL should return sl_hit."""
        trade = make_trade(direction="long", sl=48000.0)
        status, price, desc = check_trade_levels(trade, 48000.0)
        assert status == "sl_hit"
        assert price == 48000.0
        assert "SL hit" in desc

    def test_check_trade_levels_sl_long_below(self):
        """Long trade: price below SL should also trigger sl_hit."""
        trade = make_trade(direction="long", sl=48000.0)
        status, price, desc = check_trade_levels(trade, 47000.0)
        assert status == "sl_hit"

    def test_check_trade_levels_tp1_long(self):
        """Long trade: price at TP1 should return tp1_hit."""
        trade = make_trade(direction="long", tp1=52000.0)
        status, price, desc = check_trade_levels(trade, 52000.0)
        assert status == "tp1_hit"
        assert price == 52000.0
        assert "TP1" in desc

    def test_check_trade_levels_tp3_long(self):
        """Long trade: price above TP3 should return tp3_hit (highest priority after SL)."""
        trade = make_trade(direction="long", tp3=56000.0)
        status, price, desc = check_trade_levels(trade, 57000.0)
        assert status == "tp3_hit"
        assert price == 56000.0
        assert "TP3" in desc

    def test_check_trade_levels_tp2_long(self):
        """Long trade: price at TP2 (but below TP3) should return tp2_hit."""
        trade = make_trade(direction="long", tp2=54000.0, tp3=56000.0)
        status, price, desc = check_trade_levels(trade, 55000.0)
        assert status == "tp2_hit"
        assert price == 54000.0

    def test_check_trade_levels_none(self):
        """Long trade: price between entry and TP1 should return (None, 0, '')."""
        trade = make_trade(direction="long", entry=50000.0, tp1=52000.0)
        status, price, desc = check_trade_levels(trade, 51000.0)
        assert status is None
        assert price == 0.0
        assert desc == ""

    def test_check_trade_levels_short_sl(self):
        """Short trade: price at or above SL should return sl_hit."""
        trade = make_trade(direction="short", entry=50000.0, sl=52000.0,
                          tp1=48000.0, tp2=46000.0, tp3=44000.0)
        status, price, desc = check_trade_levels(trade, 52000.0)
        assert status == "sl_hit"
        assert price == 52000.0
        assert "SL hit" in desc

    def test_check_trade_levels_short_tp1(self):
        """Short trade: price at TP1 should return tp1_hit."""
        trade = make_trade(direction="short", entry=50000.0, sl=52000.0,
                          tp1=48000.0, tp2=46000.0, tp3=44000.0)
        status, price, desc = check_trade_levels(trade, 48000.0)
        assert status == "tp1_hit"
        assert price == 48000.0

    def test_check_trade_levels_short_tp3(self):
        """Short trade: price below TP3 should return tp3_hit."""
        trade = make_trade(direction="short", entry=50000.0, sl=52000.0,
                          tp1=48000.0, tp2=46000.0, tp3=44000.0)
        status, price, desc = check_trade_levels(trade, 43000.0)
        assert status == "tp3_hit"
        assert price == 44000.0

    def test_check_trade_levels_short_none(self):
        """Short trade: price between entry and TP1 returns None."""
        trade = make_trade(direction="short", entry=50000.0, sl=52000.0,
                          tp1=48000.0, tp2=46000.0, tp3=44000.0)
        status, price, desc = check_trade_levels(trade, 49000.0)
        assert status is None
        assert price == 0.0


class TestCalcUnrealizedR:
    """Tests for calc_unrealized_r."""

    def test_calc_unrealized_r_long(self):
        """Long trade: entry=100, sl=95, price=110 => risk=5, PnL=10, R=2.0."""
        trade = make_trade(direction="long", entry=100.0, sl=95.0,
                          tp1=110.0, tp2=120.0, tp3=130.0)
        r = calc_unrealized_r(trade, 110.0)
        assert r == pytest.approx(2.0)

    def test_calc_unrealized_r_long_negative(self):
        """Long trade at a loss."""
        trade = make_trade(direction="long", entry=100.0, sl=95.0,
                          tp1=110.0, tp2=120.0, tp3=130.0)
        r = calc_unrealized_r(trade, 97.5)
        assert r == pytest.approx(-0.5)

    def test_calc_unrealized_r_short(self):
        """Short trade: entry=100, sl=105, price=90 => risk=5, PnL=10, R=2.0."""
        trade = make_trade(direction="short", entry=100.0, sl=105.0,
                          tp1=90.0, tp2=80.0, tp3=70.0)
        r = calc_unrealized_r(trade, 90.0)
        assert r == pytest.approx(2.0)

    def test_calc_unrealized_r_short_negative(self):
        """Short trade at a loss."""
        trade = make_trade(direction="short", entry=100.0, sl=105.0,
                          tp1=90.0, tp2=80.0, tp3=70.0)
        r = calc_unrealized_r(trade, 102.5)
        assert r == pytest.approx(-0.5)

    def test_calc_unrealized_r_at_entry(self):
        """At entry price, R should be 0."""
        trade = make_trade(direction="long", entry=100.0, sl=95.0,
                          tp1=110.0, tp2=120.0, tp3=130.0)
        r = calc_unrealized_r(trade, 100.0)
        assert r == pytest.approx(0.0)


class TestFormatOpenTradesSummary:
    """Tests for format_open_trades_summary."""

    def test_format_open_trades_summary_empty(self):
        """Empty trades list should return 'No open trades.'"""
        result = format_open_trades_summary([], {})
        assert result == "No open trades."

    def test_format_open_trades_summary_with_trades(self):
        """Formatting with trades and prices should include symbol and R info."""
        trade = make_trade(direction="long", entry=50000.0, sl=48000.0)
        prices = {"BTC/USDT": 51000.0}
        result = format_open_trades_summary([trade], prices)

        assert "1 open trade" in result
        assert "BTC/USDT" in result
        assert "LONG" in result
        assert "50,000" in result
        assert "51,000" in result
        assert "R" in result

    def test_format_open_trades_summary_missing_price(self):
        """Trade with missing price shows N/A."""
        trade = make_trade(direction="long")
        result = format_open_trades_summary([trade], {})
        assert "N/A" in result

    def test_format_open_trades_summary_multiple(self):
        """Multiple trades listed correctly."""
        trade1 = make_trade(direction="long", id="T1", symbol="BTC/USDT")
        trade2 = make_trade(direction="short", id="T2", symbol="ETH/USDT",
                           entry=3000.0, sl=3200.0, tp1=2800.0, tp2=2600.0, tp3=2400.0)
        prices = {"BTC/USDT": 51000.0, "ETH/USDT": 2900.0}
        result = format_open_trades_summary([trade1, trade2], prices)
        assert "2 open trade" in result
        assert "BTC/USDT" in result
        assert "ETH/USDT" in result


class TestRunMonitor:
    """Tests for run_monitor."""

    @patch("bot.monitor.log_actions_to_journal")
    @patch("bot.monitor.send_event")
    @patch("bot.monitor.get_open_trades")
    def test_run_monitor_with_no_trades(
        self, mock_open_trades, mock_send_event, mock_journal
    ):
        """When no open trades, send_event should mention 'no open trades'."""
        mock_open_trades.return_value = []

        from bot.monitor import run_monitor
        run_monitor()

        mock_send_event.assert_called_once()
        call_args = mock_send_event.call_args[0][0]
        assert "no open trades" in call_args.lower()
