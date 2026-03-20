"""Tests for paper/tracker.py — open/close/partial trades."""
import pytest
import os
import json
import tempfile
from datetime import datetime, timezone
from unittest.mock import patch
from dataclasses import asdict

from paper.tracker import (
    PaperTrade, open_paper_trade, close_paper_trade, get_open_trades,
    get_all_trades, record_partial_exit, set_breakeven, update_trailing_sl,
    PAPER_TRADES_FILE,
)
from strategy.base import Signal
from risk.manager import PositionSize


@pytest.fixture(autouse=True)
def temp_trades_file(tmp_path):
    temp_file = str(tmp_path / "paper_trades.json")
    with patch('paper.tracker.PAPER_TRADES_FILE', temp_file):
        yield temp_file


def make_signal(direction="long"):
    return Signal(symbol="BTC/USDT", direction=direction, strategy="EMA Pullback",
                  entry=50000.0, stop_loss=48000.0 if direction == "long" else 52000.0,
                  tp1=52000.0 if direction == "long" else 48000.0,
                  tp2=54000.0 if direction == "long" else 46000.0,
                  tp3=56000.0 if direction == "long" else 44000.0,
                  score=80, timeframe="4h", reasoning="test")


def make_position():
    return PositionSize(units=0.1, risk_amount=112.5, risk_pct=0.015,
                        leverage_suggested=1.0, approved=True)


class TestOpenPaperTrade:
    def test_open_paper_trade(self):
        """Open trade, verify returned PaperTrade has correct fields."""
        signal = make_signal()
        position = make_position()
        trade = open_paper_trade(signal, position)

        assert isinstance(trade, PaperTrade)
        assert trade.symbol == "BTC/USDT"
        assert trade.direction == "long"
        assert trade.strategy == "EMA Pullback"
        assert trade.entry == 50000.0
        assert trade.stop_loss == 48000.0
        assert trade.tp1 == 52000.0
        assert trade.tp2 == 54000.0
        assert trade.tp3 == 56000.0
        assert trade.score == 80
        assert trade.units == 0.1
        assert trade.risk_amount == 112.5
        assert trade.risk_pct == 0.015
        assert trade.reasoning == "test"
        assert trade.status == "open"
        assert trade.units_remaining == 0.1
        assert "BTCUSDT" in trade.id

    def test_get_open_trades_returns_open(self):
        """Open trade, verify get_open_trades() returns it."""
        signal = make_signal()
        position = make_position()
        trade = open_paper_trade(signal, position)

        open_trades = get_open_trades()
        assert len(open_trades) == 1
        assert open_trades[0].id == trade.id
        assert open_trades[0].status == "open"


class TestClosePaperTrade:
    def test_close_paper_trade(self):
        """Open then close, verify status updated and P&L calculated."""
        signal = make_signal()
        position = make_position()
        trade = open_paper_trade(signal, position)

        closed = close_paper_trade(trade.id, exit_price=52000.0, status="tp1_hit")
        assert closed is not None
        assert closed.status == "tp1_hit"
        assert closed.exit_price == 52000.0
        assert closed.closed_at != ""
        # P&L: (52000 - 50000) / (50000 - 48000) = 1.0 R
        assert closed.pnl_r == pytest.approx(1.0, abs=0.01)
        # pnl_usd = pnl_r * risk_amount = 1.0 * 112.5
        assert closed.pnl_usd == pytest.approx(112.5, abs=1.0)

    def test_close_nonexistent_trade(self):
        """Close a trade ID that doesn't exist, returns None."""
        result = close_paper_trade("NONEXISTENT_ID", exit_price=50000.0, status="closed")
        assert result is None


