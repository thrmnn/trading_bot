"""Tests for exit manager — timezone handling, SL/TP evaluation."""
import pytest
from datetime import datetime, timezone, timedelta
from unittest.mock import patch, MagicMock
import sys, os
sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))

from paper.tracker import PaperTrade
from risk.exit_manager import evaluate_trade


def make_test_trade(direction="long", status="open", opened_at=None, **kwargs):
    defaults = {
        "id": "TEST_001",
        "symbol": "BTC/USDT",
        "direction": direction,
        "strategy": "EMA Pullback",
        "timeframe": "4h",
        "entry": 50000.0,
        "stop_loss": 48000.0 if direction == "long" else 52000.0,
        "tp1": 52000.0 if direction == "long" else 48000.0,
        "tp2": 54000.0 if direction == "long" else 46000.0,
        "tp3": 56000.0 if direction == "long" else 44000.0,
        "score": 75,
        "units": 0.1,
        "risk_amount": 112.5,
        "risk_pct": 0.015,
        "reasoning": "test trade",
        "opened_at": opened_at or datetime.now(timezone.utc).isoformat(),
        "status": status,
        "units_remaining": 0.1,
    }
    defaults.update(kwargs)
    return PaperTrade(**defaults)


@patch('risk.exit_manager.close_paper_trade')
def test_time_exit_utc_aware_datetime(mock_close):
    """UTC-aware opened_at older than 10 days should trigger TIME_EXIT."""
    old_time = (datetime.now(timezone.utc) - timedelta(days=15)).isoformat()
    trade = make_test_trade(opened_at=old_time)
    actions = evaluate_trade(trade, current_high=50500.0, current_low=49500.0,
                             current_close=50000.0, current_atr=500.0)
    time_exits = [a for a in actions if "TIME_EXIT" in a]
    assert len(time_exits) == 1
    mock_close.assert_called_once()


@patch('risk.exit_manager.close_paper_trade')
def test_time_exit_naive_datetime(mock_close):
    """Naive (no tzinfo) opened_at older than 10 days should trigger TIME_EXIT."""
    old_time = (datetime.now(timezone.utc) - timedelta(days=15)).strftime("%Y-%m-%dT%H:%M:%S")
    trade = make_test_trade(opened_at=old_time)
    actions = evaluate_trade(trade, current_high=50500.0, current_low=49500.0,
                             current_close=50000.0, current_atr=500.0)
    time_exits = [a for a in actions if "TIME_EXIT" in a]
    assert len(time_exits) == 1
    mock_close.assert_called_once()


def test_no_time_exit_when_recent():
    """A trade opened 1 day ago should not trigger TIME_EXIT."""
    recent_time = (datetime.now(timezone.utc) - timedelta(days=1)).isoformat()
    trade = make_test_trade(opened_at=recent_time)
    actions = evaluate_trade(trade, current_high=50500.0, current_low=49500.0,
                             current_close=50000.0, current_atr=500.0)
    time_exits = [a for a in actions if "TIME_EXIT" in a]
    assert len(time_exits) == 0


@patch('risk.exit_manager.close_paper_trade')
def test_sl_hit_long(mock_close):
    """Long trade where current_low <= stop_loss should trigger SL_HIT."""
    trade = make_test_trade(direction="long")
    actions = evaluate_trade(trade, current_high=49000.0, current_low=47500.0,
                             current_close=47800.0, current_atr=500.0)
    sl_hits = [a for a in actions if "SL_HIT" in a]
    assert len(sl_hits) == 1
    mock_close.assert_called_once()


@patch('risk.exit_manager.close_paper_trade')
def test_sl_hit_short(mock_close):
    """Short trade where current_high >= stop_loss should trigger SL_HIT."""
    trade = make_test_trade(direction="short")
    actions = evaluate_trade(trade, current_high=52500.0, current_low=51000.0,
                             current_close=52000.0, current_atr=500.0)
    sl_hits = [a for a in actions if "SL_HIT" in a]
    assert len(sl_hits) == 1
    mock_close.assert_called_once()


@patch('risk.exit_manager.set_breakeven')
@patch('risk.exit_manager.record_partial_exit')
def test_tp1_hit_long(mock_partial, mock_be):
    """Long trade with status 'open' where current_high >= tp1 should trigger TP1_HIT."""
    trade = make_test_trade(direction="long", status="open")
    actions = evaluate_trade(trade, current_high=52500.0, current_low=50500.0,
                             current_close=52000.0, current_atr=500.0)
    tp1_hits = [a for a in actions if "TP1_HIT" in a]
    assert len(tp1_hits) == 1
    mock_partial.assert_called_once()
    mock_be.assert_called_once()


@patch('risk.exit_manager.set_breakeven')
@patch('risk.exit_manager.record_partial_exit')
def test_tp1_hit_short(mock_partial, mock_be):
    """Short trade with status 'open' where current_low <= tp1 should trigger TP1_HIT."""
    trade = make_test_trade(direction="short", status="open")
    actions = evaluate_trade(trade, current_high=49500.0, current_low=47500.0,
                             current_close=48500.0, current_atr=500.0)
    tp1_hits = [a for a in actions if "TP1_HIT" in a]
    assert len(tp1_hits) == 1
    mock_partial.assert_called_once()
    mock_be.assert_called_once()
