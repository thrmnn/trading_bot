"""Auto-log trade signals to Obsidian Trading Journal."""

from __future__ import annotations

import os
from datetime import datetime

from bot.log import get_logger
from config import OBSIDIAN_JOURNAL_PATH
from strategy.base import Signal
from risk.manager import PositionSize

_logger = get_logger(__name__)


def log_signal_to_journal(signal: Signal, position: PositionSize) -> bool:
    """Append a signal entry to the current month's trading journal in Obsidian.

    Returns True if successfully logged.
    """
    now = datetime.now()
    month_file = os.path.join(OBSIDIAN_JOURNAL_PATH, f"{now.strftime('%Y-%m')}-Trades.md")

    direction_icon = "🟢" if signal.direction == "long" else "🔴"

    entry = f"""
---

### Signal — {signal.symbol} ({now.strftime('%Y-%m-%d %H:%M')})

{direction_icon} **{signal.direction.upper()}** | Score: **{signal.score}/100** | Strategy: **{signal.strategy}** | TF: {signal.timeframe}

| Level | Price |
|---|---|
| Entry | ${signal.entry:,.2f} |
| Stop Loss | ${signal.stop_loss:,.2f} |
| TP1 (40%) | ${signal.tp1:,.2f} |
| TP2 (35%) | ${signal.tp2:,.2f} |
| TP3 (25%) | ${signal.tp3:,.2f} |

**Position:** {position.units:.4f} units | Risk: ${position.risk_amount:.2f} ({position.risk_pct:.1%}) | R:R 1:{signal.rr_ratio:.1f}

**Reasoning:** {signal.reasoning}

**Status:** ⏳ Signal generated — awaiting manual review

- [ ] Reviewed setup
- [ ] Confirmed with higher timeframe
- [ ] Entry taken → log full trade using [[Trade-Template]]
"""

    try:
        # Create the file if it doesn't exist
        if not os.path.exists(month_file):
            header = f"# Trading Journal — {now.strftime('%B %Y')}\n\n## Signals & Trades\n"
            with open(month_file, "w") as f:
                f.write(header)

        with open(month_file, "a") as f:
            f.write(entry)

        _logger.info("Signal logged to %s", month_file)
        return True
    except Exception as e:
        _logger.error("Error logging signal: %s", e)
        return False


def log_scan_summary(total_symbols: int, signals: list[tuple[Signal, PositionSize]]) -> bool:
    """Log a scan summary entry to the journal."""
    now = datetime.now()
    month_file = os.path.join(OBSIDIAN_JOURNAL_PATH, f"{now.strftime('%Y-%m')}-Trades.md")

    summary = f"""
---

## Pre-Market Scan — {now.strftime('%Y-%m-%d %H:%M')}

- **Symbols scanned:** {total_symbols}
- **Setups found:** {len(signals)}

"""

    if signals:
        summary += "| # | Symbol | Strategy | Score | Direction | Entry | R:R |\n"
        summary += "|---|---|---|---|---|---|---|\n"
        for i, (sig, _pos) in enumerate(signals, 1):
            summary += f"| {i} | {sig.symbol} | {sig.strategy} | {sig.score}/100 | {sig.direction} | ${sig.entry:,.2f} | 1:{sig.rr_ratio:.1f} |\n"
    else:
        summary += "*No setups matching criteria today.*\n"

    try:
        if not os.path.exists(month_file):
            header = f"# Trading Journal — {now.strftime('%B %Y')}\n\n## Signals & Trades\n"
            with open(month_file, "w") as f:
                f.write(header)

        with open(month_file, "a") as f:
            f.write(summary)

        _logger.info("Scan summary logged to %s", month_file)
        return True
    except Exception as e:
        _logger.error("Error logging scan summary: %s", e)
        return False
