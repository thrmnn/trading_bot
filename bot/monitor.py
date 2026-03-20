"""Live trade monitor — runs every 4h via cron.

Checks all open paper trades against current market prices.
Processes TP hits, SL hits, breakeven moves, trailing stops.
Sends alerts via openclaw system event.
Logs outcomes to Obsidian journal.
"""
from __future__ import annotations

import subprocess
import sys
import os

# Allow running from any directory
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from datetime import datetime

from paper.tracker import PaperTrade, get_open_trades, get_all_trades, close_paper_trade
from config import WATCHLIST, YFINANCE_SYMBOLS, OBSIDIAN_JOURNAL_PATH


# ---------------------------------------------------------------------------
# Price fetching
# ---------------------------------------------------------------------------

def _build_symbol_exchange_map() -> dict[str, str]:
    """Build a {symbol: exchange_id} lookup from config WATCHLIST."""
    mapping: dict[str, str] = {}
    for _market_type, cfg in WATCHLIST.items():
        for sym in cfg["symbols"]:
            mapping[sym] = cfg["exchange"]
    return mapping


_SYMBOL_EXCHANGE = _build_symbol_exchange_map()


def get_current_price(symbol: str) -> float | None:
    """Fetch current price for a symbol. Returns None on failure."""
    yf_ticker = YFINANCE_SYMBOLS.get(symbol)
    if yf_ticker:
        return _fetch_yfinance_price(yf_ticker)

    exchange_id = _SYMBOL_EXCHANGE.get(symbol)
    if not exchange_id:
        print(f"[monitor] No exchange configured for {symbol}")
        return None

    try:
        from data.fetcher import fetch_ticker
        ticker = fetch_ticker(exchange_id, symbol)
        return ticker.get("last")
    except Exception as e:
        print(f"[monitor] Price fetch failed for {symbol}: {e}")
        return None


def _fetch_yfinance_price(ticker: str) -> float | None:
    """Get latest price via yfinance."""
    try:
        import yfinance as yf
        info = yf.Ticker(ticker).fast_info
        price = info.get("lastPrice") or info.get("regularMarketPrice")
        return float(price) if price else None
    except Exception as e:
        print(f"[monitor] yfinance price failed for {ticker}: {e}")
        return None


# ---------------------------------------------------------------------------
# Exit-level checks
# ---------------------------------------------------------------------------

def check_trade_levels(trade: PaperTrade, price: float) -> tuple[str | None, float, str]:
    """Check if current price has hit any exit level.

    Returns (new_status, exit_price, description) or (None, 0, "") if nothing hit.
    Priority: SL > TP3 > TP2 > TP1.
    """
    is_long = trade.direction == "long"

    # Stop-loss
    if (is_long and price <= trade.stop_loss) or (not is_long and price >= trade.stop_loss):
        return "sl_hit", trade.stop_loss, f"SL hit @ ${trade.stop_loss:,.2f}"

    # TP3 (best case — check first so we credit the full target)
    if (is_long and price >= trade.tp3) or (not is_long and price <= trade.tp3):
        return "tp3_hit", trade.tp3, f"TP3 hit @ ${trade.tp3:,.2f}"

    # TP2
    if (is_long and price >= trade.tp2) or (not is_long and price <= trade.tp2):
        return "tp2_hit", trade.tp2, f"TP2 hit @ ${trade.tp2:,.2f}"

    # TP1
    if (is_long and price >= trade.tp1) or (not is_long and price <= trade.tp1):
        return "tp1_hit", trade.tp1, f"TP1 hit @ ${trade.tp1:,.2f}"

    return None, 0.0, ""


def calc_unrealized_r(trade: PaperTrade, price: float) -> float:
    """Unrealised P&L in R-multiples."""
    risk = trade.risk
    if risk <= 0:
        return 0.0
    if trade.direction == "long":
        return (price - trade.entry) / risk
    return (trade.entry - price) / risk


# ---------------------------------------------------------------------------
# Drawdown guard
# ---------------------------------------------------------------------------

def check_drawdown() -> tuple[bool, str]:
    """Check recent drawdown from closed trades.

    Returns (halt_recommended, reason).  Triggers on:
    - 3 consecutive losses
    - Last 10 trades cumulative < -5R
    """
    closed = [t for t in get_all_trades() if t.status != "open"]
    if len(closed) < 3:
        return False, ""

    # 3 consecutive losses
    last3 = closed[-3:]
    if all(t.pnl_r < 0 for t in last3):
        total = sum(t.pnl_r for t in last3)
        return True, f"3 consecutive losses ({total:+.1f}R) — trading halt recommended"

    # Cumulative over last 10
    last10 = closed[-10:]
    total = sum(t.pnl_r for t in last10)
    if total < -5.0:
        return True, f"Last {len(last10)} trades: {total:+.1f}R — drawdown limit reached"

    return False, ""


# ---------------------------------------------------------------------------
# Alerts
# ---------------------------------------------------------------------------

def send_event(message: str) -> None:
    """Send alert via openclaw system event."""
    try:
        subprocess.run(
            ["openclaw", "system", "event", "--text", message, "--mode", "now"],
            capture_output=True, text=True, timeout=30,
        )
    except FileNotFoundError:
        print("[monitor] openclaw not found — printing to stdout")
        print(f"[monitor] {message}")
    except Exception as e:
        print(f"[monitor] Alert send failed: {e}")
        print(f"[monitor] Message was: {message}")


