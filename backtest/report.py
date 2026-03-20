"""Backtest reporting — stats, win rate, expectancy."""

from __future__ import annotations

import statistics

from backtest.engine import BacktestTrade


def print_report(trades: list[BacktestTrade], symbol: str = "ALL") -> dict:
    """Print and return performance stats."""
    if not trades:
        print(f"[backtest] No trades to report for {symbol}")
        return {}

    total = len(trades)
    closed = [t for t in trades if t.outcome != "open"]
    winners = [t for t in closed if t.pnl_r > 0]
    losers = [t for t in closed if t.pnl_r <= 0]

    tp1_hits = [t for t in closed if t.outcome == "tp1"]
    tp2_hits = [t for t in closed if t.outcome == "tp2"]
    tp3_hits = [t for t in closed if t.outcome == "tp3"]
    sl_hits = [t for t in closed if t.outcome == "sl"]

    win_rate = len(winners) / len(closed) * 100 if closed else 0
    total_r = sum(t.pnl_r for t in closed)
    avg_win_r = sum(t.pnl_r for t in winners) / len(winners) if winners else 0
    avg_loss_r = sum(t.pnl_r for t in losers) / len(losers) if losers else -1
    expectancy = (win_rate/100 * avg_win_r) + ((1 - win_rate/100) * avg_loss_r) if closed else 0
    avg_hold = sum(t.candles_held for t in closed) / len(closed) if closed else 0

    # By strategy
    strategies = {}
    for t in closed:
        if t.strategy not in strategies:
            strategies[t.strategy] = {"wins": 0, "losses": 0, "total_r": 0}
        if t.pnl_r > 0:
            strategies[t.strategy]["wins"] += 1
        else:
            strategies[t.strategy]["losses"] += 1
        strategies[t.strategy]["total_r"] += t.pnl_r

    sep = "=" * 55
    print(f"\n{sep}")
    print(f"  BACKTEST RESULTS — {symbol}")
    print(f"{sep}")
    print(f"  Period:          {trades[0].signal_time[:10]} -> {trades[-1].signal_time[:10]}")
    print(f"  Total signals:   {total}  ({len(closed)} closed, {total-len(closed)} open)")
    print(f"  Win rate:        {win_rate:.1f}%  ({len(winners)}W / {len(losers)}L)")
    print(f"  TP breakdown:    TP1:{len(tp1_hits)}  TP2:{len(tp2_hits)}  TP3:{len(tp3_hits)}  SL:{len(sl_hits)}")
    print(f"  Total P&L:       {total_r:+.2f}R")
    print(f"  Avg win:         +{avg_win_r:.2f}R")
    print(f"  Avg loss:        {avg_loss_r:.2f}R")
    print(f"  Expectancy:      {expectancy:+.3f}R/trade")
    print(f"  Avg hold:        {avg_hold:.1f} candles ({avg_hold*4:.0f}h)")

    gross_wins = sum(t.pnl_r for t in closed if t.pnl_r > 0)
    gross_losses = abs(sum(t.pnl_r for t in closed if t.pnl_r < 0))
    profit_factor = gross_wins / gross_losses if gross_losses > 0 else float("inf")
    pnl_values = [t.pnl_r for t in closed]
    sharpe = (sum(pnl_values) / len(pnl_values)) / statistics.stdev(pnl_values) if len(pnl_values) > 2 else 0

    print(f"  Profit factor:   {profit_factor:.2f}")
    print(f"  Sharpe (trades): {sharpe:.2f}")

    if closed and hasattr(closed[-1], "equity_after") and closed[-1].equity_after > 0:
        print(f"  Final equity:    ${closed[-1].equity_after:,.0f} (started $7,500)")

    print(f"\n  By strategy:")
    for name, stats in strategies.items():
        total_s = stats["wins"] + stats["losses"]
        wr = stats["wins"] / total_s * 100 if total_s else 0
        print(f"    {name:<25} {wr:.0f}% WR  {stats['total_r']:+.2f}R  ({total_s} trades)")
    print(f"{sep}\n")

    return {
        "symbol": symbol,
        "total_trades": total,
        "closed": len(closed),
        "win_rate": win_rate,
        "total_r": total_r,
        "expectancy": expectancy,
        "avg_hold_candles": avg_hold,
        "profit_factor": profit_factor,
        "sharpe": sharpe,
        "final_equity": closed[-1].equity_after if closed else 7500.0,
    }
