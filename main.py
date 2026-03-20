"""Trading Signal Bot — main entry point.

Usage:
    python main.py --scan              # Full scan of all markets
    python main.py --scan --market crypto   # Scan crypto only
    python main.py --scan --dry-run    # Scan without sending alerts or logging
    python main.py --scan --paper      # Scan + auto-open paper trades for all signals
    python main.py --scan --execute    # Scan + execute approved signals on exchange
    python main.py --status            # Show paper trading P&L summary
    python main.py --close <trade_id> <exit_price> [--reason sl_hit|tp1_hit|tp2_hit|tp3_hit]
    python main.py --kill              # Emergency shutdown: cancel all orders & close all positions
"""

from __future__ import annotations

import argparse
import signal
import sys

from bot.scanner import scan_market, format_scan_report
from bot.notifier import send_alert, send_scan_summary
from bot.watchlist import update_obsidian_watchlist
from journal.logger import log_signal_to_journal, log_scan_summary
from paper.tracker import open_paper_trade, close_paper_trade, print_summary
from config import WATCHLIST
from config_validator import validate_or_exit


def _setup_shutdown_handlers() -> None:
    """Register SIGTERM/SIGINT handlers that attempt to cancel open orders."""

    def _shutdown(signum: int, frame: object) -> None:
        sig_name = signal.Signals(signum).name
        print(f"\n[shutdown] Received {sig_name} — attempting graceful shutdown...")
        try:
            from config import LIVE_EXECUTION_ENABLED
            if LIVE_EXECUTION_ENABLED:
                from bot.executor import ExchangeExecutor
                executor = ExchangeExecutor()
                summary = executor.emergency_shutdown()
                cancelled = sum(r.get("orders_cancelled", 0) for r in summary.values())
                print(f"[shutdown] Cancelled {cancelled} pending orders")
        except Exception as exc:
            print(f"[shutdown] Error during shutdown: {exc}")
        print("[shutdown] Graceful shutdown complete.")
        raise SystemExit(0)

    signal.signal(signal.SIGTERM, _shutdown)
    signal.signal(signal.SIGINT, _shutdown)


def run_scan(
    market: str | None = None,
    dry_run: bool = False,
    paper: bool = False,
    execute: bool = False,
) -> int:
    """Run the market scanner and process results."""
    print("=" * 60)
    print("  TRADING SIGNAL BOT — Pre-Market Scan")
    if paper:
        print("  [PAPER TRADE MODE]")
    if execute:
        from config import LIVE_EXECUTION_ENABLED, TESTNET_MODE
        mode_label = "LIVE" if LIVE_EXECUTION_ENABLED else "DRY RUN"
        net_label = "TESTNET" if TESTNET_MODE else "MAINNET"
        print(f"  [EXECUTE MODE — {mode_label} / {net_label}]")
    print("=" * 60)

    from risk.drawdown import DrawdownGuard
    guard = DrawdownGuard()
    halted, halt_reason = guard.is_halted()
    if halted:
        print(f"\n🔴 TRADING HALTED: {halt_reason}")
        print("No new signals will be processed today.")
        if not dry_run:
            from bot.notifier import send_alert
            # Just print — no scan needed
            return 0
    mult = guard.sizing_multiplier()
    if mult < 1.0:
        print(f"\n⚠️  Size multiplier: {mult}x (drawdown protection active)")
    print(f"[guard] {guard.status_str()}\n")

    if market:
        total_symbols = len(WATCHLIST[market]["symbols"])
    else:
        total_symbols = sum(len(v["symbols"]) for v in WATCHLIST.values())

    print(f"\nScanning {total_symbols} symbols across {'all markets' if not market else market}...\n")

    signals = scan_market(market)

    report = format_scan_report(signals)
    print(f"\n{'='*60}")
    print(report)
    print(f"{'='*60}\n")

    if dry_run:
        print("[DRY RUN] Skipping alerts, journal, and paper trades.")
        return len(signals)

    # Update Obsidian watchlist with current signals
    update_obsidian_watchlist(signals)

    # Initialize executor if --execute is requested
    executor = None
    if execute:
        from bot.executor import ExchangeExecutor
        executor = ExchangeExecutor()

    execution_results = []

    for signal, position in signals:
        if position.approved:
            send_alert(signal, position)
            log_signal_to_journal(signal, position)
            if paper:
                open_paper_trade(signal, position)
            if execute and executor is not None:
                result = executor.execute_signal(signal, position)
                execution_results.append(result)
                print(f"\n{result}")
        else:
            print(f"[main] Skipping {signal.symbol}: {position.rejection_reason}")

    send_scan_summary(total_symbols, len(signals))
    log_scan_summary(total_symbols, signals)

    if paper and signals:
        print(f"\n[paper] {sum(1 for s, p in signals if p.approved)} paper trade(s) opened.")
        print_summary()

    if execute and execution_results:
        placed = sum(1 for r in execution_results if r.status in ("placed", "filled"))
        dry = sum(1 for r in execution_results if r.status == "dry_run")
        failed = sum(1 for r in execution_results if r.status == "failed")
        print(f"\n[execute] Results: {placed} placed, {dry} dry-run, {failed} failed")

    return len(signals)


