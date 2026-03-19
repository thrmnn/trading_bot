"""Send trading alerts via openclaw system event."""

from __future__ import annotations

import subprocess

from strategy.base import Signal
from risk.manager import PositionSize, RiskManager


def send_alert(signal: Signal, position: PositionSize) -> bool:
    """Send a trading signal alert via openclaw system event.

    Returns True if the alert was sent successfully.
    """
    direction_icon = "🟢" if signal.direction == "long" else "🔴"

    message = (
        f"🎯 Trading Signal: {signal.symbol} {signal.strategy} "
        f"{signal.score}/100\n"
        f"{direction_icon} {signal.direction.upper()} | R:R 1:{signal.rr_ratio:.1f}\n"
        f"Entry: ${signal.entry:,.2f}\n"
        f"Stop: ${signal.stop_loss:,.2f}\n"
        f"TP1: ${signal.tp1:,.2f} | TP2: ${signal.tp2:,.2f} | TP3: ${signal.tp3:,.2f}\n"
        f"Size: {position.units:.4f} | Risk: ${position.risk_amount:.2f} ({position.risk_pct:.1%})\n"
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
