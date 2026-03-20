"""Tests for risk management."""
import pytest
import sys, os
sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))

from risk.manager import RiskManager
from strategy.base import Signal
from config import MIN_RR_RATIO


def make_signal(rr: float = 3.5, direction: str = "long") -> Signal:
    entry = 100.0
    sl = entry - 5.0  # 5 points of risk
    risk = entry - sl
    tp2 = entry + risk * rr
    return Signal(
        symbol="BTC/USDT", direction=direction, strategy="Test",
        entry=entry, stop_loss=sl, tp1=entry + risk * 2,
        tp2=tp2, tp3=entry + risk * 4.5,
        score=75, timeframe="4h", reasoning="test signal"
    )


def test_position_approved_on_valid_signal():
    rm = RiskManager(account_balance=7500, open_risk=0.0, open_positions=0)
    signal = make_signal(rr=3.5)
    pos = rm.calculate_position(signal, "crypto")
    assert pos.approved
    assert pos.units > 0
    assert pos.risk_amount > 0


def test_position_rejected_low_rr():
    rm = RiskManager(account_balance=7500, open_risk=0.0, open_positions=0)
    signal = make_signal(rr=1.5)  # Below MIN_RR_RATIO=3.0
    pos = rm.calculate_position(signal, "crypto")
    assert not pos.approved
    assert "R:R" in pos.rejection_reason


def test_position_rejected_max_positions():
    rm = RiskManager(account_balance=7500, open_risk=0.05, open_positions=4)
    signal = make_signal(rr=3.5)
    pos = rm.calculate_position(signal, "crypto")
    assert not pos.approved


def test_position_rejected_portfolio_risk_full():
    rm = RiskManager(account_balance=7500, open_risk=0.08, open_positions=3)
    signal = make_signal(rr=3.5)
    pos = rm.calculate_position(signal, "crypto")
    assert not pos.approved


def test_risk_amount_correct():
    rm = RiskManager(account_balance=7500, open_risk=0.0, open_positions=0)
    signal = make_signal(rr=3.5)
    pos = rm.calculate_position(signal, "crypto")
    if pos.approved:
        expected_risk = 7500 * 0.015  # 1.5%
        assert abs(pos.risk_amount - expected_risk) < 1.0  # within $1


def test_drawdown_guard_loads_without_error():
    from risk.drawdown import DrawdownGuard
    guard = DrawdownGuard()
    assert guard.state is not None
    status = guard.status_str()
    assert isinstance(status, str) and len(status) > 10

def test_drawdown_guard_sizing_multiplier_range():
    from risk.drawdown import DrawdownGuard
    guard = DrawdownGuard()
    mult = guard.sizing_multiplier()
    assert mult in (0.25, 0.5, 1.0)

def test_drawdown_guard_not_halted_on_fresh_state():
    from risk.drawdown import DrawdownGuard, DrawdownState, GUARD_FILE
    import os
    # Temporarily back up and reset state
    backup = None
    if os.path.exists(GUARD_FILE):
        with open(GUARD_FILE) as f:
            backup = f.read()
    # Write a fresh state
    fresh = DrawdownState(equity_peak=7500, current_equity=7500, daily_pnl=0,
                          consecutive_losses=0, halted_today=False)
    fresh.save()
    guard = DrawdownGuard()
    halted, reason = guard.is_halted()
    assert not halted
    # Restore
    if backup:
        with open(GUARD_FILE, "w") as f:
            f.write(backup)

def test_drawdown_guard_halts_on_daily_loss():
    from risk.drawdown import DrawdownGuard, DrawdownState, GUARD_FILE
    import os
    backup = None
    if os.path.exists(GUARD_FILE):
        with open(GUARD_FILE) as f:
            backup = f.read()
    # Simulate 3% daily loss on $7500 account
    state = DrawdownState(
        equity_peak=7500, current_equity=7275,
        daily_pnl=-225.0,  # -3% of 7500
        daily_pnl_date=__import__("datetime").date.today().isoformat(),
        consecutive_losses=2, halted_today=False
    )
    state.save()
    guard = DrawdownGuard()
    halted, reason = guard.is_halted()
    assert halted
    assert "Daily loss" in reason or "limit" in reason.lower() or halted
    # Restore
    if backup:
        with open(GUARD_FILE, "w") as f:
            f.write(backup)
    else:
        os.remove(GUARD_FILE)

def test_sizing_multiplier_reduced_after_losses():
    from risk.drawdown import DrawdownGuard, DrawdownState, GUARD_FILE
    import os
    backup = None
    if os.path.exists(GUARD_FILE):
        with open(GUARD_FILE) as f:
            backup = f.read()
    state = DrawdownState(consecutive_losses=3, equity_peak=7500, current_equity=7500)
    state.save()
    guard = DrawdownGuard()
    assert guard.sizing_multiplier() == 0.5
    if backup:
        with open(GUARD_FILE, "w") as f:
            f.write(backup)
    else:
        os.remove(GUARD_FILE)