# ---------------------------------------------------------------------------
# Formatting helpers
# ---------------------------------------------------------------------------

def format_open_trades_summary(
    trades: list[PaperTrade], prices: dict[str, float]
) -> str:
    """One-liner per open trade with unrealised P&L."""
    if not trades:
        return "No open trades."
    lines = [f"📊 {len(trades)} open trade(s):"]
    for t in trades:
        icon = "🟢" if t.direction == "long" else "🔴"
        price = prices.get(t.symbol)
        if price:
            ur = calc_unrealized_r(t, price)
            lines.append(
                f"  {icon} {t.symbol} {t.direction.upper()} @ ${t.entry:,.2f} | "
                f"Now: ${price:,.2f} | {ur:+.1f}R | Score: {t.score}"
            )
        else:
            lines.append(
                f"  {icon} {t.symbol} {t.direction.upper()} @ ${t.entry:,.2f} | "
                f"Price: N/A | Score: {t.score}"
            )
    return "\n".join(lines)


# ---------------------------------------------------------------------------
# Obsidian journal logging
# ---------------------------------------------------------------------------

def log_actions_to_journal(actions: list[str]) -> None:
    """Append monitor actions to the monthly Obsidian trading journal."""
    if not actions:
        return

    now = datetime.now()
    month_file = os.path.join(
        OBSIDIAN_JOURNAL_PATH, f"{now.strftime('%Y-%m')}-Trades.md"
    )

    entry = f"\n---\n### Monitor Check — {now.strftime('%Y-%m-%d %H:%M')}\n"
    for action in actions:
        entry += f"- {action}\n"

    try:
        os.makedirs(OBSIDIAN_JOURNAL_PATH, exist_ok=True)
        with open(month_file, "a") as f:
            f.write(entry)
        print(f"[monitor] Journal updated: {month_file}")
    except Exception as e:
        print(f"[monitor] Journal write failed: {e}")


# ---------------------------------------------------------------------------
# Main monitor
# ---------------------------------------------------------------------------

def run_monitor() -> None:
    """Check all open trades and process exits / alerts / journal."""
    now_str = datetime.now().strftime("%Y-%m-%d %H:%M")
    print(f"\n[monitor] Starting check at {now_str}")
    print("=" * 60)

    trades = get_open_trades()
    if not trades:
        print("[monitor] No open trades to check.")
        send_event("📊 Monitor check: no open trades.")
        return

    print(f"[monitor] Checking {len(trades)} open trade(s)...\n")

    # Fetch current prices (deduplicate by symbol)
    prices: dict[str, float] = {}
    for t in trades:
        if t.symbol not in prices:
            price = get_current_price(t.symbol)
            if price is not None:
                prices[t.symbol] = price

    actions: list[str] = []
    alerts: list[str] = []

    for t in trades:
        price = prices.get(t.symbol)
        if price is None:
            actions.append(f"⚠️ {t.symbol}: could not fetch price")
            continue

        ur = calc_unrealized_r(t, price)
        print(
            f"  {t.symbol} {t.direction.upper()}: "
            f"entry=${t.entry:,.2f}  now=${price:,.2f}  ({ur:+.1f}R)"
        )

        # Check exit levels
        status, exit_price, desc = check_trade_levels(t, price)

        if status:
            closed = close_paper_trade(t.id, exit_price, status, notes="Auto-closed by monitor")
            if closed:
                result = closed.result_label()
                actions.append(f"🔔 {t.symbol} — {desc} → {result}")
                alerts.append(
                    f"🔔 {t.symbol} {t.direction.upper()}: {desc}\n"
                    f"   P&L: {closed.pnl_r:+.1f}R (${closed.pnl_usd:+,.0f})"
                )
                print(f"    → CLOSED: {desc} ({closed.pnl_r:+.1f}R)")
        else:
            # Breakeven / trailing-stop suggestions
            if ur >= 1.0:
                actions.append(
                    f"💡 {t.symbol}: +{ur:.1f}R — consider moving SL to breakeven"
                )
                alerts.append(
                    f"💡 {t.symbol}: {ur:+.1f}R unrealised — breakeven SL opportunity"
                )
            elif ur <= -0.5:
                actions.append(f"⚠️ {t.symbol}: {ur:+.1f}R — approaching stop loss")

    # Drawdown guard
    halted, halt_reason = check_drawdown()
    if halted:
        actions.append(f"🛑 DRAWDOWN ALERT: {halt_reason}")
        alerts.append(f"🛑 DRAWDOWN ALERT: {halt_reason}")
        print(f"\n  ⚠️  DRAWDOWN: {halt_reason}")

    # Final summary
    remaining = get_open_trades()
    summary = format_open_trades_summary(remaining, prices)

    print(f"\n{summary}")
    print("=" * 60)

    # Consolidated alert
    if alerts:
        alert_msg = (
            f"📊 Monitor — {now_str}\n\n"
            + "\n\n".join(alerts)
        )
        if remaining:
            alert_msg += f"\n\n{summary}"
        send_event(alert_msg)
    else:
        send_event(
            f"📊 Monitor check: {len(remaining)} open trade(s), no exits triggered."
            f"\n\n{summary}"
        )

    # Persist to journal
    log_actions_to_journal(actions)

    print(f"\n[monitor] Check complete. {len(actions)} action(s) logged.")


if __name__ == "__main__":
    run_monitor()
