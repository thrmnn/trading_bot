"""Drawdown guard — circuit breakers for the trading bot.

Tracks daily P&L, consecutive losses, equity peak.
Returns sizing multipliers and HALT signals.
"""
from __future__ import annotations

import json
import os
from dataclasses import dataclass, asdict
from datetime import date

GUARD_FILE = os.path.join(os.path.dirname(__file__), "drawdown_state.json")


@dataclass
class DrawdownState:
    equity_peak: float = 7500.0
    current_equity: float = 7500.0
    daily_pnl: float = 0.0
    daily_pnl_date: str = ""
    consecutive_losses: int = 0
    halted_today: bool = False
    halt_date: str = ""

    def save(self):
        with open(GUARD_FILE, "w") as f:
            json.dump(asdict(self), f, indent=2)

    @classmethod
    def load(cls) -> "DrawdownState":
        if not os.path.exists(GUARD_FILE):
            return cls()
        with open(GUARD_FILE) as f:
            data = json.load(f)
        return cls(**data)


class DrawdownGuard:
    """Evaluates whether new trades should be approved, halted, or size-reduced."""

    def __init__(self):
        self.state = DrawdownState.load()
        self._reset_daily_if_new_day()

    def _reset_daily_if_new_day(self):
        today = date.today().isoformat()
        if self.state.daily_pnl_date != today:
            self.state.daily_pnl = 0.0
            self.state.halted_today = False
            self.state.daily_pnl_date = today
            self.state.save()

    def record_trade_result(self, pnl_usd: float):
        """Call after each trade closes. pnl_usd is positive for wins, negative for losses."""
        self.state.daily_pnl += pnl_usd
        self.state.current_equity += pnl_usd
        if self.state.current_equity > self.state.equity_peak:
            self.state.equity_peak = self.state.current_equity
        if pnl_usd < 0:
            self.state.consecutive_losses += 1
        else:
            self.state.consecutive_losses = 0
        self.state.save()

    def sizing_multiplier(self) -> float:
        """Returns 1.0 (normal), 0.5 (reduced), or 0.25 (minimal) based on drawdown state."""
        from config import MAX_CONSECUTIVE_LOSSES, DRAWDOWN_PEAK_THRESHOLD

        # Peak drawdown check
        drawdown_from_peak = (self.state.equity_peak - self.state.current_equity) / self.state.equity_peak
        if drawdown_from_peak >= DRAWDOWN_PEAK_THRESHOLD:
            return 0.25
        # Consecutive losses
        if self.state.consecutive_losses >= MAX_CONSECUTIVE_LOSSES:
            return 0.5
        return 1.0

    def is_halted(self) -> tuple[bool, str]:
        """Returns (halted: bool, reason: str). Halt if daily loss exceeds MAX_DAILY_LOSS."""
        from config import MAX_DAILY_LOSS

        account = self.state.current_equity or 7500.0
        daily_loss_pct = abs(self.state.daily_pnl) / account if self.state.daily_pnl < 0 else 0
        if daily_loss_pct >= MAX_DAILY_LOSS or self.state.halted_today:
            self.state.halted_today = True
            self.state.save()
            return True, f"Daily loss {daily_loss_pct:.1%} >= {MAX_DAILY_LOSS:.0%} limit"
        return False, ""

    def status_str(self) -> str:
        halted, reason = self.is_halted()
        mult = self.sizing_multiplier()
        dd = (self.state.equity_peak - self.state.current_equity) / self.state.equity_peak * 100
        return (
            f"Equity: ${self.state.current_equity:,.0f} | Peak: ${self.state.equity_peak:,.0f} | "
            f"Drawdown: {dd:.1f}% | Daily P&L: ${self.state.daily_pnl:+.0f} | "
            f"Consec losses: {self.state.consecutive_losses} | "
            f"Size mult: {mult}x | {'HALTED: ' + reason if halted else 'Active'}"
        )
