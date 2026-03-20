# Trading Signal Bot

Multi-asset swing trading bot for crypto, forex, and gold. Scans for setups, scores them, manages paper/live trades with partial exits, and monitors 24/7 via cron.

## Features

- **Market Scanner** — 15 symbols across crypto, forex, gold; 3 strategies (EMA pullback, breakout + retest, RSI divergence)
- **Confluence Scoring** — 0-100 scoring with 4 independent confirming factors + HTF daily bias filter
- **Risk Management** — 1.5% per trade, 8% portfolio cap, drawdown circuit breaker, correlation guard (Pearson 0.7 threshold), fee/slippage model
- **Partial Exit System** — 40/35/25 split at TP1/TP2/TP3 with breakeven + trailing stop, gap risk simulation
- **Per-Strategy Tracker** — Rolling win rate with auto-adjusted minimum scores
- **Walk-Forward Optimizer** — 60-param grid search with train/test windows, parallel ProcessPoolExecutor
- **Exchange Execution** — CCXT live orders (Binance), testnet default, kill switch, lot rounding, min order validation, retry with backoff, partial fill handling
- **Multi-Backend Alerts** — openclaw, Telegram, Discord, file fallback (always-on), configurable dedup window
- **Web Dashboard** — FastAPI with auto-refresh, optional basic auth, AI-powered portfolio analysis (ChatGPT)
- **TUI Dashboard** — Rich terminal display with equity curve, position tracking, health checks
- **Obsidian Integration** — Auto-log signals + scan summaries to trading journal
- **Data Integrity** — Atomic JSON I/O with fcntl file locking, .bak backup rotation, corruption recovery
- **Uptime Monitoring** — Heartbeat tracking for scanner/monitor cron jobs, stale-process alerting
- **Graceful Shutdown** — SIGTERM/SIGINT handlers cancel exchange orders before exit
- **Parallel Scanning** — ThreadPoolExecutor for 4x faster symbol scanning and data fetching

## Quick Start

```bash
python -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env
# Edit .env with your API keys and paths

make test          # Run test suite
make scan          # Dry-run scan
make dashboard     # View dashboard
```

## Usage

```bash
make scan-paper          # Scan + open paper trades
make monitor             # Check open trades vs live prices
make status              # Guard + P&L summary
make watch               # Live TUI dashboard (5s refresh)
make execute             # Scan + execute on exchange
make reconcile           # Compare exchange state vs paper
make healthcheck         # System health check
make kill                # Emergency shutdown
make strategy-report     # Per-strategy performance
make correlation-report  # Portfolio correlation matrix
make optimize            # Walk-forward optimization
make backtest            # 90-day backtest
```

## Architecture

```
main.py                    CLI entry point (scan, status, close, execute, kill)
config.py                  All configuration (markets, risk, scoring)
config_validator.py        Startup config validation

bot/
  scanner.py               Market scanner (strategies + confluence + HTF filter)
  monitor.py               Live trade monitor (exits, alerts, journal)
  notifier.py              Alert formatting + dedup
  alerts.py                Multi-backend notification dispatcher
  executor.py              CCXT live order execution
  reconciler.py            Exchange vs paper state reconciliation
  healthcheck.py           System health checks (cron, disk, API, heartbeats)
  watchlist.py             Obsidian watchlist updater
  ai_analysis.py           ChatGPT-powered portfolio/trade analysis
  log.py                   Structured logging (RotatingFileHandler)

strategy/
  base.py                  Signal dataclass + Strategy ABC
  ema_pullback.py          EMA pullback strategy
  breakout.py              Breakout + retest strategy
  rsi_divergence.py        RSI divergence strategy

data/
  fetcher.py               CCXT + yfinance data (retry with backoff)
  indicators.py            Technical indicators (EMA, RSI, ATR, BB)

risk/
  manager.py               Position sizing + portfolio checks
  exit_manager.py          Partial exits, breakeven, trailing, time exits
  drawdown.py              Circuit breaker (daily loss, consecutive losses, equity DD)
  correlation.py           Portfolio correlation guard (Pearson matrix)
  strategy_tracker.py      Per-strategy rolling performance + auto-adjust

paper/
  tracker.py               Paper trade persistence (atomic JSON with file locking)

utils/
  filelock.py              Atomic JSON I/O (fcntl.flock, os.replace, .bak rotation)
  heartbeat.py             Uptime heartbeat tracking for cron processes

backtest/
  engine.py                Backtesting engine
  optimizer.py             Walk-forward parameter optimizer
  report.py                Backtest reports
  full_report.py           Extended analytics

web/
  app.py                   FastAPI web dashboard
  templates/               Jinja2 HTML templates

scripts/
  run_scanner.sh           Cron scanner wrapper
  run_monitor.sh           Cron monitor wrapper
  install_cron.sh          Crontab installer
  daily_digest.sh          Daily P&L digest
  weekly_backtest.sh       Weekly backtest re-run
```

## Risk Parameters

| Parameter | Default | Description |
|---|---|---|
| MAX_RISK_PER_TRADE | 1.5% | Risk per position |
| MAX_PORTFOLIO_RISK | 8% | Total open risk cap |
| MAX_CONCURRENT_POSITIONS | 4 | Simultaneous positions |
| MIN_RR_RATIO | 3.0 | Minimum reward:risk |
| MAX_DAILY_LOSS | 3% | Daily loss halt trigger |
| MAX_CONSECUTIVE_LOSSES | 3 | Consecutive loss halt |
| MAX_CORRELATION | 0.7 | Correlation filter threshold |
| MAX_ORDER_VALUE | $500 | Single order cap (USD) |
| FEE_RATE | 0.1% crypto | Per-market one-way fee rate |
| SLIPPAGE_RATE | 0.1% crypto | Per-market one-way slippage |
| MAX_CANDLES_OPEN | 60 (~10d) | Time exit threshold (4h candles) |
| ALERT_DEDUP_HOURS | 8 | Suppress duplicate alerts within window |

## Test Suite

```bash
make test  # 300 tests, 33 test files
```

Covers: risk management, indicators, strategies, paper tracker, executor (hardening + retry + lot sizing), exit manager (gap risk + timezone), scanner (parallel), optimizer (parallel), dashboard (cache + ticker), fetcher (retry), healthcheck, heartbeat, reconciler, web app (auth + API), AI analysis, notifier (dedup), watchlist, config validation, CLI flags, integration flows.

## Environment Variables

See [`.env.example`](.env.example) for all supported variables. Key ones:

| Variable | Required | Description |
|---|---|---|
| `OPENAI_API_KEY` | No | Enables AI analysis on dashboard |
| `EXCHANGE_API_KEY` / `SECRET` | For live | CCXT exchange credentials |
| `TELEGRAM_BOT_TOKEN` / `CHAT_ID` | No | Telegram alerts |
| `DISCORD_WEBHOOK_URL` | No | Discord alerts |
| `BASIC_AUTH_USER` / `PASS` | No | Dashboard authentication |
| `OBSIDIAN_JOURNAL_PATH` | Yes | Path to Obsidian trading journal |
