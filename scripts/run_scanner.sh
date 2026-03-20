#!/usr/bin/env bash
set -euo pipefail

PROJECT_DIR="/home/theo/projects/trading-bot"

# Source environment variables
if [ -f "${PROJECT_DIR}/.env" ]; then
    set -a
    source "${PROJECT_DIR}/.env"
    set +a
fi

# Activate virtual environment
source "${PROJECT_DIR}/.venv/bin/activate"

# Run the scanner (logging handled by bot/log.py RotatingFileHandler)
cd "${PROJECT_DIR}"
python main.py --scan --paper
