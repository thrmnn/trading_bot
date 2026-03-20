"""Portfolio Correlation Guard — prevent taking highly correlated positions.

Computes rolling Pearson correlation between symbols using daily close data,
caches the matrix for 24 hours, and filters signals that would create
concentrated exposure.
"""

from __future__ import annotations

import os
import time
from dataclasses import dataclass

import numpy as np
import pandas as pd

from config import (
    MAX_CORRELATION,
    CORRELATION_LOOKBACK_DAYS,
    WATCHLIST,
)
from data.fetcher import fetch_ohlcv
from bot.log import get_logger
from utils.filelock import atomic_json_read, atomic_json_write

logger = get_logger(__name__)

CACHE_FILE = os.path.join(os.path.dirname(__file__), "correlation_cache.json")
CACHE_TTL_SECONDS = 24 * 60 * 60  # 24 hours


@dataclass
class RejectedSignal:
    """A signal that was rejected by the correlation guard."""

    symbol: str
    reason: str
    correlated_with: str
    correlation: float


class CorrelationGuard:
    """Filter signals whose underlying assets are too highly correlated.

    Uses daily close prices over a configurable lookback window and a Pearson
    correlation threshold.  The correlation matrix is cached in-memory and on
    disk for up to 24 hours to avoid redundant API calls.
    """

    def __init__(
        self,
        max_correlation: float = MAX_CORRELATION,
        lookback_days: int = CORRELATION_LOOKBACK_DAYS,
    ):
        self.max_correlation = max_correlation
        self.lookback_days = lookback_days
        self._cached_matrix: pd.DataFrame | None = None
        self._cached_at: float = 0.0
        self._load_cache()

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    def build_correlation_matrix(
        self,
        symbols: list[str],
        exchange_map: dict[str, str],
    ) -> pd.DataFrame:
        """Build a Pearson correlation matrix from daily close prices.

        Args:
            symbols: List of trading symbols (e.g. ``["BTC/USDT", "ETH/USDT"]``).
            exchange_map: ``{symbol: exchange_id}`` mapping.

        Returns:
            ``pandas.DataFrame`` — correlation matrix indexed/columned by symbol.
        """
        closes: dict[str, pd.Series] = {}

        for symbol in symbols:
            try:
                exchange_id = exchange_map.get(symbol, "binance")
                df = fetch_ohlcv(
                    exchange_id,
                    symbol,
                    timeframe="1d",
                    limit=self.lookback_days + 10,  # small buffer
                )
                series = df["close"].tail(self.lookback_days)
                if len(series) >= 5:  # need a minimum of data points
                    closes[symbol] = series
            except Exception as e:
                logger.warning("Could not fetch %s: %s", symbol, e)

        if len(closes) < 2:
            return pd.DataFrame()

        # Align on shared dates and compute correlation
        price_df = pd.DataFrame(closes)
        price_df = price_df.dropna(axis=0, how="any")

        if len(price_df) < 5:
            return pd.DataFrame()

        matrix = price_df.corr(method="pearson")

        # Cache result
        self._cached_matrix = matrix
        self._cached_at = time.time()
        self._save_cache(matrix)

        return matrix

    def filter_signals(
        self,
        signals: list,
        open_positions: list,
    ) -> tuple[list, list[RejectedSignal]]:
        """Filter new signals against open positions and each other.

        Args:
            signals: List of ``(Signal, PositionSize)`` tuples (new candidates).
            open_positions: List of objects with a ``.symbol`` attribute
                (e.g. ``PaperTrade`` instances from the tracker).

        Returns:
            ``(approved, rejected)`` where *approved* keeps the original
            ``(Signal, PositionSize)`` tuples and *rejected* is a list of
            :class:`RejectedSignal` objects.
        """
        if not signals:
            return [], []

        # Gather all involved symbols
        signal_symbols = [s.symbol for s, _ in signals]
        open_symbols = [p.symbol for p in open_positions]
        all_symbols = list(dict.fromkeys(signal_symbols + open_symbols))  # dedup, preserve order

        # Build exchange map from WATCHLIST config
        exchange_map = _build_exchange_map()

        # Use cached matrix if still fresh and covers all symbols
        matrix = self._get_matrix(all_symbols, exchange_map)

        if matrix.empty:
            # Can't compute correlations — let everything through
            return list(signals), []

        approved: list = []
        rejected: list[RejectedSignal] = []

        # Sort signals by score descending so higher-scored ones get priority
        scored_signals = sorted(signals, key=lambda x: x[0].score, reverse=True)

        # Track which symbols have been approved this round
        approved_symbols: list[str] = list(open_symbols)  # open positions are implicitly "approved"

        for signal, position in scored_signals:
            sym = signal.symbol

            if sym not in matrix.columns:
                # No data for this symbol — let it through
                approved.append((signal, position))
                approved_symbols.append(sym)
                continue

            blocked = False

            for existing_sym in approved_symbols:
                if existing_sym == sym:
                    continue
                if existing_sym not in matrix.columns:
                    continue

                corr = abs(matrix.loc[sym, existing_sym])

                if corr > self.max_correlation:
                    rejected.append(RejectedSignal(
                        symbol=sym,
                        reason=(
                            f"Correlation {corr:.2f} with {existing_sym} "
                            f"exceeds threshold {self.max_correlation}"
                        ),
                        correlated_with=existing_sym,
                        correlation=round(corr, 4),
                    ))
                    blocked = True
                    break

            if not blocked:
                approved.append((signal, position))
                approved_symbols.append(sym)

        return approved, rejected

    def get_portfolio_correlation_report(self) -> str:
        """Return a human-readable correlation matrix for the dashboard."""
        matrix = self._cached_matrix

        if matrix is None or matrix.empty:
            return "Correlation matrix not yet computed."

        symbols = list(matrix.columns)
        # Abbreviate symbols for display
        abbrevs = [_abbreviate(s) for s in symbols]

        # Header
        col_width = 8
        header = " " * 10 + "".join(a.rjust(col_width) for a in abbrevs)
        lines = [header, "-" * len(header)]

        for i, sym in enumerate(symbols):
            row_label = abbrevs[i].ljust(10)
            cells = []
            for j, other in enumerate(symbols):
                val = matrix.iloc[i, j]
                if i == j:
                    cells.append("   ---  ")
                else:
                    marker = "*" if abs(val) > self.max_correlation else " "
                    cells.append(f" {val:+.2f}{marker} ")
            lines.append(row_label + "".join(cells))

        age_min = (time.time() - self._cached_at) / 60 if self._cached_at else 0
        lines.append(f"\nCache age: {age_min:.0f} min | Threshold: {self.max_correlation} | * = above threshold")

        return "\n".join(lines)

    # ------------------------------------------------------------------
    # Cache helpers
    # ------------------------------------------------------------------

    def _get_matrix(
        self,
        symbols: list[str],
        exchange_map: dict[str, str],
    ) -> pd.DataFrame:
        """Return a correlation matrix, using cache if valid."""
        if self._cache_is_valid(symbols):
            return self._cached_matrix  # type: ignore[return-value]
        return self.build_correlation_matrix(symbols, exchange_map)

    def _cache_is_valid(self, symbols: list[str]) -> bool:
        """Check whether the cached matrix is fresh and covers the requested symbols."""
        if self._cached_matrix is None or self._cached_matrix.empty:
            return False
        if time.time() - self._cached_at > CACHE_TTL_SECONDS:
            return False
        cached_symbols = set(self._cached_matrix.columns)
        needed = set(symbols)
        # Cache is valid if it covers all symbols we need
        return needed.issubset(cached_symbols)

    def _save_cache(self, matrix: pd.DataFrame) -> None:
        """Persist correlation matrix + timestamp to disk."""
        try:
            data = {
                "timestamp": self._cached_at,
                "symbols": list(matrix.columns),
                "matrix": matrix.values.tolist(),
            }
            atomic_json_write(CACHE_FILE, data)
        except Exception as e:
            logger.warning("Failed to save correlation cache: %s", e)

    def _load_cache(self) -> None:
        """Load correlation matrix from disk cache if it exists and is fresh."""
        try:
            data = atomic_json_read(CACHE_FILE, default={})
            if not data or isinstance(data, list):
                return
            ts = data.get("timestamp", 0)
            if time.time() - ts > CACHE_TTL_SECONDS:
                return  # stale
            symbols = data["symbols"]
            values = data["matrix"]
            self._cached_matrix = pd.DataFrame(values, index=symbols, columns=symbols)
            self._cached_at = ts
        except Exception as e:
            logger.warning("Failed to load correlation cache: %s", e)


# ------------------------------------------------------------------
# Module-level helpers
# ------------------------------------------------------------------

def _build_exchange_map() -> dict[str, str]:
    """Build a symbol → exchange_id mapping from the WATCHLIST config."""
    mapping: dict[str, str] = {}
    for _market, cfg in WATCHLIST.items():
        exchange_id = cfg["exchange"]
        for symbol in cfg["symbols"]:
            mapping[symbol] = exchange_id
    return mapping


def _abbreviate(symbol: str) -> str:
    """Shorten a symbol for table display (e.g. ``BTC/USDT`` → ``BTC``)."""
    return symbol.split("/")[0]
