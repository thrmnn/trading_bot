"""Trading Bot Performance Dashboard.

Displays live status, open trades, recent performance, and system health.
Run: python dashboard.py
"""
from __future__ import annotations

import json
import os
import statistics
import sys
from datetime import datetime, date

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))


# ---------------------------------------------------------------------------
# Rendering helpers
# ---------------------------------------------------------------------------

def bar(value: float, max_val: float, width: int = 20, fill: str = "\u2588", empty: str = "\u2591") -> str:
    """Render a horizontal bar chart segment."""
    filled = int(min(value / max_val, 1.0) * width) if max_val > 0 else 0
    return fill * filled + empty * (width - filled)


def sparkline(values: list[float]) -> str:
    """ASCII sparkline from a list of values."""
    if not values:
        return ""
    chars = "\u2581\u2582\u2583\u2584\u2585\u2586\u2587\u2588"
    mn, mx = min(values), max(values)
    rng = mx - mn or 1
    return "".join(chars[int((v - mn) / rng * (len(chars) - 1))] for v in values)


def section(title: str, width: int = 60) -> str:
    pad = max(width - len(title) - 5, 1)
    return f"\n\u2554\u2550\u2550 {title} " + "\u2550" * pad + "\u2557"


def divider(width: int = 60) -> str:
    return "\u255a" + "\u2550" * (width - 2) + "\u255d"


def fmt_price(price: float) -> str:
    """Format a price with appropriate precision."""
    if price >= 1000:
        return f"${price:,.0f}"
    if price >= 1:
        return f"${price:,.2f}"
    return f"${price:,.4f}"


def fmt_pct(value: float) -> str:
    return f"{value:+.1f}%"


def color_r(r: float) -> str:
    """Return R-multiple with +/- prefix."""
    return f"{r:+.2f}R"


# ---------------------------------------------------------------------------
# Data loaders — thin wrappers to avoid import side-effects
# ---------------------------------------------------------------------------

def _load_paper_trades() -> list[dict]:
    path = os.path.join(os.path.dirname(__file__), "paper", "paper_trades.json")
    if not os.path.exists(path):
        return []
    with open(path) as f:
        return json.load(f)


def _load_drawdown_state() -> dict:
    path = os.path.join(os.path.dirname(__file__), "risk", "drawdown_state.json")
    defaults = {
        "equity_peak": 7500.0,
        "current_equity": 7500.0,
        "daily_pnl": 0.0,
        "daily_pnl_date": "",
        "consecutive_losses": 0,
        "halted_today": False,
        "halt_date": "",
    }
    if not os.path.exists(path):
        return defaults
    with open(path) as f:
        data = json.load(f)
    return {**defaults, **data}


def _load_config() -> dict:
    """Load key config values without triggering dotenv at import time."""
    return {
        "account_balance": float(os.getenv("ACCOUNT_BALANCE", "7500")),
        "max_risk_per_trade": float(os.getenv("MAX_RISK_PER_TRADE", "0.015")),
        "max_portfolio_risk": float(os.getenv("MAX_PORTFOLIO_RISK", "0.08")),
        "max_concurrent": 4,
        "max_daily_loss": 0.03,
        "max_consecutive_losses": 3,
        "drawdown_threshold": 0.08,
        "min_rr_ratio": 3.0,
    }


# ---------------------------------------------------------------------------
# Stat calculations
# ---------------------------------------------------------------------------

def compute_stats(trades: list[dict]) -> dict:
    """Compute performance statistics from trade dicts."""
    open_trades = [t for t in trades if t.get("status") in ("open", "tp1_hit", "tp2_hit")]
    closed = [t for t in trades if t.get("status") not in ("open", "tp1_hit", "tp2_hit")]

    winners = [t for t in closed if t.get("pnl_r", 0) > 0]
    losers = [t for t in closed if t.get("pnl_r", 0) <= 0]

    total_r = sum(t.get("pnl_r", 0) for t in closed)
    total_usd = sum(t.get("pnl_usd", 0) for t in closed)
    win_rate = len(winners) / len(closed) * 100 if closed else 0
    avg_win = sum(t["pnl_r"] for t in winners) / len(winners) if winners else 0
    avg_loss = sum(t["pnl_r"] for t in losers) / len(losers) if losers else 0
    expectancy = (win_rate / 100 * avg_win) + ((1 - win_rate / 100) * avg_loss) if closed else 0

    gross_wins = sum(t["pnl_r"] for t in closed if t["pnl_r"] > 0)
    gross_losses = abs(sum(t["pnl_r"] for t in closed if t["pnl_r"] < 0))
    profit_factor = gross_wins / gross_losses if gross_losses > 0 else float("inf")

    pnl_values = [t["pnl_r"] for t in closed]
    sharpe = 0.0
    if len(pnl_values) > 2:
        std = statistics.stdev(pnl_values)
        if std > 0:
            sharpe = (sum(pnl_values) / len(pnl_values)) / std

    # Equity curve from closed trades
    equity_curve: list[float] = []
    running = 0.0
    for t in closed:
        running += t.get("pnl_r", 0)
        equity_curve.append(running)

    # By strategy breakdown
    by_strategy: dict[str, dict] = {}
    for t in closed:
        s = t.get("strategy", "Unknown")
        if s not in by_strategy:
            by_strategy[s] = {"wins": 0, "losses": 0, "total_r": 0.0}
        if t["pnl_r"] > 0:
            by_strategy[s]["wins"] += 1
        else:
            by_strategy[s]["losses"] += 1
        by_strategy[s]["total_r"] += t["pnl_r"]

    # Best / worst
    best = max(closed, key=lambda t: t["pnl_r"]) if closed else None
    worst = min(closed, key=lambda t: t["pnl_r"]) if closed else None

    return {
        "open_trades": open_trades,
        "closed": closed,
        "winners": winners,
        "losers": losers,
        "total_r": total_r,
        "total_usd": total_usd,
        "win_rate": win_rate,
        "avg_win": avg_win,
        "avg_loss": avg_loss,
        "expectancy": expectancy,
        "profit_factor": profit_factor,
        "sharpe": sharpe,
        "equity_curve": equity_curve,
        "by_strategy": by_strategy,
        "best": best,
        "worst": worst,
        "pnl_values": pnl_values,
    }


