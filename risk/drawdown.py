"""Drawdown guard — circuit breakers for the trading bot.

Tracks daily P&L, consecutive losses, equity peak.
Returns sizing multipliers and HALT signals.
"""
from __future__ import annotations

import os
from dataclasses import dataclass, asdict
from datetime import date

from utils.filelock import atomic_json_read, atomic_json_write, locked_json_update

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
        atomic_json_write(GUARD_FILE, asdict(self))

    @classmethod
    def load(cls) -> "DrawdownState":
        data = atomic_json_read(GUARD_FILE, default={})
        if data:
            return cls(**data)
        return cls()


class DrawdownGuard:
    """Evaluates whether new trades should be approved, halted, or size-reduced."""

    def __init__(self):
        self.state = DrawdownState.load()
        self._reset_daily_if_new_day()

    def _reset_daily_if_new_day(self):
        today = date.today().isoformat()
        if self.state.daily_pnl_date != today:
            def _apply(existing):
                if isinstance(existing, list):
                    existing = {}
                existing["daily_pnl"] = 0.0
                existing["halted_today"] = False
                existing["daily_pnl_date"] = today
                return existing

            updated = locked_json_update(GUARD_FILE, _apply)
            self.state = DrawdownState(**updated)

    def record_trade_result(self, pnl_usd: float):
        """Call after each trade closes. pnl_usd is positive for wins, negative for losses."""
        def _apply(existing):
            if isinstance(existing, list):
                existing = asdict(DrawdownState())
            existing["daily_pnl"] = existing.get("daily_pnl", 0.0) + pnl_usd
            existing["current_equity"] = existing.get("current_equity", 7500.0) + pnl_usd
            if existing["current_equity"] > existing.get("equity_peak", 7500.0):
                existing["equity_peak"] = existing["current_equity"]
            if pnl_usd < 0:
                existing["consecutive_losses"] = existing.get("consecutive_losses", 0) + 1
            else:
                existing["consecutive_losses"] = 0
            return existing

        updated = locked_json_update(GUARD_FILE, _apply)
        self.state = DrawdownState(**updated)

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
            def _apply(existing):
                if isinstance(existing, list):
                    existing = {}
                existing["halted_today"] = True
                return existing

            updated = locked_json_update(GUARD_FILE, _apply)
            self.state = DrawdownState(**updated)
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
