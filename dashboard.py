"""Trading Bot TUI Dashboard — full live refresh.

Usage:
    python dashboard.py           # Live mode — refreshes every 5s (Ctrl+C to exit)
    python dashboard.py --once    # Print once and exit
"""
from __future__ import annotations

import argparse
import json
import os
import statistics
import sys
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

_price_cache: dict[str, float] = {}
_price_cache_time: float = 0.0
_PRICE_CACHE_TTL = 30  # seconds

# ── ANSI helpers ──────────────────────────────────────────────────────────────
RESET  = "\033[0m"
BOLD   = "\033[1m"
DIM    = "\033[2m"
GREEN  = "\033[32m"
RED    = "\033[31m"
YELLOW = "\033[33m"
CYAN   = "\033[36m"

def clr(text, color): return f"{color}{text}{RESET}"
def green(t): return clr(t, GREEN)
def red(t):   return clr(t, RED)
def yel(t):   return clr(t, YELLOW)
def cyn(t):   return clr(t, CYAN)
def dim(t):   return clr(t, DIM)
def bold(t):  return clr(t, BOLD)

W = 72

def section_header(title):
    pad = W - len(title) - 6
    return f"\n{CYAN}╔══ {BOLD}{title}{RESET}{CYAN} {'═'*pad}╗{RESET}"

def section_footer():
    return f"{CYAN}╚{'═'*(W-2)}╝{RESET}"

def row(content):
    return f"{CYAN}║{RESET}  {content}"


# ── Rendering helpers ─────────────────────────────────────────────────────────
def bar(value, max_val, width=20, fill="█", empty="░", warn_at=0.6, crit_at=0.85):
    ratio = min(value / max_val, 1.0) if max_val > 0 else 0
    filled = int(ratio * width)
    bar_color = GREEN if ratio < warn_at else (YELLOW if ratio < crit_at else RED)
    return f"{bar_color}{fill * filled}{DIM}{empty * (width - filled)}{RESET}"


def sparkline(values, width=40):
    if len(values) < 2:
        return dim("─" * width)
    chars = "▁▂▃▄▅▆▇█"
    if len(values) > width:
        step = len(values) / width
        values = [values[int(i * step)] for i in range(width)]
    mn, mx = min(values), max(values)
    rng = mx - mn or 1
    encoded = "".join(chars[int((v - mn) / rng * (len(chars) - 1))] for v in values)
    color = GREEN if values[-1] >= values[0] else RED
    return f"{color}{encoded}{RESET}"


def fmt_price(price):
    if price == 0: return "$0"
    if price >= 1000:  return f"${price:,.0f}"
    if price >= 1:     return f"${price:,.4f}"
    return f"${price:.6f}"


def fmt_r(r):
    s = f"{r:+.2f}R"
    return green(s) if r > 0 else (red(s) if r < 0 else dim(s))


def fmt_usd(usd):
    s = f"${usd:+,.0f}"
    return green(s) if usd > 0 else (red(s) if usd < 0 else dim(s))


def progress_pct(current, entry, target):
    if abs(target - entry) == 0: return 0
    return min(abs(current - entry) / abs(target - entry) * 100, 100)


# ── Data loaders ──────────────────────────────────────────────────────────────
def load_paper_trades():
    path = os.path.join(os.path.dirname(__file__), "paper", "paper_trades.json")
    if not os.path.exists(path): return []
    with open(path) as f: return json.load(f)


def load_drawdown_state():
    path = os.path.join(os.path.dirname(__file__), "risk", "drawdown_state.json")
    defaults = {
        "equity_peak": 7500.0, "current_equity": 7500.0,
        "daily_pnl": 0.0, "daily_pnl_date": "",
        "consecutive_losses": 0, "halted_today": False, "halt_date": "",
    }
    if not os.path.exists(path): return defaults
    with open(path) as f: data = json.load(f)
    return {**defaults, **data}


def load_config():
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


