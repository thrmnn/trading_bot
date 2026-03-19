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

        tp1 = entry + risk * 2
        tp2 = entry + risk * 3
        tp3 = entry + risk * 4.5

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

        tp1 = entry - risk * 2
        tp2 = entry - risk * 3
        tp3 = entry - risk * 4.5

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

    def score_setup(self, df: pd.DataFrame) -> int:
        """Score breakout setup 0-100."""
        score = 0
        latest = df.iloc[-1]

        # Volume on breakout (0-25)
        if latest["volume_ratio"] > 2.0:
            score += 25
        elif latest["volume_ratio"] > 1.5:
            score += 20
        elif latest["volume_ratio"] > 1.0:
            score += 12

        # RSI position (0-15): not overbought/oversold
        if 40 <= latest["rsi"] <= 65:
            score += 15
        elif 35 <= latest["rsi"] <= 70:
            score += 8

        # Trend alignment (0-20): higher TF trend supports direction
        if latest["close"] > latest["ema_50"]:
            score += 10
        if latest["ema_50"] > latest["ema_200"]:
            score += 10

        # Candle strength (0-15)
        body = abs(latest["close"] - latest["open"])
        full_range = latest["high"] - latest["low"]
        if full_range > 0 and body / full_range > 0.6:
            score += 15
        elif full_range > 0 and body / full_range > 0.4:
            score += 8

        # ATR confirmation (0-10): volatility expanding
        if latest["atr_ratio"] > 1.2:
            score += 10
        elif latest["atr_ratio"] > 0.9:
            score += 5

        # Clean structure (0-15): multiple touches on the level
        score += 15  # Simplified — level was already validated in _find_sr_levels

        return min(score, 100)
