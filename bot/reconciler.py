"""Execution reconciler — compare exchange state vs paper tracker.

Detects discrepancies between what the bot thinks is open and what the exchange
actually has. Reports mismatches for manual resolution.
"""

from __future__ import annotations

import os
from dataclasses import dataclass, asdict, field
from datetime import datetime

from bot.log import get_logger
from utils.filelock import atomic_json_read, atomic_json_write

logger = get_logger(__name__)

STATE_FILE = os.path.join(os.path.dirname(__file__), "execution_state.json")


@dataclass
class ExecutionState:
    """Persisted execution state — tracks order IDs across restarts."""

    orders: dict = field(default_factory=dict)  # {signal_id: {entry_id, sl_id, tp1_id, ...}}
    last_reconciled: str = ""

    def save(self) -> None:
        atomic_json_write(STATE_FILE, asdict(self))

    @classmethod
    def load(cls) -> "ExecutionState":
        data = atomic_json_read(STATE_FILE, default={})
        if data:
            return cls(**data)
        return cls()


@dataclass
class Discrepancy:
    """A mismatch between paper state and exchange state."""

    symbol: str
    kind: str  # "paper_only", "exchange_only", "position_mismatch"
    detail: str


def reconcile(dry_run: bool = True) -> list[Discrepancy]:
    """Compare paper trades vs exchange orders/positions.

    Args:
        dry_run: If True, only report discrepancies. If False, could auto-correct.

    Returns:
        List of Discrepancy objects.
    """
    from paper.tracker import get_open_trades
    from config import LIVE_EXECUTION_ENABLED, TESTNET_MODE

    paper_trades = get_open_trades()
    discrepancies: list[Discrepancy] = []

    if not LIVE_EXECUTION_ENABLED:
        logger.info("Execution disabled — reconciling paper state only")
        if paper_trades:
            logger.info("%d open paper trade(s), no exchange state to compare", len(paper_trades))
        return discrepancies

    try:
        from bot.executor import ExchangeExecutor
        executor = ExchangeExecutor()
    except Exception as e:
        logger.error("Cannot connect to exchange for reconciliation: %s", e)
        return [Discrepancy("*", "connection_error", str(e))]

    # Get exchange open orders
    exchange_orders = executor.get_open_orders()
    exchange_symbols = {o["symbol"] for o in exchange_orders}

    paper_symbols = {t.symbol for t in paper_trades}

    # Paper trades with no exchange orders
    for sym in paper_symbols - exchange_symbols:
        discrepancies.append(Discrepancy(
            symbol=sym,
            kind="paper_only",
            detail=f"Paper trade open for {sym} but no exchange orders found",
        ))

    # Exchange orders with no paper trade
    for sym in exchange_symbols - paper_symbols:
        orders = [o for o in exchange_orders if o["symbol"] == sym]
        discrepancies.append(Discrepancy(
            symbol=sym,
            kind="exchange_only",
            detail=f"{len(orders)} exchange order(s) for {sym} but no paper trade",
        ))

    # Symbols in both — check for position size mismatches
    for sym in paper_symbols & exchange_symbols:
        paper_trade = next(t for t in paper_trades if t.symbol == sym)
        position = executor.get_position(sym)
        if position:
            contracts = float(position.get("contracts", 0) or 0)
            expected = paper_trade.units_remaining if paper_trade.units_remaining > 0 else paper_trade.units
            if abs(contracts - expected) / max(expected, 0.0001) > 0.05:  # >5% mismatch
                discrepancies.append(Discrepancy(
                    symbol=sym,
                    kind="position_mismatch",
                    detail=f"{sym}: exchange has {contracts:.6f} contracts, paper expects {expected:.6f}",
                ))

    # Update reconciliation timestamp
    state = ExecutionState.load()
    state.last_reconciled = datetime.now().isoformat()
    state.save()

    return discrepancies


def run_reconciliation() -> None:
    """Run reconciliation and print results."""
    print("=" * 60)
    print("  EXECUTION RECONCILIATION")
    print("=" * 60)

    discrepancies = reconcile()

    if not discrepancies:
        print("\n  All clear — paper state matches exchange state.\n")
    else:
        print(f"\n  Found {len(discrepancies)} discrepancy(ies):\n")
        for d in discrepancies:
            icon = {"paper_only": "📄", "exchange_only": "🏦", "position_mismatch": "⚠️",
                    "connection_error": "❌"}.get(d.kind, "?")
            print(f"  {icon} [{d.kind}] {d.detail}")
        print()

    state = ExecutionState.load()
    print(f"  Last reconciled: {state.last_reconciled or 'never'}")
    print("=" * 60)