def fetch_live_prices(symbols):
    """Fetch current prices using ticker API with caching and parallel fetches."""
    global _price_cache, _price_cache_time

    if not symbols:
        return {}

    # Return cached prices if still fresh
    if _price_cache and (time.time() - _price_cache_time) < _PRICE_CACHE_TTL:
        cached = {s: _price_cache[s] for s in symbols if s in _price_cache}
        if len(cached) == len(symbols):
            return cached

    prices = {}
    try:
        from data.fetcher import fetch_ticker
        from config import WATCHLIST
        sym_exchange = {}
        for mtype, cfg in WATCHLIST.items():
            for s in cfg["symbols"]:
                sym_exchange[s] = cfg["exchange"]

        def _fetch_one(sym):
            exchange = sym_exchange.get(sym, "binance")
            ticker = fetch_ticker(exchange, sym)
            return sym, float(ticker.get("last", 0) or ticker.get("close", 0))

        with ThreadPoolExecutor(max_workers=5) as pool:
            futures = {pool.submit(_fetch_one, sym): sym for sym in symbols}
            for future in as_completed(futures):
                try:
                    sym, price = future.result()
                    if price > 0:
                        prices[sym] = price
                except Exception:
                    pass
    except Exception:
        pass

    # Update cache
    if prices:
        _price_cache.update(prices)
        _price_cache_time = time.time()

    return prices


def fetch_market_regime():
    try:
        from data.fetcher import fetch_ohlcv
        from data.indicators import add_all_indicators, daily_bias
        from config import WATCHLIST
        regime = {}
        for mtype, cfg in WATCHLIST.items():
            for sym in cfg["symbols"][:3]:
                try:
                    df = fetch_ohlcv(cfg["exchange"], sym, "1d", limit=300)
                    df = add_all_indicators(df)
                    regime[sym] = daily_bias(df)
                except Exception:
                    regime[sym] = "unknown"
        return regime
    except Exception:
        return {}


def compute_stats(trades):
    open_t  = [t for t in trades if t.get("status") in ("open", "tp1_hit", "tp2_hit")]
    closed  = [t for t in trades if t.get("status") not in ("open", "tp1_hit", "tp2_hit")]
    winners = [t for t in closed if t.get("pnl_r", 0) > 0]
    losers  = [t for t in closed if t.get("pnl_r", 0) <= 0]
    total_r   = sum(t.get("pnl_r", 0) for t in closed)
    total_usd = sum(t.get("pnl_usd", 0) for t in closed)
    wr  = len(winners) / len(closed) * 100 if closed else 0
    avg_w = sum(t["pnl_r"] for t in winners) / len(winners) if winners else 0
    avg_l = sum(t["pnl_r"] for t in losers)  / len(losers)  if losers  else 0
    exp   = (wr / 100 * avg_w) + ((1 - wr / 100) * avg_l) if closed else 0
    gw = sum(t["pnl_r"] for t in closed if t["pnl_r"] > 0)
    gl = abs(sum(t["pnl_r"] for t in closed if t["pnl_r"] < 0))
    pf = gw / gl if gl > 0 else float("inf")
    pnl_vals = [t["pnl_r"] for t in closed]
    sharpe = 0.0
    if len(pnl_vals) > 2:
        std = statistics.stdev(pnl_vals)
        if std > 0: sharpe = (sum(pnl_vals) / len(pnl_vals)) / std
    equity_curve = []
    running = 0.0
    for t in closed:
        running += t.get("pnl_r", 0)
        equity_curve.append(running)
    by_strat = {}
    for t in closed:
        s = t.get("strategy", "?")
        if s not in by_strat: by_strat[s] = {"w": 0, "l": 0, "r": 0.0}
        if t["pnl_r"] > 0: by_strat[s]["w"] += 1
        else: by_strat[s]["l"] += 1
        by_strat[s]["r"] += t["pnl_r"]
    best  = max(closed, key=lambda t: t["pnl_r"]) if closed else None
    worst = min(closed, key=lambda t: t["pnl_r"]) if closed else None
    return dict(
        open_trades=open_t, closed=closed, winners=winners, losers=losers,
        total_r=total_r, total_usd=total_usd, win_rate=wr,
        avg_win=avg_w, avg_loss=avg_l, expectancy=exp,
        profit_factor=pf, sharpe=sharpe, equity_curve=equity_curve,
        by_strategy=by_strat, best=best, worst=worst,
    )


