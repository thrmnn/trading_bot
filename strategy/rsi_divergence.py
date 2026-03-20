"""RSI Divergence strategy.

Detects bullish/bearish divergence between price and RSI at swing extremes.
High-probability reversal setups — complements trend-following strategies.
"""

from __future__ import annotations

import pandas as pd
import numpy as np

from strategy.base import Strategy, Signal


class RSIDivergenceStrategy(Strategy):

    @property
    def name(self) -> str:
        return "RSI Divergence"

    def scan(self, df: pd.DataFrame, symbol: str, timeframe: str) -> Signal | None:
        if len(df) < 50:
            return None

        # Check bullish divergence (oversold zone)
        signal = self._check_bullish_divergence(df, symbol, timeframe)
        if signal:
            return signal

        # Check bearish divergence (overbought zone)
        signal = self._check_bearish_divergence(df, symbol, timeframe)
        if signal:
            return signal

        return None

    def _find_swing_lows(self, series: pd.Series, window: int = 3) -> list[int]:
        """Find indices of swing lows (local minima)."""
        lows = []
        for i in range(window, len(series) - window):
            if series.iloc[i] == series.iloc[i-window:i+window+1].min():
                lows.append(i)
        return lows

    def _find_swing_highs(self, series: pd.Series, window: int = 3) -> list[int]:
        """Find indices of swing highs (local maxima)."""
        highs = []
        for i in range(window, len(series) - window):
            if series.iloc[i] == series.iloc[i-window:i+window+1].max():
                highs.append(i)
        return highs

    def _check_bullish_divergence(
        self, df: pd.DataFrame, symbol: str, timeframe: str
    ) -> Signal | None:
        """Bullish divergence: price lower low, RSI higher low. Enter long."""
        # Only look at last 40 candles for recent swings
        lookback = df.iloc[-40:]

        price_lows_idx = self._find_swing_lows(lookback["low"])
        rsi_lows_idx = self._find_swing_lows(lookback["rsi"])

        if len(price_lows_idx) < 2 or len(rsi_lows_idx) < 2:
            return None

        # Get the two most recent swing lows
        p1_idx, p2_idx = price_lows_idx[-2], price_lows_idx[-1]
        r1_idx, r2_idx = rsi_lows_idx[-2], rsi_lows_idx[-1]

        p1 = lookback["low"].iloc[p1_idx]
        p2 = lookback["low"].iloc[p2_idx]
        r1 = lookback["rsi"].iloc[r1_idx]
        r2 = lookback["rsi"].iloc[r2_idx]

        # Divergence: price lower low, RSI higher low
        price_lower_low = p2 < p1 * 0.999   # Price made a new low
        rsi_higher_low = r2 > r1 + 2.0      # RSI did NOT make new low (diverging)

        # RSI must be in oversold zone (< 40) at the second low
        rsi_oversold = r2 < 42

        # Recent swing must be recent (within last 5 candles)
        recent_enough = p2_idx >= len(lookback) - 6

        if not (price_lower_low and rsi_higher_low and rsi_oversold and recent_enough):
            return None

        latest = df.iloc[-1]
        atr = latest["atr"]

        # Entry: current close (after divergence confirmed)
        entry = latest["close"]

        # Stop: below the swing low of the divergence
        stop_loss = lookback["low"].iloc[p2_idx] - atr * 0.5
        risk = entry - stop_loss

        if risk <= 0:
            return None

        tp1, tp2, tp3 = self._calculate_long_targets(df, entry, risk)

        # Minimum R:R check
        rr = (tp2 - entry) / risk
        if rr < 2.5:
            return None

        score = self.score_setup(df, divergence_type="bullish", r1=r1, r2=r2, p1=p1, p2=p2)
        if score < 60:
            return None

        reasoning = (
            f"Bullish RSI divergence: price {p1:.2f}\u2192{p2:.2f} (lower low) "
            f"but RSI {r1:.0f}\u2192{r2:.0f} (higher low). "
            f"Oversold reversal. ATR: {atr:.4f}."
        )

        return Signal(
            symbol=symbol,
            direction="long",
            strategy=self.name,
            entry=round(entry, 4),
            stop_loss=round(stop_loss, 4),
            tp1=round(tp1, 4),
            tp2=round(tp2, 4),
            tp3=round(tp3, 4),
            score=score,
            timeframe=timeframe,
            reasoning=reasoning,
        )

    def _check_bearish_divergence(
        self, df: pd.DataFrame, symbol: str, timeframe: str
    ) -> Signal | None:
        """Bearish divergence: price higher high, RSI lower high. Enter short."""
        lookback = df.iloc[-40:]

        price_highs_idx = self._find_swing_highs(lookback["high"])
        rsi_highs_idx = self._find_swing_highs(lookback["rsi"])

        if len(price_highs_idx) < 2 or len(rsi_highs_idx) < 2:
            return None

        p1_idx, p2_idx = price_highs_idx[-2], price_highs_idx[-1]
        r1_idx, r2_idx = rsi_highs_idx[-2], rsi_highs_idx[-1]

        p1 = lookback["high"].iloc[p1_idx]
        p2 = lookback["high"].iloc[p2_idx]
        r1 = lookback["rsi"].iloc[r1_idx]
        r2 = lookback["rsi"].iloc[r2_idx]

        price_higher_high = p2 > p1 * 1.001
        rsi_lower_high = r2 < r1 - 2.0
        rsi_overbought = r2 > 58
        recent_enough = p2_idx >= len(lookback) - 6

        if not (price_higher_high and rsi_lower_high and rsi_overbought and recent_enough):
            return None

        latest = df.iloc[-1]
        atr = latest["atr"]

        entry = latest["close"]
        stop_loss = lookback["high"].iloc[p2_idx] + atr * 0.5
        risk = stop_loss - entry

        if risk <= 0:
            return None

        tp1, tp2, tp3 = self._calculate_short_targets(df, entry, risk)

        rr = (entry - tp2) / risk
        if rr < 2.5:
            return None

        score = self.score_setup(df, divergence_type="bearish", r1=r1, r2=r2, p1=p1, p2=p2)
        if score < 60:
            return None

        reasoning = (
            f"Bearish RSI divergence: price {p1:.2f}\u2192{p2:.2f} (higher high) "
            f"but RSI {r1:.0f}\u2192{r2:.0f} (lower high). "
            f"Overbought exhaustion. ATR: {atr:.4f}."
        )

        return Signal(
            symbol=symbol,
            direction="short",
            strategy=self.name,
            entry=round(entry, 4),
            stop_loss=round(stop_loss, 4),
            tp1=round(tp1, 4),
            tp2=round(tp2, 4),
            tp3=round(tp3, 4),
            score=score,
            timeframe=timeframe,
            reasoning=reasoning,
        )

    def _find_swing_highs_above(self, df: pd.DataFrame, above: float, lookback: int = 50) -> list[float]:
        """Find swing highs above a price level, sorted ascending."""
        window = df.iloc[-lookback:]
        highs = []
        for i in range(2, len(window) - 2):
            h = window["high"].iloc[i]
            if h > above and h >= window["high"].iloc[i-1] and h >= window["high"].iloc[i-2] and h >= window["high"].iloc[i+1] and h >= window["high"].iloc[i+2]:
                highs.append(h)
        return sorted(set(highs))

    def _find_swing_lows_below(self, df: pd.DataFrame, below: float, lookback: int = 50) -> list[float]:
        """Find swing lows below a price level, sorted descending."""
        window = df.iloc[-lookback:]
        lows = []
        for i in range(2, len(window) - 2):
            l = window["low"].iloc[i]
            if l < below and l <= window["low"].iloc[i-1] and l <= window["low"].iloc[i-2] and l <= window["low"].iloc[i+1] and l <= window["low"].iloc[i+2]:
                lows.append(l)
        return sorted(set(lows), reverse=True)

    def _calculate_long_targets(self, df: pd.DataFrame, entry: float, risk: float) -> tuple[float, float, float]:
        """Calculate structure-aware TP targets for long trades."""
        latest = df.iloc[-1]
        swing_highs = self._find_swing_highs_above(df, entry)

        # TP1: nearest swing high above entry within 3x risk
        tp1_candidates = [h for h in swing_highs if h <= entry + risk * 3.5]
        tp1 = tp1_candidates[0] if tp1_candidates else entry + risk * 2.0

        # TP2: second swing high, or EMA200 if above and beyond TP1
        tp2_candidates = [h for h in swing_highs if h > tp1]
        ema200 = latest.get("ema_200", 0)
        if tp2_candidates:
            tp2 = tp2_candidates[0]
        elif ema200 and ema200 > tp1:
            tp2 = ema200
        else:
            tp2 = entry + risk * 3.0

        # TP3: measured move — fibonacci 0.618 extension from recent swing low
        recent_low = df["low"].iloc[-30:].min()
        move = entry - recent_low
        tp3_measured = entry + move * 0.618
        tp3 = max(tp3_measured, tp2 + risk * 0.5, entry + risk * 4.0)

        # Sanity check: ensure targets are in correct order
        tp1 = max(tp1, entry + risk * 1.5)
        tp2 = max(tp2, tp1 + risk * 0.5)
        tp3 = max(tp3, tp2 + risk * 0.5)

        return round(tp1, 4), round(tp2, 4), round(tp3, 4)

    def _calculate_short_targets(self, df: pd.DataFrame, entry: float, risk: float) -> tuple[float, float, float]:
        """Calculate structure-aware TP targets for short trades."""
        latest = df.iloc[-1]
        swing_lows = self._find_swing_lows_below(df, entry)

        tp1_candidates = [l for l in swing_lows if l >= entry - risk * 3.5]
        tp1 = tp1_candidates[0] if tp1_candidates else entry - risk * 2.0

        tp2_candidates = [l for l in swing_lows if l < tp1]
        ema200 = latest.get("ema_200", 0)
        if tp2_candidates:
            tp2 = tp2_candidates[0]
        elif ema200 and ema200 < tp1:
            tp2 = ema200
        else:
            tp2 = entry - risk * 3.0

        recent_high = df["high"].iloc[-30:].max()
        move = recent_high - entry
        tp3_measured = entry - move * 0.618
        tp3 = min(tp3_measured, tp2 - risk * 0.5, entry - risk * 4.0)

        # Sanity check: ensure targets are in correct order
        tp1 = min(tp1, entry - risk * 1.5)
        tp2 = min(tp2, tp1 - risk * 0.5)
        tp3 = min(tp3, tp2 - risk * 0.5)

        return round(tp1, 4), round(tp2, 4), round(tp3, 4)

    def score_setup(
        self, df: pd.DataFrame,
        divergence_type: str = "bullish",
        r1: float = 0, r2: float = 0,
        p1: float = 0, p2: float = 0,
    ) -> int:
        """Score RSI divergence setup 0-100."""
        score = 0
        latest = df.iloc[-1]

        # 1. RSI divergence magnitude (0-30)
        # Larger divergence gap = stronger signal
        rsi_gap = abs(r2 - r1)
        if rsi_gap >= 8:
            score += 30
        elif rsi_gap >= 5:
            score += 20
        elif rsi_gap >= 3:
            score += 12

        # 2. RSI extreme level (0-20)
        # Deeper oversold/overbought = stronger reversal potential
        if divergence_type == "bullish":
            if r2 < 30:
                score += 20
            elif r2 < 35:
                score += 15
            elif r2 < 42:
                score += 8
        else:
            if r2 > 70:
                score += 20
            elif r2 > 65:
                score += 15
            elif r2 > 58:
                score += 8

        # 3. Price divergence magnitude (0-20)
        price_gap_pct = abs(p2 - p1) / p1 * 100
        if price_gap_pct >= 2.0:
            score += 20
        elif price_gap_pct >= 1.0:
            score += 12
        elif price_gap_pct >= 0.5:
            score += 6

        # 4. Volume on signal candle (0-15)
        if latest["volume_ratio"] >= 1.3:
            score += 15
        elif latest["volume_ratio"] >= 1.0:
            score += 8
        elif latest["volume_ratio"] >= 0.7:
            score += 4

        # 5. ATR context (0-15)
        # Higher ATR = more room to move after divergence
        if latest["atr_ratio"] >= 1.0:
            score += 15
        elif latest["atr_ratio"] >= 0.8:
            score += 8

        return min(score, 100)
