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

        tp1, tp2, tp3 = self._calculate_long_targets(df, entry, risk)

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

        tp1, tp2, tp3 = self._calculate_short_targets(df, entry, risk)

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
        """Score EMA pullback 0-100 using factors independent of entry conditions."""
        score = 0
        latest = df.iloc[-1]
        prev5 = df.iloc[-6:-1]

        # 1. Daily trend alignment (0-25)
        # Proxy: Is price above the 200 EMA by a meaningful margin?
        # Strong trend = price is 2%+ above EMA200 (long) or below (short)
        margin = (latest["close"] - latest["ema_200"]) / latest["ema_200"] * 100
        if abs(margin) >= 3.0:
            score += 25
        elif abs(margin) >= 1.5:
            score += 15
        elif abs(margin) >= 0.5:
            score += 8

        # 2. Pullback depth quality (0-20)
        # Ideal pullback: 2-4 candles, not too deep (>50% retracement = danger)
        # Check how many candles spent below EMA20
        below_ema20 = (prev5["close"] < prev5["ema_20"]).sum()
        if 2 <= below_ema20 <= 3:
            score += 20
        elif below_ema20 == 1 or below_ema20 == 4:
            score += 12
        elif below_ema20 == 0:
            score += 5  # Barely touched — weaker setup

        # 3. RSI divergence on pullback (0-20)
        # Bullish divergence: price made lower low but RSI made higher low
        # Check over last 6 candles
        price_low_now = prev5["low"].min()
        price_low_earlier = df.iloc[-12:-6]["low"].min()
        rsi_low_now = prev5["rsi"].min()
        rsi_low_earlier = df.iloc[-12:-6]["rsi"].min()

        bullish_div = (price_low_now <= price_low_earlier) and (rsi_low_now > rsi_low_earlier + 2)
        bearish_div = (prev5["high"].max() >= df.iloc[-12:-6]["high"].max()) and (prev5["rsi"].max() < df.iloc[-12:-6]["rsi"].max() - 2)

        if bullish_div or bearish_div:
            score += 20

        # 4. Volume profile on pullback (0-15)
        # Ideal: declining volume during pullback (sellers/buyers giving up)
        # then pickup on reversal candle (conviction)
        pullback_vol_avg = prev5["volume"].mean()
        reversal_vol = latest["volume"]
        overall_vol_avg = df["volume"].iloc[-20:].mean()

        pullback_declining = pullback_vol_avg < overall_vol_avg * 0.85  # Pullback on low vol
        reversal_pickup = reversal_vol > overall_vol_avg * 1.0           # Reversal on normal+ vol

        if pullback_declining and reversal_pickup:
            score += 15
        elif reversal_pickup:
            score += 8
        elif pullback_declining:
            score += 5

        # 5. Clean structure (0-10)
        # No large wicks crossing the EMA zone (messy rejection = weak level)
        ema_zone_high = max(latest["ema_20"], latest["ema_50"]) * 1.005
        ema_zone_low = min(latest["ema_20"], latest["ema_50"]) * 0.995
        messy_candles = 0
        for i in range(-8, -2):
            candle = df.iloc[i]
            if candle["high"] > ema_zone_high and candle["low"] < ema_zone_low:
                messy_candles += 1
        if messy_candles == 0:
            score += 10
        elif messy_candles == 1:
            score += 5

        # 6. ATR expansion on signal candle (0-10)
        # The reversal candle should have expanding ATR (conviction move)
        if latest["atr_ratio"] >= 1.1:
            score += 10
        elif latest["atr_ratio"] >= 0.9:
            score += 5

        return min(score, 100)
