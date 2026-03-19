# Trading Signal Bot

Signal-only trading bot for crypto, forex, and gold. **No auto-execution** — scans for setups, scores them, and sends alerts. You make the final call.

## Features
- **Market Scanner:** Scans BTC, ETH, alts, EUR/USD, XAU/USD for trading setups
- **Strategy Engine:** Breakout + retest, EMA pullback, range compression detection
- **Setup Scoring:** Scores each setup 0-100 based on confluence factors
- **Alerts:** Sends signals via openclaw system event
- **Journal Integration:** Auto-logs signals to Obsidian trading journal

## Setup

```bash
python -m venv venv
source venv/bin/activate
pip install -r requirements.txt
cp .env.example .env
# Edit .env with your API keys
```

## Usage

```bash
# Run full pre-market scan
python main.py --scan

# Scan specific market
python main.py --scan --market crypto

# Dry run (no alerts)
python main.py --scan --dry-run
```

## Cron (Pre-Market Scan)
Registered via openclaw cron — runs Mon-Fri at 08:30 BRT.

## Architecture
```
main.py          → Entry point: scan → score → alert → log
data/fetcher.py  → OHLCV data from exchanges (CCXT)
data/indicators.py → Technical indicators (pandas_ta)
strategy/base.py → Abstract strategy interface
strategy/ema_pullback.py → EMA trend pullback signals
strategy/breakout.py → Breakout + retest signals
risk/manager.py  → Position sizing & risk checks
bot/scanner.py   → Scan watchlist, find & score setups
bot/notifier.py  → Send alerts via openclaw
journal/logger.py → Auto-log to Obsidian journal
config.py        → Markets, timeframes, risk parameters
```

## Risk Parameters
- Max risk per trade: 1-2%
- Max portfolio risk: 8%
- Min R:R: 1:3
- Max concurrent positions: 4
