"""Breakout + Retest strategy.

Detects breakouts through horizontal S/R levels, then looks for retest entries.
"""

from __future__ import annotations

import pandas as pd
import numpy as np

from strategy.base import Strategy, Signal


class BreakoutRetestStrategy(Strategy):

    @property
    def name(self) -> str:
        return "Breakout + Retest"

    def scan(self, df: pd.DataFrame, symbol: str, timeframe: str) -> Signal | None:
        if len(df) < 50:
            return None

        levels = self._find_sr_levels(df)
        if not levels:
            return None

        latest = df.iloc[-1]
        prev = df.iloc[-2]

        for level in levels:
            # Check bullish breakout + retest
            signal = self._check_bullish_breakout(df, latest, prev, level, symbol, timeframe)
            if signal:
                return signal

            # Check bearish breakout + retest
            signal = self._check_bearish_breakout(df, latest, prev, level, symbol, timeframe)
            if signal:
                return signal

        return None

    def _find_sr_levels(self, df: pd.DataFrame, lookback: int = 100) -> list[float]:
        """Find significant support/resistance levels from recent price action."""
        data = df.iloc[-lookback:]
        highs = data["high"].values
        lows = data["low"].values

        levels = []
        tolerance = data["atr"].iloc[-1] * 0.5

        # Find swing highs and lows
        for i in range(2, len(highs) - 2):
            if highs[i] > highs[i - 1] and highs[i] > highs[i - 2] and highs[i] > highs[i + 1] and highs[i] > highs[i + 2]:
                levels.append(highs[i])
            if lows[i] < lows[i - 1] and lows[i] < lows[i - 2] and lows[i] < lows[i + 1] and lows[i] < lows[i + 2]:
                levels.append(lows[i])

        # Cluster nearby levels
        if not levels:
            return []

        levels.sort()
        clustered = [levels[0]]
        for level in levels[1:]:
            if abs(level - clustered[-1]) < tolerance:
                clustered[-1] = (clustered[-1] + level) / 2  # Average the cluster
            else:
                clustered.append(level)

        # Sort by proximity to current price
        current = df["close"].iloc[-1]
        clustered.sort(key=lambda x: abs(x - current))

        return clustered[:5]  # Top 5 nearest levels

    def _check_bullish_breakout(
        self, df: pd.DataFrame, latest: pd.Series, prev: pd.Series, level: float, symbol: str, timeframe: str
    ) -> Signal | None:
        """Check for bullish breakout + retest of a resistance level."""
        atr = latest["atr"]

        # Was resistance: price was below this level recently
        recent_below = any(df["close"].iloc[-15:-5] < level)
        # Broke above: a candle closed decisively above
        broke_above = any(df["close"].iloc[-8:-2] > level + atr * 0.2)

        if not (recent_below and broke_above):
            return None

        # Retest: price pulled back to the level
        retest_zone = abs(prev["low"] - level) < atr * 0.5
        if not retest_zone:
            return None

        # Confirmation: bullish candle at retest
        is_bullish = latest["close"] > latest["open"]
        holds_above = latest["close"] > level

        if not (is_bullish and holds_above):
            return None

        # Volume check on breakout
        if latest["volume_ratio"] < 0.8:
            return None

        score = self.score_setup(df)
        if score < 65:
            return None

        entry = latest["close"]
        stop_loss = prev["low"] - atr * 0.5
        risk = entry - stop_loss

        tp1, tp2, tp3 = self._calculate_long_targets(df, entry, risk)

        reasoning = (
            f"Breakout above ${level:,.2f} resistance with retest confirmation. "
            f"RSI: {latest['rsi']:.0f}, Volume: {latest['volume_ratio']:.1f}x avg."
        )

        return Signal(
            symbol=symbol,
            direction="long",
            strategy=self.name,
            entry=round(entry, 2),
            stop_loss=round(stop_loss, 2),
            tp1=round(tp1, 2),
            tp2=round(tp2, 2),
            tp3=round(tp3, 2),
            score=score,
            timeframe=timeframe,
            reasoning=reasoning,
        )

    def _check_bearish_breakout(
        self, df: pd.DataFrame, latest: pd.Series, prev: pd.Series, level: float, symbol: str, timeframe: str
    ) -> Signal | None:
        """Check for bearish breakout + retest of a support level."""
        atr = latest["atr"]

        recent_above = any(df["close"].iloc[-15:-5] > level)
        broke_below = any(df["close"].iloc[-8:-2] < level - atr * 0.2)

        if not (recent_above and broke_below):
            return None

        retest_zone = abs(prev["high"] - level) < atr * 0.5
        if not retest_zone:
            return None

        is_bearish = latest["close"] < latest["open"]
        holds_below = latest["close"] < level

        if not (is_bearish and holds_below):
            return None

        if latest["volume_ratio"] < 0.8:
            return None

        score = self.score_setup(df)
        if score < 65:
            return None

        entry = latest["close"]
        stop_loss = prev["high"] + atr * 0.5
        risk = stop_loss - entry

        tp1, tp2, tp3 = self._calculate_short_targets(df, entry, risk)

        reasoning = (
            f"Breakdown below ${level:,.2f} support with retest confirmation. "
            f"RSI: {latest['rsi']:.0f}, Volume: {latest['volume_ratio']:.1f}x avg."
        )

        return Signal(
            symbol=symbol,
            direction="short",
            strategy=self.name,
            entry=round(entry, 2),
            stop_loss=round(stop_loss, 2),
            tp1=round(tp1, 2),
            tp2=round(tp2, 2),
            tp3=round(tp3, 2),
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

    def score_setup(self, df: pd.DataFrame) -> int:
        """Score breakout+retest setup 0-100 using independent factors."""
        score = 0
        latest = df.iloc[-1]

        # 1. Volume on the breakout candle (0-30)
        # Find the breakout candle (highest volume in last 8 candles)
        breakout_window = df.iloc[-10:-2]
        max_vol_ratio = breakout_window["volume_ratio"].max()
        if max_vol_ratio >= 2.5:
            score += 30
        elif max_vol_ratio >= 1.8:
            score += 22
        elif max_vol_ratio >= 1.3:
            score += 12
        # Low volume breakout = likely false

        # 2. Retest candle quality (0-20)
        # Retest should be on LOW volume (no aggressive sellers at new support)
        retest_vol = df.iloc[-2]["volume_ratio"]  # the retest candle
        if retest_vol < 0.7:
            score += 20  # Ideal: sellers exhausted
        elif retest_vol < 1.0:
            score += 12
        # High retest volume = possible rejection, not true support

        # 3. Level significance (0-20)
        # More touches on the level = stronger level
        # Proxy: ATR-normalized price variance in the zone
        # Use BB width as proxy for compression around the level
        if latest["bb_width"] is not None:
            if latest["bb_width"] < 0.04:
                score += 20  # Tight compression at level = strong zone
            elif latest["bb_width"] < 0.07:
                score += 12
            elif latest["bb_width"] < 0.12:
                score += 5

        # 4. RSI at retest (0-15)
        # Not overbought/oversold — room to run
        rsi = latest["rsi"]
        if 45 <= rsi <= 60:
            score += 15  # Ideal RSI for retest entry
        elif 40 <= rsi <= 65:
            score += 10
        elif 35 <= rsi <= 70:
            score += 5

        # 5. Trend alignment with higher structure (0-15)
        # EMA200 slope — are we trading WITH the major trend?
        ema200_slope = (latest["ema_200"] - df.iloc[-10]["ema_200"]) / df.iloc[-10]["ema_200"] * 100
        if abs(ema200_slope) >= 0.5:
            score += 15
        elif abs(ema200_slope) >= 0.2:
            score += 8

        return min(score, 100)
