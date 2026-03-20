"""Tests for gap risk simulation in exit manager."""
import pytest
from datetime import datetime, timezone
from unittest.mock import patch, MagicMock
import sys, os
sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))
from paper.tracker import PaperTrade
from risk.exit_manager import evaluate_trade


def make_test_trade(direction="long", status="open", **kwargs):
    defaults = {
        "id": "TEST_001", "symbol": "BTC/USDT", "direction": direction,
        "strategy": "EMA Pullback", "timeframe": "4h",
        "entry": 50000.0,
        "stop_loss": 48000.0 if direction == "long" else 52000.0,
        "tp1": 52000.0 if direction == "long" else 48000.0,
        "tp2": 54000.0 if direction == "long" else 46000.0,
        "tp3": 56000.0 if direction == "long" else 44000.0,
        "score": 75, "units": 0.1, "risk_amount": 112.5, "risk_pct": 0.015,
        "reasoning": "test", "opened_at": datetime.now(timezone.utc).isoformat(),
        "status": status, "units_remaining": 0.1,
    }
    defaults.update(kwargs)
    return PaperTrade(**defaults)


@patch("risk.exit_manager.close_paper_trade")
def test_long_sl_gap_fills_at_worse_price(mock_close):
    """Long trade with SL at 48000, low at 47000 (gap through) fills at 47000."""
    trade = make_test_trade(direction="long")
    actions = evaluate_trade(trade, current_high=50500, current_low=47000,
                             current_close=47500, current_atr=500)
    mock_close.assert_called_once_with(trade.id, 47000, "sl_hit",
                                       pytest.approx(mock_close.call_args[0][3], abs=1))
    # Verify fill price is the gap price (47000), not the SL (48000)
    assert mock_close.call_args[0][1] == 47000
    assert "47,000" in actions[0] or "47000" in actions[0]


@patch("risk.exit_manager.close_paper_trade")
def test_long_sl_no_gap_fills_at_sl(mock_close):
    """Long trade with SL at 48000, low at 48000 (exact touch) fills at SL."""
    trade = make_test_trade(direction="long")
    actions = evaluate_trade(trade, current_high=50500, current_low=48000,
                             current_close=48500, current_atr=500)
    # fill_price = min(48000, 48000) = 48000, no gap
    assert mock_close.call_args[0][1] == 48000
    # Notes should NOT contain "gap"
    notes_arg = mock_close.call_args[0][3]
    assert "gap" not in notes_arg


@patch("risk.exit_manager.close_paper_trade")
def test_short_sl_gap_fills_at_worse_price(mock_close):
    """Short trade with SL at 52000, high at 53000 (gap through) fills at 53000."""
    trade = make_test_trade(direction="short")
    actions = evaluate_trade(trade, current_high=53000, current_low=49000,
                             current_close=52500, current_atr=500)
    # fill_price = max(53000, 52000) = 53000
    assert mock_close.call_args[0][1] == 53000
    assert "53,000" in actions[0] or "53000" in actions[0]


@patch("risk.exit_manager.close_paper_trade")
def test_short_sl_no_gap(mock_close):
    """Short trade with SL at 52000, high at 52000 (exact touch) fills at SL."""
    trade = make_test_trade(direction="short")
    actions = evaluate_trade(trade, current_high=52000, current_low=49000,
                             current_close=51500, current_atr=500)
    # fill_price = max(52000, 52000) = 52000, no gap
    assert mock_close.call_args[0][1] == 52000
    notes_arg = mock_close.call_args[0][3]
    assert "gap" not in notes_arg


@patch("risk.exit_manager.close_paper_trade")
def test_gap_detection_logged(mock_close):
    """Verify gap detection creates action string with actual fill price."""
    trade = make_test_trade(direction="long")
    actions = evaluate_trade(trade, current_high=50500, current_low=47000,
                             current_close=47500, current_atr=500)
    assert len(actions) == 1
    # The action string should contain the gap fill price, not the SL price
    assert "SL_HIT" in actions[0]
    assert "47,000" in actions[0] or "47000" in actions[0]
    # The notes passed to close_paper_trade should mention the gap
    notes_arg = mock_close.call_args[0][3]
    assert "gap" in notes_arg
    assert "47,000" in notes_arg or "47000" in notes_arg


@patch("risk.exit_manager.close_paper_trade")
def test_long_pnl_worse_with_gap(mock_close):
    """Compare P&L: gap fill should be worse than exact SL fill for longs."""
    # Scenario 1: no gap (low = SL exactly)
    trade_no_gap = make_test_trade(direction="long")
    evaluate_trade(trade_no_gap, current_high=50500, current_low=48000,
                   current_close=48500, current_atr=500)
    no_gap_fill = mock_close.call_args[0][1]

    mock_close.reset_mock()

    # Scenario 2: gap (low below SL)
    trade_gap = make_test_trade(direction="long")
    evaluate_trade(trade_gap, current_high=50500, current_low=47000,
                   current_close=47500, current_atr=500)
    gap_fill = mock_close.call_args[0][1]

    # For a long, lower fill price = worse P&L
    assert gap_fill < no_gap_fill
    # Compute P&L comparison: pnl = (fill - entry) / risk * risk_amount
    entry = 50000.0
    risk = abs(entry - 48000.0)
    pnl_no_gap = (no_gap_fill - entry) / risk * 112.5
    pnl_gap = (gap_fill - entry) / risk * 112.5
    assert pnl_gap < pnl_no_gap
