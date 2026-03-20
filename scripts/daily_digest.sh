#!/usr/bin/env bash
set -euo pipefail

PROJECT_DIR="/home/theo/projects/trading-bot"

# Source environment variables
if [ -f "${PROJECT_DIR}/.env" ]; then
    set -a
    source "${PROJECT_DIR}/.env"
    set +a
fi

source "${PROJECT_DIR}/.venv/bin/activate"

cd "${PROJECT_DIR}"

# Generate status + send via notification backends
python -c "
from bot.log import setup_logging
setup_logging()

from paper.tracker import get_open_trades, get_all_trades
from risk.drawdown import DrawdownGuard
from bot.alerts import send_notification

guard = DrawdownGuard()
open_trades = get_open_trades()
all_trades = get_all_trades()
closed_today = [t for t in all_trades
                if t.status not in ('open', 'tp1_hit', 'tp2_hit')
                and t.closed_at and t.closed_at[:10] == guard.state.daily_pnl_date]

daily_pnl = guard.state.daily_pnl
equity = guard.state.current_equity
dd_pct = (guard.state.equity_peak - equity) / guard.state.equity_peak * 100

msg = (
    f'Daily Digest\\n'
    f'Equity: \${equity:,.0f} | DD: {dd_pct:.1f}%\\n'
    f'Open: {len(open_trades)} | Closed today: {len(closed_today)}\\n'
    f'Daily P&L: \${daily_pnl:+,.0f}'
)
send_notification(msg)
"