def check_system_health():
    checks = []
    try:
        import config as cfg
        checks.append(("Config", "✅", f"score>={cfg.MIN_SETUP_SCORE}, risk={cfg.MAX_RISK_PER_TRADE:.1%}"))
    except Exception as e:
        checks.append(("Config", "❌", str(e)[:45]))
    try:
        from bot.scanner import STRATEGIES
        checks.append(("Strategies", "✅", f"{len(STRATEGIES)} loaded"))
    except Exception as e:
        checks.append(("Strategies", "❌", str(e)[:45]))
    try:
        from data.fetcher import fetch_ohlcv
        t0 = time.time()
        df = fetch_ohlcv("binance", "BTC/USDT", "1h", limit=1)
        latency = int((time.time() - t0) * 1000)
        checks.append(("Binance", "✅", f"{latency}ms  last candle {df.index[-1].strftime('%H:%M')}"))
    except Exception as e:
        checks.append(("Binance", "❌", str(e)[:45]))
    jpath = os.getenv(
        "OBSIDIAN_JOURNAL_PATH",
        "/mnt/c/Users/theoh/OneDrive/Documents/Obsidian Vaults/"
        "Ob_Perso_Vault/Areas/Swing Trading/Trading Journal",
    )
    checks.append(("Journal", "✅" if os.path.exists(jpath) else "⚠️",
                   "path OK" if os.path.exists(jpath) else "path missing"))
    ppath = os.path.join(os.path.dirname(__file__), "paper", "paper_trades.json")
    checks.append(("Paper trades", "✅" if os.path.exists(ppath) else "ℹ️",
                   "file exists" if os.path.exists(ppath) else "no trades yet"))
    now = datetime.now()
    if now.hour > 8 or (now.hour == 8 and now.minute >= 30):
        next_scan = "tomorrow 08:30 BRT"
    else:
        mins = (8 - now.hour) * 60 + (30 - now.minute)
        next_scan = f"in {mins}min (08:30 BRT)"
    checks.append(("Next scan", "🕐", next_scan))
    return checks


# ── Panels ────────────────────────────────────────────────────────────────────

def panel_executive(state, stats, cfg):
    equity  = state["current_equity"]
    peak    = state["equity_peak"]
    dd_pct  = (peak - equity) / peak * 100 if peak > 0 else 0
    daily   = state["daily_pnl"]
    consec  = state["consecutive_losses"]
    halted  = state["halted_today"]
    dd_ratio = (peak - equity) / peak if peak > 0 else 0
    if dd_ratio >= cfg["drawdown_threshold"]: mult = 0.25
    elif consec >= cfg["max_consecutive_losses"]: mult = 0.5
    else: mult = 1.0
    bot_status = red("🔴 HALTED") if halted else (yel("🟡 REDUCED") if mult < 1.0 else green("🟢 LIVE"))
    eq_change = equity - cfg["account_balance"]
    eq_pct = eq_change / cfg["account_balance"] * 100

    print(section_header("EXECUTIVE SUMMARY"))
    print(row(f"{'Bot:':14} {bot_status}   {bold('Sizing:')} {mult}x"))
    print(row(f"{'Equity:':14} {bold('$' + f'{equity:,.0f}')}   All-time: {fmt_usd(eq_change)} ({eq_pct:+.1f}%)"))
    print(row(f"{'Daily P&L:':14} {fmt_usd(daily)}   Drawdown: {dd_pct:.1f}%  Peak ${peak:,.0f}"))
    if stats["equity_curve"]:
        print(row(f"{'Curve:':14} {sparkline(stats['equity_curve'], 40)}"))
    n_open   = len(stats["open_trades"])
    n_closed = len(stats["closed"])
    wr = stats["win_rate"]
    print(row(f"{'Trades:':14} {n_open} open   {n_closed} closed   WR {wr:.0f}%   Exp {stats['expectancy']:+.3f}R/trade"))
    print(section_footer())


