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

from data.fetcher import fetch_ohlcv
from data.indicators import add_all_indicators
from strategy.ema_pullback import EMAPullbackStrategy
from strategy.breakout import BreakoutRetestStrategy
from config import WATCHLIST, TIMEFRAMES

STRATEGIES = [EMAPullbackStrategy(), BreakoutRetestStrategy()]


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
        print(f"[backtest] Failed to fetch {symbol}: {e}")
        return []

    trades = []
    warmup = 210  # Need 200+ candles for EMA200

    print(f"[backtest] {symbol}: {len(df_full)} candles, scanning from candle {warmup}...")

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
            trades.append(trade)
            break  # One signal per candle per symbol (avoid duplicates)

    print(f"[backtest] {symbol}: {len(trades)} signals found")
    return trades


def _evaluate_signal(
    signal, future: pd.DataFrame, signal_idx: int, signal_time: str
) -> BacktestTrade:
    """Walk forward through future candles to find TP or SL hit."""
    trade = BacktestTrade(
        symbol=signal.symbol,
        strategy=signal.strategy,
        direction=signal.direction,
        entry=signal.entry,
        stop_loss=signal.stop_loss,
        tp1=signal.tp1,
        tp2=signal.tp2,
        tp3=signal.tp3,
        score=signal.score,
        signal_idx=signal_idx,
        signal_time=signal_time,
    )

    risk = abs(signal.entry - signal.stop_loss)
    if risk == 0:
        trade.outcome = "open"
        return trade

    for j, (_, candle) in enumerate(future.iterrows()):
        if signal.direction == "long":
            # SL hit?
            if candle["low"] <= signal.stop_loss:
                trade.outcome = "sl"
                trade.exit_price = signal.stop_loss
                trade.pnl_r = -1.0
                trade.candles_held = j + 1
                return trade
            # TP hits (in order)
            if candle["high"] >= signal.tp3:
                trade.outcome = "tp3"
                trade.exit_price = signal.tp3
                trade.pnl_r = (signal.tp3 - signal.entry) / risk
                trade.candles_held = j + 1
                return trade
            if candle["high"] >= signal.tp2:
                trade.outcome = "tp2"
                trade.exit_price = signal.tp2
                trade.pnl_r = (signal.tp2 - signal.entry) / risk
                trade.candles_held = j + 1
                return trade
            if candle["high"] >= signal.tp1:
                trade.outcome = "tp1"
                trade.exit_price = signal.tp1
                trade.pnl_r = (signal.tp1 - signal.entry) / risk
                trade.candles_held = j + 1
                return trade
        else:  # short
            if candle["high"] >= signal.stop_loss:
                trade.outcome = "sl"
                trade.exit_price = signal.stop_loss
                trade.pnl_r = -1.0
                trade.candles_held = j + 1
                return trade
            if candle["low"] <= signal.tp3:
                trade.outcome = "tp3"
                trade.exit_price = signal.tp3
                trade.pnl_r = (signal.entry - signal.tp3) / risk
                trade.candles_held = j + 1
                return trade
            if candle["low"] <= signal.tp2:
                trade.outcome = "tp2"
                trade.exit_price = signal.tp2
                trade.pnl_r = (signal.entry - signal.tp2) / risk
                trade.candles_held = j + 1
                return trade
            if candle["low"] <= signal.tp1:
                trade.outcome = "tp1"
                trade.exit_price = signal.tp1
                trade.pnl_r = (signal.entry - signal.tp1) / risk
                trade.candles_held = j + 1
                return trade

    # No TP or SL hit in 50 candles — mark as open/expired
    trade.outcome = "open"
    trade.exit_price = future.iloc[-1]["close"]
    trade.pnl_r = (future.iloc[-1]["close"] - signal.entry) / risk if signal.direction == "long" else (signal.entry - future.iloc[-1]["close"]) / risk
    trade.candles_held = len(future)
    return trade
