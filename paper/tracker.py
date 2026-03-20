"""Paper trade tracker.

Persists paper trades to JSON. Tracks entry, TP hits, SL hits, and P&L.
No real money involved — simulation only.
"""

from __future__ import annotations

import json
import os
from dataclasses import dataclass, asdict
from datetime import datetime
from typing import Literal

from strategy.base import Signal
from risk.manager import PositionSize
from utils.filelock import atomic_json_read, atomic_json_write, locked_json_update

PAPER_TRADES_FILE = os.path.join(os.path.dirname(__file__), "paper_trades.json")


@dataclass
class PaperTrade:
    id: str
    symbol: str
    direction: str
    strategy: str
    timeframe: str
    entry: float
    stop_loss: float
    tp1: float
    tp2: float
    tp3: float
    score: int
    units: float
    risk_amount: float
    risk_pct: float
    reasoning: str
    opened_at: str
    status: Literal["open", "tp1_hit", "tp2_hit", "tp3_hit", "sl_hit", "closed"] = "open"
    closed_at: str = ""
    exit_price: float = 0.0
    pnl_r: float = 0.0       # P&L in R multiples
    pnl_usd: float = 0.0
    notes: str = ""
    units_remaining: float = 0.0      # set to units on open, decremented on partials
    partial_exits: str = "[]"         # JSON list of {tp, units, price, pnl_r, pnl_usd, time}
    breakeven_set: bool = False       # True after SL moved to entry post-TP1
    trailing_active: bool = False     # True after TP2 hit, trailing stop engaged
    trailing_sl: float = 0.0         # Current trailing SL price

    @property
    def risk(self) -> float:
        return abs(self.entry - self.stop_loss)

    def result_label(self) -> str:
        if self.status == "open":
            return "🟡 Open"
        elif self.status == "sl_hit":
            return f"🔴 SL hit (−1R / −${self.risk_amount:.0f})"
        elif self.status in ("tp1_hit", "tp2_hit", "tp3_hit"):
            r = self.pnl_r
            return f"🟢 {self.status.replace('_', ' ').upper()} (+{r:.1f}R / +${self.pnl_usd:.0f})"
        return f"⚪ Closed ({self.pnl_r:+.1f}R)"


def _load_trades() -> list[PaperTrade]:
    """Load trades from JSON file (non-mutating convenience reader)."""
    raw = atomic_json_read(PAPER_TRADES_FILE, default=[])
    return [PaperTrade(**t) for t in raw]


def _save_trades(trades: list[PaperTrade]) -> None:
    """Save trades to JSON file with atomic write."""
    atomic_json_write(PAPER_TRADES_FILE, [asdict(t) for t in trades])


def open_paper_trade(signal: Signal, position: PositionSize) -> PaperTrade:
    """Open a new paper trade from a signal."""
    trade_id = f"{signal.symbol.replace('/', '')}_{datetime.now().strftime('%Y%m%d_%H%M%S')}"

    trade = PaperTrade(
        id=trade_id,
        symbol=signal.symbol,
        direction=signal.direction,
        strategy=signal.strategy,
        timeframe=signal.timeframe,
        entry=signal.entry,
        stop_loss=signal.stop_loss,
        tp1=signal.tp1,
        tp2=signal.tp2,
        tp3=signal.tp3,
        score=signal.score,
        units=position.units,
        risk_amount=position.risk_amount,
        risk_pct=position.risk_pct,
        reasoning=signal.reasoning,
        opened_at=datetime.now().isoformat(),
        units_remaining=position.units,
    )

    trade_dict = asdict(trade)

    def update_fn(data: list) -> list:
        data.append(trade_dict)
        return data

    locked_json_update(PAPER_TRADES_FILE, update_fn)
    print(f"[paper] Trade opened: {trade_id}")
    return trade


