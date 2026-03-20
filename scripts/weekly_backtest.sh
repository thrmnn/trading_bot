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

# Run backtest and send summary
python -c "
from bot.log import setup_logging
setup_logging()

import sys
sys.argv = ['backtest', '--days', '90']

from backtest.run import main as run_backtest
try:
    run_backtest()
except SystemExit:
    pass

from bot.alerts import send_notification
send_notification('Weekly backtest complete — check logs/trading_bot.log for details')
"
