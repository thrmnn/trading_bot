"""Rolling per-strategy performance tracker.

Tracks each strategy's win rate, expectancy, and streaks over a rolling window.
Auto-adjusts minimum score thresholds based on recent performance.
Persists state to JSON (same pattern as drawdown.py).
"""
from __future__ import annotations

import json
import os
from dataclasses import dataclass, asdict
from datetime import datetime

from config import STRATEGY_MIN_SCORES, MIN_SETUP_SCORE, STRATEGY_LOOKBACK_TRADES

STATE_FILE = os.path.join(os.path.dirname(__file__), "strategy_state.json")


@dataclass
class StrategyStats:
    """Rolling performance statistics for a single strategy."""

    strategy_name: str
    total_trades: int
    wins: int
    losses: int
    win_rate: float
    avg_win_r: float
    avg_loss_r: float
    expectancy: float
    current_streak: int          # positive = win streak, negative = loss streak
    base_min_score: int
    adjusted_min_score: int
    adjustment_reason: str


class StrategyTracker:
    """Tracks per-strategy performance over a rolling window and adjusts min scores."""

    def __init__(self, state_file: str | None = None):
        self._state_file = state_file or STATE_FILE
        self._state: dict = self._load_state()

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    def record_trade(self, strategy_name: str, won: bool, pnl_r: float) -> None:
        """Record a closed trade result for a strategy."""
        strategies = self._state.setdefault("strategies", {})
        entry = strategies.setdefault(strategy_name, {"trades": []})

        entry["trades"].append({
            "won": won,
            "pnl_r": round(pnl_r, 4),
            "timestamp": datetime.now().isoformat(),
        })

        # Trim to rolling window
        max_trades = STRATEGY_LOOKBACK_TRADES
        if len(entry["trades"]) > max_trades:
            entry["trades"] = entry["trades"][-max_trades:]

        self._state["last_updated"] = datetime.now().isoformat()
        self._save_state()

    def get_stats(self, strategy_name: str) -> StrategyStats:
        """Return rolling-window stats for a single strategy."""
        strategies = self._state.get("strategies", {})
        trades = strategies.get(strategy_name, {}).get("trades", [])
        return self._compute_stats(strategy_name, trades)

    def get_all_stats(self) -> list[StrategyStats]:
        """Return stats for every tracked strategy."""
        strategies = self._state.get("strategies", {})
        return [
            self._compute_stats(name, data.get("trades", []))
            for name, data in strategies.items()
        ]

    def get_adjusted_min_score(self, strategy_name: str) -> int:
        """Return the adjusted minimum score for a strategy.

        Rules:
        - Base score from STRATEGY_MIN_SCORES (falls back to MIN_SETUP_SCORE).
        - < 5 trades in window → use base score (insufficient data).
        - Win rate < 30% → base + 15 (cap 90).
        - Win rate < 40% → base + 10 (cap 90).
        - Win rate > 60% → base - 5 (floor 50).
        """
        stats = self.get_stats(strategy_name)
        return stats.adjusted_min_score

    def get_performance_report(self) -> str:
        """Formatted multi-line string for dashboard display."""
        all_stats = self.get_all_stats()
        if not all_stats:
            return "No strategy performance data yet."

        lines = ["Strategy Performance (rolling window)", "-" * 45]
        for s in all_stats:
            streak_str = f"+{s.current_streak}W" if s.current_streak > 0 else (
                f"{s.current_streak}L" if s.current_streak < 0 else "0"
            )
            lines.append(
                f"  {s.strategy_name:<22} "
                f"{s.total_trades:>3} trades | "
                f"WR {s.win_rate:5.1f}% | "
                f"Exp {s.expectancy:+.2f}R | "
                f"Streak {streak_str:>4} | "
                f"Min {s.adjusted_min_score}"
            )
            if s.adjustment_reason:
                lines.append(f"    -> {s.adjustment_reason}")
        return "\n".join(lines)

    # ------------------------------------------------------------------
    # State persistence (mirrors drawdown.py pattern)
    # ------------------------------------------------------------------

    def _save_state(self) -> None:
        os.makedirs(os.path.dirname(self._state_file) or ".", exist_ok=True)
        with open(self._state_file, "w") as f:
            json.dump(self._state, f, indent=2)

    def _load_state(self) -> dict:
        if not os.path.exists(self._state_file):
            return {"strategies": {}, "last_updated": ""}
        try:
            with open(self._state_file) as f:
                return json.load(f)
        except (json.JSONDecodeError, IOError):
            return {"strategies": {}, "last_updated": ""}

    # ------------------------------------------------------------------
    # Internal helpers
    # ------------------------------------------------------------------

    def _compute_stats(self, strategy_name: str, trades: list[dict]) -> StrategyStats:
        """Build a StrategyStats from raw trade records."""
        base_score = STRATEGY_MIN_SCORES.get(strategy_name, MIN_SETUP_SCORE)

        total = len(trades)
        wins = sum(1 for t in trades if t["won"])
        losses = total - wins

        win_rate = (wins / total * 100) if total > 0 else 0.0

        win_pnls = [t["pnl_r"] for t in trades if t["won"]]
        loss_pnls = [t["pnl_r"] for t in trades if not t["won"]]
        avg_win_r = (sum(win_pnls) / len(win_pnls)) if win_pnls else 0.0
        avg_loss_r = (sum(loss_pnls) / len(loss_pnls)) if loss_pnls else 0.0

        # Expectancy: (win_rate * avg_win) + (loss_rate * avg_loss)
        if total > 0:
            expectancy = (win_rate / 100 * avg_win_r) + ((1 - win_rate / 100) * avg_loss_r)
        else:
            expectancy = 0.0

        # Current streak
        current_streak = 0
        for t in reversed(trades):
            if current_streak == 0:
                current_streak = 1 if t["won"] else -1
            elif t["won"] and current_streak > 0:
                current_streak += 1
            elif not t["won"] and current_streak < 0:
                current_streak -= 1
            else:
                break

        # Score adjustment
        adjusted_score, reason = self._calc_adjustment(base_score, total, win_rate)

        return StrategyStats(
            strategy_name=strategy_name,
            total_trades=total,
            wins=wins,
            losses=losses,
            win_rate=round(win_rate, 2),
            avg_win_r=round(avg_win_r, 4),
            avg_loss_r=round(avg_loss_r, 4),
            expectancy=round(expectancy, 4),
            current_streak=current_streak,
            base_min_score=base_score,
            adjusted_min_score=adjusted_score,
            adjustment_reason=reason,
        )

    @staticmethod
    def _calc_adjustment(base_score: int, total_trades: int, win_rate: float) -> tuple[int, str]:
        """Calculate adjusted min score and human-readable reason."""
        if total_trades < 5:
            return base_score, "Insufficient data (<5 trades)"

        if win_rate < 30:
            adjusted = min(base_score + 15, 90)
            return adjusted, f"Win rate {win_rate:.0f}% < 30% — score raised by +15"
        if win_rate < 40:
            adjusted = min(base_score + 10, 90)
            return adjusted, f"Win rate {win_rate:.0f}% < 40% — score raised by +10"
        if win_rate > 60:
            adjusted = max(base_score - 5, 50)
            return adjusted, f"Win rate {win_rate:.0f}% > 60% — score lowered by -5"

        return base_score, ""
