"""Market scanner: scan watchlist, find setups, score them."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor, as_completed

from bot.log import get_logger
from data.fetcher import fetch_ohlcv
from data.indicators import add_all_indicators, daily_bias
from strategy.base import Signal
from strategy.ema_pullback import EMAPullbackStrategy
from strategy.breakout import BreakoutRetestStrategy
from strategy.rsi_divergence import RSIDivergenceStrategy
from risk.manager import RiskManager, PositionSize
from risk.correlation import CorrelationGuard
from risk.strategy_tracker import StrategyTracker
from config import (
    WATCHLIST, TIMEFRAMES, MIN_SETUP_SCORE,
    STRATEGY_MIN_SCORES, MIN_CONFLUENCE,
)
from paper.tracker import get_open_trades
from utils.heartbeat import record_heartbeat
import pandas as pd

logger = get_logger(__name__)
_strategy_tracker = StrategyTracker()


def score_confluence(signal: Signal, df: pd.DataFrame, bias: str) -> int:
    """Count independent confirming factors (0-4).

    Factors:
    1. HTF alignment: daily bias matches signal direction
    2. RSI zone: RSI in favorable zone for direction
    3. Volume: above-average volume on signal candle
    4. Structure: signal near a key level (EMA or S/R)
    """
    count = 0
    latest = df.iloc[-1]

    # 1. HTF alignment
    if (bias == "bullish" and signal.direction == "long") or \
       (bias == "bearish" and signal.direction == "short"):
        count += 1

    # 2. RSI zone
    rsi = latest.get("rsi", 50)
    if signal.direction == "long" and rsi < 55:
        count += 1
    elif signal.direction == "short" and rsi > 45:
        count += 1

    # 3. Volume confirmation
    if latest.get("volume_ratio", 0) >= 1.0:
        count += 1

    # 4. Price near structure (EMA20 or EMA50 within 0.5%)
    price = latest["close"]
    ema20 = latest.get("ema_20", price)
    ema50 = latest.get("ema_50", price)
    near_ema = abs(price - ema20) / price < 0.005 or abs(price - ema50) / price < 0.005
    if near_ema:
        count += 1

    return count


# All registered strategies
STRATEGIES = [
    EMAPullbackStrategy(),
    BreakoutRetestStrategy(),
    RSIDivergenceStrategy(),
]


def scan_symbol(
    exchange_id: str,
    symbol: str,
    market_type: str,
    timeframe: str | None = None,
) -> list[tuple[Signal, PositionSize]]:
    """Scan a single symbol across all strategies.

    Returns list of (Signal, PositionSize) tuples for valid setups.
    """
    tf = timeframe or TIMEFRAMES["primary"]
    results = []

    try:
        df = fetch_ohlcv(exchange_id, symbol, tf)
        df = add_all_indicators(df)

        # HTF confirmation
        try:
            df_daily = fetch_ohlcv(exchange_id, symbol, "1d", limit=300)
            df_daily = add_all_indicators(df_daily)
            bias = daily_bias(df_daily)
        except Exception:
            bias = "neutral"

    except Exception as e:
        print(f"[scanner] Error processing {symbol}: {e}")
        return results

    risk_mgr = RiskManager()

    for strategy in STRATEGIES:
        signal = strategy.scan(df, symbol, tf)
        if signal and signal.score >= MIN_SETUP_SCORE:
            # HTF filter
            if bias == "bullish" and signal.direction == "short":
                print(f"  [htf] {symbol} short skipped — daily bias is bullish")
                continue
            if bias == "bearish" and signal.direction == "long":
                print(f"  [htf] {symbol} long skipped — daily bias is bearish")
                continue
            if bias == "neutral":
                signal = signal  # Could reduce score here in future

            # Per-strategy minimum score
            strategy_min = _strategy_tracker.get_adjusted_min_score(signal.strategy)
            if signal.score < strategy_min:
                print(f"  [score] {symbol} {signal.strategy} score {signal.score} < min {strategy_min}")
                continue

            # Confluence gate
            confluence = score_confluence(signal, df, bias)
            signal.confluence = confluence
            if confluence < MIN_CONFLUENCE:
                print(f"  [confluence] {symbol} skipped — only {confluence}/4 factors confirmed")
                continue

            position = risk_mgr.calculate_position(signal, market_type)
            results.append((signal, position))

    return results


def scan_market(market_type: str | None = None) -> list[tuple[Signal, PositionSize]]:
    """Scan all symbols in a market (or all markets if None).

    Returns list of (Signal, PositionSize) tuples sorted by score descending.
    """
    all_signals = []

    markets = WATCHLIST if market_type is None else {market_type: WATCHLIST[market_type]}

    for mtype, config in markets.items():
        exchange_id = config["exchange"]
        symbols = config["symbols"]
        print(f"\n[scanner] Scanning {mtype.upper()} — {len(symbols)} symbols on {exchange_id}...")

        with ThreadPoolExecutor(max_workers=5) as pool:
            futures = {
                pool.submit(scan_symbol, exchange_id, symbol, mtype): symbol
                for symbol in symbols
            }
            for future in as_completed(futures):
                symbol = futures[future]
                try:
                    results = future.result()
                    if results:
                        logger.info("  → %s FOUND %d setup(s)!", symbol, len(results))
                        all_signals.extend(results)
                    else:
                        logger.debug("  → %s no setup", symbol)
                except Exception as e:
                    logger.error("  → %s error: %s", symbol, e)

    # Correlation guard: filter signals correlated with open positions or each other
    corr_guard = CorrelationGuard()
    open_positions = get_open_trades()
    all_signals, rejected = corr_guard.filter_signals(all_signals, open_positions)
    for rej in rejected:
        print(f"  [corr] {rej.symbol} rejected — {rej.reason}")

    # Sort by score descending
    all_signals.sort(key=lambda x: x[0].score, reverse=True)

    # Record successful scan completion for uptime monitoring
    try:
        record_heartbeat("scanner")
    except Exception:
        pass  # Don't let heartbeat failure break the scan

    return all_signals


def format_scan_report(signals: list[tuple[Signal, PositionSize]]) -> str:
    """Format scan results into a readable report."""
    if not signals:
        return "No setups found matching criteria."

    lines = [f"Found {len(signals)} setup(s):\n"]

    for i, (signal, position) in enumerate(signals, 1):
        lines.append(f"{'='*50}")
        lines.append(f"SETUP #{i}")
        lines.append(str(signal))
        lines.append(f"Confluence: {signal.confluence}/4 factors confirmed")
        lines.append(str(position))
        lines.append("")

    return "\n".join(lines)
