"""Market scanner: scan watchlist, find setups, score them."""

from __future__ import annotations

from data.fetcher import fetch_ohlcv
from data.indicators import add_all_indicators, daily_bias
from strategy.base import Signal
from strategy.ema_pullback import EMAPullbackStrategy
from strategy.breakout import BreakoutRetestStrategy
from strategy.rsi_divergence import RSIDivergenceStrategy
from risk.manager import RiskManager, PositionSize
from config import WATCHLIST, TIMEFRAMES, MIN_SETUP_SCORE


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

        for symbol in symbols:
            print(f"  → {symbol}...", end=" ")
            results = scan_symbol(exchange_id, symbol, mtype)
            if results:
                print(f"FOUND {len(results)} setup(s)!")
                all_signals.extend(results)
            else:
                print("no setup")

    # Sort by score descending
    all_signals.sort(key=lambda x: x[0].score, reverse=True)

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
        lines.append(str(position))
        lines.append("")

    return "\n".join(lines)
