"""Exit Manager — handles partial exits, breakeven, trailing stops, time exits.

Called by the live monitor every 4h to evaluate open trades against current price.
"""
from __future__ import annotations
import json
from datetime import datetime, timezone

from bot.log import get_logger

logger = get_logger(__name__)

from paper.tracker import (
    get_open_trades, record_partial_exit, set_breakeven,
    update_trailing_sl, close_paper_trade, PaperTrade
)
from config import PARTIAL_EXIT_RATIOS, MAX_CANDLES_OPEN


def evaluate_trade(trade: PaperTrade, current_high: float, current_low: float,
                   current_close: float, current_atr: float) -> list[str]:
    """Evaluate a single open trade against current price action.

    Returns list of action strings taken (for logging/alerting).
    """
    actions = []
    partial_ratios = PARTIAL_EXIT_RATIOS  # [0.40, 0.35, 0.25]

    if trade.direction == "long":
        current_price = current_close

        # Check SL first (including trailing)
        sl = trade.trailing_sl if trade.trailing_active else trade.stop_loss
        if current_low <= sl:
            # Gap simulation: fill at the worse of SL or actual low
            fill_price = min(current_low, sl)
            gap_detected = fill_price < sl
            notes = "SL hit during monitor check"
            if gap_detected:
                notes += f" (gap: filled at ${fill_price:,.4f} vs SL ${sl:,.4f})"
                logger.warning("Gap detected on %s: SL at $%s but low was $%s",
                               trade.symbol, f"{sl:,.4f}", f"{current_low:,.4f}")
            close_paper_trade(trade.id, fill_price, "sl_hit", notes)
            actions.append(f"SL_HIT: {trade.symbol} closed at ${fill_price:,.4f} (-1R remaining)")
            return actions

        # TP1 check (if not already hit)
        if trade.status == "open" and current_high >= trade.tp1:
            units_tp1 = round(trade.units * partial_ratios[0], 6)
            record_partial_exit(trade.id, "tp1", trade.tp1, units_tp1)
            set_breakeven(trade.id)
            actions.append(f"TP1_HIT: {trade.symbol} @ ${trade.tp1:,.4f} — {units_tp1:.4f} units exited (40%), SL → breakeven")

        # TP2 check
        elif trade.status == "tp1_hit" and current_high >= trade.tp2:
            units_tp2 = round(trade.units * partial_ratios[1], 6)
            record_partial_exit(trade.id, "tp2", trade.tp2, units_tp2)
            # Activate trailing stop at 1.5 ATR below current price
            new_trailing_sl = current_close - current_atr * 1.5
            update_trailing_sl(trade.id, new_trailing_sl)
            actions.append(f"TP2_HIT: {trade.symbol} @ ${trade.tp2:,.4f} — {units_tp2:.4f} units (35%), trailing stop activated @ ${new_trailing_sl:,.4f}")

        # TP3 check
        elif trade.status == "tp2_hit" and current_high >= trade.tp3:
            units_tp3 = trade.units_remaining if trade.units_remaining > 0 else round(trade.units * partial_ratios[2], 6)
            record_partial_exit(trade.id, "tp3", trade.tp3, units_tp3)
            actions.append(f"TP3_HIT: {trade.symbol} @ ${trade.tp3:,.4f} — full position closed 🎯")

        # Trailing stop update (after TP2)
        elif trade.trailing_active and current_close - current_atr * 1.5 > trade.trailing_sl:
            new_sl = current_close - current_atr * 1.5
            update_trailing_sl(trade.id, new_sl)
            actions.append(f"TRAIL: {trade.symbol} SL moved to ${new_sl:,.4f}")

    else:  # short (mirror logic)
        sl = trade.trailing_sl if trade.trailing_active else trade.stop_loss
        if current_high >= sl:
            # Gap simulation: fill at the worse of SL or actual high
            fill_price = max(current_high, sl)
            gap_detected = fill_price > sl
            notes = "SL hit during monitor check"
            if gap_detected:
                notes += f" (gap: filled at ${fill_price:,.4f} vs SL ${sl:,.4f})"
                logger.warning("Gap detected on %s short: SL at $%s but high was $%s",
                               trade.symbol, f"{sl:,.4f}", f"{current_high:,.4f}")
            close_paper_trade(trade.id, fill_price, "sl_hit", notes)
            actions.append(f"SL_HIT: {trade.symbol} short closed at ${fill_price:,.4f} (-1R remaining)")
            return actions

        if trade.status == "open" and current_low <= trade.tp1:
            units_tp1 = round(trade.units * partial_ratios[0], 6)
            record_partial_exit(trade.id, "tp1", trade.tp1, units_tp1)
            set_breakeven(trade.id)
            actions.append(f"TP1_HIT: {trade.symbol} short @ ${trade.tp1:,.4f} — 40% exited, SL → breakeven")

        elif trade.status == "tp1_hit" and current_low <= trade.tp2:
            units_tp2 = round(trade.units * partial_ratios[1], 6)
            record_partial_exit(trade.id, "tp2", trade.tp2, units_tp2)
            new_trailing_sl = current_close + current_atr * 1.5
            update_trailing_sl(trade.id, new_trailing_sl)
            actions.append(f"TP2_HIT: {trade.symbol} short @ ${trade.tp2:,.4f} — 35% exited, trailing @ ${new_trailing_sl:,.4f}")

        elif trade.status == "tp2_hit" and current_low <= trade.tp3:
            units_tp3 = trade.units_remaining if trade.units_remaining > 0 else round(trade.units * partial_ratios[2], 6)
            record_partial_exit(trade.id, "tp3", trade.tp3, units_tp3)
            actions.append(f"TP3_HIT: {trade.symbol} short @ ${trade.tp3:,.4f} — full position closed 🎯")

        elif trade.trailing_active and current_close + current_atr * 1.5 < trade.trailing_sl:
            new_sl = current_close + current_atr * 1.5
            update_trailing_sl(trade.id, new_sl)
            actions.append(f"TRAIL: {trade.symbol} short SL moved to ${new_sl:,.4f}")

    # Time-based exit: thesis expired
    if trade.status in ("open", "tp1_hit") and trade.opened_at:
        try:
            opened = datetime.fromisoformat(trade.opened_at)
            now = datetime.now(timezone.utc)
            if opened.tzinfo is None:
                opened = opened.replace(tzinfo=timezone.utc)
            elapsed_hours = (now - opened).total_seconds() / 3600
            if elapsed_hours > MAX_CANDLES_OPEN * 4:  # 10 days
                units_remaining = trade.units_remaining if trade.units_remaining > 0 else trade.units
                close_paper_trade(trade.id, current_close, "closed", "Time exit: thesis expired after 10 days")
                actions.append(f"TIME_EXIT: {trade.symbol} closed at ${current_close:,.4f} — 10-day limit reached")
        except Exception:
            pass

    return actions


def run_exit_check(dry_run: bool = False) -> list[str]:
    """Check all open trades against latest prices. Returns all actions taken."""
    from data.fetcher import fetch_ohlcv
    from data.indicators import add_all_indicators
    from config import WATCHLIST

    open_trades = get_open_trades()
    if not open_trades:
        return []

    all_actions = []

    # Build symbol → exchange map
    symbol_exchange = {}
    for mtype, config in WATCHLIST.items():
        for sym in config["symbols"]:
            symbol_exchange[sym] = config["exchange"]

    for trade in open_trades:
        exchange_id = symbol_exchange.get(trade.symbol, "binance")
        try:
            df = fetch_ohlcv(exchange_id, trade.symbol, "4h", limit=50)
            df = add_all_indicators(df)
            latest = df.iloc[-1]
            actions = evaluate_trade(
                trade,
                current_high=latest["high"],
                current_low=latest["low"],
                current_close=latest["close"],
                current_atr=latest["atr"],
            )
            if dry_run:
                for a in actions:
                    print(f"[dry-run] {a}")
            else:
                all_actions.extend(actions)
        except Exception as e:
            print(f"[exit_manager] Error checking {trade.symbol}: {e}")

    return all_actions
