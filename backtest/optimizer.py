"""Walk-forward parameter optimization for backtesting.

Splits historical data into rolling train/test windows, finds the best
parameter combination on each in-sample period, then validates on
the out-of-sample period.  This guards against overfitting.

Usage (standalone):
    python backtest/optimizer.py --symbols BTC/USDT ETH/USDT
"""

from __future__ import annotations

import sys
import os
sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))

import itertools
import statistics
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from typing import Any

import config as cfg
from backtest.engine import run_backtest, BacktestTrade
from bot.log import get_logger

logger = get_logger(__name__)


# ---------------------------------------------------------------------------
# Data classes
# ---------------------------------------------------------------------------

@dataclass
class WindowResult:
    """Results for a single walk-forward window."""

    window_num: int
    train_period: tuple[str, str]   # (start, end) ISO dates
    test_period: tuple[str, str]
    best_train_params: dict
    train_expectancy: float
    test_expectancy: float          # out-of-sample
    test_win_rate: float
    degradation: float              # (train - test) / |train| if train != 0


@dataclass
class OptimizationResult:
    """Aggregate results across all walk-forward windows."""

    param_grid_size: int
    windows: list[WindowResult]
    best_params: dict               # best across all OOS windows
    oos_expectancy: float           # average out-of-sample expectancy
    oos_win_rate: float
    oos_profit_factor: float
    robustness_score: float         # 0-1: consistency across windows


# ---------------------------------------------------------------------------
# Config override context manager
# ---------------------------------------------------------------------------

@contextmanager
def _override_config(params: dict):
    """Temporarily patch config module attributes, restoring on exit."""
    originals = {}
    for key, value in params.items():
        attr = key.upper()
        if hasattr(cfg, attr):
            originals[attr] = getattr(cfg, attr)
            setattr(cfg, attr, value)
    try:
        yield
    finally:
        for attr, value in originals.items():
            setattr(cfg, attr, value)


# ---------------------------------------------------------------------------
# Helper: compute stats from a trade list
# ---------------------------------------------------------------------------

def _compute_stats(trades: list[BacktestTrade]) -> dict:
    """Return expectancy, win_rate, and profit_factor for a list of trades."""
    closed = [t for t in trades if t.outcome != "open"]
    if not closed:
        return {"expectancy": 0.0, "win_rate": 0.0, "profit_factor": 0.0}

    winners = [t for t in closed if t.pnl_r > 0]
    losers = [t for t in closed if t.pnl_r <= 0]

    win_rate = len(winners) / len(closed) * 100 if closed else 0.0
    avg_win = sum(t.pnl_r for t in winners) / len(winners) if winners else 0.0
    avg_loss = sum(t.pnl_r for t in losers) / len(losers) if losers else -1.0
    expectancy = (win_rate / 100 * avg_win) + ((1 - win_rate / 100) * avg_loss)

    gross_wins = sum(t.pnl_r for t in closed if t.pnl_r > 0)
    gross_losses = abs(sum(t.pnl_r for t in closed if t.pnl_r < 0))
    profit_factor = gross_wins / gross_losses if gross_losses > 0 else float("inf")

    return {
        "expectancy": round(expectancy, 4),
        "win_rate": round(win_rate, 2),
        "profit_factor": round(profit_factor, 4),
    }


# ---------------------------------------------------------------------------
# WalkForwardOptimizer
# ---------------------------------------------------------------------------

