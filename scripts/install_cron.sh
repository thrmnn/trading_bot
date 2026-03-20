#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="/home/theo/projects/trading-bot/scripts"
LOG_DIR="/home/theo/projects/trading-bot/logs"
PYTHON="/home/theo/projects/trading-bot/.venv/bin/python"
PROJECT_DIR="/home/theo/projects/trading-bot"

echo "=== Current crontab ==="
crontab -l 2>/dev/null || echo "(no crontab currently installed)"
echo ""

# Build new crontab: preserve existing entries + add ours
MARKER_START="# --- trading-bot scheduled jobs ---"
MARKER_END="# --- end trading-bot ---"

EXISTING=$(crontab -l 2>/dev/null || true)

# Strip any previous trading-bot block so we don't duplicate
CLEANED=$(echo "${EXISTING}" | sed "/${MARKER_START}/,/${MARKER_END}/d")

NEW_CRON=$(cat <<EOF
${CLEANED}

${MARKER_START}
# Scanner: every 4 hours at :00 (00:00, 04:00, 08:00, 12:00, 16:00, 20:00 UTC)
0 0,4,8,12,16,20 * * * ${SCRIPT_DIR}/run_scanner.sh

# Monitor: every 4 hours at :30 (00:30, 04:30, 08:30, 12:30, 16:30, 20:30 UTC)
30 0,4,8,12,16,20 * * * ${SCRIPT_DIR}/run_monitor.sh

# Health check: every hour at :15
15 * * * * cd ${PROJECT_DIR} && ${PYTHON} bot/healthcheck.py 2>&1 | tail -1

# Daily digest: 23:00 UTC
0 23 * * * ${SCRIPT_DIR}/daily_digest.sh

# Weekly backtest re-run: Sunday 02:00 UTC
0 2 * * 0 ${SCRIPT_DIR}/weekly_backtest.sh

# Log rotation: delete logs older than 7 days, daily at midnight UTC
0 0 * * * find ${LOG_DIR} -name '*.log' -mtime +7 -delete
${MARKER_END}
EOF
)

echo "=== New crontab to be installed ==="
echo "${NEW_CRON}"
echo ""

read -p "Install this crontab? [y/N] " confirm
if [[ "${confirm}" =~ ^[Yy]$ ]]; then
    echo "${NEW_CRON}" | crontab -
    echo "Crontab installed successfully."
    echo ""
    echo "=== Verify ==="
    crontab -l
else
    echo "Aborted. No changes made."
fi