class TestPartialExit:
    def test_record_partial_exit_tp1(self):
        """Open trade, record TP1 partial exit, verify units_remaining decreased."""
        signal = make_signal()
        position = make_position()
        trade = open_paper_trade(signal, position)

        # Exit 40% of position at TP1
        units_to_exit = 0.04  # 40% of 0.1
        updated = record_partial_exit(trade.id, tp_level="tp1", exit_price=52000.0,
                                      units_exited=units_to_exit)
        assert updated is not None
        assert updated.status == "tp1_hit"
        assert updated.units_remaining == pytest.approx(0.06, abs=1e-6)
        # Verify partial exits log was updated
        partials = json.loads(updated.partial_exits)
        assert len(partials) == 1
        assert partials[0]["tp"] == "tp1"
        assert partials[0]["units"] == units_to_exit
        assert partials[0]["price"] == 52000.0


class TestBreakeven:
    def test_set_breakeven(self):
        """Open trade, set breakeven, verify stop_loss moved to entry."""
        signal = make_signal()
        position = make_position()
        trade = open_paper_trade(signal, position)

        assert trade.stop_loss == 48000.0
        updated = set_breakeven(trade.id)
        assert updated is not None
        assert updated.stop_loss == updated.entry
        assert updated.stop_loss == 50000.0
        assert updated.breakeven_set is True


class TestTrailingSL:
    def test_update_trailing_sl_long(self):
        """Open long trade, update trailing SL, verify it only moves up."""
        signal = make_signal(direction="long")
        position = make_position()
        trade = open_paper_trade(signal, position)

        # Move SL up (favorable for long)
        updated = update_trailing_sl(trade.id, new_sl=49000.0)
        assert updated is not None
        assert updated.trailing_active is True
        assert updated.stop_loss == 49000.0
        assert updated.trailing_sl == 49000.0

        # Try to move SL down (unfavorable for long) — should NOT move
        updated2 = update_trailing_sl(trade.id, new_sl=47000.0)
        assert updated2 is not None
        assert updated2.stop_loss == 49000.0  # unchanged
        assert updated2.trailing_sl == 49000.0  # unchanged

    def test_update_trailing_sl_short(self):
        """Open short trade, update trailing SL, verify it only moves down."""
        signal = make_signal(direction="short")
        position = make_position()
        trade = open_paper_trade(signal, position)

        # For short: SL is at 52000. Move SL down (favorable for short)
        updated = update_trailing_sl(trade.id, new_sl=51000.0)
        assert updated is not None
        assert updated.trailing_active is True
        assert updated.stop_loss == 51000.0
        assert updated.trailing_sl == 51000.0

        # Try to move SL up (unfavorable for short) — should NOT move
        updated2 = update_trailing_sl(trade.id, new_sl=53000.0)
        assert updated2 is not None
        assert updated2.stop_loss == 51000.0  # unchanged


class TestGetAllTrades:
    def test_get_all_trades(self):
        """Open multiple trades, close one, verify get_all_trades() returns all."""
        signal1 = make_signal()
        position = make_position()

        # Use different symbols to ensure unique IDs (same-second opens collide)
        signal2 = Signal(symbol="ETH/USDT", direction="long", strategy="EMA Pullback",
                         entry=3000.0, stop_loss=2800.0, tp1=3200.0, tp2=3400.0, tp3=3600.0,
                         score=75, timeframe="4h", reasoning="test")

        trade1 = open_paper_trade(signal1, position)
        trade2 = open_paper_trade(signal2, position)

        assert trade1.id != trade2.id  # sanity check

        close_paper_trade(trade1.id, exit_price=52000.0, status="tp1_hit")

        all_trades = get_all_trades()
        assert len(all_trades) == 2
        ids = [t.id for t in all_trades]
        assert trade1.id in ids
        assert trade2.id in ids

        # One should be closed, one open
        statuses = {t.id: t.status for t in all_trades}
        assert statuses[trade1.id] == "tp1_hit"
        assert statuses[trade2.id] == "open"


class TestEmptyState:
    def test_empty_state(self):
        """No trades file, get_open_trades() returns empty list."""
        open_trades = get_open_trades()
        assert open_trades == []
        all_trades = get_all_trades()
        assert all_trades == []