class WalkForwardOptimizer:
    """Walk-forward parameter optimizer for trading strategies."""

    def __init__(
        self,
        symbols: list[str],
        train_days: int = 180,
        test_days: int = 60,
        n_windows: int = 3,
    ):
        self.symbols = symbols
        self.train_days = train_days
        self.test_days = test_days
        self.n_windows = n_windows

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    def generate_param_grid(self) -> list[dict]:
        """Return a list of parameter dicts to evaluate.

        Default grid (60 combinations):
            min_setup_score: [55, 60, 65, 70, 75]
            min_rr_ratio:    [2.0, 2.5, 3.0, 3.5]
            min_confluence:  [1, 2, 3]
        """
        values = {
            "min_setup_score": [55, 60, 65, 70, 75],
            "min_rr_ratio": [2.0, 2.5, 3.0, 3.5],
            "min_confluence": [1, 2, 3],
        }
        keys = list(values.keys())
        combos = list(itertools.product(*[values[k] for k in keys]))
        return [dict(zip(keys, combo)) for combo in combos]

    def compute_windows(self, anchor: datetime | None = None) -> list[dict]:
        """Build the list of train/test date-range dicts.

        Works backwards from *anchor* (default: today).  Each window is::

            { "train_start", "train_end", "test_start", "test_end" }

        All values are ``datetime.date`` instances.
        """
        if anchor is None:
            anchor = datetime.now(timezone.utc)
        anchor_date = anchor.date() if isinstance(anchor, datetime) else anchor

        windows: list[dict] = []
        window_span = self.train_days + self.test_days

        for i in range(self.n_windows):
            offset = (self.n_windows - 1 - i) * self.test_days
            test_end = anchor_date - timedelta(days=offset)
            test_start = test_end - timedelta(days=self.test_days)
            train_end = test_start
            train_start = train_end - timedelta(days=self.train_days)

            windows.append({
                "train_start": train_start,
                "train_end": train_end,
                "test_start": test_start,
                "test_end": test_end,
            })
        return windows

    def optimize(self, param_grid: list[dict] | None = None) -> OptimizationResult:
        """Run walk-forward optimization and return aggregate results."""
        if param_grid is None:
            param_grid = self.generate_param_grid()

        windows = self.compute_windows()
        window_results: list[WindowResult] = []

        # Collect per-param OOS expectancy sums for final ranking
        oos_by_params: dict[str, list[float]] = {}

        for w_idx, w in enumerate(windows):
            logger.info("=== Window %d/%d ===", w_idx + 1, self.n_windows)
            logger.info("  Train: %s -> %s", w['train_start'], w['train_end'])
            logger.info("  Test:  %s -> %s", w['test_start'], w['test_end'])

            # --- In-sample: evaluate every param combo ----------------
            best_train_exp = -999.0
            best_params: dict = param_grid[0]

            for params in param_grid:
                train_trades = self._run_window(
                    params,
                    w["train_start"],
                    w["train_end"],
                )
                stats = _compute_stats(train_trades)
                if stats["expectancy"] > best_train_exp:
                    best_train_exp = stats["expectancy"]
                    best_params = params

            # --- Out-of-sample: validate best params ------------------
            test_trades = self._run_window(
                best_params,
                w["test_start"],
                w["test_end"],
            )
            test_stats = _compute_stats(test_trades)

            degradation = 0.0
            if best_train_exp != 0:
                degradation = round(
                    (best_train_exp - test_stats["expectancy"]) / abs(best_train_exp),
                    4,
                )

            wr = WindowResult(
                window_num=w_idx + 1,
                train_period=(str(w["train_start"]), str(w["train_end"])),
                test_period=(str(w["test_start"]), str(w["test_end"])),
                best_train_params=best_params,
                train_expectancy=best_train_exp,
                test_expectancy=test_stats["expectancy"],
                test_win_rate=test_stats["win_rate"],
                degradation=degradation,
            )
            window_results.append(wr)

            key = _params_key(best_params)
            oos_by_params.setdefault(key, []).append(test_stats["expectancy"])

            logger.info("  Best train params: %s", best_params)
            logger.info("  Train expectancy:  %+.4fR", best_train_exp)
            logger.info("  OOS expectancy:    %+.4fR", test_stats['expectancy'])
            logger.info("  OOS win rate:      %.1f%%", test_stats['win_rate'])
            logger.info("  Degradation:       %.2f%%", degradation * 100)

        # --- Aggregate ------------------------------------------------
        # Best params = those with highest mean OOS expectancy
        overall_best_key = max(oos_by_params, key=lambda k: statistics.mean(oos_by_params[k]))
        # Convert key back to dict
        overall_best_params = _key_to_params(overall_best_key)

        oos_expectations = [w.test_expectancy for w in window_results]
        oos_win_rates = [w.test_win_rate for w in window_results]

        # Combine all OOS test trades for profit factor
        all_oos_trades: list[BacktestTrade] = []
        for w_idx, w in enumerate(windows):
            wr = window_results[w_idx]
            trades = self._run_window(
                wr.best_train_params,
                w["test_start"],
                w["test_end"],
            )
            all_oos_trades.extend(trades)
        all_oos_stats = _compute_stats(all_oos_trades)

        robustness = _compute_robustness(window_results)

        result = OptimizationResult(
            param_grid_size=len(param_grid),
            windows=window_results,
            best_params=overall_best_params,
            oos_expectancy=round(statistics.mean(oos_expectations), 4) if oos_expectations else 0.0,
            oos_win_rate=round(statistics.mean(oos_win_rates), 2) if oos_win_rates else 0.0,
            oos_profit_factor=all_oos_stats["profit_factor"],
            robustness_score=robustness,
        )

        self._print_summary(result)
        return result

    def export_report(self, result: OptimizationResult, path: str) -> None:
        """Export optimization results as a Markdown file."""
        lines = [
            "# Walk-Forward Optimization Report",
            "",
            f"**Date:** {datetime.now(timezone.utc).strftime('%Y-%m-%d %H:%M UTC')}",
            f"**Symbols:** {', '.join(self.symbols)}",
            f"**Windows:** {self.n_windows} (train={self.train_days}d / test={self.test_days}d)",
            f"**Grid size:** {result.param_grid_size} parameter combinations",
            "",
            "---",
            "",
            "## Aggregate Results",
            "",
            f"| Metric | Value |",
            f"|--------|-------|",
            f"| Best params | `{result.best_params}` |",
            f"| OOS expectancy | {result.oos_expectancy:+.4f}R/trade |",
            f"| OOS win rate | {result.oos_win_rate:.1f}% |",
            f"| OOS profit factor | {result.oos_profit_factor:.2f} |",
            f"| Robustness score | {result.robustness_score:.2f} |",
            "",
            "---",
            "",
            "## Per-Window Results",
            "",
            "| Window | Train Period | Test Period | Best Params | Train Exp | OOS Exp | OOS WR | Degradation |",
            "|--------|-------------|------------|-------------|-----------|---------|--------|-------------|",
        ]

        for w in result.windows:
            params_str = ", ".join(f"{k}={v}" for k, v in w.best_train_params.items())
            lines.append(
                f"| {w.window_num} "
                f"| {w.train_period[0]} - {w.train_period[1]} "
                f"| {w.test_period[0]} - {w.test_period[1]} "
                f"| {params_str} "
                f"| {w.train_expectancy:+.4f}R "
                f"| {w.test_expectancy:+.4f}R "
                f"| {w.test_win_rate:.1f}% "
                f"| {w.degradation:.1%} |"
            )

        lines += [
            "",
            "---",
            "",
            "## Interpretation",
            "",
            f"- **Robustness {result.robustness_score:.2f}**: ",
        ]
        if result.robustness_score >= 0.7:
            lines[-1] += "Results are consistent across windows. Parameters are likely robust."
        elif result.robustness_score >= 0.4:
            lines[-1] += "Some inconsistency across windows. Use with caution."
        else:
            lines[-1] += "High variance across windows. Parameters may be overfit."

        if result.oos_expectancy > 0:
            lines.append(f"- Positive OOS expectancy ({result.oos_expectancy:+.4f}R) suggests the strategy has an edge.")
        else:
            lines.append(f"- Negative OOS expectancy ({result.oos_expectancy:+.4f}R) — strategy may not have a reliable edge.")

        lines.append("")

        os.makedirs(os.path.dirname(path) if os.path.dirname(path) else ".", exist_ok=True)
        with open(path, "w") as f:
            f.write("\n".join(lines))
        logger.info("Report exported to %s", path)

    # ------------------------------------------------------------------
    # Internal helpers
    # ------------------------------------------------------------------

    def _run_single_backtest(
        self,
        symbol: str,
        params: dict,
        start_date: datetime | Any,
        end_date: datetime | Any,
    ) -> list[BacktestTrade]:
        """Run a backtest for *symbol* with custom params over a date range.

        Translates the date range into ``lookback_days`` and applies
        ``min_setup_score`` via config override.
        """
        if hasattr(start_date, "isoformat"):
            start_dt = datetime.combine(start_date, datetime.min.time()) if not isinstance(start_date, datetime) else start_date
        else:
            start_dt = datetime.fromisoformat(str(start_date))

        if hasattr(end_date, "isoformat"):
            end_dt = datetime.combine(end_date, datetime.min.time()) if not isinstance(end_date, datetime) else end_date
        else:
            end_dt = datetime.fromisoformat(str(end_date))

        lookback_days = (end_dt - start_dt).days
        if lookback_days <= 0:
            return []

        min_score = params.get("min_setup_score", cfg.MIN_SETUP_SCORE)

        # Determine exchange for symbol
        exchange_id = "binance"
        for _mtype, wl_cfg in cfg.WATCHLIST.items():
            if symbol in wl_cfg["symbols"]:
                exchange_id = wl_cfg["exchange"]
                break

        config_overrides = {}
        if "min_rr_ratio" in params:
            config_overrides["min_rr_ratio"] = params["min_rr_ratio"]
        if "min_confluence" in params:
            config_overrides["min_confluence"] = params["min_confluence"]
        if "min_setup_score" in params:
            config_overrides["min_setup_score"] = params["min_setup_score"]

        with _override_config(config_overrides):
            trades = run_backtest(
                symbol=symbol,
                exchange_id=exchange_id,
                timeframe="4h",
                lookback_days=lookback_days,
                min_score=min_score,
            )
        return trades

    def _run_window(
        self,
        params: dict,
        start_date: Any,
        end_date: Any,
    ) -> list[BacktestTrade]:
        """Run backtests for all symbols with the given params over a period."""
        all_trades: list[BacktestTrade] = []
        for symbol in self.symbols:
            trades = self._run_single_backtest(symbol, params, start_date, end_date)
            all_trades.extend(trades)
        return all_trades

    @staticmethod
    def _print_summary(result: OptimizationResult) -> None:
        """Log a human-readable summary table."""
        sep = "=" * 65
        logger.info(sep)
        logger.info("  WALK-FORWARD OPTIMIZATION RESULTS")
        logger.info(sep)
        logger.info("  Grid size:        %d combinations", result.param_grid_size)
        logger.info("  Windows:          %d", len(result.windows))
        logger.info("  Best params:      %s", result.best_params)
        logger.info("  OOS expectancy:   %+.4fR/trade", result.oos_expectancy)
        logger.info("  OOS win rate:     %.1f%%", result.oos_win_rate)
        logger.info("  OOS profit factor:%.2f", result.oos_profit_factor)
        logger.info("  Robustness:       %.2f", result.robustness_score)

        header = f"  {'Win':>3} | {'Train Period':<25} | {'Test Period':<25} | {'Train Exp':>10} | {'OOS Exp':>10} | {'OOS WR':>7} | {'Degrad':>7}"
        logger.info(header)
        logger.info("  %s", "-" * len(header.strip()))

        for w in result.windows:
            t_period = f"{w.train_period[0]} - {w.train_period[1]}"
            o_period = f"{w.test_period[0]} - {w.test_period[1]}"
            logger.info(
                "  %3d | %-25s | %-25s | %+10.4f | %+10.4f | %6.1f%% | %6.1f%%",
                w.window_num, t_period, o_period,
                w.train_expectancy, w.test_expectancy,
                w.test_win_rate, w.degradation * 100,
            )
        logger.info(sep)


