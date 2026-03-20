"""Trading bot configuration."""

from __future__ import annotations

import os
from dotenv import load_dotenv

load_dotenv()

# --- Exchange Configuration ---
EXCHANGES = {
    "binance": {
        "sandbox": False,
    },
    "kraken": {
        "sandbox": False,
    },
}

# --- Markets & Symbols ---
WATCHLIST = {
    "crypto": {
        "exchange": "binance",
        "symbols": [
            "BTC/USDT", "ETH/USDT", "SOL/USDT", "AVAX/USDT", "LINK/USDT",
            "BNB/USDT", "ARB/USDT", "OP/USDT", "MATIC/USDT", "INJ/USDT",
        ],
    },
    "forex": {
        "exchange": "kraken",
        "symbols": ["EUR/USD", "GBP/USD", "USD/JPY", "AUD/USD"],
    },
    "gold": {
        "exchange": "binance",  # exchange unused — gold fetched via yfinance
        "symbols": ["XAU/USD"],
    },
}

# --- yfinance fallback for symbols not available on ccxt exchanges ---
YFINANCE_SYMBOLS = {
    "XAU/USD": "GC=F",  # Gold futures
}

# --- Timeframes ---
TIMEFRAMES = {
    "primary": "4h",
    "secondary": "1h",
    "higher": "1d",
}

CANDLE_LIMIT = 200  # Number of candles to fetch per request

# --- Technical Indicators ---
INDICATORS = {
    "ema_fast": 20,
    "ema_mid": 50,
    "ema_slow": 200,
    "rsi_period": 14,
    "atr_period": 14,
    "bb_period": 20,
    "bb_std": 2.0,
    "volume_ma_period": 20,
}

# --- Execution Settings ---
LIVE_EXECUTION_ENABLED = os.getenv("LIVE_EXECUTION_ENABLED", "false").lower() == "true"
TESTNET_MODE = os.getenv("TESTNET_MODE", "true").lower() == "true"
EXCHANGE_ID = os.getenv("EXCHANGE_ID", "binance")
MAX_ORDER_VALUE = float(os.getenv("MAX_ORDER_VALUE", "500"))

# --- Risk Parameters ---
ACCOUNT_BALANCE = float(os.getenv("ACCOUNT_BALANCE", "7500"))
MAX_RISK_PER_TRADE = float(os.getenv("MAX_RISK_PER_TRADE", "0.015"))  # 1.5%
MAX_PORTFOLIO_RISK = float(os.getenv("MAX_PORTFOLIO_RISK", "0.08"))   # 8%
MAX_CONCURRENT_POSITIONS = 4
MIN_RR_RATIO = 3.0  # Minimum reward:risk ratio
PARTIAL_EXIT_RATIOS = [0.40, 0.35, 0.25]  # TP1: 40%, TP2: 35%, TP3: 25%
MAX_LEVERAGE = {"crypto": 5, "forex": 10, "gold": 5}

# --- Fee & Slippage Model ---
FEE_RATE = {"crypto": 0.001, "forex": 0.0002, "gold": 0.0003}  # one-way rates
SLIPPAGE_RATE = {"crypto": 0.001, "forex": 0.0001, "gold": 0.0002}  # one-way rates

# --- Drawdown & Safety ---
MAX_DAILY_LOSS = 0.03          # 3% daily loss → halt trading
MAX_CONSECUTIVE_LOSSES = 3     # After 3 in a row → half sizing
DRAWDOWN_PEAK_THRESHOLD = 0.08 # 8% drawdown from equity peak → quarter sizing
MAX_SIGNALS_PER_SYMBOL_PER_DAY = 1
MAX_CANDLES_OPEN = int(os.getenv("MAX_CANDLES_OPEN", "60"))  # ~10 days on 4h

# --- Alert Deduplication ---
ALERT_DEDUP_HOURS = int(os.getenv("ALERT_DEDUP_HOURS", "8"))

# --- Correlation Guard ---
MAX_CORRELATION = float(os.getenv("MAX_CORRELATION", "0.7"))
CORRELATION_LOOKBACK_DAYS = int(os.getenv("CORRELATION_LOOKBACK_DAYS", "30"))

# --- Strategy Tracker ---
STRATEGY_LOOKBACK_TRADES = int(os.getenv("STRATEGY_LOOKBACK_TRADES", "20"))

# --- Scoring ---
MIN_SETUP_SCORE = 65  # Minimum score to generate a signal (0-100)

# Per-strategy minimum scores (override MIN_SETUP_SCORE)
STRATEGY_MIN_SCORES = {
    "EMA Pullback": 70,        # Stricter — was underperforming in backtest
    "Breakout + Retest": 65,   # Standard
    "RSI Divergence": 60,      # Looser — divergence setups are rarer
}
MIN_CONFLUENCE = 2  # Minimum confluence factors required (out of 4)
MAX_CRYPTO_SIGNALS_PER_SCAN = 2  # Correlation guard: max concurrent crypto signals

# --- Paths ---
OBSIDIAN_JOURNAL_PATH = os.getenv(
    "OBSIDIAN_JOURNAL_PATH",
    "/mnt/c/Users/theoh/OneDrive/Documents/Obsidian Vaults/Ob_Perso_Vault/Areas/Swing Trading/Trading Journal",
)
