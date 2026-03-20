"""Simple vectorized backtester for the trading signal bot.

Replays historical OHLCV data through all strategies candle-by-candle.
Records every signal generated and evaluates its outcome against future price action.
"""

from __future__ import annotations

import sys
import os
sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))

from dataclasses import dataclass, field
from datetime import datetime
from typing import Literal

import pandas as pd

from bot.log import get_logger
from data.fetcher import fetch_ohlcv
from data.indicators import add_all_indicators
from strategy.ema_pullback import EMAPullbackStrategy
from strategy.breakout import BreakoutRetestStrategy
from strategy.rsi_divergence import RSIDivergenceStrategy
from config import WATCHLIST, TIMEFRAMES, ACCOUNT_BALANCE, MAX_RISK_PER_TRADE

logger = get_logger(__name__)

STRATEGIES = [EMAPullbackStrategy(), BreakoutRetestStrategy(), RSIDivergenceStrategy()]


@dataclass
class BacktestTrade:
    symbol: str
    strategy: str
    direction: str
    entry: float
    stop_loss: float
    tp1: float
    tp2: float
    tp3: float
    score: int
    signal_idx: int       # candle index when signal fired
    signal_time: str
    outcome: Literal["tp1", "tp2", "tp3", "sl", "open"] = "open"
    exit_price: float = 0.0
    exit_idx: int = 0
    pnl_r: float = 0.0
    candles_held: int = 0
    equity_after: float = 0.0


def run_backtest(
    symbol: str,
    exchange_id: str,
    timeframe: str = "4h",
    lookback_days: int = 365,
    min_score: int = 65,
) -> list[BacktestTrade]:
    """Run backtest for a single symbol.

    Walks through history candle-by-candle (no lookahead bias).
    Returns list of BacktestTrade results.
    """
    # Fetch enough candles (365 days of 4h = ~2190 candles)
    candles_needed = int(lookback_days * 24 / 4) + 250  # +250 for indicator warmup

    try:
        df_full = fetch_ohlcv(exchange_id, symbol, timeframe, limit=min(candles_needed, 1000))
        df_full = add_all_indicators(df_full)
    except Exception as e:
        logger.error("Failed to fetch %s: %s", symbol, e)
        return []

    trades = []
    warmup = 210  # Need 200+ candles for EMA200
    running_equity = ACCOUNT_BALANCE
    peak_equity = ACCOUNT_BALANCE
    max_drawdown = 0.0

    logger.info("%s: %d candles, scanning from candle %d...", symbol, len(df_full), warmup)

    for i in range(warmup, len(df_full) - 5):
        # Slice: only data available at candle i (no lookahead)
        df_slice = df_full.iloc[:i+1]

        for strategy in STRATEGIES:
            try:
                signal = strategy.scan(df_slice, symbol, timeframe)
            except Exception:
                continue

            if signal is None or signal.score < min_score:
                continue

            # Evaluate outcome using future candles (i+1 onwards)
            future = df_full.iloc[i+1:i+50]  # Look up to 50 candles forward
            if len(future) == 0:
                continue

            trade = _evaluate_signal(signal, future, i, str(df_full.index[i]))
            risk_usd = running_equity * MAX_RISK_PER_TRADE
            running_equity += trade.pnl_r * risk_usd
            trade.equity_after = round(running_equity, 2)
            if running_equity > peak_equity:
                peak_equity = running_equity
            dd = (peak_equity - running_equity) / peak_equity
            if dd > max_drawdown:
                max_drawdown = dd
            trades.append(trade)
            break  # One signal per candle per symbol (avoid duplicates)

    logger.info("%s: %d signals found", symbol, len(trades))
    logger.info("%s: max drawdown %.1f%%, final equity $%s", symbol, max_drawdown * 100, f"{running_equity:,.0f}")
    return trades