def panel_positions(open_trades, live_prices):
    print(section_header(f"ACTIVE POSITIONS  ({len(open_trades)})"))
    if not open_trades:
        print(row(dim("  No open positions.")))
        print(section_footer())
        return
    for t in open_trades:
        sym       = t["symbol"]
        direction = t["direction"]
        entry     = t["entry"]
        sl        = t["stop_loss"]
        tp1, tp2, tp3 = t["tp1"], t["tp2"], t["tp3"]
        risk      = abs(entry - sl)
        current   = live_prices.get(sym, 0)
        dir_icon  = green("▲ LONG") if direction == "long" else red("▼ SHORT")

        if current and risk > 0:
            if direction == "long":
                unreal_r = (current - entry) / risk
            else:
                unreal_r = (entry - current) / risk
            unreal_usd = unreal_r * t.get("risk_amount", 0)
            tp1_pct = progress_pct(current, entry, tp1)
            price_info = f"Now {fmt_price(current)}  Unreal {fmt_r(unreal_r)} {fmt_usd(unreal_usd)}"
        else:
            price_info = "(fetching price...)"
            tp1_pct = 0

        be_tag    = yel(" [BREAKEVEN]") if t.get("breakeven_set") else ""
        tr_tag    = cyn(f" [TRAILING {fmt_price(t.get('trailing_sl', 0))}]") if t.get("trailing_active") else ""
        status    = t.get("status", "open").replace("_", " ").upper()
        partials  = json.loads(t.get("partial_exits", "[]"))
        banked    = f"  banked {fmt_r(sum(p.get('pnl_r',0) for p in partials))}" if partials else ""

        print(row(f"{bold(sym):<14} {dir_icon}   Score {t['score']}/100   {t.get('strategy','')[:22]}"))
        print(row(f"  Entry {fmt_price(entry)}   SL {fmt_price(sl)}   TP1 {fmt_price(tp1)}   TP2 {fmt_price(tp2)}   TP3 {fmt_price(tp3)}"))
        print(row(f"  {price_info}{be_tag}{tr_tag}"))
        print(row(f"  TP1 progress: {bar(tp1_pct, 100, 28)}  {tp1_pct:.0f}%{banked}"))
        print(row(f"  Status: {status}   Risk ${t.get('risk_amount',0):,.0f}   Opened {t['opened_at'][:16]}"))
        print(row(""))
    print(section_footer())


def panel_signals(regime):
    print(section_header("STRATEGY STATE  &  MARKET REGIME"))
    try:
        from bot.scanner import STRATEGIES
        from config import STRATEGY_MIN_SCORES, MIN_SETUP_SCORE
        print(row(f"{'Strategy':<28} {'Min Score':>9}   Status"))
        print(row("─" * 55))
        for s in STRATEGIES:
            min_s = STRATEGY_MIN_SCORES.get(s.name, MIN_SETUP_SCORE)
            print(row(f"{s.name:<28} {min_s:>9}   {green('● Active')}"))
    except Exception as e:
        print(row(f"Strategies: {red(str(e)[:50])}"))

    if regime:
        print(row(""))
        print(row("HTF Daily Bias:"))
        line = "  "
        for sym, bias in sorted(regime.items()):
            icon = green("▲") if bias == "bullish" else (red("▼") if bias == "bearish" else yel("─"))
            entry = f"{icon} {sym:<13}"
            if len(line) + len(sym) + 15 > W - 6:
                print(row(line))
                line = "  "
            line += entry
        if line.strip():
            print(row(line))
    print(section_footer())


def panel_risk(state, stats, cfg):
    equity = state["current_equity"]
    peak   = state["equity_peak"]
    dd_pct = (peak - equity) / peak * 100 if peak > 0 else 0
    daily  = state["daily_pnl"]
    daily_limit_usd = -(equity * cfg["max_daily_loss"])
    remaining_usd   = daily_limit_usd - daily
    open_risk = sum(t.get("risk_pct", 0) for t in stats["open_trades"])

    print(section_header("RISK  &  DRAWDOWN"))
    print(row(f"Drawdown    {dd_pct:>5.1f}%  {bar(dd_pct, cfg['drawdown_threshold']*100, 30, warn_at=0.5, crit_at=0.8)}  limit {cfg['drawdown_threshold']*100:.0f}%"))
    print(row(f"Daily P&L   {fmt_usd(daily):>10}   limit {fmt_usd(daily_limit_usd)}   remaining {fmt_usd(remaining_usd)}"))
    print(row(f"Open risk   {open_risk*100:>5.1f}%  {bar(open_risk*100, cfg['max_portfolio_risk']*100, 30)}  limit {cfg['max_portfolio_risk']*100:.0f}%"))
    print(row(f"Consec L    {state['consecutive_losses']:>5}      limit {cfg['max_consecutive_losses']}"))
    if stats["open_trades"]:
        print(row(""))
        print(row("Position risk:"))
        for t in stats["open_trades"]:
            r_pct = t.get("risk_pct", 0) * 100
            print(row(f"  {t['symbol']:<12} {r_pct:.1f}%  {bar(r_pct, cfg['max_portfolio_risk']*100, 25)}"))
    print(section_footer())


