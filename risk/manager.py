"""Risk management: position sizing, portfolio risk checks."""

from __future__ import annotations

from dataclasses import dataclass

from config import (
    ACCOUNT_BALANCE,
    MAX_RISK_PER_TRADE,
    MAX_PORTFOLIO_RISK,
    MAX_CONCURRENT_POSITIONS,
    MIN_RR_RATIO,
    MAX_LEVERAGE,
)
from risk.drawdown import DrawdownGuard
from strategy.base import Signal


@dataclass
class PositionSize:
    """Calculated position sizing result."""

    units: float
    risk_amount: float
    risk_pct: float
    leverage_suggested: float
    approved: bool
    rejection_reason: str = ""

    def __str__(self) -> str:
        if not self.approved:
            return f"REJECTED: {self.rejection_reason}"
        return (
            f"Size: {self.units:.4f} units | "
            f"Risk: ${self.risk_amount:.2f} ({self.risk_pct:.1%}) | "
            f"Suggested leverage: {self.leverage_suggested:.1f}x"
        )


class RiskManager:
    """Manages position sizing and portfolio risk."""

    def __init__(
        self,
        account_balance: float = ACCOUNT_BALANCE,
        open_risk: float = 0.0,
        open_positions: int = 0,
    ):
        self.account_balance = account_balance
        self.open_risk = open_risk  # Current total risk as decimal (e.g., 0.03 = 3%)
        self.open_positions = open_positions
        self.drawdown = DrawdownGuard()

    def calculate_position(
        self,
        signal: Signal,
        market_type: str = "crypto",
        risk_pct: float | None = None,
    ) -> PositionSize:
        """Calculate position size for a given signal.

        Args:
            signal: The trading signal with entry/SL levels.
            market_type: "crypto", "forex", or "gold".
            risk_pct: Override risk percentage (default from config).

        Returns:
            PositionSize with calculated size and approval status.
        """
        risk_pct = risk_pct or MAX_RISK_PER_TRADE

        # Drawdown circuit-breaker
        halted, halt_reason = self.drawdown.is_halted()
        if halted:
            return PositionSize(
                units=0, risk_amount=0, risk_pct=0, leverage_suggested=0,
                approved=False,
                rejection_reason=f"HALTED — {halt_reason}",
            )

        # Apply drawdown sizing multiplier
        risk_pct *= self.drawdown.sizing_multiplier()

        # Pre-flight checks
        if signal.rr_ratio < MIN_RR_RATIO:
            return PositionSize(
                units=0, risk_amount=0, risk_pct=0, leverage_suggested=0,
                approved=False,
                rejection_reason=f"R:R {signal.rr_ratio:.1f} below minimum {MIN_RR_RATIO}",
            )

        if self.open_positions >= MAX_CONCURRENT_POSITIONS:
            return PositionSize(
                units=0, risk_amount=0, risk_pct=0, leverage_suggested=0,
                approved=False,
                rejection_reason=f"Max positions ({MAX_CONCURRENT_POSITIONS}) already open",
            )

        remaining_risk = MAX_PORTFOLIO_RISK - self.open_risk
        if remaining_risk <= 0:
            return PositionSize(
                units=0, risk_amount=0, risk_pct=0, leverage_suggested=0,
                approved=False,
                rejection_reason=f"Portfolio risk at max ({self.open_risk:.1%} / {MAX_PORTFOLIO_RISK:.0%})",
            )

        # Cap risk_pct to remaining budget
        effective_risk = min(risk_pct, remaining_risk)
        risk_amount = self.account_balance * effective_risk

        # Position size calculation
        stop_distance = signal.risk
        if stop_distance <= 0:
            return PositionSize(
                units=0, risk_amount=0, risk_pct=0, leverage_suggested=0,
                approved=False,
                rejection_reason="Invalid stop distance (zero or negative)",
            )

        units = risk_amount / stop_distance

        # Guard against zero or near-zero entry price (possible with test data)
        if signal.entry <= 0:
            return PositionSize(
                units=0, risk_amount=0, risk_pct=0, leverage_suggested=0,
                approved=False,
                rejection_reason="Invalid entry price (zero or negative)",
            )

        # Leverage suggestion
        position_value = units * signal.entry
        max_lev = MAX_LEVERAGE.get(market_type, 5)
        if position_value > self.account_balance:
            leverage_needed = position_value / self.account_balance
            if leverage_needed > max_lev:
                # Scale down to max leverage
                units = (self.account_balance * max_lev) / signal.entry
                risk_amount = units * stop_distance
                effective_risk = risk_amount / self.account_balance
                leverage_needed = max_lev
        else:
            leverage_needed = 1.0

        return PositionSize(
            units=round(units, 6),
            risk_amount=round(risk_amount, 2),
            risk_pct=effective_risk,
            leverage_suggested=round(leverage_needed, 1),
            approved=True,
        )

    def format_risk_summary(self, signal: Signal, position: PositionSize) -> str:
        """Format a risk summary for the signal notification."""
        return (
            f"Position: {position.units:.4f} units @ ${signal.entry:,.2f}\n"
            f"Risk: ${position.risk_amount:.2f} ({position.risk_pct:.1%} of account)\n"
            f"Portfolio risk after: {(self.open_risk + position.risk_pct):.1%} / {MAX_PORTFOLIO_RISK:.0%} max\n"
            f"R:R: 1:{signal.rr_ratio:.1f} | Leverage: {position.leverage_suggested:.1f}x"
        )
