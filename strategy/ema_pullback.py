"""EMA Trend Pullback strategy.

Identifies pullbacks to EMA 20/50 in a trending market with reversal candle confirmation.
"""

from __future__ import annotations

import pandas as pd

from data.indicators import is_uptrend, is_downtrend, is_trending
from strategy.base import Strategy, Signal


class EMAPullbackStrategy(Strategy):

    @property
    def name(self) -> str:
        return "EMA Pullback"

    def scan(self, df: pd.DataFrame, symbol: str, timeframe: str) -> Signal | None:
        if len(df) < 200:
            return None
        if not is_trending(df):  # Skip choppy markets
            return None

        latest = df.iloc[-1]
        prev = df.iloc[-2]

        # Check for long setup
        if is_uptrend(df):
            signal = self._check_long_pullback(df, latest, prev, symbol, timeframe)
            if signal:
                return signal

        # Check for short setup
        if is_downtrend(df):
            signal = self._check_short_pullback(df, latest, prev, symbol, timeframe)
            if signal:
                return signal

        return None

    def _check_long_pullback(
        self, df: pd.DataFrame, latest: pd.Series, prev: pd.Series, symbol: str, timeframe: str
    ) -> Signal | None:
        """Check for a bullish pullback to EMA in an uptrend."""
        pullback_window = df.iloc[-6:-1]
        touched_ema20 = (pullback_window["low"] <= pullback_window["ema_20"] * 1.002).any()
        touched_ema50 = (pullback_window["low"] <= pullback_window["ema_50"] * 1.002).any()

        if not (touched_ema20 or touched_ema50):
            return None

        # Reversal candle: bullish candle closing above the EMA
        is_bullish = latest["close"] > latest["open"]
        body_size = abs(latest["close"] - latest["open"])
        lower_wick = latest["open"] - latest["low"] if is_bullish else latest["close"] - latest["low"]
        is_reversal = is_bullish and lower_wick > body_size * 0.5

        if not is_reversal:
            return None

        # RSI confluence
        if not (35 <= latest["rsi"] <= 55):
            return None

        # Volume: declining on pullback, pickup on reversal
        volume_pickup = latest["volume_ratio"] > 0.8

        if not volume_pickup:
            return None

        score = self.score_setup(df)
        if score < 65:
            return None

        # Calculate levels
        atr = latest["atr"]
        entry = latest["close"]
        # Use the lowest low of the pullback window as the structural stop
        swing_low = pullback_window["low"].min()
        stop_loss = swing_low - atr * 0.3
        risk = entry - stop_loss

        # Find previous swing high for TP1
        recent_highs = df["high"].iloc[-20:-1]
        swing_high = recent_highs.max()

        tp1 = swing_high
        tp2 = entry + (risk * 3)
        tp3 = entry + (risk * 4.5)

        reasoning = (
            f"Uptrend pullback to EMA {'50' if touched_ema50 else '20'}. "
            f"Reversal candle with RSI at {latest['rsi']:.0f}. "
            f"Volume ratio: {latest['volume_ratio']:.1f}x."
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

    def _check_short_pullback(
        self, df: pd.DataFrame, latest: pd.Series, prev: pd.Series, symbol: str, timeframe: str
    ) -> Signal | None:
        """Check for a bearish pullback to EMA in a downtrend."""
        pullback_window = df.iloc[-6:-1]
        touched_ema20 = (pullback_window["high"] >= pullback_window["ema_20"] * 0.998).any()
        touched_ema50 = (pullback_window["high"] >= pullback_window["ema_50"] * 0.998).any()

        if not (touched_ema20 or touched_ema50):
            return None

        is_bearish = latest["close"] < latest["open"]
        body_size = abs(latest["close"] - latest["open"])
        upper_wick = latest["high"] - latest["open"] if is_bearish else latest["high"] - latest["close"]
        is_reversal = is_bearish and upper_wick > body_size * 0.5

        if not is_reversal:
            return None

        if not (45 <= latest["rsi"] <= 65):
            return None

        if latest["volume_ratio"] <= 0.8:
            return None

        score = self.score_setup(df)
        if score < 65:
            return None

        atr = latest["atr"]
        entry = latest["close"]
        # Use the highest high of the pullback window as the structural stop
        swing_high = pullback_window["high"].max()
        stop_loss = swing_high + atr * 0.3
        risk = stop_loss - entry

        recent_lows = df["low"].iloc[-20:-1]
        swing_low = recent_lows.min()

        tp1 = swing_low
        tp2 = entry - (risk * 3)
        tp3 = entry - (risk * 4.5)

        reasoning = (
            f"Downtrend pullback to EMA {'50' if touched_ema50 else '20'}. "
            f"Bearish reversal candle with RSI at {latest['rsi']:.0f}. "
            f"Volume ratio: {latest['volume_ratio']:.1f}x."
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
        """Score EMA pullback setup 0-100."""
        score = 0
        latest = df.iloc[-1]

        # Trend strength (0-25): EMA alignment + slope
        if is_uptrend(df) or is_downtrend(df):
            score += 15
            if abs(latest["ema_50_slope"]) > 0.5:
                score += 10

        # Pullback quality (0-20): clean, not too deep
        pullback_candles = 0
        for i in range(-5, -1):
            if df.iloc[i]["close"] < df.iloc[i]["ema_20"]:
                pullback_candles += 1
        if 2 <= pullback_candles <= 4:
            score += 20
        elif pullback_candles == 1:
            score += 10

        # RSI confluence (0-15)
        if 40 <= latest["rsi"] <= 50:
            score += 15
        elif 35 <= latest["rsi"] <= 55:
            score += 10

        # Volume pattern (0-15)
        if latest["volume_ratio"] > 1.2:
            score += 15
        elif latest["volume_ratio"] > 0.8:
            score += 10

        # ATR viability (0-10): enough volatility
        if latest["atr_ratio"] > 0.8:
            score += 10
        elif latest["atr_ratio"] > 0.6:
            score += 5

        # Candle quality (0-15): strong reversal candle
        body = abs(latest["close"] - latest["open"])
        full_range = latest["high"] - latest["low"]
        if full_range > 0 and body / full_range > 0.5:
            score += 15
        elif full_range > 0 and body / full_range > 0.3:
            score += 8

        return min(score, 100)