# ---------------------------------------------------------------------------
# Utility functions (module-level)
# ---------------------------------------------------------------------------

def _params_key(params: dict) -> str:
    """Convert a params dict to a hashable string key."""
    return "|".join(f"{k}={v}" for k, v in sorted(params.items()))


def _key_to_params(key: str) -> dict:
    """Reverse of ``_params_key``."""
    params: dict[str, Any] = {}
    for part in key.split("|"):
        k, v = part.split("=", 1)
        # Coerce back to numeric types
        try:
            v_parsed: Any = int(v)
        except ValueError:
            try:
                v_parsed = float(v)
            except ValueError:
                v_parsed = v
        params[k] = v_parsed
    return params


def _compute_robustness(window_results: list[WindowResult]) -> float:
    """Compute a 0-1 robustness score from per-window OOS expectancy.

    Measures consistency:
        1. What fraction of windows are profitable?  (50% weight)
        2. How low is the coefficient of variation?   (30% weight)
        3. How small is the average degradation?      (20% weight)
    """
    if not window_results:
        return 0.0

    expectations = [w.test_expectancy for w in window_results]
    degradations = [w.degradation for w in window_results]

    # 1. Fraction profitable
    n_profitable = sum(1 for e in expectations if e > 0)
    frac_profitable = n_profitable / len(expectations)

    # 2. Consistency (inverse coefficient of variation, capped)
    if len(expectations) >= 2 and statistics.mean(expectations) != 0:
        cv = statistics.stdev(expectations) / abs(statistics.mean(expectations))
        consistency = max(0.0, 1.0 - cv)  # 0 = wildly variable, 1 = perfectly consistent
    else:
        consistency = 0.5  # neutral when we can't compute

    # 3. Low degradation (average of 1 - |degradation|, capped at 0)
    avg_degrad = statistics.mean(abs(d) for d in degradations) if degradations else 0.0
    degrad_score = max(0.0, 1.0 - avg_degrad)

    robustness = 0.50 * frac_profitable + 0.30 * consistency + 0.20 * degrad_score
    return round(min(max(robustness, 0.0), 1.0), 4)


# ---------------------------------------------------------------------------
# Standalone CLI entry point
# ---------------------------------------------------------------------------

def _cli():
    """Minimal CLI for running optimization directly."""
    import argparse

    parser = argparse.ArgumentParser(description="Walk-forward parameter optimizer")
    parser.add_argument("--symbols", nargs="+", default=["BTC/USDT", "ETH/USDT", "SOL/USDT"])
    parser.add_argument("--train-days", type=int, default=180)
    parser.add_argument("--test-days", type=int, default=60)
    parser.add_argument("--windows", type=int, default=3)
    parser.add_argument("--export", type=str, default=None, help="Path for markdown report")
    args = parser.parse_args()

    opt = WalkForwardOptimizer(
        symbols=args.symbols,
        train_days=args.train_days,
        test_days=args.test_days,
        n_windows=args.windows,
    )
    result = opt.optimize()

    if args.export:
        opt.export_report(result, args.export)


if __name__ == "__main__":
    _cli()