def panel_history(stats):
    closed = stats["closed"]
    print(section_header(f"HISTORICAL PERFORMANCE  ({len(closed)} trades)"))
    if not closed:
        print(row(dim("  No closed trades yet.")))
        print(section_footer())
        return
    wr = stats["win_rate"]
    print(row(f"Win rate      {wr:>5.0f}%   {bar(wr, 100, 28)}  ({len(stats['winners'])}W / {len(stats['losers'])}L)"))
    print(row(f"Total P&L     {fmt_r(stats['total_r'])}  ({fmt_usd(stats['total_usd'])})"))
    print(row(f"Avg win       {fmt_r(stats['avg_win'])}   Avg loss  {fmt_r(stats['avg_loss'])}"))
    print(row(f"Expectancy    {fmt_r(stats['expectancy'])}/trade   Profit factor  {stats['profit_factor']:.2f}"))
    print(row(f"Sharpe        {stats['sharpe']:+.2f}"))
    if stats["equity_curve"]:
        print(row(f"Equity        {sparkline(stats['equity_curve'], 50)}"))
    print(row(""))
    for name, s in stats["by_strategy"].items():
        total = s["w"] + s["l"]
        wr_s  = s["w"] / total * 100 if total else 0
        print(row(f"  {name:<26} {wr_s:>4.0f}% WR  {fmt_r(s['r'])}  ({total} trades)"))
    if stats["best"] and stats["worst"]:
        b, w2 = stats["best"], stats["worst"]
        print(row(f"Best   {fmt_r(b['pnl_r'])}  {b['symbol']}  {b.get('strategy','')}"))
        print(row(f"Worst  {fmt_r(w2['pnl_r'])}  {w2['symbol']}  {w2.get('strategy','')}"))
    recent = closed[-5:][::-1]
    print(row(""))
    print(row("Last 5 trades:"))
    for t in recent:
        icon = green("✓") if t["pnl_r"] > 0 else red("✗")
        print(row(f"  {icon} {t['symbol']:<12} {fmt_r(t['pnl_r']):>10}  {fmt_usd(t.get('pnl_usd',0)):>10}  {t.get('strategy','')[:22]:<22}  {t.get('closed_at','')[:10]}"))
    print(section_footer())


def panel_health(checks):
    print(section_header("SYSTEM HEALTH"))
    for name, icon, detail in checks:
        print(row(f"{icon}  {name:<18} {detail}"))
    print(section_footer())


def panel_commands():
    print(section_header("QUICK COMMANDS"))
    cmds = [
        ("make scan-paper",  "Run morning scan + open paper trades"),
        ("make monitor",     "Check open trades vs live price"),
        ("make status",      "Guard + P&L summary"),
        ("make backtest",    "BTC/USDT 90-day backtest"),
        ("make watch",       "Live dashboard (this screen)"),
        ("python main.py --close <id> <price> --reason sl_hit", "Close a paper trade"),
    ]
    for cmd, desc in cmds:
        print(row(f"{cyn(cmd)}"))
        print(row(f"  {dim(desc)}"))
    print(section_footer())


# ── Main ──────────────────────────────────────────────────────────────────────

# Cache regime (expensive fetch — refresh every 12 renders = ~60s)
_regime_cache: dict = {}
_regime_tick: int = 0

def render(clear_screen=False):
    global _regime_cache, _regime_tick

    trades = load_paper_trades()
    state  = load_drawdown_state()
    cfg    = load_config()
    stats  = compute_stats(trades)

    open_syms = [t["symbol"] for t in stats["open_trades"]]
    live_prices = fetch_live_prices(open_syms)

    if _regime_tick % 12 == 0:
        _regime_cache = fetch_market_regime()
    _regime_tick += 1

    health = check_system_health()

    if clear_screen:
        os.system("clear")

    panel_executive(state, stats, cfg)
    panel_positions(stats["open_trades"], live_prices)
    panel_signals(_regime_cache)
    panel_risk(state, stats, cfg)
    panel_history(stats)
    panel_health(health)
    panel_commands()

    now_str = datetime.now().strftime("%H:%M:%S")
    if clear_screen:
        print(f"\n{dim('  Refreshing every 5s  |  Ctrl+C to exit  |  ' + now_str)}\n")
    else:
        print(f"\n{dim('  Generated ' + datetime.now().strftime('%Y-%m-%d %H:%M:%S'))}\n")


def main():
    parser = argparse.ArgumentParser(description="Trading Bot Dashboard")
    parser.add_argument("--once",  action="store_true", help="Print once and exit")
    args = parser.parse_args()

    if args.once:
        render(clear_screen=False)
        return

    # Live mode — refresh every 5s
    try:
        while True:
            render(clear_screen=True)
            time.sleep(5)
    except KeyboardInterrupt:
        print("\n\nDashboard closed. 👋\n")


if __name__ == "__main__":
    main()