def close_paper_trade(trade_id: str, exit_price: float, status: str, notes: str = "") -> PaperTrade | None:
    """Close a paper trade and calculate P&L."""
    result: list[PaperTrade | None] = [None]

    def update_fn(data: list) -> list:
        for trade_dict in data:
            if trade_dict["id"] == trade_id:
                trade_dict["status"] = status
                trade_dict["exit_price"] = exit_price
                trade_dict["closed_at"] = datetime.now().isoformat()
                trade_dict["notes"] = notes

                entry = trade_dict["entry"]
                stop_loss = trade_dict["stop_loss"]
                risk = abs(entry - stop_loss)
                if risk > 0:
                    if trade_dict["direction"] == "long":
                        trade_dict["pnl_r"] = (exit_price - entry) / risk
                    else:
                        trade_dict["pnl_r"] = (entry - exit_price) / risk
                    trade_dict["pnl_usd"] = trade_dict["pnl_r"] * trade_dict["risk_amount"]

                result[0] = PaperTrade(**trade_dict)
                break
        return data

    locked_json_update(PAPER_TRADES_FILE, update_fn)

    if result[0] is not None:
        print(f"[paper] Trade closed: {trade_id} → {result[0].result_label()}")
    else:
        print(f"[paper] Trade not found: {trade_id}")
    return result[0]


def get_open_trades() -> list[PaperTrade]:
    return [t for t in _load_trades() if t.status in ("open", "tp1_hit", "tp2_hit")]


def get_all_trades() -> list[PaperTrade]:
    return _load_trades()


def record_partial_exit(trade_id: str, tp_level: str, exit_price: float, units_exited: float) -> PaperTrade | None:
    """Record a partial exit at TP1, TP2, or TP3."""
    result: list[PaperTrade | None] = [None]

    def update_fn(data: list) -> list:
        for trade_dict in data:
            if trade_dict["id"] == trade_id:
                entry = trade_dict["entry"]
                stop_loss = trade_dict["stop_loss"]
                risk = abs(entry - stop_loss)

                if risk > 0:
                    if trade_dict["direction"] == "long":
                        pnl_r = (exit_price - entry) / risk
                    else:
                        pnl_r = (entry - exit_price) / risk
                    pnl_usd = pnl_r * (units_exited * risk)
                else:
                    pnl_r, pnl_usd = 0, 0

                # Update partial exits log
                partials = json.loads(trade_dict["partial_exits"])
                partials.append({
                    "tp": tp_level, "units": units_exited,
                    "price": exit_price, "pnl_r": round(pnl_r, 3),
                    "pnl_usd": round(pnl_usd, 2),
                    "time": datetime.now().isoformat()
                })
                trade_dict["partial_exits"] = json.dumps(partials)
                trade_dict["units_remaining"] = round(trade_dict["units_remaining"] - units_exited, 6)

                units = trade_dict["units"]
                trade_dict["pnl_r"] = trade_dict.get("pnl_r", 0) + (pnl_r * (units_exited / units) if units > 0 else 0)
                trade_dict["pnl_usd"] = trade_dict.get("pnl_usd", 0) + pnl_usd

                # Update status
                trade_dict["status"] = tp_level + "_hit"

                # If no units remaining, fully close
                if trade_dict["units_remaining"] <= 0:
                    trade_dict["closed_at"] = datetime.now().isoformat()
                    trade_dict["exit_price"] = exit_price

                result[0] = PaperTrade(**trade_dict)
                break
        return data

    locked_json_update(PAPER_TRADES_FILE, update_fn)

    if result[0] is not None:
        trade = result[0]
        entry = trade.entry
        stop_loss_orig = trade.stop_loss  # already updated but that's fine for the print
        risk = trade.risk
        if risk > 0:
            if trade.direction == "long":
                pnl_r = (exit_price - entry) / risk
            else:
                pnl_r = (entry - exit_price) / risk
        else:
            pnl_r = 0
        print(f"[paper] Partial exit recorded: {trade_id} @ {tp_level} — {units_exited:.4f} units @ ${exit_price:,.4f} = {pnl_r:+.2f}R")
    return result[0]


