#!/usr/bin/env bash
set -euo pipefail

PROJECT_DIR="/home/theo/projects/trading-bot"
LOG_DIR="${PROJECT_DIR}/logs"
LOG_FILE="${LOG_DIR}/monitor_$(date +%Y%m%d_%H%M).log"

mkdir -p "${LOG_DIR}"

# Source environment variables
if [ -f "${PROJECT_DIR}/.env" ]; then
    set -a
    source "${PROJECT_DIR}/.env"
    set +a
fi

# Activate virtual environment
source "${PROJECT_DIR}/.venv/bin/activate"

# Run the monitor
cd "${PROJECT_DIR}"
python bot/monitor.py >> "${LOG_FILE}" 2>&1
