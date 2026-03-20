"""Run backtests from CLI.

Usage:
    python backtest/run.py                    # Backtest all symbols
    python backtest/run.py --symbol BTC/USDT  # Single symbol
    python backtest/run.py --days 180          # Last 180 days only
    python backtest/run.py --optimize          # Walk-forward optimization
    python backtest/run.py --optimize --symbols BTC/USDT ETH/USDT
"""

from __future__ import annotations

import sys
import os
sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))

import argparse
from backtest.engine import run_backtest
from backtest.report import print_report
from config import WATCHLIST


def main():
    parser = argparse.ArgumentParser(description="Trading Bot Backtest")
    parser.add_argument("--symbol", type=str, help="Single symbol to backtest (e.g. BTC/USDT)")
    parser.add_argument("--market", type=str, choices=["crypto", "forex", "gold"])
    parser.add_argument("--days", type=int, default=365, help="Lookback days (default: 365)")
    parser.add_argument("--min-score", type=int, default=65, help="Min signal score (default: 65)")

    # Walk-forward optimization flags
    parser.add_argument("--optimize", action="store_true", help="Run walk-forward parameter optimization")
    parser.add_argument("--symbols", nargs="+", default=["BTC/USDT", "ETH/USDT", "SOL/USDT"],
                        help="Symbols for optimization (default: BTC/USDT ETH/USDT SOL/USDT)")
    parser.add_argument("--train-days", type=int, default=180, help="Training window in days (default: 180)")
    parser.add_argument("--test-days", type=int, default=60, help="Test window in days (default: 60)")
    parser.add_argument("--windows", type=int, default=3, help="Number of walk-forward windows (default: 3)")
    parser.add_argument("--export", type=str, default=None, help="Export optimization report to markdown file")

    args = parser.parse_args()

    # --- Walk-forward optimization mode ---
    if args.optimize:
        from backtest.optimizer import WalkForwardOptimizer

        print("[optimizer] Starting walk-forward optimization...")
        print(f"[optimizer] Symbols: {args.symbols}")
        print(f"[optimizer] Windows: {args.windows} (train={args.train_days}d / test={args.test_days}d)")

        optimizer = WalkForwardOptimizer(
            symbols=args.symbols,
            train_days=args.train_days,
            test_days=args.test_days,
            n_windows=args.windows,
        )
        result = optimizer.optimize()

        export_path = args.export or "backtest/optimization_report.md"
        optimizer.export_report(result, export_path)
        return

    # --- Standard backtest mode ---
    all_trades = []

    if args.symbol:
        # Find exchange for this symbol
        exchange_id = "binance"
        for mtype, config in WATCHLIST.items():
            if args.symbol in config["symbols"]:
                exchange_id = config["exchange"]
                break
        trades = run_backtest(args.symbol, exchange_id, lookback_days=args.days, min_score=args.min_score)
        all_trades.extend(trades)
        print_report(trades, args.symbol)
    else:
        # All symbols
        markets = WATCHLIST if not args.market else {args.market: WATCHLIST[args.market]}
        for mtype, config in markets.items():
            print(f"\n[backtest] === {mtype.upper()} ===")
            for symbol in config["symbols"]:
                trades = run_backtest(symbol, config["exchange"], lookback_days=args.days, min_score=args.min_score)
                all_trades.extend(trades)

        if all_trades:
            print_report(all_trades, "ALL SYMBOLS")

if __name__ == "__main__":
    main()