def set_breakeven(trade_id: str) -> PaperTrade | None:
    """Move SL to entry price after TP1 hit."""
    result: list[PaperTrade | None] = [None]

    def update_fn(data: list) -> list:
        for trade_dict in data:
            if trade_dict["id"] == trade_id and not trade_dict.get("breakeven_set", False):
                trade_dict["stop_loss"] = trade_dict["entry"]
                trade_dict["breakeven_set"] = True
                result[0] = PaperTrade(**trade_dict)
                break
        return data

    locked_json_update(PAPER_TRADES_FILE, update_fn)

    if result[0] is not None:
        print(f"[paper] Breakeven set: {trade_id} SL → ${result[0].entry:,.4f}")
    return result[0]


def update_trailing_sl(trade_id: str, new_sl: float) -> PaperTrade | None:
    """Update the trailing stop loss price."""
    result: list[PaperTrade | None] = [None]

    def update_fn(data: list) -> list:
        for trade_dict in data:
            if trade_dict["id"] == trade_id:
                trade_dict["trailing_active"] = True
                old_sl = trade_dict.get("trailing_sl", 0.0)
                direction = trade_dict["direction"]
                stop_loss = trade_dict["stop_loss"]

                # Only move SL in favorable direction
                if direction == "long" and new_sl > stop_loss:
                    trade_dict["trailing_sl"] = new_sl
                    trade_dict["stop_loss"] = new_sl
                elif direction == "short" and new_sl < stop_loss:
                    trade_dict["trailing_sl"] = new_sl
                    trade_dict["stop_loss"] = new_sl

                result[0] = PaperTrade(**trade_dict)
                print(f"[paper] Trailing SL updated: {trade_id} ${old_sl:,.4f} → ${result[0].stop_loss:,.4f}")
                break
        return data

    locked_json_update(PAPER_TRADES_FILE, update_fn)
    return result[0]


def print_summary() -> None:
    """Print paper trading performance summary."""
    trades = _load_trades()
    if not trades:
        print("No paper trades yet.")
        return

    closed = [t for t in trades if t.status != "open"]
    open_trades = [t for t in trades if t.status == "open"]
    winners = [t for t in closed if t.pnl_r > 0]
    losers = [t for t in closed if t.pnl_r <= 0]

    total_r = sum(t.pnl_r for t in closed)
    total_usd = sum(t.pnl_usd for t in closed)
    win_rate = len(winners) / len(closed) * 100 if closed else 0
    avg_win_r = sum(t.pnl_r for t in winners) / len(winners) if winners else 0
    avg_loss_r = sum(t.pnl_r for t in losers) / len(losers) if losers else 0

    print("\n" + "=" * 50)
    print("  PAPER TRADING SUMMARY")
    print("=" * 50)
    print(f"  Total trades:    {len(trades)} ({len(open_trades)} open, {len(closed)} closed)")
    print(f"  Win rate:        {win_rate:.0f}% ({len(winners)}W / {len(losers)}L)")
    print(f"  Total P&L:       {total_r:+.2f}R  (${total_usd:+.0f})")
    print(f"  Avg win:         +{avg_win_r:.2f}R")
    print(f"  Avg loss:        {avg_loss_r:.2f}R")
    if winners and losers:
        print(f"  Expectancy:      {(win_rate/100 * avg_win_r) + ((1-win_rate/100) * avg_loss_r):.2f}R/trade")
    print("=" * 50)

    if open_trades:
        print(f"\n  Open trades ({len(open_trades)}):")
        for t in open_trades:
            icon = "🟢" if t.direction == "long" else "🔴"
            print(f"    {icon} {t.id}  {t.strategy}  Score:{t.score}")

    if closed:
        print(f"\n  Closed trades ({len(closed)}):")
        for t in closed:
            print(f"    {t.result_label()}  {t.symbol}  {t.closed_at[:10]}")
    print()
