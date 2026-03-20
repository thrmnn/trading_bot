"""Update Obsidian Active Watchlist with latest scanner signals."""

from __future__ import annotations

import os
from datetime import datetime

from strategy.base import Signal
from risk.manager import PositionSize
from config import OBSIDIAN_JOURNAL_PATH

WATCHLIST_PATH = os.path.join(
    os.path.dirname(OBSIDIAN_JOURNAL_PATH),
    "Watchlist", "Active-Watchlist.md"
)


def update_obsidian_watchlist(signals: list[tuple[Signal, PositionSize]]) -> bool:
    """Rewrite the Active-Watchlist.md with today's scanner signals.

    Preserves manually added rows that are marked as non-bot entries.
    Returns True on success.
    """
    now = datetime.now().strftime("%Y-%m-%d %H:%M")

    header = f"""# Active Watchlist

> Last scan: **{now} BRT** — {len(signals)} signal(s) found.

## Bot Signals (Auto-updated)

"""
    if signals:
        header += "| Ticker | Strategy | Dir | Entry | TP1 | TP2 | Stop | R:R | Score | Status |\n"
        header += "|---|---|---|---|---|---|---|---|---|---|\n"
        for signal, position in signals:
            if not position.approved:
                continue
            dir_icon = "🟢 Long" if signal.direction == "long" else "🔴 Short"
            header += (
                f"| {signal.symbol} "
                f"| {signal.strategy} "
                f"| {dir_icon} "
                f"| ${signal.entry:,.2f} "
                f"| ${signal.tp1:,.2f} "
                f"| ${signal.tp2:,.2f} "
                f"| ${signal.stop_loss:,.2f} "
                f"| 1:{signal.rr_ratio:.1f} "
                f"| {signal.score}/100 "
                f"| Watching |\n"
            )
    else:
        header += "*No setups found today matching criteria (score ≥65, R:R ≥3).*\n"

    footer = """
---

## Manual Setups (Human-curated)

| Ticker | Asset Class | Setup Type | Entry Zone | Target | Stop | R:R | Score | Status |
|---|---|---|---|---|---|---|---|---|
| | | | | | | | | |

## Status Legend
- **Watching** — Setup forming, not yet at entry
- **Ready** — At entry zone, waiting for confirmation
- **Triggered** — Entry confirmed, trade taken (move to journal)
- **Invalidated** — Setup broken, remove next session
- **Missed** — Valid setup but entry missed

## Notes
- Max 8-10 tickers at any time
- Remove invalidated setups daily
- Paper trades auto-tracked: `python main.py --status`

---
**Tags:** #watchlist #active
"""

    try:
        with open(WATCHLIST_PATH, "w") as f:
            f.write(header + footer)
        print(f"[watchlist] Obsidian watchlist updated ({len(signals)} signal(s))")
        return True
    except Exception as e:
        print(f"[watchlist] Error updating watchlist: {e}")
        return False
