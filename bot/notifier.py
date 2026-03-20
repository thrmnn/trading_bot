"""Send trading alerts via openclaw system event."""

from __future__ import annotations

import os
import subprocess
from datetime import datetime, timedelta

from strategy.base import Signal
from risk.manager import PositionSize, RiskManager
from config import ALERT_DEDUP_HOURS
from utils.filelock import atomic_json_read, atomic_json_write

ALERT_STATE_FILE = os.path.join(os.path.dirname(__file__), "alert_state.json")


def _load_alert_state() -> dict:
    data = atomic_json_read(ALERT_STATE_FILE, default={})
    return data if isinstance(data, dict) else {}


def _save_alert_state(state: dict) -> None:
    atomic_json_write(ALERT_STATE_FILE, state)


def _is_duplicate_alert(symbol: str, hours: int = ALERT_DEDUP_HOURS) -> bool:
    state = _load_alert_state()
    last = state.get(symbol)
    if not last:
        return False
    last_time = datetime.fromisoformat(last)
    return (datetime.now() - last_time) < timedelta(hours=hours)


def _record_alert(symbol: str) -> None:
    state = _load_alert_state()
    state[symbol] = datetime.now().isoformat()
    _save_alert_state(state)


def send_alert(signal: Signal, position: PositionSize) -> bool:
    """Send a trading signal alert via openclaw system event.

    Returns True if the alert was sent successfully.
    """
    # Dedup check
    if _is_duplicate_alert(signal.symbol):
        print(f"[notifier] Skipping duplicate alert for {signal.symbol} (within {ALERT_DEDUP_HOURS}h)")
        return False

    # Guard status
    try:
        from risk.drawdown import DrawdownGuard
        guard = DrawdownGuard()
        mult = guard.sizing_multiplier()
        halted, _ = guard.is_halted()
        guard_str = f"🔴 HALTED" if halted else (f"⚠️ {mult}x size" if mult < 1.0 else "🟢 Normal")
    except Exception:
        guard_str = "unknown"

    direction_icon = "🟢" if signal.direction == "long" else "🔴"
    confluence_bar = "●" * signal.confluence + "○" * (4 - signal.confluence)

    message = (
        f"🎯 *{signal.symbol}* — {signal.strategy}\n"
        f"{direction_icon} {signal.direction.upper()} | Score: {signal.score}/100 | R:R 1:{signal.rr_ratio:.1f}\n"
        f"Confluence: [{confluence_bar}] {signal.confluence}/4\n"
        f"Entry:  ${signal.entry:,.4f}\n"
        f"Stop:   ${signal.stop_loss:,.4f}\n"
        f"TP1:    ${signal.tp1:,.4f}  (40%)\n"
        f"TP2:    ${signal.tp2:,.4f}  (35%)\n"
        f"TP3:    ${signal.tp3:,.4f}  (25%)\n"
        f"Size: {position.units:.4f} units | Risk: ${position.risk_amount:.2f} ({position.risk_pct:.1%})\n"
        f"Guard: {guard_str}\n"
        f"📋 {signal.reasoning}"
    )

    try:
        result = subprocess.run(
            ["openclaw", "system", "event", "--text", message, "--mode", "now"],
            capture_output=True,
            text=True,
            timeout=30,
        )
        if result.returncode == 0:
            _record_alert(signal.symbol)
            print(f"[notifier] Alert sent for {signal.symbol}")
            return True
        else:
            print(f"[notifier] Failed to send alert: {result.stderr}")
            return False
    except FileNotFoundError:
        print("[notifier] openclaw not found — printing alert to stdout:")
        print(message)
        return False
    except Exception as e:
        print(f"[notifier] Error sending alert: {e}")
        return False


def send_scan_summary(total_scanned: int, signals_found: int) -> bool:
    """Send a summary of the scan results."""
    if signals_found == 0:
        message = f"📊 Pre-Market Scan Complete: {total_scanned} symbols scanned — no setups found."
    else:
        message = f"📊 Pre-Market Scan Complete: {total_scanned} symbols scanned — {signals_found} setup(s) found! Check journal for details."

    try:
        result = subprocess.run(
            ["openclaw", "system", "event", "--text", message, "--mode", "now"],
            capture_output=True,
            text=True,
            timeout=30,
        )
        return result.returncode == 0
    except FileNotFoundError:
        print(f"[notifier] openclaw not found — {message}")
        return False
    except Exception as e:
        print(f"[notifier] Error: {e}")
        return False


def send_daily_digest(total_scanned: int, signals_today: int, open_trades: int, daily_pnl: float) -> bool:
    """End-of-day digest. Send even if no signals — brief one-liner if quiet day."""
    if signals_today == 0 and open_trades == 0:
        message = f"📊 Daily Digest: {total_scanned} symbols scanned — quiet day, no signals or open trades."
    else:
        pnl_icon = "🟢" if daily_pnl >= 0 else "🔴"
        message = (
            f"📊 Daily Digest\n"
            f"Scanned: {total_scanned} symbols | Signals: {signals_today} | Open: {open_trades}\n"
            f"{pnl_icon} Day P&L: ${daily_pnl:+.0f}"
        )
    try:
        result = subprocess.run(
            ["openclaw", "system", "event", "--text", message, "--mode", "now"],
            capture_output=True, text=True, timeout=30
        )
        return result.returncode == 0
    except Exception as e:
        print(f"[notifier] Digest failed: {e}")
        print(message)
        return False


def send_guard_alert(event: str, detail: str) -> bool:
    """Send circuit breaker state change alerts.

    event: "halted", "size_reduced", "size_restored"
    """
    messages = {
        "halted": f"🔴 TRADING HALTED\n{detail}\nNo new positions will open today.",
        "size_reduced": f"⚠️ Position sizing reduced\n{detail}",
        "size_restored": f"🟢 Position sizing restored to normal\n{detail}",
    }
    message = messages.get(event, detail)
    try:
        result = subprocess.run(
            ["openclaw", "system", "event", "--text", message, "--mode", "now"],
            capture_output=True, text=True, timeout=30
        )
        return result.returncode == 0
    except Exception as e:
        print(f"[notifier] Guard alert failed: {e}")
        print(message)
        return False
