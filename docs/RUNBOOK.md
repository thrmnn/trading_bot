# Trading Bot Runbook

## Quick Reference

| Command | Description |
|---|---|
| `make scan` | Dry-run scan (no trades) |
| `make scan-paper` | Scan + open paper trades |
| `make monitor` | Check open trades (dry-run) |
| `make dashboard` | Print dashboard once |
| `make watch` | Live dashboard (5s refresh) |
| `make status` | Guard + P&L summary |
| `make test` | Run full test suite |
| `make healthcheck` | System health check |
| `make reconcile` | Compare exchange vs paper state |
| `make kill` | Emergency shutdown |

## Paper Trading → Testnet → Live

### Stage 1: Paper Trading

1. **Setup:**
   ```bash
   cp .env.example .env
   # Edit .env with your paths and API keys (read-only)
   source .venv/bin/activate
   make test          # All tests must pass
   make healthcheck   # All checks green
   ```

2. **Run manually first:**
   ```bash
   make scan          # Verify scan output looks correct
   make scan-paper    # Open paper trades
   make monitor       # Check exits
   make dashboard     # Verify dashboard renders
   ```

3. **Install cron for 24/7 operation:**
   ```bash
   bash scripts/install_cron.sh
   ```

4. **Monitor for 2+ weeks** — watch win rate, drawdown, expectancy.

### Stage 2: Testnet

**Prerequisites:** Paper trading win rate > 40%, expectancy > 0, no bugs observed.

1. **Configure testnet API keys:**
   ```bash
   # .env
   EXCHANGE_API_KEY=your_testnet_api_key
   EXCHANGE_API_SECRET=your_testnet_api_secret
   TESTNET_MODE=true
   LIVE_EXECUTION_ENABLED=true
   MAX_ORDER_VALUE=100   # Start small
   ```

2. **Test execution:**
   ```bash
   python main.py --scan --execute  # Will use testnet
   make reconcile                    # Verify state matches
   ```

3. **Run for 1+ week** monitoring reconciliation daily.

### Stage 3: Live (Real Money)

**Prerequisites:** Testnet reconciliation clean, all health checks pass.

1. **Switch to mainnet (requires double confirmation):**
   ```bash
   # .env
   TESTNET_MODE=false
   CONFIRM_LIVE_TRADING=yes
   MAX_ORDER_VALUE=500   # Cap per trade
   ```

2. **Start with reduced sizing:**
   ```bash
   MAX_RISK_PER_TRADE=0.005   # 0.5% instead of 1.5%
   ```

3. **Gradually increase** as confidence builds.

## Emergency Procedures

### Bot is placing wrong orders
```bash
make kill                    # Cancel ALL orders, close ALL positions
# Then investigate before restarting
```

### Exchange API is down
The bot will retry 3 times with exponential backoff. If it fails:
- Scanner will skip that symbol and continue
- Monitor will log errors but won't take action on symbols it can't price
- Alerts will go to file fallback if notification backends fail

### Drawdown halt triggered
The bot auto-halts when:
- Daily loss exceeds 3% of equity
- 3 consecutive losses
- 8% drawdown from equity peak

**Recovery:**
- Wait until next day (daily P&L resets at midnight)
- Review trades manually
- If sizing is reduced (0.5x or 0.25x), it will auto-restore when consecutive losses reset

### Notification failure
Alerts cascade through backends: openclaw → Telegram → Discord → file.
The file fallback (`logs/alerts.log`) is always active and never fails.

## Configuration Reference

| Parameter | Default | Safe Range |
|---|---|---|
| MAX_RISK_PER_TRADE | 1.5% | 0.5% – 3% |
| MAX_PORTFOLIO_RISK | 8% | 4% – 15% |
| MAX_DAILY_LOSS | 3% | 2% – 5% |
| MAX_CONCURRENT_POSITIONS | 4 | 2 – 6 |
| MIN_RR_RATIO | 3.0 | 2.0 – 5.0 |
| MAX_CORRELATION | 0.7 | 0.5 – 0.8 |
| MAX_ORDER_VALUE | $500 | $100 – $5000 |

## Failure Modes

| Failure | Impact | Mitigation |
|---|---|---|
| Exchange API timeout | Skips symbol, logs warning | Retry with backoff (3 attempts) |
| yfinance down | Gold (XAU/USD) not scanned | Graceful skip, no error cascade |
| openclaw not found | Alerts go to Telegram/Discord/file | Multi-backend notification |
| Disk full | Log rotation fails | Health check warns at <1GB |
| Cron not running | No scans/monitors | Health check verifies cron entries |
| Config invalid | Bot refuses to start | Startup validation catches errors |

## Log Files

| File | Contents |
|---|---|
| `logs/trading_bot.log` | All structured logs (rotated at 5MB, 5 backups) |
| `logs/alerts.log` | Notification fallback log |
| `risk/drawdown_state.json` | Equity, daily P&L, halt state |
| `risk/strategy_state.json` | Per-strategy rolling performance |
| `paper/paper_trades.json` | All paper trades |
| `bot/execution_state.json` | Exchange order IDs for reconciliation |