def main():
    _setup_shutdown_handlers()
    parser = argparse.ArgumentParser(description="Trading Signal Bot")
    parser.add_argument("--scan", action="store_true", help="Run market scanner")
    parser.add_argument("--market", type=str, choices=["crypto", "forex", "gold"], help="Scan specific market")
    parser.add_argument("--dry-run", action="store_true", help="Scan without sending alerts or logging")
    parser.add_argument("--paper", action="store_true", help="Auto-open paper trades for all signals")
    parser.add_argument("--status", action="store_true", help="Show paper trading P&L summary")
    parser.add_argument("--close", nargs=2, metavar=("TRADE_ID", "EXIT_PRICE"),
                        help="Close a paper trade: --close <id> <price>")
    parser.add_argument("--reason", type=str, default="closed",
                        choices=["sl_hit", "tp1_hit", "tp2_hit", "tp3_hit", "closed"],
                        help="Reason for closing (used with --close)")
    parser.add_argument("--notes", type=str, default="", help="Notes for closing a trade")
    parser.add_argument("--execute", action="store_true",
                        help="Execute approved signals on exchange (requires --scan)")
    parser.add_argument("--kill", action="store_true",
                        help="Emergency shutdown: cancel all orders and close all positions")
    parser.add_argument("--reconcile", action="store_true",
                        help="Compare exchange state vs paper tracker")
    parser.add_argument("--strategy-report", action="store_true",
                        help="Show per-strategy rolling performance report")
    parser.add_argument("--correlation-report", action="store_true",
                        help="Show portfolio correlation matrix")

    args = parser.parse_args()

    from bot.log import setup_logging
    setup_logging()
    validate_or_exit()

    if args.kill:
        print("=" * 60)
        print("  EMERGENCY SHUTDOWN")
        print("=" * 60)
        try:
            from bot.executor import ExchangeExecutor
            executor = ExchangeExecutor()
        except Exception as exc:
            print(f"[kill] Failed to initialize ExchangeExecutor: {exc}")
            print("[kill] Cannot cancel orders or close positions without a valid exchange connection.")
            sys.exit(1)
        summary = executor.emergency_shutdown()
        for symbol, result in summary.items():
            cancelled = result["orders_cancelled"]
            closed = result["position_closed"]
            errors = result["errors"]
            if cancelled > 0 or closed or errors:
                print(f"  {symbol}: cancelled={cancelled} closed={closed} errors={errors}")
        print("Shutdown complete.")
        return

    if args.status:
        from risk.drawdown import DrawdownGuard
        guard = DrawdownGuard()
        print(guard.status_str())
        print()
        print_summary()
        return

    if args.close:
        trade_id, exit_price_str = args.close
        try:
            exit_price = float(exit_price_str)
        except ValueError:
            print(f"Invalid exit price: {exit_price_str}")
            sys.exit(1)
        closed_trade = close_paper_trade(trade_id, exit_price, args.reason, args.notes)
        if closed_trade and closed_trade.pnl_usd != 0:
            from risk.drawdown import DrawdownGuard
            DrawdownGuard().record_trade_result(closed_trade.pnl_usd)
        print_summary()
        return

    if args.strategy_report:
        from risk.strategy_tracker import StrategyTracker
        print(StrategyTracker().get_performance_report())
        return

    if args.correlation_report:
        from risk.correlation import CorrelationGuard
        print(CorrelationGuard().get_portfolio_correlation_report())
        return

    if args.reconcile:
        from bot.reconciler import run_reconciliation
        run_reconciliation()
        return

    if not args.scan:
        parser.print_help()
        sys.exit(1)

    run_scan(market=args.market, dry_run=args.dry_run, paper=args.paper, execute=args.execute)


if __name__ == "__main__":
    main()
