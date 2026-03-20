"""Full backtest report across all 15 symbols.

Runs Wave 2 backtest engine across entire watchlist, generates markdown report
saved to Obsidian Business Vault.

Usage:
    python backtest/full_report.py          # All symbols, 365 days
    python backtest/full_report.py --days 90
    python backtest/full_report.py --dry-run  # Print only, no file save
"""
from __future__ import annotations
import sys, os, subprocess
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import argparse
from datetime import date
from collections import defaultdict

from backtest.engine import run_backtest, BacktestTrade
from config import WATCHLIST

REPORT_DIR = (
    "/mnt/c/Users/theoh/OneDrive/Documents/Obsidian Vaults/"
    "Ob_Business_Vault/Projects/Trading Bot"
)


def run_tests_first() -> bool:
    """Run pytest before backtest. Abort if tests fail."""
    print("[full_report] Running test suite first...")
    result = subprocess.run(
        [sys.executable, "-m", "pytest", "tests/", "-q", "--tb=no"],
        capture_output=True, text=True
    )
    if result.returncode != 0:
        print("[full_report] ❌ Tests failed — aborting backtest.")
        print(result.stdout[-1000:])
        return False
    passed = result.stdout.strip().split("\n")[-1]
    print(f"[full_report] ✅ Tests passed: {passed}")
    return True


def sparkline(values: list[float]) -> str:
    if not values:
        return ""
    chars = "▁▂▃▄▅▆▇█"
    mn, mx = min(values), max(values)
    rng = mx - mn or 1
    return "".join(chars[int((v - mn) / rng * (len(chars) - 1))] for v in values)


def run_full_backtest(days: int = 365) -> dict[str, list[BacktestTrade]]:
    """Run backtest for all symbols. Returns dict keyed by symbol."""
    results = {}
    for mtype, config in WATCHLIST.items():
        n_symbols = len(config['symbols'])
        print(f"\n[full_report] === {mtype.upper()} ({n_symbols} symbols) ===")
        for symbol in config["symbols"]:
            print(f"  Backtesting {symbol}...", end=" ", flush=True)
            trades = run_backtest(symbol, config["exchange"], lookback_days=days)
            results[symbol] = trades
            closed = [t for t in trades if t.outcome != "open"]
            if closed:
                wr = len([t for t in closed if t.pnl_r > 0]) / len(closed) * 100
                total_r = sum(t.pnl_r for t in closed)
                print(f"{len(trades)} signals, WR:{wr:.0f}%, {total_r:+.1f}R")
            else:
                print("no closed trades")
    return results