# ---------------------------------------------------------------------------
# Dashboard sections
# ---------------------------------------------------------------------------

def print_header(W: int) -> None:
    now = datetime.now()
    print("\n" + "\u2550" * W)
    print(f"  \U0001f916 TRADING BOT DASHBOARD  \u2014  {now.strftime('%Y-%m-%d %H:%M')}")
    print("\u2550" * W)


def print_account_health(state: dict, cfg: dict, stats: dict, W: int) -> None:
    print(section("ACCOUNT HEALTH", W))

    equity = state["current_equity"]
    peak = state["equity_peak"]
    dd_pct = (peak - equity) / peak * 100 if peak > 0 else 0
    daily_pnl = state["daily_pnl"]
    consec = state["consecutive_losses"]
    halted = state["halted_today"]

    # Sizing multiplier logic (mirrors drawdown.py)
    dd_from_peak = (peak - equity) / peak if peak > 0 else 0
    if dd_from_peak >= cfg["drawdown_threshold"]:
        size_mult = 0.25
    elif consec >= cfg["max_consecutive_losses"]:
        size_mult = 0.5
    else:
        size_mult = 1.0

    open_risk = sum(t.get("risk_pct", 0) for t in stats["open_trades"])
    avail_risk = cfg["max_portfolio_risk"] - open_risk
    slots_used = len(stats["open_trades"])
    slots_max = cfg["max_concurrent"]

    print(f"\u2551  Equity      ${equity:>10,.0f}   Peak  ${peak:>10,.0f}")
    print(f"\u2551  Drawdown    {dd_pct:>10.1f}%   {bar(dd_pct, 10, 20)}  {'HALT' if dd_pct >= cfg['drawdown_threshold'] * 100 else 'OK'}")
    print(f"\u2551  Daily P&L   ${daily_pnl:>+10,.0f}   Consec losses: {consec}")
    halt_label = "  HALTED - no new trades" if halted else "  Active"
    print(f"\u2551  Size mult   {size_mult:>10.2f}x  {halt_label}")
    print(f"\u2551  Portfolio   {open_risk*100:>10.1f}%   risk used   ({avail_risk*100:.1f}% available)")
    print(f"\u2551  Positions   {slots_used:>10d}/{slots_max}     slots")
    print(divider(W))


def print_open_trades(stats: dict, W: int) -> None:
    open_trades = stats["open_trades"]
    print(section(f"OPEN TRADES ({len(open_trades)})", W))

    if not open_trades:
        print("\u2551  No open trades.")
        print(divider(W))
        return

    for t in open_trades:
        icon = "\U0001f7e2" if t["direction"] == "long" else "\U0001f534"
        sym = t["symbol"]
        strat = t["strategy"][:18]
        entry = t["entry"]
        sl = t["stop_loss"]
        tp1 = t["tp1"]
        risk = abs(entry - sl)
        rr = abs(tp1 - entry) / risk if risk > 0 else 0

        status_tag = t["status"].upper().replace("_", " ")
        be_tag = " [BE]" if t.get("breakeven_set") else ""
        trail_tag = f" [TR ${t['trailing_sl']:,.0f}]" if t.get("trailing_active") else ""

        partials = json.loads(t.get("partial_exits", "[]"))
        partial_r = sum(p.get("pnl_r", 0) for p in partials)
        partial_note = f"  partials: {color_r(partial_r)}" if partials else ""

        print(f"\u2551  {icon} {sym:<12} {strat:<18} Score:{t['score']}")
        print(f"\u2551     Entry {fmt_price(entry)}  SL {fmt_price(sl)}  TP1 {fmt_price(tp1)}  R:R 1:{rr:.1f}")
        print(f"\u2551     Status: {status_tag}{be_tag}{trail_tag}{partial_note}")
        print(f"\u2551     Risk ${t.get('risk_amount', 0):,.0f} ({t.get('risk_pct', 0)*100:.1f}%)  Units {t.get('units', 0):.4f}  Opened {t['opened_at'][:10]}")
        print("\u2551")

    print(divider(W))