def _evaluate_signal(signal, future: pd.DataFrame, signal_idx: int, signal_time: str) -> BacktestTrade:
    """Walk forward through future candles with partial exit simulation."""
    trade = BacktestTrade(
        symbol=signal.symbol, strategy=signal.strategy, direction=signal.direction,
        entry=signal.entry, stop_loss=signal.stop_loss,
        tp1=signal.tp1, tp2=signal.tp2, tp3=signal.tp3,
        score=signal.score, signal_idx=signal_idx, signal_time=signal_time,
    )
    risk = abs(signal.entry - signal.stop_loss)
    if risk == 0:
        return trade

    PARTIAL = [0.40, 0.35, 0.25]  # units exited at TP1, TP2, TP3
    units_remaining = 1.0
    current_sl = signal.stop_loss  # tracks breakeven after TP1
    breakeven_set = False
    trailing_active = False
    trailing_sl = signal.stop_loss
    tp_hits = []
    total_pnl_r = 0.0
    atr_series = future["atr"] if "atr" in future.columns else None

    for j, (_, candle) in enumerate(future.iterrows()):
        current_atr = atr_series.iloc[j] if atr_series is not None and j < len(atr_series) else risk * 0.5

        if signal.direction == "long":
            effective_sl = max(current_sl, trailing_sl) if trailing_active else current_sl

            # SL check
            if candle["low"] <= effective_sl:
                if breakeven_set:
                    # No further loss — already banked TP1 profits
                    pass
                else:
                    total_pnl_r += -1.0 * units_remaining
                    trade.outcome = "sl"
                    trade.exit_price = effective_sl
                trade.candles_held = j + 1
                break

            # TP1
            if "tp1" not in tp_hits and candle["high"] >= signal.tp1:
                pnl = (signal.tp1 - signal.entry) / risk * PARTIAL[0]
                total_pnl_r += pnl
                units_remaining -= PARTIAL[0]
                current_sl = signal.entry  # breakeven
                breakeven_set = True
                tp_hits.append("tp1")
                trade.outcome = "tp1"
                trade.exit_price = signal.tp1

            # TP2
            if "tp2" not in tp_hits and "tp1" in tp_hits and candle["high"] >= signal.tp2:
                pnl = (signal.tp2 - signal.entry) / risk * PARTIAL[1]
                total_pnl_r += pnl
                units_remaining -= PARTIAL[1]
                trailing_sl = candle["close"] - current_atr * 1.5
                trailing_active = True
                tp_hits.append("tp2")
                trade.outcome = "tp2"
                trade.exit_price = signal.tp2

            # TP3
            if "tp3" not in tp_hits and "tp2" in tp_hits and candle["high"] >= signal.tp3:
                pnl = (signal.tp3 - signal.entry) / risk * units_remaining
                total_pnl_r += pnl
                units_remaining = 0
                tp_hits.append("tp3")
                trade.outcome = "tp3"
                trade.exit_price = signal.tp3
                trade.candles_held = j + 1
                break

            # Update trailing SL
            if trailing_active:
                new_trail = candle["close"] - current_atr * 1.5
                if new_trail > trailing_sl:
                    trailing_sl = new_trail

        else:  # short — mirror
            effective_sl = min(current_sl, trailing_sl) if trailing_active else current_sl

            if candle["high"] >= effective_sl:
                if not breakeven_set:
                    total_pnl_r += -1.0 * units_remaining
                trade.outcome = "sl"
                trade.exit_price = effective_sl
                trade.candles_held = j + 1
                break

            if "tp1" not in tp_hits and candle["low"] <= signal.tp1:
                pnl = (signal.entry - signal.tp1) / risk * PARTIAL[0]
                total_pnl_r += pnl
                units_remaining -= PARTIAL[0]
                current_sl = signal.entry
                breakeven_set = True
                tp_hits.append("tp1")
                trade.outcome = "tp1"
                trade.exit_price = signal.tp1

            if "tp2" not in tp_hits and "tp1" in tp_hits and candle["low"] <= signal.tp2:
                pnl = (signal.entry - signal.tp2) / risk * PARTIAL[1]
                total_pnl_r += pnl
                units_remaining -= PARTIAL[1]
                trailing_sl = candle["close"] + current_atr * 1.5
                trailing_active = True
                tp_hits.append("tp2")
                trade.outcome = "tp2"
                trade.exit_price = signal.tp2

            if "tp3" not in tp_hits and "tp2" in tp_hits and candle["low"] <= signal.tp3:
                pnl = (signal.entry - signal.tp3) / risk * units_remaining
                total_pnl_r += pnl
                units_remaining = 0
                tp_hits.append("tp3")
                trade.outcome = "tp3"
                trade.exit_price = signal.tp3
                trade.candles_held = j + 1
                break

            if trailing_active:
                new_trail = candle["close"] + current_atr * 1.5
                if new_trail < trailing_sl:
                    trailing_sl = new_trail

    # Expired without outcome
    if not trade.candles_held:
        trade.outcome = "open"
        if signal.direction == "long":
            final_pnl = (future.iloc[-1]["close"] - signal.entry) / risk * units_remaining
        else:
            final_pnl = (signal.entry - future.iloc[-1]["close"]) / risk * units_remaining
        total_pnl_r += final_pnl
        trade.exit_price = future.iloc[-1]["close"]
        trade.candles_held = len(future)

    trade.pnl_r = round(total_pnl_r, 4)
    return trade