def generate_report(results: dict[str, list[BacktestTrade]], days: int) -> str:
    """Generate full markdown report."""
    today = date.today().isoformat()
    all_trades = [t for trades in results.values() for t in trades if t.outcome != "open"]

    # Per-symbol stats
    symbol_stats = {}
    for symbol, trades in results.items():
        closed = [t for t in trades if t.outcome != "open"]
        if not closed:
            symbol_stats[symbol] = {"wr": 0, "total_r": 0, "count": 0, "expectancy": 0}
            continue
        winners = [t for t in closed if t.pnl_r > 0]
        losers = [t for t in closed if t.pnl_r <= 0]
        wr = len(winners) / len(closed) * 100
        total_r = sum(t.pnl_r for t in closed)
        avg_w = sum(t.pnl_r for t in winners) / len(winners) if winners else 0
        avg_l = sum(t.pnl_r for t in losers) / len(losers) if losers else 0
        exp = (wr/100 * avg_w) + ((1 - wr/100) * avg_l)
        symbol_stats[symbol] = {"wr": wr, "total_r": total_r, "count": len(closed), "expectancy": exp}

    # Per-strategy stats
    strategy_stats = defaultdict(lambda: {"trades": [], "wins": 0, "losses": 0, "total_r": 0})
    for t in all_trades:
        strategy_stats[t.strategy]["trades"].append(t.pnl_r)
        if t.pnl_r > 0:
            strategy_stats[t.strategy]["wins"] += 1
            strategy_stats[t.strategy]["total_r"] += t.pnl_r
        else:
            strategy_stats[t.strategy]["losses"] += 1
            strategy_stats[t.strategy]["total_r"] += t.pnl_r

    # Overall
    total_closed = len(all_trades)
    overall_winners = [t for t in all_trades if t.pnl_r > 0]
    overall_wr = len(overall_winners) / total_closed * 100 if total_closed else 0
    overall_r = sum(t.pnl_r for t in all_trades)
    overall_exp = overall_r / total_closed if total_closed else 0

    # Equity curve
    equity = 7500.0
    equity_curve = []
    for t in sorted(all_trades, key=lambda x: x.signal_time):
        equity += t.pnl_r * (equity * 0.015)
        equity_curve.append(equity)

    final_equity = f"${equity_curve[-1]:,.0f}" if equity_curve else "$7,500"

    # Identify remove candidates (negative expectancy symbols)
    remove_candidates = [s for s, st in symbol_stats.items() if st["expectancy"] < -0.1 and st["count"] >= 3]
    top5 = sorted(symbol_stats.items(), key=lambda x: x[1]["expectancy"], reverse=True)[:5]

    spark = sparkline(equity_curve[-40:])

    md = f"""# Trading Bot Backtest Report — {today}

> Generated by `backtest/full_report.py` | Lookback: {days} days | Total signals: {total_closed}

## Summary

| Metric | Value |
|---|---|
| Period | {days} days |
| Symbols | {len(results)} |
| Total signals | {total_closed} |
| Win rate | {overall_wr:.1f}% |
| Total P&L | {overall_r:+.2f}R |
| Expectancy | {overall_exp:+.3f}R/trade |
| Final equity | {final_equity} (started $7,500) |

Equity curve: `{spark}`

## Per-Symbol Performance

| Symbol | Signals | WR | Total R | Expectancy | Flag |
|---|---|---|---|---|---|
"""
    top5_symbols = [s for s, _ in top5]
    for symbol, st in sorted(symbol_stats.items(), key=lambda x: x[1]["expectancy"], reverse=True):
        flag = "🔴 Remove" if symbol in remove_candidates else ("🟢 Top" if symbol in top5_symbols else "")
        cnt = st['count']
        wr = st['wr']
        tr = st['total_r']
        exp = st['expectancy']
        md += f"| {symbol} | {cnt} | {wr:.0f}% | {tr:+.2f}R | {exp:+.3f}R | {flag} |\n"

    md += """
## Per-Strategy Performance

| Strategy | Trades | WR | Total R |
|---|---|---|---|
"""
    for name, st in strategy_stats.items():
        total_s = st["wins"] + st["losses"]
        wr_s = st["wins"] / total_s * 100 if total_s else 0
        tr = st['total_r']
        md += f"| {name} | {total_s} | {wr_s:.0f}% | {tr:+.2f}R |\n"

    md += """
## Top 5 Symbols by Expectancy
"""
    for symbol, st in top5:
        exp = st['expectancy']
        cnt = st['count']
        wr = st['wr']
        md += f"- **{symbol}**: {exp:+.003f}R/trade ({cnt} signals, {wr:.0f}% WR)\n"

    if remove_candidates:
        md += """
## ⚠️ Remove Candidates (negative expectancy)
"""
        for s in remove_candidates:
            st = symbol_stats[s]
            exp = st['expectancy']
            md += f"- **{s}**: {exp:+.3f}R/trade — consider removing from watchlist\n"

    md += f"""
## Notes
- Backtest uses partial exits: 40% at TP1, 35% at TP2, 25% at TP3
- Breakeven set after TP1 hit
- Trailing stop activated after TP2 hit
- Time exit: 10 days (60 candles) maximum hold

---
*Generated: {today} | Bot version: Wave 3*
"""
    return md


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--days", type=int, default=365)
    parser.add_argument("--dry-run", action="store_true", help="Print report, do not save")
    parser.add_argument("--skip-tests", action="store_true")
    args = parser.parse_args()

    if not args.skip_tests:
        if not run_tests_first():
            sys.exit(1)

    n_symbols = sum(len(v['symbols']) for v in WATCHLIST.values())
    print(f"\n[full_report] Running full {args.days}-day backtest across {n_symbols} symbols...")
    results = run_full_backtest(days=args.days)
    report_md = generate_report(results, args.days)

    print("\n" + "=" * 55)
    print(report_md[:1500])  # Print first 1500 chars to console
    print("... (truncated)")
    print("=" * 55)

    if not args.dry_run:
        os.makedirs(REPORT_DIR, exist_ok=True)
        report_path = os.path.join(REPORT_DIR, f"Backtest-Report-{date.today().isoformat()}.md")
        with open(report_path, "w") as f:
            f.write(report_md)
        print(f"\n[full_report] ✅ Report saved to: {report_path}")
    else:
        print("\n[dry-run] Report not saved.")


if __name__ == "__main__":
    main()