def print_performance(stats: dict, W: int) -> None:
    closed = stats["closed"]
    print(section(f"PERFORMANCE ({len(closed)} closed)", W))

    if not closed:
        print("\u2551  No closed trades yet.")
        print(divider(W))
        return

    wr = stats["win_rate"]
    print(f"\u2551  Win rate       {wr:>6.0f}%   {bar(wr, 100, 20)}  ({len(stats['winners'])}W / {len(stats['losers'])}L)")
    print(f"\u2551  Total P&L      {stats['total_r']:>+6.2f}R  (${stats['total_usd']:>+,.0f})")
    print(f"\u2551  Avg win        {stats['avg_win']:>+6.2f}R")
    print(f"\u2551  Avg loss       {stats['avg_loss']:>+6.2f}R")
    print(f"\u2551  Expectancy     {stats['expectancy']:>+6.3f}R / trade")
    print(f"\u2551  Profit factor  {stats['profit_factor']:>6.2f}")
    print(f"\u2551  Sharpe (trade) {stats['sharpe']:>6.2f}")

    # Equity curve sparkline
    if stats["equity_curve"]:
        print(f"\u2551  Equity curve   {sparkline(stats['equity_curve'])}")

    # Best / worst
    if stats["best"]:
        b = stats["best"]
        print(f"\u2551  Best trade     {color_r(b['pnl_r'])}  {b['symbol']}  {b.get('strategy', '')}")
    if stats["worst"]:
        w = stats["worst"]
        print(f"\u2551  Worst trade    {color_r(w['pnl_r'])}  {w['symbol']}  {w.get('strategy', '')}")

    print(divider(W))


def print_strategy_breakdown(stats: dict, W: int) -> None:
    by_strat = stats["by_strategy"]
    if not by_strat:
        return

    print(section("BY STRATEGY", W))
    for name, s in sorted(by_strat.items()):
        total = s["wins"] + s["losses"]
        wr = s["wins"] / total * 100 if total else 0
        print(f"\u2551  {name:<25} {wr:>4.0f}% WR  {s['total_r']:>+6.2f}R  ({total} trades)")
    print(divider(W))


def print_recent_trades(trades: list[dict], W: int, n: int = 8) -> None:
    closed = [t for t in trades if t.get("status") not in ("open", "tp1_hit", "tp2_hit")]
    if not closed:
        return

    recent = closed[-n:][::-1]  # newest first
    print(section(f"RECENT TRADES (last {len(recent)})", W))

    for t in recent:
        r = t.get("pnl_r", 0)
        icon = "\U0001f7e2" if r > 0 else "\U0001f534"
        closed_date = t.get("closed_at", "")[:10]
        status = t.get("status", "").replace("_", " ").upper()
        print(f"\u2551  {icon} {t['symbol']:<12} {status:<8} {color_r(r):>8}  ${t.get('pnl_usd', 0):>+7,.0f}  {t.get('strategy', ''):<20} {closed_date}")
    print(divider(W))


def print_risk_config(cfg: dict, W: int) -> None:
    print(section("RISK CONFIG", W))
    print(f"\u2551  Max risk/trade    {cfg['max_risk_per_trade']*100:.1f}%    Max portfolio risk  {cfg['max_portfolio_risk']*100:.0f}%")
    print(f"\u2551  Max positions     {cfg['max_concurrent']}        Min R:R             {cfg['min_rr_ratio']:.1f}")
    print(f"\u2551  Daily loss halt   {cfg['max_daily_loss']*100:.0f}%       Drawdown threshold  {cfg['drawdown_threshold']*100:.0f}%")
    print(divider(W))


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------

def print_dashboard() -> None:
    W = 60

    trades = _load_paper_trades()
    state = _load_drawdown_state()
    cfg = _load_config()
    stats = compute_stats(trades)

    print_header(W)
    print_account_health(state, cfg, stats, W)
    print_open_trades(stats, W)
    print_performance(stats, W)
    print_strategy_breakdown(stats, W)
    print_recent_trades(trades, W)
    print_risk_config(cfg, W)

    print(f"\n  \U0001f4c5 Generated {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}")
    print(f"  Run: make scan | make monitor | make backtest\n")


if __name__ == "__main__":
    print_dashboard()
